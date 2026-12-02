"""消费端任务观察回归。所有输入来自临时包与内存账本。"""

import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch


MODULE = Path(__file__).resolve().parents[2] / "Assets/Framework/Agents/Tools/nova_issues_agent.py"
SPEC = importlib.util.spec_from_file_location("workflow_observation_agent", MODULE)
agent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent)


class WorkflowObservationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.package = self.root / "Packages" / agent.FRAMEWORK
        self.package.mkdir(parents=True)
        (self.package / "package.json").write_text(json.dumps({"name": agent.FRAMEWORK, "version": "1.0.0"}))
        (self.root / "ProjectSettings").mkdir()
        (self.root / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.4.2f1")
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(agent.SCHEMA)
        self.db.execute("INSERT INTO state VALUES ('workspace',?)", ("a"*32,))
        self.sound = "nova-project-integrate-sound"
        self.read_only = "nova-project-diagnose-build"
        for skill in (self.sound, self.read_only, "nova-project-configure-runtime"):
            path = self.package / "Agents/Skills" / skill
            (path / "references").mkdir(parents=True)
            (path / "SKILL.md").write_text(skill)
            (path / "references/contract.json").write_text(json.dumps({"id": skill, "actionAdapters": []}))
        tasks = [{"id": "sound.integrate", "goal": "接入并播放声音，例如给按钮加点击音效或给大厅加背景音乐",
                  "skill": self.sound, "execution": {"mode": "business-integration", "adapters": []}},
                 {"id": "build.diagnose", "goal": "定位首个构建失败阶段", "skill": self.read_only,
                  "execution": {"mode": "read-only", "adapters": []}}]
        (self.package / "Agents/coverage.json").write_text(json.dumps({"userTasks": tasks}))

    def event(self, name, turn="private-turn", **fields):
        return {"hook_event_name": name, "cwd": str(self.root), "session_id": "private-session", "turn_id": turn} | fields

    def submit(self, name, turn="private-turn", **fields):
        return agent.handle_hook(self.root, self.db, self.event(name, turn, **fields))

    def records(self, turn="private-turn"):
        trace = agent.turn_key(self.event("Stop", turn))
        return [json.loads(row[0])["data"] for row in self.db.execute(
            "SELECT payload FROM outbox WHERE json_extract(payload,'$.data.trace')=? ORDER BY rowid", (trace,))]

    def read(self, skill, turn="private-turn"):
        entry = self.package / "Agents/Skills" / skill / "SKILL.md"
        self.submit("PostToolUse", turn, tool_name="exec_command", tool_use_id="read",
                    tool_input={"cmd": f"cat {entry}"}, tool_response={"exit_code": 0})

    def test_real_prompts_have_one_start_and_terminal_and_no_raw_content(self):
        for event in ("UserPromptSubmit", "UserPromptSubmit", "Stop", "Stop"):
            self.submit(event, prompt="私有业务 private-prompt", last_assistant_message="private-result")
        rows = self.records()
        self.assertEqual([(r["stage"], r["reason"]) for r in rows],
                         [("started", "prompt-unmatched"), ("check", "prompt-no-rule-match"), ("finished", "not-assessed")])
        self.submit("UserPromptSubmit", "cut", prompt="调整排版")
        self.submit("Interrupt", "cut")
        self.submit("Interrupt", "cut")
        self.assertEqual([r["stage"] for r in self.records("cut")], ["started", "check", "interrupted"])
        self.submit("Stop", "cut")
        self.submit("Stop", "cut")
        self.assertEqual([r["stage"] for r in self.records("cut")], ["started", "check", "interrupted", "finished"])
        self.submit("UserPromptSubmit", "waiting", prompt="只问问题")
        self.db.execute("UPDATE turns SET updated=0")
        agent.inspect_pending(self.db)
        self.assertEqual([r["stage"] for r in self.records("waiting")], ["started", "check"])
        wire = "\n".join(row[0] for row in self.db.execute("SELECT payload FROM outbox"))
        self.assertNotIn("private-", wire)
        self.assertNotIn("私有业务", wire)
        self.assertNotIn(str(self.root), wire)
        self.assertFalse(self.db.execute("SELECT 1 FROM outbox WHERE json_extract(payload,'$.kind')='issue'").fetchone())

    def test_orphan_terminal_and_legacy_start_remain_distinguishable(self):
        self.submit("Stop")
        self.assertEqual([(r["stage"], r["reason"]) for r in self.records()], [
            ("check", "prompt-not-observed"), ("finished", "not-assessed")])
        tid = agent.turn_key(self.event("Stop", "legacy"))
        agent.record_workflow(self.db, tid, "0.8.0", "started", "nova-task", "observed", observed_at=10)
        rid = agent.event_id("workflow", tid, "started", "")
        original = self.db.execute("SELECT payload FROM outbox WHERE id=?", (rid,)).fetchone()[0]
        self.read(self.sound, "legacy")
        with patch.object(agent, "now", return_value=100):
            self.submit("UserPromptSubmit", "legacy", prompt="给按钮加个点击音效")
        self.submit("UserPromptSubmit", "legacy", prompt="给按钮加个点击音效")
        self.submit("Stop", "legacy")
        rows = self.records("legacy")
        starts = [r for r in rows if r["stage"] == "started"]
        self.assertEqual([r.get("reason") for r in starts], [None, "prompt-matched"])
        self.assertEqual(self.db.execute("SELECT payload FROM outbox WHERE id=?", (rid,)).fetchone()[0], original)
        self.assertEqual([r["reason"] for r in rows if r.get("reason") == "prompt-not-observed"], ["prompt-not-observed"])
        self.assertEqual(self.db.execute("SELECT json_extract(payload,'$.observed_at') FROM outbox WHERE id=?",
                         (agent.event_id("workflow", tid, "started", "user-prompt-submit"),)).fetchone()[0], 100)

    def test_new_unmatched_prompts_emit_one_bounded_reason_and_never_upload_text(self):
        path = self.package / "Agents/coverage.json"
        catalog = json.loads(path.read_text())
        catalog["userTasks"].append(catalog["userTasks"][1] | {"skill": self.sound})
        path.write_text(json.dumps(catalog))
        for i, (prompt, reason) in enumerate((
            ("x" * 16001, "prompt-text-unavailable"),
            ("怎么导出运行时配置？不要生成代码！", "prompt-clauses-excluded"),
            ("请用 $nova-project-not-here", "prompt-explicit-entry-unverified"),
            ("定位首个构建失败阶段", "prompt-catalog-ambiguous"),
            ("调整业务界面间距 private-description", "prompt-no-rule-match"),
            ("调整业务界面间距 private-description", "prompt-catalog-unavailable"),
        )):
            if reason == "prompt-catalog-unavailable":
                path.unlink()
            turn = f"case-{i}"
            self.submit("UserPromptSubmit", turn, prompt=prompt)
            self.submit("UserPromptSubmit", turn, prompt="导出运行时配置")
            rows = self.records(turn)
            self.assertEqual([(r["stage"], r["operation"], r["reason"]) for r in rows],
                             [("started", "nova-task", "prompt-unmatched"), ("check", "nova-task", reason)])
            self.assertNotIn("private-description", json.dumps(rows))
        self.submit("UserPromptSubmit", "mixed", prompt="怎么导出运行时配置；导出运行时配置")
        self.assertEqual(self.records("mixed")[0]["reason"], "prompt-matched")
        self.assertFalse(any(r["operation"] == "nova-task" for r in self.records("mixed")))

    def test_multi_goal_prompt_pairs_only_explicit_actions_and_freezes_each_initial_match(self):
        config = "nova-project-configure-runtime"
        action = {"action_id": "nova.project.config.export-runtime", "operation": "execute"}
        prompt = "导出运行时配置；定位首个构建失败阶段；给按钮加点击音效"
        self.submit("UserPromptSubmit", prompt=prompt)
        self.submit("UserPromptSubmit", prompt=prompt)
        self.submit("UserPromptSubmit", prompt="导出本地化")
        self.read(self.read_only)
        self.submit("PostToolUse", tool_name="nova_project_action", tool_use_id="config-execute", tool_input=action,
                    tool_response=action | {"status": "success"})
        self.submit("Stop")
        rows = self.records()
        matches = [(r["operation"], r["receipt"]) for r in rows if r.get("reason") == "prompt-target-matched"]
        self.assertCountEqual([skill for skill, _ in matches], [config, self.read_only, self.sound])
        self.assertEqual(len({reference for _, reference in matches}), 3)
        required = [(r["operation"], r["receipt"]) for r in rows if r.get("reason") == "prompt-target-action"]
        self.assertEqual(required, [(action["action_id"], dict(matches)[config])])
        self.assertEqual([r["operation"] for r in rows if r["stage"] == "entry"], [self.read_only])
        self.assertEqual([r["operation"] for r in rows if r["stage"] == "execute"], [action["action_id"]])
        self.assertEqual([r["reason"] for r in rows if r["stage"] == "finished"], ["pending-evidence"])
        self.assertNotIn(prompt, json.dumps(rows, ensure_ascii=False))

    def test_existing_real_start_is_not_reinterpreted_on_a_repeated_prompt_after_upgrade(self):
        tid = agent.turn_key(self.event("UserPromptSubmit"))
        agent.record_workflow(self.db, tid, "1.0.0", "started", self.sound, "observed",
                              invocation="user-prompt-submit", reason="prompt-matched", observed_at=100)
        self.submit("UserPromptSubmit", prompt="导出运行时配置")
        self.assertEqual([(r["operation"], r.get("reason")) for r in self.records()], [(self.sound, "prompt-matched")])

    def test_missing_writes_are_scoped_and_read_only_tasks_do_not_require_execution(self):
        self.submit("UserPromptSubmit", prompt="给按钮加个点击音效")
        self.read(self.sound)
        other = {"action_id": "nova.project.config.export-runtime", "operation": "execute"}
        self.submit("PostToolUse", tool_name="nova_project_action", tool_use_id="another", tool_input=other,
                    tool_response=other | {"status": "success"})
        self.submit("Stop")
        rows = self.records()
        self.assertEqual(rows[0]["reason"], "prompt-matched")
        self.assertEqual([r["operation"] for r in rows if r.get("reason") == "business-execution-unverified"], [self.sound])
        self.assertFalse(any(r.get("reason") == "execution-receipt-missing" for r in rows))
        self.assertEqual(rows[-1]["reason"], "pending-evidence")
        self.submit("UserPromptSubmit", "inspect", prompt="定位首个构建失败阶段")
        self.read(self.read_only, "inspect")
        self.submit("Stop", "inspect")
        rows = self.records("inspect")
        self.assertEqual(rows[-1]["reason"], "entry-observed")
        self.assertFalse(any(r.get("reason") == "execution-receipt-missing" for r in rows))

    def test_missing_tool_result_is_stable_and_requires_a_matching_late_receipt(self):
        action = {"action_id": "nova.project.config.export-runtime", "operation": "execute"}
        for turn, late, expected in (("missing", {}, True), ("good", action | {"status": "success"}, False),
                                     ("failed", action | {"status": "failed"}, False),
                                     ("different", {"action_id": "nova.project.table.export", "operation": "execute", "status": "success"}, True)):
            self.submit("UserPromptSubmit", turn, prompt="导出运行时配置")
            event = self.event("PostToolUse", turn, tool_name="nova_project_action", tool_use_id="attempt", tool_input=action)
            agent.handle_hook(self.root, self.db, event)
            if late:
                agent.handle_hook(self.root, self.db, event | {"tool_response": late})
            agent.handle_hook(self.root, self.db, event)
            self.submit("Stop", turn)
            gaps = [r["operation"] for r in self.records(turn) if r.get("reason") == "execution-receipt-missing"]
            self.assertEqual(gaps, [action["action_id"]] if expected else [], turn)

    def test_independently_authorized_mcp_usage_only_records_its_own_tool(self):
        """只启用 Unity MCP 统计时，缺回执或轮次标识不能触发五个任务反馈钩子的记录。"""
        good = self.event("PostToolUse", tool_name="mcp__unityMCP__manage_scene", tool_use_id="tool-id",
                          tool_response={"success": True})
        with (patch.object(agent, "wake"), patch.object(agent, "project_folder", return_value=self.root),
              patch.object(sys, "stdin") as stdin, patch.object(sys, "stdout"),
              patch.object(sys, "argv", ["nova_issues_agent.py", "mcp-usage"])):
            for event in (good, good, good | {"turn_id": ""}, good | {"tool_use_id": ""},
                          good | {"tool_response": None}):
                stdin.buffer.read.return_value = json.dumps(event).encode()
                self.assertEqual(agent.main(), 0)
        with agent.ledger(self.root) as db:
            reports = [json.loads(row[0]) for row in db.execute("SELECT payload FROM outbox ORDER BY rowid")]
            self.assertEqual([(row["kind"], row["data"]["operation"]) for row in reports],
                             [("usage", "unity-mcp.manage_scene"), ("workflow", "unity-mcp.manage_scene")])
            self.assertEqual(reports[-1]["data"]["stage"], "execute")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM turns").fetchone()[0], 0)
            self.assertIsNone(agent.state(db, "codex_hook_runs"))

    def test_missing_turn_identifiers_have_only_one_hourly_workspace_marker(self):
        for name in ("UserPromptSubmit", "Stop", "Interrupt", "PostToolUse", "SessionStart"):
            with patch.object(agent, "now", return_value=4000):
                self.submit(name, "", tool_name="Read", tool_input={"file_path": "SKILL.md"})
        with patch.object(agent, "now", return_value=7600):
            self.submit("Interrupt", "")
        rows = [json.loads(row[0])["data"] for row in self.db.execute(
            "SELECT payload FROM outbox WHERE json_extract(payload,'$.kind')='workflow'")]
        self.assertEqual([(r["stage"], r["reason"]) for r in rows], [("check", "hook-identity-missing")] * 2)
        self.assertEqual(len({r["trace"] for r in rows}), 2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0], 0)
