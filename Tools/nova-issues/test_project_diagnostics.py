"""通过隔离的环回 HTTP 服务验证第三方维护者能复查的项目实施证据。"""

import time
import unittest
import uuid

import test_nova_issues as fixtures
from project_diagnostics import read_project_diagnostics


class ProjectDiagnosticsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.IssuesTest.setUpClass()

    def setUp(self):
        self.service = fixtures.IssuesTest()
        self.service.setUp()
        self.addCleanup(self.service.doCleanups)
        self.session = self.service.login()
        self.stamp = int(time.time()) - 120
        self.a, self.b = uuid.uuid4().hex, uuid.uuid4().hex

    def report(self, kind, fields, *, version="1.0.0", workspace=None, at=None, project="project-a", token=None):
        event = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace or self.a,
                 "observed_at": self.stamp if at is None else at, "kind": kind, "data": {"framework": version, **fields}}
        status, body, _ = self.service.ingest(event, project, token)
        self.assertEqual(status, 201, body)
        return event

    def workflow(self, trace, stage, *, source="codex", reason=None, operation="nova-task", outcome="observed", **rest):
        data = {"trace": trace, "source": source, "stage": stage, "operation": operation, "outcome": outcome}
        if reason:
            data["reason"] = reason
        return self.report("workflow", data, **rest)

    def read_project(self, project):
        with self.service.database.connect() as db:
            db.execute("BEGIN")
            return read_project_diagnostics(db, project, self.stamp + 60)

    def diagnostics(self):
        body = self.read_project("project-a")
        self.assertEqual(body["through"] - body["since"], 30 * 86400)
        self.assertEqual(body["project"], {"id": "project-a", "name": "项目甲"})
        return body, {(g["workspace"], g["framework"]): {c["key"]: c for c in g["checks"]} for g in body["workspaces"]}

    def test_unknown_project_workspaces_and_old_evidence(self):
        self.assertIsNone(self.read_project("no-project"))
        empty, profiles = self.diagnostics()
        self.assertEqual(profiles, {})
        self.assertEqual(empty["checks"][0]["status"], "unknown")
        self.assertEqual([c["key"] for c in empty["conclusions"]], ["no-reports"])
        with self.service.database.connect() as db:
            db.execute("INSERT INTO automatic_workspaces VALUES (?,?,?)", (self.a, "project-a", "hash"))
        snap = {"unity": "6000.4", "packages": [], "tools": {}, "coverage": {}}
        self.report("snapshot", snap, at=self.stamp - 31 * 86400)
        self.report("snapshot", snap | {"codex_hooks": "pending", "codex_hook_counts": {"added": 0, "expected": 6}},
                    version="0.9.0", workspace=self.b)
        self.report("task", {"unity": "6000.4"}, version="0.9.0", workspace=self.b)
        result, profiles = self.diagnostics()
        self.assertNotIn("hooks", [c["key"] for c in result["conclusions"]])
        self.assertEqual(set(profiles), {(self.a, "unknown"), (self.b, "0.9.0")})
        stale = profiles[self.a, "unknown"]
        self.assertIsNone(stale["callback"]["observed_at"])
        self.assertEqual(stale["review"]["status"], "unknown")
        old = profiles[self.b, "0.9.0"]
        self.assertIn("0/6", old["hooks"]["evidence"])
        self.assertIn("没有逐项原因", old["hooks"]["evidence"])
        self.assertEqual((old["review"]["status"], old["starts"]["status"]), ("unknown", "unknown"))
        self.assertIn("旧版任务", old["starts"]["evidence"])

    def test_version_scoped_tasks_actions_upgrades_and_no_cross_workspace_attribution(self):
        v2 = "2.0.0"
        trace = uuid.uuid4().hex
        self.workflow(trace, "started", reason="prompt-matched")
        self.workflow(trace, "started", reason="prompt-matched")
        self.workflow(trace, "entry", operation="nova-project-integrate-table")
        self.workflow(trace, "lookup", operation="nova-reference")
        self.workflow(trace, "execute", operation="table.inspect", outcome="failed")
        self.workflow(trace, "check", reason="execution-receipt-missing", operation="table.export")
        self.workflow(trace, "finished", reason="entry-observed", version=v2)
        self.workflow(trace, "started", reason="prompt-unmatched", workspace=self.b)
        self.workflow(trace, "finished", reason="not-assessed", workspace=self.b)
        action = {"entry": "action", "module": "config", "operation": "nova.project.config.export-runtime",
                  "action_operation": uuid.uuid4().hex, "outcome": "success"}
        self.report("usage", action | {"source": "codex"})
        self.report("usage", action | {"source": "editor"})
        self.report("usage", action | {"source": "editor", "driver": "editor"}, version=v2)
        self.report("usage", action | {"source": "editor"}, workspace=self.b)
        tool = {"unity": "6000.4", "stage": "config-export", "outcome": "success"}
        self.report("implementation", tool | {"parent_action_operation": action["action_operation"]}, version=v2)
        self.report("implementation", tool, workspace=self.b)
        self.report("implementation", {"unity": "6000.4", "stage": "editor-module", "outcome": "success",
                                      "step": "table", "calls": 300}, version=v2)
        self.report("usage", {"module": "table", "operation": "nova-project-integrate-table", "entry": "skill",
                              "source": "codex", "outcome": "executed"}, version=v2)
        self.report("usage", {"module": "unity-mcp", "operation": "unity-mcp.read", "entry": "unity-mcp",
                              "source": "codex", "outcome": "failed"}, version=v2)
        self.report("usage", {"module": "table", "operation": "table.inspect", "entry": "nova-cli",
                              "source": "codex", "outcome": "executed"}, version=v2)
        upgrade = {"trace": uuid.uuid4().hex, "stage": "upgrade", "operation": "framework-compilation", "outcome": "failed",
                   "previous_version": "1.0.0", "target_version": "9.0.0", "source": "editor"}
        self.report("workflow", upgrade, version="9.0.0")
        self.report("workflow", upgrade | {"target_version": v2, "operation": "framework-loaded", "outcome": "success"}, version=v2)
        before, groups = self.diagnostics()
        self.assertEqual(before, self.diagnostics()[0])
        old, new = groups[self.a, "1.0.0"], groups[self.a, v2]
        peer = groups[self.b, "1.0.0"]
        self.assertNotIn((self.a, "9.0.0"), groups)
        self.assertIn("1 轮缺终态", old["terminals"]["evidence"])
        self.assertIn("1 轮只有终态", new["terminals"]["evidence"])
        self.assertIn("未匹配入口 1 轮", peer["starts"]["evidence"])
        self.assertEqual(peer["starts"]["status"], "observed")
        self.assertIn("1 轮有终态", peer["terminals"]["evidence"])
        self.assertEqual(old["action"]["status"], "unobserved")
        self.assertIn("Codex 1 条", new["action"]["evidence"])
        self.assertIn("成功 1 条", new["action"]["evidence"])
        self.assertIn("1.0.0、2.0.0", new["action-version"]["evidence"])
        self.assertEqual((old["entry"]["status"], old["lookup"]["status"], old["execution"]["status"],
                          old["execution-gap"]["status"]), ("observed", "observed", "observed", "limited"))
        self.assertEqual(new["lookup"]["status"], "unobserved")
        self.assertIn("发起方未核实 1 条", peer["action"]["evidence"])
        self.assertEqual(peer["source"]["counts"], {"legacy": 2})
        self.assertEqual(new["source"]["tool_counts"], {"codex": 1})
        for source in ("codex", "editor", "legacy"):
            route = f"/api/maintainer/usage-analysis?project=project-a&exclude_entry=play&source={source}"
            status, analysis, _ = self.service.http(route, headers=self.session)
            self.assertEqual(status, 200, analysis)
            total = sum(g["source"].get("counts", {}).get(source, 0) for g in groups.values())
            self.assertEqual(analysis["total"], total)
        loaded = {(g["workspace"], g["framework"]): g["loaded_at"] for g in before["workspaces"]}
        self.assertIsNone(loaded[self.a, "1.0.0"])
        self.assertEqual(loaded[self.a, v2], self.stamp)
        self.assertEqual(new["skill"]["status"], "observed")
        self.assertEqual(new["nova-cli"]["status"], "observed")
        self.assertIn("失败 1 条", new["unity-mcp"]["evidence"])
        self.assertEqual(new["mcp-connection"]["status"], "unknown")
        self.assertEqual((old["upgrade"]["status"], new["upgrade"]["status"]), ("limited", "observed"))
        conclusions = {c["key"]: c for c in before["conclusions"]}
        self.assertIn("codex-active", conclusions)
        self.assertNotIn("upgrade", conclusions)

    def test_all_registered_projects_listed_and_reused_identifiers_stay_project_scoped(self):
        second = self.service.database.register("project-b", "项目乙", "QA")
        empty_projects = {f"empty-{i}" for i in range(10)}
        for project in empty_projects:
            self.service.database.register(project, project, "")
        status, page, _ = self.service.http("/api/maintainer/page?view=projects", headers=self.session)
        self.assertEqual(status, 200)
        self.assertEqual({p["id"] for p in page["projects"]}, {"project-a", "project-b"} | empty_projects)

        trace = uuid.uuid4().hex
        self.workflow(trace, "started", reason="prompt-matched")
        self.workflow(trace, "finished", reason="not-assessed", project="project-b", token=second)
        action = {"entry": "action", "module": "config", "operation": "nova.project.config.export-runtime",
                  "action_operation": uuid.uuid4().hex, "outcome": "success"}
        self.report("usage", action | {"source": "codex"})
        self.report("usage", action | {"source": "editor", "driver": "editor"}, project="project-b", token=second)

        _, groups = self.diagnostics()
        first = groups[self.a, "1.0.0"]
        self.assertIn("1 轮缺终态", first["terminals"]["evidence"])
        self.assertEqual(first["source"]["counts"], {"codex": 1})
        result = self.read_project("project-b")
        self.assertEqual(result["project"]["id"], "project-b")
        self.assertEqual([(g["workspace"], g["framework"]) for g in result["workspaces"]], [(self.a, "1.0.0")])
        peer = {c["key"]: c for c in result["workspaces"][0]["checks"]}
        self.assertIn("1 轮只有终态", peer["terminals"]["evidence"])
        self.assertEqual(peer["source"]["counts"], {"editor": 1})
        empty = self.read_project("empty-0")
        self.assertEqual(empty["workspaces"], [])
        self.assertEqual(empty["checks"][0]["status"], "unknown")
        self.assertEqual(empty["conclusions"][0]["key"], "no-reports")
        self.assertNotIn("codex-active", [c["key"] for c in result["conclusions"]])

    def test_verdict_distinguishes_attribution_skill_request_and_same_turn_execution(self):
        def conclusions():
            return {c["key"]: c for c in self.diagnostics()[0]["conclusions"]}

        skill = {"module": "router", "operation": "nova-project-router", "entry": "skill",
                 "source": "codex", "outcome": "executed"}
        self.report("usage", skill)
        self.assertIn("entry-only", conclusions())
        self.report("usage", {"entry": "action", "module": "config", "operation": "nova.project.config.export-runtime",
                              "source": "editor", "outcome": "success"})
        self.assertIn("1 条缺少发起方", conclusions()["unknown-driver"]["reason"])
        started, other = uuid.uuid4().hex, uuid.uuid4().hex
        self.workflow(started, "started", reason="prompt-matched")
        self.workflow(other, "execute", operation="table.inspect", outcome="success")
        self.workflow(started, "execute", operation="table.inspect", outcome="success", workspace=self.b)
        self.workflow(started, "execute", operation="table.inspect", outcome="success", version="2.0.0")
        self.assertIn("requests-only", conclusions())
        self.workflow(started, "execute", operation="table.inspect", outcome="failed")
        self.assertIn("1 轮真实请求", conclusions()["codex-active"]["reason"])
        self.workflow(started, "check", reason="execution-receipt-missing", operation="table.export")
        self.assertEqual(next(iter(conclusions())), "execution-gap")

    def test_current_obstacle_and_recovery_stay_in_their_own_workspace_and_version(self):
        def keys():
            return [c["key"] for c in self.diagnostics()[0]["conclusions"]]

        snap = {"unity": "6000.4", "packages": [], "tools": {}, "coverage": {}, "point_in_time": True,
                "editor_framework": "1.0.0", "codex_hook_review": "disabled"}
        self.report("snapshot", snap)
        self.assertEqual(keys()[0], "review")
        newer = snap | {"editor_framework": "2.0.0", "codex_hook_review": "ready"}
        self.report("snapshot", newer, version="2.0.0", at=self.stamp)
        self.assertNotIn("review", keys())  # 两个版本在同一秒载入，不能认定哪一个仍在使用。
        self.report("snapshot", newer, version="2.0.0", at=self.stamp + 1)
        self.assertNotIn("review", keys())
        self.report("snapshot", snap, workspace=self.b, at=self.stamp + 2)
        result = self.diagnostics()[0]["conclusions"]
        self.assertEqual(result[0]["key"], "review")
        self.assertIn("1 个工作区", result[0]["reason"])
        self.report("snapshot", snap | {"codex_hook_review": "ready"}, workspace=self.b, at=self.stamp + 3)
        self.assertNotIn("review", keys())

    def test_capture_configuration_run_and_build_are_independent_with_original_times(self):
        unity = {"unity": "6000.4"}
        snapshot = dict(unity, packages=[], tools={}, coverage={"codex": "unverified"}, point_in_time=True,
                        editor_framework="1.0.0", codex_hook_review="unknown", codex_hook_script="missing",
                        codex_hooks="pending", codex_hook_counts={"added": 0, "expected": 6},
                        codex_hook_evidence={"config": "no_nova", "prepare": "custom_config", "review": "probe_timeout"})
        self.report("snapshot", snapshot, version="2.0.0")
        self.report("snapshot", snapshot | {"codex_hook_review": "ready", "codex_hook_script": "current",
                    "codex_hook_evidence": {"config": "no_nova", "prepare": "custom_config"}}, version="2.0.0", at=self.stamp + 2)
        self.report("hook_activity", {}, at=self.stamp - 10)
        self.report("implementation", unity | {"stage": "workspace", "editor_framework": "1.0.0",
                    "tools": {"config": "pending", "pipify": "configured", "plugpals": "configured"},
                    "sdk_packages": [], "sdk_configs": [], "requested_framework": "3.0.0"}, version="2.0.0")
        bundle = unity | {"stage": "bundle-build", "platform": "Android", "outcome": "failed"}
        self.report("implementation", bundle | {"outcome": "success"}, at=self.stamp + 8)
        self.report("implementation", bundle, at=self.stamp + 3)
        self.report("implementation", bundle | {"channel": "release", "mode": "prod", "step": "encrypt"},
                    at=self.stamp + 2)
        self.report("implementation", unity | {"stage": "config-export", "outcome": "success"})
        self.report("implementation", unity | {"stage": "unity-mcp-connection", "provider_version": "1.0", "state": "listening"})
        self.report("implementation", unity | {"stage": "player-build", "build_kind": "project",
                    "development": False, "platform": "iOS", "outcome": "cancelled"})
        result, groups = self.diagnostics()
        self.assertEqual(set(groups), {(self.a, "1.0.0")})
        group = groups[self.a, "1.0.0"]
        self.assertIn("已有配置", group["hooks"]["evidence"])
        self.assertEqual(group["review"]["observed_at"], self.stamp + 2)
        self.assertEqual(group["script"]["last_limited"]["observed_at"], self.stamp)
        self.assertEqual(group["callback"]["observed_at"], self.stamp - 10)
        self.assertEqual(group["starts"]["status"], "unobserved")
        self.assertEqual((group["config"]["status"], group["config-export"]["status"]), ("limited", "observed"))
        self.assertEqual((group["pipify"]["status"], group["pipify-batch"]["status"]), ("observed", "unobserved"))
        self.assertEqual((group["mcp-connection"]["status"], group["unity-mcp"]["status"]), ("observed", "unobserved"))
        self.assertEqual(group["bundle-build"]["last_limited"]["observed_at"], self.stamp + 3)
        self.assertEqual(group["bundle-build"]["status"], "limited")
        self.assertIn("Android / release / prod", group["bundle-build"]["evidence"])
        self.assertIn("encrypt", group["bundle-build"]["evidence"])
        self.assertIn("工程导出", group["player-build"]["evidence"])
        conclusions = {c["key"]: c for c in result["conclusions"]}
        self.assertIn("encrypt", conclusions["bundle-build"]["reason"])
        self.assertIn("取消", conclusions["player-build"]["reason"])
        self.assertIn("已确认反馈钩子实际运行过", conclusions["hook-ran"]["title"])
        self.assertIn("ConfigMaster 导出", conclusions["verified-work"]["reason"])
        self.assertNotIn("script", conclusions)
