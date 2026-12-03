"""Keep recent feedback online and maintain verified backups in the service process."""

from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
import errno
import gzip
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import sys
from threading import Event, Thread
import time
from traceback import walk_tb
from uuid import uuid4

from database import (
    ARCHIVE_REPORT_DAYS, CURRENT_USAGE_SELECT, Conflict, DEVELOPMENT_ENTRIES, MODULE_DEVELOPMENT_CALL,
    RECENT_REPORT_DAYS, implementation_events_sql,
    USAGE_ENTRIES_SELECT, action_key_sql, encoded, now,
)


SECONDS_PER_DAY = 86400
CHECK_INTERVAL = 15 * 60
BATCH_SIZE = 256
RUN_TIMEOUT = 20 * 60
LEASE_SECONDS = 30 * 60
BACKUP_COUNT = 7
MAINTENANCE_HOUR = 3
BACKUP_NAME = re.compile(r"nova-issues-\d{4}-\d{2}-\d{2}\.sqlite3\Z")
BACKUP_SIDECAR = re.compile(r"(nova-issues-\d{4}-\d{2}-\d{2}\.sqlite3)-(wal|shm|journal)\Z")
TEMP_BACKUP_NAME = re.compile(r"\.backup-[0-9a-f]{32}\.tmp(?:-wal|-shm|-journal)?\Z")


class DiskCleanupBusy(BlockingIOError):
    """自动维护、备份或清理正在使用同一数据目录。"""


def service_log(message, stream):
    """返回服务文件是否写入成功。macOS 写失败时再尝试系统日志。"""
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    line = f"{stamp} pid={os.getpid()} {message}"
    try:
        print(line, file=stream, flush=True)
        return True
    except (OSError, ValueError) as error:
        if sys.platform == "darwin":
            try:
                import syslog
                syslog.syslog(syslog.LOG_ERR, f"nova-issues-server 日志写入失败（{error_code(error)}）：{line}")
            except (ImportError, OSError, ValueError):
                pass
        return False


@contextmanager
def maintenance_step(name):
    """保留最先出错的步骤，让原异常继续参与重试和事务回滚。"""
    try:
        yield
    except Exception as error:
        if not hasattr(error, "maintenance_step"):
            error.maintenance_step = name
        raise


def error_code(error):
    if isinstance(error, sqlite3.Error):
        # Python 3.10 没有 sqlite_errorname，只能识别 SQLite 返回的通用错误。
        legacy = {"disk I/O error": "SQLITE_IOERR", "database or disk is full": "SQLITE_FULL",
                  "database is locked": "SQLITE_BUSY", "interrupted": "SQLITE_INTERRUPT"}
        return getattr(error, "sqlite_errorname", None) or legacy.get(str(error), type(error).__name__)
    return errno.errorcode.get(getattr(error, "errno", None), type(error).__name__)


def error_location(error):
    """只记录调用位置，避免把栈帧里的业务数据或凭据写入日志。"""
    if error.__traceback__ is None:
        return "未取得调用位置"
    frames = [f"{Path(frame.f_code.co_filename).name}:{line}({frame.f_code.co_name})"
              for frame, line in walk_tb(error.__traceback__)]
    return " → ".join(frames[-6:])


def database_file_status(path):
    """只读取文件信息，数据库打不开时也能记录现场。"""
    try:
        free = shutil.disk_usage(path.parent).free
        message = f"数据盘可用 {free} 字节。"
    except OSError as error:
        free = None
        message = f"数据盘可用空间读取失败（{error_code(error)}）。"
    for name, file in (("主库", path), ("WAL", Path(str(path) + "-wal"))):
        try:
            message += f"{name} {file.stat().st_size} 字节。"
        except FileNotFoundError:
            message += f"{name}文件不存在。"
        except OSError as error:
            message += f"{name}大小读取失败（{error_code(error)}）。"
    return message, free


