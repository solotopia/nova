"""隔离验证清理时的磁盘回收、凭据保留和 SQLite 故障恢复。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from database import Conflict, Database, now


def snapshot(record_id):
    return {"kind": "snapshot", "workspace": "workspace", "observed_at": now(), "id": record_id, "data": {}}


class DiskDatabaseTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "nova-issues.sqlite3"
        self.store = Database(self.path)
        self.token = self.store.register("project", "游戏", "测试组")
        self.store.ingest("project", snapshot("old"), self.token)

    def test_reclaims_storage_and_keeps_credentials_sessions_and_sequence(self):
        session, csrf = self.store.start_session("operator", "account-version")
        issue = dict(snapshot("issue"), kind="issue", data={"code": "missing", "area": "tool",
                     "title": "旧问题", "source": "editor", "evidence": []})
        _, old_issue, _ = self.store.ingest("project", issue, self.token)
        self.store.ingest("automatic", snapshot("auto-old"), "bound", automatic_name="自动登记",
                          allow_registration=lambda: True)
        with self.store.connect() as db:
            db.execute("""INSERT INTO report_archives(project_id,month,expires_at,payload)
                          VALUES ('project','2026-12',1,zeroblob(5242880))""")
            db.execute("INSERT INTO archived_report_receipts VALUES ('project','archived',1,'digest',2)")
            db.execute("INSERT INTO archived_module_history VALUES ('project','sdk',3,2,1)")
            db.execute("INSERT INTO history(issue_id,actor,status,note,created_at) VALUES (?,'user','open','笔记',1)",
                       (old_issue,))
            db.execute("INSERT INTO sessions VALUES ('expired','former','csrf',1,NULL)")
            previous_receipt = db.execute("SELECT MAX(id) FROM activity_receipts").fetchone()[0]
        previous_size = self.path.stat().st_size
        self.store.usage_timeline_options(14)
        self.assertTrue(self.store._timeline_cache)
        self.assertIsNone(self.store.reset_history())
        self.assertLess(self.path.stat().st_size, previous_size - 5000000)
        self.assertFalse(self.store._timeline_cache)
        store = Database(self.path)
        self.assertTrue(store.authorize_project("project", self.token))
        self.assertEqual(store.session(session)["csrf"], csrf)
        with store.connect() as db:
            self.assertEqual(tuple(db.execute("SELECT name,team,last_seen FROM projects WHERE id='project'").fetchone()),
                             ("游戏", "测试组", None))
            for table in ("reports", "issues", "history", "report_archives", "archived_report_receipts",
                          "archived_module_history", "activity_receipts"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        with self.assertRaises(PermissionError):
            store.ingest("automatic", snapshot("bad"), "wrong", automatic_name="自动登记")
        self.assertTrue(store.ingest("automatic", snapshot("new"), "bound", automatic_name="自动登记")[0])
        _, new_issue, _ = store.ingest("project", dict(issue, id="new-issue"), self.token)
        self.assertGreater(new_issue, old_issue)
        with store.connect() as db:
            self.assertGreater(db.execute("SELECT MIN(id) FROM activity_receipts").fetchone()[0], previous_receipt)

    def test_busy_queries_leave_history_intact_and_later_writes_use_clean_database(self):
        with patch("database.DATABASE_WAIT_SECONDS", .05):
            with self.store.connect(), self.assertRaises(Conflict):
                self.store.reset_history()
            with closing(sqlite3.connect(self.path)) as external:
                external.execute("BEGIN")
                self.assertEqual(external.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 1)
                with self.assertRaises(Conflict):
                    self.store.reset_history()
        entered = Event()
        resume = Event()
        writer_started = Event()
        retain = self.store._retained_database

        def hold(live, compact):
            retain(live, compact)
            entered.set()
            self.assertTrue(resume.wait(3))

        def write():
            writer_started.set()
            return self.store.ingest("project", snapshot("new"), self.token)

        with patch.object(self.store, "_retained_database", hold), ThreadPoolExecutor(max_workers=2) as pool:
            reset = pool.submit(self.store.reset_history)
            self.assertTrue(entered.wait(3))
            writer = pool.submit(write)
            self.assertTrue(writer_started.wait(3))
            with self.assertRaises(Conflict):
                self.store.reset_history()
            resume.set()
            self.assertIsNone(reset.result(timeout=3))
            self.assertTrue(writer.result(timeout=3)[0])
        with self.store.connect() as db:
            self.assertEqual([row[0] for row in db.execute("SELECT id FROM reports")], ["new"])

    def _child(self, script, *args):
        return subprocess.run([sys.executable, "-B", "-c", script, str(self.path), *args],
                              cwd=Path(__file__).parent, capture_output=True, text=True, timeout=10)

    @unittest.skipUnless(os.name == "posix", "需要 POSIX 文件大小限制")
    def test_insufficient_wal_space_rolls_back_and_allows_retry(self):
        with self.store.connect() as db:
            db.execute("""INSERT INTO report_archives(project_id,month,expires_at,payload)
                          VALUES ('project','2026-12',1,zeroblob(5242880))""")
        limited_reset = """
import resource, signal, sys
from database import Conflict, Database
store = Database(sys.argv[1])
limit = int(sys.argv[2])
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
try:
    if store.reset_history():
        sys.exit(18)
except Conflict as error:
    print(error)
    sys.exit(17)
"""
        failure = self._child(limited_reset, "12000")
        self.assertEqual(failure.returncode, 17, failure.stderr)
        self.assertIn("空间", failure.stdout)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT id FROM reports").fetchone()[0], "old")
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        retry = self._child(limited_reset, str(512 * 1024))
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertLess(self.path.stat().st_size, 512 * 1024)

    def test_process_exit_before_or_after_sqlite_commit_recovers_whole_state(self):
        for stage, expected in (("before", 1), ("after", 0)):
            with self.subTest(stage=stage):
                crash = self._child("""
import os, sqlite3, sys
from unittest.mock import patch
from database import Database
store = Database(sys.argv[1])
original = sqlite3.connect
class Interrupt(sqlite3.Connection):
    def backup(self, destination):
        def stop(status, remaining, total):
            stage = "after" if remaining == 0 else "before"
            if stage == sys.argv[2]:
                os._exit(27)
        super().backup(destination, pages=1, progress=stop)
def connect(path, **options):
    if path == ":memory:":
        options["factory"] = Interrupt
    return original(path, **options)
with patch("database.sqlite3.connect", connect):
    store.reset_history()
""", stage)
                self.assertEqual(crash.returncode, 27, crash.stderr)
                with Database(self.path).connect() as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], expected)
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertTrue(self.store.authorize_project("project", self.token))
