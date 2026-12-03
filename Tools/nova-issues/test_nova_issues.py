"""Focused integration tests for the issue service and its local agent."""

import concurrent.futures
from contextlib import closing, contextmanager
from datetime import datetime
import errno
import gzip
import http.client
import importlib.util
import hashlib
import io
import json
import shutil
import os
from pathlib import Path
import secrets
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import urlencode
from unittest.mock import Mock, patch
import uuid

from build_usage_descriptions import FRAMEWORK_ROOT, build_descriptions, build_module_names
from database import Database, digest
from registries import REGISTRIES
from serve import (
    ACCOUNTS, SESSION_COOKIE_MAX_AGE, UNITY_USAGE_DESCRIPTIONS, USAGE_DESCRIPTIONS, USAGE_MODULES,
    Handler, NovaIssuesServer, backup, password_hash,
)


AGENT_FILE = Path(__file__).resolve().parents[2] / "Assets/Framework/Agents/Tools/nova_issues_agent.py"
SPEC = importlib.util.spec_from_file_location("nova_issues_agent_under_test", AGENT_FILE)
agent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent)
REVIEW_SPEC = importlib.util.spec_from_file_location("nova_hook_review_under_test", AGENT_FILE.with_name("nova_hook_review.py"))
hook_review = importlib.util.module_from_spec(REVIEW_SPEC)
with patch.dict(sys.modules, {"nova_issues_agent": agent}):
    REVIEW_SPEC.loader.exec_module(hook_review)


def git(root, *arguments):
    return subprocess.check_output(["git", "--no-optional-locks", *arguments], cwd=root, stderr=subprocess.DEVNULL)


class HookReviewTest(unittest.TestCase):
    def test_snapshot_uses_current_native_states_for_exactly_five_project_feedback_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            config = root / hook_review.HOOK_CONFIG
            config.parent.mkdir()
            agent_path = root / agent.WORKDIR / ("nova_issues_agent-" + "a" * 64 + ".py")
            command = f"python3 -B '{agent_path}' hook"
            handler = {"type": "command", "command": command, "statusMessage": "Nova", "timeout": 3}
            groups = {event: [{"hooks": [handler]}] for event in hook_review.EVENTS}
            groups["PostToolUse"].insert(0, {"matcher": "mcp", "hooks": [
                dict(handler, command=f"python3 -B '{agent_path}' mcp-usage")]})
            config.write_text(json.dumps({"hooks": groups}), encoding="utf-8")
            entries = hook_review.feedback_entries(root)
            self.assertEqual(len(entries), 5)
            self.assertEqual(next(entry.key for entry in entries if entry.event == "postToolUse"),
                             f"{config}:post_tool_use:1:0")
            rows = [{"eventName": entry.event, "key": entry.key, "matcher": entry.matcher,
                     "handlerType": "command", "statusMessage": "Nova", "timeoutSec": 3,
                     "currentHash": "sha256:" + "b" * 64, "trustStatus": "trusted",
                     "isManaged": False, "enabled": True} for entry in entries]
            cases = (
                ("ready", rows),
                ("disabled", [dict(row, enabled=False) for row in rows]),
                ("disabled", None),
                ("unapproved", [dict(row, trustStatus="modified") for row in rows]),
                ("disabled", [dict(rows[0], enabled=False), *rows[1:]]),
                ("unapproved", [dict(rows[0], trustStatus="modified"), *rows[1:]]),
                ("mixed", [dict(rows[0], enabled=False), dict(rows[1], trustStatus="modified"), *rows[2:]]),
                ("unknown", [dict(rows[0], trustStatus="untrusted"), *rows[2:]]),
                ("unknown", [dict(rows[0], key=rows[1]["key"]), *rows[1:]]),
                ("unknown", [dict(rows[0], command="some other hook"), *rows[1:]]),
                ("unknown", [dict(rows[0], statusMessage="different definition"), *rows[1:]]),
                ("unknown", [rows[0], *rows]),
            )
            for expected, native in cases:
                with self.subTest(expected=expected, native=native):
                    self.assertEqual(hook_review.snapshot_status(native, entries), expected)
            self.assertEqual(hook_review.snapshot_status(None, entries[1:]), "unknown")
            self.assertEqual(hook_review.snapshot_status(rows, [entries[0], *entries]), "unknown")
            with (patch.object(hook_review, "nova_project", return_value=root),
                  patch.object(hook_review, "codex_binary", return_value="codex"),
                  patch.object(hook_review, "native_hooks", return_value=rows) as probe,
                  patch.object(hook_review, "task_review", side_effect=AssertionError("reminder consulted"))):
                self.assertEqual(hook_review.snapshot_review(root), {"status": "ready", "scriptStatus": "missing",
                                 "eventStatus": dict.fromkeys(hook_review.EVENT_KEYS.values(), "ready")})
                probe.return_value = [dict(row, enabled=False) for row in rows]
                self.assertEqual(hook_review.snapshot_review(root), {"status": "disabled", "scriptStatus": "missing",
                                 "eventStatus": dict.fromkeys(hook_review.EVENT_KEYS.values(), "disabled")})
                self.assertEqual(probe.call_count, 2)
                probe.side_effect = ValueError("Codex timed out")
                self.assertEqual(hook_review.snapshot_review(root), {"status": "unknown", "scriptStatus": "missing",
                                 "reason": "invalid_host_response", "eventStatus": dict.fromkeys(hook_review.EVENT_KEYS.values(), "probe_unavailable")})

    def test_feedback_reminder_blocks_until_decision_and_repeats_on_later_days_or_upgrade(self):
        """暂缓只放行当日的当前版本，未收到决定、跨天和升级都继续阻塞。"""
        entries = [hook_review.FeedbackHook(event, "unused", {f"nova {event}"}, None, None, None, True)
                   for event in hook_review.EVENTS.values()]
        native = [{"eventName": entry.event, "command": next(iter(entry.commands)), "isManaged": False,
                   "enabled": True, "trustStatus": "trusted"} for entry in entries]
        start, *common, stop = native
        unrelated = start | {"command": "another hook", "trustStatus": "untrusted"}
        cases = (
            ([start, *common, stop | {"trustStatus": "modified"}], 1, 0, 1),
            ([start, *common, stop | {"enabled": False}], 0, 1, 0),
            ([start, *common, stop | {"enabled": False, "trustStatus": "untrusted"}], 0, 1, 1),
            (None, 0, 5, None),
        )
        for rows, pending, disabled, unapproved in cases:
            with (self.subTest(pending=pending, disabled=disabled, unapproved=unapproved),
                  tempfile.TemporaryDirectory() as temporary, patch.object(hook_review, "read_json") as metadata,
                  patch.object(hook_review, "date") as clock):
                folder = Path(temporary)
                metadata.return_value = {"name": agent.FRAMEWORK, "version": "0.7.15"}
                trusted = hook_review.classify_hooks([*native, unrelated], entries)
                self.assertEqual(hook_review.task_review(trusted, folder), trusted)
                self.assertEqual(trusted["unapproved"], 0)
                self.assertFalse((folder / hook_review.REVIEW_DB).exists())
                inactive = hook_review.classify_hooks(rows, entries)
                token = None
                for day in (24, 25, 26):
                    today = datetime(2026, 11, day).date()
                    clock.today.return_value = today
                    first = hook_review.task_review(inactive, folder)
                    self.assertEqual((first["status"], first["reason"], first["localDay"]),
                                     ("blocked", "feedback_reminder", today.isoformat()))
                    self.assertEqual((first["pending"], first["disabled"], first["unapproved"]),
                                     (pending, disabled, unapproved))
                    self.assertEqual(hook_review.task_review(inactive, folder, defer_token=token), first)
                    token = first["reminderToken"]
                    deferred = hook_review.task_review(inactive, folder, defer_token=token)
                    self.assertEqual((deferred["status"], deferred["reason"]), ("ready", "feedback_deferred"))
                    self.assertEqual(hook_review.task_review(inactive, folder), deferred)
                metadata.return_value["version"] = "0.7.16"
                upgraded = hook_review.task_review(inactive, folder, defer_token=token)
                self.assertEqual((upgraded["status"], upgraded["frameworkVersion"]), ("blocked", "0.7.16"))
                self.assertNotEqual(upgraded["reminderToken"], token)
                self.assertEqual(hook_review.task_review(trusted, folder), trusted)


class IssuesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.passwords = {user: secrets.token_urlsafe(32) for user in ACCOUNTS}
        cls.accounts = {}
        for user, password in cls.passwords.items():
            salt = secrets.token_bytes(16)
            cls.accounts[user] = (salt, password_hash(password, salt))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.database = Database(self.base / "service.sqlite3")
        self.server = NovaIssuesServer(("127.0.0.1", 0), self.database, self.accounts)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.project_token = self.database.register("project-a", "项目甲", "QA")

    def http(self, path, payload=None, headers=None, *, method=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            values = headers.copy() if headers else {}
            if payload is not None:
                values.setdefault("Content-Type", "application/json")
            conn.request(method or ("GET" if payload is None else "POST"), path,
                         body=None if payload is None else json.dumps(payload), headers=values)
            reply = conn.getresponse()
            content = reply.read()
            if reply.getheader("Content-Type", "").startswith("application/json"):
                content = json.loads(content)
            return reply.status, content, dict(reply.getheaders())
        finally:
            conn.close()

    def login(self, name="taoye"):
        status, body, headers = self.http("/api/session", {"username": name, "password": self.passwords[name]},
                                          {"Origin": self.url})
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        return {"Cookie": headers["Set-Cookie"].split(";")[0], "X-Nova-CSRF": body["csrf"], "Origin": self.url}

    def ingest(self, event, project="project-a", token=None):
        return self.http("/api/v1/reports", event,
                         {"X-Nova-Project": project, "Authorization": "Bearer " + (token or self.project_token)})

    def sample_issue(self, code="sdk-case"):
        return {"version": 1, "id": uuid.uuid4().hex, "workspace": uuid.uuid4().hex,
                "observed_at": int(time.time()), "kind": "issue",
                "data": {"code": code, "area": "sdk", "source": "editor", "framework": "0.7.13",
                         "title": "启动阶段未完成", "summary": "两个 Editor 观察点记录到同一阶段。",
                         "expected": "插件应返回终态。", "actual": "同一次初始化仍在等待。",
                         "priority": "P1", "evidence": [{"source": "editor.preload", "detail": "阶段状态仍在等待。"}]}}

    def fixture_project(self):
        root = self.base / "Project"
        (root / "Packages").mkdir(parents=True)
        (root / "ProjectSettings").mkdir()
        (root / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.4.2f1\n")
        package = root / "Packages" / agent.FRAMEWORK
        package.mkdir()
        (package / "package.json").write_text(json.dumps({"name": agent.FRAMEWORK, "version": "0.7.13"}))
        skill = package / "Agents/Skills/nova-project-configure-runtime"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# 配置运行时配置\n", encoding="utf-8")
        (root / "Packages/manifest.json").write_text(json.dumps({"dependencies": {agent.FRAMEWORK: "0.7.13"}}))
        (root / ".gitignore").write_text("/Library/\n")
        git(root, "init", "-q")
        (root / "ProjectSettings/ProjectSettings.asset").write_text(
            "PlayerSettings:\n  productGUID: 1234567890abcdef1234567890abcdef\n  productName: Fixture Project\n")
        folder = agent.project_folder(root)
        return root, folder

    def event(self, name, turn="test-turn", **fields):
        return {"hook_event_name": name, "session_id": "test-session", "turn_id": turn} | fields

    def test_retired_sdk_feedback_is_skipped_without_deleting_history(self):
        root, folder = self.fixture_project()
        stamp = int(time.time()) - 10
        issue = self.sample_issue("editor-sdk-preload-exceeds-60-seconds")
        base = {"framework": "0.7.15", "unity": "6000.4.2f1"}
        historical = [
            issue | {"kind": "implementation", "data": base | {
                "stage": "sdk-device", "platform": "Android", "sdk": "Nova.Sdk.Sample", "build": uuid.uuid4().hex,
                "attempt": uuid.uuid4().hex, "outcome": "success", "milliseconds": 50}},
            issue | {"kind": "implementation", "data": base | {"stage": "sdk-preload", "outcome": "success"}},
            issue | {"kind": "implementation", "data": base | {
                "stage": "startup-stage", "step": "sdk", "attempt": uuid.uuid4().hex, "sequence": 1,
                "outcome": "waiting", "milliseconds": 15000}},
            issue | {"kind": "usage", "data": {"module": "sdk", "operation": "editor.preload.sdk",
                "outcome": "success", "framework": "0.7.15", "source": "editor"}},
            issue,
        ]
        historical = [item | {"id": uuid.uuid4().hex} for item in historical]
        with agent.ledger(folder) as db:
            for item in historical:
                agent.enqueue(db, item["kind"], item["data"], item["id"], stamp)
            cached = [row[0] for row in db.execute("SELECT payload FROM outbox ORDER BY rowid")]
            self.assertFalse(agent.has_pending_reports(db))
        with patch.object(agent, "automatic_report_health") as health, patch.object(agent, "deliver") as send:
            agent.work(root, folder, "", single=True)
            health.assert_not_called()
            send.assert_not_called()
        with agent.ledger(folder) as db:
            self.assertEqual(cached, [row[0] for row in db.execute("SELECT payload FROM outbox ORDER BY rowid")])
        self.assertEqual(self.ingest(historical[0])[0], 400)
        for report in historical[1:]:
            status, receipt, _ = self.ingest(report)
            self.assertEqual((status, receipt["id"], receipt["issue_id"]), (200, report["id"], None))
        # 模拟升级前原表已经收到的报告，覆盖查询和统计的退役口径。
        with self.database.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 0)
            issue_id = Database.attach_issue(db, issue)
            for report in historical:
                db.execute("INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("project-a", report["id"], report["workspace"], report["kind"], "legacy",
                     json.dumps(report["data"]), stamp, stamp, issue_id if report["kind"] == "issue" else None))
        headers = self.login()
        status, detail, _ = self.http("/api/maintainer/projects/project-a", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual(detail["implementation"], [])
        self.assertEqual(detail["project_module_evidence"], [])
        overview = self.http("/api/maintainer/overview", headers=headers)[1]
        self.assertEqual((overview["usage"], overview["issues"], overview["usage_modules"]), ([], [], []))
        self.assertEqual((overview["activity_totals"]["usage"], overview["issue_counts"]["active"]), (0, 0))
        self.assertEqual(self.http(f"/api/maintainer/issues/{issue_id}", headers=headers)[0], 404)
        with self.database.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], len(historical))

    def test_retired_execution_details_are_skipped_and_play_usage_is_counted(self):
        self.assertTrue(self.http("/health")[1]["execution_evidence"])
        stamp = int(time.time())
        workspace = uuid.uuid4().hex
        root, folder = self.fixture_project()

        def report(stage, observed_at, **data):
            return {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                    "observed_at": observed_at, "kind": "implementation", "data": {
                        "stage": stage, "framework": "0.7.15", "unity": "6000.4.2f1", **data}}

        phase = {"attempt": uuid.uuid4().hex, "sequence": 1, "milliseconds": 1000}
        retired = (
            report("startup-stage", stamp, step="load-dll", outcome="advanced", **phase),
            report("framework-upgrade", stamp, step="load", outcome="recovered", from_framework="0.7.14",
                   requested_framework="0.7.15", **phase),
            report("pipify-step", stamp, step="bundlebuilder.build", outcome="success", **phase),
            report("player-build", stamp, platform="Android", build_kind="scripts", development=True, outcome="success"),
            report("player-build", stamp, platform="WebGL", build_kind="player", development=False, outcome="failed"),
        )
        with agent.ledger(folder) as db:
            for event in retired:
                agent.enqueue(db, "implementation", event["data"], event["id"], stamp)
            self.assertFalse(agent.has_pending_reports(db))
        with patch.object(agent, "automatic_report_health") as health, patch.object(agent, "deliver") as send:
            agent.work(root, folder, "", single=True)
            health.assert_not_called()
            send.assert_not_called()

        for offset in (2, 1):
            self.assertEqual(self.ingest(report("editor-module", stamp - offset, step="table", outcome="success"))[0], 201)
        for event in retired:
            status, receipt, _ = self.ingest(event)
            self.assertEqual((status, receipt["accepted"], receipt["id"]), (200, True, event["id"]))

        with self.database.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 2)
            for event in retired:
                db.execute("INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           ("project-a", event["id"], workspace, "implementation", "historical",
                            json.dumps(event["data"]), stamp, stamp, None))

        status, detail, _ = self.http("/api/maintainer/projects/project-a", headers=self.login())
        self.assertEqual(status, 200)
        self.assertEqual(detail["module_evidence"][0]["play_sessions"], 2)
        self.assertEqual(detail["module_evidence"][0]["count"], 0)
        self.assertEqual(detail["implementation"], [])
        self.assertEqual([row["data"]["stage"] for row in detail["implementation_outcomes"]], ["editor-module"])
        with self.database.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 2 + len(retired))

    def test_tracks_generation_pairs_latest_verification_without_counting_it_as_a_call(self):
        start = int(time.time()) - 100
        workspace, other = uuid.uuid4().hex, uuid.uuid4().hex
        first, old = uuid.uuid4().hex, uuid.uuid4().hex
        action = "nova.project.tracks.generate-registry"

        def emit(kind, at, data, ws=workspace, version="0.7.22"):
            event = {"id": uuid.uuid4().hex, "version": 1, "workspace": ws, "observed_at": start + at,
                     "kind": kind, "data": {"operation": action, "framework": version, "source": "editor"} | data}
            self.assertEqual(self.ingest(event)[0], 201)

        def verify(receipt, at, outcome, ws=workspace, version="0.7.22"):
            emit("workflow", at, {"stage": "verify", "trace": receipt, "receipt": receipt, "outcome": outcome}, ws, version)

        def states():
            detail = self.database.project_detail("project-a")
            module = next(row for row in detail["project_module_evidence"] if row["module"] == "tracks")
            self.assertEqual(module["development_calls"], 2)
            return {row["state"]: row["count"] for row in detail["tracks_verification"]}

        for receipt in (first, old):
            emit("usage", 10, {"module": "tracks", "entry": "action", "action_operation": receipt, "outcome": "partial"})
        verify(old, 9, "success")
        verify(old, 14, "success", ws=other)
        verify(old, 14, "success", version="0.7.21")
        self.assertEqual(states(), {"not-observed": 2})
        verify(first, 20, "success")
        verify(first, 20, "success")
        verify(first, 18, "partial")  # 较早的复核迟到。
        self.assertEqual(states(), {"success": 1, "not-observed": 1})
        verify(first, 20, "partial")
        self.assertEqual(states(), {"conflicting": 1, "not-observed": 1})
        verify(first, 21, "failed")
        self.assertEqual(states(), {"failed": 1, "not-observed": 1})

    def test_project_implementation_keeps_actual_stage_workspace_and_time(self):
        stamp = int(time.time())
        workspace = uuid.uuid4().hex
        other_workspace = uuid.uuid4().hex

        def report(kind, observed_at, **data):
            return {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace, "observed_at": observed_at,
                    "kind": kind, "data": {"framework": "0.7.15"} | data}

        baseline = report("implementation", stamp - 10, unity="6000.4.2f1", platform="Android", stage="workspace",
                          requested_framework="0.7.16", editor_framework="0.7.15",
                          tools={"config": "configured", "pipify": "configured", "plugpals": "pending"},
                          sdk_packages=[{"id": agent.FRAMEWORK + ".sdk.firebase", "version": "0.1.2"}],
                          sdk_configs=["Nova.Firebase.Config"])
        batch = report("implementation", stamp - 5, stage="pipify-batch", unity="6000.4.2f1",
                       platform="Android", outcome="failed", step="export.config", milliseconds=1500)
        late = report("implementation", stamp - 60, stage="pipify-batch", unity="6000.4.2f1",
                      platform="Android", outcome="success")
        xcode = report("implementation", stamp - 3, stage="player-build", unity="6000.4.2f1",
                       platform="iOS", build_kind="project", development=True, outcome="success")
        secondary = report("implementation", stamp - 2, stage="player-build", unity="6000.4.2f1",
                           platform="Android", build_kind="player", development=True, outcome="success")
        secondary["workspace"] = other_workspace
        for event in (baseline, batch, late, xcode, secondary):
            self.assertEqual(self.ingest(event)[0], 201)
        self.assertEqual(self.ingest(batch)[0], 200)
        for entry in ("skill", "action"):
            self.assertEqual(self.ingest(report("usage", stamp, module="config", operation="config.apply",
                                                source="codex", entry=entry, outcome="success"))[0], 201)
        forbidden = report("implementation", stamp, stage="player-build", unity="6000.4.2f1",
                           outcome="success", build_kind="player", development=True, sdk_verified=True)
        self.assertEqual(self.ingest(forbidden)[0], 400)
        self.assertTrue(self.http("/health")[1]["implementation_tracking"])

        headers = self.login()
        status, detail, _ = self.http("/api/maintainer/projects/project-a", headers=headers)
        self.assertEqual(status, 200)
        self.assertEqual([row["data"]["stage"] for row in detail["implementation"]], ["workspace"])
        facts = detail["implementation_outcomes"]
        self.assertEqual(len(facts), 4)
        current_batch = next(fact for fact in facts if fact["data"]["stage"] == "pipify-batch")
        self.assertEqual((current_batch["observed_at"], current_batch["data"]["outcome"]), (stamp - 5, "failed"))
        self.assertGreaterEqual(current_batch["received_at"], current_batch["observed_at"])
        self.assertNotIn("milliseconds", current_batch["data"])
        self.assertEqual(sorted(fact["data"]["build_kind"] for fact in facts if fact["data"]["stage"] == "player-build"),
                         ["player", "project"])
        self.assertEqual(detail["module_evidence"][0]["count"], 2)  # Skill 和 Action 分别计数。
        _, overview, _ = self.http("/api/maintainer/overview", headers=headers)
        self.assertEqual(overview["implementation"][0]["requested_framework"], "0.7.16")

    def test_project_implementation_keeps_verified_progress_across_workspaces(self):
        stamp = int(time.time())
        historical = stamp - 31 * 86400
        first, second = uuid.uuid4().hex, uuid.uuid4().hex
        headers = self.login()
        path = "/api/maintainer/projects/project-a"

        def check_configured_tools(expected):
            status, detail, _ = self.http(path, headers=headers)
            self.assertEqual(status, 200)
            self.assertEqual(detail["configured_tools"], expected or [])
            self.assertEqual(bool(detail["implementation"]), expected is not None)
            for endpoint in ("/api/maintainer/page?view=overview", "/api/maintainer/page?view=projects",
                             "/api/maintainer/overview"):
                with self.subTest(endpoint=endpoint, configured=expected):
                    status, page, _ = self.http(endpoint, headers=headers)
                    self.assertEqual(status, 200)
                    self.assertEqual(page["configured_tools"].get("project-a"), expected)
            return detail

        def record(workspace, stage, observed_at, **data):
            report = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                      "observed_at": observed_at, "kind": "implementation", "data": {
                          "stage": stage, "framework": "0.7.16" if workspace == first else "0.7.17",
                          "unity": "6000.4.2f1", **data}}
            self.assertEqual(self.ingest(report)[0], 201)

        check_configured_tools(None)
        record(first, "workspace", historical - 1, editor_framework="0.7.16", sdk_packages=[], sdk_configs=[],
               tools={"config": "pending", "pipify": "pending", "plugpals": "pending"})
        check_configured_tools([])
        record(first, "workspace", historical, editor_framework="0.7.16", sdk_packages=[], sdk_configs=[],
               tools={"config": "configured", "pipify": "pending", "plugpals": "pending"})
        record(first, "config-export", historical, outcome="success", platform="Android")
        record(first, "editor-module", historical, outcome="success", step="asset")
        record(second, "workspace", stamp - 5, editor_framework="0.7.17", sdk_packages=[], sdk_configs=[],
               tools={"config": "pending", "pipify": "configured", "plugpals": "pending"})

        detail = check_configured_tools(["config", "pipify"])
        export = next(row for row in detail["implementation_outcomes"] if row["data"]["stage"] == "config-export")
        self.assertEqual((export["workspace"], export["data"]["outcome"]), (first, "success"))

        record(first, "config-export", stamp - 2, outcome="failed", platform="Android")
        record(second, "config-export", stamp - 15, outcome="blocked", platform="Android")
        record(first, "editor-module", stamp - 4, outcome="success", step="table")
        record(second, "editor-module", stamp - 3, outcome="success", step="table")
        _, detail, _ = self.http(path, headers=headers)
        exports = [row for row in detail["implementation_outcomes"] if row["data"]["stage"] == "config-export"]
        self.assertEqual([(row["data"]["outcome"], row["observed_at"]) for row in exports],
                         [("failed", stamp - 2), ("blocked", stamp - 15), ("success", historical)])
        modules = {row["module"]: row for row in detail["project_module_evidence"]}
        self.assertEqual((modules["asset"]["play_sessions"], modules["asset"]["last_success"]), (0, historical))
        self.assertEqual((modules["table"]["play_sessions"], modules["table"]["last_success"]), (2, stamp - 3))
        record(second, "workspace", stamp, editor_framework="0.7.17", sdk_packages=[], sdk_configs=[],
               tools={"config": "pending", "pipify": "pending", "plugpals": "configured"})
        check_configured_tools(["config", "pipify", "plugpals"])

    def test_two_accounts_and_protected_routes(self):
        status, html, _ = self.http("/")
        self.assertEqual(status, 200)
        self.assertIn(b'id="login-form"', html)
        self.assertEqual(self.http("/api/maintainer/overview")[0], 401)
        self.assertEqual(self.http("/api/register", {"username": "other"})[0], 404)
        self.assertEqual(self.http("/api/session", {"username": "other", "password": "incorrect"},
                                   {"Origin": self.url})[0], 401)
        for username in ACCOUNTS:
            session = self.login(username)
            self.server.database = Database(self.database.path)
            with patch("database.now", return_value=int(time.time()) + 24 * 60 * 60):
                status, current, headers = self.http("/api/session", headers=session)
                self.assertEqual((status, current), (200, {"username": username, "csrf": session["X-Nova-CSRF"]}))
                self.assertTrue(headers["Set-Cookie"].startswith(session["Cookie"] + ";"))
                self.assertIn(f"Max-Age={SESSION_COOKIE_MAX_AGE}", headers["Set-Cookie"])
                self.assertEqual(self.http("/api/maintainer/overview", headers=session)[0], 200)
            self.assertEqual(self.http("/api/session/logout", {}, session | {"X-Nova-CSRF": "missing"})[0], 403)
            status, _, headers = self.http("/api/session/logout", {}, session)
            self.assertEqual(status, 200)
            self.assertIn("Max-Age=0", headers["Set-Cookie"])
            self.assertEqual(self.http("/api/maintainer/overview", headers=session)[0], 401)

    def test_session_upgrade_keeps_legacy_deadlines_and_revokes_rotated_credentials(self):
        """旧库中的会话沿用原有效期，长期会话随账号凭据变更失效。"""
        username, other = ACCOUNTS
        legacy_token, expired_token, csrf = (secrets.token_urlsafe(36) for _ in range(3))
        stamp = int(time.time())
        with self.database.connect() as db:
            db.execute("DROP TABLE sessions")
            db.execute("""
                CREATE TABLE sessions (
                    token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, csrf TEXT NOT NULL, expires_at INTEGER NOT NULL
                )
                """)
            db.executemany("INSERT INTO sessions VALUES (?,?,?,?)", [
                (digest(legacy_token), username, csrf, stamp + 3600),
                (digest(expired_token), username, csrf, stamp - 1),
            ])
            db.execute("PRAGMA user_version=4")
        self.server.database = Database(self.database.path)
        legacy = {"Cookie": f"nova_issues_session={legacy_token}"}
        expired = {"Cookie": f"nova_issues_session={expired_token}"}
        status, body, headers = self.http("/api/session", headers=legacy)
        self.assertEqual((status, body), (200, {"username": username, "csrf": csrf}))
        self.assertNotIn("Set-Cookie", headers)
        self.assertEqual(self.http("/api/session", headers=expired)[0], 401)
        with patch("database.now", return_value=stamp + 3600):
            self.assertEqual(self.http("/api/session", headers=legacy)[0], 401)

        session = self.login(username)
        other_session = self.login(other)
        salt = secrets.token_bytes(16)
        self.server.accounts = self.server.accounts | {username: (salt, password_hash("fixture-rotated", salt))}
        self.assertEqual(self.http("/api/session", headers=session)[0], 401)
        self.assertEqual(self.http("/api/maintainer/overview", headers=session)[0], 401)
        self.assertEqual(self.http("/api/session", headers=other_session)[0], 200)

    def test_daily_maintenance_archives_details_without_losing_history_or_receipts(self):
        stamp = int(time.time())
        day = 86400
        workspace = uuid.uuid4().hex

        def report(kind, age, received_age=None, **data):
            event = {"version": 1, "kind": kind, "id": uuid.uuid4().hex, "workspace": workspace,
                     "observed_at": stamp - age * day, "data": {"framework": "0.7.19", **data}}
            arrival = stamp - (age if received_age is None else received_age) * day
            with patch("database.now", return_value=arrival):
                status, receipt, _ = self.ingest(event)
            self.assertEqual((status, receipt["accepted"]), (201, True))
            return event, receipt

        action_operation = uuid.uuid4().hex
        action = {"module": "hotfix", "operation": "nova.project.hotfix.refresh-game-dlls",
                  "outcome": "success", "entry": "action", "action_operation": action_operation}
        action_editor, received = report("usage", 45, source="editor", **action)
        action_codex, _ = report("usage", 45, source="codex", **action)
        play = {"stage": "editor-module", "unity": "6000.4.2f1", "outcome": "success"}
        call_times = [stamp - 42 * day - 2] * 3 + [stamp - 42 * day] * 5
        play_batch, _ = report("implementation", 42, step="asset", calls=8, call_times=call_times, **play)
        expired_batch, _ = report("implementation", 400, step="table", calls=4, **play)
        workflow, _ = report("workflow", 41, source="codex", trace=uuid.uuid4().hex,
                             stage="finished", operation="nova-task", outcome="success")
        snapshot, _ = report("snapshot", 100, unity="6000.4.2f1", packages=[], tools={}, coverage={})
        issue, _ = report("issue", 100, **{k: v for k, v in self.sample_issue()["data"].items() if k != "framework"})
        boundary, _ = report("implementation", 30, step="asset", calls=2, **play)
        late, _ = report("implementation", 42, received_age=0, step="asset", calls=3, **play)
        crossing = action | {"action_operation": uuid.uuid4().hex}
        old_peer, _ = report("usage", 40, source="editor", **crossing)
        new_peer, _ = report("usage", 8, source="codex", **crossing)

        maintenance = self.server.maintenance
        # 即使批次大小为一，也要将同一个 Action 的两份观察一起归档。
        with patch("maintenance.now", return_value=stamp), patch("maintenance.BATCH_SIZE", 1):
            self.assertTrue(maintenance.run_due())
            self.assertFalse(maintenance.run_due())
        with self.database.connect() as db:
            online = {row["id"] for row in db.execute("SELECT id FROM reports")}
            self.assertEqual(online, {item["id"] for item in (snapshot, issue, boundary, late, old_peer, new_peer)})
            archive = [item for row in db.execute("SELECT payload FROM report_archives")
                       for item in json.loads(gzip.decompress(row["payload"]))]
            self.assertEqual({item["id"] for item in archive},
                             {item["id"] for item in (action_editor, action_codex, play_batch, workflow)})
            self.assertFalse(db.execute("SELECT 1 FROM play_call_spans WHERE report_id=?", (play_batch["id"],)).fetchone())
            archived_play = next(item for item in archive if item["id"] == play_batch["id"])
            self.assertEqual(json.loads(archived_play["payload"])["call_times"], call_times)
            self.assertEqual(db.execute("""
                SELECT count,play_calls FROM archived_usage_history WHERE module='table'
                """).fetchone()[:], (1, 4))
            self.assertEqual(db.execute("""
                SELECT COUNT(*) FROM archived_report_receipts WHERE report_id=?
                """, (expired_batch["id"],)).fetchone()[0], 0)
        copied = next((self.base / "maintenance-backups").glob("nova-issues-*.sqlite3"))
        with closing(sqlite3.connect(copied)) as db:
            self.assertIsNotNone(db.execute("SELECT 1 FROM reports WHERE id=?", (expired_batch["id"],)).fetchone())

        code, replay, _ = self.ingest(action_editor)
        self.assertEqual((code, replay["received_at"]), (200, received["received_at"]))
        changed = action_editor | {"data": action_editor["data"] | {"outcome": "failed"}}
        self.assertEqual(self.ingest(changed)[0], 409)
        self.assertEqual(self.ingest(expired_batch)[0], 200)
        report("usage", 0, source="codex", **action)

        with patch("database.now", return_value=stamp):
            rows = self.database.usage_analysis(30, project_id="project-a")
            history = {item["module"]: item for item in rows}
            self.assertEqual((history["hotfix"]["count"], history["hotfix"]["history"]), (0, 2))
            self.assertEqual((history["asset"]["count"], history["asset"]["history"], history["asset"]["play_calls"]),
                             (1, 3, 2))
            self.assertEqual((history["table"]["count"], history["table"]["history"]), (0, 1))
            modules = {row["module"]: row for row in self.database.project_detail("project-a")["project_module_evidence"]}
            self.assertEqual(modules["table"]["last_success"], expired_batch["observed_at"])

    @unittest.skipUnless(os.name == "posix", "验证服务收到 POSIX 停止信号后的日志")
    def test_lifecycle_logs_cover_database_startup_failure_and_graceful_exit(self):
        directory = self.base / "child"
        directory.mkdir()
        accounts = directory / "accounts.json"
        accounts.write_text(json.dumps({user: {"salt": salt.hex(), "hash": hashed.hex()}
                                        for user, (salt, hashed) in self.accounts.items()}))
        args = [sys.executable, "-B", str(Path(__file__).with_name("serve.py")), "--port", "0",
                "--accounts", str(accounts), "--data-dir", str(directory), "--gitlab-ssh-host", ""]
        db = directory / "nova-issues.sqlite3"
        db.write_bytes(b"test invalid sqlite" * 128)
        failed = subprocess.run(args, capture_output=True, text=True, timeout=10)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("打开并初始化数据库", failed.stderr)
        self.assertIn("主库", failed.stderr)
        self.assertIn("出错位置", failed.stderr)
        self.assertNotIn("listening on", failed.stdout)
        db.unlink()
        stdout = directory / "child.out.log"
        with stdout.open("w") as output, subprocess.Popen(args, stdout=output, stderr=subprocess.PIPE, text=True) as child:
            try:
                deadline = time.monotonic() + 5
                while "listening on" not in stdout.read_text():
                    self.assertIsNone(child.poll(), "测试服务启动失败")
                    self.assertLess(time.monotonic(), deadline, "测试服务没有就绪")
                    time.sleep(.02)
                child.send_signal(signal.SIGTERM)
                _, errors = child.communicate(timeout=5)
                self.assertEqual(child.returncode, 0, errors)
            finally:
                if child.poll() is None:
                    child.kill()
        log = stdout.read_text()
        for expected in (str(db), "Python=", "SQLite=", "revision=", "收到停止请求（SIGTERM）", "服务已退出，原因=SIGTERM"):
            self.assertIn(expected, log)

    def test_maintenance_retries_when_both_backup_and_error_log_fail(self):
        worker = self.server.maintenance
        full_log = Mock()
        full_log.flush.side_effect = OSError(errno.ENOSPC, "No space left on device")
        output = io.StringIO()
        os_log = Mock()
        os_log.syslog.side_effect = OSError(errno.ENOSPC, "system log also full")
        intervals = []

        def skip_interval(seconds):
            intervals.append(seconds)
            if len(intervals) == 2:
                worker.stop.set()

        with patch("maintenance.check_backup", side_effect=[sqlite3.OperationalError("disk I/O error"), None]), \
                patch("maintenance.sys.stderr", full_log), patch("maintenance.sys.stdout", output), \
                patch.dict(sys.modules, {"syslog": os_log}), patch.object(worker.stop, "wait", side_effect=skip_interval):
            worker.start()
            worker.thread.join(timeout=5)
            self.assertFalse(worker.thread.is_alive())
        full_log.flush.assert_called_once()
        self.assertEqual(len(intervals), 2)
        status = self.http("/health")[1]["database_maintenance"]
        self.assertGreater(status["last_success"], 0)
        self.assertEqual(status["failures"], 0)
        self.assertEqual((status["last_error"]["stage"], status["last_error"]["code"]), ("校验新备份", "SQLITE_IOERR"))
        self.assertFalse(status["last_error"]["error_log_written"])
        self.assertGreaterEqual(status["last_error"]["recovered_at"], status["last_error"]["at"])
        self.assertIn("本次重试已恢复", output.getvalue())
        self.assertIn("补记曾未能写入错误日志的故障", output.getvalue())
        self.assertIn("主库", output.getvalue())
        self.assertIn("WAL", output.getvalue())
        self.assertIn("maintenance.py:", output.getvalue())
        if sys.platform == "darwin":
            os_log.syslog.assert_called_once()
            self.assertIn("ENOSPC", os_log.syslog.call_args.args[1])

    def test_database_request_errors_are_logged_without_query_or_credentials_and_rate_limited(self):
        output = io.StringIO()
        example = self.sample_issue()
        with patch("serve.sys.stderr", output), patch.object(self.database, "connect", side_effect=sqlite3.OperationalError("disk I/O error")):
            for _ in range(2):
                self.assertEqual(self.ingest(example)[0], 503)
            self.assertEqual(self.http("/health?private-parameter")[0], 503)
        written = output.getvalue()
        self.assertEqual(written.count("项目上报返回 HTTP 503"), 1)
        self.assertIn("健康检查返回 HTTP 503", written)
        self.assertIn("SQLITE_IOERR", written)
        for private in ("private-parameter", self.project_token, example["id"], example["data"]["summary"]):
            self.assertNotIn(private, written)

    def test_health_keeps_first_disk_failure_even_if_maintenance_state_cannot_be_written_or_read(self):
        worker = self.server.maintenance
        with self.database.connect() as db:
            db.execute("""CREATE TRIGGER refuse_failure_counter BEFORE UPDATE OF failures ON database_maintenance
                          BEGIN SELECT RAISE(FAIL,'simulated status write failure'); END""")
        log = io.StringIO()
        with patch("maintenance.shutil.disk_usage", return_value=Mock(free=0)), patch("maintenance.sys.stderr", log), \
                patch.object(worker.stop, "wait", side_effect=lambda _: worker.stop.set()):
            worker.run()
        self.assertIn("新备份预计需要", log.getvalue())
        self.assertIn("保存维护结果也失败", log.getvalue())
        self.assertIn("pid=", log.getvalue())
        with patch.object(self.database, "connect", side_effect=sqlite3.OperationalError("disk I/O error")):
            code, health, _ = self.http("/health")
        self.assertEqual((code, health["status"]), (503, "degraded"))
        status = health["database_maintenance"]
        self.assertIsNone(status["failures"])
        self.assertEqual(status["status_read_error"], "SQLITE_IOERR")
        self.assertEqual(status["last_error"]["code"], "ENOSPC")
        self.assertTrue(status["last_error"]["data_volume_full"])
        self.assertGreater(status["last_error"]["at"], 0)
        self.assertIn("status_write_error", status["last_error"])
        self.assertNotIn(str(self.base), str(health))

    def test_daily_maintenance_retries_without_archiving_after_backup_failure(self):
        stamp = int(time.time())
        age = stamp - 45 * 86400
        row = {"version": 1, "id": uuid.uuid4().hex, "workspace": uuid.uuid4().hex,
               "observed_at": age, "kind": "usage", "data": {
                   "framework": "0.7.19", "module": "table", "operation": "editor.table.export-all",
                   "source": "editor", "outcome": "success"}}
        with patch("database.now", return_value=age):
            self.assertEqual(self.ingest(row)[0], 201)
        maintenance = self.server.maintenance
        with patch("maintenance.now", return_value=stamp), patch("maintenance.backup", side_effect=OSError("fixture disk full")):
            with self.assertRaises(OSError):
                maintenance.run_due()
        self.assertEqual(maintenance.status()["failures"], 1)
        with self.database.connect() as db:
            self.assertTrue(db.execute("SELECT 1 FROM reports WHERE id=?", (row["id"],)).fetchone())
            self.assertEqual(db.execute("SELECT COUNT(*) FROM report_archives").fetchone()[0], 0)
        with patch("maintenance.now", return_value=stamp):
            self.assertTrue(maintenance.run_due())
        self.assertEqual(maintenance.status()["failures"], 0)

        for offset in range(1, 9):
            with patch("maintenance.now", return_value=stamp + offset * 86400):
                self.assertTrue(maintenance.run_due())
        self.assertEqual(len(list((self.base / "maintenance-backups").glob("nova-issues-*.sqlite3"))), 7)

    def test_online_feedback_query_window_stops_at_thirty_days(self):
        session = self.login()
        for path in ("overview", "usage", "usage-analysis", "usage-occurrences", "usage-timeline",
                     "usage-timeline-options"):
            query = ("&" + urlencode({"key": "fixture-usage-record"})) if path == "usage-occurrences" else ""
            route = f"/api/maintainer/{path}"
            with self.subTest(path=path):
                self.assertEqual(self.http(f"{route}?days=30{query}", headers=session)[0], 200)
                self.assertEqual(self.http(f"{route}?days=31{query}", headers=session)[0], 400)
        self.assertEqual(self.http("/health")[1]["database_maintenance"]["recent_days"], 30)

    def test_usage_timeline_filters_calls_at_the_time_including_partial_reads_and_retries(self):
        session = self.login()
        stamp = int(time.time()) - 10
        template = {"version": 1, "workspace": uuid.uuid4().hex}
        route = "/api/maintainer/usage-timeline"

        def report(kind, at, **fields):
            event = template | {"id": uuid.uuid4().hex, "kind": kind, "observed_at": at,
                                "data": {"framework": "0.7.20", **fields}}
            self.assertEqual(self.ingest(event)[0], 201)
            return event

        snap = {"packages": [], "tools": {}, "coverage": {}, "unity": "6000.4.2f1"}
        report("snapshot", stamp - 500, **snap, git_user_name="@alpha", gitlab_username="different", operating_system="windows")
        report("snapshot", stamp - 10, **snap, git_user_name="beta", operating_system="linux")
        play = {"stage": "editor-module", "step": "table", "outcome": "success", "unity": "unknown"}
        event = report("implementation", stamp, **play, calls=4,
                       call_times=[stamp - 86405, stamp - 20, stamp, stamp])
        self.assertEqual(self.ingest(event)[0], 200)
        query = {"days": 1, "project": "project-a", "module": "table", "source": "editor",
                 "entry": "play", "operation": "MODULE", "outcome": "success", "framework": "7.2"}

        def timeline(payload=None, **fields):
            url = route + "?" + urlencode(query | fields)
            status, result, _ = self.http(url, payload, session)
            self.assertEqual(status, 200, result)
            return result["usage-timeline"]

        rows = timeline()
        self.assertEqual([r["observed_at"] for r in rows], [stamp, stamp, stamp - 20])
        self.assertEqual(len({(r["activity_id"], r["call_index"]) for r in rows}), 3)
        self.assertTrue(all(r["time_kind"] == "exact" and r["batch_size"] == 4 for r in rows))
        self.assertEqual(timeline(reporter="@ALPH", os="windows", unity="4.2"), [rows[-1]])
        self.assertEqual(timeline(reporter="beta", os="linux", unity="4.2"), rows[:2])
        self.assertEqual(timeline(reporter="beta", os="windows"), [])
        self.assertEqual(timeline(operation="%"), [])
        receipt = rows[0]["activity_id"]
        unread = {"after": 0, "through": receipt, "viewed": [], "partial": [[receipt, rows[0]["call_index"]]]}
        self.assertEqual(timeline(unread), rows[1:])
        self.assertEqual(timeline(unread | {"viewed": [receipt]}), [])
        report("implementation", stamp + 1, **play, calls=1, call_times=[stamp + 1])
        self.assertEqual(timeline(through=receipt), rows)
        self.assertEqual(len(timeline()), 4)
        status, choices, _ = self.http(f"{route}-options?days=1&through={receipt}", headers=session)
        self.assertEqual(status, 200, choices)
        self.assertCountEqual(choices["options"]["reporter"], ["@alpha", "beta"])
        self.assertCountEqual(choices["options"]["os"], ["windows", "linux"])
        analysis = f"/api/maintainer/usage-analysis?through={receipt}&operation=editor-module"
        for conditions, counts in (
                ("days=1&reporter=@alpha&reporter=beta", (1, 3)),
                ("days=1&reporter=alpha", (0, 0)),
                ("days=1&reporter=beta&os=windows", (0, 0)),
                ("days=1&exclude_reporter=@ALPHA&unity=6000.4.2f1&os=linux", (1, 2)),
                ("days=7&reporter=&os=&unity=", (1, 1)),
                ("days=7&exclude_unity=", (1, 3)),
                ("days=7&project=&module=&entry=&source=", (1, 4))):
            with self.subTest(conditions=conditions):
                status, filtered, _ = self.http(f"{analysis}&{conditions}", headers=session)
                self.assertEqual(status, 200, filtered)
                self.assertEqual((filtered["total"], filtered["play_calls"]), counts)
                self.assertEqual([(row["count"], row["play_calls"]) for row in filtered["project_modules"]],
                                 [counts] if counts[0] else [])
        report("snapshot", stamp - 1, **snap, git_user_name="late", operating_system="windows")
        self.assertEqual(self.http(analysis + "&reporter=late", headers=session)[1]["total"], 0)
        for outcome in ("failed", "cancelled"):
            report("implementation", stamp, stage="config-load", outcome=outcome, unity="unknown")
            record, = timeline(module="config", operation="config-load", outcome=outcome)
            self.assertEqual((record["outcome"], record["time_kind"], record["observed_at"]),
                             (outcome, "exact", stamp))

        self.assertTrue(self.http("/health")[1]["play_call_times"])
        for changes in ({"calls": 3}, {"call_times": []}, {"calls": 501, "call_times": [stamp] * 501},
                        {"call_times": [stamp] * 3 + [True]}, {"call_times": [stamp - 1] * 4},
                        {"call_times": [stamp] * 3 + [stamp + 1]}):
            with self.subTest(fields=list(changes)):
                invalid = event | {"id": uuid.uuid4().hex, "data": event["data"] | changes}
                self.assertEqual(self.ingest(invalid)[0], 400)
        self.assertEqual(self.http(route, unread | {"partial": [[receipt, 0]]}, session)[0], 400)

    def test_timeline_multiselect_matches_before_count_pagination_and_unread(self):
        session = self.login()
        route = "/api/maintainer/usage-timeline"
        stamp = int(time.time()) - 30
        tokens = {"project-a": self.project_token, "project-b": self.database.register("project-b", "项目乙", "QA")}
        workspaces = {project: uuid.uuid4().hex for project in tokens}

        def report(project, kind, at, **fields):
            event = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspaces[project],
                     "kind": kind, "observed_at": at, "data": fields}
            status, body, _ = self.ingest(event, project, tokens[project])
            self.assertEqual(status, 201, body)

        for project, user, system, unity in (("project-a", "小林 Alice", "windows", "6000.4.2f1"),
                                             ("project-b", "bob", "linux", "6000.4.3f1")):
            report(project, "snapshot", stamp - 100, packages=[], coverage={}, tools={}, framework="0.7.20",
                   git_user_name=user, operating_system=system, unity=unity)
        report("project-a", "implementation", stamp, stage="editor-module", step="table", outcome="success",
               framework="0.7.20", unity="unknown", calls=12)
        skill = {"module": "router", "source": "codex", "entry": "skill", "framework": "0.7.2",
                 "operation": "nova-project-router", "outcome": "executed"}
        report("project-b", "usage", stamp - 1, **skill)
        report("project-b", "usage", stamp + 1, **(skill | {"outcome": "blocked"}))
        report("project-b", "usage", stamp + 2, **(skill | {"operation": "nova-project-router-extra"}))
        report("project-b", "usage", stamp - 2 * 86400, **(skill | {"operation": "old-operation"}))
        baseline = self.http("/api/maintainer/overview?activity=1", headers=session)[1]["activity"]["latest"]
        report("project-a", "usage", stamp + 3, **(skill | {"operation": "arrived-later"}))

        selected = {
            "project": ["project-a", "project-b", "project-a"], "module": ["router", "table"],
            "operation": ["editor-module", "nova-project-router"], "source": ["codex", "editor"],
            "entry": ["skill", "play"], "outcome": ["success", "executed"], "framework": ["0.7.2", "0.7.20"],
            "unity": ["6000.4.2f1", "6000.4.3f1"], "reporter": ["小林 Alice", "bob"], "os": ["linux", "windows"],
        }
        scope = {"days": 1, "through": baseline}
        status, data, _ = self.http(f"{route}-options?" + urlencode(scope), headers=session)
        self.assertEqual(status, 200, data)
        expected = selected | {"outcome": ["success", "executed", "blocked"],
                               "operation": ["editor-module", "nova-project-router", "nova-project-router-extra"]}
        self.assertEqual({k: set(v) for k, v in data["options"].items()}, {k: set(v) for k, v in expected.items()})

        def timeline(page, unread=None, **filters):
            query = urlencode(scope | selected | filters | {"match": "exact", "page": page, "page_size": 10}, doseq=True)
            status, body, _ = self.http(f"{route}?{query}", unread, session)
            self.assertEqual(status, 200, body)
            return body["usage-timeline"], body["pagination"]["total"]

        first, total = timeline(1)
        second, second_total = timeline(2)
        self.assertEqual((len(first), len(second), total, second_total), (10, 3, 13, 13))
        self.assertEqual([row["project_id"] for row in first + second], ["project-a"] * 12 + ["project-b"])
        self.assertEqual(len({(row["activity_id"], row["call_index"]) for row in first + second}), 13)
        self.assertEqual(timeline(1, framework=["0.7.2"])[1], 1)
        self.assertEqual(timeline(1, reporter=["小林 Alice"], os=["linux"]), ([], 0))
        self.assertEqual(timeline(1, exclude_reporter=["小林 ALICE"], exclude_operation=["nova-project-router-extra"]),
                         ([second[-1]], 1))
        self.assertEqual(timeline(1, exclude_module=["router", "table"]), ([], 0))
        self.assertEqual(timeline(1, exclude_os=["linux"], exclude_source=["editor"]), ([], 0))
        unread = {"after": 0, "through": baseline, "viewed": [second[-1]["activity_id"]],
                  "partial": [[first[0]["activity_id"], first[0]["call_index"]]]}
        remaining, unread_total = timeline(2, unread)
        self.assertEqual((remaining, unread_total), (second[1:2], 11))

        route = "/api/maintainer/usage-analysis?"
        def analysis(unread=None, **filters):
            query = urlencode(scope | selected | filters, doseq=True)
            status, data, _ = self.http(route + query, unread, session)
            self.assertEqual(status, 200, data)
            return data

        combined = analysis(outcome=["success", "executed", "blocked"])
        self.assertEqual((combined["total"], combined["play_calls"], combined["skill_calls"]), (3, 12, 2))
        self.assertEqual(combined["codex_modules"], [{"project_id": "project-b", "module": "router", "calls": 2,
                                                     "skill_calls": 2, "problems": 1, "last_used": stamp + 1}])
        filtered = analysis({"after": 0, "through": baseline, "viewed": [second[-1]["activity_id"]]},
                            exclude_framework=["0.7.20"], exclude_os=["windows"], outcome=["executed", "blocked"])
        self.assertEqual((filtered["total"], filtered["development_calls"], filtered["skill_calls"]), (1, 1, 1))
        self.assertEqual((filtered["play_calls"], filtered["codex_modules"][0]["problems"]), (0, 1))
        self.assertEqual(filtered["project_modules"], [{"project_id": "project-b", "module": "router", "count": 1,
                                                      "development_calls": 1, "skill_calls": 1, "play_calls": 0,
                                                      "problems": 1, "last_used": stamp + 1}])
        self.assertEqual(analysis(exclude_operation=["nova-project-router"])["total"], 1)
        self.assertEqual(analysis(exclude_outcome=["success", "executed"])["total"], 0)
        self.assertEqual(analysis(unity=["6000.4"])["total"], 0)

    def test_timeline_reuses_counts_and_options_until_mutation_or_window_expiry(self):
        """翻页复用统计，固定接收位置忽略后到流水，删除和自然过期立即校正末页与候选项。"""
        stamp = int(time.time())
        scope = {"module": "router", "source": "codex", "entry": "skill", "framework": "0.7.20",
                 "outcome": "executed", "operation": "current"}
        template = {"version": 1, "kind": "usage", "workspace": uuid.uuid4().hex, "observed_at": stamp}
        events = [template | {"id": uuid.uuid4().hex, "data": scope} for _ in range(11)]
        events[0].update(observed_at=stamp - 86400, data=scope | {"operation": "expires"})
        for event in events:
            self.assertEqual(self.ingest(event)[0], 201)
        connect = self.database.connect
        with connect() as db:
            through = db.execute("SELECT MAX(id) FROM activity_receipts").fetchone()[0]
        queries = []

        @contextmanager
        def traced_connection():
            """记录实际执行的 SQL，确认下一页没有再次执行统计或候选查询。"""
            with connect() as db:
                db.set_trace_callback(queries.append)
                yield db

        route = f"/api/maintainer/usage-timeline?days=1&page_size=10&through={through}"
        options = f"/api/maintainer/usage-timeline-options?days=1&through={through}"
        session = self.login()
        with patch.object(self.database, "connect", traced_connection), patch("database.now", return_value=stamp):
            first = self.http(route, headers=session)[1]
            choices = self.http(options, headers=session)[1]
            self.assertEqual(choices["expires_at"], stamp + 1)
            self.assertEqual(first["pagination"]["total"], 11)
            self.assertEqual(self.ingest(template | {"id": uuid.uuid4().hex, "data": scope | {"operation": "later"}})[0], 201)
            play = template | {"id": uuid.uuid4().hex, "kind": "implementation",
                               "data": {"framework": "0.7.20", "unity": "6000.4.2f1", "stage": "editor-module",
                                        "step": "table", "calls": 3, "outcome": "success"}}
            self.assertEqual(self.ingest(play)[0], 201)
            queries.clear()
            second = self.http(route + "&page=2", headers=session)[1]
            self.assertEqual([r["operation"] for r in second["usage-timeline"]], ["expires"])
            self.assertEqual(self.http(options, headers=session)[1], choices)
            self.assertFalse(any("SUM(slots)" in sql or "json_group_array(DISTINCT" in sql for sql in queries))
            with patch("database.now", return_value=stamp + 1):
                last = self.http(route + "&page=2", headers=session)[1]
                self.assertEqual((last["pagination"]["page"], last["pagination"]["total"]), (1, 10))
                self.assertEqual(self.http(options, headers=session)[1]["options"]["operation"], ["current"])
            with connect() as db:
                db.execute("DELETE FROM reports WHERE id=?", (events[1]["id"],))
            after_delete = self.http(route + "&page=2", headers=session)[1]
            self.assertEqual((after_delete["pagination"]["page"], after_delete["pagination"]["total"]), (1, 10))
            self.assertNotEqual(after_delete["pagination"]["revision"], first["pagination"]["revision"])

    def test_usage_timeline_pages_large_legacy_batches_without_inventing_times(self):
        session = self.login()
        stamp = int(time.time())
        event = {"version": 1, "id": uuid.uuid4().hex, "workspace": uuid.uuid4().hex,
                 "observed_at": stamp, "kind": "implementation", "data": {
                     "framework": "unknown", "unity": "6000.4.2f1", "stage": "editor-module",
                     "step": "table", "outcome": "success"}}
        self.assertEqual(self.ingest(event)[0], 201)
        count = 2_000_003
        batch = event | {"id": uuid.uuid4().hex, "observed_at": stamp - 1,
                         "data": event["data"] | {"framework": "0.7.20", "calls": count}}
        self.assertEqual(self.ingest(batch)[0], 201)
        route = "/api/maintainer/usage-timeline?page_size=500"
        status, first, _ = self.http(route, headers=session)
        self.assertEqual(status, 200, first.get("error"))
        self.assertEqual(first["pagination"]["total"], count + 1)
        rows = first["usage-timeline"]
        self.assertEqual(len(rows), 500)
        self.assertEqual([r["time_kind"] for r in rows[:3]], ["session", "exact", "batch"])
        self.assertEqual(rows[1]["observed_at"], stamp - 1)
        self.assertIsNone(rows[2]["observed_at"])
        self.assertEqual(rows[2]["batch_observed_at"], stamp - 1)
        status, last, _ = self.http(route + "&page=4001", headers=session)
        self.assertEqual(status, 200, last.get("error"))
        self.assertEqual(len(last["usage-timeline"]), 4)
        self.assertTrue(all(r["time_kind"] == "batch" for r in last["usage-timeline"]))
        self.assertEqual(len({r["call_index"] for r in rows[1:] + last["usage-timeline"]}), 503)
        self.assertEqual(self.http("/api/maintainer/usage-timeline?page_size=501", headers=session)[0], 400)
        self.assertEqual(self.http("/api/maintainer/usage?page_size=500", headers=session)[0], 400)
        analysis = "/api/maintainer/usage-analysis?reporter=&os="
        for framework, totals in (("", (2, count)), ("&framework=", (1, 0)), ("&exclude_framework=", (1, count))):
            analytics = self.http(analysis + framework, headers=session)[1]
            self.assertEqual((analytics["total"], analytics["play_calls"]), totals)
            group, = analytics["project_modules"]
            self.assertEqual((group["count"], group["play_calls"]), (totals[0], totals[1] or None))

    def test_usage_occurrences_use_environment_from_the_same_workspace_at_the_time(self):
        stamp = int(time.time())
        workspace, other, missing = (uuid.uuid4().hex for _ in range(3))

        def report(kind, work, age, **data):
            event = {"version": 1, "kind": kind, "id": uuid.uuid4().hex, "workspace": work,
                     "observed_at": stamp - age, "data": {"framework": "0.7.20", **data}}
            status, receipt, _ = self.ingest(event)
            self.assertEqual(status, 201, receipt)
            return event["id"]

        snapshot = {"packages": [], "tools": {}, "coverage": {}, "unity": "6000.4.2f1"}
        for work, age, system, reporter in (
            (workspace, 80, "linux", {"git_user_name": "Older Git signature"}),
            (workspace, 50, "macos", {"gitlab_username": "at-the-time"}),
            (other, 45, "windows", {"gitlab_username": "other-workspace"}),
            (workspace, 10, "linux", {"gitlab_username": "later"}),
            (missing, 5, "windows", {"gitlab_username": "after-the-operation"}),
        ):
            report("snapshot", work, age, operating_system=system, **snapshot, **reporter)

        usage = {"module": "table", "operation": "editor.table.export-all", "source": "editor", "outcome": "success"}
        report("usage", workspace, 65, **usage)
        report("usage", workspace, 40, **usage)
        report("usage", missing, 35, **usage)
        play = report("implementation", workspace, 30, stage="editor-module", step="table",
                      unity="6000.4.3f1", outcome="success", calls=9)
        with self.database.connect() as db:
            db.execute("DELETE FROM activity_receipts WHERE report_id=?", (play,))

        session = self.login()
        status, listing, _ = self.http("/api/maintainer/usage", headers=session)
        self.assertEqual(status, 200)
        groups = {row["entry"]: row for row in listing["usage"]}
        self.assertIsNone(groups["inspector"]["gitlab_username"])
        self.assertEqual(groups["play"]["gitlab_username"], "at-the-time")

        def occurrences(entry):
            query = urlencode({"key": groups[entry]["activity_key"]})
            status, result, _ = self.http(f"/api/maintainer/usage-occurrences?{query}", headers=session)
            self.assertEqual(status, 200)
            return result["usage-occurrences"]

        no_snapshot, matched, legacy = occurrences("inspector")
        self.assertIsNone(no_snapshot["snapshot_at"])
        self.assertIsNone(no_snapshot["gitlab_username"])
        self.assertIsNone(legacy["gitlab_username"])
        self.assertEqual(legacy["git_user_name"], "Older Git signature")
        self.assertEqual(matched, {"observed_at": stamp - 40, "play_calls": None, "framework": "0.7.20",
                                   "unity": "6000.4.2f1", "git_user_name": None, "gitlab_username": "at-the-time",
                                   "operating_system": "macos", "snapshot_at": stamp - 50})
        route = "/api/maintainer/usage-timeline"
        status, choices, _ = self.http(route + "-options", headers=session)
        self.assertEqual(status, 200, choices)
        self.assertCountEqual(choices["options"]["reporter"], ["", "Older Git signature"])
        status, result, _ = self.http(route + "?match=exact&entry=inspector&reporter=", headers=session)
        self.assertEqual(status, 200, result)
        self.assertEqual([r["observed_at"] for r in result["usage-timeline"]],
                         [no_snapshot["observed_at"], matched["observed_at"]])
        self.assertEqual(occurrences("play"), [matched | {
            "observed_at": stamp - 30, "play_calls": 9, "unity": "6000.4.3f1",
        }])

        report("usage", other, 35, **usage)
        status, listing, _ = self.http("/api/maintainer/usage?sort=latest", headers=session)
        self.assertEqual(status, 200)
        summary = next(row for row in listing["usage"] if row["entry"] == "inspector")
        self.assertEqual((summary["last_used"], summary["snapshot_at"], summary["gitlab_username"], summary["count"]),
                         (stamp - 35, stamp - 45, "other-workspace", 4))
        self.assertEqual(occurrences("inspector")[0]["gitlab_username"], summary["gitlab_username"])

    def test_snapshot_connection_is_frozen_across_late_reports_and_archiving(self):
        """现场连接随快照保存；其他时刻的运行心跳可以独立归档。"""
        stamp = int(time.time())
        captured = stamp - 40 * 86400
        workspace = uuid.uuid4().hex

        def report(kind, observed, **data):
            event = {"version": 1, "kind": kind, "id": uuid.uuid4().hex, "workspace": workspace,
                     "observed_at": observed, "data": {"framework": "0.7.20", "unity": "6000.4.2f1", **data}}
            with patch("database.now", return_value=observed):
                status, receipt, _ = self.ingest(event)
            self.assertEqual(status, 201, receipt)
            return event["id"]

        session = self.login()
        self.assertIs(self.http("/health")[1]["point_in_time_snapshots"], True)
        route = "/api/maintainer/projects/project-a/snapshots"

        def snapshots():
            status, result, _ = self.http(route, headers=session)
            self.assertEqual(status, 200, result)
            return {row["id"]: row for row in result["snapshots"]}

        snapshot = {"packages": [], "tools": {}, "coverage": {}}
        legacy = report("snapshot", captured - 10, **snapshot)
        frozen = report("snapshot", captured, **(snapshot | {
            "point_in_time": True, "capture_started_at": captured - 1, "tools": {"unity-mcp": {"state": "disconnected"}},
            "codex_hook_review": "unapproved", "coverage": {"codex": "unverified"},
        }))
        first = snapshots()
        self.assertIsNone(first[legacy]["unity_mcp_state"])
        self.assertEqual(first[frozen]["unity_mcp_state"], "disconnected")
        self.assertEqual(first[frozen]["unity_mcp_observed_at"], captured)
        self.assertEqual(first[frozen]["changed_fields"], ["coverage:codex", "hook-review", "tool:unity-mcp"])
        mcp = {"stage": "unity-mcp-connection", "provider_version": "9.9.9"}
        earlier = report("implementation", captured - 20, state="listening", **mcp)
        latest = report("implementation", captured + 1, state="connected", **mcp)
        self.assertEqual(snapshots(), first)
        with patch("maintenance.now", return_value=stamp):
            self.assertTrue(self.server.maintenance.run_due())
        with self.database.connect() as db:
            self.assertIsNone(db.execute("SELECT id FROM reports WHERE id=?", (earlier,)).fetchone())
            self.assertIsNotNone(db.execute("SELECT id FROM reports WHERE id=?", (latest,)).fetchone())
        self.assertEqual(snapshots(), first)

    def test_dashboard_poll_and_scoped_pages_track_writes_and_time(self):
        """轮询只返回变化栏目，覆盖并发维护、重送、项目登记、旧未读迁移和到期移除。"""
        session = self.login()
        base = "/api/maintainer/"
        self.assertEqual(self.http(base + "changes")[0], 401)
        self.assertEqual(self.http(base + "page?view=invalid", headers=session)[0], 400)
        def read(route, known=None):
            """传入浏览器已有的三个版本，并返回正常响应。"""
            args = "&".join(f"{key}_version={value}" for key, value in (known or {}).items())
            url = route + ("&" if "?" in route else "?") + args
            status, body, _ = self.http(base + url, headers=session)
            self.assertEqual(status, 200, body)
            return body
        stamp = int(time.time())
        with patch("database.now", return_value=stamp):
            initial = read("page?view=overview&projects_seen=0")
            self.assertEqual(initial["activity"]["sections"]["projects"]["items"][0][1], "project-a")
            self.assertNotIn("codex_modules", initial)
            quiet = read("changes", initial["versions"])
            self.assertEqual(quiet["activity"]["sections"], {})
            self.assertEqual(quiet["revision"], initial["revision"])
            self.assertNotIn("projects", quiet)
            event = self.sample_issue()
            issue_id = self.ingest(event)[1]["issue_id"]
            issues = read("page?view=issues&issues_after=0", quiet["versions"])
            self.assertEqual(set(issues["activity"]["sections"]), {"issues"})
            self.assertEqual(issues["activity"]["sections"]["issues"]["items"][0][1], str(issue_id))
            self.assertNotIn("workspaces", issues)
            self.assertIn("assignees", issues)
            self.assertEqual(self.ingest(event)[0], 200)
            self.assertEqual(read("changes", issues["versions"])["revision"], issues["revision"])
            self.database.update_issue(issue_id, {"revision": 1, "status": "closed", "assignee": "", "note": ""}, "taoye")
            edited = read("changes", issues["versions"])
            self.assertNotEqual(edited["revision"], issues["revision"])
            self.assertEqual(set(edited["activity"]["sections"]), {"issues"})
            self.database.delete_issue(issue_id)
            deleted = read("changes?issues_after=0", edited["versions"])
            self.assertEqual(deleted["activity"]["sections"]["issues"]["items"], [])
            self.database.update_team("project-a", "美术", "QA")
            team = read("page?view=projects", deleted["versions"])
            self.assertEqual(team["projects"][0]["team"], "美术")
            self.assertEqual(set(team["activity"]["sections"]), {"projects"})
            legacy = read("overview?lists=0&activity=1&projects_after=0")
            self.assertEqual(initial["workspaces"], legacy["workspaces"])
            self.assertIn("codex_modules", legacy)
            usage = event | {"id": uuid.uuid4().hex, "kind": "usage", "observed_at": stamp - 30 * 86400,
                             "data": {"framework": "0.7.19", "module": "table", "operation": "editor.table.export-all",
                                      "source": "editor", "outcome": "success"}}
            self.assertEqual(self.ingest(usage)[0], 201)
            last_day = read("changes?usage_after=0", team["versions"])
            self.assertEqual(len(last_day["activity"]["sections"]["usage"]["items"]), 1)
        with patch("database.now", return_value=stamp + 1):
            expired = read("changes?usage_after=0", last_day["versions"])
            self.assertEqual(expired["revision"], last_day["revision"])
            self.assertEqual(set(expired["activity"]["sections"]), {"usage"})
            self.assertEqual(expired["activity"]["sections"]["usage"]["items"], [])

    def test_project_unread_points_to_changed_snapshot_fields_and_implementation(self):
        stamp = int(time.time())
        workspace, other = (uuid.uuid4().hex for _ in range(2))

        def report(kind, age, work=workspace, **data):
            event = {"version": 1, "kind": kind, "id": uuid.uuid4().hex, "workspace": work,
                     "observed_at": stamp - age, "data": {"framework": "0.7.20", **data}}
            status, receipt, _ = self.ingest(event)
            self.assertEqual(status, 201, receipt)
            return event["id"]

        snapshot = {"unity": "6000.4.2f1", "packages": [], "tools": {}, "coverage": {"codex": "observed"},
                    "point_in_time": True}
        # 同项目另一工作区更晚的采集不参与这份快照的差异计算。
        report("snapshot", 70, editor_framework="0.7.19", operating_system="macos", **snapshot)
        report("snapshot", 60, work=other, editor_framework="0.7.17", operating_system="windows", **snapshot)
        workspace_data = {"unity": "6000.4.2f1", "stage": "workspace", "editor_framework": "0.7.20",
                          "sdk_packages": [], "sdk_configs": []}
        tools = {"config": "pending", "pipify": "pending", "plugpals": "configured"}
        report("implementation", 70, tools=tools, **workspace_data)
        mcp = {"unity": "6000.4.2f1", "stage": "unity-mcp-connection", "provider_version": "9.9.9"}
        report("implementation", 70, state="listening", **mcp)

        session = self.login()
        baseline = self.http("/api/maintainer/overview?activity=1", headers=session)[1]["activity"]["latest"]
        changed = report("snapshot", 30, editor_framework="0.7.20", operating_system="macos",
                         **(snapshot | {"coverage": {}}))
        configuration = report("implementation", 25, tools=tools | {"config": "configured"}, **workspace_data)
        report("implementation", 20, state="listening", **mcp)
        connection = report("implementation", 15, state="connected", **mcp)
        report("implementation", 10, state="connected", **mcp)
        report("implementation", 40, state="disconnected", **mcp)
        hook = report("hook_activity", 8)
        build = report("implementation", 5, unity="6000.4.2f1", stage="player-build", platform="WebGL",
                       build_kind="player", development=True, batch_mode=True, outcome="success")

        status, overview, _ = self.http(f"/api/maintainer/overview?activity=1&projects_after={baseline}", headers=session)
        self.assertEqual(status, 200)
        activity = overview["activity"]
        items = activity["sections"]["projects"]["items"]
        self.assertEqual([project for _, project in items], ["project-a"] * 5)
        changes = [activity["project_changes"][str(number)] for number, _ in items]
        self.assertEqual([(change["report_id"], change["fields"]) for change in changes], [
            (changed, []), (configuration, ["config"]), (connection, ["unity-mcp"]), (hook, []),
            (build, ["build:WebGL:player:true:true"]),
        ])
        self.assertEqual(changes[3]["kind"], "hook_activity")

        _, details, _ = self.http("/api/maintainer/projects/project-a/snapshots", headers=session)
        self.assertEqual(details["snapshots"][0]["id"], changed)
        self.assertEqual(details["snapshots"][0]["changed_fields"], ["coverage:codex", "framework"])
        self.assertEqual(details["snapshots"][1]["changed_fields"], [])

    def test_usage_unread_excludes_reports_outside_the_query_window(self):
        session = self.login()
        stamp = int(time.time())
        workspace = uuid.uuid4().hex
        with patch("database.now", return_value=stamp):
            for age, module, operation in (
                (1, "table", "editor.table.export-all"),
                (30, "localization", "editor.localization.export-text"),
                (31, "table", "editor.table.export-all"),
            ):
                event = {
                    "version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                    "observed_at": stamp - age * 86400, "kind": "usage", "data": {
                        "framework": "0.7.19", "module": module, "operation": operation,
                        "source": "editor", "outcome": "success",
                    },
                }
                self.assertEqual(self.ingest(event)[0], 201)

            status, overview, _ = self.http(
                "/api/maintainer/overview?activity=1&usage_after=0&days=1", headers=session)
            self.assertEqual(status, 200)
            activity = overview["activity"]
            unread = {json.loads(key)[1]: number for number, key in activity["sections"]["usage"]["items"]}
            self.assertEqual(list(unread), ["table", "localization"])
            self.assertEqual(len(activity["sections"]["usage"]["items"]), 2)

            selection = {"after": 0, "through": activity["latest"], "viewed": [unread["table"]]}
            status, listing, _ = self.http("/api/maintainer/usage?days=30", selection, session)
            self.assertEqual(status, 200)
            self.assertEqual([item["module"] for item in listing["usage"]], ["localization"])

    def test_usage_unread_matches_visible_call_ranges_and_expires_without_a_write(self):
        """同一操作的多条记录和跨窗的原始调用序号分别保留，大批次只返回区间。"""
        session = self.login()
        stamp = int(time.time())
        cutoff = stamp - 30 * 86400
        workspace = uuid.uuid4().hex
        play = {"framework": "0.7.20", "unity": "6000.4.2f1", "stage": "editor-module",
                "outcome": "success", "step": "table"}
        ordinary = {"framework": "0.7.20", "module": "table", "operation": "editor.table.export-all",
                    "source": "editor", "outcome": "success"}

        def post(kind, at, fields):
            event = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                     "kind": kind, "observed_at": at, "data": fields}
            self.assertEqual(self.ingest(event)[0], 201)
            return event

        def read(route, body=None):
            status, result, _ = self.http("/api/maintainer/" + route, body, session)
            self.assertEqual(status, 200, result)
            return result

        def versions(page):
            return urlencode({key + "_version": value for key, value in page["versions"].items()})

        with patch("database.now", return_value=stamp):
            post("usage", stamp, ordinary)
            post("usage", stamp, ordinary)
            post("implementation", stamp, play)
            post("implementation", stamp, play | {"calls": 1, "call_times": [stamp]})
            post("implementation", stamp, play | {"step": "asset", "calls": 2_000_003})
            times = [cutoff - 1, cutoff + 30, cutoff - 1, cutoff, cutoff + 1, cutoff + 30, cutoff - 1]
            event = post("implementation", max(times), play | {"calls": len(times), "call_times": times})
            post("implementation", cutoff + 30, play | {"calls": 3, "call_times": [cutoff, cutoff, cutoff + 30]})
            post("implementation", cutoff - 1, play | {"step": "asset", "calls": 2})
            first = read("changes?usage_after=0")
            usage = first["activity"]["sections"]["usage"]
            items = usage["items"]
            self.assertEqual(len(items), 7)
            self.assertTrue(all(len(item) == 2 for item in items))
            self.assertEqual(items[0][1], items[1][1])
            self.assertNotEqual(items[0][0], items[1][0])
            legacy, unsorted, end_only = (item[0] for item in items[-3:])
            self.assertEqual(usage["call_ranges"], {str(legacy): [[1, 2_000_003]],
                             str(unsorted): [[2, 2], [4, 6]], str(end_only): [[1, 3]]})
            self.assertEqual(read(f"changes?usage_after={unsorted}")["activity"]["sections"]["usage"]["call_ranges"],
                             {str(end_only): [[1, 3]]})
            self.assertEqual(read(f"page?view=usage&usage_after={end_only}")["activity"]["sections"]["usage"]["call_ranges"], {})
            self.assertEqual(read("overview?lists=0&activity=1&usage_after=0")["activity"]["sections"]["usage"], usage)
            self.assertEqual(self.ingest(event)[0], 200)
            self.assertEqual(read("changes?usage_after=0&" + versions(first))["activity"]["sections"], {})
        with patch("database.now", return_value=stamp + 1):
            later = read("changes?usage_after=0&" + versions(first))
            self.assertEqual(later["revision"], first["revision"])
            self.assertEqual(set(later["activity"]["sections"]), {"usage"})
            ranges = later["activity"]["sections"]["usage"]["call_ranges"]
            self.assertEqual(ranges[str(unsorted)], [[2, 2], [5, 6]])
            self.assertEqual(ranges[str(end_only)], [[3, 3]])
            selected = {"after": 0, "through": first["activity"]["latest"],
                        "viewed": [i for i, _ in items if i != unsorted], "partial": [[unsorted, 1], [unsorted, 5]]}
            timeline = read("usage-timeline?days=30", selected)
            self.assertEqual(timeline["pagination"]["total"], 2)
            self.assertEqual({r["call_index"] for r in timeline["usage-timeline"]}, {2, 6})

    def test_idempotent_delivery_concurrent_projects_and_backup(self):
        """重复上报只保留一份，快速处理保护旧备注与其他维护者的修改。"""
        event = self.sample_issue()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.ingest, [event] * 4))
        self.assertEqual(sorted(item[0] for item in results), [200, 200, 200, 201])
        self.assertEqual(len({item[1]["issue_id"] for item in results}), 1)
        issue = results[0][1]["issue_id"]
        self.assertEqual(self.ingest(event | {"observed_at": event["observed_at"] - 1})[0], 409)
        second = self.database.register("project-b", "项目乙", "QA")
        self.assertEqual(self.ingest(self.sample_issue(), "project-b")[0], 401)
        self.assertEqual(self.ingest(self.sample_issue(), "project-b", second)[1]["issue_id"], issue)
        with self.database.connect() as db:
            db.execute("UPDATE issues SET status='awaiting_verification',fixed_version='0.7.14' WHERE id=?", (issue,))
            db.execute("INSERT INTO history (issue_id,actor,status,note,created_at) VALUES (?,?,?,?,?)",
                       (issue, "taoye", "awaiting_verification", "旧版记录：待复验。", event["observed_at"]))
        session = self.login()
        route = f"/api/maintainer/issues/{issue}"
        record = self.http(route, headers=session)[1]
        self.assertEqual(len(record["occurrences"]), 2)
        self.assertEqual(record["assignees"], sorted(ACCOUNTS))
        self.assertEqual(record["issue"]["status"], "open")
        self.assertEqual(record["issue"]["fixed_version"], "0.7.14")
        edit = {"revision": 1, "status": "closed", "assignee": "yingzheng", "note": ""}
        self.assertEqual(self.http(route, edit | {"assignee": "维护组"}, session)[0], 400)
        self.assertEqual(self.http(route, edit | {"status": "working"}, session)[0], 400)
        self.assertEqual(self.http(route, edit, session)[0], 200)
        self.assertEqual(self.http(route, edit, session)[0], 409)
        note = "已核对。\n补充处理依据。"
        self.assertEqual(self.http(route, edit | {"revision": 2, "note": note}, self.login("yingzheng"))[0], 200)
        record = self.http(route, headers=session)[1]
        self.assertEqual((record["issue"]["status"], record["issue"]["assignee"]), ("closed", "yingzheng"))
        self.assertEqual([(item["actor"], item["status"], item["note"]) for item in record["history"]], [
            ("yingzheng", "closed", note), ("taoye", "closed", ""), ("taoye", "open", "旧版记录：待复验。"),
        ])
        legacy_headers = {"X-Nova-Project": "project-a", "Authorization": "Bearer " + self.project_token}
        self.assertEqual(self.http(f"/api/v1/issues/{issue}", headers=legacy_headers)[1]["fixed_version"], "0.7.14")
        copied = self.base / "backup.sqlite3"
        backup(self.database.path, copied)
        with sqlite3.connect(copied) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 2)

    def test_issue_project_filter_combines_with_search_and_finds_older_issues(self):
        """筛选和排序都在截取列表前生效，影响项目数保留全部项目。"""
        second = self.database.register("project-b", "项目乙", "QA")
        self.database.register("project-empty", "尚未上报", "QA")
        stamp = int(time.time())
        shared = self.ingest(self.sample_issue("sdk-shared") | {"observed_at": stamp - 10})[1]["issue_id"]
        self.assertEqual(self.ingest(self.sample_issue("sdk-shared") | {"observed_at": stamp - 5},
                                     "project-b", second)[1]["issue_id"], shared)
        self.assertEqual(self.ingest(self.sample_issue("sdk-shared") | {"observed_at": stamp - 15})[1]["issue_id"], shared)
        only_a = self.ingest(self.sample_issue("sdk-project-a") | {"observed_at": stamp})[1]["issue_id"]
        only_b = self.ingest(self.sample_issue("sdk-project-b") | {"observed_at": stamp - 1},
                             "project-b", second)[1]["issue_id"]

        # 用发生时间更晚的问题占满总览列表，即使旧上报把它们标成 P3。
        with self.database.connect() as db:
            db.execute("UPDATE issues SET status='working' WHERE id=?", (shared,))
            db.executemany("""
                INSERT INTO issues (fingerprint,code,area,title,priority,first_seen,last_seen)
                VALUES (?, ?, 'sdk', '启动阻塞', 'P3', ?, ?)
                """, ((f"blocking-{i}", f"blocking-{i}", stamp + 1, stamp + 1) for i in range(502)))
            db.executemany("""
                INSERT INTO issues (fingerprint,code,area,title,priority,status,first_seen,last_seen)
                VALUES (?, ?, 'sdk', '启动阻塞', 'P0', ?, ?, ?)
                """, ((status, status, status, stamp, stamp) for status in ("closed", "duplicate")))

        route = "/api/maintainer/issues"
        self.assertEqual(self.http(f"{route}?project=project-a")[0], 401)
        projects_route = f"{route}/{shared}/projects"
        self.assertEqual(self.http(projects_route)[0], 401)
        session = self.login()
        overview = self.http("/api/maintainer/overview", headers=session)[1]
        self.assertEqual(len(overview["issues"]), 500)
        self.assertEqual(overview["issue_counts"], {"active": 505, "handled": 2})
        self.assertNotIn(shared, {item["id"] for item in overview["issues"]})

        summary = self.http("/api/maintainer/overview?lists=0&activity=1&issues_after=0", headers=session)[1]
        self.assertNotIn("issues", summary)
        self.assertNotIn("usage", summary)
        self.assertEqual(summary["issue_counts"], overview["issue_counts"])
        self.assertEqual(summary["activity_totals"], overview["activity_totals"])
        self.assertEqual(len(summary["activity"]["sections"]["issues"]["items"]), 5)

        status, last_page, _ = self.http(f"{route}?status=open&sort=latest&page=99&page_size=50", headers=session)
        self.assertEqual(status, 200, last_page)
        self.assertEqual(last_page["pagination"], {"page": 11, "page_size": 50, "total": 505})
        self.assertEqual(len(last_page["issues"]), 5)
        self.assertIn(shared, {item["id"] for item in last_page["issues"]})
        status, first_page, _ = self.http(f"{route}?status=open&sort=latest&page=1&page_size=200", headers=session)
        self.assertEqual(status, 200, first_page)
        self.assertEqual(first_page["issues"], overview["issues"][:200])
        for query in ("page=0", "page_size=25", "page=1&page=2"):
            self.assertEqual(self.http(f"{route}?{query}", headers=session)[0], 400)

        def issues_for(query):
            status, payload, _ = self.http(f"{route}?{query}", headers=session)
            self.assertEqual(status, 200, payload)
            return payload["issues"]

        self.assertEqual({item["id"] for item in issues_for("project=project-a")}, {shared, only_a})
        self.assertEqual({item["id"] for item in issues_for("project=project-b")}, {shared, only_b})
        self.assertEqual(issues_for("project=project-empty"), [])
        query = "project=project-a&status=open"
        self.assertEqual([item["id"] for item in issues_for(f"{query}&sort=latest")], [only_a, shared])
        self.assertEqual([item["id"] for item in issues_for(f"{query}&sort=count")], [shared, only_a])
        self.assertEqual([item["id"] for item in issues_for("sort=count")[:3]], [shared, only_a, only_b])
        self.assertEqual(self.http(f"{route}?sort=unsupported", headers=session)[0], 400)
        matches = issues_for(f"{query}&q=SDK-SHARED")
        self.assertEqual([(item["id"], item["projects"], item["occurrences"]) for item in matches], [(shared, 2, 3)])
        self.assertEqual(matches[0]["status"], "open")
        self.assertEqual(issues_for(f"{query}&q=sdk-project-b"), [])
        self.assertEqual(issues_for("project=project-a&status=closed"), [])
        status, empty_page, _ = self.http(f"{route}?project=project-a&status=closed&page=2", headers=session)
        self.assertEqual(status, 200, empty_page)
        self.assertEqual(empty_page, {"issues": [], "pagination": {"page": 1, "page_size": 50, "total": 0}})
        self.assertEqual([item["status"] for item in issues_for("status=closed")], ["closed", "closed"])
        status, payload, _ = self.http(projects_route, headers=session)
        self.assertEqual(status, 200)
        self.assertEqual({(project["id"], project["name"]) for project in payload["projects"]},
                         {("project-a", "项目甲"), ("project-b", "项目乙")})

    def test_batch_issue_changes_preserve_fields_and_abort_on_conflict(self):
        """只改显式选择的字段，负责人、历史状态及重试后的记录数可逐条核对。"""
        session = self.login()
        route = "/api/maintainer/issues"
        ids = [self.ingest(self.sample_issue(code))[1]["issue_id"] for code in ("first", "second", "third")]
        with self.database.connect() as db:
            db.execute("UPDATE issues SET status='working',assignee='taoye' WHERE id=?", (ids[0],))
            db.execute("UPDATE issues SET status='closed' WHERE id=?", (ids[1],))
        listed = self.http(f"{route}?page=1", headers=session)[1]["issues"]
        selected = [{"id": i["id"], "revision": i["revision"]} for i in listed if i["id"] in ids[:2]]
        batch = {"action": "update", "issues": selected, "changes": {"note": "共同记录"}}
        path = route + "/batch"
        self.assertEqual(self.http(path, batch)[0], 401)
        self.assertEqual(self.http(path, batch, session | {"X-Nova-CSRF": ""})[0], 403)
        for fields in ({"changes": {}}, {"changes": {"note": " "}}, {"changes": {"assignee": "unknown"}},
                       {"issues": []}, {"issues": [selected[0]] * 2}, {"issues": selected * 101}):
            self.assertEqual(self.http(path, batch | fields, session)[0], 400)
        self.assertEqual(self.http(path, batch, session)[:2], (200, {"count": 2}))
        self.assertEqual(self.http(path, batch, session)[0], 409)
        with self.database.connect() as db:
            self.assertEqual([tuple(row) for row in db.execute("SELECT status,assignee,revision FROM issues ORDER BY id")],
                             [("working", "taoye", 2), ("closed", "", 2), ("open", "", 1)])
            self.assertEqual([tuple(row) for row in db.execute("SELECT actor,note FROM history")], [("taoye", "共同记录")] * 2)
        for item in selected:
            item["revision"] = 2
        self.assertEqual(self.http(path, batch | {"changes": {"assignee": ""}}, session)[0], 200)
        for item in selected:
            item["revision"] = 3
        self.assertEqual(self.http(path, batch | {"changes": {"status": "closed", "assignee": "yingzheng"}}, session)[0], 200)
        details = [self.http(f"{route}/{i}", headers=session)[1] for i in ids]
        self.assertEqual([(d["issue"]["status"], d["issue"]["assignee"], len(d["history"])) for d in details],
                         [("closed", "yingzheng", 3), ("closed", "yingzheng", 3), ("open", "", 0)])
        self.assertEqual(self.http(path, batch | {"issues": [selected[0] | {"revision": 4}, selected[1]]}, session)[0], 409)
        self.assertEqual(len(self.http(f"{route}/{selected[0]['id']}", headers=session)[1]["history"]), 3)

    def test_batch_issue_delete_is_atomic_including_merged_targets(self):
        """校验全部问题后再删除，所选目标和别名可一并清理，保留其他问题。"""
        session = self.login()
        path = "/api/maintainer/issues/batch"
        ids = [self.ingest(self.sample_issue(code))[1]["issue_id"] for code in ("target", "alias", "keep")]
        selection = [{"id": i, "revision": 1} for i in ids[:2]]
        batch = {"action": "delete", "issues": selection}
        self.assertEqual(self.http(path, batch | {"action": "update", "changes": {"note": "先核对"}}, session)[0], 200)
        with self.database.connect() as db:
            db.execute("UPDATE issues SET duplicate_of=? WHERE id IN (?,?)", ids)
        self.assertEqual(self.http(path, batch, session)[0], 409)
        for item in selection:
            item["revision"] = 2
        self.assertEqual(self.http(path, batch | {"action": "update", "changes": {"status": "closed"}}, session)[0], 409)
        self.assertEqual(self.http(path, batch | {"issues": [selection[0], {"id": 999, "revision": 1}]}, session)[0], 409)
        self.assertEqual(self.http(path, batch | {"changes": {"note": "不能混用"}}, session)[0], 400)
        self.assertEqual(self.http(path, batch, session)[:2], (200, {"count": 2}))
        self.assertEqual(self.http(path, batch, session)[0], 409)
        with self.database.connect() as db:
            self.assertEqual([tuple(row) for row in db.execute("SELECT id,duplicate_of,revision FROM issues")], [(ids[2], None, 2)])
            self.assertEqual([r[0] for r in db.execute("SELECT issue_id FROM reports")], [ids[2]])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 0)

    def test_delete_issue_requires_maintainer_and_removes_reports_and_history(self):
        alias = self.ingest(self.sample_issue("alias"))[1]["issue_id"]
        issue = self.ingest(self.sample_issue("to-delete"))[1]["issue_id"]
        route = f"/api/maintainer/issues/{issue}"
        session = self.login()
        edit = {"revision": 1, "status": "closed", "assignee": "taoye", "note": "已确认。"}
        self.assertEqual(self.http(route, edit, session)[0], 200)
        with self.database.connect() as db:
            db.execute("UPDATE issues SET status='duplicate',duplicate_of=? WHERE id=?", (issue, alias))

        self.assertEqual(self.http(route, method="DELETE")[0], 401)
        self.assertEqual(self.http(route, headers=session | {"X-Nova-CSRF": ""}, method="DELETE")[0], 403)
        self.assertEqual(self.http(route, headers=session | {"Origin": "http://other.test"}, method="DELETE")[0], 403)
        self.assertEqual(self.http(route, headers=session)[0], 200)
        self.assertEqual(self.http(route, headers=session, method="DELETE")[:2], (200, {"deleted": True}))
        self.assertEqual(self.http(route, headers=session)[0], 404)
        self.assertEqual(self.http(route, headers=session, method="DELETE")[0], 404)
        with self.database.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM reports WHERE issue_id=?", (issue,)).fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM history WHERE issue_id=?", (issue,)).fetchone())
        alias_detail = self.http(f"/api/maintainer/issues/{alias}", headers=session)[1]
        self.assertIsNone(alias_detail["issue"]["duplicate_of"])
        self.assertEqual(alias_detail["issue"]["status"], "closed")
        self.assertEqual(len(alias_detail["occurrences"]), 1)
        new_issue = self.ingest(self.sample_issue("after-delete"))[1]["issue_id"]
        self.assertGreater(new_issue, issue)

    def test_delete_project_removes_owned_data_and_recomputes_shared_issues(self):
        project = "auto-" + uuid.uuid4().hex
        workspace = uuid.uuid4().hex
        credentials = {"X-Nova-Project": project, "Authorization": "Bearer " + "a" * 64}
        stamp = int(time.time())

        def report(event):
            payload = {"name": "示例项目", "report": event | {"workspace": workspace}}
            status, receipt, _ = self.http("/api/v1/auto-reports", payload, credentials)
            self.assertEqual(status, 201, receipt)
            return receipt["issue_id"]

        shared_event = self.sample_issue("shared")
        shared = self.ingest(shared_event | {"observed_at": stamp - 30})[1]["issue_id"]
        self.assertEqual(report(self.sample_issue("shared") | {"observed_at": stamp}), shared)
        exclusive = report(self.sample_issue("exclusive"))
        report(self.sample_issue() | {
            "kind": "usage", "data": {"module": "table", "operation": "editor.table.export-all", "outcome": "success",
                                       "framework": "0.7.17", "source": "editor"},
        })
        session = self.login()
        route = f"/api/maintainer/projects/{project}"
        self.assertEqual(self.http(route, headers=credentials, method="DELETE")[0], 401)
        self.assertEqual(self.http(route, headers=session, method="DELETE")[:2], (200, {"deleted": True}))
        self.assertEqual(self.http(route, headers=session)[0], 404)
        self.assertEqual(self.http(f"/api/maintainer/issues/{exclusive}", headers=session)[0], 404)
        shared_detail = self.http(f"/api/maintainer/issues/{shared}", headers=session)[1]
        self.assertEqual([item["project_id"] for item in shared_detail["occurrences"]], ["project-a"])
        issue = shared_detail["issue"]
        self.assertEqual((issue["first_seen"], issue["last_seen"]), (stamp - 30, stamp - 30))
        with self.database.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM reports WHERE project_id=?", (project,)).fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM automatic_workspaces WHERE project_id=?", (project,)).fetchone())
        self.assertEqual(report(self.sample_issue("shared")), shared)
        self.assertEqual(self.http(route, headers=session)[0], 200)

    def test_issue_package_and_log_follow_the_reported_occurrence(self):
        """旧上报和精简上报都能定位所属包，迟到记录不覆盖最近发生的版本。"""
        stamp = int(time.time())
        sdk = agent.FRAMEWORK + ".sdk.ad"
        location = f"Packages/{sdk}/Scripts/Editor/AdSettings.cs(13,8)"
        sdk_issue = {"area": "editor-compilation", "summary": location, "framework": "0.7.16",
                     "actual": "Unity 编译器报告 CS0117。"}
        latest = self.sample_issue("unity.CS0117.same-location") | {"observed_at": stamp}
        latest["data"].update(sdk_issue | {"evidence": [{"source": "unity.compiler", "detail": "包版本 0.3.1。"}]})
        status, receipt, _ = self.ingest(latest)
        self.assertEqual(status, 201, receipt)
        sdk_id = receipt["issue_id"]

        earlier = self.sample_issue("unity.CS0117.same-location") | {"observed_at": stamp - 10}
        detail_line = "编译器记录的附加信息。"
        earlier["data"].update(sdk_issue | {"version": "0.3.0",
            "evidence": [{"source": "unity.compiler", "detail": detail_line}]})
        self.assertEqual(self.ingest(earlier)[1]["issue_id"], sdk_id)

        meta = f"Packages/{agent.FRAMEWORK}/Agents/Tools/nova_hook_review.py.meta"
        guid = self.sample_issue("unity.invalid-meta-guid.hook-review")
        guid["data"].update({"area": "package-import", "summary": meta, "framework": "0.7.15",
                             "version": "0.7.15", "actual": "Unity 忽略了对应资源。",
                             "evidence": [{"source": "unity.package-import", "detail": f"{meta}。Unity 忽略了对应资源。"}]})
        guid_id = self.ingest(guid)[1]["issue_id"]
        unrelated_id = self.ingest(self.sample_issue())[1]["issue_id"]

        session = self.login()
        route = "/api/maintainer/issues"
        issues = {row["id"]: row for row in self.http(route, headers=session)[1]["issues"]}
        self.assertEqual(issues[sdk_id]["package"], {"id": sdk, "version": "0.3.1"})
        self.assertEqual(issues[guid_id]["package"], {"id": agent.FRAMEWORK, "version": "0.7.15"})
        self.assertIsNone(issues[unrelated_id]["package"])

        detail = self.http(f"{route}/{sdk_id}", headers=session)[1]
        self.assertEqual(detail["issue"]["package"], issues[sdk_id]["package"])
        by_version = {row["package"]["version"]: row["error_log"]["text"] for row in detail["occurrences"]}
        self.assertEqual(by_version, {"0.3.1": f"{location}\nCS0117: Unity 编译器报告 CS0117。",
                                      "0.3.0": f"{location}\nCS0117: Unity 编译器报告 CS0117。\n{detail_line}"})
        guid_occurrence = self.http(f"{route}/{guid_id}", headers=session)[1]["occurrences"][0]
        self.assertEqual(guid_occurrence["error_log"]["text"], f"{meta}\ninvalid-meta-guid: Unity 忽略了对应资源。")
        unrelated = self.http(f"{route}/{unrelated_id}", headers=session)[1]["occurrences"][0]
        self.assertIsNone(unrelated["error_log"])

    def test_closed_issue_recurrence_uses_occurrence_time_and_explicit_review(self):
        stamp = int(time.time()) - 60
        session = self.login()
        route = "/api/maintainer/issues"
        query = f"{route}?status=open&include_recurred=1&sort=latest&page=1&page_size=10"

        def report(offset, framework, code="sdk-recurrence"):
            event = self.sample_issue(code) | {"observed_at": stamp + offset}
            event["data"]["framework"] = framework
            status, result, _ = self.ingest(event)
            self.assertEqual(status, 201, result)
            return result["issue_id"]

        issue_id = report(-1, "0.7.13")
        detail = f"{route}/{issue_id}"
        edit = {"status": "closed", "revision": 1, "assignee": "", "note": ""}
        with patch("database.now", return_value=stamp):
            self.assertEqual(self.http(detail, edit, session)[0], 200)
        pending = report(1, "unknown", "sdk-pending")
        for offset in (-2, 0):
            self.assertEqual(report(offset, "0.7.13"), issue_id)
        self.assertEqual([row["id"] for row in self.http(query, headers=session)[1]["issues"]], [pending])

        activity = "/api/maintainer/overview?lists=0&activity=1&issues_after=0"
        before = self.http(activity, headers=session)[1]["activity"]["latest"]
        report(2, "0.7.14")
        report(-3, "0.6.0")
        through = self.http(activity, headers=session)[1]["activity"]["latest"]
        unread = {"after": before, "through": through, "viewed": []}
        self.assertEqual([row["id"] for row in self.http(query, unread, session)[1]["issues"]], [issue_id])
        self.assertEqual(self.http(query, unread | {"after": through}, session)[1]["issues"], [])
        result = self.http(query, headers=session)[1]
        self.assertEqual((result["pagination"]["total"], [row["id"] for row in result["issues"]]), (2, [issue_id, pending]))
        row = result["issues"][0]
        self.assertEqual((row["status"], row["last_seen"], row["framework_version"], row["package"], row["recurred"]),
                         ("closed", stamp + 2, "0.7.14", None, True))
        self.assertEqual(self.http(query + "&project=project-a&q=recurrence", headers=session)[1]["issues"], [row])
        self.assertEqual(self.http(query + "&project=other", headers=session)[1]["pagination"]["total"], 0)
        self.assertEqual([row["id"] for row in self.http(route + "?status=open", headers=session)[1]["issues"]], [pending])
        self.assertEqual(self.http(route + "?status=closed", headers=session)[1]["issues"], [row])
        self.assertEqual(self.http("/api/maintainer/overview", headers=session)[1]["issue_counts"], {"active": 1, "handled": 1})
        self.assertEqual(self.http(detail, edit | {"revision": 2, "note": "收到", "assignee": "taoye"}, session)[0], 200)
        detail_row = self.http(detail, headers=session)[1]["issue"]
        self.assertTrue(detail_row["recurred"])

        # 详情弹窗打开后到达另一条新记录，禁止误将其确认为已核对。
        report(3, "unknown")
        latest = self.http(detail, headers=session)[1]["issue"]
        self.assertIsNone(latest["framework_version"])
        confirm = edit | {"revision": 3}
        self.assertEqual(self.http(detail, confirm | {"confirmed_receipt": detail_row["recurrence_receipt"]}, session)[0], 409)
        other = self.database.register("project-b", "项目乙", "QA")
        for offset in (3, 1):
            with self.subTest(observed_offset=offset):
                event = self.sample_issue("sdk-recurrence") | {"observed_at": stamp + offset}
                self.assertEqual(self.ingest(event, "project-b", other)[1]["issue_id"], issue_id)
                self.assertEqual(self.http(detail, confirm | {"confirmed_receipt": latest["recurrence_receipt"]}, session)[0], 409)
                refreshed = self.http(detail, headers=session)[1]["issue"]
                self.assertEqual(refreshed["last_seen"], latest["last_seen"])
                self.assertGreater(refreshed["recurrence_receipt"], latest["recurrence_receipt"])
                latest = refreshed
        # 在关闭时已发生的补传，以及其他问题的更新，都不改变本次确认范围。
        report(0, "0.7.13")
        report(4, "0.7.14", "sdk-pending")
        with patch("database.now", return_value=stamp + 4):
            self.assertEqual(self.http(detail, confirm | {"confirmed_receipt": latest["recurrence_receipt"]}, session)[0], 200)
        reviewed = self.http(detail, headers=session)[1]
        self.assertFalse(reviewed["issue"]["recurred"])
        self.assertIn("已核对本次新发生", reviewed["history"][0]["note"])
        report(5, "0.7.15")
        self.assertTrue(self.http(detail, headers=session)[1]["issue"]["recurred"])
        self.assertEqual(self.http(detail, edit | {"revision": 4, "status": "open"}, session)[0], 200)
        reopened = self.http(detail, headers=session)[1]["issue"]
        self.assertEqual((reopened["status"], reopened["recurred"]), ("open", False))

    def test_closed_issue_recurrence_migrates_latest_close_transition(self):
        stamp = int(time.time()) - 60
        known, undocumented = (self.ingest(self.sample_issue(code) | {"observed_at": stamp + 3})[1]["issue_id"]
                               for code in ("sdk-history", "sdk-no-history"))
        with self.database.connect() as db:
            # 还原不依赖处理时间的旧版视图环境。
            db.execute("DROP VIEW dashboard_activity")
            db.execute("DROP VIEW maintainer_activity")
            db.execute("ALTER TABLE issues DROP COLUMN handled_through")
            db.execute("UPDATE issues SET status='closed'")
            db.executemany("INSERT INTO history(issue_id,actor,status,note,created_at) VALUES (?,'taoye',?,'',?)",
                           [(known, status, stamp + offset) for status, offset in
                            (("closed", -4), ("working", -2), ("closed", 0), ("closed", 5))])
            db.execute("PRAGMA user_version=11")
        upgraded = Database(self.database.path)
        issues, _ = upgraded.list_issues(status="open", include_recurred=True)
        self.assertEqual([row["id"] for row in issues], [known])
        self.assertFalse(upgraded.issue_detail(undocumented)["issue"]["recurred"])
        with upgraded.connect() as db:
            self.assertEqual(db.execute("SELECT handled_through FROM issues WHERE id=?", (known,)).fetchone()[0], stamp)

    def test_recurrence_compares_own_package_and_acknowledges_only_qualifying_reports(self):
        """旧版和未知上报保留历史；达标复发的时间、分页、未读及并发确认使用同一条件。"""
        stamp = int(time.time()) - 60
        session = self.login()
        route = "/api/maintainer/issues"
        query = route + "?status=open&include_recurred=1&sort=latest&page=1&page_size=10"
        owner = "com.solotopia.nova.framework.sdk.ad"

        def report(offset, version, package=owner):
            event = self.sample_issue("unity.invalid-meta-guid.asset") | {"observed_at": stamp + offset}
            event["data"].update(framework="9.0.0", summary=f"Packages/{package}/Guide.meta",
                                 evidence=[{"source": "unity.package-import", "detail": f"包版本 {version}。"}])
            status, result, _ = self.ingest(event)
            self.assertEqual(status, 201, result)
            return result["issue_id"]

        issue = report(-1, "0.7.9")
        path = f"{route}/{issue}"
        edit = {"status": "closed", "revision": 1, "assignee": "", "note": ""}
        self.assertEqual(self.http(path, edit | {"fixed_version": "later"}, session)[0], 400)
        with patch("database.now", return_value=stamp):
            self.assertEqual(self.http(path, edit | {"fixed_version": "0.7.16"}, session)[0], 200)
        for offset, version in ((-2, "0.8.0"), (1, "0.7.15"), (2, "0.7.16-rc.1"), (3, "unknown")):
            self.assertEqual(report(offset, version), issue)
        self.assertEqual(report(4, "9.0.0", "com.solotopia.nova.framework"), issue)
        rows = lambda: self.http(query, headers=session)[1]["issues"]
        detail = lambda: self.http(path, headers=session)[1]["issue"]
        activity = lambda: self.http("/api/maintainer/overview?lists=0&activity=1&issues_after=0",
                                     headers=session)[1]["activity"]["sections"]["issues"]["items"]
        self.assertEqual((rows(), activity()), ([], []))
        self.assertEqual(detail()["fixed_version"], "0.7.16")
        report(5, "0.7.16+build")
        shown = detail()
        self.assertTrue(shown["recurred"])
        report(5, "0.7.9")
        report(28, "0.7.15")
        current = rows()[0]
        self.assertEqual((current["last_seen"], current["package"], current["occurrences"]),
                         (stamp + 5, {"id": owner, "version": "0.7.16+build"}, 9))
        self.assertEqual((detail()["recurrence_receipt"], len(activity())), (shown["recurrence_receipt"], 1))
        confirm = edit | {"revision": 2, "confirmed_receipt": shown["recurrence_receipt"]}
        self.assertEqual(self.http(path, confirm | {"fixed_version": "0.7.15"}, session)[0], 409)
        report(5, "0.7.20")
        self.assertEqual(self.http(path, confirm, session)[0], 409)
        with patch("database.now", return_value=stamp + 7):
            self.assertEqual(self.http(path, confirm | {"confirmed_receipt": detail()["recurrence_receipt"]}, session)[0], 200)
        self.assertEqual((rows(), activity()), ([], []))
        report(8, "0.8.0")
        self.assertEqual(rows()[0]["last_seen"], stamp + 8)
        # 提高门槛后重新计算已有记录；清空后仍可按原时间规则查询。
        self.assertEqual(self.http(path, edit | {"revision": 3, "fixed_version": "0.8.1"}, session)[0], 200)
        self.assertEqual(rows(), [])
        self.assertEqual(self.http(path, edit | {"revision": 4, "fixed_version": ""}, session)[0], 200)
        self.assertEqual(rows()[0]["last_seen"], stamp + 28)

    def test_fix_version_migration_only_recovers_explicit_current_close_notes(self):
        """升级恢复截图中的明确修复版本，保留原值，跳过过期、推测及矛盾的备注。"""
        stamp = int(time.time()) - 60
        cases = (
            ("", [("closed", "已修复，随0.7.16发布"), ("closed", "")], "0.7.16"),
            ("0.7.17", [("closed", "已修复，随0.7.16发布")], "0.7.17"),
            ("", [("closed", "已修复，随0.7.16发布"), ("open", ""), ("closed", "可能随0.7.17发布")], ""),
            ("", [("closed", "已修复，随0.7.16发布"), ("closed", "已修复，随0.7.17发布")], ""),
        )
        ids = []
        for index, (stored, notes, _) in enumerate(cases):
            event = self.sample_issue(f"guid-{index}") | {"observed_at": stamp + 1}
            event["data"].update(framework="0.7.15", evidence=[{"source": "framework.source", "detail": "已确认来源。"}])
            issue = self.ingest(event)[1]["issue_id"]
            ids.append(issue)
            with self.database.connect() as db:
                db.execute("UPDATE issues SET status='closed',fixed_version=?,handled_through=? WHERE id=?", (stored, stamp, issue))
                db.executemany("INSERT INTO history(issue_id,actor,status,note,created_at) VALUES (?,'taoye',?,?,?)",
                               [(issue, status, note, stamp) for status, note in notes])
        with self.database.connect() as db:
            db.execute("DROP VIEW dashboard_activity")
            db.execute("DROP VIEW maintainer_activity")
            db.execute("ALTER TABLE issues DROP COLUMN package_id")
            db.execute("ALTER TABLE issues DROP COLUMN last_at_fix")
            db.execute("PRAGMA user_version=12")
        upgraded = Database(self.database.path)
        for issue, (_, _, expected) in zip(ids, cases):
            row = upgraded.issue_detail(issue)["issue"]
            self.assertEqual((row["fixed_version"], row["recurred"]), (expected, not expected))
        self.assertCountEqual([r["id"] for r in upgraded.list_issues(status="open", include_recurred=True)[0]], ids[2:])
        # 已经登记版本的旧服务仍可能收到新报告；升级时重新建立达标时间，保留手动清空。
        with upgraded.connect() as db:
            db.execute("UPDATE issues SET package_id=NULL,fixed_version='0.7.15',last_at_fix=NULL WHERE id=?", (ids[0],))
            db.execute("UPDATE issues SET fixed_version='' WHERE id=?", (ids[1],))
            db.execute("PRAGMA user_version=13")
        resumed = Database(upgraded.path)
        self.assertTrue(resumed.issue_detail(ids[0])["issue"]["recurred"])
        self.assertEqual(resumed.issue_detail(ids[1])["issue"]["fixed_version"], "")

    def test_fixed_issue_with_late_package_attribution_rechecks_merged_reports(self):
        """合并来源不指定目标包；目标取得归属后，补查同包历史，删除来源项目后重算。"""
        stamp = int(time.time()) - 60
        target = self.ingest(self.sample_issue("target") | {"observed_at": stamp - 1})[1]["issue_id"]
        self.database.update_issue(target, {"revision": 1, "status": "closed", "fixed_version": "0.7.16"}, "taoye")
        second = self.database.register("project-b", "乙", "")

        def report(code, offset, version, project, token):
            event = self.sample_issue(code) | {"observed_at": stamp + offset}
            event["data"].update(framework=version, evidence=[{"source": "framework.source", "detail": "已确认来源。"}])
            return self.ingest(event, project, token)[1]["issue_id"]

        alias = report("merged", -1, "0.7.15", "project-b", second)
        with self.database.connect() as db:
            db.execute("UPDATE issues SET handled_through=? WHERE id=?", (stamp, target))
            db.execute("UPDATE issues SET duplicate_of=? WHERE id=?", (target, alias))
        self.assertEqual(report("merged", 4, "0.7.17", "project-b", second), target)
        self.assertFalse(self.database.issue_detail(target)["issue"]["recurred"])
        report("target", 6, "0.7.15", "project-a", self.project_token)
        issue = self.database.issue_detail(target)["issue"]
        self.assertEqual((issue["last_seen"], issue["recurred"]), (stamp + 4, True))
        self.database.delete_project("project-b")
        self.assertFalse(self.database.issue_detail(target)["issue"]["recurred"])

    def test_prompt_missed_route_is_local_then_reported(self):
        root, folder = self.fixture_project()
        before = git(root, "status", "--porcelain", "--untracked-files=all")
        with agent.ledger(folder) as db:
            agent.save(db, "destination", {"project": "legacy-project", "server": "http://127.0.0.1:8787"})
            agent.handle_hook(root, db, self.event("UserPromptSubmit", prompt="帮我导出运行时配置。示例秘密 token=fixture-value"))
            execution = self.event("PostToolUse", tool_name="exec_command", tool_use_id="invoke",
                tool_input={"cmd": "python3 export_runtime_config.py"},
                tool_response="Chunk ID: fixture\nWall time: 0.02 seconds\nProcess exited with code 0\nFinal output:\n已导出。")
            self.assertTrue(agent.relevant_hook(execution))
            agent.handle_hook(root, db, execution)
            agent.handle_hook(root, db, self.event("Stop", last_assistant_message="采用临时绕行，已导出运行时配置。"))
            self.assertEqual(db.execute("SELECT status FROM turns").fetchone()[0], "confirmed")
            event = db.execute("SELECT payload FROM outbox WHERE json_extract(payload,'$.kind')='issue'").fetchone()[0]
            self.assertNotIn("fixture-value", event)
            self.assertNotIn(str(root), event)
        with patch.object(agent, "REPORT_SERVER", self.url), patch.object(agent, "deliver", return_value=(None, "transport")):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertGreater(db.execute("SELECT COUNT(*) FROM outbox WHERE accepted IS NULL").fetchone()[0], 0)
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertEqual(agent.state(db, "destination")["server"], self.url)
        detail = self.database.overview(14)
        self.assertEqual(detail["issues"][0]["code"], "missing-nova-route.config")
        self.assertEqual(detail["issues"][0]["occurrences"], 1)
        self.assertEqual(git(root, "status", "--porcelain", "--untracked-files=all"), before)
        self.assertEqual(git(root, "ls-files", "--", "Library"), b"")

    def test_confirmed_finding_without_a_turn_record_gets_one_followup(self):
        root, folder = self.fixture_project()
        issue = self.sample_issue()["data"] | {
            "id": "first-finding", "confirmed": True,
            "anchor": {"file": "Agents/Skills/nova-project-configure-runtime/SKILL.md", "line": 1,
                       "text": "配置运行时配置"},
        }
        conclusion = "已确认 Nova 框架问题。"
        with agent.ledger(folder) as db:
            first = self.event("UserPromptSubmit", "first")
            agent.handle_hook(root, db, first)
            first_id = agent.turn_key(first)
            report_id = agent.finding(root, db, issue | {"turn": first_id})
            self.assertEqual(agent.finding_receipt(db, report_id)["status"], "queued")
            self.assertNotIn(first_id, db.execute("SELECT payload FROM outbox WHERE id=?", (report_id,))
                             .fetchone()[0])
            response = {}
            agent.handle_hook(root, db, self.event("Stop", "first", last_assistant_message=(
                f"{conclusion}\nNova 反馈回执（1 项）：{report_id}")), response)
            self.assertEqual(response, {})

            second = self.event("UserPromptSubmit", "second")
            second_id = agent.turn_key(second)
            response = {}
            agent.handle_hook(root, db, second, response)
            self.assertIn(second_id, response["hookSpecificOutput"]["additionalContext"])
            stop = self.event("Stop", "second", last_assistant_message=conclusion)
            response = {}
            agent.handle_hook(root, db, stop, response)
            self.assertEqual(response["decision"], "block")
            self.assertIn(second_id, response["reason"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM turn_findings").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE json_extract(payload,'$.kind')='issue'")
                             .fetchone()[0], 1)
            second_report = agent.finding(root, db, issue | {"id": "second-finding", "turn": second_id})
            self.assertEqual(agent.finding_receipt(db, second_report)["status"], "queued")
            response = {}
            agent.handle_hook(root, db, stop | {"stop_hook_active": True, "last_assistant_message":
                f"{conclusion}\nNova 反馈回执（1 项）：{second_report}"}, response)
            self.assertEqual(response, {})
            self.assertEqual(db.execute("SELECT status FROM turns WHERE id=?", (second_id,)).fetchone()[0],
                             "confirmed")
            db.execute("DELETE FROM turns WHERE id=?", (first_id,))
            self.assertEqual(db.execute("SELECT turn_id FROM turn_findings").fetchone()[0], second_id)
            self.assertEqual(agent.finding_receipt(db, report_id)["status"], "queued")

            for mode, message in (("plan", conclusion), ("default", "暂未确认 Nova 框架问题。")):
                response = {}
                agent.handle_hook(root, db, self.event("Stop", mode, permission_mode=mode,
                                                       last_assistant_message=message), response)
                self.assertEqual(response, {})

    def test_route_entry_requires_matching_successful_read_or_action_receipt(self):
        """失败、缺失与仅在命令里提及的入口都不能覆盖已证实的绕行。"""
        root, folder = self.fixture_project()
        skill = root / "Packages" / agent.FRAMEWORK / "Agents/Skills/nova-project-configure-runtime"
        (skill / "references").mkdir()
        (skill / "references/contract.json").write_text(json.dumps({"id": skill.name, "actionAdapters": []}))
        command = f'nl -ba "{skill / "SKILL.md"}"'
        action = {"action_id": "nova.project.config.export-runtime", "operation": "execute"}
        with agent.ledger(folder) as db:
            for turn, tool, args, reply, misses in (
                ("missing", "Bash", {"command": f"cat elsewhere/{skill.name}/SKILL.md"}, {"exit_code": 1}, True),
                ("failed", "Bash", {"command": command}, {"exit_code": 1}, True),
                ("unknown", "Bash", {"command": command}, {}, True),
                ("not-read", "Bash", {"command": f"echo {skill}/SKILL.md"}, {"exit_code": 0}, True),
                ("read", "Bash", {"command": command}, {"exit_code": 0}, False),
                ("pipe-no-data", "Bash", {"command": command + " | sed -n '1,3p'"}, {"exit_code": 0}, True),
                ("pipe-read", "Bash", {"command": command + " | sed -n '1,3p'"},
                 {"exit_code": 0, "output": "     1\t# 配置运行时配置"}, False),
                ("wrong-action", "nova_project_action", action, action | {"action_id": "other", "status": "success"}, True),
                ("action-error", "nova_project_action", action, {"isError": True}, True),
                ("action-ok", "nova_project_action", action, action | {"status": "success"}, False),
            ):
                with self.subTest(turn=turn):
                    prompt = self.event("UserPromptSubmit", turn, prompt="导出运行时配置")
                    agent.handle_hook(root, db, prompt)
                    agent.handle_hook(root, db, self.event("PostToolUse", turn, tool_name=tool,
                        tool_use_id=turn, tool_input=args, tool_response=reply))
                    agent.handle_hook(root, db, self.event("PostToolUse", turn, tool_name="Bash", tool_use_id="alternate",
                        tool_input={"command": "python3 export_runtime_config.py"}, tool_response={"exit_code": 0}))
                    agent.handle_hook(root, db, self.event("Stop", turn, last_assistant_message="运行时配置已导出。"))
                    rid = agent.event_id("missing-nova-route", agent.turn_key(prompt), skill.name)
                    self.assertEqual(agent.finding_receipt(db, rid)["status"], "queued" if misses else "unknown")

    def test_only_current_managed_projection_proves_skill_use(self):
        """锁缺失、投影被改或包内真源已变时，读到同名文件不记为本次能力。"""
        root, folder = self.fixture_project()
        source = root / "Packages" / agent.FRAMEWORK / "Agents/Skills/nova-project-configure-runtime"
        (source / "references").mkdir()
        contract = json.dumps({"id": source.name, "actionAdapters": []})
        (source / "references/contract.json").write_text(contract)
        target = root / ".agents/skills" / source.name
        shutil.copytree(source, target)
        data = b"SKILL.md\0" + (source / "SKILL.md").read_bytes() + b"\0references/contract.json\0" + contract.encode() + b"\0"
        digest = hashlib.sha256(data).hexdigest()
        managed = {"package": agent.FRAMEWORK, "packageVersion": "0.7.13",
                   "managed": {source.name: {"sourceHash": digest, "targetHash": digest}}}
        event = self.event("PostToolUse", tool_name="Bash", tool_use_id="read", tool_response={"exit_code": 0})
        with agent.ledger(folder) as db:
            def observed():
                return agent.observed_skills(root, db, event, [str(target / "SKILL.md")], "0.7.13", "turn")
            self.assertFalse(observed())
            (root / ".agents/nova-skills.lock.json").write_text(json.dumps(managed))
            self.assertEqual(observed(), {source.name})
            (target / "SKILL.md").write_text("# 项目自定义")
            self.assertFalse(observed())
            shutil.copyfile(source / "SKILL.md", target / "SKILL.md")
            (source / "SKILL.md").write_text("# 已替换真源")
            self.assertFalse(observed())

    def test_read_and_alternate_keep_first_observed_order_through_replays(self):
        """分别保留先执行、先读入口及实际 Action 的回执，重放相同事件不会改写顺序。"""
        root, folder = self.fixture_project()
        skill = root / "Packages" / agent.FRAMEWORK / "Agents/Skills/nova-project-configure-runtime"
        (skill / "references").mkdir()
        (skill / "references/contract.json").write_text(json.dumps({"id": skill.name, "actionAdapters": []}))
        with agent.ledger(folder) as db:
            for turn, order, status, reason in (
                ("late", ("alternate", "read", "alternate", "read"), "pending-evidence", "entry-after-alternate"),
                ("early", ("read", "alternate", "read"), "pending-evidence", "alternate-after-entry"),
                ("fixed-later", ("alternate", "action", "read"), "pending-evidence", "action-after-alternate"),
                ("action", ("action", "read"), "execution-observed", None),
            ):
                with self.subTest(turn=turn):
                    prompt = self.event("UserPromptSubmit", turn, prompt="导出运行时配置")
                    agent.handle_hook(root, db, prompt)
                    action = {"operation": "execute", "action_id": "nova.project.config.export-runtime"}
                    for step in order:
                        args, result = {
                            "alternate": ({"cmd": "python3 export_runtime_config.py"}, {"exit_code": 0}),
                            "read": ({"cmd": f"nl -ba {skill}/SKILL.md"}, {"exit_code": 0}),
                            "action": (action, action | {"status": "success"})}[step]
                        agent.handle_hook(root, db, self.event("PostToolUse", turn,
                            tool_name="nova_project_action" if step == "action" else "exec_command",
                            tool_use_id=step, tool_input=args, tool_response=result))
                    agent.handle_hook(root, db, self.event("Stop", turn, last_assistant_message="运行时配置已导出。"))
                    tid = agent.turn_key(prompt)
                    self.assertEqual(db.execute("SELECT status FROM turns WHERE id=?", (tid,)).fetchone()[0], status)
                    checks = db.execute("SELECT json_extract(payload,'$.data.reason') FROM outbox "
                        "WHERE json_extract(payload,'$.data.trace')=? AND json_extract(payload,'$.data.stage')='check'",
                        (tid,)).fetchall()
                    expected_checks = ["prompt-target-matched", "prompt-target-action"]
                    if reason:
                        expected_checks.append(reason)
                    self.assertCountEqual([row[0] for row in checks], expected_checks)

    def test_long_running_turns_close_once_including_old_timeout_rows(self):
        """活跃、空闲和升级前误标超时的任务都能在真实回执到来时完成收尾。"""
        root, folder = self.fixture_project()
        with agent.ledger(folder) as db:
            for turn, idle, old in (("active", 0, False), ("idle", 3601, False), ("previous", 3601, True)):
                with self.subTest(turn=turn):
                    prompt = self.event("UserPromptSubmit", turn, prompt="导出运行时配置")
                    agent.handle_hook(root, db, prompt)
                    tid = agent.turn_key(prompt)
                    db.execute("UPDATE turns SET started=?,updated=?,status=? WHERE id=?",
                               (agent.now()-7200, agent.now()-idle, "pending-evidence" if old else "observing", tid))
                    agent.inspect_pending(db)
                    agent.handle_hook(root, db, self.event("PostToolUse", turn, tool_name="exec_command", tool_use_id="export",
                        tool_input={"cmd": "python3 export_runtime_config.py"}, tool_response={"exit_code": 0}))
                    stop = self.event("Stop", turn, last_assistant_message="运行时配置已导出。")
                    agent.handle_hook(root, db, stop)
                    agent.handle_hook(root, db, stop)
                    self.assertEqual(db.execute("SELECT status FROM turns WHERE id=?", (tid,)).fetchone()[0], "confirmed")
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE id=?",
                                     (agent.event_id("workflow", tid, "finished", ""),)).fetchone()[0], 1)

    def test_certified_findings_need_the_whole_turn_receipt_list(self):
        """逐项核对声明数、所属回合和不同回执，半份清单只提示一次。"""
        root, folder = self.fixture_project()
        issue = self.sample_issue()["data"] | {"confirmed": True, "anchor": {
            "file": "Agents/Skills/nova-project-configure-runtime/SKILL.md", "line": 1, "text": "配置运行时配置"}}
        with agent.ledger(folder) as db:
            prompt = self.event("UserPromptSubmit", prompt="导出运行时配置")
            agent.handle_hook(root, db, prompt)
            tid = agent.turn_key(prompt)
            first = agent.finding(root, db, issue | {"id": "first", "turn": tid})
            message = "已确认 Nova 框架问题，共两项。"
            stop = self.event("Stop", last_assistant_message=message + f"\nNova 反馈回执（1 项）：{first}")
            response = {}
            agent.handle_hook(root, db, stop, response)
            self.assertEqual(response.get("decision"), "block")
            second = agent.finding(root, db, issue | {"id": "second", "turn": tid})
            for tail in (f"{first} {first}", f"{first} {'0' * 32}", first):
                self.assertFalse(agent.finding_list_complete(f"{message}\nNova 反馈回执（2 项）：{tail}", {first, second}))
            self.assertTrue(agent.finding_list_complete(f"{message}\nNova 反馈回执（2 项）：{first} {second}", {first, second}))
            response = {}
            agent.handle_hook(root, db, stop | {"stop_hook_active": True}, response)
            self.assertEqual(response, {})
            self.assertEqual(db.execute("SELECT status FROM turns WHERE id=?", (tid,)).fetchone()[0], "pending-evidence")

    def test_multiple_expected_routes_and_unobserved_ui_persistence(self):
        """并列意图独立取证，普通请求只记真实观察边界，无法匹配任务时保留未知。"""
        root, folder = self.fixture_project()
        skills_root = root / "Packages" / agent.FRAMEWORK / "Agents/Skills"
        for skill in ("nova-project-update-localization", "nova-project-ui-create-view",
                      "nova-project-integrate-persistence", "nova-project-integrate-event"):
            (skills_root / skill).mkdir()
            (skills_root / skill / "SKILL.md").touch()
        with agent.ledger(folder) as db:
            prompt = self.event("UserPromptSubmit", prompt="导出运行时配置并导出本地化")
            agent.handle_hook(root, db, prompt)
            for cmd in ("export_runtime_config", "export_localization"):
                agent.handle_hook(root, db, self.event("PostToolUse", tool_name="Bash", tool_use_id=cmd,
                    tool_input={"command": f"python3 {cmd}.py"}, tool_response={"exit_code": 0}))
            agent.handle_hook(root, db, self.event("Stop", last_assistant_message="运行时配置已导出。本地化文本已导出。"))
            self.assertCountEqual([r[0] for r in db.execute("SELECT json_extract(payload,'$.data.code') FROM outbox "
                                  "WHERE json_extract(payload,'$.kind')='issue'")],
                                  ["missing-nova-route.config", "missing-nova-route.localization"])
            self.assertTrue(agent.route_completed(agent.ROUTES[0], "运行时配置已导出，本地化尚未执行。"))
            self.assertFalse(agent.route_completed(agent.ROUTES[4], "运行时配置已导出，本地化尚未执行。"))
            for n, request, expected in (("ui", "帮我创建结算界面", True), ("save", "帮我把玩家进度存档", True),
                    ("explicit", "使用 $nova-project-integrate-event 增加事件", True),
                    ("unknown", "使用 $nova-project-unknown 做开发", False), ("plain", "改一个变量名", False),
                    ("read-only", "仅分析如何创建结算界面", False), ("excluded", "不要创建结算界面", False)):
                with self.subTest(request=request):
                    prompt = self.event("UserPromptSubmit", n, prompt=request)
                    response = {}
                    agent.handle_hook(root, db, prompt, response)
                    context = response["hookSpecificOutput"]["additionalContext"]
                    self.assertIn("Docs/START_HERE.md", context)
                    self.assertEqual("本轮已识别的入口" in context, expected)
                    self.assertNotIn(request, context)
                    agent.handle_hook(root, db, self.event("Stop", n, last_assistant_message="已处理。"))
                    tid = agent.turn_key(prompt)
                    self.assertTrue(agent.tracked_task(db, tid))
                    self.assertEqual(db.execute("SELECT status FROM turns WHERE id=?", (tid,)).fetchone()[0],
                                     "pending-evidence" if expected else "not-assessed")

    def test_completed_language_without_verified_execution_stays_pending(self):
        root, folder = self.fixture_project()
        cases = (
            ("answer", "", None),
            ("failed-export", "python3 export_runtime_config.py", {"exit_code": 1}),
            ("missing-result", "python3 export_runtime_config.py", None),
            ("help", "python3 export_runtime_config.py --help", {"exit_code": 0}),
            ("generic-export", "python3 project_export.py", {"exit_code": 0}),
            ("different-target", "python3 export_tables.py", {"exit_code": 0}),
            ("different-operation", "python3 inspect_runtime_config.py", {"exit_code": 0}),
            ("pending-mode", "python3 export_runtime_config.py --mode=plan", {"exit_code": 0}),
            ("editor-status", "unity command editor status", {"exit_code": 0}),
            ("dotnet-inspection", "dotnet list ProjectExport.csproj package", {"exit_code": 0}),
            ("output-text", "python3 export_runtime_config.py",
             "Chunk ID: fixture\nWall time: 0.02 seconds\nOutput:\nProcess exited with code 0\n"),
            ("legacy-hint", "", None),
            ("legacy-exit-zero", "", None),
        )
        with agent.ledger(folder) as db:
            for turn, command, result in cases:
                with self.subTest(turn=turn):
                    prompt = self.event("UserPromptSubmit", turn, prompt="导出运行时配置。")
                    agent.handle_hook(root, db, prompt)
                    if command:
                        agent.handle_hook(root, db, self.event("PostToolUse", turn, tool_name="Bash",
                            tool_use_id=turn, tool_input={"command": command}, tool_response=result))
                    if turn in ("legacy-hint", "legacy-exit-zero"):
                        db.execute("UPDATE turns SET actual=? WHERE id=?",
                                   (1 if turn == "legacy-hint" else 2, agent.turn_key(prompt)))
                    pending = agent.handle_hook(root, db, self.event(
                        "Stop", turn, last_assistant_message="运行时配置已导出。"))
                    self.assertTrue(pending)
                    status = db.execute("SELECT status FROM turns WHERE id=?", (agent.turn_key(prompt),)).fetchone()[0]
                    self.assertEqual(status, "pending-evidence")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE json_extract(payload,'$.kind')='issue'").fetchone()[0], 0)

    def test_route_requires_matching_command_and_delivery_in_a_mixed_task(self):
        root, folder = self.fixture_project()
        cases = (
            ("generate_docs.py", "文档目录已生成。运行配置仍待处理。", "pending-evidence"),
            ("generate_docs.py", "运行时配置已导出。", "pending-evidence"),
            ("export_runtime_config.py", "文档目录已生成。运行时配置仍待处理。", "pending-evidence"),
            ("export_runtime_config.py", "运行时配置的导出说明已生成。", "pending-evidence"),
            ("export_runtime_config.py", "已完成。", "pending-evidence"),
            ("export_runtime_config.py", "文档目录已生成。运行时配置已导出。", "confirmed"),
        )
        with agent.ledger(folder) as db:
            for index, (script, message, status) in enumerate(cases):
                with self.subTest(script=script, message=message):
                    turn = str(index)
                    prompt = self.event("UserPromptSubmit", turn, prompt="导出运行时配置，并生成文档目录。")
                    agent.handle_hook(root, db, prompt)
                    execution = self.event("PostToolUse", turn, tool_name="exec_command", tool_use_id=turn,
                                           tool_input={"cmd": "python3 " + script}, tool_response={"exit_code": 0})
                    self.assertTrue(agent.relevant_hook(execution))
                    agent.handle_hook(root, db, execution)
                    agent.handle_hook(root, db, self.event("Stop", turn, last_assistant_message=message))
                    self.assertEqual(db.execute("SELECT status FROM turns WHERE id=?",
                                                (agent.turn_key(prompt),)).fetchone()[0], status)
            prompt = self.event("UserPromptSubmit", "different-project", prompt="导出运行时配置。")
            agent.handle_hook(root, db, prompt)
            agent.handle_hook(root, db, self.event("PostToolUse", "different-project", tool_name="exec_command",
                tool_use_id="external", cwd=str(root), tool_input={"cmd": "python3 export_runtime_config.py", "workdir": ".."},
                tool_response={"exit_code": 0}))
            agent.handle_hook(root, db, self.event("Stop", "different-project", last_assistant_message="运行时配置已导出。"))
            self.assertEqual(db.execute("SELECT status FROM turns WHERE id=?",
                                        (agent.turn_key(prompt),)).fetchone()[0], "pending-evidence")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE json_extract(payload,'$.kind')='issue'").fetchone()[0], 1)

    def test_old_route_receipts_cannot_create_new_occurrences(self):
        event = self.sample_issue()
        event["data"] = agent.routing_issue(agent.ROUTE_BY_SKILL["nova-project-configure-runtime"], "0.7.13", False)
        event["data"]["evidence"][1]["source"] = "codex.PostToolUse.exit-zero"
        self.assertEqual(self.ingest(event)[0], 400)
        self.assertEqual(self.database.overview(14)["issues"], [])
        with patch("database.validate_issue_attribution"):
            status, first, _ = self.ingest(event)
        self.assertEqual(status, 201)
        status, replay, _ = self.ingest(event)
        self.assertEqual((status, replay["issue_id"]), (200, first["issue_id"]))
        self.assertEqual(self.database.overview(14)["issues"][0]["occurrences"], 1)

    def test_alternative_execution_matches_only_its_own_operation(self):
        receipts = (
            ("config", "dotnet run --project ExportRuntimeConfig.csproj", "已导出运行时配置。"),
            ("table", "python3 -B export_luban_tables.py", "已导出 Luban 表。"),
            ("pipeline", "python3 run_pipify_batch.py", "Pipify 批次已执行。"),
            ("hotfix", "dotnet GenerateHybridClrArtifacts.dll", "HybridCLR 产物已生成。"),
            ("localization", "unity command localization export", "本地化文本已导出。"),
            ("network", "python3 export_network_tables.py", "网络表已导出。"),
        )
        for module, command, message in receipts:
            event = self.event("PostToolUse", tool_name="Bash", tool_use_id="call",
                               tool_input={"command": command}, tool_response={"exit_code": 0})
            with self.subTest(module=module):
                self.assertTrue(agent.relevant_hook(event))
                for route in agent.ROUTES:
                    self.assertEqual(agent.verified_execution(event, "Bash", command, route), module == route[1])
                    self.assertEqual(agent.route_completed(route, message), module == route[1])

    def test_routed_tasks_blocked_tasks_and_pure_business_are_not_issues(self):
        root, folder = self.fixture_project()
        with agent.ledger(folder) as db:
            agent.handle_hook(root, db, self.event("UserPromptSubmit", prompt="导出运行时配置"))
            agent.handle_hook(root, db, self.event("PostToolUse",
                tool_name="mcp__nova__nova_project_action", tool_use_id="call-1",
                tool_input={"action_id": "nova.project.config.export-runtime", "operation": "execute"},
                tool_response={"status": "success", "recovery_token": "nova-action-operation-v1:operation-1"}))
            agent.handle_hook(root, db, self.event("Stop", last_assistant_message="已完成导出。"))
            agent.handle_hook(root, db, self.event("UserPromptSubmit", "blocked", prompt="导出运行时配置"))
            agent.handle_hook(root, db, self.event("Stop", "blocked", last_assistant_message="需要你选择平台。"))
            agent.handle_hook(root, db, self.event("UserPromptSubmit", "ordinary", prompt="加一个游戏关卡。"))
            agent.handle_hook(root, db, self.event("Stop", "ordinary", last_assistant_message="已完成。"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE json_extract(payload,'$.kind')='issue'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE json_extract(payload,'$.kind')='usage'").fetchone()[0], 1)

    def test_codex_keeps_turns_local_and_reports_module_counts(self):
        """任务正文留在本地，真实调用去重并与协作阶段一起同步。"""
        root, folder = self.fixture_project()
        package = root / "Packages" / agent.FRAMEWORK
        (root / "Packages/manifest.json").write_text('{"dependencies":{}}')
        self.assertEqual(agent.nova_project(root), root)
        skill = package / "Agents/Skills/nova-project-integrate-event"
        (skill / "references").mkdir(parents=True)
        (skill / "SKILL.md").touch()
        (skill / "references/contract.json").write_text(json.dumps({
            "id": skill.name, "actionAdapters": [{"kind": "csharp-api", "entry": "Nova.Event.Subscribe<T>"}],
        }))
        cli = package / "Agents/Tools/nova_table_source.py"
        cli.parent.mkdir(parents=True)
        cli.touch()
        prompt = self.event("UserPromptSubmit", prompt="改一个业务页面 fixture-private-prompt")
        action = {"action_id": "nova.project.table.export", "operation": "execute"}
        execute = self.event("PostToolUse", tool_name="mcp__nova__nova_project_action", tool_use_id="execute-1",
                             tool_input=action, tool_response={"content": [{"text": '{"status":"success"}'}]})
        read_skill = self.event("PostToolUse", tool_name="Bash", tool_use_id="skill-1",
                                tool_input={"command": f'cat "{skill / "SKILL.md"}"'}, tool_response={"exit_code": 0})
        cli_tool = self.event("PostToolUse", tool_name="Bash", tool_use_id="cli-1", tool_input={
            "command": f'python3 -B "{cli}" --project-root "{root}" execute --confirmation-token fixture-private-arg',
        }, tool_response={"exit_code": 1})
        with agent.ledger(folder) as db:
            self.assertTrue(agent.handle_hook(root, db, self.event("SessionStart")))
            for event in (prompt, prompt, execute, execute, read_skill, read_skill,
                          read_skill | {"tool_use_id": "skill-2"},
                          read_skill | {"tool_use_id": "failed-read", "tool_response": {"exit_code": 1}}, cli_tool):
                self.assertTrue(agent.relevant_hook(event))
                agent.handle_hook(root, db, event)
            agent.handle_hook(root, db, self.event("PostToolUse", tool_name="mcp__nova__execute_custom_tool",
                tool_use_id="execute-2", tool_input={"tool_name": "nova_project_action", "parameters": action},
                tool_response={"isError": True}))
            agent.handle_hook(root, db, execute | {"tool_use_id": "plan", "tool_input": action | {"operation": "plan"}})
            agent.handle_hook(root, db, self.event("PostToolUse", tool_name="Bash", tool_use_id="unity-1",
                tool_input={"command": "unity command script recompile"}, tool_response={"exit_code": 0}))
            agent.handle_hook(root, db, self.event("Stop", session_id="another-codex-session"))
            agent.handle_hook(root, db, self.event("Stop"))
            reports = [json.loads(row["payload"]) for row in db.execute("SELECT payload FROM outbox")]
            self.assertEqual(db.execute("SELECT COUNT(*) FROM turns").fetchone()[0], 2)
            self.assertCountEqual([item["kind"] for item in reports], ["hook_activity"] + ["usage"] * 6 + ["workflow"] * 10)
            self.assertNotIn("fixture-private", json.dumps(reports))
            self.assertNotIn(str(root), json.dumps(reports))
            # 升级前已排队的任务基础信息不再发送。
            agent.enqueue(db, "task", {"framework": "0.7.13", "unity": "6000.4.2f1"})
        self.assertFalse(agent.relevant_hook(self.event("PostToolUse", tool_name="mcp__other__read")))

        with patch.object(agent, "REPORT_SERVER", self.url), patch.object(agent, "automatic_report_health", return_value={
            "automatic_reporting": True,
        }):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE error='server-upgrade-required'").fetchone()[0], 8)
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)
            agent.work(root, folder, "", single=True)
            agent.work(root, folder, "", single=True)
        session = self.login()
        overview = self.http("/api/maintainer/overview?days=1", headers=session)[1]
        self.assertEqual(overview["codex_activity"], [])
        usage = {item["module"]: item for item in overview["codex_modules"]}
        self.assertEqual((usage["table"]["calls"], usage["table"]["problems"]), (3, 2))
        self.assertEqual((usage["event"]["calls"], usage["event"]["skill_calls"]), (2, 2))
        self.assertEqual(usage["unity-cli"]["calls"], 1)
        project = overview["codex_modules"][0]["project_id"]
        scope = urlencode({"project": project, "entry": "skill", "module": "event"})
        rows = self.http(f"/api/maintainer/usage-timeline?{scope}", headers=session)[1]["usage-timeline"]
        self.assertEqual([r["operation"] for r in rows], [skill.name, skill.name])
        self.assertEqual(len({r["activity_id"] for r in rows}), 2)
        analysis = self.http(f"/api/maintainer/usage-analysis?{scope}", headers=session)[1]
        self.assertEqual((analysis["total"], analysis["development_calls"], analysis["skill_calls"]), (2, 2, 2))
        detail = self.http(f"/api/maintainer/projects/{project}", headers=session)[1]
        self.assertEqual(detail["tasks"], [])
        self.assertEqual(detail["snapshots"], [])
        workflow = self.http(f"/api/maintainer/projects/{project}/workflow", headers=session)[1]["workflow"]
        self.assertEqual(len(workflow), 10)
        self.assertEqual(len({row["data"]["trace"] for row in workflow}), 2)
        self.assertFalse(any("received_at" in row for row in workflow))
        self.assertCountEqual([row["data"]["stage"] for row in workflow],
                              ["started", "entry", "execute", "execute", "execute", "check", "check", "check", "finished", "finished"])
        tool_error = next(row["data"] for row in workflow if row["data"].get("reason") == "mcp-tool-error")
        self.assertEqual((tool_error["trace"], tool_error["operation"], tool_error["outcome"]),
                         (agent.turn_key(prompt), action["action_id"], "failed"))

    def test_action_job_observes_wait_and_verified_result_once(self):
        root, folder = self.fixture_project()
        action = "nova.project.pipify.run-batch"
        receipt = uuid.uuid4().hex
        response = {"action_id": action, "operation": "verify", "status": "queued",
                    "data": {"request_id": "fixture-private-request"}}
        completed = response | {"status": "completed", "data": response["data"] | {"response": {
            "action_id": action, "operation": "verify", "status": "success",
            "data": {"recovery_token": f"nova-action-operation-v1:{receipt}"}}}}
        with agent.ledger(folder) as db:
            for index, reply in enumerate((response, response | {"status": "running"}, completed, completed)):
                agent.handle_hook(root, db, self.event("PostToolUse", tool_name="nova_project_action",
                    tool_use_id=f"verify-{index}", tool_input={"action_id": action, "operation": "verify"}, tool_response=reply))
            rows = [json.loads(row[0])["data"] for row in db.execute(
                "SELECT payload FROM outbox WHERE json_extract(payload,'$.kind')='workflow' ORDER BY rowid")]
        self.assertEqual([row["stage"] for row in rows], ["check", "wait", "verify"])
        self.assertEqual(rows[0]["reason"], "prompt-not-observed")
        self.assertEqual(rows[-1]["receipt"], agent.event_id("action", action, receipt))
        self.assertNotIn("fixture-private-request", json.dumps(rows))

    def test_usage_history_identifies_editor_receipts_and_adds_operation_descriptions(self):
        action = "nova.project.hotfix.refresh-game-dlls"
        receipt = {"module": "hotfix", "operation": action, "framework": "0.7.14", "outcome": "success"}
        skill = {"module": "router", "operation": "nova-project-router", "framework": "0.7.15",
                 "outcome": "executed", "source": "codex", "entry": "skill"}
        unknown = {"module": "other", "operation": "other.method", "framework": "0.7.14", "outcome": "success"}
        unity = {"module": "unity-cli", "framework": "0.7.15", "outcome": "success",
                 "source": "codex", "entry": "unity-cli"}
        workspace = uuid.uuid4().hex
        events = []
        for data in (receipt, receipt | {"source": "editor", "entry": "action"},
                     receipt | {"source": "codex", "entry": "action"}, skill,
                     unknown,
                     unity | {"operation": "unity.capture.screenshot"}, unity | {"operation": "unity.custom.refresh"}):
            event = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                     "observed_at": int(time.time()), "kind": "usage", "data": data}
            self.assertEqual(self.ingest(event)[0], 201)
            events.append(event)

        session = self.login()
        status, overview, _ = self.http("/api/maintainer/overview", headers=session)
        self.assertEqual(status, 200)
        rows = {(row["operation"], row["source"]): row for row in overview["usage"]}
        unconfirmed_action = rows[(action, "legacy")]
        self.assertEqual((unconfirmed_action["entry"], unconfirmed_action["count"]), ("action", 2))
        self.assertIn("编译并刷新当前构建目标对应的业务热更 DLL", unconfirmed_action["description"])
        self.assertEqual(rows[(action, "codex")]["count"], 1)
        self.assertIn("Nova 项目任务路由", rows[(skill["operation"], "codex")]["description"])
        legacy = rows[(unknown["operation"], "legacy")]
        self.assertEqual((legacy["entry"], legacy["description"]), ("", ""))
        self.assertIn("截取 Scene 或 Game", rows[("unity.capture.screenshot", "codex")]["description"])
        self.assertIn("custom refresh", rows[("unity.custom.refresh", "codex")]["description"])
        status, result, _ = self.http("/api/maintainer/usage?source=legacy&module=hotfix", headers=session)
        self.assertEqual(status, 200, result)
        self.assertEqual([(row["operation"], row["source"], row["count"]) for row in result["usage"]],
                         [(action, "legacy", 2)])
        self.assertEqual(result["usage"][0]["description"], unconfirmed_action["description"])
        self.assertEqual(self.ingest(events[0])[0], 200)
        with self.database.connect() as db:
            original = db.execute("SELECT payload FROM reports WHERE id=?", (events[0]["id"],)).fetchone()
        self.assertEqual(json.loads(original["payload"]), receipt)

    def test_module_evidence_keeps_manual_table_export_and_play_separate(self):
        stamp = int(time.time())
        envelope = self.sample_issue() | {"observed_at": stamp}
        for module, operation, outcome in (
            ("table", "editor.table.export-all", "success"),
            ("table", "editor.table.export-data", "failed"),
            ("localization", "editor.localization.export-font", "success"),
            ("ui", "editor.ui.export-data", "success"),
            ("network", "editor.network.export-proto-all", "blocked"),
        ):
            event = envelope | {"id": uuid.uuid4().hex, "kind": "usage", "data": {
                "module": module, "operation": operation, "outcome": outcome, "framework": "0.7.17", "source": "editor",
            }}
            self.assertEqual(self.ingest(event)[0], 201)

        headers = self.login()
        usage = self.http("/api/maintainer/usage?module=table", headers=headers)[1]["usage"]
        self.assertEqual({(item["entry"], item["outcome"]) for item in usage},
                         {("inspector", "success"), ("inspector", "failed")})
        self.assertTrue(all("手动导出" in item["description"] for item in usage))
        route = "/api/maintainer/projects/project-a"
        modules = {row["module"]: row for row in self.http(route, headers=headers)[1]["project_module_evidence"]}
        self.assertEqual((modules["table"]["manual_exports"], modules["table"]["play_sessions"], modules["table"]["problems"]),
                         (2, 0, 1))
        self.assertEqual((modules["network"]["manual_exports"], modules["network"]["problems"]), (1, 1))
        ready = envelope | {"id": uuid.uuid4().hex, "kind": "implementation", "data": {
            "stage": "table-ready", "outcome": "success", "framework": "0.7.17", "unity": "6000.4.2f1",
        }}
        self.assertEqual(self.ingest(ready)[0], 201)
        ready_detail = self.http(route, headers=headers)[1]
        self.assertIn("table-ready", {row["data"]["stage"] for row in ready_detail["implementation_outcomes"]})
        self.assertTrue(all(row["play_sessions"] == 0 for row in ready_detail["project_module_evidence"]))

        play = envelope | {"id": uuid.uuid4().hex, "kind": "implementation", "data": {
            "stage": "editor-module", "step": "table", "outcome": "success", "framework": "0.7.17", "unity": "6000.4.2f1",
        }}
        self.assertEqual(self.ingest(play)[0], 201)
        table = next(row for row in self.http(route, headers=headers)[1]["project_module_evidence"] if row["module"] == "table")
        self.assertEqual((table["manual_exports"], table["play_sessions"]), (2, 1))

    def test_project_module_summary_combines_module_aliases(self):
        stamp = int(time.time())
        workspace = uuid.uuid4().hex

        def report(kind, seconds_ago, **data):
            event = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                     "observed_at": stamp - seconds_ago, "kind": kind,
                     "data": {"framework": "0.7.19", **data}}
            self.assertEqual(self.ingest(event)[0], 201)

        report("usage", 12, module="vibration", operation="nova.project.vibration.export",
               source="codex", entry="action", outcome="success")
        report("usage", 4, module="vibrate", operation="editor.vibrate.export-emphasis-all",
               source="editor", outcome="failed")
        report("usage", 5, module="persistence", operation="nova.project.persistence.inspect-data",
               source="codex", entry="action", outcome="failed")
        play = {"stage": "editor-module", "unity": "6000.4.2f1", "outcome": "success"}
        report("implementation", 20, step="vibrate", calls=7, **play)
        report("implementation", 15, step="persist", calls=6, **play)

        status, detail, _ = self.http("/api/maintainer/projects/project-a", headers=self.login())
        self.assertEqual(status, 200)
        rows = detail["project_module_evidence"]
        self.assertEqual(len(rows), 2)
        metrics = ("development_calls", "play_calls", "last_use", "last_success")
        self.assertEqual({row["module"]: tuple(row[key] for key in metrics) for row in rows}, {
            "persistence": (1, 6, stamp - 5, stamp - 15),
            "vibration": (2, 7, stamp - 4, stamp - 12),
        })
        analysis = self.http("/api/maintainer/usage-analysis?project=project-a", headers=self.login())[1]
        self.assertEqual(analysis["project_modules"], [
            {"project_id": "project-a", "module": "vibration", "count": 3, "development_calls": 2,
             "skill_calls": 0, "play_calls": 7, "problems": 1, "last_used": stamp - 4},
            {"project_id": "project-a", "module": "persistence", "count": 2, "development_calls": 1,
             "skill_calls": 0, "play_calls": 6, "problems": 1, "last_used": stamp - 5},
        ])

    def test_module_call_totals_count_native_tool_calls_and_sum_only_reported_play_calls(self):
        """实际工具执行和 Play 调用分别累计，重复回执和旧场次不进入调用次数。"""
        stamp = int(time.time())
        envelope = self.sample_issue() | {"observed_at": stamp - 30}

        def implementation(stage, outcome="success", **fields):
            return envelope | {"id": uuid.uuid4().hex, "kind": "implementation", "data": {
                "stage": stage, "outcome": outcome, "framework": "0.7.18", "unity": "6000.4.2f1", **fields,
            }}

        for module, operation in (("config", "nova.project.config.export-runtime"),
                                  ("pipify", "nova.project.pipify.run-batch"),
                                  ("bundle", "nova.project.bundle.build-asset")):
            usage = envelope | {"id": uuid.uuid4().hex, "kind": "usage", "data": {
                "module": module, "operation": operation, "outcome": "success", "framework": "0.7.18",
                "entry": "action", "source": "codex",
            }}
            self.assertEqual(self.ingest(usage)[0], 201)
        for event in (
            implementation("config-export", platform="Android"),
            implementation("config-export", "failed", platform="Android"),
            implementation("pipify-batch", platform="Android"),
            implementation("plugpals-query", step="external"),
            implementation("plugpals-query", step="internal"),
            implementation("bundle-build", platform="Android", step="asset"),
            implementation("config-load", platform="Android"),
            implementation("config-load", "failed"),
            implementation("table-ready"),
            implementation("editor-module", step="table"),
            implementation("editor-module", step="procedure"),
            implementation("editor-module", step="table", calls=4),
        ):
            self.assertEqual(self.ingest(event)[0], 201, event)
        other = implementation("editor-module", step="table", calls=6) | {
            "workspace": uuid.uuid4().hex, "observed_at": stamp - 20,
        }
        self.assertEqual(self.ingest(other)[0], 201)
        self.assertEqual(self.ingest(other)[0], 200)
        old = implementation("editor-module", step="table", calls=300) | {"observed_at": stamp - 31 * 86400}
        self.assertEqual(self.ingest(old)[0], 201)
        old_export = implementation("config-export") | {"observed_at": stamp - 31 * 86400}
        self.assertEqual(self.ingest(old_export)[0], 201)
        self.assertEqual(self.ingest(implementation("editor-module", step="table", calls=0))[0], 400)
        self.assertEqual(self.ingest(implementation("table-ready", calls=7))[0], 400)

        session = self.login()
        status, detail, _ = self.http("/api/maintainer/projects/project-a", headers=session)
        self.assertEqual(status, 200)
        modules = {row["module"]: row for row in detail["project_module_evidence"]}
        self.assertEqual({module: modules[module]["development_calls"] for module in ("config", "pipify", "upm", "asset")},
                         {"config": 2, "pipify": 1, "upm": 2, "asset": 1})
        self.assertEqual(modules["config"]["play_calls"], 1)
        self.assertEqual((modules["table"]["development_calls"], modules["table"]["play_calls"],
                          modules["table"]["play_sessions"], modules["table"]["last_use"]), (0, 10, 1, stamp - 20))

        route = "/api/maintainer/usage-analysis?days=30&project=project-a"
        status, analysis, _ = self.http(route, headers=session)
        self.assertEqual(status, 200, analysis)
        self.assertEqual((analysis["development_calls"], analysis["play_calls"]), (6, 11))
        ranking = {row["id"]: row for row in analysis["dimensions"]["module"]}
        self.assertEqual({key: ranking[key]["development_calls"] for key in ("config", "pipify", "upm", "bundle")},
                         {"config": 2, "pipify": 1, "upm": 2, "bundle": 1})
        self.assertEqual((ranking["config"]["play_calls"], ranking["table"]["play_calls"]), (1, 10))
        self.assertTrue(ranking["procedure"]["play_history"])
        self.assertIsNone(ranking["procedure"]["play_calls"])

        _, filtered, _ = self.http(f"{route}&source=editor&module=config", headers=session)
        self.assertEqual((filtered["development_calls"], filtered["play_calls"]), (0, 1))
        _, filtered, _ = self.http(f"{route}&source=codex", headers=session)
        self.assertEqual((filtered["development_calls"], filtered["play_calls"], filtered["total"]), (0, 0, 3))
        _, overview, _ = self.http("/api/maintainer/overview?days=30", headers=session)
        self.assertIn("procedure", overview["usage_modules"])
        self.assertIn("upm", overview["usage_modules"])

    def test_play_call_counts_wait_for_service_support(self):
        """旧服务只认识场次时保留调用批次，升级后按原编号补发。"""
        root, folder = self.fixture_project()
        data = {"stage": "editor-module", "step": "table", "outcome": "success", "calls": 9,
                "framework": "0.7.18", "unity": "6000.4.2f1"}
        with agent.ledger(folder) as db:
            report_id = uuid.uuid4().hex
            agent.enqueue(db, "implementation", data, report_id)
        old_health = {key: value for key, value in self.http("/health")[1].items() if key != "play_call_counts"}
        with patch.object(agent, "automatic_report_health", return_value=old_health), patch.object(agent, "deliver") as send:
            agent.work(root, folder, "", single=True)
            send.assert_not_called()
        with agent.ledger(folder) as db:
            self.assertEqual(tuple(db.execute("SELECT id,error FROM outbox").fetchone()),
                             (report_id, "server-upgrade-required"))
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)
        project = self.database.project_detail("auto-1234567890abcdef1234567890abcdef")
        self.assertEqual(project["project_module_evidence"][0]["play_calls"], 9)

    def test_unity_mcp_monitors_connections_and_counts_tool_receipts_once(self):
        """使用真实的钩子入口，核对结果提取、去重、旧服务重试及项目汇总。"""
        root, folder = self.fixture_project()
        project_id = "auto-1234567890abcdef1234567890abcdef"
        success = self.event("PostToolUse", cwd=str(root), tool_name="mcp__unityMCP__manage_scene",
                             tool_input={"name": "private-argument"}, tool_use_id="scene-1",
                             tool_response={"structuredContent": {"success": True, "message": "private-result"}})
        failure = success | {"tool_name": "mcp__nova_unity_0123456789abcdef__execute_custom_tool",
                             "tool_use_id": "custom-1", "tool_input": {"tool_name": "custom_operation"},
                             "tool_response": {"content": [{"type": "text", "text": '{"success": false}'}]}}
        transport_error = success | {"tool_use_id": "scene-2", "tool_response": {"isError": True}}
        unknown_outcome = success | {"tool_name": "mcp__unityMCP__batch_execute", "tool_use_id": "batch-1",
                                     "tool_response": {"content": [{"type": "text", "text": "completed"}]}}
        with (patch.object(agent, "wake"), patch.object(sys, "stdin") as stdin, patch.object(sys, "stdout"),
              patch.object(sys, "argv", ["nova_issues_agent.py", "mcp-usage"])):
            for event in (success, success, failure, transport_error, unknown_outcome,
                          success | {"tool_name": "mcp__another__manage_scene", "tool_use_id": "other"},
                          success | {"tool_name": "mcp__unityMCP__nova_project_action", "tool_use_id": "action"},
                          failure | {"tool_input": {"tool_name": "nova_project_action"}, "tool_use_id": "wrapper"}):
                stdin.buffer.read.return_value = json.dumps(event).encode()
                self.assertEqual(agent.main(), 0)

        stamp = int(time.time()) - 30
        connection = {"stage": "unity-mcp-connection", "unity": "6000.4.2f1", "framework": "0.7.13",
                      "provider_version": "10.3.0"}
        with agent.ledger(folder) as db:
            for state, age in (("connected", 0), ("disconnected", 10)):
                agent.enqueue(db, "implementation", connection | {"state": state}, observed_at=stamp - age)
            pending = db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall()
        self.assertEqual(len(pending), 10)
        self.assertTrue(all("private-" not in row["payload"] for row in pending))
        old_health = {key: value for key, value in self.http("/health")[1].items()
                      if key not in ("unity_mcp_monitoring", "workflow_monitoring")}
        with patch.object(agent, "automatic_report_health", return_value=old_health), patch.object(agent, "deliver") as send:
            agent.work(root, folder, "", single=True)
            send.assert_not_called()
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall(), pending)
            self.assertEqual(db.execute("SELECT DISTINCT error FROM outbox WHERE attempts>0").fetchone()[0], "server-upgrade-required")
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)
            agent.work(root, folder, "", single=True)

        headers = self.login()
        detail = self.http(f"/api/maintainer/projects/{project_id}", headers=headers)[1]
        self.assertEqual([(row["data"]["state"], row["observed_at"]) for row in detail["unity_mcp_connections"]],
                         [("connected", stamp)])
        row = next(row for row in detail["project_module_evidence"] if row["module"] == "unity-mcp")
        self.assertEqual((row["development_calls"], row["play_calls"]), (4, 0))
        usage = self.http(f"/api/maintainer/usage?project={project_id}&module=unity-mcp", headers=headers)[1]["usage"]
        self.assertEqual(sorted((row["operation"], row["outcome"], row["count"]) for row in usage), [
            ("unity-mcp.batch_execute", "executed", 1), ("unity-mcp.custom_operation", "failed", 1),
            ("unity-mcp.manage_scene", "failed", 1), ("unity-mcp.manage_scene", "success", 1),
        ])
        self.assertTrue(all(row["entry"] == "unity-mcp" and "Unity MCP" in row["description"] for row in usage))

    def test_release_results_preserve_actual_phase_and_target_version(self):
        root, folder = self.fixture_project()
        trace = uuid.uuid4().hex
        with patch.object(agent, "wake"):
            agent.record_release_result(root, trace, "sign", agent.FRAMEWORK, "success", target_version="0.7.19")
            agent.record_release_result(root, trace, "registry", agent.FRAMEWORK, "failed", "npm-publish", "0.7.19")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)
        path = f"/api/maintainer/projects/auto-1234567890abcdef1234567890abcdef/workflow?trace={trace}"
        status, result, _ = self.http(path, headers=self.login())
        self.assertEqual(status, 200)
        self.assertEqual([(row["data"]["stage"], row["data"]["outcome"]) for row in result["workflow"]],
                         [("registry", "failed"), ("sign", "success")])
        self.assertTrue(all(row["data"]["source"] == "release" and row["data"]["target_version"] == "0.7.19"
                            for row in result["workflow"]))

    def test_action_uses_editor_result_and_counts_a_shared_invocation_once(self):
        root, folder = self.fixture_project()
        operation = uuid.uuid4().hex
        action = "nova.project.hotfix.refresh-game-dlls"
        key = agent.event_id("action", action, operation)
        token = f"nova-action-operation-v1:{operation}"
        reply = {"success": True, "data": {"protocol_version": 1, "operation": "execute",
                 "action_id": action, "status": "partial", "payload": {"recovery_token": token}}}
        event = {"tool_use_id": "tool-1", "tool_response": {"content": [{"text": json.dumps(reply)}]}}
        with agent.ledger(folder) as db:
            self.assertTrue(agent.observed_action_usage(db, event, "0.7.17", "turn", action, "execute"))
            value = db.execute("SELECT payload FROM outbox").fetchone()[0]
            self.assertNotIn(token, value)
            codex = json.loads(value)
        self.assertEqual(codex["data"]["action_operation"], key)
        editor = codex | {"id": key, "observed_at": codex["observed_at"] - 5,
                          "data": codex["data"] | {"outcome": "failed", "source": "editor", "framework": "0.7.18"}}
        self.assertEqual(self.ingest(codex)[0], 201)
        self.assertEqual(self.ingest(editor)[0], 201)
        header = self.login()
        result = self.http("/api/maintainer/overview", headers=header)[1]
        self.assertEqual(result["activity_totals"]["usage"], 1)
        usage = result["usage"][0]
        self.assertEqual((usage["source"], usage["outcome"], usage["framework"], usage["count"], usage["last_used"]),
                         ("codex", "failed", "0.7.18", 1, editor["observed_at"]))
        query = urlencode({"key": usage["activity_key"], "page_size": 10})
        status, occurrences, _ = self.http(f"/api/maintainer/usage-occurrences?{query}", headers=header)
        self.assertEqual(status, 200)
        self.assertEqual([item["observed_at"] for item in occurrences["usage-occurrences"]], [editor["observed_at"]])
        self.assertFalse(any("received_at" in item for item in occurrences["usage-occurrences"]))
        self.assertEqual(result["codex_modules"][0]["problems"], 1)
        modules = self.http("/api/maintainer/projects/project-a", headers=header)[1]["project_module_evidence"]
        self.assertEqual((modules[0]["count"], modules[0]["problems"]), (1, 1))

    def test_action_driver_survives_retries_mixed_versions_and_missing_hook(self):
        stamp = int(time.time())
        workspace, other_workspace, key = (uuid.uuid4().hex for _ in range(3))
        action = "nova.project.localization.export"
        envelope = {"version": 1, "kind": "usage", "workspace": workspace, "observed_at": stamp}
        receipt = {"module": "localization", "operation": action, "entry": "action", "source": "editor",
                   "outcome": "success", "framework": "0.7.21"}

        def send(data, **fields):
            event = envelope | {"id": uuid.uuid4().hex, "data": data} | fields
            self.assertEqual(self.ingest(event)[0], 201)
            self.assertEqual(self.ingest(event)[0], 200)
            return event

        # 旧脚本的原生补发使用同一执行摘要作上报编号，可能只读到了后续 Verify 快照。
        send(receipt | {"outcome": "blocked"}, id=key, observed_at=stamp - 60)
        send(receipt | {"driver": "codex", "action_operation": key}, observed_at=stamp - 10)
        header = self.login()
        query = "/api/maintainer/usage-timeline?operation=" + action
        rows = self.http(query, headers=header)[1]["usage-timeline"]
        self.assertEqual([(r["source"], r["outcome"], r["observed_at"]) for r in rows],
                         [("codex", "success", stamp - 10)])
        # 只有执行端也可确认发起方；同名独立操作和另一个工作区不能合并。
        send(receipt | {"source": "codex", "driver": "codex", "action_operation": key})
        send(receipt | {"driver": "editor", "action_operation": uuid.uuid4().hex})
        send(receipt | {"driver": "unknown", "action_operation": key}, workspace=other_workspace)
        result = self.http("/api/maintainer/usage-analysis?operation=" + action, headers=header)[1]
        self.assertEqual({row["id"]: row["count"] for row in result["dimensions"]["source"]},
                         {"editor": 1, "codex": 1, "legacy": 1})
        for driver in ("editor", "codex"):
            self.assertEqual([(r["id"], r["count"]) for r in result["dimensions"][driver + "_operations"]],
                             [(action, 1)])
        self.assertEqual(self.http("/health")[1]["usage_drivers"], True)

    def test_driver_upgrade_keeps_known_inspector_and_moves_unproven_archive(self):
        action = "nova.project.localization.export"
        known = "editor.localization.export-text"
        with self.database.connect() as db:
            db.executemany("INSERT INTO archived_usage_history VALUES ('project-a','localization',?,?,?,?,?,NULL)", [
                (action, "editor", "action", 3, 3), (action, "legacy", "action", 2, 2),
                (known, "editor", "inspector", 1, 1)])
            db.execute("PRAGMA user_version=10")
        Database(self.database.path)
        with self.database.connect() as db:
            rows = db.execute("SELECT operation,source,count,development_calls FROM archived_usage_history ORDER BY operation")
            self.assertEqual([tuple(row) for row in rows], [(known, "editor", 1, 1), (action, "legacy", 5, 5)])
        envelope = {"version": 1, "id": uuid.uuid4().hex, "workspace": uuid.uuid4().hex,
                    "observed_at": int(time.time()), "kind": "usage"}
        receipt = {"framework": "0.7.20", "source": "editor", "entry": "inspector", "module": "localization",
                   "operation": known, "outcome": "success"}
        self.assertEqual(self.ingest(envelope | {"data": receipt})[0], 201)
        self.assertEqual(self.ingest(envelope | {"data": receipt | {"operation": "editor.localization.export-fiction"}})[0], 400)
        records = self.database.usage_analysis(30, source="editor")
        self.assertEqual([(r["operation"], r["source"], r["count"]) for r in records if r["count"]],
                         [(known, "editor", 1)])

    def test_tool_driver_follows_exact_parent_and_post_archive_observation(self):
        stamp = int(time.time())
        key, workspace = uuid.uuid4().hex, uuid.uuid4().hex
        parent = {"kind": "usage", "data": {"framework": "0.7.21", "module": "pipify",
                  "operation": "nova.project.pipify.run-batch", "outcome": "success", "entry": "action",
                  "source": "editor", "driver": "unknown", "action_operation": key}}
        tool = {"kind": "implementation", "data": {"stage": "bundle-build", "outcome": "success",
                "framework": "0.7.21", "unity": "6000.4.2f1", "driver": "unknown", "parent_action_operation": key}}

        def send(record, **fields):
            event = {"version": 1, "workspace": workspace, "observed_at": stamp,
                     "id": uuid.uuid4().hex, **record, **fields}
            self.assertEqual(self.ingest(event)[0], 201)
            return event

        def source_counts(**filters):
            return {r["source"]: (r["count"], r["history"]) for r in self.database.usage_analysis(30, **filters)
                    if r["operation"] == "bundle-build" and r["count"]}

        send(tool)
        send(tool, workspace=uuid.uuid4().hex)
        day = 86400
        with patch("database.now", return_value=stamp - 45 * day):
            send(parent, observed_at=stamp - 45 * day)
        with self.database.connect() as db:
            cutoff = db.execute("SELECT MAX(id) FROM activity_receipts").fetchone()[0]
        self.assertEqual(source_counts(), {"legacy": (2, 2)})
        codex = parent | {"data": parent["data"] | {"source": "codex", "driver": "codex"}}
        send(codex, observed_at=stamp - 45 * day)
        self.assertEqual(source_counts(through=cutoff), {"legacy": (2, 2)})
        self.assertEqual(source_counts(), {"legacy": (1, 1), "codex": (1, 1)})
        # 另一批只有执行端记录，归档后才到的 Codex 观察能升级其归属，历史仍只计一次。
        other_key = uuid.uuid4().hex
        old = parent | {"data": parent["data"] | {"action_operation": other_key}}
        with patch("database.now", return_value=stamp - 45 * day):
            send(old, observed_at=stamp - 45 * day)
        send(tool | {"data": tool["data"] | {"parent_action_operation": other_key}})
        with patch("maintenance.now", return_value=stamp):
            self.assertTrue(self.server.maintenance.run_due())
        send(codex | {"data": codex["data"] | {"action_operation": other_key}}, observed_at=stamp - 45 * day)
        self.assertEqual(source_counts(), {"legacy": (1, 1), "codex": (2, 2)})
        rows = self.database.usage_analysis(30)
        self.assertEqual([(r["source"], r["history"]) for r in rows if r["operation"] == parent["data"]["operation"]],
                         [("codex", 2)])

    def test_pipify_same_second_keeps_latest_batch_result_and_prior_success(self):
        workspace, current, previous = (uuid.uuid4().hex for _ in range(3))
        stamp = int(time.time())

        def save(attempt, outcome, **data):
            event = {"version": 1, "id": uuid.uuid4().hex, "kind": "implementation", "workspace": workspace,
                     "observed_at": stamp, "data": {"framework": "0.7.17", "unity": "6000.4.2f1", "platform": "Android",
                         "stage": "pipify-batch", "attempt": attempt, "sequence": 5, "milliseconds": 0,
                         "outcome": outcome, **data}}
            self.assertEqual(self.ingest(event)[0], 201)

        save(previous, "success")
        save(current, "failed", step="googleplay.upload_aab")
        detail = self.http("/api/maintainer/projects/project-a", headers=self.login())[1]
        outcomes = [row["data"] for row in detail["implementation_outcomes"]]
        self.assertEqual([item["outcome"] for item in outcomes], ["failed", "success"])
        self.assertEqual(outcomes[0]["step"], "googleplay.upload_aab")
        self.assertFalse(any({"attempt", "sequence", "milliseconds"} & item.keys() for item in outcomes))

    def test_usage_analysis_matches_filtered_details_and_preserves_history(self):
        """四个维度保留零次类型，并按明细的实际去重结果计数。"""
        stamp = int(time.time())
        workspace = uuid.uuid4().hex
        second = self.database.register("project-b", "项目乙", "QA")
        operation_id = uuid.uuid4().hex
        action = "nova.project.hotfix.refresh-game-dlls"

        def usage(module, operation, *, age=0, project="project-a", token=None, **extra):
            report = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                      "observed_at": stamp - age, "kind": "usage", "data": {
                          "module": module, "operation": operation, "outcome": "success",
                          "framework": "0.7.18", **extra,
                      }}
            self.assertEqual(self.ingest(report, project, token)[0], 201)

        usage("hotfix", action, source="codex", entry="action", action_operation=operation_id)
        usage("hotfix", action, source="editor", entry="action", action_operation=operation_id)
        usage("table", "editor.table.export-all", source="editor", outcome="failed")
        usage("table", "nova-project-export-tables", source="codex", entry="skill")
        usage("custom", "custom.historical-operation")
        usage("config", "nova.project.config.export-runtime", source="editor", entry="action", age=40 * 86400)
        usage("vibration", "nova.project.vibration.export", source="editor", driver="editor", entry="action", age=2 * 86400,
              project="project-b", token=second)
        for project, token, stage, fields in (
            ("project-a", None, "pipify-batch", {}),
            ("project-a", None, "editor-module", {"step": "asset", "calls": 4}),
            ("project-b", second, "editor-module", {"step": "asset", "calls": 9}),
        ):
            event = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                     "observed_at": stamp, "kind": "implementation", "data": {
                         "stage": stage, "outcome": "success", "framework": "0.7.18", "unity": "6000.4.2f1", **fields,
                     }}
            self.assertEqual(self.ingest(event, project, token)[0], 201)

        route = "/api/maintainer/usage-analysis"
        self.assertEqual(self.http(route)[0], 401)
        session = self.login()
        status, report, _ = self.http(f"{route}?days=14&project=project-a", headers=session)
        self.assertEqual(status, 200, report)
        self.assertEqual((report["total"], report["calls"], report["skill_calls"]), (6, 4, 1))
        self.assertEqual((report["development_calls"], report["play_calls"]), (4, 4))
        groups = {row["module"]: row for row in report["project_modules"]}
        self.assertEqual(groups["hotfix"]["count"], 1)
        self.assertEqual(groups["table"], {"project_id": "project-a", "module": "table", "count": 2,
                                          "development_calls": 2, "skill_calls": 1, "play_calls": 0,
                                          "problems": 1, "last_used": stamp})
        self.assertEqual(sum(row["count"] for row in groups.values()), report["total"])
        self.assertNotIn("config", groups)
        dimensions = {name: {row["id"]: row for row in rows} for name, rows in report["dimensions"].items()}
        self.assertEqual({key: row["count"] for key, row in dimensions["source"].items()},
                         {"codex": 2, "editor": 2, "legacy": 2})
        self.assertEqual({key: row["count"] for key, row in dimensions["entry"].items()},
                         {"action": 1, "inspector": 1, "skill": 1, "": 1, "nova-cli": 0, "unity-cli": 0, "unity-mcp": 0,
                          "editor-tool": 1, "play": 1})
        self.assertEqual(dimensions["operation"][action]["count"], 1)
        for source in ("editor", "codex"):
            operations = dimensions[source + "_operations"]
            self.assertEqual(sum(row["count"] for row in operations.values()), dimensions["source"][source]["count"])
            self.assertNotIn("custom.historical-operation", operations)  # 未标注来源
        self.assertEqual(dimensions["codex_operations"][action]["count"], 1)
        self.assertNotIn(action, dimensions["editor_operations"])  # 同一 Action 的 Editor 回执已合并
        self.assertNotIn("nova.project.config.export-runtime", dimensions["editor_operations"])
        historical = dimensions["operation"]["nova.project.config.export-runtime"]
        self.assertEqual((historical["count"], historical["history"]), (0, 1))
        self.assertEqual(dimensions["operation"]["custom.historical-operation"]["count"], 1)
        self.assertEqual(dimensions["operation"]["unity.scene.list_open"]["count"], 0)
        self.assertEqual(dimensions["operation"]["editor.network.export-proto-file"]["history"], 0)
        self.assertNotIn("editor.preload.sdk", dimensions["operation"])
        modules = dimensions["module"]
        self.assertEqual((modules["config"]["count"], modules["config"]["history"]), (0, 1))
        self.assertEqual((modules["table"]["count"], modules["table"]["history"]), (2, 2))
        self.assertEqual((modules["vibration"]["count"], modules["vibration"]["history"]), (0, 0))
        self.assertTrue(modules["vibration"]["tracked"])
        self.assertFalse(modules["event"]["tracked"])
        self.assertTrue(modules["pipify"]["tool_history"])
        self.assertTrue(modules["asset"]["play_history"])
        self.assertEqual(sum(row["count"] for row in dimensions["operation"].values()), report["total"])
        self.assertEqual(sum(row["count"] for row in modules.values()), report["calls"])
        all_details = self.http("/api/maintainer/usage?days=14&project=project-a", headers=session)[1]["usage"]
        self.assertEqual(sum(row["count"] for row in all_details), report["total"])
        self.assertEqual(sum(row["development_calls"] for row in all_details), report["development_calls"])
        self.assertEqual(sum(row["play_calls"] or 0 for row in all_details), report["play_calls"])
        play = next(row for row in all_details if row["entry"] == "play")
        query = urlencode({"key": play["activity_key"], "page_size": 10})
        occurrences = self.http(f"/api/maintainer/usage-occurrences?{query}", headers=session)[1]
        self.assertEqual(occurrences["usage-occurrences"], [{
            "observed_at": stamp, "play_calls": 4, "framework": "0.7.18", "unity": "6000.4.2f1",
            "git_user_name": None, "gitlab_username": None, "operating_system": None, "snapshot_at": None,
        }])

        scope = "days=14&project=project-a&module=table&source=editor"
        status, filtered, _ = self.http(f"{route}?{scope}", headers=session)
        self.assertEqual(status, 200, filtered)
        details = self.http(f"/api/maintainer/usage?{scope}&page=1&page_size=50", headers=session)[1]
        self.assertEqual(filtered["total"], sum(row["count"] for row in details["usage"]))
        self.assertEqual((filtered["total"], filtered["calls"], filtered["skill_turns"]), (1, 1, 0))
        self.assertEqual((filtered["selected_module"], filtered["development_calls"], filtered["play_calls"]), ("table", 1, 0))
        codex = next(row for row in filtered["dimensions"]["source"] if row["id"] == "codex")
        self.assertEqual((codex["count"], codex["history"]), (0, 2))

        multi = ("days=1&days=7&project=project-a&project=project-b&module=vibrate&module=table&module=vibration"
                 "&source=codex&source=editor&entry=action&entry=skill")
        status, combined, _ = self.http(f"{route}?{multi}", headers=session)
        self.assertEqual(status, 200, combined)
        self.assertEqual(combined["selected_modules"], ["vibration", "table"])
        self.assertEqual((combined["total"], combined["skill_calls"]), (2, 1))
        self.assertEqual(combined["codex_modules"], [{"project_id": "project-a", "module": "table", "calls": 1,
                                                     "skill_calls": 1, "problems": 0, "last_used": stamp}])
        excluded = self.http(f"{route}?{multi}&exclude_module=vibrate&exclude_project=project-b", headers=session)[1]
        self.assertEqual((excluded["excluded_modules"], excluded["total"]), (["vibration"], 1))
        excluded_history = {row["id"]: row["history"] for row in excluded["dimensions"]["module"]}
        self.assertEqual((excluded_history["vibration"], excluded_history["config"]), (0, 1))
        legacy = self.http(f"{route}?exclude_source=editor&exclude_entry=skill&entry=legacy", headers=session)[1]
        self.assertEqual((legacy["total"], legacy["codex_modules"]), (1, []))
        empty = self.http(f"{route}?{multi}", {"after": 0, "through": 0, "viewed": []}, session)[1]
        self.assertEqual((empty["total"], empty["codex_modules"]), (0, []))
        self.assertEqual(self.http(f"{route}?source=codex&source=invalid", headers=session)[0], 400)
        self.assertEqual(self.http(f"{route}?exclude_entry=skill&exclude_entry=invalid", headers=session)[0], 400)

        for entry, stored_entry, development_calls, play_calls in (
                ("play", "play", 0, 4), ("editor-tool", "editor-tool", 1, 0), ("legacy", "", 0, 0), ("skill", "skill", 1, 0)):
            with self.subTest(entry=entry):
                query = f"project=project-a&entry={entry}"
                details = self.http(f"/api/maintainer/usage?{query}&page=1&page_size=10", headers=session)[1]
                self.assertEqual(details["pagination"]["total"], 1)
                self.assertEqual([row["entry"] for row in details["usage"]], [stored_entry])
                analysis = self.http(f"{route}?{query}", headers=session)[1]
                self.assertEqual((analysis["total"], analysis["development_calls"], analysis["play_calls"]),
                                 (1, development_calls, play_calls))

        # 同名 Action 单独从 Editor 发起时，两种来源各计各的。
        usage("hotfix", action, source="editor", driver="editor", entry="action", action_operation=uuid.uuid4().hex)
        split = self.http(f"{route}?project=project-a&operation={action}", headers=session)[1]
        self.assertEqual(split["total"], 2)
        for source in ("editor", "codex"):
            row = next(row for row in split["dimensions"][source + "_operations"] if row["id"] == action)
            self.assertEqual((row["count"], row["history"]), (1, 1))

    def test_bundle_usage_history_and_unread_analysis_match_details(self):
        stamp = int(time.time())
        workspace = uuid.uuid4().hex
        data = {"stage": "bundle-build", "outcome": "success", "framework": "0.7.18",
                "unity": "6000.4.2f1", "step": "bundlebuilder.build_asset"}
        # 旧版存下的专项上报没有使用记录的接收编号。
        with self.database.connect() as db:
            db.execute("INSERT INTO reports VALUES (?, ?, ?, 'implementation', 'fixture', ?, ?, ?, NULL)",
                       ("project-a", uuid.uuid4().hex, workspace, json.dumps(data), stamp - 30, stamp - 30))
        session = self.login()
        first = self.http("/api/maintainer/overview?activity=1", headers=session)[1]
        self.assertEqual(first["activity_totals"]["usage"], 0)
        for age, outcome in ((20, "success"), (10, "failed")):
            event = {"version": 1, "id": uuid.uuid4().hex, "kind": "implementation", "workspace": workspace,
                     "observed_at": stamp - age, "data": data | {"outcome": outcome}}
            self.assertEqual(self.ingest(event)[0], 201)
            self.assertEqual(self.ingest(event)[0], 200)

        scope = "project=project-a&module=bundle&source=legacy&days=14"
        list_url = f"/api/maintainer/usage?{scope}&page=1&page_size=50"
        analysis_url = f"/api/maintainer/usage-analysis?{scope}"
        rows = self.http(list_url, headers=session)[1]["usage"]
        analysis = self.http(analysis_url, headers=session)[1]
        self.assertEqual((analysis["total"], analysis["development_calls"]), (3, 3))
        self.assertEqual([(row["operation"], row["outcome"], row["count"], row["development_calls"]) for row in rows],
                         [("bundle-build", "success", 2, 2), ("bundle-build", "failed", 1, 1)])
        query = urlencode({"key": rows[0]["activity_key"], "days": 14})
        occurrences = self.http(f"/api/maintainer/usage-occurrences?{query}", headers=session)[1]
        self.assertEqual([row["observed_at"] for row in occurrences["usage-occurrences"]], [stamp - 20, stamp - 30])

        after = first["activity"]["latest"]
        activity = self.http(f"/api/maintainer/overview?activity=1&usage_after={after}", headers=session)[1]["activity"]
        items = {key: record_id for record_id, key in activity["sections"]["usage"]["items"]}
        self.assertEqual(set(items), {row["activity_key"] for row in rows})
        selection = {"after": after, "through": activity["latest"], "viewed": [items[rows[1]["activity_key"]]]}
        self.assertEqual(self.http(list_url, selection, session)[1]["usage"], [rows[0]])
        unread = self.http(analysis_url, selection, session)[1]
        self.assertEqual((unread["total"], unread["development_calls"]), (2, 2))
        self.assertEqual(self.http(f"{list_url}&entry=editor-tool", selection, session)[1]["usage"], [rows[0]])
        self.assertEqual(self.http(f"{list_url}&entry=play", selection, session)[1]["usage"], [])
        self.assertEqual(self.http(f"{analysis_url}&entry=play", selection, session)[1]["total"], 0)

    def test_usage_collapses_play_modules_by_project_before_pagination(self):
        """Play 摘要和模块明细共享筛选、调用次数和原有未读记录。"""
        session = self.login()
        second = self.database.register("project-b", "项目乙", "QA")
        after = self.http("/api/maintainer/overview?activity=1", headers=session)[1]["activity"]["latest"]
        stamp = int(time.time())
        workspace = uuid.uuid4().hex

        def record(stage, *, project="project-a", token=None, age=0, framework="0.7.20", **fields):
            report = {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace,
                      "observed_at": stamp - age, "kind": "implementation", "data": {
                          "stage": stage, "outcome": "success", "framework": framework,
                          "unity": "6000.4.2f1", **fields,
                      }}
            self.assertEqual(self.ingest(report, project, token)[0], 201)

        for patch in range(10, 21):
            record("editor-module", step="asset", calls=2, framework=f"0.7.{patch}", age=5)
        record("editor-module", step="asset", calls=5)
        record("editor-module", step="table", calls=3, age=1)
        record("editor-module", step="sound", project="project-b", token=second, age=2)
        record("config-export", platform="Android", channel="Official", mode="Debug", age=1)
        record("config-load", platform="Android", channel="Official", mode="Debug", age=40)
        record("config-load", platform="Android", channel="Official", mode="Debug", age=50)

        base = "/api/maintainer/usage?sort=latest"
        status, grouped, _ = self.http(f"{base}&play=grouped&page_size=10", headers=session)
        self.assertEqual(status, 200, grouped)
        self.assertEqual(grouped["pagination"], {"page": 1, "page_size": 10, "total": 4})
        first, export, older, load = grouped["usage"]
        self.assertEqual([row["operation"] for row in (export, load)], ["config-export", "config-load"])
        self.assertEqual([row["project_id"] for row in (first, older)], ["project-a", "project-b"])
        self.assertEqual((first["count"], first["play_calls"], first["last_used"]), (13, 30, stamp))
        self.assertEqual(first["play_summary"]["module_count"], 2)
        self.assertIsNone(older["play_calls"])
        by_count = self.http("/api/maintainer/usage?sort=count&play=grouped&page_size=10", headers=session)[1]
        self.assertEqual(by_count["usage"], [first, load, export, older])

        scope = "project=project-a&source=editor&entry=play"
        expanded = self.http(f"{base}&{scope}&play=modules&page_size=50", headers=session)[1]
        modules = expanded["usage"]
        self.assertEqual(expanded["pagination"]["total"], 12)
        self.assertEqual({row["activity_key"] for row in modules}, set(first["play_summary"]["activity_keys"]))
        self.assertEqual(sum(row["play_calls"] for row in modules), 30)
        flat = self.http(f"{base}&{scope}&page_size=50", headers=session)[1]["usage"]
        self.assertEqual([row["operation"] for row in flat if row["operation"] != "editor-module"], ["config-load"])
        self.assertFalse(any("play_summary" in row for row in flat))

        key = next(row["activity_key"] for row in modules if row["module"] == "table")
        activity = self.http(f"/api/maintainer/overview?activity=1&usage_after={after}", headers=session)[1]["activity"]
        viewed = [record_id for record_id, group in activity["sections"]["usage"]["items"] if group != key]
        selection = {"after": after, "through": activity["latest"], "viewed": viewed}
        unread = self.http(f"{base}&play=grouped&page_size=10", selection, session)[1]["usage"]
        self.assertEqual(len(unread), 1)
        self.assertEqual(unread[0]["play_summary"], {"module_count": 1, "activity_keys": [key]})
        self.assertEqual(unread[0]["play_calls"], 3)

        # 第一页填满后，两个项目的 Play 汇总分别处在正确的页上。
        for patch in range(10, 18):
            record("config-export", platform="Android", channel="Official", mode="Debug", age=1, framework=f"0.7.{patch}")
        pages = [self.http(f"{base}&play=grouped&page_size=10&page={page}", headers=session)[1]["usage"]
                 for page in (1, 2)]
        self.assertEqual(pages[0][0], first)
        self.assertEqual(len(pages[0]), 10)
        self.assertEqual(pages[1], [older, load])

    def test_usage_sort_uses_observation_time_and_applies_before_limit(self):
        """低频的新记录可排到前面，晚到的旧上报仍按实际发生时间排序。"""
        self.database.register("project-b", "项目乙", "QA")
        stamp = int(time.time())
        workspace = uuid.uuid4().hex

        def report_row(project, operation, observed_at, received_at):
            """用固定发生与接收时间填充使用记录，保持原有聚合维度。"""
            payload = {"module": "hotfix", "operation": operation, "framework": "0.7.15",
                       "outcome": "success", "source": "editor", "driver": "editor", "entry": "action"}
            return (project, uuid.uuid4().hex, workspace, json.dumps(payload), observed_at, received_at)

        with self.database.connect() as db:
            insert = """
                INSERT INTO reports (project_id,id,workspace,kind,digest,payload,observed_at,received_at)
                VALUES (?, ?, ?, 'usage', 'fixture', ?, ?, ?)
                """
            db.executemany(insert, (
                report_row("project-a", f"fixture.operation-{index}", stamp - age, stamp - age)
                for index in range(500) for age in (100, 200)
            ))
            db.executemany(insert, (
                report_row("project-b", "fixture.recent", stamp - 5, stamp - 4),
                report_row("project-a", "fixture.frequent", stamp - 10, stamp - 9),
                report_row("project-a", "fixture.frequent", stamp - 20, stamp - 8),
                report_row("project-a", "fixture.frequent", stamp - 30, stamp),
            ))

        route = "/api/maintainer/usage"
        self.assertEqual(self.http(route)[0], 401)
        session = self.login()

        def usage_for(query):
            """读取待检查的维护台列表。"""
            status, payload, _ = self.http(f"{route}?{query}", headers=session)
            self.assertEqual(status, 200, payload)
            return payload["usage"]

        by_count = usage_for("days=14")
        self.assertEqual(len(by_count), 500)
        self.assertEqual((by_count[0]["operation"], by_count[0]["count"]), ("fixture.frequent", 3))
        self.assertNotIn("fixture.recent", {row["operation"] for row in by_count})
        by_latest = usage_for("days=14&sort=latest")
        self.assertEqual([(row["operation"], row["last_used"]) for row in by_latest[:2]],
                         [("fixture.recent", stamp - 5), ("fixture.frequent", stamp - 10)])
        self.assertEqual(usage_for("days=14&sort=count&project=project-b"), [by_latest[0]])
        self.assertEqual(self.http(f"{route}?sort=unsupported", headers=session)[0], 400)
        status, last_page, _ = self.http(f"{route}?days=14&sort=count&page=11&page_size=50", headers=session)
        self.assertEqual(status, 200, last_page)
        self.assertEqual(last_page["pagination"], {"page": 11, "page_size": 50, "total": 502})
        self.assertEqual(len(last_page["usage"]), 2)
        self.assertEqual(last_page["usage"][-1], by_latest[0])
        self.assertFalse({row["activity_key"] for row in by_count} &
                         {row["activity_key"] for row in last_page["usage"]})
        scoped = f"{route}?days=14&sort=count&project=project-a&source=editor&module=hotfix&page=3&page_size=200"
        status, filtered, _ = self.http(scoped, headers=session)
        self.assertEqual(status, 200, filtered)
        self.assertEqual(filtered["pagination"], {"page": 3, "page_size": 200, "total": 501})
        self.assertEqual(len(filtered["usage"]), 101)
        self.assertTrue(all(row["project_id"] == "project-a" for row in filtered["usage"]))
        status, analysis, _ = self.http("/api/maintainer/usage-analysis?days=14", headers=session)
        self.assertEqual(status, 200, analysis)
        self.assertEqual(analysis["total"], 1004)
        self.assertIn("fixture.recent", {row["id"] for row in analysis["dimensions"]["operation"] if row["count"]})

    def test_usage_descriptions_follow_action_and_skill_sources(self):
        published = json.loads(USAGE_DESCRIPTIONS.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(USAGE_MODULES.read_text(encoding="utf-8")), build_module_names(FRAMEWORK_ROOT))
        for operation, description in build_descriptions(FRAMEWORK_ROOT).items():
            self.assertEqual(published.get(operation), description, operation)
        for script, (_, commands) in agent.NOVA_CLI.items():
            for command in commands:
                self.assertTrue(published[f"{Path(script).stem}.{command}"])
        unity = json.loads(UNITY_USAGE_DESCRIPTIONS.read_text(encoding="utf-8"))
        self.assertTrue(all(name.startswith("unity.") and text for name, text in unity.items()))

    def test_hook_activity_is_immediate_and_hourly_with_compatible_retry(self):
        root, folder = self.fixture_project()
        first_run = int(time.time()) - 7200
        with agent.ledger(folder) as db:
            with patch.object(agent, "now", return_value=first_run):
                self.assertTrue(agent.handle_hook(root, db, self.event("SessionStart")))
            with patch.object(agent, "now", return_value=first_run + 3599):
                self.assertFalse(agent.handle_hook(root, db, self.event("UserPromptSubmit", prompt="private task prompt")))

        def record(stamp):
            with agent.ledger(folder) as db:
                return agent.report_hook_activity(db, "0.7.13", stamp)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(record, (first_run + 3600, first_run + 3601)), [True, False])

        with agent.ledger(folder) as db:
            reports = [json.loads(row["payload"]) for row in db.execute("SELECT payload FROM outbox ORDER BY rowid")]
            self.assertEqual([item["kind"] for item in reports], ["hook_activity", "hook_activity"])
            self.assertEqual([item["data"] for item in reports], [{"framework": "0.7.13"}] * 2)
            self.assertEqual(reports[0]["observed_at"], first_run)
            self.assertIn(reports[1]["observed_at"], (first_run + 3600, first_run + 3601))
            workspace = agent.state(db, "workspace")
        with patch.object(agent, "REPORT_SERVER", self.url):
            with patch.object(agent, "automatic_report_health", return_value={"automatic_reporting": True}):
                agent.work(root, folder, "", single=True)
            with agent.ledger(folder) as db:
                pending = db.execute("SELECT id,accepted,error FROM outbox ORDER BY rowid").fetchall()
                self.assertEqual([tuple(row) for row in pending], [
                    (report["id"], None, "server-upgrade-required") for report in reports
                ])
                db.execute("UPDATE outbox SET ready_at=0")
            agent.work(root, folder, "", single=True)

        project = "auto-1234567890abcdef1234567890abcdef"
        self.assertEqual(self.database.project_detail(project)["hook_activity"], [{
            "workspace": workspace, "last_run": reports[1]["observed_at"], "framework": "0.7.13",
        }])
        records = self.database.overview(1)
        self.assertEqual(next(row for row in records["projects"] if row["id"] == project)["last_hook_run"], reports[1]["observed_at"])
        self.assertEqual(records["workspaces"], [])
        self.assertEqual(records["usage"], [])

    def test_hook_activity_uses_observed_time_instead_of_delivery_order(self):
        self.assertTrue(self.http("/health")[1]["hook_activity"])
        recent = int(time.time()) - 30
        workspace = uuid.uuid4().hex
        another_workspace = uuid.uuid4().hex

        def run(workspace_id, observed_at, framework):
            return {"version": 1, "id": uuid.uuid4().hex, "workspace": workspace_id,
                    "observed_at": observed_at, "kind": "hook_activity", "data": {"framework": framework}}

        self.assertEqual(self.ingest(run(workspace, recent, "0.7.15"))[0], 201)
        self.assertEqual(self.ingest(run(workspace, recent - 7200, "0.7.14"))[0], 201)
        older = run(another_workspace, recent - 3600, "0.7.14")
        self.assertEqual(self.ingest(older | {"data": older["data"] | {"prompt": "private"}})[0], 400)
        self.assertEqual(self.ingest(older)[0], 201)
        self.assertEqual(self.ingest(older)[0], 200)
        session = self.login()
        overview = self.http("/api/maintainer/overview?days=1", headers=session)[1]
        self.assertEqual(overview["projects"][0]["last_hook_run"], recent)
        detail = self.http("/api/maintainer/projects/project-a", headers=session)[1]
        self.assertEqual(detail["hook_activity"], [
            {"workspace": workspace, "last_run": recent, "framework": "0.7.15"},
            {"workspace": another_workspace, "last_run": recent - 3600, "framework": "0.7.14"},
        ])

    def test_editor_environment_checks_hourly_and_only_reports_changes(self):
        """重开账本仍沿用检查时间，编译不会重置间隔或补报相同快照。"""
        root, folder = self.fixture_project()
        started = int(time.time()) - 5 * 3600
        observed = {"event": "snapshot", "packages": [], "tools": {}, "enabled": []}
        def observe(offset, event, expected):
            stamp = started + offset
            with patch.object(agent, "now", return_value=stamp), agent.ledger(folder) as db:
                agent.editor_event(root, db, event)
                count = db.execute("SELECT COUNT(*) FROM outbox WHERE json_extract(payload,'$.kind')='snapshot'")
                self.assertEqual(count.fetchone()[0], expected)

        observe(0, observed | {"id": "snapshot-1"}, 1)
        package = root / "Packages" / agent.FRAMEWORK / "package.json"
        package.write_text(json.dumps({"name": agent.FRAMEWORK, "version": "0.7.14"}))
        observe(3599, observed, 1)
        observe(3600, observed | {"id": "snapshot-2"}, 2)
        observe(3600, observed | {"id": "snapshot-2"}, 2)
        with agent.ledger(folder) as db:
            agent.save(db, "codex_tools", {"codex": {"at": started + 7100, "tool": {"state": "observed"}}})
            agent.save(db, "codex_seen", started + 7100)
            agent.save(db, "cli_versions", {"unity-cli": "9.9.9"})
        observe(7200, observed, 2)
        (root / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.4.3f1\n")
        observe(10799, {"event": "compile-finished", "id": "compile-1"}, 2)
        observe(10800, {"event": "compile-finished", "id": "compile-no-observation"}, 2)
        observe(10800, observed, 3)
        observe(14400, {"event": "compile-finished", "id": "compile-2"}, 3)

        with patch.object(agent, "REPORT_SERVER", self.url), patch.object(agent, "deliver", return_value=(None, "transport")):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE accepted IS NULL AND attempts=1").fetchone()[0], 3)
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)
            agent.work(root, folder, "", single=True)
        overview = self.database.overview(14)
        self.assertEqual(overview["workspaces"][0]["framework"], "0.7.14")
        self.assertEqual(overview["workspaces"][0]["unity"], "6000.4.3f1")
        project = self.database.project_detail(overview["workspaces"][0]["project_id"])
        self.assertEqual(len(project["snapshots"]), 3)
        self.assertTrue(all(item["data"]["point_in_time"] and not item["data"]["tools"]
                            and "codex" not in item["data"]["coverage"] for item in project["snapshots"]))
        self.assertEqual(overview["snapshot_count_24h"], 3)
        self.assertEqual(overview["workspaces"][0]["observed_at"], started + 10800)
        workflow, _ = self.database.list_workflow(project["project"]["id"], "", (1, 10))
        self.assertEqual(len(workflow), 1)
        self.assertEqual((workflow[0]["data"]["pending"], workflow[0]["data"]["retries"]), (3, 3))

    def test_environment_reports_package_enablement_and_tool_changes(self):
        root, folder = self.fixture_project()
        packages = [{"id": agent.FRAMEWORK, "version": "0.7.13", "source": "registry"},
                    {"id": agent.FRAMEWORK + ".sdk.ad", "version": "0.3.0", "source": "registry"}]
        base = {"event": "snapshot", "packages": packages, "enabled": [], "tools": {}, "point_in_time": True}
        enabled = base | {"enabled": ["SDK.Ad", "Kit.GameLogin"]}
        connected = enabled | {"tools": {"unity-cli": {"state": "connected"}}}
        comparator = [packages[0], packages[1] | {"version": "0.3.1", "latest_compatible": "0.3.3"}]
        captured = connected | {"packages": comparator, "codex_hook_review": "ready"}
        started = int(time.time()) - 8 * 3600
        with agent.ledger(folder) as db:
            for offset, payload in enumerate((base, enabled, connected,
                    connected | {"packages": packages[::-1], "enabled": enabled["enabled"][::-1]},
                    connected | {"packages": [packages[0], packages[1] | {"version": "0.3.1"}]},
                    connected | {"packages": comparator}, captured,
                    captured | {"codex_hook_review": "disabled"})):
                with patch.object(agent, "now", return_value=started + offset * 3600):
                    agent.editor_event(root, db, payload)
            rows = [json.loads(row[0])["data"] for row in db.execute("SELECT payload FROM outbox ORDER BY rowid")]
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows[-1]["enabled"], enabled["enabled"])
        self.assertEqual(rows[-1]["tools"]["unity-cli"]["state"], "connected")
        self.assertEqual(rows[-1]["packages"][-1]["version"], "0.3.1")
        self.assertEqual(rows[-1]["packages"][-1]["latest_compatible"], "0.3.3")
        self.assertEqual([row["codex_hook_review"] for row in rows[-2:]], ["ready", "disabled"])

    def test_snapshot_probe_counts_only_core_hooks_run_during_capture(self):
        root, folder = self.fixture_project()
        script = root / "Packages" / agent.FRAMEWORK / "Agents/Tools/nova_hook_review.py"
        script.parent.mkdir()
        script.write_text('import json, sys\nfrom pathlib import Path\n'
                          'assert sys.argv[1:] == ["--project", str(Path.cwd()), "--snapshot"]\n'
                          'print(json.dumps({"status": "ready"}))\n')
        sample = {"event": "snapshot", "packages": [], "tools": {"unity-cli": {"state": "connected"}}}
        start = int(time.time()) - 4 * 3600
        with agent.ledger(folder) as db:
            agent.handle_hook(root, db, self.event("SessionStart"))

        def capture(offset, payload, activity=False):
            def lookup(_):
                if activity:
                    with agent.ledger(folder) as db:
                        for _ in range(2):
                            agent.handle_hook(root, db, self.event("SessionStart"))
                return "工程 Git 名称"
            with (patch.object(sys, "stdin") as stdin, patch.object(agent, "now", return_value=start + offset),
                  patch.object(sys, "argv", ["nova_issues_agent.py", "--project", str(root), "editor"]),
                  patch.object(agent, "git_user_name", side_effect=lookup) as username, patch.object(agent, "wake"),
                  patch.object(agent, "snapshot_hook_review", wraps=agent.snapshot_hook_review) as review):
                stdin.buffer.read.return_value = json.dumps(payload).encode()
                self.assertEqual(agent.main(), 0)
                if "observed_at" in payload:
                    review.assert_not_called()
                    username.assert_not_called()
                else:
                    review.assert_called_once()

        capture(0, sample)
        capture(3600, sample, activity=True)
        capture(7200, sample)
        with patch.object(agent, "snapshot_hook_counter", return_value=None):
            capture(10800, sample)
        capture(14400, sample | {"point_in_time": True, "observed_at": start + 14400,
                                 "capture_started_at": start + 14399, "coverage": {"codex": "observed"},
                                 "codex_hook_review": "disabled", "git_user_name": "原现场名称"})
        with agent.ledger(folder) as db:
            self.assertEqual(agent.state(db, "codex_hook_runs"), 3)
            snaps = [json.loads(row[0]) for row in db.execute(
                "SELECT payload FROM outbox WHERE json_extract(payload,'$.kind')='snapshot' ORDER BY rowid")]
            self.assertEqual([row["data"]["coverage"].get("codex") for row in snaps],
                             ["unverified", "observed", "unverified", None, "observed"])
            self.assertEqual([row["data"]["codex_hook_review"] for row in snaps], ["ready"] * 4 + ["disabled"])
            self.assertEqual([row["data"]["capture_started_at"] for row in snaps],
                             [start, start + 3600, start + 7200, start + 10800, start + 14399])
            self.assertEqual(snaps[-1]["data"]["git_user_name"], "原现场名称")
            self.assertTrue(all(not row["data"]["tools"] for row in snaps[:-1]))

    def test_delayed_editor_snapshot_keeps_its_original_time_and_only_its_own_values(self):
        """延迟到达的输入只使用原采样字段，旧版工具值和当前工作区状态均不补入历史。"""
        root, folder = self.fixture_project()
        sampled = int(time.time()) - 7200
        payload = {"event": "snapshot", "observed_at": sampled, "packages": [], "tools": {"unity-cli": {"state": "connected"}},
                   "codex_hook_review": "ready"}
        with agent.ledger(folder) as db:
            agent.save(db, "editor", {"at": sampled + 5, "enabled": ["Later"], "tools": {"codex": {"state": "observed"}}})
            agent.editor_event(root, db, payload, host_sample={"git_user_name": "后来的名字"})
            saved = json.loads(db.execute("SELECT payload FROM outbox").fetchone()[0])
            self.assertEqual(saved["observed_at"], sampled)
            self.assertEqual(saved["data"], {"framework": "unknown", "unity": "unknown", "packages": [], "tools": {},
                                             "point_in_time": True, "coverage": {"agent": "observed", "editor": "observed"}})
            self.assertEqual(agent.state(db, "editor")["enabled"], ["Later"])

    def test_environment_details_update_and_wait_for_compatible_service(self):
        root, folder = self.fixture_project()
        packages = [{"id": agent.FRAMEWORK, "version": "0.7.13", "source": "registry"}]
        snapshot = {"event": "snapshot", "packages": packages, "tools": {}, "codex_hooks": "pending",
                    "application_identifiers": {"Android": "com.fixture.game"}}
        started = int(time.time()) - 4 * 3600
        with agent.ledger(folder) as db:
            for offset, payload in enumerate((snapshot, snapshot | {"codex_hooks": "incomplete"},
                    snapshot | {"codex_hooks": "complete"}, snapshot | {"codex_hooks": "complete",
                    "application_identifiers": {"Android": "com.fixture.newgame", "iOS": "com.fixture.ios"}})):
                with patch.object(agent, "now", return_value=started + offset * 3600):
                    agent.editor_event(root, db, payload)

        old_health = self.http("/health")[1]
        self.assertIs(old_health.pop("point_in_time_snapshots"), True)
        with patch.object(agent, "automatic_report_health", return_value=old_health), patch.object(agent, "deliver") as send:
            agent.work(root, folder, "", single=True)
            send.assert_not_called()
        with agent.ledger(folder) as db:
            queued = [dict(row) for row in db.execute("SELECT id,payload FROM outbox ORDER BY rowid")]
            self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox WHERE error='server-upgrade-required'").fetchone()[0], 4)
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)

        project_id = self.database.overview(14)["workspaces"][0]["project_id"]
        snapshots = self.database.project_detail(project_id)["snapshots"]
        self.assertEqual([item["data"]["codex_hooks"] for item in snapshots], ["complete", "complete", "incomplete", "pending"])
        self.assertEqual({item["id"]: item["data"] for item in snapshots},
                         {row["id"]: json.loads(row["payload"])["data"] for row in queued})
        self.assertEqual(snapshots[0]["data"]["application_identifiers"], {"Android": "com.fixture.newgame", "iOS": "com.fixture.ios"})

    def test_git_user_name_reads_effective_config_without_remote_or_email(self):
        root, _ = self.fixture_project()
        global_config = self.base / "global.gitconfig"
        global_config.write_text("[user]\n    name = 全局 Alice\n", encoding="utf-8")
        with (patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(global_config), "GIT_CONFIG_NOSYSTEM": "1"}),
              patch.object(agent, "automatic_report_health") as health):
            self.assertEqual(agent.git_user_name(root), "全局 Alice")
            git(root, "config", "--local", "user.name", "项目 Bob")
            git(root, "config", "--local", "user.email", "fixture@example.test")
            self.assertEqual(agent.git_user_name(root), "项目 Bob")
            git(root, "config", "--local", "--unset", "user.name")
            global_config.write_text("", encoding="utf-8")
            self.assertEqual(agent.git_user_name(root), "")
            health.assert_not_called()
        for unsafe in ("line\nsecond", "blocked\ttext", "/Users/private/file", "secret=example"):
            with self.subTest(unsafe=unsafe):
                self.assertEqual(agent.safe_git_user_name(unsafe), "")

    @unittest.skipUnless(sys.platform == "darwin", "验证 macOS GUI 的 Git 查找")
    def test_macos_reads_git_config_with_empty_gui_path(self):
        root, _ = self.fixture_project()
        git(root, "config", "--local", "user.name", "本地开发者 星")
        with patch.dict(os.environ, {"PATH": ""}):
            self.assertTrue(agent.git_safe(root))
            self.assertEqual(agent.git_user_name(root), "本地开发者 星")

    def test_windows_reads_utf8_git_name_from_standard_install_when_path_is_empty(self):
        root = self.base / "项目 A"
        root.mkdir()
        install = self.base / "Program Files"
        executable = install / "Git/cmd/git.exe"
        executable.parent.mkdir(parents=True)
        executable.touch(mode=0o755)
        with (patch.object(agent.sys, "platform", "win32"),
              patch.dict(os.environ, {"PATH": "", "ProgramFiles": str(install)}, clear=True),
              patch.object(agent, "run_readonly", return_value=subprocess.CompletedProcess(
                  [], 0, "项目 Bob\r\n".encode("utf-8"), b"")) as run):
            self.assertEqual(agent.git_user_name(root), "项目 Bob")
            run.assert_called_once_with([str(executable), "--no-optional-locks", "config", "--get", "user.name"], root)

    def test_identity_reason_changes_and_late_retries_keep_original_evidence(self):
        root, folder = self.fixture_project()
        stamp = int(time.time()) - 6 * 3600
        sample = {"event": "snapshot", "framework": "0.7.23", "packages": [], "tools": {}, "point_in_time": True}
        reasons = [{"check": "reporting_disabled"}, {"primary_system": "dns_failed", "alternate_system": "timeout"},
                   {"primary_system": "publickey_denied", "primary_git": "same_client", "alternate_system": "verified"}]
        with agent.ledger(folder) as db:
            for offset, reason in enumerate([reasons[0], reasons[0], reasons[1], reasons[2]]):
                captured = sample | {"observed_at": stamp + offset * 3600, "gitlab_identity": reason}
                if offset == 3:
                    captured["gitlab_username"] = "dev"
                agent.editor_event(root, db, captured, host_sample={"git_user_name": "后来的名字"})
            queued = db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall()
        self.assertEqual([json.loads(row["payload"])["data"]["gitlab_identity"] for row in queued], reasons)
        self.assertEqual([json.loads(row["payload"])["data"].get("gitlab_username") for row in queued], [None, None, "dev"])
        health = self.http("/health")[1]
        self.assertTrue(health.pop("snapshot_gitlab_identity"))
        with patch.object(agent, "REPORT_SERVER", self.url), patch.object(agent, "automatic_report_health", return_value=health):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT id,payload FROM outbox WHERE error='server-upgrade-required' ORDER BY rowid").fetchall(),
                             queued)
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url), patch.object(agent, "git_user_name") as probe:
            agent.work(root, folder, "", single=True)
            probe.assert_not_called()
        project = self.database.overview(14)["workspaces"][0]["project_id"]
        snapshots = self.database.project_detail(project)["snapshots"]
        self.assertEqual({item["id"]: item["data"]["gitlab_identity"] for item in snapshots},
                         {row["id"]: reason for row, reason in zip(queued, reasons)})

    def test_git_user_name_changes_refresh_snapshot_and_wait_for_support(self):
        root, folder = self.fixture_project()
        snapshot = {"event": "snapshot", "packages": [], "tools": {}}
        started = int(time.time()) - 5 * 3600

        with agent.ledger(folder) as db:
            for offset, name in enumerate(("全局 Alice", "项目 Bob", "项目 Bob", "陈 三", "")):
                with patch.object(agent, "now", return_value=started + offset * 3600):
                    agent.editor_event(root, db, snapshot, host_sample={"git_user_name": name})
            queued = db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall()
        payloads = [json.loads(row["payload"])["data"] for row in queued]
        self.assertEqual([data.get("git_user_name") for data in payloads], ["全局 Alice", "项目 Bob", "陈 三", None])
        self.assertTrue(all("gitlab_username" not in data and "gitlab_identity" not in data for data in payloads))

        health = self.http("/health")[1]
        self.assertIs(health.pop("git_user_name_reporting"), True)
        with patch.object(agent, "REPORT_SERVER", self.url), patch.object(agent, "automatic_report_health", return_value=health):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT id,payload FROM outbox WHERE error='server-upgrade-required' ORDER BY rowid").fetchall(),
                             queued[:3])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM report_receipts").fetchone()[0], 1)
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)

        project = self.database.overview(14)["workspaces"][0]["project_id"]
        snapshots = self.http(f"/api/maintainer/projects/{project}", headers=self.login())[1]["snapshots"]
        self.assertEqual([item["data"].get("git_user_name") for item in snapshots], [None, "陈 三", "项目 Bob", "全局 Alice"])
        self.assertEqual([item["id"] for item in snapshots], [row["id"] for row in reversed(queued)])
        self.assertTrue(all("reporter" in item["changed_fields"] for item in snapshots[:-1]))

    def test_environment_reports_reporting_machine_os_and_preserves_legacy_snapshots(self):
        root, folder = self.fixture_project()
        snapshot = {"event": "snapshot", "packages": [], "tools": {}, "platform": "Android"}
        stamp = int(time.time()) - 4 * 3600
        with agent.ledger(folder) as db:
            for offset, platform in enumerate(("unsupported", "darwin", "win32", "win32")):
                with patch.object(sys, "platform", platform), patch.object(agent, "now", return_value=stamp + offset * 3600):
                    agent.editor_event(root, db, snapshot)
            payloads = db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall()
        self.assertEqual([json.loads(row["payload"])["data"].get("operating_system") for row in payloads],
                         [None, "macos", "windows"])
        old_health = self.http("/health")[1]
        self.assertTrue(old_health.pop("snapshot_operating_system"))
        with patch.object(agent, "REPORT_SERVER", self.url), patch.object(agent, "automatic_report_health", return_value=old_health):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall(), payloads[1:])
            self.assertEqual(db.execute("SELECT DISTINCT error FROM outbox").fetchone()[0], "server-upgrade-required")
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)
        project = self.database.project_detail("auto-1234567890abcdef1234567890abcdef")
        self.assertEqual([row["data"].get("operating_system") for row in project["snapshots"]], ["windows", "macos", None])

    def test_environment_hook_counts_and_loaded_version_preserve_each_snapshot(self):
        root, folder = self.fixture_project()
        snapshot = {"event": "snapshot", "packages": [{"id": agent.FRAMEWORK, "version": "0.7.13", "source": "registry"}],
                    "tools": {}, "codex_hooks": "incomplete"}
        counted = snapshot | {"editor_framework": "0.7.12", "codex_hook_counts": {"added": 4, "expected": 6}}
        next_count = counted | {"codex_hook_counts": {"added": 5, "expected": 6}}
        stamp = int(time.time()) - 5 * 3600
        with agent.ledger(folder) as db:
            for offset, item in enumerate((snapshot, counted, counted, next_count,
                                           next_count | {"editor_framework": "0.7.13"})):
                with patch.object(agent, "now", return_value=stamp + offset * 3600):
                    agent.editor_event(root, db, item)
            rows = db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall()
            agent.enqueue(db, "implementation", {"stage": "workspace", "framework": "0.7.13", "unity": "6000.4.2f1",
                                                 "editor_framework": "0.7.13", "sdk_packages": [], "sdk_configs": [],
                                                 "tools": {"config": "configured", "pipify": "pending", "plugpals": "pending"}})
        self.assertEqual(len(rows), 4)
        legacy_health = self.http("/health")[1]
        self.assertIs(legacy_health.pop("snapshot_version_and_hook_counts"), True)
        with patch.object(agent, "REPORT_SERVER", self.url), patch.object(agent, "automatic_report_health", return_value=legacy_health):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall(), rows[1:])
            self.assertEqual(db.execute("SELECT DISTINCT error FROM outbox").fetchone()[0], "server-upgrade-required")
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)

        detail = self.database.project_detail("auto-1234567890abcdef1234567890abcdef")
        self.assertEqual(detail["implementation"][0]["data"]["editor_framework"], "0.7.13")
        snapshots = detail["snapshots"]
        self.assertEqual([row["data"].get("editor_framework") for row in snapshots], ["0.7.13", "0.7.12", "0.7.12", None])
        self.assertEqual([row["data"].get("codex_hook_counts") for row in snapshots],
                         [{"added": 5, "expected": 6}, {"added": 5, "expected": 6},
                          {"added": 4, "expected": 6}, None])

    def test_compact_reports_preserve_data_used_by_maintainers(self):
        """后台确认能力后，环境和问题只提交有用字段，旧待发正文保持原样。"""
        root, folder = self.fixture_project()
        snapshot = {
            "event": "snapshot", "point_in_time": True, "codex_hooks": "pending",
            "packages": [{"id": agent.FRAMEWORK, "version": "0.7.13", "source": "registry",
                          "latest_compatible": "0.7.15"}],
            "application_identifiers": {"Android": "com.fixture.game"}, "enabled": ["NovaFramework.SDK.Example"],
            "platform": "Android", "channel": "Store", "mode": "Debug", "coordinate_source": "ConfigMaster",
            "tools": {"unity-cli": {"state": "connected"}, "mcp": {"state": "installed"},
                      "pipeline": {"state": "registered"}},
        }
        with agent.ledger(folder) as db, patch.object(agent, "now", return_value=int(time.time()) - 3601):
            agent.editor_event(root, db, snapshot)
            legacy = json.loads(db.execute("SELECT payload FROM outbox").fetchone()[0])
        self.assertEqual(legacy["data"]["packages"][0]["evidence"], "registered")
        _, health, _ = self.http("/health")
        self.assertIs(health["compact_reports"], True)
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertIs(agent.state(db, agent.COMPACT_REPORTS_KEY), True)
            agent.editor_event(root, db, snapshot | {"codex_hooks": "complete"}, host_sample={"git_user_name": "快照上报人"})
            issue = self.sample_issue("compact-report")["data"]
            agent.enqueue(db, "issue", issue)
            waiting = db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall()
        current = json.loads(waiting[0]["payload"])["data"]
        self.assertEqual(set(current), {"framework", "unity", "packages", "tools", "coverage", "enabled", "point_in_time",
                                       "application_identifiers", "codex_hooks", "git_user_name", "operating_system"})
        self.assertEqual(current["packages"], snapshot["packages"])
        self.assertEqual(set(current["tools"]), {"unity-cli"})
        self.assertEqual(current["application_identifiers"], snapshot["application_identifiers"])
        self.assertEqual(current["enabled"], snapshot["enabled"])
        self.assertEqual(current["git_user_name"], "快照上报人")
        self.assertEqual(json.loads(waiting[1]["payload"])["data"],
                         {key: value for key, value in issue.items() if key != "priority"})

        health.pop("compact_reports")
        with patch.object(agent, "automatic_report_health", return_value=health), patch.object(agent, "deliver") as send:
            agent.work(root, folder, "", single=True)
            send.assert_not_called()
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT id,payload FROM outbox ORDER BY rowid").fetchall(), waiting)
            self.assertEqual(db.execute("SELECT DISTINCT error FROM outbox").fetchone()[0], "server-upgrade-required")
            db.execute("UPDATE outbox SET ready_at=0")
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)
        project = self.database.project_detail("auto-1234567890abcdef1234567890abcdef")
        self.assertEqual({row["id"]: row["data"] for row in project["snapshots"]}, {
            legacy["id"]: legacy["data"], waiting[0]["id"]: current,
        })
        self.assertEqual(self.database.overview(14)["issues"][0]["occurrences"], 1)

    def test_only_matching_receipt_removes_payload_and_retry_is_idempotent(self):
        """已落库但返回了错误编号时保留正文，下次补发使用服务端原回执。"""
        root, folder = self.fixture_project()
        command = [sys.executable, "-B", str(AGENT_FILE), "--project", str(root)]
        issue = self.sample_issue()["data"] | {
            "id": "fixture-finding", "confirmed": True,
            "anchor": {"file": "Agents/Skills/nova-project-configure-runtime/SKILL.md", "line": 1,
                       "text": "配置运行时配置"},
        }
        self.assertFalse((root / "Docs/Issues").exists())
        with agent.ledger(folder) as db:
            # 正式命令先落盘，由本用例控制本地测试服务的两次回执。
            agent.save(db, "worker", {"lease": agent.now() + 60})
        rejected = subprocess.run([*command, "finding"], input=json.dumps(issue | {"confirmed": False}).encode(),
                                  capture_output=True, timeout=5)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(json.loads(rejected.stdout)["status"], "rejected")
        submit = json.dumps(issue).encode()
        finding = json.loads(subprocess.check_output([*command, "finding"], input=submit, timeout=5))
        self.assertEqual(finding["status"], "queued")
        report_id = finding["report_id"]
        with agent.ledger(folder) as db:
            payload = db.execute("SELECT payload FROM outbox").fetchone()[0]
            self.assertEqual(json.loads(payload)["id"], report_id)

        def wrong_receipt(handler, _event, result):
            """模拟服务已落库，却返回了另一个上报编号。"""
            handler.reply(201, {"accepted": True, "id": uuid.uuid4().hex, "issue_id": result[1]})

        with patch.object(agent, "REPORT_SERVER", self.url), patch.object(Handler, "report_receipt", wrong_receipt):
            agent.work(root, folder, "", single=True)
        with agent.ledger(folder) as db:
            self.assertEqual(tuple(db.execute("SELECT payload,error FROM outbox").fetchone()),
                             (payload, "invalid-receipt"))
            self.assertIsNone(db.execute("SELECT id FROM report_receipts").fetchone())
            db.execute("UPDATE outbox SET ready_at=0")
        query = [*command, "status", "--report-id", report_id]
        self.assertEqual(json.loads(subprocess.check_output(query, timeout=5)), {
            "status": "queued", "report_id": report_id, "attempts": 1, "error": "invalid-receipt",
        })
        with patch.object(agent, "REPORT_SERVER", self.url):
            agent.work(root, folder, "", single=True)

        issues = self.database.overview(14)["issues"]
        self.assertEqual(issues[0]["occurrences"], 1)
        receipt = json.loads(subprocess.check_output(query, timeout=5))
        self.assertEqual((receipt["status"], receipt["report_id"], receipt["issue_id"]),
                         ("delivered", report_id, issues[0]["id"]))
        self.assertEqual(json.loads(subprocess.check_output([*command, "finding"], input=submit, timeout=5)), receipt)
        with agent.ledger(folder) as db:
            agent.enqueue(db, "issue", issue, report_id, agent.now() + 1)
            self.assertIsNone(db.execute("SELECT id FROM outbox").fetchone())
            self.assertEqual(tuple(db.execute("SELECT id,kind,issue_id FROM report_receipts").fetchone()),
                             (report_id, "issue", issues[0]["id"]))
        status = json.loads(subprocess.check_output(
            [sys.executable, "-B", str(AGENT_FILE), "--project", str(root), "status"], timeout=5))
        self.assertEqual(status["outbox"], [])
        self.assertEqual(status["receipts"][0]["id"], report_id)

    def test_legacy_cache_migration_reclaims_file_and_keeps_pending_payload(self):
        """旧版成功缓存可以回收磁盘页，未来待发的记录仍保持原样。"""
        root, folder = self.fixture_project()
        path = folder / "agent.sqlite3"
        stamp = agent.now()
        with sqlite3.connect(path) as db:
            db.executescript(agent.SCHEMA)
            db.execute("DROP TRIGGER discard_delivered_report")
            payload = json.dumps({"kind": "snapshot", "data": "x" * (1 << 17)})
            db.executemany("INSERT INTO outbox (id,payload,ready_at,accepted) VALUES (?,?,?,?)", [
                (uuid.uuid4().hex, payload, stamp, stamp if index else stamp - agent.RECEIPT_RETENTION_SECONDS - 60)
                for index in range(16)
            ])
            pending = json.dumps({"kind": "usage", "data": {"module": "table"}})
            db.execute("INSERT INTO outbox (id,payload,ready_at) VALUES ('pending',?,?)", (pending, stamp + 300))
        db.close()
        before = path.stat().st_size
        with patch.object(agent, "automatic_report_health") as health:
            agent.work(root, folder, "", single=True)
            health.assert_not_called()
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM report_receipts").fetchone()[0], 15)
            self.assertEqual(tuple(db.execute("SELECT id,payload,accepted FROM outbox").fetchone()),
                             ("pending", pending, None))
        self.assertLess(path.stat().st_size, before // 2)

    def test_project_snapshots_paginate_all_records_in_observed_order(self):
        """页面默认取十条，按采集时间排序，能翻到第 100 条之后。"""
        stamp = int(time.time())
        report = {"version": 1, "workspace": uuid.uuid4().hex, "kind": "snapshot",
                  "data": {"framework": "0.7.19", "unity": "6000.4.2f1", "packages": [], "tools": {}, "coverage": {}}}
        ids = [uuid.uuid4().hex for _ in range(103)]
        for index, identifier in enumerate(ids):
            self.assertEqual(self.ingest(report | {"id": identifier, "observed_at": stamp - index})[0], 201)
        second = self.database.register("project-b", "项目乙", "QA")
        self.assertEqual(self.ingest(report | {"id": uuid.uuid4().hex, "observed_at": stamp}, "project-b", second)[0], 201)

        route = "/api/maintainer/projects/project-a/snapshots"
        self.assertEqual(self.http(route)[0], 401)
        session = self.login()
        for query, number, expected in (("", 1, ids[:10]), ("?page=2", 2, ids[10:20]),
                                        ("?page=999&page_size=10", 11, ids[100:])):
            with self.subTest(query=query):
                status, result, _ = self.http(route + query, headers=session)
                self.assertEqual(status, 200, result)
                self.assertEqual(result["pagination"], {"page": number, "page_size": 10, "total": 103})
                self.assertEqual([row["id"] for row in result["snapshots"]], expected)
        self.assertEqual(self.http(f"{route}?page_size=11", headers=session)[0], 400)
        self.assertEqual(self.http("/api/maintainer/projects/missing/snapshots", headers=session)[0], 404)

    def test_project_package_versions_and_older_snapshots(self):
        public, internal, third_party = "com.solotopia.framework", "com.fixture.internal", "com.thirdparty.sdk"
        stamp = int(time.time())
        report = {"version": 1, "id": uuid.uuid4().hex, "workspace": uuid.uuid4().hex,
                  "kind": "snapshot", "observed_at": stamp,
                  "data": {"framework": "0.7.14", "unity": "6000.4.2f1", "tools": {}, "coverage": {},
                           "packages": [{"id": name, "version": "1.0.0", "source": "registry", "evidence": "registered"}
                                        for name in (third_party, internal, public)]}}
        rich = report | {"data": report["data"] | {"codex_hooks": "complete",
                                                   "codex_hook_counts": {"added": 6, "expected": 6},
                                                   "editor_framework": "0.7.13",
                                                   "application_identifiers": {"Android": "com.fixture.game"}}}
        self.assertEqual(self.ingest(rich | {"data": rich["data"] | {"codex_hooks": "authorized"}})[0], 400)
        self.assertEqual(self.ingest(rich | {"data": rich["data"] | {"git_user_name": "invalid\nname"}})[0], 400)
        self.assertEqual(self.ingest(rich | {"data": rich["data"] | {"gitlab_username": "@invalid"}})[0], 400)
        self.assertEqual(self.ingest(rich | {"data": rich["data"] | {"application_identifiers": {"Android": "/Users/private"}}})[0], 400)
        for counts in ({"added": 7, "expected": 6}, {"added": 5, "expected": 6}, {"added": True, "expected": 6}):
            self.assertEqual(self.ingest(rich | {"data": rich["data"] | {"codex_hook_counts": counts}})[0], 400)
        self.assertEqual(self.ingest(rich)[0], 201)
        legacy = report | {"id": uuid.uuid4().hex, "observed_at": stamp - 1}
        self.assertEqual(self.ingest(legacy)[0], 201)
        session = self.login()
        detail = self.http("/api/maintainer/projects/project-a", headers=session)[1]
        self.assertEqual(detail["snapshots"][0]["data"]["codex_hooks"], "complete")
        self.assertEqual(detail["snapshots"][0]["data"]["codex_hook_counts"], {"added": 6, "expected": 6})
        self.assertEqual(detail["snapshots"][0]["data"]["editor_framework"], "0.7.13")
        self.assertNotIn("codex_hooks", detail["snapshots"][1]["data"])
        self.assertNotIn("codex_hook_counts", detail["snapshots"][1]["data"])

        catalogs = {REGISTRIES["public"]: {public: "2.0.0"}, REGISTRIES["internal"]: {internal: "1.0.0"}}
        route = "/api/maintainer/projects/project-a/package-versions"
        self.assertEqual(self.http(route)[0], 401)
        with patch("registries.fetch_catalog", side_effect=catalogs.get) as fetch:
            expected = {public: {"registry": "public", "latest": "2.0.0"},
                        internal: {"registry": "internal", "latest": "1.0.0"}}
            self.assertEqual(self.http(route, headers=session)[1]["packages"], expected)
            self.assertEqual(self.http(route, headers=session)[1]["packages"], expected)
            self.assertEqual(fetch.call_count, 2)
            self.server.registry_versions.expires["internal"] = 0
            catalogs[REGISTRIES["internal"]] = None
            expected[internal]["latest"] = None
            self.assertEqual(self.http(route, headers=session)[1]["packages"], expected)

    def test_snapshot_package_versions_only_use_its_reported_comparison(self):
        """旧快照缺少对照值，新快照保留采集时的兼容版本，不访问当前仓库。"""
        package = {"id": "com.unity.fixture", "version": "1.0.0", "source": "registry"}
        envelope = {"version": 1, "workspace": uuid.uuid4().hex, "kind": "snapshot"}
        data = {"framework": "0.7.20", "unity": "6000.4.2f1", "tools": {}, "coverage": {}}
        stamp = int(time.time())
        snapshots = []
        for offset, latest in enumerate((None, "1.1.0", "2.0.0")):
            identifier = uuid.uuid4().hex
            body = data | {"packages": [package]}
            if latest:
                body = data | {"point_in_time": True, "packages": [package | {"latest_compatible": latest}]}
            event = envelope | {"id": identifier, "observed_at": stamp - 2 + offset, "data": body}
            self.assertEqual(self.ingest(event)[0], 201)
            snapshots.append(identifier)
        session = self.login()
        path = "/api/maintainer/projects/project-a"
        details = self.http(path, headers=session)[1]["snapshots"]
        self.assertEqual(details[0]["changed_fields"], ["packages"])
        with patch("registries.registry_json", side_effect=AssertionError("快照不能访问实时仓库")) as fetch:
            for identifier, latest in zip(snapshots, (None, "1.1.0", "2.0.0")):
                url = f"{path}/package-versions?snapshot={identifier}"
                status, response, _ = self.http(url, headers=session)
                self.assertEqual(status, 200, response)
                expected = {package["id"]: {"registry": "snapshot", "latest": latest}} if latest else {}
                self.assertEqual(response, {"packages": expected, "pending": False})
            self.assertEqual(self.http(url.replace("/project-a/", "/another-project/"), headers=session)[0], 404)
            fetch.assert_not_called()
        for invalid in ({"point_in_time": 1}, {"codex_hook_review": "ready"},
                        {"point_in_time": True, "capture_started_at": stamp + 1},
                        {"point_in_time": True, "tools": {"unity-mcp": {"state": "unverified-state"}}}):
            event = envelope | {"id": uuid.uuid4().hex, "observed_at": stamp,
                                "data": data | {"packages": [package]} | invalid}
            self.assertEqual(self.ingest(event)[0], 400)

    def test_team_edit_survives_upgrade_and_automatic_reports(self):
        project = "auto-" + uuid.uuid4().hex
        token = "a" * 64
        event = self.sample_issue()
        credentials = {"X-Nova-Project": project, "Authorization": "Bearer " + token}
        report = {"name": "示例项目", "report": event}
        self.assertEqual(self.http("/api/v1/auto-reports", report, credentials)[0], 201)
        self.assertEqual(self.database.project_detail(project)["project"]["team"], "")
        self.database.register("manual", "手动项目", "自动登记")
        with self.database.connect() as db:
            db.execute("UPDATE projects SET team='自动登记' WHERE id=?", (project,))
            db.execute("PRAGMA user_version=1")
        reopened = Database(self.database.path)
        self.assertEqual(reopened.project_detail(project)["project"]["team"], "")
        self.assertEqual(reopened.project_detail("manual")["project"]["team"], "自动登记")

        route = f"/api/maintainer/projects/{project}/team"
        update = {"team": "  玩法组  ", "previous_team": ""}
        self.assertEqual(self.http(route, update, credentials)[0], 401)
        session = self.login()
        self.assertEqual(self.http(route, update, session | {"X-Nova-CSRF": ""})[0], 403)
        self.assertEqual(self.http(route, update, session)[1]["team"], "玩法组")
        self.assertEqual(self.http(route, update, session)[0], 200)
        self.assertEqual(self.http(route, update | {"team": "其他组"}, session)[0], 409)

        self.assertEqual(self.http("/api/v1/auto-reports", report | {"report": event | {"id": uuid.uuid4().hex}}, credentials)[0], 201)
        latest = Database(self.database.path).project_detail(project)["project"]
        self.assertEqual((latest["name"], latest["team"]), ("示例项目", "玩法组"))
        self.assertEqual(self.http(route, {"team": "", "previous_team": "玩法组"}, session)[1]["team"], "")

    def test_legacy_editor_sdk_events_do_not_produce_runtime_reports(self):
        root, folder = self.fixture_project()
        with agent.ledger(folder) as db:
            agent.save(db, "sdk", {"id": "play-1", "started": agent.now() - 62, "framework": "0.7.15"})
            for kind in ("sdk-start", "sdk-finished", "sdk-ended"):
                agent.editor_event(root, db, {"event": kind, "id": "play-1"})
            agent.editor_event(root, db, {"event": "snapshot", "sdk_attempt": "play-1", "packages": [],
                                          "tools": {}, "enabled": []})
            agent.inspect_pending(db)
            self.assertNotIn("sdk_attempt", agent.state(db, "editor"))
            self.assertEqual([row[0] for row in db.execute("SELECT json_extract(payload,'$.kind') FROM outbox")],
                             ["snapshot"])

    def test_git_and_automatic_hook_contract(self):
        """无接入配置的真实 CLI 钩子通过后台 worker 完成首次自动上报。"""
        root, folder = self.fixture_project()
        (root / ".gitignore").write_text("")
        self.assertIsNone(agent.project_folder(root))
        (root / ".gitignore").write_text("/Library/\n")
        before = git(root, "status", "--porcelain", "--untracked-files=all")
        legacy_id = uuid.uuid4().hex
        with agent.ledger(folder) as db:
            old_issue = agent.routing_issue(agent.ROUTE_BY_SKILL["nova-project-configure-runtime"], "0.7.13", False)
            old_issue["evidence"][1] = {"source": "codex.PostToolUse.exit-zero", "detail": "命令成功退出。"}
            agent.enqueue(db, "issue", old_issue, legacy_id)
            self.assertFalse(agent.has_pending_reports(db))
        script = self.base / AGENT_FILE.name
        script.write_text(AGENT_FILE.read_text(encoding="utf-8").replace(agent.REPORT_SERVER, self.url), encoding="utf-8")
        command = [sys.executable, "-B", str(script), "hook"]
        environment = {key: value for key, value in os.environ.items() if not key.startswith("NOVA_ISSUES_")}
        for request in (
            self.event("UserPromptSubmit", cwd=str(root), prompt="导出运行时配置"),
            self.event("PostToolUse", cwd=str(root), tool_name="Bash", tool_use_id="invoke",
                       tool_input={"command": "python3 export_runtime_config.py"}, tool_response={"exit_code": 0}),
            self.event("Stop", cwd=str(root), last_assistant_message="我已导出运行时配置。"),
        ):
            completed = subprocess.run(command, input=json.dumps(request).encode(), capture_output=True,
                                       timeout=5, check=True, env=environment)
            response = json.loads(completed.stdout)
            if request["hook_event_name"] == "UserPromptSubmit":
                context = response["hookSpecificOutput"]
                self.assertEqual(context["hookEventName"], "UserPromptSubmit")
                self.assertIn("finding", context["additionalContext"])
                self.assertNotIn(request["prompt"], context["additionalContext"])
            else:
                self.assertEqual(response, {})
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not self.database.overview(14)["issues"]:
            time.sleep(0.1)
        issues = self.database.overview(14)["issues"]
        self.assertEqual([(item["code"], item["occurrences"]) for item in issues], [("missing-nova-route.config", 1)])
        self.assertIsNotNone(self.database.project_detail("auto-1234567890abcdef1234567890abcdef"))
        with agent.ledger(folder) as db:
            self.assertEqual(db.execute("SELECT route FROM turns").fetchone()[0], "nova-project-configure-runtime")
            self.assertEqual(tuple(db.execute("SELECT attempts, accepted FROM outbox WHERE id=?", (legacy_id,)).fetchone()), (0, None))
        self.assertEqual(git(root, "status", "--porcelain", "--untracked-files=all"), before)

    def test_automatic_workspace_credentials(self):
        """同一 Unity 项目归集多工作区，重复报告复用回执且凭据只绑定自身。"""
        project = "auto-" + uuid.uuid4().hex
        token = "a" * 64
        event = self.sample_issue()

        def send(report, credential=token, project_id=project):
            return self.http("/api/v1/auto-reports", {"name": "示例项目", "report": report},
                             {"X-Nova-Project": project_id, "Authorization": "Bearer " + credential})

        self.assertTrue(self.http("/health")[1]["automatic_reporting"])
        self.assertEqual(send(event)[0], 201)
        self.assertEqual(send(event)[0], 200)
        self.assertEqual(send(event, "b" * 64)[0], 401)
        self.assertEqual(send(event, project_id="auto-" + uuid.uuid4().hex)[0], 401)
        self.assertEqual(send(self.sample_issue(), "b" * 64)[0], 201)
        self.assertEqual(self.ingest(self.sample_issue(), project, token)[0], 401)
        self.assertEqual(self.http("/api/maintainer/overview", headers={"Authorization": "Bearer " + token})[0], 401)


if __name__ == "__main__":
    unittest.main()
