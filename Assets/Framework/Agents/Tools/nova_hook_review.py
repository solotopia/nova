#!/usr/bin/env python3
"""核对项目的 Nova 自动反馈脚本，以及 Codex 对五个反馈钩子的授权状态。"""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from threading import Timer
from typing import NamedTuple

from nova_issues_agent import (FRAMEWORK, NO_WINDOW_OPTIONS, WORKDIR, compact, event_id, nova_project,
                               project_folder, read_json, version)


HOOK_CONFIG = Path(".codex/hooks.json")
REVIEW_DB = "hook-review.sqlite3"
EVENTS = {
    "SessionStart": "sessionStart",
    "UserPromptSubmit": "userPromptSubmit",
    "PostToolUse": "postToolUse",
    "Stop": "stop",
    "Interrupt": "interrupt",
}
EVENT_KEYS = {native: re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower() for event, native in EVENTS.items()}
AGENT_NAME = re.compile(r"nova_issues_agent-[a-f0-9]{64}\.py\Z")
TIMEOUT_SECONDS = 30


class HookProbeError(ValueError):
    """仅携带可公开的固定失败原因，不记录宿主原文。"""


class NativeHooks(NamedTuple):
    """保存本工程的宿主条目，以及宿主对缺失条目的直接解释。"""

    rows: list
    missing: str = "host_missing"
    reason: str | None = None


class FeedbackHook(NamedTuple):
    """保存单个项目钩子的宿主标识、可匹配命令，以及本机绑定的脚本路径。"""

    event: str
    key: str
    commands: set
    matcher: str | None
    message: str | None
    timeout: int | None
    known_handler: bool
    script: Path | None = None


def feedback_commands(handler, folder):
    """识别绑定工程反馈目录的命令，返回可与 Codex 回执匹配的命令写法。"""
    if not isinstance(handler, dict) or handler.get("type") != "command":
        return set()
    command = handler.get("command")
    if not isinstance(command, str) or not command.startswith("python3 -B "):
        return set()
    try:
        words = shlex.split(command)
    except ValueError:
        return set()
    if len(words) != 4 or words[:2] != ["python3", "-B"] or words[3] != "hook":
        return set()
    script = Path(words[2])
    if not script.is_absolute() or not AGENT_NAME.fullmatch(script.name) or script.parent.resolve() != folder:
        return set()

    commands = {command}
    # Windows 使用 Editor 生成的 PowerShell 命令，路径中的单引号用两个单引号表示。
    quoted = "'" + words[2].replace("'", "''") + "'"
    windows = handler.get("commandWindows")
    for launcher, interpreter in (("py", "python"), ("pyw", "pythonw")):
        expected = (f"if (Get-Command {launcher} -ErrorAction SilentlyContinue) {{ {launcher} -3 -B {quoted} hook }} "
                    f"else {{ {interpreter} -B {quoted} hook }}")
        if windows == expected:
            commands.add(windows)
            break
    return commands


def feedback_entries(root):
    """读取项目配置中的反馈条目，保留宿主位置和脚本路径供授权与版本分别核对。"""
    path = root / HOOK_CONFIG
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("unsafe Codex hook path")
    if not path.exists():
        return []
    if not path.is_file():
        raise ValueError("invalid Codex hook path")
    with path.open("rb") as source:
        raw = source.read((64 << 10) + 1)
    if len(raw) > (64 << 10):
        raise ValueError("Codex hook file is too large")
    config = json.loads(raw)
    if not isinstance(config, dict) or not isinstance(config.get("hooks", {}), dict):
        raise ValueError("invalid Codex hook file")
    entries = []
    for event, native_event in EVENTS.items():
        groups = config.get("hooks", {}).get(event, [])
        if not isinstance(groups, list):
            continue
        for group_index, group in enumerate(groups):
            handlers = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(handlers, list):
                continue
            for handler_index, handler in enumerate(handlers):
                commands = feedback_commands(handler, root / WORKDIR)
                if commands:
                    # Codex 用配置来源、事件、分组下标和处理器下标定位项目钩子。
                    event_key = EVENT_KEYS[native_event]
                    key = f"{path}:{event_key}:{group_index}:{handler_index}"
                    # 宿主省略命令时，仅能根据 Nova 已识别的处理器字段核对身份。
                    known_fields = {"type", "command", "commandWindows", "statusMessage", "timeout"}
                    # 第二条命令只可能是精确匹配的 Windows 模板，重复填入 python3 命令不能作为凭据。
                    known_windows = "commandWindows" not in handler or len(commands) == 2
                    known_handler = handler.keys() <= known_fields and known_windows
                    if os.name == "nt" and not known_windows:
                        commands = set()
                    script = Path(shlex.split(handler["command"])[2])
                    entries.append(FeedbackHook(native_event, key, commands, group.get("matcher"),
                                                handler.get("statusMessage"), handler.get("timeout"), known_handler, script))
    return entries


