"""使用独立进程和临时消费工程，验证首次升级与只读续验的边界。"""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parents[1]
PACKAGE = "com.solotopia.nova.framework"
REGISTRY = "https://packages.example.invalid/nova"
TARGET = "1.1.0"


class FrameworkUpgradeTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "Consumer"
        (self.root / "Packages").mkdir(parents=True)
        self.install("1.0.0")

    def install(self, version, *, source=REGISTRY):
        packages = self.root / "Packages"
        (packages / "manifest.json").write_text(json.dumps({"dependencies": {PACKAGE: version},
            "scopedRegistries": [{"url": source, "scopes": ["com.solotopia"]}]}))
        (packages / "packages-lock.json").write_text(json.dumps({"dependencies": {PACKAGE:
            {"depth": 0, "source": "registry", "version": version, "url": source}}}))

    def cli(self, *arguments, root=None, response=None):
        result = subprocess.run([sys.executable, "-B", str(TOOLS / "nova_framework_upgrade.py"),
                                 "--project-root", str(root or self.root), *arguments],
                                input=json.dumps(response) if response else None, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual("", result.stderr)
        return json.loads(result.stdout)

    def begin(self, target=TARGET):
        return self.cli("begin", "--target", target)["attempt"]

    def submitted(self, attempt, *, version=TARGET, operation="add", root=None, job="a" * 32, status=None):
        data = {"operation": operation, "package_": PACKAGE + "@" + version, "job_id": job}
        response = {"success": True, "data": data}
        if status:
            data["status"] = status
        else:
            response["_mcp_status"] = "pending"
        return self.cli("submitted", "--attempt", attempt, "--host-project", str(root or self.root),
                        response=response)

    def snapshot(self):
        return {p.relative_to(self.root): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest())
                for p in self.root.rglob("*") if p.is_file()}

    def test_resume_verify_does_not_write_and_new_same_version_is_not_applicable(self):
        attempt = self.begin()
        self.assertEqual("submitted", self.submitted(attempt)["phase"])
        self.assertEqual("submitted", self.submitted(attempt)["phase"])
        self.assertEqual("target_not_resolved", self.cli("inspect")["reason"])
        self.install(TARGET)
        before = self.snapshot()
        result = self.cli("inspect", "--target", TARGET)
        self.assertEqual(("manifest_and_lock_verified", attempt, "a" * 32),
                         (result["phase"], result["attempt"], result["job"]))
        self.assertEqual("not_applicable", self.cli("begin", "--target", TARGET)["status"])
        self.assertEqual(before, self.snapshot())
        database = next(self.root.rglob("receipts.sqlite3"))
        self.assertNotIn(REGISTRY.encode(), database.read_bytes())

    def test_missing_and_newer_unsubmitted_attempt_never_fall_back(self):
        self.assertEqual("no_saved_attempt", self.cli("inspect")["reason"])
        self.assertFalse((self.root / "Library").exists())
        earlier = self.begin()
        self.submitted(earlier)
        self.begin("1.2.0")
        self.install(TARGET)
        self.assertEqual("submission_unproven", self.cli("inspect")["reason"])
        self.assertEqual("frozen_target_mismatch", self.cli("inspect", "--target", TARGET)["reason"])
        self.assertEqual("manifest_and_lock_verified", self.cli("inspect", "--attempt", earlier)["phase"])

    def test_mismatched_project_source_job_or_target_cannot_close_original_upgrade(self):
        attempt = self.begin()
        for kwargs in ({"version": "2.0.0"}, {"root": self.root.parent}, {"operation": "remove"},
                       {"status": "unrecognized"}, {"job": "bad"}):
            with self.subTest(kwargs=kwargs):
                self.assertEqual("blocked", self.submitted(attempt, **kwargs)["status"])
        self.assertEqual("submission_unproven", self.cli("inspect")["reason"])
        self.submitted(attempt)
        self.assertEqual("blocked", self.submitted(attempt, job="b" * 32)["status"])
        self.install(TARGET)
        manifest = self.root / "Packages/manifest.json"
        manifest.write_text(json.dumps({"dependencies": {PACKAGE: TARGET}}))
        self.assertEqual("registry_changed", self.cli("inspect")["reason"])
        self.install(TARGET, source=REGISTRY + "-other")
        self.assertEqual("registry_changed", self.cli("inspect")["reason"])
        copy = self.root.parent / "Other"
        shutil.copytree(self.root, copy)
        self.assertEqual("attempt_or_project_mismatch", self.cli("inspect", root=copy)["reason"])

    def test_failed_job_and_reused_job_remain_distinguishable(self):
        attempt = self.begin()
        self.submitted(attempt, status="failed")
        self.assertEqual("blocked", self.submitted(self.begin())["status"])
        self.install(TARGET)
        self.assertEqual("host_job_failed", self.cli("inspect", "--attempt", attempt)["reason"])
        self.assertEqual("submission_unproven", self.cli("inspect")["reason"])

    def test_task_contract_exposes_only_read_only_steps_for_resume(self):
        agents = TOOLS.parent
        coverage = json.loads((agents / "coverage.json").read_text())["userTasks"]
        by_id = {task["id"]: task for task in coverage}
        fresh = by_id["package.framework.upgrade"]
        resume = by_id["package.framework.upgrade.resume"]
        self.assertEqual("external-host", fresh["execution"]["mode"])
        self.assertEqual("read-only", resume["execution"]["mode"])
        self.assertEqual([resume], [row for row in coverage if "继续上次升级验收" in row["goal"]])
        contract_path = agents / "Skills" / resume["skill"] / "references/contract.json"
        contract = json.loads(contract_path.read_text())
        profile = next(item for item in contract["taskProfiles"] if item["id"] == resume["profile"])
        self.assertEqual(["read"], profile["effects"])
        self.assertEqual("compile", profile["minimumEvidence"])
        self.assertEqual(["artifact"], profile["additionalEvidence"])
        entries = [adapter["entry"] for adapter in resume["execution"]["adapters"]]
        for expected in (" inspect", " doctor ", "original external UPM submission receipt", "tools/list"):
            self.assertTrue(any(expected in entry for entry in entries), expected)
        for forbidden in (" begin ", " submitted ", "--task-start", "--defer-reminder", "Setup AI Toolchain"):
            self.assertFalse(any(forbidden in entry for entry in entries), forbidden)


if __name__ == "__main__":
    unittest.main()
