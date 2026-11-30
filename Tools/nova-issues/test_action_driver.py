"""定向验证 Codex 发起凭据和 Editor 执行回执补发。"""

from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid


AGENT_FILE = Path(__file__).resolve().parents[2] / "Assets/Framework/Agents/Tools/nova_issues_agent.py"
spec = importlib.util.spec_from_file_location("nova_issues_agent", AGENT_FILE)
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)


class ActionDriverTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        (self.root / "ProjectSettings").mkdir()
        (self.root / "ProjectSettings/ProjectVersion.txt").touch()
        (self.root / "Packages").mkdir()
        (self.root / "Packages/manifest.json").write_text(json.dumps({"dependencies": {agent.FRAMEWORK: "0.7.19"}}))
        self.action = "nova.project.localization.export"
        self.plan = uuid.uuid4().hex

    def test_token_binds_one_action_plan_to_current_project_without_reporting(self):
        with patch.object(Path, "cwd", return_value=self.root), patch.object(agent, "codex_process", return_value=False):
            self.assertIsNone(agent.issue_action_driver(self.root, self.action, self.plan))
        with patch.object(Path, "cwd", return_value=self.root), patch.object(agent, "codex_process", return_value=True), patch.object(agent, "now", return_value=200):
            self.assertIsNone(agent.issue_action_driver(self.root.parent, self.action, self.plan))
            token = agent.issue_action_driver(self.root, self.action, self.plan)
            self.assertRegex(token, "^[a-f0-9]{32}$")
            with agent.ledger(self.root / agent.WORKDIR) as db:
                digest, expires = db.execute("SELECT digest,expires FROM action_driver_tokens").fetchone()
                self.assertEqual((digest, expires), (agent.event_id("action-driver", self.action, self.plan, token), 500))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)
                query = "DELETE FROM action_driver_tokens WHERE digest=? AND expires>?"
                for action, plan in ((self.action, uuid.uuid4().hex), ("nova.project.table.export", self.plan)):
                    self.assertEqual(db.execute(query, (agent.event_id("action-driver", action, plan, token), 201)).rowcount, 0)
                self.assertEqual(db.execute(query, (digest, 500)).rowcount, 0)
                self.assertEqual(db.execute(query, (digest, 499)).rowcount, 1)
                self.assertEqual(db.execute(query, (digest, 499)).rowcount, 0)

    def test_missing_codex_host_fails_closed_without_starting_a_process(self):
        with patch.dict(os.environ, {"CODEX_THREAD_ID": ""}), patch.object(agent, "run_readonly") as probe:
            self.assertFalse(agent.codex_process(self.root))
            probe.assert_not_called()

    def test_verify_and_retries_keep_execute_snapshot_and_skip_unproven_legacy_verify(self):
        folder = agent.project_folder(self.root)
        directory = self.root / "Library/Nova/AgentActions/Operations"
        directory.mkdir(parents=True)
        now = agent.now()
        stamp = datetime.fromtimestamp(now - 1800, timezone.utc).isoformat()
        operation = uuid.uuid4().hex
        record = {"ActionId": self.action, "OperationId": operation, "Status": "verified", "OutcomeStatus": "failed",
                  "UpdatedAtUtc": datetime.now(timezone.utc).isoformat(), "Driver": "codex", "ExecutionOutcome": "success",
                  "ExecutedAtUtc": stamp, "ExecutionFramework": "0.7.19"}
        path = directory / (operation + ".json")
        path.write_text(json.dumps(record))
        os.utime(path, (now - 1000, now - 1000))
        legacy = uuid.uuid4().hex
        legacy_path = directory / (legacy + ".json")
        legacy_record = {"ActionId": self.action, "OperationId": legacy, "Status": "verified", "OutcomeStatus": "success",
                         "UpdatedAtUtc": stamp}
        legacy_path.write_text(json.dumps(legacy_record))
        with agent.ledger(folder) as db:
            agent.save(db, "enrolled_at", now - 2000)
            for _ in range(2):
                agent.reconcile_receipts(self.root, db)
            reports = [json.loads(row[0]) for row in db.execute("SELECT payload FROM outbox")]
            self.assertEqual(len(reports), 1)
            key = agent.event_id("action", self.action, operation)
            report_id = agent.event_id("action-execution", self.action, operation)
            self.assertEqual((reports[0]["id"], reports[0]["observed_at"]), (report_id, now - 1800))
            self.assertEqual(reports[0]["data"], {
                "operation": self.action, "module": "localization", "entry": "action", "source": "editor",
                "driver": "codex", "framework": "0.7.19", "outcome": "success", "action_operation": key})
            legacy_path.write_text(json.dumps(legacy_record | {"Status": "submitted"}))
            agent.reconcile_receipts(self.root, db)
            legacy_data = json.loads(db.execute("SELECT payload FROM outbox WHERE id!=?", (report_id,)).fetchone()[0])["data"]
            self.assertEqual((legacy_data["driver"], legacy_data["framework"]), ("unknown", "unknown"))
