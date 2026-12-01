#!/usr/bin/env python3
"""Start the standalone nova-issues-server and manage its local data."""

import argparse
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from getpass import getpass
import hashlib
import hmac
from http import cookies
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import ip_address, ip_network
import json
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

from database import (
    ACTIVITY_SECTIONS, DEVELOPMENT_ENTRIES, MODULE_ALIASES, RECENT_REPORT_DAYS, TIMELINE_FIELDS, WORKFLOW_GAPS,
    Conflict, Database, EnrollmentLimit,
)
from maintenance import DatabaseMaintenance, backup
from protocol import (
    INSPECTOR_EXPORTS, InvalidInput, MAINTAINER_ISSUE_STATES, UUID, enum, int_range, key, label, obj, records, retired_feedback, validate_event,
)
from registries import RegistryVersions


ROOT = Path(__file__).resolve().parent
ACCOUNTS = ("taoye", "yingzheng")
COOKIE = "nova_issues_session"
SESSION_COOKIE_MAX_AGE = 400 * 24 * 60 * 60
TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}\Z")
GITLAB_SSH_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?\Z")
MAX_BODY = 256 * 1024
MAX_ACTIVITY_ID = 9007199254740991
AUTO_REPORT_NETWORKS = tuple(map(ip_network, ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/nova-mark.png": ("nova-mark.png", "image/png"),
}
USAGE_DESCRIPTIONS = ROOT / "usage-descriptions.json"
UNITY_USAGE_DESCRIPTIONS = ROOT / "unity-usage-descriptions.json"
USAGE_MODULES = ROOT / "usage-modules.json"
USAGE_SOURCES = ("codex", "editor", "legacy")
USAGE_ENTRY_TYPES = (*DEVELOPMENT_ENTRIES, "editor-tool", "play")
IMPLEMENTATION_USAGE_DESCRIPTIONS = {
    "config-export": "导出 Config 运行配置并记录执行结果。",
    "pipify-batch": "运行整个 Pipify Batch 并记录执行结果。",
    "plugpals-query": "在 PlugPals 查询包仓库并记录查询结果。",
    "bundle-build": "在 Unity Editor 构建标准资源包或原生文件包并记录结果。",
    "config-load": "在 Unity Editor Play 中读取 Config 运行配置并记录结果。",
    "editor-module": "记录 Unity Editor Play 中一次成功的模块调用。",
}
NOVA_CLI_MODULES = {
    "nova_table_source": "table", "nova_tracks_source": "tracks", "nova_excel_template": "excel",
    "nova_capabilities": "toolchain", "nova_skills": "toolchain",
}


def load_web_assets():
    """一次性读取当前服务提供的 Web 文件。"""
    return {route: ((ROOT / "web" / filename).read_bytes(), content_type)
            for route, (filename, content_type) in ASSETS.items()}


def source_gitlab_ssh_host():
    """使用内部 Nova 源码仓库的远端作为部署默认值。"""
    checkout = ROOT.parents[1]
    if not (checkout / ".git").exists() or not (checkout / ".nova" / "NOVA.md").is_file():
        return ""
    try:
        origin = subprocess.check_output(["git", "--no-optional-locks", "remote", "get-url", "origin"],
                                         cwd=checkout, stderr=subprocess.DEVNULL, timeout=2).decode("utf-8").strip()
        scp = re.fullmatch(r"git@([A-Za-z0-9.-]+):\S+", origin)
        if scp:
            host = scp[1]
        else:
            url = urlsplit(origin)
            host = url.hostname if url.scheme in ("https", "http", "ssh") else None
        return host if host and GITLAB_SSH_HOST.fullmatch(host) else ""
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


def runtime_revision(assets=None, descriptions=None, modules=None):
    """用服务端源码和实际加载的 Web 内容生成可核对的版本标识。"""
    digest = hashlib.sha256()
    for name in ("serve.py", "database.py", "maintenance.py", "protocol.py", "registries.py"):
        digest.update(hashlib.sha256((ROOT / name).read_bytes()).digest())
    if assets is None:
        assets = load_web_assets()
    for content, _ in assets.values():
        digest.update(hashlib.sha256(content).digest())
    if descriptions is None:
        descriptions = load_usage_descriptions()
    if modules is None:
        modules = load_usage_modules()
    digest.update(hashlib.sha256(json.dumps([descriptions, modules], sort_keys=True).encode("utf-8")).digest())
    return digest.hexdigest()


def load_usage_descriptions():
    """读取随服务部署的 Nova 与 Unity CLI 说明。"""
    return json.loads(USAGE_DESCRIPTIONS.read_bytes()) | json.loads(UNITY_USAGE_DESCRIPTIONS.read_bytes())


def load_usage_modules():
    """读取随维护台部署的 Framework 模块导航。"""
    return json.loads(USAGE_MODULES.read_bytes())


def usage_description(row, descriptions):
    """按操作编号查找用途，自定义命令展示已知的调用入口。"""
    operation = row["operation"]
    if row["entry"] in ("editor-tool", "play"):
        return IMPLEMENTATION_USAGE_DESCRIPTIONS.get(operation, "")
    if operation in descriptions:
        return descriptions[operation]
    if row["entry"] == "inspector":
        module = row["module"]
        name = {"table": "Table", "localization": "本地化", "ui": "UI", "network": "网络",
                "sound": "声音", "vibrate": "振动"}.get(module)
        scope = operation.removeprefix(f"editor.{module}.export-")
        label = {"code": "代码", "data": "数据", "all": "代码和数据", "text": "本地化文本",
                 "font": "本地化字体", "hostkey-code": "域名表代码", "hostkey-data": "域名表数据",
                 "hostkey-all": "域名表代码和数据", "netcmd-code": "指令表代码", "netcmd-data": "指令表数据",
                 "netcmd-all": "指令表代码和数据", "proto-file": "单份协议的 C# 类型",
                 "proto-all": "已配置协议的 C# 类型", "emphasis-code": "强调振动代码",
                 "emphasis-data": "强调振动数据", "emphasis-all": "强调振动代码和数据",
                 "custom-code": "自定义振动代码", "custom-data": "自定义振动数据",
                 "custom-all": "自定义振动代码和数据"}.get(scope)
        if name and label:
            return f"在 Unity 的{name}检视面板手动导出{label}。"
    if row["entry"] == "unity-cli" and operation.startswith("unity."):
        command = " ".join(operation.removeprefix("unity.").rsplit(".", 1))
        return f"通过 Unity CLI 调用「{command}」。具体用途由提供该命令的项目或包定义。"
    if row["entry"] == "unity-mcp":
        return f"通过 Unity MCP 调用「{operation.removeprefix('unity-mcp.')}」。"
    return ""


def add_project_module(groups, module, report):
    """累计当前筛选命中的上报；只有旧版 Play 场次时保留未知次数。"""
    project = report["project_id"]
    group = groups.setdefault((project, module), {
        "project_id": project, "module": module, "count": 0, "development_calls": 0,
        "skill_calls": 0, "play_calls": 0, "problems": 0, "last_used": 0,
    })
    group["count"] += report["count"]
    group["development_calls"] += report["development_calls"]
    if report["entry"] == "skill":
        group["skill_calls"] += report["count"]
    if report["matched_play_calls"] is not None:
        group["play_calls"] = (group["play_calls"] or 0) + report["matched_play_calls"]
    elif report["operation"] == "editor-module" and report["entry"] == "play" and not group["play_calls"]:
        group["play_calls"] = None
    group["problems"] += report["problems"]
    group["last_used"] = max(group["last_used"], report["last_used"])


def usage_breakdown(rows, descriptions, module_names, selected_modules, excluded_modules):
    """按操作明细的上报条数及调用次数汇总各维度。"""
    def category(identifier, **metadata):
        return {"id": identifier, "count": 0, "history": 0, **metadata}

    def module_category(identifier, *, tracked=False, **metadata):
        return category(identifier, tracked=tracked, development_calls=0, play_calls=None, **metadata)

    modules = {MODULE_ALIASES.get(name, name): module_category(MODULE_ALIASES.get(name, name), label=label)
               for name, label in module_names.items()}
    modules["unity-mcp"] = module_category("unity-mcp", label="Unity MCP", tracked=True)
    project_modules = {}
    codex_modules = {}
    operations = {}
    operations_by_source = {"editor": {}, "codex": {}}
    sources = {name: category(name) for name in USAGE_SOURCES}
    entries = {name: category(name) for name in (*USAGE_ENTRY_TYPES, "")}
    for operation, description in descriptions.items():
        if retired_feedback("usage", {"operation": operation}):
            continue
        operations[operation] = category(operation, description=description)
        parts = operation.split(".")
        domain = NOVA_CLI_MODULES.get(parts[0])
        if operation.startswith("nova.project.") and len(parts) >= 4:
            domain = parts[2]
        elif operation.startswith("unity."):
            domain = "unity-cli"
        if domain:
            domain = MODULE_ALIASES.get(domain, domain)
            modules.setdefault(domain, module_category(domain))["tracked"] = True

    for domain, scopes in INSPECTOR_EXPORTS.items():
        for scope in scopes:
            operation = f"editor.{domain}.export-{scope}"
            description = usage_description({"operation": operation, "module": domain, "entry": "inspector"}, descriptions)
            operations[operation] = category(operation, description=description)
        domain = MODULE_ALIASES.get(domain, domain)
        modules.setdefault(domain, module_category(domain))["tracked"] = True

    for report in rows:
        domain = MODULE_ALIASES.get(report["module"], report["module"])
        operation = report["operation"]
        if report["count"]:
            add_project_module(project_modules, domain, report)
            if report["source"] == "codex":
                add_project_module(codex_modules, domain, report)
        module = modules.setdefault(domain, module_category(domain))
        if operation not in operations:
            operations[operation] = category(operation, description=usage_description(report, descriptions))
        categories = [
            operations[operation],
            sources.setdefault(report["source"], category(report["source"])),
            entries.setdefault(report["entry"], category(report["entry"])),
        ]
        # 只按实际来源归属操作；同名操作可以分别在两个来源留下记录。
        by_operation = operations_by_source.get(report["source"])
        if by_operation is not None and (report["history"] or report["count"]):
            if operation not in by_operation:
                by_operation[operation] = category(operation, description=operations[operation]["description"])
            categories.append(by_operation[operation])
        if report["entry"] in (*DEVELOPMENT_ENTRIES, "editor-tool"):
            module["tracked"] = True
            categories.append(module)
        module["development_calls"] += report["development_calls"]
        if report["entry"] == "editor-tool" and report["history"]:
            module["tool_history"] = True
        if report["entry"] == "play" and report["history"]:
            module["play_history"] = True
            if report["play_calls"] is not None:
                module["play_calls"] = (module["play_calls"] or 0) + report["play_calls"]
        for item in categories:
            item["count"] += report["count"]
            item["history"] += report["history"]

    selected = list(dict.fromkeys(MODULE_ALIASES.get(name, name) for name in selected_modules))
    excluded = list(dict.fromkeys(MODULE_ALIASES.get(name, name) for name in excluded_modules))

    def ranking_order(row):
        return -row["count"], -row["skill_calls"], row["module"], row["project_id"]

    return {
        "total": sum(row["count"] for row in operations.values()),
        "calls": sum(row["count"] for row in modules.values()),
        "development_calls": sum(row["development_calls"] for row in modules.values()),
        "play_calls": sum(row["play_calls"] or 0 for row in modules.values()),
        "selected_module": selected[0] if len(selected) == 1 else "",
        "selected_modules": selected, "excluded_modules": excluded,
        "project_modules": sorted(project_modules.values(), key=ranking_order),
        "codex_modules": [{"project_id": row["project_id"], "module": row["module"], "calls": row["count"],
                           "skill_calls": row["skill_calls"], "problems": row["problems"], "last_used": row["last_used"]}
                          for row in sorted(codex_modules.values(), key=ranking_order)],
        "skill_calls": entries["skill"]["count"],
        # 旧维护台读取 skill_turns；两者都返回已记录的 Skill 调用数。
        "skill_turns": entries["skill"]["count"],
        "dimensions": {name: list(items.values()) for name, items in
                       (("module", modules), ("operation", operations), ("source", sources), ("entry", entries),
                        ("editor_operations", operations_by_source["editor"]), ("codex_operations", operations_by_source["codex"]))},
    }


def activity_positions(query, suffix):
    """读取浏览器按栏目保存的接收编号或旧版已读数量。"""
    positions = {}
    for section in ACTIVITY_SECTIONS:
        values = query.get(f"{section}_{suffix}")
        if values is None:
            continue
        if len(values) != 1 or len(values[0]) > 16 or not values[0].isdecimal():
            raise InvalidInput("已读进度无效。")
        positions[section] = int_range(int(values[0]), 0, MAX_ACTIVITY_ID)
    return positions


def unread_filter(value, *, timeline=False):
    """校验本浏览器的已读进度和最近收到的上报位置，仅供本次列表查询。"""
    obj(value, ("after", "through", "viewed"), ("partial",) if timeline else ())
    if not isinstance(value["viewed"], list):
        raise InvalidInput("已读进度无效。")
    selection = {
        "unread_after": int_range(value["after"], 0, MAX_ACTIVITY_ID),
        "unread_through": int_range(value["through"], 0, MAX_ACTIVITY_ID),
        "unread_viewed": json.dumps([int_range(item, 1, MAX_ACTIVITY_ID) for item in value["viewed"]]),
    }
    if timeline:
        partial = value.get("partial", [])
        if not isinstance(partial, list):
            raise InvalidInput("逐次调用的已读进度无效。")
        for pair in partial:
            if not isinstance(pair, list) or len(pair) != 2:
                raise InvalidInput("逐次调用的已读进度无效。")
            int_range(pair[0], 1, MAX_ACTIVITY_ID)
            int_range(pair[1], 1, 2_147_483_647)
        selection["unread_partial"] = json.dumps(partial)
    return selection


def usage_query_scope(query):
    project = query.get("project", [""])[0]
    module = query.get("module", [""])[0]
    entry = enum(query.get("entry", [""])[0], ("", *USAGE_ENTRY_TYPES, "legacy"))
    return {"project_id": key(project) if project else "", "module": key(module) if module else "",
            "source": enum(query.get("source", [""])[0], ("", *USAGE_SOURCES)),
            "entry": "" if entry == "legacy" else entry or None}


def timeline_cutoff(query):
    through = query.get("through")
    if through is None:
        return None
    if len(through) != 1 or not re.fullmatch(r"[0-9]{1,16}", through[0]):
        raise InvalidInput("接收位置无效。")
    return int_range(int(through[0]), 0, MAX_ACTIVITY_ID)


def usage_exact_filters(query, prefix="", *, legacy_empty_scope=False):
    """区分未选择该维度与显式选中空值，每个维度一次传给 SQLite。"""
    filters = {}
    for field in TIMELINE_FIELDS:
        parameter = prefix + field
        if parameter not in query:
            continue
        values = list(dict.fromkeys(query[parameter]))
        if legacy_empty_scope and field in ("project", "module", "source", "entry"):
            values = [value for value in values if value]
            if not values:
                continue
        if field in ("project", "module"):
            values = [key(value) for value in values]
        elif field == "source":
            values = [enum(value, USAGE_SOURCES) for value in values]
        elif field == "entry":
            values = [enum(value, (*USAGE_ENTRY_TYPES, "legacy")) for value in values]
        else:
            values = [label(value, 255, empty=field in ("reporter", "os", "unity", "framework")) for value in values]
        filters[field] = values
    return filters


def requested_page(query, default_size=50, *, sizes=("10", "50", "100", "200")):
    """接受维护台使用的页大小，兼容没有分页参数的旧请求。"""
    if "page" not in query and "page_size" not in query:
        return None
    number = query.get("page", ["1"])
    size = query.get("page_size", [str(default_size)])
    if (len(number) != 1 or not re.fullmatch(r"[0-9]{1,10}", number[0])
            or len(size) != 1 or size[0] not in sizes):
        raise InvalidInput("页码或每页条数无效。")
    return int_range(int(number[0]), 1, 2147483647), int(size[0])


def password_hash(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=32768, r=8, p=1, maxmem=64 << 20)


def account_version(salt, password_digest):
    """以当前账号的凭据标记验证长期会话。"""
    return hashlib.sha256(salt + password_digest).hexdigest()


def read_accounts(path):
    values = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(values, dict) or set(values) != set(ACCOUNTS):
        raise ValueError("账号文件必须恰好包含服务的两个内置账号。")
    result = {}
    for name, value in values.items():
        obj(value, ("salt", "hash"))
        salt, hashed = bytes.fromhex(value["salt"]), bytes.fromhex(value["hash"])
        if len(salt) != 16 or len(hashed) != 64:
            raise ValueError("账号文件中的密码摘要格式无效。")
        result[name] = (salt, hashed)
    return result


def seed_accounts(path):
    if path.exists():
        raise ValueError("账号文件已存在。请为新部署选择独立路径。")
    result = {}
    for user in ACCOUNTS:
        password = getpass(f"{user} 的密码：")
        if len(password) < 12 or len(password) > 256:
            raise ValueError("密码长度须介于 12 到 256 字符。")
        salt = secrets.token_bytes(16)
        result[user] = {"salt": salt.hex(), "hash": password_hash(password, salt).hex()}
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")


class LoginLimits:
    def __init__(self):
        self.attempts = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, address):
        stamp = time.monotonic()
        with self.lock:
            if len(self.attempts) >= 1024:
                self.attempts = defaultdict(deque, {
                    ip: events for ip, events in self.attempts.items() if events and stamp - events[-1] < 90
                })
                if len(self.attempts) >= 1024 and address not in self.attempts:
                    return False
            entries = self.attempts[address]
            while entries and stamp - entries[0] >= 90:
                entries.popleft()
            if len(entries) >= 8:
                return False
            entries.append(stamp)
            return True

    def clear(self, address):
        with self.lock:
            self.attempts.pop(address, None)


