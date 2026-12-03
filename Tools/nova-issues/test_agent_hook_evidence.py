"""验证 Editor 原始钩子取证经 Python 队列原样送达。"""

import json
from pathlib import Path
from subprocess import CompletedProcess
import tempfile
import time
import unittest
from unittest.mock import patch

import test_nova_issues as fixtures


class AgentHookEvidenceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root, self.folder = fixtures.IssuesTest.fixture_project(self)
        self.payload = {
            "event": "snapshot", "point_in_time": True, "packages": [], "tools": {},
            "codex_hooks": "incomplete", "codex_hook_counts": {"added": 5, "expected": 6}, "codex_hook_review": "unknown",
        }
        self.evidence = {"config": "ready", "prepare": "current", "review": "not_discovered",
                         **dict.fromkeys(fixtures.agent.HOOK_EVIDENCE_EVENTS, "verified"),
                         "PostToolUse": "missing_entry"}

    def test_python_probe_only_snapshot_waits_for_capability_and_replays_frozen_reason(self):
        agent = fixtures.agent
        reason = {"review": "timeout_project_config"}
        package = self.base / "package"
        script = package / "Agents/Tools/nova_hook_review.py"
        script.parent.mkdir(parents=True)
        script.touch()
        result = CompletedProcess([], 0, json.dumps({"status": "unknown", "reason": reason["review"]}).encode())
        with agent.ledger(self.folder) as db:
            with patch.object(agent, "resolved_framework", return_value=("1.0", package)), patch.object(agent.subprocess, "run", return_value=result):
                sample = agent.snapshot_hook_review(self.root, db)
            agent.editor_event(self.root, db, {"event": "snapshot", "framework": "1.0", "packages": [], "tools": {}},
                               host_sample=sample)
            original = json.loads(db.execute("SELECT payload FROM outbox").fetchone()[0])
            self.assertEqual(original["data"]["codex_hook_evidence"], reason)
        health = dict(automatic_reporting=True, point_in_time_snapshots=True, snapshot_hook_evidence=True,
                      snapshot_operating_system=True)
        with patch.object(agent, "automatic_report_health", return_value=health), patch.object(agent, "deliver") as send:
            agent.work(self.root, self.folder, "", single=True)
            send.assert_not_called()
            with agent.ledger(self.folder) as db:
                self.assertEqual(db.execute("SELECT error FROM outbox").fetchone()[0], "server-upgrade-required")
                db.execute("UPDATE outbox SET ready_at=0")
            health["snapshot_hook_probe_stage"] = True
            send.return_value = ({"id": original["id"], "accepted": True}, None)
            agent.work(self.root, self.folder, "", single=True)
            self.assertEqual(json.loads(send.call_args.args[2]["payload"]), original)

    def test_evidence_change_and_server_upgrade_preserve_original_snapshots(self):
        agent = fixtures.agent
        started = int(time.time()) - 4 * 3600
        changed = dict(self.evidence, PostToolUse="definition_mismatch")
        reordered = dict(reversed(self.evidence.items()))
        with agent.ledger(self.folder) as db:
            for hour, evidence in enumerate((None, self.evidence, reordered, changed)):
                payload = dict(self.payload, observed_at=started + hour * 3600)
                if evidence is not None:
                    payload["codex_hook_evidence"] = evidence
                agent.editor_event(self.root, db, payload, host_sample={"codex_hook_evidence": changed})
            original = [json.loads(row[0]) for row in db.execute("SELECT payload FROM outbox ORDER BY rowid")]
            self.assertEqual(agent.state(db, "editor")["codex_hook_evidence"], changed)
        self.assertEqual([e["data"].get("codex_hook_evidence") for e in original], [None, self.evidence, changed])
        self.assertEqual([e["observed_at"] for e in original], [started, started + 3600, started + 10800])

        health = dict(automatic_reporting=True, point_in_time_snapshots=True, project_snapshot_details=True,
                      snapshot_version_and_hook_counts=True)
        delivered = []

        def receive(_project, _token, row):
            event = json.loads(row["payload"])
            delivered.append(event)
            return {"accepted": True, "id": event["id"]}, None

        with patch.object(agent, "automatic_report_health", return_value=health), patch.object(agent, "deliver", receive), \
                patch.object(agent, "snapshot_hook_review", side_effect=AssertionError("补发应沿用原采样")):
            agent.work(self.root, self.folder, "", single=True)
            self.assertEqual(delivered, original[:1])
            with agent.ledger(self.folder) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM outbox WHERE error='server-upgrade-required'").fetchone()[0], 2)
                db.execute("UPDATE outbox SET ready_at=0")
            health["snapshot_hook_evidence"] = True
            agent.work(self.root, self.folder, "", single=True)
        self.assertEqual(delivered, original)

    def test_only_consistent_direct_observations_enter_the_snapshot(self):
        agent = fixtures.agent
        missing = {"config": "missing_file", "prepare": "no_repository"}
        unreadable = {"config": "access_denied", "prepare": "access_denied"}
        base = {"event": "snapshot", "point_in_time": True, "packages": [], "tools": {}}
        pending = dict(base, codex_hooks="pending", codex_hook_counts={"added": 0, "expected": 6})
        cases = [
            (pending, missing, missing),
            (base, unreadable, unreadable),
            (base, missing, None),
            (dict(pending, point_in_time=False), missing, None),
            (pending, dict(missing, reason="private path"), None),
            (pending, dict(missing, prepare=["unknown"]), None),
            (pending, dict(missing, review="unrecognized"), None),
            (pending, dict(missing, review="not_discovered"), None),
            (dict(pending, codex_hook_review="ready"), dict(missing, review="not_discovered"), None),
            (pending, dict(missing, Stop="missing_entry"), None),
            (pending, unreadable, None),
            (self.payload, dict(self.evidence, PostToolUse="verified"), None),
            (self.payload, dict(self.evidence, Stop="unrecognized"), None),
        ]
        with agent.ledger(self.folder) as db:
            for hour, (payload, evidence, expected) in enumerate(cases, 1):
                with self.subTest(evidence=evidence, source=payload):
                    agent.editor_event(self.root, db, dict(payload, codex_hook_evidence=evidence, observed_at=hour * 3600))
                    cached = agent.state(db, "editor")
                    self.assertEqual(cached.get("codex_hook_evidence"), expected)
                    self.assertEqual(cached.get("codex_hooks"), payload.get("codex_hooks"))
