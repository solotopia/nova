"""核对多目标轮次、旧版缺项、直接失败和正式自然语言入口。"""

import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from automation_diagnostics import PILOTS, automation_markdown, read_automation_diagnostics
from protocol import INSPECTOR_OPERATIONS
import test_nova_issues as fixtures


class AutomationDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE reports(project_id,id,workspace,kind,observed_at,received_at,payload)""")
        self.seq = 0

    def event(self, stage, operation, outcome="observed", reason=None, receipt=None, *,
              workspace="w", version="1.2", trace="t", source="codex", stamp=20, project="p"):
        self.seq += 1
        fields = dict(trace=trace, source=source, framework=version, stage=stage, operation=operation, outcome=outcome)
        if reason:
            fields["reason"] = reason
        if receipt:
            fields["receipt"] = receipt
        self.db.execute("INSERT INTO reports VALUES(?,?,?,?,?,?,?)",
                        (project, str(self.seq), workspace, "workflow", stamp, stamp, json.dumps(fields)))
        return str(self.seq)

    def analyze(self, activity=()):
        return read_automation_diagnostics(self.db, "p", 10, 40, {"activity": activity})

    def test_only_confirmed_same_target_receipts_count_and_unlinked_rounds_stay_separate(self):
        skill, skill2 = "nova-project-export-tables", "nova-project-integrate-sound"
        table, sound = "nova.project.table.export", "nova.project.sound.export"
        self.event("started", skill, reason="prompt-matched")
        self.event("started", skill, reason="prompt-matched")  # 同轮开始重复
        self.event("check", skill, reason="prompt-target-matched", receipt="a")
        self.event("check", skill2, reason="prompt-target-matched", receipt="b")
        self.event("check", table, reason="prompt-target-action", receipt="a")
        self.event("check", sound, reason="prompt-target-action", receipt="b")
        self.event("entry", skill, "observed")
        self.event("execute", table, "success")
        self.event("execute", table, "success")
        self.event("execute", sound, "failed", reason="mcp-tool-error")
        self.event("execute", sound, "success", version="1.1")
        self.event("execute", sound, "success", workspace="other")
        self.event("execute", sound, "success", source="editor")
        self.event("execute", sound, "success", project="other")
        self.event("execute", sound, "success", stamp=9)
        self.event("execute", sound, "success", stamp=45)
        failure = self.event("check", sound, reason="execution-receipt-missing")
        self.event("check", sound, reason="execution-receipt-missing")
        self.event("finished", skill, reason="pending-evidence")
        self.event("started", "nova-task", reason="prompt-unmatched", trace="ordinary")
        self.event("check", "nova-task", reason="prompt-clauses-excluded", trace="ordinary")
        self.event("interrupted", "nova-task", "cancelled", trace="ordinary")
        self.event("finished", "nova-task", reason="not-assessed", trace="ordinary")
        self.event("started", skill, trace="legacy")
        self.event("started", skill, trace="old-target", reason="prompt-matched")
        self.event("execute", sound, "success", trace="old-target")
        analysis = self.analyze()
        counts = analysis["counts"]
        self.assertEqual((counts["requests"], counts["matched"], counts["unmatched"]), (3, 2, 1))
        self.assertEqual((counts["execution"], counts["execution_success"], counts["skill_read"]), (2, 2, 1))
        self.assertEqual((counts["failed"], counts["receipt_gap"], counts["finished"], counts["open"]), (1, 1, 2, 1))
        self.assertEqual(analysis["unlinked_traces"], 3)
        self.assertEqual(analysis["unmatched_reasons"], {"prompt-clauses-excluded": 1})
        self.assertEqual(analysis["request_days"][0]["counts"]["requests"], 3)
        targets = {row["skill"]: row for row in analysis["targets"]}
        self.assertEqual((targets[skill]["matched_requests"], targets[skill]["with_expected_action"],
                          targets[skill]["execution"], targets[skill]["execution_success"]), (2, 1, 1, 1))
        self.assertEqual((targets[skill2]["execution"], targets[skill2]["failed"], targets[skill2]["receipt_gap"]),
                         (0, 1, 1))
        problems = {r["reason"]: r for r in analysis["bottlenecks"]}
        self.assertEqual(problems["execution-receipt-missing"]["requests"], 1)
        self.assertEqual(problems["execution-receipt-missing"]["operation"], sound)
        self.assertIn(problems["execution-receipt-missing"]["report"], [failure, str(int(failure) + 1)])
        self.assertIn("宿主工具返回错误", automation_markdown(analysis))

    def test_verified_expected_actions_pair_only_matching_receipts_and_keep_uncertain_results(self):
        skill, action = "nova-project-update-localization", "nova.project.localization.export"
        self.event("started", skill, reason="prompt-matched", stamp=12)
        self.event("check", skill, reason="prompt-target-matched", receipt="target", stamp=12)
        self.event("check", action, reason="prompt-target-action", receipt="target", stamp=12)
        recovered = self.event("execute", action, "partial", receipt="a", stamp=16)
        self.event("verify", action, "partial", receipt="a", stamp=17)
        verified = self.event("verify", action, "success", receipt="a", trace="a", source="editor", stamp=19)
        self.event("execute", action, "success", receipt="b")
        rejected = self.event("verify", action, "failed", receipt="b", stamp=23)
        self.event("execute", action, "success", receipt="c")
        self.event("verify", action, "success", receipt="c", stamp=19)  # 执行回执之前
        self.event("verify", action, "success", receipt="c", trace="other")
        self.event("verify", action, "success", receipt="c", version="other")
        self.event("verify", action, "success", receipt="c", workspace="other")
        self.event("verify", action, "success", receipt="c", project="other")
        self.event("verify", action, "success", receipt="c", source="editor", trace="other")
        self.event("verify", "nova.project.ui.export", "success", receipt="c")
        self.event("verify", action, "failed", receipt="c", reason="mcp-tool-error")
        self.event("execute", action, "success", receipt="d")
        contradictory = self.event("verify", action, "partial", receipt="d", reason="compile-pending", stamp=24)
        success = self.event("verify", action, "success", receipt="d", stamp=24)
        self.event("execute", action, "success")  # 旧记录无回执编号
        self.event("verify", action, "success")   # 同名且同轮仍不能借用
        self.event("execute", action, "failed", reason="mcp-tool-error")
        self.event("execute", "nova.project.ui.export", "success", receipt="unplanned")
        result = self.analyze()
        states = {row["state"]: row for row in result["action_verification"]}
        self.assertEqual({k: row["count"] for k, row in states.items()},
                         {"success": 1, "failed": 1, "not-observed": 1, "conflicting": 1, "no-receipt": 1})
        self.assertEqual((states["success"]["execute_report"], states["success"]["verify_reports"]),
                         (recovered, [verified]))
        self.assertEqual((states["success"]["submitted_at"], states["success"]["executed_at"],
                          states["success"]["last_at"]), (12, 16, 19))
        self.assertEqual(states["failed"]["verify_reports"], [rejected])
        self.assertEqual(set(states["conflicting"]["verify_reports"]), {contradictory, success})
        self.assertEqual(states["conflicting"]["verify_reasons"], ["compile-pending"])
        self.assertEqual(states["not-observed"]["receipt"], "c")
        self.assertIn("同次复核失败", automation_markdown(result))

    def test_plan_mode_closeout_requires_same_expected_action_and_keeps_tool_results(self):
        skill, action = "nova-project-export-tables", "nova.project.table.export"
        for trace in ("plan", "executed", "error", "gap", "other-action", "open", "ordinary"):
            self.event("started", skill, reason="prompt-matched", trace=trace)
            self.event("check", skill, reason="prompt-target-matched", receipt="target", trace=trace)
            self.event("check", action, reason="prompt-target-action", receipt="target", trace=trace)
            if trace != "ordinary":
                op = "nova.project.sound.export" if trace == "other-action" else action
                self.event("check", op, reason="plan-mode-closeout", trace=trace)
            if trace != "open":
                self.event("finished", skill, reason="entry-observed", trace=trace)
        self.event("execute", action, "success", trace="executed")
        self.event("execute", action, "failed", reason="mcp-tool-error", trace="error")
        self.event("check", action, reason="execution-receipt-missing", trace="gap")
        target = self.analyze()["targets"][0]
        self.assertEqual((target["matched_requests"], target["execution"], target["failed"], target["receipt_gap"],
                          target["plan_mode_without_execution"]), (7, 1, 1, 1, 1))

    def test_each_pilot_maps_to_packaged_natural_language_task_and_verified_action(self):
        pkg = Path(__file__).resolve().parents[2] / "Assets/Framework"
        catalog = {t["id"]: t for t in json.loads((pkg / "Agents/coverage.json").read_text())["userTasks"]}
        row = dict(workspace="w", framework="0.7", source="editor", outcome="success", count=2, last_used=20)
        ops = list(INSPECTOR_OPERATIONS) + ["config-export", "pipify-batch"]
        activity = [row | dict(operation=op, entry="inspector" if op in INSPECTOR_OPERATIONS else "editor-tool")
                    for op in ops]
        activity += [row | dict(operation="config-export", entry="editor-tool", source=s, count=500)
                     for s in ("legacy", "codex")]
        activity += [row | dict(operation="plugpals-query", entry="editor-tool", count=100)]
        analysis = self.analyze(activity)
        self.assertEqual(analysis["counts"]["requests"], 0)
        self.assertIn("没有可用于计算", automation_markdown(analysis))
        self.assertEqual(len(analysis["pilot_tasks"]), len(ops))
        self.assertEqual({p["catalog_task"] for p in analysis["pilot_tasks"]}, {item[0] for item in PILOTS.values()})
        with patch.object(fixtures.agent, "resolved_framework", return_value=("current", pkg)):
            for pilot in analysis["pilot_tasks"]:
                with self.subTest(operation=pilot["operation"]):
                    self.assertEqual(pilot["editor_successes"], 2)
                    task = catalog[pilot["catalog_task"]]
                    self.assertEqual(task["skill"], pilot["skill"])
                    self.assertIn(pilot["action"], {a["entry"] for a in task["execution"]["adapters"]
                                                   if a["kind"] == "agent-action" and a["relation"] == "direct"})
                    skills, expected = fixtures.agent.expected_routes(pilot["prompt"], pkg, self.db)
                    self.assertIn(pilot["skill"], skills)
                    self.assertIn((pilot["skill"], pilot["action"]), expected)
