"""用临时消费工程验证问题证据的包归属、脱敏传输与分组。"""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

from database import Database, issue_report_details
from protocol import validate_issue


script = Path(__file__).resolve().parents[2] / "Assets/Framework/Agents/Tools/nova_issues_agent.py"
spec = importlib.util.spec_from_file_location("finding_agent", script)
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)


class FindingPackageTests(unittest.TestCase):
    def setUp(self):
        """准备嵌入主包与 registry 扩展包，不启动 Editor 或联网。"""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.framework = self.root / "Packages" / agent.FRAMEWORK
        self.sdk = agent.FRAMEWORK + ".sdk.ad"
        self.extension = self.root / "Library/PackageCache" / (self.sdk + "@opaque")
        for directory, name, version in ((self.framework, agent.FRAMEWORK, "1.0.0"), (self.extension, self.sdk, "2.0.0")):
            directory.mkdir(parents=True)
            (directory / "package.json").write_text(json.dumps({"name": name, "version": version}))
        (self.root / "Packages/packages-lock.json").write_text(json.dumps({"dependencies": {
            agent.FRAMEWORK: {"source": "embedded", "version": "file:framework"},
            self.sdk: {"source": "registry", "version": "2.0.0"}}}))
        self.issue = dict(id="one", code="broken-reference", area="settings", title="引用缺失", summary="资源引用缺失",
                          expected="取得已配置引用", actual="读取的引用为空", confirmed=True)

    def test_consumer_cli_returns_the_same_extension_receipt_on_retry(self):
        """从消费工程的正式命令登记扩展包问题，并按返回编号查询同一条待发记录。"""
        (self.root / "ProjectSettings").mkdir()
        (self.root / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.4.2f1\n")
        (self.extension / "Guide.md").write_text("package anchor\n")
        folder = agent.project_folder(self.root)
        with agent.ledger(folder) as db:
            agent.save(db, "worker", {"id": "offline-test", "lease": agent.now() + 300})
        command = [sys.executable, "-B", str(script), "--project", str(self.root)]
        report = self.issue | {"anchor": {"package": self.sdk, "file": "Guide.md", "text": "package anchor", "line": 1}}
        def cli(*args, data=None):
            return json.loads(subprocess.check_output([*command, *args], input=data, text=True, timeout=5))
        result = cli("finding", data=json.dumps(report))
        self.assertEqual(result["status"], "queued")
        self.assertEqual(cli("finding", data=json.dumps(report))["report_id"], result["report_id"])
        self.assertEqual(cli("status", "--report-id", result["report_id"])["status"], "queued")
        with agent.ledger(folder) as db:
            stored, = db.execute("SELECT payload FROM outbox WHERE id=?", (result["report_id"],)).fetchone()
            self.assertEqual(issue_report_details(json.loads(stored)["data"])[0], {"id": self.sdk, "version": "2.0.0"})

    def test_local_archive_framework_requires_registration_after_the_last_binding_change(self):
        """旧工程通过压缩包装主框架时，可沿用有效注册；更换压缩包后等候 Editor 重新注册。"""
        packages = self.root / "Packages"
        cache = self.extension.parent / (agent.FRAMEWORK + "@archive")
        self.framework.rename(cache)
        archive = packages / "framework.tgz"
        with tarfile.open(archive, "w:gz") as package:
            package.add(cache / "package.json", arcname="package/package.json")
        binding = "file:framework.tgz"
        manifest = packages / "manifest.json"
        lock = packages / "packages-lock.json"
        manifest.write_text(json.dumps({"dependencies": {agent.FRAMEWORK: binding}}))
        lock.write_text(json.dumps({"dependencies": {agent.FRAMEWORK: {"version": binding, "source": "localtarball"}}}))
        stamp = agent.now()
        for path in (manifest, lock, archive, cache / "package.json"):
            os.utime(path, (stamp - 2, stamp - 2))
        with agent.ledger(self.root) as db:
            agent.save(db, "editor_source", str(cache))
            self.assertEqual(agent.resolved_framework(self.root, db, current_only=True), (None, None))
            registered = {"id": agent.FRAMEWORK, "version": "1.0.0", "source": "local", "evidence": "registered"}
            agent.save(db, "editor", {"at": stamp, "packages": [registered]})
            self.assertEqual(agent.resolved_framework(self.root, db, current_only=True), ("1.0.0", cache))
            anchor = {"file": "package.json", "line": 1, "text": agent.FRAMEWORK}
            self.assertTrue(agent.finding(self.root, db, self.issue | {"anchor": anchor}))
            os.utime(archive, (stamp + 2, stamp + 2))
            self.assertFalse(agent.finding(self.root, db, self.issue | {"anchor": anchor}))

    def test_two_installed_packages_and_legacy_reports_keep_their_own_identity(self):
        """同名发生记录跨包分开，重复提交归回原问题，传输中不包含原文。"""
        filename = "Layout.prefab"
        text = "m_Component: example-anchor-only"
        for directory in (self.framework, self.extension):
            (directory / filename).write_text("%YAML 1.1\n" + text)
        anchor = {"file": filename, "line": 2, "text": text}
        with agent.ledger(self.root) as local:
            first = agent.finding(self.root, local, self.issue | {"anchor": anchor})
            second = agent.finding(self.root, local, self.issue | {"anchor": anchor | {"package": self.sdk}})
            self.assertEqual(first, agent.event_id("finding", "one", "settings", "broken-reference"))
            self.assertTrue(second)
            self.assertNotEqual(first, second)
            self.assertEqual(agent.finding(self.root, local, self.issue | {"anchor": anchor | {"package": self.sdk}}), second)
            rows = [json.loads(row[0]) for row in local.execute("SELECT payload FROM outbox ORDER BY rowid")]
        self.assertNotIn("example-anchor-only", str(rows))
        self.assertNotIn(str(self.root), str(rows))
        database = Database(self.root / "server.sqlite3")
        with database.connect() as db:
            for report in rows:
                validate_issue(report["data"])
            a, b = [database.attach_issue(db, r) for r in rows]
            self.assertNotEqual(a, b)
            self.assertEqual(database.attach_issue(db, rows[1]), b)
        self.assertEqual(issue_report_details(rows[0]["data"])[0], {"id": agent.FRAMEWORK, "version": "1.0.0"})
        self.assertEqual(issue_report_details(rows[1]["data"])[0], {"id": self.sdk, "version": "2.0.0"})

    def test_only_current_owned_text_assets_and_real_lines_are_accepted(self):
        """拒绝错误包、歧义缓存、越界、二进制和错误行；支持大型导航表。"""
        anchor = {"package": self.sdk, "file": "Gameplay.asmdef", "line": 1, "text": "Gameplay"}
        (self.extension / "Gameplay.asmdef").write_text('{"name":"Gameplay"}')
        (self.extension / "Invalid.asset").write_bytes(b"binary\x00Gameplay")
        (self.extension / "Escape.asmdef").symlink_to(self.framework / "package.json")
        with agent.ledger(self.root) as db:
            def submit(**changes):
                return agent.finding(self.root, db, self.issue | {"anchor": anchor | changes})
            self.assertTrue(submit())
            for changes in ({"package": "com.thirdparty.other"}, {"package": self.sdk + ".unknown"},
                            {"file": "../outside.asmdef"}, {"file": "Escape.asmdef", "text": "version"},
                            {"file": "Invalid.asset"}, {"line": 2}, {"text": "Wrong"}):
                with self.subTest(changes=changes):
                    self.assertFalse(submit(**changes))
            (self.extension / "coverage.json").write_text("\n" * 8200 + '{"entry":"Gameplay"}')
            self.assertTrue(submit(file="coverage.json", line=8201))
            stale = self.extension.with_name(self.sdk + "@other")
            stale.mkdir()
            (stale / "package.json").write_bytes((self.extension / "package.json").read_bytes())
            self.assertFalse(submit())
