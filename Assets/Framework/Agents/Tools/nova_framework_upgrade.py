#!/usr/bin/env python3
"""保留包外宿主的 Framework 升级回执，供后续会话只读核对。"""

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import urlsplit
import uuid

from nova_skills import _is_link_or_junction

PACKAGE = "com.solotopia.nova.framework"
STORE = Path("Library/Nova/AgentActions/FrameworkUpgrade/receipts.sqlite3")
NUMBER = r"(?:0|[1-9][0-9]*)"
IDENTIFIER = r"[0-9A-Za-z-]+"
VERSION = re.compile(rf"({NUMBER})\.({NUMBER})\.({NUMBER})(?:-({IDENTIFIER}(?:\.{IDENTIFIER})*))?(?:\+{IDENTIFIER}(?:\.{IDENTIFIER})*)?")


def version_key(value):
    match = VERSION.fullmatch(value) if isinstance(value, str) and len(value) <= 128 else None
    if not match:
        raise ValueError("需要精确的 SemVer 版本")
    prerelease = match[4].split(".") if match[4] else []
    if any(part.isdigit() and part.startswith("0") and len(part) > 1 for part in prerelease):
        raise ValueError("预发布版本无效")
    parts = tuple((0, int(part)) if part.isdigit() else (1, part) for part in prerelease)
    return int(match[1]), int(match[2]), int(match[3]), not prerelease, parts


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def registry(url):
    parts = urlsplit(url) if isinstance(url, str) else None
    if (not parts or parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username is not None or parts.password is not None or parts.query or parts.fragment):
        raise ValueError("无法确定无凭据的 registry 身份")
    return url.rstrip("/")


def package_state(root):
    """核对当前 direct 锁与最具体的 scope，只返回来源摘要。"""
    def read(name):
        with (root / "Packages" / name).open(encoding="utf-8") as stream:
            return json.load(stream)

    manifest = read("manifest.json")
    direct = manifest["dependencies"].get(PACKAGE)
    entry = read("packages-lock.json")["dependencies"].get(PACKAGE)
    if not direct or not isinstance(entry, dict) or entry.get("depth") != 0 or entry.get("source") != "registry":
        raise ValueError("当前 Framework 缺少 direct registry 解析")
    actual = registry(entry.get("url"))
    scopes = [(len(scope), row.get("url")) for row in manifest.get("scopedRegistries", [])
              for scope in row["scopes"] if PACKAGE == scope or PACKAGE.startswith(scope + ".")]
    if scopes:
        longest = max(length for length, _ in scopes)
        routes = {registry(url) for length, url in scopes if length == longest}
        if routes != {actual}:
            raise ValueError("当前 scope 与锁定 registry 不一致")
    elif "registry" in manifest and registry(manifest["registry"]) != actual:
        raise ValueError("当前默认 registry 与锁定来源不一致")
    # 删除原 scope 后，旧 lock 仍可能保留相同 URL；其来源不能冒充当前配置。
    route = "configured" if scopes or "registry" in manifest else "implicit"
    return direct, entry["version"], digest(route + "\n" + actual)


