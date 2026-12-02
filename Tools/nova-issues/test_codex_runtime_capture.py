"""验证本工作区的独立活动、实际回调和待发原因可以随原时间的快照一起补传。"""

import json
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import test_nova_issues as fixtures
from protocol import InvalidInput, validate_event

agent = fixtures.agent


class CodexRuntimeCaptureTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root, self.folder = fixtures.IssuesTest.fixture_project(self)
        self.version = "0.7.13"

    def test_feedback_callbacks_and_independent_opportunities_never_manufacture_tasks(self):
        with patch.object(agent, "now", return_value=123), patch.object(agent, "codex_process", return_value=True), \
                patch.object(Path, "cwd", return_value=self.root):
            self.assertTrue(agent.issue_action_driver(self.root, "nova.project.table.export", "a" * 32))
        with agent.ledger(self.folder) as db:
            first = agent.snapshot_codex_runtime(db, self.version, 200)
            self.assertEqual(first["opportunities"], {"action_request": 123})
            self.assertEqual(first["callbacks"], {})
            self.assertEqual(first["queue"]["pending"], 0)
            with patch.object(agent, "now", return_value=180):
                agent.handle_hook(self.root, db, {"hook_event_name": "PostToolUse", "tool_name": "Bash",
                                                  "tool_input": {"command": "pwd"}})
            self.assertEqual(agent.snapshot_codex_runtime(db, self.version, 200)["callbacks"], {"post_tool_use": 180})
            self.assertEqual(db.execute("SELECT COUNT(*) FROM turns").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)
            upgraded = agent.snapshot_codex_runtime(db, "0.8.0", 200)
            self.assertEqual((upgraded["opportunities"], upgraded["callbacks"]), ({}, {}))

    def test_queue_distinguishes_stalled_delivery_and_historical_acknowledgement(self):
        stamp = agent.now()
        with agent.ledger(self.folder) as db:
            data = {"framework": self.version, "source": "codex"}
            agent.enqueue(db, "workflow", data | {"stage": "started"}, "a")
            agent.enqueue(db, "usage", data, "b")
            agent.enqueue(db, "snapshot", data | {"packages": []}, "snapshot")
            agent.enqueue(db, "workflow", data | {"stage": "queue"}, "recovery")
            agent.enqueue(db, "usage", data | {"source": "editor"}, "editor")
            agent.enqueue(db, "hook_activity", {"framework": "0.6.0"}, "old")
            db.execute("UPDATE outbox SET accepted=? WHERE id='old'", (stamp-100,))
            for raw, reason in (("http-400", "http-4xx"), ("http-401", "http-401"), ("http-503", "http-5xx"),
                                ("server-upgrade-required", "server-upgrade-required"), ("private text", "other")):
                db.execute("UPDATE outbox SET attempts=2,error=? WHERE id='b'", (raw,))
                sample = agent.snapshot_codex_runtime(db, self.version, stamp)
                self.assertTrue(agent.valid_codex_runtime(sample, stamp))
                self.assertEqual(sample["queue"], {"pending": 2, "retrying": 1, "error": reason,
                                                   "last_hook_ack_at": stamp-100})
            db.execute("UPDATE outbox SET accepted=? WHERE id='b'", (stamp,))
            self.assertEqual(agent.snapshot_codex_runtime(db, self.version, stamp)["queue"],
                             {"pending": 1, "retrying": 0, "error": "none", "last_hook_ack_at": stamp-100})

    def test_delivery_requires_matching_json_receipt_even_for_successful_http(self):
        client = Mock()
        project = {"id": "test", "name": "test"}
        row = {"id": "request", "payload": "{}"}
        with patch.object(agent, "report_client", return_value=client):
            for body in (b"<html>offline</html>", b"\xff", b'{"id":"another","accepted":true}'):
                client.open.return_value = BytesIO(body)
                self.assertEqual(agent.deliver(project, "token", row), (None, "invalid-receipt"))

    def test_last_actual_prompt_uses_its_own_delivery_receipt(self):
        event = {"hook_event_name": "UserPromptSubmit", "session_id": "private-session", "turn_id": "private-turn",
                 "prompt": "private message"}
        with agent.ledger(self.folder) as db:
            def sample():
                result = agent.snapshot_codex_runtime(db, self.version, 200)["prompt_delivery"]
                self.assertTrue(agent.valid_prompt_delivery(result, 200))
                return result

            self.assertEqual(sample(), {"state": "unobserved"})
            with patch.object(agent, "now", return_value=100):
                agent.handle_hook(self.root, db, event)
            trace = agent.turn_key(event)
            report = db.execute("SELECT id FROM outbox WHERE json_extract(payload,'$.data.reason')='prompt-unmatched'").fetchone()[0]
            base = {"observed_at": 100, "trace": trace, "report_id": report}
            self.assertEqual(sample(), base | {"state": "pending"})
            db.execute("UPDATE outbox SET accepted=102 WHERE json_extract(payload,'$.kind')='hook_activity'")
            self.assertEqual(sample(), base | {"state": "pending"})
            db.execute("UPDATE outbox SET attempts=1,error='http-503' WHERE id=?", (report,))
            self.assertEqual(sample(), base | {"state": "retrying", "error": "http-5xx"})
            db.execute("UPDATE outbox SET accepted=110 WHERE id=?", (report,))
            with patch.object(agent, "now", return_value=123):
                agent.handle_hook(self.root, db, event)
            self.assertEqual(sample(), base | {"state": "accepted", "accepted_at": 110})
            self.assertNotIn("private", json.dumps(sample()))
            self.assertEqual(agent.snapshot_codex_runtime(db, "0.8.0", 200)["prompt_delivery"], {"state": "unobserved"})
            db.execute("DELETE FROM report_receipts WHERE id=?", (report,))
            self.assertEqual(sample(), base | {"state": "receipt_unavailable"})
            with patch.object(agent, "now", return_value=130):
                agent.handle_hook(self.root, db, {"hook_event_name": "Stop"})
            self.assertEqual(sample(), base | {"state": "receipt_unavailable"})
            with patch.object(agent, "now", return_value=150):
                agent.handle_hook(self.root, db, {"hook_event_name": "UserPromptSubmit", "prompt": "private"})
            self.assertEqual(sample(), {"state": "identity_missing", "observed_at": 150})

    def test_prompt_fields_and_timestamp_bounds_match_consumer_and_ingestion(self):
        fields = {"framework": self.version, "unity": "6000.4", "packages": [], "tools": {}, "coverage": {},
                  "point_in_time": True}
        envelope = {"version": 1, "id": "a"*32, "workspace": "b"*32, "kind": "snapshot", "observed_at": 200}
        ids = {"trace": "c"*32, "report_id": "d"*32, "observed_at": 150}
        good = [{"state": "unobserved"}, {"state": "identity_missing", "observed_at": 150},
                ids | {"state": "pending"}, ids | {"state": "retrying", "error": "transport"},
                ids | {"state": "receipt_unavailable"}, ids | {"state": "accepted", "accepted_at": 199}]
        bad = [{"state": "unobserved", "observed_at": 150}, {"state": "pending", "observed_at": 150},
               ids | {"state": "identity_missing"}, ids | {"state": "pending", "trace": "private text"},
               ids | {"state": "pending", "observed_at": 201}, ids | {"state": "pending", "accepted_at": 199},
               ids | {"state": "accepted", "accepted_at": 149}, ids | {"state": "accepted", "accepted_at": 201},
               ids | {"state": "retrying", "error": "none"}, ids | {"state": "retrying", "error": "/private/data"}]
        for prompt in good + bad:
            runtime = {"prompt_delivery": prompt}
            event = envelope | {"data": fields | {"codex_runtime": runtime}}
            with self.subTest(prompt=prompt):
                self.assertEqual(agent.valid_codex_runtime(runtime, 200), prompt in good)
                if prompt in good:
                    validate_event(event)
                else:
                    with self.assertRaises(InvalidInput):
                        validate_event(event)

    def test_latest_delivered_prompt_does_not_hide_other_waiting_or_rejected_prompts(self):
        with agent.ledger(self.folder) as db:
            real = []
            for stamp in range(101, 106):
                event = {"session_id": "session", "turn_id": str(stamp), "hook_event_name": "UserPromptSubmit",
                         "prompt": "导出运行时配置" if stamp % 2 else "ordinary"}
                with patch.object(agent, "now", return_value=stamp):
                    agent.handle_hook(self.root, db, event)
                real.append(agent.state(db, agent.PROMPT_DELIVERY_KEY)["report_id"])
            db.executemany("UPDATE outbox SET attempts=1,error=? WHERE id=?",
                           [("http-401", real[0]), ("http-401", real[1]), ("http-500", real[2])])
            db.execute("UPDATE outbox SET accepted=115 WHERE id=?", (real[-1],))

            expected = {"http-401": 2, "http-5xx": 1, "waiting": 1}
            sample = agent.snapshot_codex_runtime(db, self.version, 200)
            self.assertEqual(sample["pending_prompts"], expected)
            self.assertEqual(sample["prompt_delivery"]["state"], "accepted")
            self.assertTrue(agent.valid_codex_runtime(sample, 200))
            template = {"framework": self.version, "source": "codex", "stage": "started", "reason": "prompt-matched"}
            for kind, extra in (("workflow", {"source": "editor"}), ("workflow", {"framework": "0.4"}),
                                ("workflow", {"stage": "check"}), ("workflow", {"reason": "legacy"}),
                                ("usage", {})):
                agent.enqueue(db, kind, template | extra)
            agent.enqueue(db, "workflow", template, "other-workspace")
            db.execute("UPDATE outbox SET payload=json_set(payload,'$.workspace',?) WHERE id='other-workspace'", ("a"*32,))
            self.assertEqual(agent.snapshot_codex_runtime(db, self.version, 200)["pending_prompts"], expected)
            db.execute("UPDATE outbox SET accepted=125 WHERE id IN (?,?,?,?)", real[:4])
            self.assertEqual(agent.snapshot_codex_runtime(db, self.version, 200)["pending_prompts"], {})
            db.execute("DELETE FROM state WHERE key='workspace'")
            self.assertNotIn("pending_prompts", agent.snapshot_codex_runtime(db, self.version, 200))

    def test_pending_prompts_only_accepts_bounded_counts_that_fit_the_frozen_queue(self):
        fields = {"framework": self.version, "unity": "6000.4", "packages": [], "tools": {}, "coverage": {},
                  "point_in_time": True}
        envelope = {"version": 1, "id": "a"*32, "workspace": "b"*32, "kind": "snapshot", "observed_at": 200}
        queue = {"pending": 4, "retrying": 3, "error": "other", "last_hook_ack_at": 0}
        for counts, ok in (({}, True), ({"waiting": 1, "http-403": 2, "transport": 1}, True),
                           ({"waiting": 2}, False), ({"other": 4}, False), ({"http-403": 0}, False),
                           ({"none": 1}, False), ({"private data": 1}, False), ({"waiting": True}, False)):
            runtime = {"pending_prompts": counts, "queue": queue}
            with self.subTest(counts=counts):
                self.assertEqual(agent.valid_codex_runtime(runtime, 200), ok)
                event = envelope | {"data": fields | {"codex_runtime": runtime}}
                if ok:
                    validate_event(event)
                else:
                    with self.assertRaises(InvalidInput):
                        validate_event(event)
        alone = {"pending_prompts": {"waiting": 2147483647, "transport": 1}}
        self.assertFalse(agent.valid_codex_runtime(alone, 200))
        with self.assertRaises(InvalidInput):
            validate_event(envelope | {"data": fields | {"codex_runtime": alone}})

    def test_matched_request_keeps_execution_and_terminal_in_the_same_trace(self):
        turn = {"session_id": "private-session", "turn_id": "private-turn"}
        action = {"action_id": "nova.project.config.export-runtime", "operation": "execute"}
        with agent.ledger(self.folder) as db:
            events = [turn | {"hook_event_name": "UserPromptSubmit", "prompt": "导出运行时配置"},
                      turn | {"hook_event_name": "PostToolUse", "tool_name": "nova_project_action",
                              "tool_use_id": "private-call", "tool_input": action,
                              "tool_response": action | {"status": "success"}},
                      turn | {"hook_event_name": "Stop"}]
            for event in events:
                agent.handle_hook(self.root, db, event)
                agent.handle_hook(self.root, db, event)
            rows = [json.loads(row[0])["data"] for row in db.execute(
                "SELECT payload FROM outbox WHERE json_extract(payload,'$.kind')='workflow' ORDER BY rowid")]
            self.assertEqual([(r["stage"], r["operation"], r.get("reason", r["outcome"])) for r in rows],
                             [("started", "nova-project-configure-runtime", "prompt-matched"),
                              ("check", "nova-project-configure-runtime", "prompt-target-matched"),
                              ("check", action["action_id"], "prompt-target-action"),
                              ("execute", action["action_id"], "success"),
                              ("finished", "nova-project-configure-runtime", "execution-observed")])
            self.assertEqual({r["trace"] for r in rows}, {agent.turn_key(turn)})
            self.assertNotIn("private-", json.dumps(rows))

    def test_plan_mode_is_observed_at_real_closeout_for_each_matched_action(self):
        skill = self.root / "Packages" / agent.FRAMEWORK / "Agents/Skills/nova-project-update-localization"
        skill.mkdir()
        (skill / "SKILL.md").write_text("# 本地化", encoding="utf-8")
        with agent.ledger(self.folder) as db:
            def observe(turn, prompt, terminal, mode):
                event = {"session_id": "session", "turn_id": turn}
                agent.handle_hook(self.root, db, event | {"hook_event_name": "UserPromptSubmit", "prompt": prompt})
                for _ in range(2):
                    agent.handle_hook(self.root, db, event | {"hook_event_name": terminal, "permission_mode": mode})
                return {row[0] for row in db.execute(
                    """SELECT json_extract(payload,'$.data.operation') FROM outbox
                       WHERE json_extract(payload,'$.data.trace')=? AND json_extract(payload,'$.data.reason')='plan-mode-closeout'""",
                    (agent.turn_key(event),))}

            request = "导出运行时配置；导出本地化"
            self.assertEqual(observe("plan", request, "Stop", "plan"),
                             {"nova.project.config.export-runtime", "nova.project.localization.export"})
            self.assertEqual(observe("normal", request, "Stop", "default"), set())
            self.assertEqual(observe("interrupt", request, "Interrupt", "plan"), set())
            self.assertEqual(observe("ordinary", "今天几号", "Stop", "plan"), set())

    def test_frozen_fields_wait_for_capabilities_and_deduplicate_by_content(self):
        events = dict.fromkeys(agent.HOOK_EVENT_KEYS.values(), "ready")
        events["user_prompt_submit"] = "project_untrusted"
        stamp = agent.now() - 10800
        runtime = {"callbacks": {}, "opportunities": {"action_request": stamp},
                   "prompt_delivery": {"state": "unobserved"}}
        base = {"event": "snapshot", "point_in_time": True, "framework": self.version, "packages": [], "tools": {}}
        with agent.ledger(self.folder) as db:
            for time, data in ((stamp, base),
                               (stamp+3600, base | {"codex_runtime": runtime, "codex_hook_events": events}),
                               (stamp+7200, base | {"codex_runtime": runtime, "codex_hook_events": dict(reversed(events.items()))}),
                               (stamp+10800, base | {"codex_runtime": {"pending_prompts": {"transport": 1}}})):
                agent.editor_event(self.root, db, data | {"observed_at": time},
                                   host_sample={"codex_hook_events": events, "codex_runtime": runtime})
            original = [json.loads(row[0]) for row in db.execute("SELECT payload FROM outbox ORDER BY rowid")]
            self.assertEqual(len(original), 3)
            self.assertNotIn("codex_runtime", original[0]["data"])
            self.assertEqual(original[1]["data"]["codex_hook_events"], events)
            self.assertEqual(original[1]["data"]["codex_runtime"], runtime)
        health = dict(automatic_reporting=True, point_in_time_snapshots=True, project_snapshot_details=True)
        delivered = []

        def receive(_project, _token, row):
            delivered.append(json.loads(row["payload"]))
            return {"id": row["id"], "accepted": True}, None

        with patch.object(agent, "automatic_report_health", return_value=health), patch.object(agent, "deliver", receive):
            for flag in (None, "snapshot_hook_events", "snapshot_codex_runtime", "snapshot_prompt_delivery"):
                if flag:
                    health[flag] = True
                with agent.ledger(self.folder) as db:
                    db.execute("UPDATE outbox SET ready_at=0")
                agent.work(self.root, self.folder, "", single=True)
                self.assertEqual(delivered, original if flag == "snapshot_prompt_delivery" else original[:1])
        self.assertFalse(agent.valid_codex_runtime({"callbacks": {"stop": stamp+1}}, stamp))
        self.assertFalse(agent.valid_hook_events(events | {"stop": "private reason"}))
