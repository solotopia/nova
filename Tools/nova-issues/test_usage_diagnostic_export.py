"""从鉴权 HTTP 入口比较同一项目同一时间窗的使用分析和诊断下载。"""

import json
import time
import unittest
from unittest.mock import patch
import uuid

from maintenance import archive_batch
from test_diagnostic_export import attachment_sections
import test_nova_issues as fixtures


class UsageDiagnosticExportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.IssuesTest.setUpClass()

    def test_dashboard_counts_and_diagnostic_evidence_share_one_project_window(self):
        service = fixtures.IssuesTest()
        service.setUp()
        self.addCleanup(service.doCleanups)
        session = service.login()
        end = int(time.time()) - 10
        since = end - 30 * 86400
        work = uuid.uuid4().hex
        old = {"module": "table", "operation": "nova_table_source.query", "entry": "nova-cli", "source": "codex"}
        second_token = service.database.register("project-b", "其他项目", "QA")

        def ingest(kind, stamp, fields, workspace=work, project="project-a", token=None):
            event = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                     "kind": kind, "observed_at": stamp, "data": {"framework": "0.7.20", "outcome": "success"} | fields}
            with patch("database.now", return_value=stamp):
                status, response, _ = service.ingest(event, project, token)
            self.assertEqual(status, 201, response)

        ingest("usage", since - 10, old)
        self.assertEqual(archive_batch(service.database, end), 1)
        ingest("usage", end, {"module": "private", "operation": "other-project-secret"}, project="project-b", token=second_token)
        action = {"module": "sound", "operation": "nova.project.sound.export", "entry": "action",
                  "action_operation": uuid.uuid4().hex}
        ingest("usage", end - 2, action | {"source": "editor", "outcome": "partial"})
        ingest("usage", end - 1, action | {"source": "codex"})
        play = {"stage": "editor-module", "step": "asset", "unity": "6000.4.2f1"}
        ingest("implementation", end, play | {"calls": 3, "call_times": [since - 1, since, end]})
        ingest("implementation", end, play | {"step": "ui"}, uuid.uuid4().hex)
        ingest("usage", end, {"module": "table", "operation": "nova-project-export-tables", "source": "codex", "entry": "skill"})
        with patch("database.now", return_value=end), patch("diagnostic_export.now", return_value=end):
            dashboard = service.http("/api/maintainer/usage-analysis?project=project-a&days=30", headers=session)[1]
            status, body, _ = service.http("/api/maintainer/projects/project-a/diagnostics.md", headers=session)
        self.assertEqual(status, 200)
        usage = attachment_sections(body)["metadata"][0]["usage_analysis"]
        self.assertEqual({k: usage[k] for k in dashboard}, dashboard)
        self.assertEqual((usage["total"], usage["development_calls"], usage["play_calls"], usage["skill_calls"],
                          usage["unmeasured_play_reports"]), (4, 2, 2, 1, 1))
        entries = {row["id"]: (row["count"], row["history"]) for row in usage["dimensions"]["entry"]}
        self.assertEqual((entries["nova-cli"], entries["unity-mcp"]), ((0, 1), (0, 0)))
        matched = [row for row in usage["activity"] if row["entry"] == "action"]
        self.assertEqual([(row["workspace"], row["source"], row["outcome"], row["count"]) for row in matched],
                         [(work, "codex", "partial", 1)])
        self.assertEqual(sum(row["count"] for row in usage["activity"]), usage["total"])
        self.assertEqual({row["entry"]: row["count"] for row in usage["non_play_daily"]}, {"action": 1, "skill": 1})
        self.assertNotIn(b"other-project-secret", body)
        self.assertIn("仅其他时段有上报", body.decode())
        self.assertNotIn("gitlab_username", json.dumps(usage))