def run(args):
    root = args.project_root.resolve(strict=True)
    path = root / STORE
    if any(_is_link_or_junction(root / parent) for parent in (STORE, *STORE.parents)) or any(
            _is_link_or_junction(path.with_name(path.name + suffix)) for suffix in ("-journal", "-shm", "-wal")):
        raise ValueError("本地回执路径包含链接")
    owner = digest(os.path.normcase(str(root)))
    if args.command == "begin":
        direct, previous, source = package_state(root)
        if direct != previous:
            raise ValueError("当前 manifest 和 packages-lock 尚未解析一致")
        if version_key(args.target) <= version_key(previous):
            return {"status": "not_applicable", "reason": "target_not_higher"}
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = "rwc"
    else:
        if not path.is_file():
            return {"status": "blocked", "reason": "no_saved_attempt"}
        mode = "ro" if args.command == "inspect" else "rw"

    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        if args.command == "begin":
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                attempt TEXT NOT NULL UNIQUE, owner TEXT NOT NULL, previous TEXT NOT NULL,
                target TEXT NOT NULL, registry TEXT NOT NULL, job TEXT UNIQUE, failed INTEGER NOT NULL DEFAULT 0)""")
            attempt = uuid.uuid4().hex
            db.execute("INSERT INTO attempts (attempt, owner, previous, target, registry) VALUES (?, ?, ?, ?, ?)",
                       (attempt, owner, previous, args.target, source))
            return {"status": "success", "phase": "prepared", "attempt": attempt}
        if args.attempt:
            row = db.execute("SELECT * FROM attempts WHERE attempt=?", (args.attempt,)).fetchone()
        else:
            row = db.execute("SELECT * FROM attempts ORDER BY rowid DESC LIMIT 1").fetchone()
        if row is None or row["owner"] != owner:
            return {"status": "blocked", "reason": "attempt_or_project_mismatch"}
        if args.command == "submitted":
            raw = sys.stdin.buffer.read(65537)
            if len(raw) > 65536:
                raise ValueError("宿主返回值超过回执范围")
            response = json.loads(raw)
            data = response.get("data") if isinstance(response, dict) and response.get("success") is True else None
            if (args.host_project.resolve(strict=True) != root or not isinstance(data, dict)
                    or data.get("operation") != "add" or data.get("package_") != PACKAGE + "@" + row["target"]
                    or not isinstance(data.get("job_id"), str) or not re.fullmatch("[0-9a-f]{32}", data["job_id"])
                    or (response.get("_mcp_status") != "pending" and data.get("status") not in ("running", "succeeded", "failed"))):
                raise ValueError("宿主回执与当前项目、原始 add 作业或冻结目标不匹配")
            updated = db.execute("""UPDATE attempts SET job=?, failed=MAX(failed, ?)
                                    WHERE attempt=? AND (job IS NULL OR job=?)""",
                                 (data["job_id"], data.get("status") == "failed", row["attempt"], data["job_id"]))
            if updated.rowcount != 1:
                raise ValueError("该次升级已绑定其他宿主作业")
            return {"status": "success", "phase": "submitted", "attempt": row["attempt"]}

        if args.target and args.target != row["target"]:
            return {"status": "blocked", "reason": "frozen_target_mismatch"}
        evidence = {key: row[key] for key in ("attempt", "previous", "target", "registry", "job")}
        if not row["job"]:
            return dict(evidence, status="blocked", reason="submission_unproven")
        if row["failed"]:
            return dict(evidence, status="partial", reason="host_job_failed")
        try:
            direct, locked, source = package_state(root)
        except (OSError, KeyError, TypeError, AttributeError, ValueError):
            return dict(evidence, status="partial", reason="package_state_unavailable")
        if row["registry"] != source:
            return dict(evidence, status="partial", reason="registry_changed")
        if direct != row["target"] or locked != row["target"]:
            return dict(evidence, status="partial", reason="target_not_resolved")
        return dict(evidence, status="success", phase="manifest_and_lock_verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("begin", help="记录已确认计划，尚未提交升级")
    begin.add_argument("--target", required=True)
    submitted = commands.add_parser("submitted", help="从标准输入记录同项目原始 manage_packages 返回值")
    submitted.add_argument("--attempt", required=True)
    submitted.add_argument("--host-project", required=True, type=Path)
    inspect = commands.add_parser("inspect", help="只读核对指定或最近一次计划与提交")
    inspect.add_argument("--attempt")
    inspect.add_argument("--target")
    args = parser.parse_args()
    try:
        result = run(args)
    except (OSError, KeyError, TypeError, AttributeError, ValueError, sqlite3.Error):
        result = {"status": "blocked", "reason": "invalid_project_receipt_or_store"}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] in ("success", "not_applicable") else 1


if __name__ == "__main__":
    sys.exit(main())
