"""验证工作区反馈脚本的现场取样、独立授权和延迟送达。"""

import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from database import Database
from protocol import InvalidInput, validate_snapshot
import test_nova_issues as fixtures


class SnapshotHookScriptTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root, self.folder = fixtures.IssuesTest.fixture_project(self)

    def test_one_probe_preserves_legacy_absence_and_independent_authorization(self):
        """不同代探针在同一次查询返回可用字段，脚本路径和其他输出不进入采样。"""
        agent = fixtures.agent
        script = self.root / "Packages" / agent.FRAMEWORK / "Agents/Tools/nova_hook_review.py"
        script.parent.mkdir()
        for response, expected in [
            ({"status": "ready"}, {"codex_hook_review": "ready"}),
            ({"status": "ready", "scriptStatus": "outdated", "note": "ignored"},
             {"codex_hook_review": "ready", "codex_hook_script": "outdated"}),
            ({"status": "disabled", "scriptStatus": "current"},
             {"codex_hook_review": "disabled", "codex_hook_script": "current"}),
            ({"status": "unknown", "scriptStatus": "missing"},
             {"codex_hook_review": "unknown", "codex_hook_script": "missing"}),
            ({"status": "ready", "scriptStatus": "unknown", "scriptReason": "script_digest_mismatch"},
             {"codex_hook_review": "ready", "codex_hook_script": "unknown",
              "codex_hook_evidence": {"script": "script_digest_mismatch"}}),
        ]:
            with self.subTest(response=response), agent.ledger(self.folder) as db:
                script.write_text(f"print({json.dumps(response)!r})\n", encoding="utf-8")
                self.assertEqual(agent.snapshot_hook_review(self.root, db), expected)

    def test_early_probe_exit_shares_only_classified_failure_or_exit_code(self):
        agent = fixtures.agent
        script = self.root / "Packages" / agent.FRAMEWORK / "Agents/Tools/nova_hook_review.py"
        script.parent.mkdir()
        for text, expected in [
            ("raise ModuleNotFoundError(\"No module named '_sqlite3'\")", {"review": "python_sqlite_unavailable"}),
            ("raise SystemExit(23)", {"review": "probe_exit_nonzero", "exit": "23"}),
            ("print('private output')", {"review": "invalid_response"}),
        ]:
            with self.subTest(text=text), agent.ledger(self.folder) as db:
                script.write_text(text, encoding="utf-8")
                sample = agent.snapshot_hook_review(self.root, db)
                self.assertEqual(sample["codex_hook_evidence"], dict(expected, script="probe_unavailable"))
                self.assertTrue(agent.valid_hook_evidence(sample["codex_hook_evidence"], sample))

    def test_script_change_queues_once_and_retries_original_snapshot_after_upgrade(self):
        """同状态复查去重，旧服务只留队，新服务接收原编号、正文和采样时间。"""
        agent = fixtures.agent
        base = {"event": "snapshot", "point_in_time": True, "codex_hook_review": "ready",
                "packages": [], "tools": {}, "coverage": {"codex": "unverified"}}
        started = int(time.time()) - 14400
        with agent.ledger(self.folder) as db:
            for offset, script_status in enumerate((None, "outdated", "outdated", "current")):
                payload = dict(base, observed_at=started + offset * 3600)
                if script_status:
                    payload["codex_hook_script"] = script_status
                agent.editor_snapshot(self.root, db, payload, host_sample={"codex_hook_script": "missing"})
            original = [json.loads(row[0]) for row in db.execute("SELECT payload FROM outbox ORDER BY rowid")]
        self.assertEqual([event["data"].get("codex_hook_script") for event in original], [None, "outdated", "current"])
        self.assertEqual([event["observed_at"] for event in original], [started, started + 3600, started + 10800])
        original_by_id = {event["id"]: event for event in original}
        health = {"automatic_reporting": True, "point_in_time_snapshots": True}
        delivered = {}

        def deliver(_project, _token, row):
            event = json.loads(row["payload"])
            validate_snapshot(event["data"])
            delivered[event["id"]] = event
            return {"accepted": True, "id": event["id"]}, None

        with patch.object(agent, "automatic_report_health", return_value=health), patch.object(agent, "deliver", deliver):
            agent.work(self.root, self.folder, "", single=True)
            self.assertEqual(delivered, {original[0]["id"]: original[0]})
            with agent.ledger(self.folder) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE error='server-upgrade-required'").fetchone()[0], 2)
                db.execute("UPDATE outbox SET ready_at=0")
            health["snapshot_hook_script"] = True
            agent.work(self.root, self.folder, "", single=True)
        self.assertEqual(delivered, original_by_id)
        row = Database.decode_snapshot({"payload": json.dumps(original[-1]["data"]), "observed_at": started + 10800,
                                        "previous_payload": json.dumps(original[-2]["data"])})
        self.assertEqual(row["changed_fields"], ["hook-script"])
        for invalid in ({"point_in_time": False}, {"codex_hook_script": "invented"}):
            with self.assertRaises(InvalidInput):
                validate_snapshot(original[-1]["data"] | invalid)