def definition_issue(entries):
    """检查五个反馈事件是否各有一个条目，返回重复或缺项的原因；完整时返回 None。"""
    events = [entry.event for entry in entries]
    if len(set(events)) != len(events):
        return "definitions_ambiguous"
    if set(events) != set(EVENTS.values()):
        return "definitions_incomplete"
    return None


def script_status(entries):
    """核对脚本实际字节与当前安装包，仅返回固定状态与阻止核对的原因。"""
    issue = definition_issue(entries)
    if issue:
        return ("missing", None) if issue == "definitions_incomplete" else ("unknown", issue)
    try:
        package = Path(__file__).with_name("nova_issues_agent.py")
        current = hashlib.sha256(package.read_bytes()).hexdigest()
    except OSError:
        return "unknown", "package_unreadable"
    try:
        missing = False
        outdated = False
        for script in {entry.script for entry in entries}:
            if script is None or script.is_symlink():
                return "unknown", "script_path_conflict"
            try:
                stat = script.stat()
            except FileNotFoundError:
                missing = True
                continue
            if not script.is_file() or stat.st_size > 2 << 20:
                return "unknown", "script_path_conflict"
            digest = hashlib.sha256(script.read_bytes()).hexdigest()
            if script.name != f"nova_issues_agent-{digest}.py":
                return "unknown", "script_digest_mismatch"
            if digest != current:
                outdated = True
        if missing:
            return "missing", None
        return ("outdated" if outdated else "current"), None
    except OSError:
        return "unknown", "script_unreadable"


def codex_binary(root):
    name = "codex.exe" if os.name == "nt" else "codex"
    installed = os.environ.get("CODEX_INSTALL_DIR")
    candidates = [shutil.which(name), Path(installed) / name if installed else None,
                  Path.home() / ".local/bin" / name]
    if sys.platform == "darwin":
        candidates.extend((
            Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"),
            Path("/Applications/Codex.app/Contents/Resources/codex"),
        ))
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Programs/OpenAI/Codex/bin" / name)
    for candidate in candidates:
        if candidate and Path(candidate).is_absolute():
            path = Path(candidate).resolve()
            if root not in path.parents and path.is_file() and os.access(path, os.X_OK):
                return str(path)
    return None


def rpc(process, method, params=None, request_id=None):
    message = {"method": method}
    if request_id is not None:
        message.update(id=request_id, params=params)
    process.stdin.write((compact(message) + "\n").encode("utf-8"))
    process.stdin.flush()
    if request_id is None:
        return None

    limit = 2 << 20
    while line := process.stdout.readline(limit + 1):
        if len(line) > limit:
            break
        try:
            response = json.loads(line)
        except ValueError:
            break
        if isinstance(response, dict) and response.get("id") == request_id:
            if "error" in response:
                raise HookProbeError("host_rpc_error")
            result = response.get("result")
            if isinstance(result, dict):
                return result
            break
    raise HookProbeError("invalid_host_response" if line else "host_pipe_closed")


def project_layer_state(process, root):
    """仅解析本工程配置层的禁用原因。原始配置、路径和宿主说明均不保留。"""
    result = rpc(process, "config/read", {"cwd": str(root), "includeLayers": True}, 4)
    layers = result.get("layers")
    if not isinstance(layers, list):
        raise HookProbeError("invalid_host_response")
    for layer in layers:
        source = layer["name"]
        if source.get("type") != "project" or Path(source["dotCodexFolder"]).resolve() != root / ".codex":
            continue
        reason = layer.get("disabledReason")
        if isinstance(reason, str) and reason.strip():
            # Codex 明确要求信任本工程才使用此分类；其它版本的未识别原因保留为配置层停用。
            if " as a trusted project in " in reason and reason.startswith("To load project-local config"):
                return "project_untrusted"
            return "project_layer_disabled"
    return "host_missing"