class NovaIssuesServer(HTTPServer):
    request_queue_size = 64

    def __init__(self, address, database, accounts, tls=None, *, gitlab_ssh_host=""):
        if gitlab_ssh_host and not GITLAB_SSH_HOST.fullmatch(gitlab_ssh_host):
            raise ValueError("公司 GitLab SSH 主机名格式无效。")
        self.database = database
        self.accounts = accounts
        self.tls = tls
        self.gitlab_ssh_host = gitlab_ssh_host
        self.login_limits = LoginLimits()
        self.enrollment_limits = LoginLimits()
        self.registry_versions = RegistryVersions()
        self.slots = threading.BoundedSemaphore(32)
        self.pool = ThreadPoolExecutor(max_workers=32)
        self.assets = load_web_assets()
        self.usage_descriptions = load_usage_descriptions()
        self.usage_modules = load_usage_modules()
        self.revision = runtime_revision(self.assets, self.usage_descriptions, self.usage_modules)
        self.maintenance = DatabaseMaintenance(database)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.close_request(request)
            return
        self.pool.submit(self.serve_request, request, client_address)

    def serve_request(self, request, client_address):
        try:
            request.settimeout(8)
            if self.tls:
                request = self.tls.wrap_socket(request, server_side=True)
            self.finish_request(request, client_address)
        except (OSError, TimeoutError):
            pass
        finally:
            self.shutdown_request(request)
            self.slots.release()

    def server_close(self):
        super().server_close()
        self.maintenance.close()
        self.pool.shutdown()
        self.registry_versions.close()


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Handler(BaseHTTPRequestHandler):
    server_version = "nova-issues-server"
    sys_version = ""

    def log_message(self, _format, *args):
        pass

    def reply(self, status, payload, content_type="application/json; charset=utf-8", headers=()):
        content = payload if isinstance(payload, bytes) else json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)

    def body(self):
        if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
            raise HttpError(415, "请使用 JSON 请求。")
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or len(length) > 7 or not 1 <= int(length) <= MAX_BODY:
            raise HttpError(413, "请求体缺失或超限。")
        try:
            return json.loads(self.rfile.read(int(length)))
        except (ValueError, RecursionError) as exc:
            raise InvalidInput("JSON 格式无效。") from exc

    def project_credentials(self):
        project = self.headers.get("X-Nova-Project", "")
        scheme, sep, token = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not sep or not TOKEN.fullmatch(token):
            raise HttpError(401, "需要项目上报凭据。")
        return key(project), token

    def browser_session(self, *, mutation=False):
        try:
            cookie = cookies.SimpleCookie(self.headers.get("Cookie", ""))
            token = cookie[COOKIE].value if COOKIE in cookie else ""
        except cookies.CookieError:
            token = ""
        session = self.server.database.session(token) if TOKEN.fullmatch(token) else None
        if not session:
            raise HttpError(401, "请先登录。")
        account = self.server.accounts.get(session["username"])
        version = session["account_version"]
        if account is None or (version is not None and not hmac.compare_digest(version, account_version(*account))):
            raise HttpError(401, "请先登录。")
        if mutation:
            self.require_origin()
            csrf = self.headers.get("X-Nova-CSRF", "")
            if not TOKEN.fullmatch(csrf) or not hmac.compare_digest(csrf, session["csrf"]):
                raise HttpError(403, "会话校验失败，请刷新页面。")
        return token, session

    def require_origin(self):
        host = self.headers.get("Host", "")
        scheme = "https" if self.server.tls else "http"
        if not host or self.headers.get("Origin", "") != f"{scheme}://{host}":
            raise HttpError(403, "请求必须来自本服务页面。")

    def session_cookie(self, token, max_age):
        secure = "; Secure" if self.server.tls else ""
        return ("Set-Cookie", f"{COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}{secure}")

    def login(self):
        self.require_origin()
        data = obj(self.body(), ("username", "password"))
        username, password = data["username"], data["password"]
        if not isinstance(username, str) or len(username) > 80 or not isinstance(password, str) or len(password) > 256:
            raise InvalidInput("账号或密码格式无效。")
        address = self.client_address[0]
        if not self.server.login_limits.allow(address):
            raise HttpError(429, "登录尝试过多，请稍后再试。")
        salt, wanted = self.server.accounts.get(username, (bytes(16), bytes(64)))
        accepted = hmac.compare_digest(password_hash(password, salt), wanted)
        if not accepted or username not in self.server.accounts:
            raise HttpError(401, "账号或密码错误。")
        self.server.login_limits.clear(address)
        token, csrf = self.server.database.start_session(username, account_version(salt, wanted))
        self.reply(200, {"username": username, "csrf": csrf},
                   headers=(self.session_cookie(token, SESSION_COOKIE_MAX_AGE),))

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def dispatch(self, method):
        try:
            self.route(method, urlsplit(self.path))
        except HttpError as exc:
            self.reply(exc.status, {"error": str(exc)})
        except (InvalidInput, UnicodeError) as exc:
            self.reply(400, {"error": str(exc) if isinstance(exc, InvalidInput) else "请求编码无效。"})
        except Conflict as exc:
            self.reply(409, {"error": str(exc)})
        except EnrollmentLimit:
            self.reply(429, {"error": "自动登记请求过多，请稍后重试。"})
        except PermissionError:
            self.reply(401, {"error": "项目凭据无效。"})
        except sqlite3.Error:
            self.reply(503, {"error": "数据库暂时不可用。"})

    def route(self, method, url):
        path = url.path
        db = self.server.database
        if method == "GET" and path in self.server.assets:
            content, content_type = self.server.assets[path]
            self.reply(200, content, content_type)
        elif method == "GET" and path == "/health":
            automatic = self.allows_automatic_reporting()
            self.reply(200, {"status": "ok", "service": "nova-issues-server", "protocol": 1,
                             "automatic_reporting": automatic, "codex_telemetry": True,
                             "project_snapshot_details": True, "git_user_name_reporting": True,
                             "gitlab_username_reporting": True,
                             "gitlab_ssh_host": self.server.gitlab_ssh_host if automatic else "",
                             "snapshot_operating_system": True, "snapshot_version_and_hook_counts": True,
                             "point_in_time_snapshots": True, "snapshot_hook_script": True, "snapshot_hook_evidence": True,
                             "hook_activity": True, "implementation_tracking": True,
                             "execution_evidence": True, "feedback_timings": True, "play_call_counts": True,
                             "play_call_times": True, "usage_drivers": True,
                             "compact_reports": True, "unity_mcp_monitoring": True,
                             "workflow_monitoring": True, "database_maintenance": self.server.maintenance.status(),
                             "revision": self.server.revision})
        elif method == "POST" and path == "/api/session":
            self.login()
        elif method == "GET" and path == "/api/session":
            token, session = self.browser_session()
            headers = (self.session_cookie(token, SESSION_COOKIE_MAX_AGE),) if session["account_version"] else ()
            self.reply(200, {"username": session["username"], "csrf": session["csrf"]}, headers=headers)
        elif method == "POST" and path == "/api/session/logout":
            token, _ = self.browser_session(mutation=True)
            db.end_session(token)
            self.reply(200, {"ok": True}, headers=(self.session_cookie("", 0),))
        elif method == "POST" and path == "/api/v1/reports":
            project, token = self.project_credentials()
            event = validate_event(self.body())
            self.report_receipt(event, db.ingest(project, event, token))
        elif method == "POST" and path == "/api/v1/auto-reports":
            self.automatic_report()
        elif method == "GET" and (match := re.fullmatch(r"/api/v1/issues/([0-9]{1,15})", path)):
            project, token = self.project_credentials()
            if not db.authorize_project(project, token):
                raise HttpError(401, "项目凭据无效。")
            self.reply_found(db.project_issue(project, int(match[1])))
        elif path.startswith("/api/maintainer/"):
            _, session = self.browser_session(mutation=method != "GET")
            self.maintainer(method, url, session["username"])
        else:
            raise HttpError(404, "找不到请求的入口。")

    def allows_automatic_reporting(self):
        """根据实际 TCP 对端判断，代理请求头不参与上报来源校验。"""
        address = ip_address(self.client_address[0])
        return any(address in network for network in AUTO_REPORT_NETWORKS)

    def automatic_report(self):
        """接收内网工作区的首次及后续上报，权限只限于写入自身记录。"""
        if not self.allows_automatic_reporting():
            raise HttpError(403, "自动上报只对局域网开放。")
        project, token = self.project_credentials()
        if not project.startswith("auto-") or not UUID.fullmatch(project[5:]):
            raise InvalidInput("自动登记项目标识无效。")
        data = obj(self.body(), ("name", "report"))
        name = label(data["name"], 100)
        event = validate_event(data["report"])
        self.report_receipt(event, self.server.database.ingest(
            project, event, token, automatic_name=name,
            allow_registration=lambda: self.server.enrollment_limits.allow(self.client_address[0]),
        ))

    def report_receipt(self, event, result):
        """返回约定回执，记录已存在时也带回原接收时间。"""
        created, issue_id, received = result
        self.reply(201 if created else 200, {
            "accepted": True, "id": event["id"], "issue_id": issue_id, "received_at": received,
        })

    def reply_found(self, result):
        if result is None:
            raise HttpError(404, "没有找到对应记录。")
        self.reply(200, result)

    def issue_changes(self, data):
        """单条和批量处理使用相同的状态、维护账号和备注校验。"""
        changes = {}
        if "status" in data:
            changes["status"] = enum(data["status"], MAINTAINER_ISSUE_STATES)
        if "assignee" in data:
            assignee = label(data["assignee"], 80, empty=True)
            if assignee and assignee not in self.server.accounts:
                raise InvalidInput("请从现有账号中选择负责人。")
            changes["assignee"] = assignee
        if "note" in data:
            changes["note"] = label(data["note"], 1000, empty=True)
        return changes

    def batch_issues(self, actor):
        """接受本页显式勾选的问题和版本，校验通过后一次提交。"""
        data = obj(self.body(), ("action", "issues"), ("changes",))
        action = enum(data["action"], ("update", "delete"))
        revisions = {}
        for item in records(data["issues"], 200):
            obj(item, ("id", "revision"))
            issue_id = int_range(item["id"], 1, 10**15 - 1)
            if issue_id in revisions:
                raise InvalidInput("所选问题重复。")
            revisions[issue_id] = int_range(item["revision"], 1, 1000000000)
        if not revisions:
            raise InvalidInput("请先选择问题。")
        changes = None
        if action == "update":
            changes = self.issue_changes(obj(data.get("changes"), (), ("status", "assignee", "note")))
            if "status" not in changes and "assignee" not in changes and not changes.get("note"):
                raise InvalidInput("请选择要修改的字段或填写处理记录。")
        elif "changes" in data:
            raise InvalidInput("批量删除不能同时修改问题。")
        count = self.server.database.manage_issues(revisions, changes, actor)
        if count is None:
            raise HttpError(409, "所选问题已不存在，请刷新列表后重试。")
        self.reply(200, {"count": count})

    def maintainer(self, method, url, actor):
        """处理使用维护账号会话授权的查询和修改。"""
        db = self.server.database
        path = url.path.removeprefix("/api/maintainer/")
        if method == "GET" and path in ("changes", "page"):
            query = parse_qs(url.query)
            view = "changes" if path == "changes" else enum(query.get("view", [""])[0],
                ("overview", "projects", "issues", "analysis", "usage"))
            period = query.get("days", ["14"])[0]
            if not period.isdecimal() or len(period) > 3:
                raise InvalidInput("时间范围无效。")
            known = {key: query.get(key + "_version", [""])[0] for key in ACTIVITY_SECTIONS}
            result = db.dashboard_page(view, int_range(int(period), 1, RECENT_REPORT_DAYS),
                                       activity_positions(query, "after"), activity_positions(query, "seen"), known)
            if view == "issues":
                result["assignees"] = sorted(self.server.accounts)
            self.reply(200, result)
            return
        timeline = path in ("usage-timeline", "usage-timeline-options")
        if ((method == "GET" and (timeline or path in ("overview", "usage", "usage-analysis", "usage-occurrences"))) or
                (method == "POST" and path in ("usage", "usage-analysis", "usage-timeline"))):
            query = parse_qs(url.query)
            day_values = query.get("days", ["14"])
            day_values = day_values if timeline or path == "usage-analysis" else day_values[:1]
            if any(not value.isdecimal() or len(value) > 3 for value in day_values):
                raise InvalidInput("时间范围无效。")
            days = max(int_range(int(value), 1, RECENT_REPORT_DAYS) for value in day_values)
            if timeline:
                through = timeline_cutoff(query)
                if path == "usage-timeline-options":
                    self.reply(200, db.usage_timeline_options(days, through, with_validity=True))
                    return
                match = query.get("match", [""])
                if len(match) != 1 or match[0] not in ("", "exact"):
                    raise InvalidInput("流水筛选方式无效。")
                if match == ["exact"]:
                    query = parse_qs(url.query, keep_blank_values=True)
                    fields = {"exact_filters": usage_exact_filters(query),
                              "excluded_filters": usage_exact_filters(query, prefix="exclude_")}
                else:
                    fields = usage_query_scope(query)
                    for name in ("operation", "framework", "unity", "reporter", "outcome", "os"):
                        fields[name] = label(query.get(name, [""])[0], 255, empty=True)
                unread = unread_filter(self.body(), timeline=True) if method == "POST" else None
                page = requested_page(query, sizes=("10", "50", "100", "200", "500")) or (1, 50)
                rows, pagination = db.list_usage_timeline(days, page=page, unread=unread, through=through, **fields)
                for row in rows:
                    row["description"] = usage_description(row, self.server.usage_descriptions)
                self.reply(200, {"usage-timeline": rows, "pagination": pagination})
                return
            if path == "overview":
                include_lists = query.get("lists") != ["0"]
                if query.get("activity") == ["1"]:
                    result = db.overview(days, activity_after=activity_positions(query, "after"),
                                         previous_read=activity_positions(query, "seen"), include_lists=include_lists)
                else:
                    result = db.overview(days, include_lists=include_lists)
                result["assignees"] = sorted(self.server.accounts)
            elif path == "usage-occurrences":
                activity_key = query.get("key", [""])[0]
                if not activity_key or len(activity_key) > 1400:
                    raise InvalidInput("操作标识无效。")
                occurrences, pagination = db.list_usage_occurrences(days, activity_key, requested_page(query) or (1, 50))
                self.reply(200, {"usage-occurrences": occurrences, "pagination": pagination})
                return
            else:
                unread = unread_filter(self.body()) if method == "POST" else None
                if path == "usage-analysis":
                    query = parse_qs(url.query, keep_blank_values=True)
                    included = usage_exact_filters(query, legacy_empty_scope=True)
                    excluded = usage_exact_filters(query, "exclude_")
                    rows = db.usage_analysis(days, unread=unread, through=timeline_cutoff(query),
                                             exact_filters=included, excluded_filters=excluded)
                    breakdown = usage_breakdown(rows, self.server.usage_descriptions, self.server.usage_modules,
                                                included.get("module", []), excluded.get("module", []))
                    self.reply(200, breakdown)
                    return
                usage, pagination = db.list_usage(
                    days, sort=enum(query.get("sort", ["count"])[0], ("count", "latest")),
                    page=requested_page(query), unread=unread,
                    play_view=enum(query.get("play", [""])[0], ("", "grouped", "modules")),
                    **usage_query_scope(query),
                )
                result = {"usage": usage}
                if pagination is not None:
                    result["pagination"] = pagination
            for row in result.get("usage", []):
                row["description"] = usage_description(row, self.server.usage_descriptions)
            self.reply(200, result)
        elif method == "POST" and path == "issues/batch":
            self.batch_issues(actor)
        elif method in ("GET", "POST") and path == "issues":
            query = parse_qs(url.query)
            project = query.get("project", [""])[0]
            status = query.get("status", [""])[0]
            issues, pagination = db.list_issues(
                project_id=key(project) if project else "",
                status=enum(status, MAINTAINER_ISSUE_STATES) if status else "",
                include_recurred=enum(query.get("include_recurred", ["0"])[0], ("0", "1")) == "1",
                search=query.get("q", [""])[0].strip(),
                sort=enum(query.get("sort", [""])[0], ("", "latest", "count")),
                page=requested_page(query),
                unread=unread_filter(self.body()) if method == "POST" else None,
            )
            result = {"issues": issues}
            if pagination is not None:
                result["pagination"] = pagination
            self.reply(200, result)
        elif method == "POST" and path == "projects":
            data = obj(self.body(), ("id", "name", "team"))
            project_id = key(data["id"])
            token = db.register(project_id, label(data["name"], 100), label(data["team"], 100, empty=True))
            self.reply(201, {"id": project_id, "token": token})
        elif method == "POST" and (match := re.fullmatch(r"projects/([^/]+)/rotate", path)):
            token = db.rotate(key(match[1]))
            self.reply_found({"id": match[1], "token": token} if token else None)
        elif method == "POST" and (match := re.fullmatch(r"projects/([^/]+)/team", path)):
            data = obj(self.body(), ("team", "previous_team"))
            team = label(data["team"], 100, empty=True)
            previous = label(data["previous_team"], 100, empty=True)
            self.reply_found(db.update_team(key(match[1]), team, previous))
        elif method == "GET" and (match := re.fullmatch(r"projects/([^/]+)", path)):
            self.reply_found(db.project_detail(key(match[1])))
        elif method == "GET" and (match := re.fullmatch(r"projects/([^/]+)/snapshots", path)):
            page = requested_page(parse_qs(url.query), default_size=10) or (1, 10)
            self.reply_found(db.list_project_snapshots(key(match[1]), page))
        elif method == "GET" and (match := re.fullmatch(r"projects/([^/]+)/workflow", path)):
            query = parse_qs(url.query, keep_blank_values=True)
            trace = query.get("trace", [""])[0]
            workspace = query.get("workspace", [""])[0]
            gap = enum(query.get("gap", [""])[0], ("", *WORKFLOW_GAPS))
            if trace and gap:
                raise InvalidInput("请选择缺口列表或单轮明细。")
            as_of = None
            if "as_of" in query:
                stamp = query["as_of"]
                if len(stamp) != 1 or not re.fullmatch(r"[0-9]{1,12}", stamp[0]):
                    raise InvalidInput("协作记录窗口的截止时间无效。")
                as_of = int_range(int(stamp[0]), 1, int(time.time()))
            result = db.workflow_page(key(match[1]), key(trace, UUID) if trace else "", requested_page(query) or (1, 50),
                                      workspace=key(workspace, UUID) if workspace else "", gap=gap, as_of=as_of)
            for item in result.get("gaps", ()):
                item["description"] = self.server.usage_descriptions.get(item["operation"], "")
            self.reply(200, result)
        elif method == "DELETE" and (match := re.fullmatch(r"projects/([^/]+)", path)):
            self.reply_found({"deleted": True} if db.delete_project(key(match[1])) else None)
        elif method == "GET" and (match := re.fullmatch(r"projects/([^/]+)/package-versions", path)):
            project_id = key(match[1])
            snapshot_ids = parse_qs(url.query, keep_blank_values=True).get("snapshot")
            if snapshot_ids:
                snapshot = db.project_snapshot(project_id, key(snapshot_ids[0], UUID))
                if snapshot is None:
                    raise HttpError(404, "没有找到对应环境快照。")
                packages = {item["id"]: {"registry": "snapshot", "latest": item["latest_compatible"]}
                            for item in snapshot["packages"] if "latest_compatible" in item}
                self.reply(200, {"packages": packages, "pending": False})
            else:
                detail = db.project_detail(project_id)
                if detail is None:
                    raise HttpError(404, "没有找到对应记录。")
                packages = {package["id"] for snapshot in detail["snapshots"] for package in snapshot["data"]["packages"]}
                self.reply(200, {"packages": self.server.registry_versions.for_packages(packages)})
        elif method == "GET" and (match := re.fullmatch(r"issues/([0-9]{1,15})/projects", path)):
            self.reply_found(db.issue_projects(int(match[1])))
        elif (match := re.fullmatch(r"issues/([0-9]{1,15})", path)):
            issue_id = int(match[1])
            if method == "GET":
                detail = db.issue_detail(issue_id)
                self.reply_found(None if detail is None else detail | {"assignees": sorted(self.server.accounts)})
            elif method == "DELETE":
                self.reply_found({"deleted": True} if db.delete_issue(issue_id) else None)
            elif method == "POST":
                data = obj(self.body(), ("revision", "status", "assignee", "note"), ("confirmed_receipt",))
                int_range(data["revision"], 1, 1000000000)
                data.update(self.issue_changes(data))
                if "confirmed_receipt" in data:
                    int_range(data["confirmed_receipt"], 1, MAX_ACTIVITY_ID)
                    if data["status"] != "closed":
                        raise InvalidInput("确认本次新发生时请保持已处理状态。")
                if not db.update_issue(issue_id, data, actor):
                    raise HttpError(404, "没有找到对应 Issue。")
                self.reply(200, {"updated": True})
        else:
            raise HttpError(404, "找不到请求的入口。")