@contextmanager
def maintenance_lock(directory):
    """使用系统锁，进程崩溃或重启后无需写库或清理过期锁。"""
    if os.name == "nt":
        import msvcrt
        descriptor = os.open(directory / ".nova-issues-maintenance.lock", os.O_RDWR | os.O_CREAT, 0o600)
    else:
        import fcntl
        descriptor = os.open(directory, os.O_RDONLY)
    try:
        try:
            if os.name == "nt":
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (PermissionError, BlockingIOError) as error:
            raise DiskCleanupBusy("此数据目录正在备份或维护，请稍后重试。") from error
        yield
    finally:
        os.close(descriptor)


def regular_stat(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return info if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 else None


def allocated_bytes(info):
    if info is None:
        return 0
    return info.st_blocks * 512 if hasattr(info, "st_blocks") else info.st_size


def backup_files(directory):
    """仅收录自动维护命名的普通文件，排除手工备份及链接。"""
    dated, temporary, sidecars = {}, {}, {}
    try:
        mode = directory.lstat().st_mode
    except FileNotFoundError:
        return dated, temporary, sidecars
    if not stat.S_ISDIR(mode):
        return dated, temporary, sidecars
    for path in directory.iterdir():
        if BACKUP_NAME.fullmatch(path.name):
            entries = dated
        elif TEMP_BACKUP_NAME.fullmatch(path.name):
            entries = temporary
        elif (match := BACKUP_SIDECAR.fullmatch(path.name)):
            main = directory / match[1]
            if os.path.lexists(main) and regular_stat(main) is None:
                continue
            entries = sidecars
        else:
            continue
        info = regular_stat(path)
        if info is not None:
            entries[path] = info
    return dated, temporary, sidecars


def service_logs():
    """launchd 固定文件必须仍由本进程的相应标准输出描述符持有。"""
    if sys.platform != "darwin":
        return {}
    import pwd
    directory = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library/Logs/nova-services"
    if directory.is_symlink():
        return {}
    logs = {}
    for fd, suffix in ((1, "out"), (2, "err")):
        info = regular_stat(directory / f"com.solotopia.nova-issues-server.{suffix}.log")
        if info is None:
            continue
        try:
            current = os.fstat(fd)
        except OSError:
            continue
        if os.path.samestat(current, info):
            logs[fd] = info
    return logs


ARCHIVE_CANDIDATES = f"""
WITH first_reports AS (
    SELECT (SELECT MIN(rowid) FROM current_reports WHERE project_id=a.project_id) AS rowid
    FROM (SELECT DISTINCT project_id FROM automatic_workspaces) a
)
SELECT r.rowid FROM reports r
WHERE r.observed_at<:cutoff AND r.received_at<:cutoff
AND r.rowid NOT IN (SELECT rowid FROM first_reports WHERE rowid IS NOT NULL)
AND (
    r.kind IN ('usage','workflow','task')
    OR (r.kind='implementation' AND json_extract(r.payload,'$.stage')='editor-module')
    OR (
        (r.kind='hook_activity' OR (r.kind='implementation' AND json_extract(r.payload,'$.stage')='unity-mcp-connection'))
        AND r.rowid<>(
            SELECT latest.rowid FROM reports latest
            WHERE latest.project_id=r.project_id AND latest.workspace=r.workspace AND latest.kind=r.kind
            AND (r.kind='hook_activity' OR json_extract(latest.payload,'$.stage')='unity-mcp-connection')
            ORDER BY latest.observed_at DESC,latest.received_at DESC,latest.rowid DESC LIMIT 1
        )
    )
)
AND (
    r.kind!='usage' OR {action_key_sql('r')} IS NULL
    OR NOT EXISTS (
        SELECT 1 FROM reports peer
        WHERE peer.kind='usage' AND peer.project_id=r.project_id AND peer.workspace=r.workspace
        AND {action_key_sql('peer')}={action_key_sql('r')}
        AND (peer.observed_at>=:cutoff OR peer.received_at>=:cutoff OR peer.rowid IN (SELECT rowid FROM first_reports))
    )
)
ORDER BY r.received_at,r.rowid LIMIT :limit
"""


def archive_batch(database, stamp):
    """在同一事务压缩、保存历史汇总及回执，再移除在线明细。"""
    bindings = {"cutoff": stamp - RECENT_REPORT_DAYS * SECONDS_PER_DAY, "limit": BATCH_SIZE}
    with database.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TEMP TABLE archive_candidates(rowid INTEGER PRIMARY KEY)")
        db.execute(f"INSERT INTO archive_candidates {ARCHIVE_CANDIDATES}", bindings)
        if not db.execute("SELECT 1 FROM archive_candidates LIMIT 1").fetchone():
            return 0

        # 一次 Action 的两侧观察使用同一归档事务，即使落在两批的交界处。
        db.execute(f"""
            INSERT OR IGNORE INTO archive_candidates
            SELECT peer.rowid FROM archive_candidates c JOIN reports r ON r.rowid=c.rowid
            JOIN reports peer ON peer.project_id=r.project_id AND peer.workspace=r.workspace
              AND {action_key_sql('peer')}={action_key_sql('r')}
            WHERE r.kind='usage' AND peer.kind='usage'
            """)
        db.execute(f"""
            CREATE TEMP TABLE archive_usage AS
            WITH candidate_reports AS (
                SELECT r.* FROM archive_candidates c JOIN current_reports r ON r.rowid=c.rowid
            ), candidate_usage AS ({CURRENT_USAGE_SELECT.format(report_source="candidate_reports")}),
               entries AS ({USAGE_ENTRIES_SELECT.format(usage_source="candidate_usage")}),
               implementation AS ({implementation_events_sql("candidate_reports")})
            SELECT project_id,module,operation,source,entry,observed_at,outcome,NULL AS play_calls,workspace,operation_id FROM entries
            UNION ALL
            SELECT project_id,module,stage,source,'play',observed_at,outcome,play_calls,workspace,NULL
            FROM implementation WHERE play_session OR play_calls IS NOT NULL
            """)
        db.execute(f"""
            INSERT INTO archived_usage_history
            SELECT project_id,module,operation,source,entry,COUNT(*),
                   SUM(CASE WHEN entry IN {DEVELOPMENT_ENTRIES} THEN {MODULE_DEVELOPMENT_CALL} ELSE 0 END),SUM(play_calls)
            FROM archive_usage WHERE operation_id IS NULL GROUP BY project_id,module,operation,source,entry
            ON CONFLICT(project_id,module,operation,source,entry) DO UPDATE SET
                count=archived_usage_history.count+excluded.count,
                development_calls=archived_usage_history.development_calls+excluded.development_calls,
                play_calls=CASE WHEN archived_usage_history.play_calls IS NOT NULL OR excluded.play_calls IS NOT NULL
                                THEN COALESCE(archived_usage_history.play_calls,0)+COALESCE(excluded.play_calls,0) END
            """)
        db.execute("""
            INSERT INTO archived_module_history
            SELECT project_id,detail_module,MAX(observed_at),
                   MAX(CASE WHEN outcome='success' AND entry!='skill' THEN observed_at ELSE 0 END),
                   MAX(CASE WHEN entry='play' THEN observed_at ELSE 0 END)
            FROM (
                SELECT *, CASE WHEN operation IN ('nova.project.bundle.build-asset','nova.project.bundle.build-raw-file')
                               THEN 'asset' ELSE module END AS detail_module
                FROM archive_usage
            ) GROUP BY project_id,detail_module
            ON CONFLICT(project_id,module) DO UPDATE SET
                last_use=MAX(archived_module_history.last_use,excluded.last_use),
                last_success=MAX(archived_module_history.last_success,excluded.last_success),
                last_play=MAX(archived_module_history.last_play,excluded.last_play)
            """)
        db.execute("""
            INSERT INTO archived_action_drivers(project_id,workspace,operation_id,module,operation,source)
            SELECT project_id,workspace,operation_id,module,operation,source FROM archive_usage WHERE operation_id IS NOT NULL
            """)
        rows = list(map(dict, db.execute("""
            SELECT r.*,a.id AS activity_id FROM archive_candidates c JOIN reports r ON r.rowid=c.rowid
            LEFT JOIN activity_receipts a ON a.project_id=r.project_id AND a.report_id=r.id
            ORDER BY r.rowid
            """)))
        months = {}
        for row in rows:
            month = datetime.fromtimestamp(row["observed_at"], timezone.utc).strftime("%Y-%m")
            months.setdefault((row["project_id"], month), []).append(row)
        for (project, month), records in months.items():
            raw = encoded(records).encode("utf-8")
            blob = gzip.compress(raw, compresslevel=6, mtime=0)
            expires_at = max(max(item["observed_at"], item["received_at"]) for item in records)
            expires_at += ARCHIVE_REPORT_DAYS * SECONDS_PER_DAY
            archive_id = db.execute("""
                INSERT INTO report_archives(project_id,month,expires_at,payload) VALUES (?,?,?,?)
                """, (project, month, expires_at, blob)).lastrowid
            saved = db.execute("SELECT payload FROM report_archives WHERE id=?", (archive_id,)).fetchone()[0]
            if gzip.decompress(saved) != raw:
                raise ValueError("归档校验失败。")
            db.executemany("INSERT INTO archived_report_receipts VALUES (?,?,?,?,?)",
                           ((project, item["id"], archive_id, item["digest"], item["received_at"]) for item in records))
        db.execute("DELETE FROM reports WHERE rowid IN (SELECT rowid FROM archive_candidates)")
        return len(rows)


def check_backup(path):
    """验证完整的 SQLite 副本能读取。"""
    # 在线备份已关闭，副本应能独立读取；只读核验不在备份旁创建 WAL 文件。
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("SELECT 1 FROM reports LIMIT 0")
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("数据库备份校验失败。")


def backup(db_path, output, progress=None, *, maintenance_locked=False):
    """在线复制 SQLite，并检查完整副本后才将其作为有效备份。"""
    db_path, output = Path(db_path), Path(output)
    if not db_path.is_file():
        raise ValueError("找不到待备份的数据库。")
    with nullcontext() if maintenance_locked else maintenance_lock(db_path.parent):
        output.touch(mode=0o600, exist_ok=False)
        try:
            source_uri = db_path.resolve().as_uri() + "?mode=ro"
            with maintenance_step("复制数据库备份"), closing(sqlite3.connect(source_uri, uri=True)) as source:
                with closing(sqlite3.connect(output)) as destination:
                    source.backup(destination, pages=128, progress=progress, sleep=.05)
            with maintenance_step("校验新备份"):
                check_backup(output)
        except BaseException:
            output.unlink(missing_ok=True)
            raise


def backup_identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def clean_backup_files(directory, scope, notes, verified_backup):
    complete = True
    dated, temporary, sidecars = backup_files(directory)
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        complete = False
        notes.append("自动备份路径不是普通目录，已跳过此路径。")
    remove = dict(temporary)
    if scope == "all":
        remove.update(dated)
        verified_backup = None
    elif dated:
        for candidate in sorted(dated, reverse=True):
            identity = (candidate, backup_identity(dated[candidate]))
            try:
                if identity != verified_backup:
                    check_backup(candidate)
            except (ValueError, sqlite3.Error, OSError):
                continue
            notes.append(f"已保留通过校验的备份 {candidate.name}。")
            verified_backup = identity
            remove.update((path, info) for path, info in dated.items() if path != candidate)
            break
        else:
            notes.append("现有备份均未通过 SQLite 读取校验，已保留这些文件供恢复检查。")
            complete = False
    kept = dated.keys() - set(remove)
    for path, info in sidecars.items():
        if directory / BACKUP_SIDECAR.fullmatch(path.name)[1] not in kept:
            remove[path] = info
    deleted = 0
    fd = None
    try:
        if remove and os.unlink in os.supports_dir_fd:
            fd = os.open(directory, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
        for path, expected in remove.items():
            try:
                current = os.lstat(path.name, dir_fd=fd) if fd is not None else path.lstat()
                if current.st_nlink != 1 or not os.path.samestat(expected, current):
                    raise OSError("文件已被替换，请重新预览")
                if fd is not None:
                    os.unlink(path.name, dir_fd=fd)
                else:
                    path.unlink()
                deleted += 1
            except FileNotFoundError:
                continue
            except OSError as error:
                complete = False
                notes.append(f"未能删除 {path.name}：{error.strerror or error}。")
    finally:
        if fd is not None:
            os.close(fd)
    notes.append(f"已清理 {deleted} 个自动备份和临时文件。")
    return complete, verified_backup


def clear_service_logs(notes):
    complete = True
    cleared = 0
    for fd, info in service_logs().items():
        if not info.st_size:
            continue
        try:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_END)
            cleared += 1
        except OSError as error:
            complete = False
            notes.append(f"未能清空服务日志：{error.strerror or error}。")
    if cleared:
        notes.append(f"已清空 {cleared} 个服务日志文件。")
    return complete


class DatabaseMaintenance:
    """由服务调度每日维护，异常或重启后按 SQLite 中的进度重试。"""

    def __init__(self, database):
        self.database = database
        self.stop = Event()
        self.thread = None
        self.verified_backup = None
        self.last_error = None

    def start(self):
        self.thread = Thread(target=self.run, name="nova-issues-maintenance", daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join()

    def status(self):
        result = {"active": self.thread is not None and self.thread.is_alive(), "last_error": self.last_error,
                  "recent_days": RECENT_REPORT_DAYS, "archive_days": ARCHIVE_REPORT_DAYS}
        try:
            with self.database.connect() as db:
                row = db.execute("SELECT last_success,failures FROM database_maintenance WHERE id=1").fetchone()
            result.update(row)
        except (sqlite3.Error, OSError) as error:
            result.update(last_success=None, failures=None, status_read_error=error_code(error))
        return result

    def disk_status(self):
        """按文件占用统计，不打开数据库，不在查看页面时校验或写入备份。"""
        path = self.database.path
        disk = shutil.disk_usage(path.parent)
        dated, temporary, sidecars = backup_files(path.parent / "maintenance-backups")
        backups = sum(allocated_bytes(info) for group in (dated, temporary, sidecars) for info in group.values())
        newest = 0
        if dated:
            latest = max(dated)
            newest = allocated_bytes(dated[latest])
            newest += sum(allocated_bytes(info) for item, info in sidecars.items()
                          if item.name.startswith(latest.name + "-"))
        logs = sum(allocated_bytes(info) for info in service_logs().values())
        return {
            "volume_total_bytes": disk.total, "volume_free_bytes": disk.free,
            "database_bytes": allocated_bytes(regular_stat(path)),
            "wal_bytes": sum(allocated_bytes(regular_stat(Path(str(path) + suffix)))
                             for suffix in ("-wal", "-shm", "-journal")),
            "backup_bytes": backups, "backup_count": len(dated), "log_bytes": logs,
            "routine_reclaimable_bytes": backups - newest + logs,
        }

    def clean_disk(self, scope):
        """先释放备份和日志空间，再执行选定的历史清空，返回实际文件变化。"""
        if scope not in ("routine", "all"):
            raise ValueError("请选择日常清理或清空全部历史。")
        with maintenance_lock(self.database.path.parent):
            before = self.disk_status()
            notes = []
            complete = True
            try:
                complete, self.verified_backup = clean_backup_files(
                    self.database.path.parent / "maintenance-backups", scope, notes, self.verified_backup)
            except OSError as error:
                complete = False
                notes.append(f"未能完成自动备份清理：{error}")
            try:
                if not clear_service_logs(notes):
                    complete = False
            except OSError as error:
                complete = False
                notes.append(f"未能读取服务日志：{error}")
            if scope == "all":
                try:
                    if regular_stat(self.database.path) is None:
                        raise ValueError("服务数据库文件已缺失或使用了文件链接，请检查数据目录。")
                    warning = self.database.reset_history()
                    if warning:
                        complete = False
                    notes.append(warning or "已清空项目历史。")
                except (Conflict, OSError, ValueError, RuntimeError, sqlite3.Error) as error:
                    complete = False
                    notes.append(f"清空项目历史未完成：{error}")
            try:
                after = self.disk_status()
                fields = ("database_bytes", "wal_bytes", "backup_bytes", "log_bytes")
                reclaimed = max(0, sum(before[key] - after[key] for key in fields))
            except OSError as error:
                after = dict.fromkeys(before)
                reclaimed = None
                complete = False
                notes.append(f"未能读取清理后的磁盘占用，实际释放量未知：{error}")
            return {"before": before, "after": after, "reclaimed_bytes": reclaimed,
                    "complete": complete, "notes": notes}

    def run(self):
        failures = 0
        missed_error = ""
        while not self.stop.is_set():
            started = time.monotonic()
            try:
                completed = self.run_due()
            except Exception as error:
                if not self.stop.is_set():
                    failures += 1
                    missed = self.record_failure(error)
                    if missed and not missed_error:
                        missed_error = missed
                else:
                    service_log(f"服务停止时中断数据库维护，步骤「{getattr(error, 'maintenance_step', '执行维护')}」。", sys.stdout)
            else:
                if completed:
                    message = f"数据库维护完成，耗时 {time.monotonic() - started:.1f} 秒。"
                    if failures:
                        self.last_error = {**self.last_error, "recovered_at": now()}
                        message += f"此前连续失败 {failures} 次，本次重试已恢复。"
                    if missed_error:
                        message += f"补记曾未能写入错误日志的故障：{missed_error}"
                    service_log(message, sys.stdout)
                    failures, missed_error = 0, ""
            self.stop.wait(CHECK_INTERVAL)

    def record_failure(self, error):
        stage = getattr(error, "maintenance_step", "启动维护任务")
        status_error = None
        if stage == "保存维护结果" and error.__context__ is not None:
            status_error = error
            error = status_error.__context__
            stage = getattr(error, "maintenance_step", "执行维护任务")
        details = {"at": now(), "stage": stage, "code": error_code(error)}
        message = f"数据库维护失败，步骤「{stage}」，{details['code']}：{error}。"
        if status_error is not None:
            details["status_write_error"] = error_code(status_error)
            message += f"保存维护结果也失败：{details['status_write_error']}，{status_error}。"
        # 即使 SQLite 和 stderr 同时不可写，健康检查仍可读取本进程观察到的错误。
        storage, free = database_file_status(self.database.path)
        if free is not None:
            details["data_volume_full"] = free == 0
        message += f"{storage} 出错位置 {error_location(error)}。"
        details["error_log_written"] = service_log(message + "稍后重试。", sys.stderr)
        self.last_error = details
        if not details["error_log_written"]:
            stamp = datetime.fromtimestamp(details["at"]).astimezone().isoformat(timespec="seconds")
            return f"{stamp} {message}"

    def run_due(self):
        try:
            with maintenance_step("取得维护锁"), maintenance_lock(self.database.path.parent):
                return self._run_due()
        except DiskCleanupBusy:
            return False

    def _run_due(self):
        stamp = now()
        local_time = datetime.fromtimestamp(stamp)
        cycle = local_time.replace(hour=MAINTENANCE_HOUR, minute=0, second=0, microsecond=0)
        if cycle > local_time:
            cycle -= timedelta(days=1)

        lease = stamp + LEASE_SECONDS
        with maintenance_step("登记本轮维护"), self.database.connect() as db:
            claimed = db.execute("""
                UPDATE database_maintenance SET lease_until=? WHERE id=1 AND lease_until<=? AND last_success<?
                """, (lease, stamp, int(cycle.timestamp()))).rowcount
        if not claimed:
            return False
        service_log(f"开始数据库维护，计划日期 {cycle:%Y-%m-%d}。", sys.stdout)

        deadline = time.monotonic() + RUN_TIMEOUT

        def check_progress(*_):
            if self.stop.is_set() or time.monotonic() >= deadline:
                raise InterruptedError("本轮维护已让出，下次继续。")

        succeeded = False
        try:
            with maintenance_step("准备每日备份"):
                self._daily_backup(cycle, check_progress)
            while True:
                with maintenance_step("归档到期明细"):
                    check_progress()
                    if not archive_batch(self.database, stamp):
                        break
                self.stop.wait(.02)
            while True:
                with maintenance_step("清除过期归档"), self.database.connect() as db:
                    check_progress()
                    deleted = db.execute("""
                        DELETE FROM report_archives WHERE id IN (
                            SELECT id FROM report_archives WHERE expires_at<=? ORDER BY expires_at LIMIT ?
                        )
                        """, (stamp, BATCH_SIZE)).rowcount
                if deleted < BATCH_SIZE:
                    break
                self.stop.wait(.02)
            with maintenance_step("回收数据库空间"):
                self.reclaim_space()
            succeeded = True
            return True
        finally:
            with maintenance_step("保存维护结果"), self.database.connect() as db:
                if succeeded:
                    db.execute("""
                        UPDATE database_maintenance SET lease_until=0,last_success=?,failures=0 WHERE id=1 AND lease_until=?
                        """, (now(), lease))
                else:
                    db.execute("""
                        UPDATE database_maintenance SET lease_until=0,failures=failures+? WHERE id=1 AND lease_until=?
                        """, (int(not self.stop.is_set()), lease))

    def daily_backup(self, cycle, progress):
        with maintenance_lock(self.database.path.parent):
            self._daily_backup(cycle, progress)

    def _daily_backup(self, cycle, progress):
        directory = self.database.path.parent / "maintenance-backups"
        directory.mkdir(mode=0o700, exist_ok=True)
        if not stat.S_ISDIR(directory.lstat().st_mode):
            raise OSError("自动备份目录不是普通目录，无法安全维护。")
        dated, temporary, sidecars = backup_files(directory)
        for item in temporary:
            item.unlink()
        target = directory / f"nova-issues-{cycle:%Y-%m-%d}.sqlite3"
        if os.path.lexists(target) and target not in dated:
            raise OSError("自动备份名称已被其他类型的文件占用。")
        valid = False
        if target in dated:
            try:
                check_backup(target)
                valid = True
            except (OSError, ValueError, sqlite3.Error) as error:
                service_log(f"已有每日备份 {target.name} 校验失败，将重新制作。{error_code(error)}：{error}", sys.stderr)
        if not valid:
            with self.database.connect() as db:
                size = db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
            free = shutil.disk_usage(directory).free
            if free < size:
                raise OSError(errno.ENOSPC, f"新备份预计需要 {size} 字节，备份盘可用 {free} 字节")
            temporary = directory / f".backup-{uuid4().hex}.tmp"
            try:
                backup(self.database.path, temporary, progress, maintenance_locked=True)
                with maintenance_step("保存已校验的备份"):
                    temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        self.verified_backup = (target, backup_identity(target.stat()))
        backups = sorted({*dated, target}, reverse=True)
        for old in backups[BACKUP_COUNT:]:
            old.unlink()
            for path in sidecars:
                if path.name.startswith(old.name + "-"):
                    path.unlink(missing_ok=True)

    def reclaim_space(self):
        """保留 SQLite 的在线写入能力，低峰再尝试回收足够大的空闲空间。"""
        with self.database.connect() as db:
            db.execute("PRAGMA busy_timeout=200")
            with maintenance_step("将 WAL 写回主库"):
                db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
            page_size = db.execute("PRAGMA page_size").fetchone()[0]
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            free_pages = db.execute("PRAGMA freelist_count").fetchone()[0]
            if (MAINTENANCE_HOUR <= datetime.now().hour < 5 and free_pages * page_size >= 16 * 1024 * 1024
                    and free_pages * 4 >= pages and shutil.disk_usage(self.database.path.parent).free >= 2 * pages * page_size):
                deadline = time.monotonic() + 2
                db.set_progress_handler(lambda: int(self.stop.is_set() or time.monotonic() >= deadline), 1000)
                try:
                    with maintenance_step("压缩数据库主文件"):
                        db.execute("VACUUM")
                    with maintenance_step("压缩后截短 WAL"):
                        db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                except sqlite3.OperationalError as error:
                    if error_code(error) not in ("SQLITE_BUSY", "SQLITE_INTERRUPT"):
                        raise
                finally:
                    db.set_progress_handler(None, 0)
