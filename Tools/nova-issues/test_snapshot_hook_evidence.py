"""核对钩子原因从上报到维护详情的原样传递和新旧快照兼容。"""

import time
import unittest
import uuid

from protocol import HOOK_EVENTS, InvalidInput, validate_snapshot
import test_nova_issues as fixtures


class SnapshotHookEvidenceTest(unittest.TestCase):
    base = {"framework": "0.7.21", "unity": "6000.4.2f1", "packages": [], "tools": {}, "coverage": {},
            "point_in_time": True}
    pending = {"codex_hooks": "pending", "codex_hook_counts": {"added": 0, "expected": 6}}

    def test_delivery_replays_evidence_without_backfilling_other_samples(self):
        """同工作区原因改变即标出变化，离线补传与重送保留原编号和现场原因。"""
        fixtures.IssuesTest.setUpClass()
        service = fixtures.IssuesTest()
        service.setUp()
        self.addCleanup(service.doCleanups)
        self.assertIs(service.http("/health")[1]["snapshot_hook_evidence"], True)
        workspace = uuid.uuid4().hex
        now = int(time.time()) - 60
        first = {"config": "missing_file", "prepare": "no_repository", "review": "definitions_incomplete"}
        second = {**first, "prepare": "config_tracked"}
        checks = {**dict.fromkeys(HOOK_EVENTS, "verified"), "UnityMcp": "script_digest_mismatch"}
        samples = [
            self.base | self.pending,
            self.base | self.pending | {"codex_hook_review": "unknown", "codex_hook_evidence": first},
            self.base | self.pending | {"codex_hook_review": "unknown", "codex_hook_evidence": second},
            self.base | {"codex_hooks": "incomplete", "codex_hook_counts": {"added": 5, "expected": 6},
                         "codex_hook_evidence": {"config": "ready", "prepare": "current", **checks}},
            self.base | {"codex_hook_evidence": {"config": "access_denied", "prepare": "not_observed"}},
        ]
        events = [{"version": 1, "kind": "snapshot", "observed_at": now + i, "workspace": workspace,
                   "id": uuid.uuid4().hex, "data": sample} for i, sample in enumerate(samples)]
        for event in reversed(events):
            self.assertEqual(service.ingest(event)[0], 201)
        self.assertEqual(service.ingest(events[1])[1]["id"], events[1]["id"])
        path = "/api/maintainer/projects/project-a"
        session = service.login()
        for route in (path, path + "/snapshots"):
            with self.subTest(route=route):
                status, result, _ = service.http(route, headers=session)
                self.assertEqual(status, 200)
                rows = list(reversed(result["snapshots"]))
                self.assertEqual([row["data"] for row in rows], samples)
                self.assertEqual([row["id"] for row in rows], [event["id"] for event in events])
                self.assertEqual(rows[2]["changed_fields"], ["hooks"])

    def test_rejects_unbounded_values_and_evidence_count_contradictions(self):
        """排除夹带的自由文本、未采集原因以及与实际观察不符的状态和数量。"""
        ready = dict.fromkeys(HOOK_EVENTS, "verified") | {"config": "ready", "prepare": "current"}
        pending = self.base | self.pending
        unreadable = {"config": "io_error", "prepare": "io_error"}
        invalid = (
            pending | {"codex_hook_evidence": {"config": "missing_file"}},
            pending | {"codex_hook_evidence": {"config": "invalid_shape", "prepare": "invalid_config"}},
            self.base | {"codex_hook_evidence": {"config": "missing_file", "prepare": "no_repository"}},
            pending | {"codex_hook_evidence": {"config": "missing_file", "prepare": "custom_config", "note": "raw"}},
            pending | {"codex_hook_evidence": {"config": "missing_file", "prepare": "current", "review": "/tmp/raw"}},
            pending | {"codex_hook_review": "ready", "codex_hook_evidence": {
                "config": "missing_file", "prepare": "current", "review": "probe_timeout"}},
            self.base | {"codex_hook_evidence": unreadable | {"UserPromptSubmit": "verified"}},
            pending | {"codex_hook_evidence": ready},
            self.base | {"codex_hook_evidence": {key: value for key, value in ready.items() if key != "Stop"}},
            {key: value for key, value in self.base.items() if key != "point_in_time"} | {"codex_hook_evidence": unreadable},
        )
        for sample in invalid:
            with self.subTest(sample=sample), self.assertRaises(InvalidInput):
                validate_snapshot(sample)