def stop_on_signal(_signum, _frame):
    """退出请求循环，让服务关闭监听并等待已开始的请求。"""
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description="nova-issues-server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--accounts", type=Path, default=ROOT / ".local" / "accounts.json")
    parser.add_argument("--init-accounts", action="store_true")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--tls-cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    parser.add_argument("--gitlab-ssh-host", help="公司 GitLab 的 SSH 主机名，默认取内部 Nova 源码仓库的远端。")
    args = parser.parse_args()
    try:
        if args.init_accounts:
            seed_accounts(args.accounts)
            print("两个账号的密码摘要已保存。")
            return 0
        db_path = args.data_dir / "nova-issues.sqlite3"
        if args.backup:
            backup(db_path, args.backup)
            print("数据库备份完成。")
            return 0
        tls = None
        if bool(args.tls_cert) != bool(args.tls_key):
            raise ValueError("TLS 证书与私钥路径需同时提供。")
        if args.tls_cert:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.minimum_version = ssl.TLSVersion.TLSv1_2
            tls.load_cert_chain(args.tls_cert, args.tls_key)
        if not args.accounts.is_file():
            raise ValueError("缺少部署用账号文件。请复制预置账号文件，或使用 --init-accounts。")
        accounts = read_accounts(args.accounts)
        gitlab_ssh_host = source_gitlab_ssh_host() if args.gitlab_ssh_host is None else args.gitlab_ssh_host
        with NovaIssuesServer((args.host, args.port), Database(db_path), accounts, tls,
                              gitlab_ssh_host=gitlab_ssh_host) as server:
            try:
                signal.signal(signal.SIGTERM, stop_on_signal)
                print(f"nova-issues-server listening on {server.server_address[0]}:{server.server_port}", flush=True)
                server.maintenance.start()
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        return 0
    except (OSError, ValueError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
