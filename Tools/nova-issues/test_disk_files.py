"""在临时数据目录验证维护台的文件范围、磁盘统计与互斥。"""

from contextlib import closing
from datetime import datetime, timedelta
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from database import Conflict, Database
from maintenance import DatabaseMaintenance, DiskCleanupBusy, allocated_bytes, backup, maintenance_lock


class DiskFilesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.directory = self.root / "maintenance-backups"
        self.directory.mkdir()
        self.database = SimpleNamespace(path=self.root / "service.sqlite3", reset_history=Mock(return_value=None))
        with closing(sqlite3.connect(self.database.path)) as db:
            db.execute("CREATE TABLE reports(id INTEGER PRIMARY KEY)")
        self.maintenance = DatabaseMaintenance(self.database)

    def test_routine_retains_latest_readable_backup_and_only_unlinks_its_own_files(self):
        old = self.directory / "nova-issues-2026-01-01.sqlite3"
        keep = self.directory / "nova-issues-2026-01-02.sqlite3"
        corrupt = self.directory / "nova-issues-2026-01-03.sqlite3"
        backup(self.database.path, old)
        backup(self.database.path, keep)
        corrupt.write_bytes(b"corrupt" * 1024)
        (self.directory / (".backup-" + "a" * 32 + ".tmp")).write_bytes(b"a" * 8192)
        (self.directory / (old.name + "-shm")).write_bytes(b"b" * 4096)
        manual = self.directory / "manual.sqlite3"
        manual.write_bytes(b"manual backup")
        linked = self.directory / "nova-issues-2026-01-04.sqlite3"
        os.link(manual, linked)
        with patch("maintenance.check_backup", side_effect=AssertionError("预览不应打开备份")):
            before = self.maintenance.disk_status()
        self.assertEqual(before["backup_count"], 3)
        self.assertEqual(before["routine_reclaimable_bytes"], before["backup_bytes"] - allocated_bytes(corrupt.stat()))
        result = self.maintenance.clean_disk("routine")
        self.assertTrue(result["complete"])
        self.assertEqual({entry.name for entry in self.directory.iterdir()}, {keep.name, manual.name, linked.name})
        self.assertEqual(result["reclaimed_bytes"], before["backup_bytes"] - allocated_bytes(keep.stat()))
        self.assertEqual(result["after"]["routine_reclaimable_bytes"], 0)
        self.assertEqual(self.maintenance.clean_disk("routine")["reclaimed_bytes"], 0)
        self.database.reset_history.assert_not_called()

    def test_preserves_all_bad_candidates_and_skips_external_directory(self):
        (self.directory / "nova-issues-2026-01-01.sqlite3").touch()
        single = self.maintenance.clean_disk("routine")
        self.assertFalse(single["complete"])
        self.assertTrue(any("未通过 SQLite" in note for note in single["notes"]))
        self.assertEqual(single["after"]["backup_count"], 1)
        (self.directory / "nova-issues-2026-01-02.sqlite3").touch()
        result = self.maintenance.clean_disk("routine")
        self.assertFalse(result["complete"])
        self.assertEqual(result["after"]["backup_count"], 2)
        external = self.root / "elsewhere"
        self.directory.rename(external)
        try:
            self.directory.symlink_to(external, target_is_directory=True)
        except OSError:
            self.skipTest("系统不允许创建目录链接")
        result = self.maintenance.clean_disk("all")
        self.assertFalse(result["complete"])
        self.assertEqual(len(list(external.iterdir())), 2)

    def test_does_not_repeat_a_large_daily_backup_verification_when_file_is_unchanged(self):
        service = DatabaseMaintenance(Database(self.root / "actual.sqlite3"))
        today = datetime.now()
        service.daily_backup(today - timedelta(days=1), None)
        service.daily_backup(today, None)
        with patch("maintenance.check_backup", side_effect=AssertionError("刚核验过的备份不应再次全库检查")):
            result = service.clean_disk("routine")
        self.assertTrue(result["complete"])
        self.assertEqual(result["after"]["backup_count"], 1)

    def test_full_clears_disposable_files_first_and_reports_partial_failure(self):
        dated = self.directory / "nova-issues-2026-03-03.sqlite3"
        backup(self.database.path, dated)
        manual = self.root / "operator-backup.sqlite3"
        manual.write_bytes(b"manual backup")

        def disk_full():
            self.assertFalse(dated.exists())
            raise sqlite3.OperationalError("database or disk is full")

        self.database.reset_history.side_effect = disk_full
        result = self.maintenance.clean_disk("all")
        self.assertFalse(result["complete"])
        self.assertGreater(result["reclaimed_bytes"], 0)
        self.assertTrue(any("disk is full" in note for note in result["notes"]))
        self.database.reset_history.side_effect = Conflict("有查询正在占用数据库。")
        conflict = self.maintenance.clean_disk("all")
        self.assertFalse(conflict["complete"])
        self.assertTrue(any("查询正在占用" in note for note in conflict["notes"]))
        self.database.reset_history.side_effect = None
        self.database.reset_history.return_value = "历史已清空，还需收回数据库日志空间。"
        self.assertFalse(self.maintenance.clean_disk("all")["complete"])
        self.database.reset_history.return_value = None
        self.assertTrue(self.maintenance.clean_disk("all")["complete"])
        self.assertEqual(manual.read_bytes(), b"manual backup")

    def test_post_cleanup_stat_failure_returns_unknown_bytes_and_keeps_receipt(self):
        backup(self.database.path, self.directory / "nova-issues-2026-03-03.sqlite3")
        before = self.maintenance.disk_status()
        with patch.object(self.maintenance, "disk_status", side_effect=[before, PermissionError("访问受限")]):
            result = self.maintenance.clean_disk("all")
        self.assertFalse(result["complete"])
        self.assertIsNone(result["reclaimed_bytes"])
        self.assertIsNone(result["after"]["volume_free_bytes"])
        self.assertTrue(any("已清空项目历史" in note for note in result["notes"]))
        self.assertTrue(any("访问受限" in note for note in result["notes"]))
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_another_process_cannot_clean_or_back_up_during_daily_work(self):
        script = """
import sys
from pathlib import Path
from maintenance import maintenance_lock
with maintenance_lock(Path(sys.argv[1])):
    print("locked", flush=True)
    sys.stdin.read(1)
"""
        with subprocess.Popen([sys.executable, "-B", "-c", script, str(self.root)], cwd=Path(__file__).parent,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as worker:
            try:
                self.assertEqual(worker.stdout.readline().strip(), "locked")
                with self.assertRaises(DiskCleanupBusy):
                    self.maintenance.clean_disk("all")
                self.assertFalse(self.maintenance.run_due())
                with self.assertRaises(DiskCleanupBusy):
                    backup(self.database.path, self.root / "copy.sqlite3")
                self.database.reset_history.assert_not_called()
            finally:
                worker.kill()
                worker.wait(timeout=5)
        with maintenance_lock(self.root):
            pass
        self.assertTrue(self.maintenance.clean_disk("routine")["complete"])

    @unittest.skipUnless(sys.platform == "darwin", "仅 macOS 的 launchd 具有固定日志文件")
    def test_uses_only_the_current_process_matching_launchd_log_descriptors(self):
        logs = self.root / "Library/Logs/nova-services"
        logs.mkdir(parents=True)
        stdout = logs / "com.solotopia.nova-issues-server.out.log"
        other_stderr = self.root / "other.log"
        service_stderr = logs / "com.solotopia.nova-issues-server.err.log"
        for path in (stdout, other_stderr, service_stderr):
            path.write_bytes(b"L" * 8192)
        script = """
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch
from maintenance import DatabaseMaintenance
root = Path(sys.argv[1])
service = DatabaseMaintenance(SimpleNamespace(path=root / "service.sqlite3"))
with patch("pwd.getpwuid", return_value=SimpleNamespace(pw_dir=str(root))):
    result = service.clean_disk("routine")
    assert result["complete"] and result["before"]["log_bytes"] > 0 and result["after"]["log_bytes"] == 0
    print("ok", flush=True)
"""
        with stdout.open("ab") as out, other_stderr.open("ab") as err:
            subprocess.run([sys.executable, "-B", "-c", script, str(self.root)], cwd=Path(__file__).parent,
                           stdout=out, stderr=err, check=True)
        self.assertEqual(stdout.read_bytes(), b"ok\n")
        self.assertEqual(other_stderr.read_bytes(), b"L" * 8192)
        self.assertEqual(service_stderr.read_bytes(), b"L" * 8192)