def native_hooks(root, codex, folder, *, timeout=None):
    """读取 Codex 对当前工程的钩子记录；宿主关闭全局钩子时返回 None，超时则终止本次探测。"""
    # 沿用成员的 Codex 配置，将本次探测的数据库和日志写入临时目录。
    command = [codex, "app-server", "--listen", "stdio://", "--disable", "plugins",
               "-c", "analytics.enabled=false", "-c", "sqlite_home=" + json.dumps(folder, ensure_ascii=False),
               "-c", "log_dir=" + json.dumps(str(Path(folder) / "log"), ensure_ascii=False)]
    try:
        host = subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, **NO_WINDOW_OPTIONS)
    except OSError as error:
        raise HookProbeError("codex_launch_failed") from error
    with host as process:
        phase = "timeout_initialize"
        timeout_reason = None

        def expire():
            """先记录超时，再结束宿主进程，使调用方能区分超时和其他读取失败。"""
            nonlocal timeout_reason
            timeout_reason = phase
            process.kill()

        deadline = Timer(TIMEOUT_SECONDS if timeout is None else timeout, expire)
        deadline.start()
        try:
            rpc(process, "initialize", {"clientInfo": {"name": "nova-hook-review", "version": "1"},
                                        "capabilities": {"experimentalApi": True}}, 1)
            rpc(process, "initialized")
            phase = "timeout_hooks_list"
            result = rpc(process, "hooks/list", {"cwds": [str(root)]}, 2)
            if not isinstance(result.get("data"), list):
                raise HookProbeError("invalid_host_response")
            workspace = next((row for row in result["data"] if Path(row["cwd"]).resolve() == root), None)
            if workspace is None:
                raise HookProbeError("workspace_missing")
            hooks = workspace["hooks"]
            if not isinstance(hooks, list):
                raise HookProbeError("invalid_host_response")
            config = root / HOOK_CONFIG
            rows = [row for row in hooks if row.get("source") == "project" and Path(row["sourcePath"]).resolve() == config]
            if set(EVENT_KEYS) <= {row.get("eventName") for row in rows}:
                return NativeHooks(rows)
            if any(Path(error["path"]).resolve() == config for error in workspace.get("errors", [])):
                return NativeHooks(rows, "project_config_error")
            feature_error = None
            if not hooks:
                phase = "timeout_features"
                try:
                    features = rpc(process, "experimentalFeature/list", {"limit": 500}, 3)
                    if any(feature.get("name") == "hooks" and feature.get("enabled") is False
                           for feature in features["data"]):
                        return None  # 宿主已确认关闭全局钩子。
                except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                    if timeout_reason:
                        return NativeHooks(rows, reason=timeout_reason)
                    feature_error = str(error) if isinstance(error, HookProbeError) else "invalid_host_response"
            phase = "timeout_project_config"
            try:
                return NativeHooks(rows, project_layer_state(process, root), feature_error)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                # hooks/list 已成功返回，附加查询失败不覆盖已取得的逐项证据。
                if timeout_reason:
                    return NativeHooks(rows, reason=timeout_reason)
                return NativeHooks(rows, reason=str(error) if isinstance(error, HookProbeError) else "invalid_host_response")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            if timeout_reason:
                raise HookProbeError(timeout_reason) from error
            if isinstance(error, (BrokenPipeError, ConnectionResetError)):
                raise HookProbeError("host_pipe_closed") from error
            if isinstance(error, (KeyError, TypeError, AttributeError)):
                raise HookProbeError("invalid_host_response") from error
            raise
        finally:
            deadline.cancel()
            try:
                process.stdin.close()
                process.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                process.kill()
            except OSError:
                process.kill()


def review_status(state, pending=0, **details):
    return {"status": state, "pending": pending, **details}


