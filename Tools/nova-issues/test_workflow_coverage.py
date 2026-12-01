"""通过本地维护 API 核验按工作区归属的协作证据。"""

import time
import unittest
import uuid

import test_nova_issues as fixtures


class WorkflowCoverageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.IssuesTest.setUpClass()

    def setUp(self):
        self.service = fixtures.IssuesTest()
        self.service.setUp()
        self.addCleanup(self.service.doCleanups)
        self.session = self.service.login()
        self.stamp = int(time.time()) - 60
        self.first = uuid.uuid4().hex
        self.second = uuid.uuid4().hex
        self.path = "/api/maintainer/projects/project-a/workflow"

    def report(self, workspace, kind, data, at=None):
        event = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace, "kind": kind,
                 "observed_at": self.stamp if at is None else at, "data": data}
        status, body, _ = self.service.ingest(event)
        self.assertEqual((status, body.get("accepted")), (201, True), body)
        return event

    def stage(self, trace, stage, reason=None, *, operation="nova-task", outcome="observed",
              workspace=None, source="codex", at=None):
        data = {"trace": trace, "stage": stage, "framework": "1.0", "source": source,
                "operation": operation, "outcome": outcome}
        if reason:
            data["reason"] = reason
        return self.report(workspace or self.first, "workflow", data, at)

    def page(self, query=""):
        status, body, _ = self.service.http(self.path + query, headers=self.session)
        self.assertEqual(status, 200, body)
        return body

    def test_observed_prompts_orphan_receipts_and_late_starts_across_workspaces(self):
        a, b, c, d, old, orphan, identity, past = [uuid.uuid4().hex for _ in range(8)]
        self.stage(a, "started")
        start = self.stage(a, "started", "prompt-unmatched")
        self.assertEqual(self.service.ingest(start)[0], 200)
        self.stage(a, "started", "prompt-unmatched")
        self.stage(a, "finished", "not-assessed")
        self.stage(a, "execute", source="editor", outcome="success")
        self.stage(a, "started", "prompt-matched", workspace=self.second)
        self.stage(a, "entry", workspace=self.second)
        self.stage(a, "interrupted", "expired", operation="nova.project.job", outcome="cancelled", workspace=self.second)
        self.stage(b, "started", "prompt-matched")
        self.stage(b, "check", "execution-receipt-missing", operation="nova.project.missing")
        self.stage(b, "execute", operation="nova.project.ran", outcome="failed")
        self.stage(b, "finished", "pending-evidence")
        self.stage(c, "check", "prompt-not-observed")
        self.stage(c, "interrupted", outcome="cancelled")
        self.stage(c, "started", "prompt-matched", at=self.stamp - 10)
        self.stage(d, "started", "prompt-matched")
        self.stage(d, "check", "execution-receipt-missing", operation="nova.project.ran", at=self.stamp - 10)
        self.stage(d, "execute", operation="nova.project.ran", outcome="executed")
        self.stage(d, "finished", "pending-evidence")
        self.stage(old, "started")
        self.stage(old, "finished", "entry-observed")
        self.stage(orphan, "check", "prompt-not-observed")
        self.stage(orphan, "finished", "not-assessed")
        self.stage(identity, "check", "hook-identity-missing")
        self.stage(uuid.uuid4().hex, "check", "hook-identity-missing", operation="nova.project.other", at=self.stamp + 5)
        self.stage(past, "started", "prompt-matched", at=self.stamp - 31 * 86400)
        self.stage(past, "finished", "execution-observed")
        self.stage(uuid.uuid4().hex, "started", "prompt-matched", source="release")
        self.stage(uuid.uuid4().hex, "started", "prompt-matched", at=self.stamp + 3600)

        first_page = self.page("?page=1&page_size=10")
        coverage = first_page["coverage"]
        self.assertEqual(coverage["through"] - coverage["since"], coverage["days"] * 86400)
        self.assertEqual(coverage["days"], 30)
        self.assertEqual(coverage["counts"], {"prompts": 5, "unmatched": 1, "missing_terminal": 1,
                         "pending_evidence": 2, "missing_execution_receipt": 2, "with_execution": 2,
                         "entry_only": 1, "interrupted": 1, "not_assessed": 1, "legacy_starts": 1,
                         "missing_prompt": 1, "terminal_without_start": 2})
        self.assertEqual(coverage["last_identity_gap_at"], self.stamp)
        workspaces = {row["workspace"]: row for row in coverage["workspaces"]}
        self.assertEqual((workspaces[self.first]["counts"]["prompts"], workspaces[self.second]["counts"]["prompts"]), (4, 1))
        self.assertIsNone(workspaces[self.second]["last_identity_gap_at"])
        self.assertIsNone(workspaces[self.first]["snapshot"])
        self.assertEqual(len(first_page["workflow"]), 10)
        self.assertGreater(first_page["pagination"]["total"], 10)
        self.assertNotIn("coverage", self.page("?page=2&page_size=10"))
        detail = self.page("?trace=" + a)
        self.assertNotIn("coverage", detail)
        self.assertEqual({row["workspace"] for row in detail["workflow"]}, {self.first, self.second})
        scoped = self.page(f"?trace={a}&workspace={self.second}&as_of={coverage['through']}")
        self.assertEqual({row["workspace"] for row in scoped["workflow"]}, {self.second})
        self.assertEqual(len(scoped["workflow"]), 3)
        for gap, expected in (("unmatched", {(self.first, a, "nova-task")}),
                              ("missing_terminal", {(self.second, a, "nova-task")}),
                              ("missing_execution_receipt", {(self.first, b, "nova.project.missing"),
                                                             (self.first, d, "nova.project.ran")})):
            result = self.page(f"?gap={gap}&as_of={coverage['through']}")
            self.assertEqual(result["pagination"]["total"], coverage["counts"][gap])
            self.assertEqual({(row["workspace"], row["trace"], row["operation"]) for row in result["gaps"]}, expected)
            self.assertTrue(all(row["observed_at"] == self.stamp for row in result["gaps"]))
        rows, pagination = self.service.database.list_workflow("project-a", a, (1, 10))
        self.assertEqual((rows, pagination["total"]), (detail["workflow"], detail["pagination"]["total"]))

    def test_empty_project_registered_legacy_and_old_workspaces_remain_visible(self):
        self.assertEqual(self.service.http(self.path)[0], 401)
        blank = self.page()["coverage"]
        self.assertEqual(blank["workspaces"], [])
        self.assertFalse(any(blank["counts"].values()))
        self.assertIsNone(blank["last_identity_gap_at"])
        registered = uuid.uuid4().hex
        historical = uuid.uuid4().hex
        with self.service.database.connect() as db:
            db.execute("INSERT INTO automatic_workspaces VALUES (?,?,?)", (registered, "project-a", "hash"))
            db.execute("INSERT INTO archived_actions VALUES (?,?,?)", ("project-a", historical, uuid.uuid4().hex))
        snapshot = {"framework": "1.0", "unity": "6000.4", "packages": [], "tools": {}, "coverage": {}}
        old_stamp = self.stamp - 45 * 86400
        current = dict(snapshot, point_in_time=True, codex_hook_review="disabled", codex_hook_script="current")
        self.report(self.first, "snapshot", current)
        self.report(self.first, "snapshot", dict(current, codex_hook_review="ready"), self.stamp + 5)
        self.report(self.first, "snapshot", dict(current, codex_hook_review="unknown", codex_hook_script="unknown"), self.stamp + 1)
        self.report(self.first, "snapshot", dict(current, codex_hook_review="ready", codex_hook_script="outdated"), old_stamp)
        self.report(self.second, "snapshot", snapshot, old_stamp)
        coverage = self.page()["coverage"]
        workspaces = {row["workspace"]: row for row in coverage["workspaces"]}
        self.assertEqual(set(workspaces), {self.first, self.second, registered, historical})
        self.assertEqual(workspaces[self.first]["snapshot"],
                         {"observed_at": self.stamp + 5, "review": "ready", "script": "current"})
        self.assertEqual(workspaces[self.first]["last_limited_snapshot"],
                         {"observed_at": self.stamp, "review": "disabled", "script": "current"})
        self.assertEqual(workspaces[self.second]["snapshot"], {"observed_at": old_stamp, "review": None, "script": None})
        self.assertIsNone(workspaces[self.second]["last_limited_snapshot"])
        self.assertLess(old_stamp, coverage["since"])
        for workspace in (registered, historical):
            self.assertIsNone(workspaces[workspace]["snapshot"])
        self.assertFalse(any(coverage["counts"].values()))

    def test_gap_pages_use_original_window_and_drill_down_to_the_same_workspace(self):
        frozen = self.stamp
        traces = [uuid.uuid4().hex for _ in range(13)]
        for index, trace in enumerate(traces):
            self.stage(trace, "started", "prompt-matched", operation="nova-project-integrate-table", at=frozen - index)
        self.stage(traces[0], "started", "prompt-matched", workspace=self.second, at=frozen - 30)
        self.stage(traces[1], "finished", "entry-observed", at=frozen + 1)
        self.stage(uuid.uuid4().hex, "started", "prompt-matched", at=frozen - 30 * 86400 - 1)
        self.stage(uuid.uuid4().hex, "started", "prompt-unmatched", at=frozen + 1)
        base = f"?gap=missing_terminal&as_of={frozen}&page_size=10"
        first = self.page(base)
        second = self.page(base + "&page=2")
        self.assertEqual(first["pagination"], {"page": 1, "page_size": 10, "total": 14})
        self.assertEqual(second["pagination"], {"page": 2, "page_size": 10, "total": 14})
        self.assertEqual(self.page(base + "&page=99"), second)
        combined = first["gaps"] + second["gaps"]
        self.assertEqual(len({(row["trace"], row["workspace"]) for row in combined}), 14)
        self.assertIn("Nova 接入数据表", first["gaps"][0]["description"])
        self.assertEqual(self.page(f"?as_of={frozen}")["coverage"]["counts"]["missing_terminal"], len(combined))
        self.assertEqual(self.page(base + "&workspace=" + self.second)["pagination"]["total"], 1)
        self.assertEqual(self.page(f"?trace={traces[1]}&workspace={self.first}&as_of={frozen}")["pagination"]["total"], 1)
        self.assertEqual(self.page(f"?trace={traces[1]}&workspace={self.first}")["pagination"]["total"], 2)
        # 迟到上报使用原始采样时间，与窗口截止后真正发生的记录分别处理。
        self.stage(traces[2], "finished", "not-assessed", at=frozen)
        self.assertEqual(self.page(base)["pagination"]["total"], 13)
        for invalid in ("gap=other", "as_of=0", "as_of=no", f"as_of={frozen + 86400}", "workspace=not-valid",
                        "gap=missing_terminal&trace=" + traces[0]):
            self.assertEqual(self.service.http(self.path + "?" + invalid, headers=self.session)[0], 400)

    def test_receipt_gap_at_stop_survives_same_named_calls_and_reverse_delivery(self):
        """同名操作每次调用可以有自己的回执；同秒反序补传也保留收尾看到的缺口。"""
        operation = "nova.project.config.export-runtime"
        for gap_first in (False, True):
            trace = uuid.uuid4().hex
            self.stage(trace, "started", "prompt-matched", at=self.stamp - 1)
            check = ("check", "execution-receipt-missing", "observed")
            executed = ("execute", None, "executed")
            for stage, reason, outcome in ((check, executed) if gap_first else (executed, check)):
                self.stage(trace, stage, reason, outcome=outcome, operation=operation)
            self.stage(trace, "finished", "pending-evidence")
            # 同秒先中断再恢复收尾，网络先送达 finished；晚到的 Interrupt 不应覆盖它。
            self.stage(trace, "interrupted", outcome="cancelled")
        other = uuid.uuid4().hex
        self.stage(other, "started", "prompt-matched")
        self.stage(other, "check", "business-execution-unverified", operation="nova-project-integrate-table")
        self.stage(other, "finished", "pending-evidence")
        counts = self.page()["coverage"]["counts"]
        self.assertEqual((counts["missing_execution_receipt"], counts["with_execution"], counts["pending_evidence"],
                          counts["interrupted"]), (2, 2, 3, 0))
        rows = self.page("?gap=missing_execution_receipt")["gaps"]
        self.assertEqual([row["operation"] for row in rows], [operation, operation])
        self.assertNotIn(other, {row["trace"] for row in rows})