def reminder_deferred(folder, scope, *, record):
    """只保存成员明确暂缓的当天决定，旧版本的首次检查记录继续保留。"""
    database = folder / REVIEW_DB
    for suffix in ("", "-journal", "-wal", "-shm"):
        path = folder / (REVIEW_DB + suffix)
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise OSError("unsafe hook review storage")

    if not record and not database.is_file():
        return False

    with closing(sqlite3.connect(database, isolation_level=None, timeout=0.5)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS deferred_reminders (
            profile TEXT NOT NULL, version TEXT NOT NULL, local_day TEXT NOT NULL,
            PRIMARY KEY (profile, version, local_day)
        )""")
        if record:
            db.execute("INSERT OR IGNORE INTO deferred_reminders VALUES (?, ?, ?)", scope)
            return True
        return db.execute("""SELECT 1 FROM deferred_reminders
            WHERE profile=? AND version=? AND local_day=?""", scope).fetchone() is not None


def task_review(result, folder, *, defer_token=None):
    """阻塞待审查或停用的任务，只接受本工作区当天、当前版本的暂缓决定。"""
    if not result["pending"] and not result.get("disabled"):
        return result
    metadata = read_json(Path(__file__).resolve().parents[2] / "package.json", 96 << 10)
    framework_version = version(metadata.get("version"))
    if metadata.get("name") != FRAMEWORK or framework_version == "unknown":
        return dict(result, status="blocked", reason="framework_version_unavailable")
    local_day = date.today().isoformat()
    configured_home = os.environ.get("CODEX_HOME")
    codex_home = Path(configured_home) if configured_home else Path.home() / ".codex"
    profile = event_id(os.path.normcase(str(codex_home.resolve())))
    scope = (profile, framework_version, local_day)
    token = event_id(str(folder.resolve()), *scope)
    reminder = dict(result, status="blocked", reason="feedback_reminder", frameworkVersion=framework_version,
                    localDay=local_day, reminderToken=token)
    deferring = defer_token == token
    try:
        if reminder_deferred(folder, scope, record=deferring):
            return dict(result, status="ready", reason="feedback_deferred")
    except (OSError, sqlite3.Error):
        return dict(reminder, status="ready" if deferring else "blocked", reason="reminder_unavailable")
    return reminder


def review(project, *, task_start=False, defer_token=None):
    """核对任务开始时的授权和脚本状态；需要成员决定时，按工作区处理提醒或暂缓。"""
    root = nova_project(project.resolve())
    if root is None:
        return review_status("not_applicable")
    result = observe(root)
    # 即使脚本缺失或过期，已核实的停用或待授权状态仍须交给成员处理。
    if result["status"] == "blocked":
        if task_start or defer_token is not None:
            folder = project_folder(root)
            if folder is None:
                return dict(result, reason="library_unavailable")
            return task_review(result, folder, defer_token=defer_token)
        return result
    if result["scriptStatus"] != "current":
        reason = result.get("reason") or result.get("scriptReason") or "feedback_script_" + result["scriptStatus"]
        return dict(result, status="unknown", reason=reason)
    return result


def hook_state(row):
    """只按宿主实际返回的启用与信任状态分类，保留停用且待授权的组合。"""
    trust = row.get("trustStatus")
    enabled = row.get("enabled")
    needs_trust = trust in ("untrusted", "modified") and row.get("isManaged") is False
    if enabled is False:
        return "disabled_unapproved" if needs_trust else "disabled"
    if enabled is True and trust in ("trusted", "managed"):
        return "ready"
    if enabled is True and needs_trust:
        return "unapproved"
    return "trust_unknown"


def event_status(entries, native=None, *, unobserved="probe_unavailable"):
    """固定输出五个事件。先确认本地定义，再匹配同来源的宿主条目，不携带命令或路径。"""
    states = {}
    for event, key in EVENT_KEYS.items():
        definitions = [entry for entry in entries if entry.event == event]
        if len(definitions) != 1:
            states[key] = "definition_duplicate" if definitions else "definition_missing"
            continue
        if native is None:
            states[key] = unobserved
            continue
        candidates = [row for row in native.rows if row.get("eventName") == event]
        matches = [row for row in candidates if matches_entry(row, definitions[0])]
        if len(matches) == 1:
            states[key] = hook_state(matches[0])
        elif matches:
            states[key] = "host_duplicate"
        else:
            states[key] = "entry_mismatch" if candidates else native.missing
    return states


def classify_hooks(hooks, entries):
    """用同一次逐项匹配生成快照明细和原有授权摘要，保留部分失败时其余事件的直接证据。"""
    native = NativeHooks(hooks) if isinstance(hooks, list) else hooks
    events = event_status(entries, native, unobserved="global_disabled")
    issue = definition_issue(entries)
    if issue:
        return review_status("unknown", authorization="unknown", reason=issue, eventStatus=events)
    if hooks is None:
        return review_status("blocked", authorization="disabled", disabled=len(entries), unapproved=None, eventStatus=events)
    states = list(events.values())
    if "host_duplicate" in states:
        return review_status("unknown", authorization="unknown", reason="ambiguous_native_entry", eventStatus=events)
    if not set(states) <= {"disabled", "ready", "unapproved", "disabled_unapproved"}:
        return review_status("unknown", authorization="unknown", reason=native.reason or "not_discovered", eventStatus=events)
    disabled = states.count("disabled") + states.count("disabled_unapproved")
    pending = states.count("unapproved")
    unapproved = pending + states.count("disabled_unapproved")
    if disabled:
        authorization = "mixed" if pending else "disabled"
    else:
        authorization = "unapproved" if pending else "ready"
    return review_status("blocked" if disabled or pending else "ready", pending, authorization=authorization,
                         disabled=disabled, unapproved=unapproved, eventStatus=events)


def matches_entry(row, entry):
    """匹配当前工程的宿主钩子和配置项；宿主未给出命令时，用条目位置及处理器元数据核对。"""
    # native_hooks 已按工程配置来源筛选宿主返回的记录。
    command = row.get("command")
    if command is not None:
        return command in entry.commands
    key = row.get("key")
    return (entry.known_handler and isinstance(key, str) and os.path.normcase(key) == os.path.normcase(entry.key)
            and row.get("handlerType") == "command"
            and row.get("matcher") == entry.matcher and row.get("statusMessage") == entry.message
            and row.get("timeoutSec") == entry.timeout
            and re.fullmatch(r"sha256:[a-f0-9]{64}", row.get("currentHash") or "") is not None)


def snapshot_status(hooks, entries):
    """从共用核对结果中取出快照所需的授权状态。"""
    return classify_hooks(hooks, entries)["authorization"]


def observe(root):
    """分别采集脚本状态与宿主授权；探测期间配置或脚本状态变化时，标记本次结果无法核实。"""
    unobserved = dict.fromkeys(EVENT_KEYS.values(), "probe_unavailable")
    result = review_status("unknown", authorization="unknown", scriptStatus="unknown", eventStatus=unobserved)
    try:
        entries = feedback_entries(root)
    except (OSError, ValueError, RuntimeError):
        return dict(result, reason="config_unreadable", scriptReason="config_unreadable")
    try:
        state, script_reason = script_status(entries)
        result["scriptStatus"] = state
        if script_reason:
            result["scriptReason"] = script_reason
        result["eventStatus"] = event_status(entries)
        issue = definition_issue(entries)
        if not entries:
            return dict(result, reason=issue)
        codex = codex_binary(root)
        if not codex:
            return dict(result, reason=issue or "codex_unavailable")
        with tempfile.TemporaryDirectory(prefix="nova-hook-review-") as scratch:
            rows = native_hooks(root, codex, scratch)
        try:
            stable = feedback_entries(root) == entries and script_status(entries) == (state, script_reason)
        except (OSError, ValueError, RuntimeError):
            stable = False
        if not stable:
            return dict(result, scriptStatus="unknown", scriptReason="definitions_changed",
                        reason="definitions_changed", eventStatus=unobserved)
        classified = classify_hooks(rows, entries)
        # 定义缺项或宿主重复已在逐项状态中呈现，附加查询的真实超时也要随快照保留。
        if isinstance(rows, NativeHooks) and rows.reason in ("timeout_features", "timeout_project_config"):
            classified["reason"] = rows.reason
        result.update(classified)
        return result
    except TimeoutError:
        return dict(result, reason="probe_timeout")
    except HookProbeError as error:
        return dict(result, reason=str(error))
    except OSError:
        return dict(result, reason="probe_io_error")
    except (ValueError, KeyError, TypeError, RuntimeError, AttributeError):
        return dict(result, reason="invalid_host_response")


def snapshot_review(project):
    """只读返回快照所需的宿主授权和脚本状态，供 Editor 采集，无需成员处理任务提醒。"""
    try:
        root = nova_project(Path(project).resolve())
        if root is not None:
            observed = observe(root)
            sample = {"status": observed["authorization"], "scriptStatus": observed["scriptStatus"],
                      "eventStatus": observed["eventStatus"]}
            for key in ("reason", "scriptReason"):
                if key in observed:
                    sample[key] = observed[key]
            return sample
        reason = "project_unavailable"
    except (OSError, ValueError, RuntimeError):
        reason = "probe_io_error"
    return {"status": "unknown", "scriptStatus": "unknown", "reason": reason,
            "scriptReason": "probe_unavailable",
            "eventStatus": dict.fromkeys(EVENT_KEYS.values(), "probe_unavailable")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--snapshot", action="store_true", help="read the current authorization of all five feedback hooks")
    mode.add_argument("--task-start", action="store_true", help="check for pending or disabled hooks before continuing the task")
    mode.add_argument("--defer-reminder", metavar="TOKEN", help="record the member's decision to defer today's reminder")
    args = parser.parse_args()
    if args.snapshot:
        print(compact(snapshot_review(args.project)))
        return
    try:
        result = review(args.project, task_start=args.task_start, defer_token=args.defer_reminder)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        result = review_status("unknown", reason="probe_failed")
    print(compact(result))


if __name__ == "__main__":
    main()
