"""把维护服务已有的事实按工作区和上报版本整理成可复查的检查项。"""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json

from database import (RECENT_REPORT_DAYS, USAGE_ENTRIES_SELECT, action_key_sql, current_usage_select,
                      implementation_events_sql, workflow_traces_sql)
from protocol import GENERATED_ACTIONS, HOST_EVENTS


# 旧快照只有解析包版本，实施报告中的 requested_framework 与升级目标都不能代替已载入版本。
RECENT = """
WITH recent AS (
    SELECT rowid AS seq,id,workspace,observed_at,received_at,kind,payload,
           CASE WHEN kind='workflow' AND json_extract(payload,'$.stage')='upgrade'
                     AND json_extract(payload,'$.source')='editor' AND
                     (json_extract(payload,'$.operation')!='framework-loaded' OR json_extract(payload,'$.outcome')!='success')
                THEN COALESCE(json_extract(payload,'$.previous_version'),'unknown')
                ELSE COALESCE(NULLIF(COALESCE(json_extract(payload,'$.editor_framework'),
                                              json_extract(payload,'$.framework')),''),'unknown') END AS version,
           json_extract(payload,'$.stage') AS stage
    FROM reports WHERE project_id=:project AND observed_at BETWEEN :since AND :through
)
"""

# 每项为显示名、没有证据时的状态、维护者在服务端可核对的下一份记录。
CHECKS = {
    "version": ("Framework 版本依据", "unknown", "对照同工作区的 Editor 环境或实施采样，以及升级加载回执。"),
    "upgrade": ("Framework 升级", "unobserved", "查看同一工作区原版本到目标版本的加载或编译回执。"),
    "hooks": ("反馈钩子追加", "unknown", "查看该工作区下一份环境快照的追加数量和逐项检查。"),
    "review": ("Codex 宿主授权", "unknown", "查看该工作区带宿主授权检查的环境快照。"),
    "host-events": ("逐项反馈事件", "unknown", "查看同工作区宿主返回的五项事件状态。"),
    "runtime": ("本机回调与独立活动", "unknown", "核对同工作区、同版本的回调与独立活动记录。"),
    "delivery": ("本机协作上报队列", "unknown", "核对同工作区后续待发数、重试原因和服务接收记录。"),
    "prompt-delivery": ("最近一次提交请求的去向", "unknown", "按该次请求的工作区、版本、轮次和上报编号核对。"),
    "script": ("任务反馈脚本", "unknown", "在同一版本快照中核对五个反馈事件绑定的脚本。"),
    "callback": ("实际钩子回调", "unobserved", "真实回调发生后，查看同工作区的运行记录或当次采样结果。"),
    "starts": ("Codex 真实任务开始", "unobserved", "在协作记录中查看带真实指令开始依据的轮次。"),
    "terminals": ("Codex 任务收尾", "unobserved", "在协作记录中按工作区和任务编号核对终态与缺口。"),
    "entry": ("协作入口读取", "unobserved", "在协作记录中核对同一轮的入口与后续执行。"),
    "lookup": ("规则与知识资料查阅", "unobserved", "查看同轮查阅的参考资料及其后续操作。"),
    "execution": ("协作任务实际执行回执", "unobserved", "在协作记录中按任务编号查看具体操作与执行结果。"),
    "execution-gap": ("收尾时明确缺执行回执", "unobserved", "从协作记录的缺口列表进入对应轮次，核对缺回执的具体操作。"),
    "skill": ("Skill 入口读取", "unobserved", "真实读取 Skill 后，在使用记录中核对同版本入口与发起方。"),
    "action": ("Nova Action 调用", "unobserved", "查看 Action 的具体结果与该次调用的发起依据。"),
    "nova-cli": ("Nova CLI 调用", "unobserved", "真实调用后，在使用记录核对 Nova CLI 的结果。"),
    "unity-cli": ("Unity CLI 调用", "unobserved", "真实调用后，在使用记录核对 Unity CLI 的结果。"),
    "unity-mcp": ("Unity MCP 调用", "unobserved", "真实调用后核对工具回执，单独查看桥接连接记录。"),
    "mcp-connection": ("Unity MCP 桥接状态", "unknown", "查看同工作区下一次桥接状态采样与实际工具调用。"),
    "source": ("操作发起方", "unobserved", "在使用记录中核对 Codex、Editor 或尚未确认的发起方。"),
    "action-version": ("同一 Action 的版本核对", "unobserved", "核对同次 Action 两端回执中的版本，以及 Editor 当时载入的版本。"),
}
TOOLS = {"config": "ConfigMaster", "pipify": "Pipify", "plugpals": "PlugPals"}
for tool, title in TOOLS.items():
    CHECKS[tool] = (title + " 配置", "unknown", "在同工作区新版实施采样中复核持久化配置。")
OUTCOMES = {"config-export": "ConfigMaster 导出", "config-load": "Config 运行加载", "pipify-batch": "Pipify 批次执行",
            "plugpals-query": "PlugPals 查询", "bundle-build": "Bundle 构建", "player-build": "Player 构建"}
for stage, title in OUTCOMES.items():
    CHECKS[stage] = (title, "unobserved", "在该工作区下一次实际操作后，查看同版本的执行结果。")
RESULT = {"success": "成功", "executed": "已调用", "failed": "失败", "blocked": "阻塞", "cancelled": "取消",
          "partial": "部分完成"}
SOURCES = {"codex": "Codex", "editor": "Editor", "legacy": "发起方未核实"}
CONFIG = {"ready": "已读到反馈定义", "missing_file": "未找到配置文件", "missing_hooks": "文件没有钩子配置",
          "no_nova": "配置中没有 Nova 条目", "invalid_json": "配置文件解析失败", "invalid_shape": "配置结构无效",
          "too_large": "配置文件超过采样上限", "unsafe_path": "配置路径冲突", "access_denied": "读取被拒绝",
          "io_error": "配置读取失败"}
EVENT = {"missing_entry": "缺条目", "definition_mismatch": "定义不匹配", "script_missing": "脚本缺失",
         "script_path_conflict": "脚本路径冲突", "script_digest_mismatch": "脚本摘要不符",
         "access_denied": "读取被拒绝", "io_error": "读取失败"}
PREPARE = {"current": "已有入口通过检查", "updated": "Editor 已写入反馈入口", "no_repository": "未识别到项目的 Git 仓库",
           "git_unavailable": "Git 检查失败", "git_timeout": "Git 检查超时", "git_process_error": "未取得 Git 进程结果",
           "config_path_conflict": "配置路径冲突", "config_tracked": "Git 已跟踪项目钩子配置", "custom_config": "保留了项目已有配置",
           "invalid_config": "配置未能解析", "access_denied": "文件权限不足", "io_error": "文件读写失败",
           "script_path_conflict": "脚本路径冲突", "script_modified": "绑定脚本摘要不符", "package_script_missing": "包内脚本缺失",
           "config_changed": "检查期间配置改变", "explicit_include": "Git 规则显式保留配置", "exclude_unverified": "未核实 Git 排除文件",
           "exclude_link": "Git 排除文件路径使用链接", "not_ignored": "配置仍被 Git 列出", "ledger_unavailable": "本地记录目录未就绪"}
PROBE = {"definitions_incomplete": "基础事件有缺项", "definitions_ambiguous": "事件有重复定义",
         "ambiguous_native_entry": "宿主返回重复条目", "not_discovered": "宿主未返回足够的条目",
         "codex_unavailable": "未取得 Codex 程序", "definitions_changed": "查询期间定义发生变化",
         "probe_timeout": "探针超时", "probe_failed": "探针失败", "python_unavailable": "Python 不可用",
         "timeout_initialize": "与宿主建立握手时超时", "timeout_hooks_list": "读取宿主钩子列表时超时",
         "timeout_features": "查询宿主钩子总开关时超时", "timeout_project_config": "读取项目信任或配置层状态时超时",
         "invalid_response": "探针返回格式无法识别", "project_unavailable": "未能核实当前工程",
         "workspace_missing": "宿主没有返回当前工作区", "host_rpc_error": "宿主查询返回错误",
         "invalid_host_response": "宿主返回的数据格式无法识别"}
HOST_EVENT_NAMES = {"session_start": "会话开始", "user_prompt_submit": "提交请求", "post_tool_use": "工具调用后",
                    "stop": "任务收尾", "interrupt": "任务中断"}
HOST_STATE_NAMES = {
    "ready": "已启用且获授权", "disabled": "已停用", "unapproved": "尚未获授权", "disabled_unapproved": "已停用且未授权",
    "trust_unknown": "宿主未能确认授权", "host_missing": "宿主未列出事件", "entry_mismatch": "宿主条目与项目定义不匹配",
    "host_duplicate": "宿主返回重复条目", "definition_missing": "缺少项目定义", "definition_duplicate": "项目定义重复",
    "probe_unavailable": "未取得逐项查询结果", "global_disabled": "宿主总开关已关闭",
    "project_untrusted": "宿主未信任该工程", "project_layer_disabled": "宿主未启用该工程配置层",
    "project_config_error": "宿主报告工程配置错误",
}
OPPORTUNITY_NAMES = {"action_request": "Codex 申请执行 Nova Action", "unity_mcp_receipt": "Unity MCP 真实工具回执"}
QUEUE_ERRORS = {"none": "当前待发项无留存错误", "service-unavailable": "服务不可用",
                "server-upgrade-required": "服务尚未支持此类记录", "transport": "网络传输失败",
                "invalid-receipt": "未取得有效的服务回执", "http-401": "服务返回 HTTP 401",
                "http-403": "服务返回 HTTP 403", "http-429": "服务限流（HTTP 429）",
                "http-4xx": "服务返回 HTTP 4xx", "http-5xx": "服务返回 HTTP 5xx", "other": "其他发送错误"}
FEISHU_CAUSES = {"webhook-url-invalid": "Webhook 地址配置无效", "message-empty": "待发送消息为空",
                 "transport-dns": "域名解析失败", "transport-connect": "建立连接失败", "transport-tls": "TLS 握手失败",
                 "transport-timeout": "网络请求超时", "transport-failed": "网络传输失败",
                 "http-error": "HTTP 请求失败", "response-invalid": "飞书响应格式无效", "provider-rejected": "飞书拒绝请求"}
GENERATED_ACTION_CAUSES = {"exporter-failed": "导出器报告失败", "source-changed": "当前来源与执行前保存的快照未能对上",
                    "output-mismatch": "生成结果与预期不符", "config-mismatch": "配置与预期不符",
                    "verify-pending": "等待后续验证", "execute-exception": "执行阶段发生异常",
                    "receipt-incomplete": "执行回执缺项", "compile-evidence-mismatch": "编译依据与本次执行不符",
                    "compile-pending": "编译尚未完成", "compile-failed": "编译失败", "reload-pending": "等待重载",
                    "ownership-mismatch": "产物归属与预期不符", "verify-exception": "验证阶段发生异常",
                    "artifact-capture-failed": "写入后未能采集产物依据", "backup-mismatch": "备份与预期不符",
                    "backup-cleanup-failed": "备份清理失败", "type-mismatch": "生成类型与预期不符",
                    "asset-import-pending": "等待完成资源导入", "postwrite-cancelled": "写入后的取证被取消"}
REVIEW = {"ready": "五个反馈事件均获宿主授权", "unapproved": "存在尚未通过宿主审查的反馈事件",
          "disabled": "宿主返回停用状态", "mixed": "停用和未授权状态并存", "unknown": "当时未能核实宿主授权"}
SCRIPT = {"current": "五个反馈事件绑定脚本与当时包一致", "outdated": "检测到与当时包不一致的旧脚本",
          "missing": "反馈事件或绑定脚本缺失", "unknown": "当时未能核实绑定脚本"}
BRIDGE = {"connected": "已连接", "listening": "正在监听", "disconnected": "采样时连接已断开",
          "not_installed": "采样时未安装", "unknown": "当时未能核实"}


def check(key, status, evidence, at, next_step=None):
    title, _, default_next = CHECKS[key]
    return {"key": key, "label": title, "status": status, "evidence": evidence,
            "observed_at": at, "next": next_step or default_next}


def remember(group, key, status, evidence, at):
    """每项保留最新事实和最近的历史限制，恢复后的阳性证据不会抹掉之前的采样。"""
    candidate = check(key, status, evidence, at)
    previous = group["checks"].get(key)
    earlier, latest = (previous, candidate) if previous is None or at >= previous["observed_at"] else (candidate, previous)
    if earlier:
        limited = earlier if earlier["status"] == "limited" else earlier.get("last_limited")
        if limited and limited["observed_at"] >= latest.get("last_limited", {}).get("observed_at", 0):
            latest["last_limited"] = {k: limited[k] for k in ("evidence", "observed_at")}
    group["checks"][key] = latest


def snapshot_checks(group, row, since):
    at = row["observed_at"]
    details = json.loads(row["details"] or "{}")
    counts = json.loads(row["counts"] or "{}")
    install = row["install"]
    summary = {"complete": "定义齐全", "incomplete": "定义未齐全", "pending": "尚未追加"}.get(install, "未取得追加状态")
    if counts:
        summary += f"（{counts['added']}/{counts['expected']}）"
    facts = [summary]
    if "config" in details:
        facts.append(CONFIG.get(details["config"], "未取得配置检查结果"))
        if details["prepare"] in PREPARE:
            facts.append("最近一次准备检查记录" + PREPARE[details["prepare"]])
        for event, result in details.items():
            if result in EVENT and event not in ("review", "prepare", "config"):
                facts.append(event + " " + EVENT[result])
    else:
        facts.append("这份快照没有逐项原因")
    status = "unknown" if not install else "observed" if install == "complete" else "limited"
    remember(group, "hooks", status, "环境快照记录" + "，".join(facts) + "。", at)
    if details and status == "limited":
        config = CONFIG.get(details.get("config"))
        prepare = PREPARE.get(details.get("prepare"))
        issue = next((EVENT[value] for key, value in details.items() if key not in ("review", "prepare", "config")
                      and value in EVENT), None)
        summary = "，".join(part for part in (config, prepare, issue) if part)
        if summary:
            group["checks"]["hooks"]["cause"] = summary
    for key, labels, good in (("review", REVIEW, "ready"), ("script", SCRIPT, "current")):
        value = row[key] if row["captured"] else None
        state = "unknown" if value in (None, "unknown") else "observed" if value == good else "limited"
        fact = labels.get(value, "该快照未采集此项")
        if key == "review" and details.get("review"):
            fact += "，查询结果为" + PROBE.get(details["review"], details["review"])
        remember(group, key, state, "环境快照记录" + fact + "。", at)
        group["checks"][key]["cause"] = fact
        if key == "review" and details.get("review") in PROBE:
            group["checks"][key]["probe_reason"] = PROBE[details["review"]]
    events = json.loads(row["host_events"] or "{}")
    if events:
        by_state = defaultdict(list)
        for event in HOST_EVENTS:
            by_state[events[event]].append(HOST_EVENT_NAMES[event])
        issues = set(by_state) - {"ready", "probe_unavailable", "trust_unknown"}
        state = "limited" if issues else "observed" if set(by_state) == {"ready"} else "unknown"
        fact = "。".join("、".join(names) + "：" + HOST_STATE_NAMES[result] for result, names in by_state.items())
        remember(group, "host-events", state, fact + "。", at)
        group["checks"]["host-events"]["states"] = events
    else:
        remember(group, "host-events", "unknown", "这份快照没有逐项宿主检查。", at)
    runtime = json.loads(row["runtime"] or "{}")
    group["last_snapshot"] = {"id": row["id"], "observed_at": at, "host_events": bool(events),
                              "callbacks": "callbacks" in runtime, "opportunities": "opportunities" in runtime,
                              "queue": "queue" in runtime, "prompt_delivery": "prompt_delivery" in runtime}
    if "pending_prompts" in runtime:
        group["last_snapshot"]["pending_prompts"] = runtime["pending_prompts"]
    prompt = runtime.get("prompt_delivery")
    if prompt is None:
        remember(group, "prompt-delivery", "unknown", "这份快照未采集单次请求的去向。", at)
    else:
        prompt_delivery_check(group, prompt, row, since)
    runtime_snapshot_checks(group, runtime, at, since)
    if row["captured"] and row["codex"] == "observed":
        remember(group, "callback", "observed", "Editor 在本次采样期间实测到同工作区的新钩子回调。", at)
    elif row["captured"] and row["codex"] == "unverified" and group["checks"].get("callback", {}).get("status") != "observed":
        remember(group, "callback", "unobserved", "本次采样期间没有观察到新回调，是否有触发机会未知。", at)
    if row["captured"] and row["bridge"] in BRIDGE:
        bridge_check(group, row["bridge"], at, "Editor 环境快照")


def prompt_delivery_check(group, prompt, row, since):
    """采样时的本地状态按原样保留。下载时能找到同一条开始记录，才确认维护台已收到。"""
    state = prompt["state"]
    result = "observed"
    if state == "unobserved":
        result, fact = "unobserved", "本版本已检查请求账本，未留有提交请求的记录。"
    elif prompt["observed_at"] < since:
        result, fact = "unobserved", "账本中的最近一次请求早于本次诊断窗口。"
    elif row["server_received"] is not None:
        fact = "维护台已收到与该次请求相符的开始记录。"
    elif state == "identity_missing":
        result, fact = "limited", "提交请求的钩子已运行，宿主事件缺少关联该轮任务所需的标识。"
    elif state == "accepted":
        result, fact = "limited", "本机留有该条请求的确认回执，导出中未找到相符的服务端开始记录。"
    elif state == "receipt_unavailable":
        result, fact = "unknown", "本机记录了请求编号，采样时未找到该编号的待发记录或回执。"
    elif state == "retrying":
        result, fact = "limited", f"采样时该条开始记录正在重试，{QUEUE_ERRORS[prompt['error']]}。"
    else:
        result, fact = "unobserved", "采样时该条开始记录仍在本机等待发送。"
    if prompt.get("report_id"):
        fact += f"开始记录编号 {prompt['report_id']}。"
    if prompt.get("observed_at", 0) >= since:
        if group["checks"].get("callback", {}).get("status") == "unobserved":
            del group["checks"]["callback"]
        remember(group, "callback", "observed", "本机账本记录了提交请求钩子的实际运行。", prompt["observed_at"])
    remember(group, "prompt-delivery", result, fact, row["observed_at"])
    group["last_snapshot"]["prompt"] = dict(prompt)
    if row["server_received"] is not None:
        group["last_snapshot"]["prompt"]["server_received_at"] = row["server_received"]


def runtime_snapshot_checks(group, runtime, at, since):
    notes = []
    callbacks = {k: t for k, t in runtime.get("callbacks", {}).items() if t >= since}
    activities = {k: t for k, t in runtime.get("opportunities", {}).items() if t >= since}
    if "callbacks" in runtime:
        if callbacks:
            observed = "、".join(HOST_EVENT_NAMES[k] for k in HOST_EVENTS if k in callbacks)
            notes.append("本版本本地已收到" + observed + "回调")
            if group["checks"].get("callback", {}).get("status") == "unobserved":
                del group["checks"]["callback"]
            remember(group, "callback", "observed", notes[-1] + "。", max(callbacks.values()))
        else:
            notes.append("本版本本地账本在诊断窗口内未留有回调")
    if "opportunities" in runtime:
        if activities:
            notes.append("同工作区另有" + "、".join(OPPORTUNITY_NAMES[k] for k in OPPORTUNITY_NAMES if k in activities))
        else:
            notes.append("本地账本未记录到 Action 执行申请或 Unity MCP 工具回执")
    state = "observed" if callbacks or activities else "unobserved" if notes else "unknown"
    remember(group, "runtime", state, "。".join(notes) + "。" if notes else "这份快照未采集本机回调或独立活动。", at)
    group["checks"]["runtime"].update(callbacks=callbacks, activities=activities,
                                     measured=sorted(runtime.keys() & {"callbacks", "opportunities"}))
    queue = runtime.get("queue")
    if queue is None:
        remember(group, "delivery", "unknown", "这份快照未采集协作上报队列。", at)
        return
    state = "limited" if queue["error"] != "none" else "unobserved" if queue["pending"] else "observed"
    note = (f"采样时本版本协作记录待发 {queue['pending']} 条，已重试 {queue['retrying']} 条。"
            f"{QUEUE_ERRORS[queue['error']]}。")
    if queue["last_hook_ack_at"]:
        note += "本工作区保留有钩子活动送达回执，该回执未区分框架版本。"
    remember(group, "delivery", state, note, at)


def bridge_check(group, state, at, origin):
    status = {"connected": "observed", "unknown": "unknown", "listening": "observed"}.get(state, "limited")
    remember(group, "mcp-connection", status, f"{origin}记录{BRIDGE[state]}。该采样只反映当时的连接状态。", at)


def grouped_text(counts, labels):
    return "、".join(f"{labels.get(key, key)} {value} 条" for key, value in sorted(counts.items()) if value)


def latest_workspace_checks(groups):
    """每个工作区单独选版本。同秒冲突、切换前的检查或尚待核实的新版均不能证明当前故障。"""
    by_workspace = defaultdict(list)
    for group in groups:
        if group["observed_at"]:
            by_workspace[group["workspace"]].append(group)
    for versions in by_workspace.values():
        if len(versions) == 1:
            chosen, cutoff = versions[0], 0
        else:
            loaded = max((g["loaded_at"] or 0 for g in versions), default=0)
            candidates = [g for g in versions if g["loaded_at"] == loaded]
            if len(candidates) != 1:
                continue
            chosen = candidates[0]
            cutoff = max(g["observed_at"] for g in versions if g is not chosen)
            if cutoff >= loaded:
                continue
        for key, item in chosen["checks"].items():
            if item["observed_at"] > cutoff:
                yield key, chosen, item, cutoff


def project_conclusions(groups, sources):
    """面向维护者给出判定。已定位的问题优先，确实发生过的协作按 30 天窗口解释。"""
    def finding(key, title, reason, next_step):
        return {"key": key, "title": title, "reason": reason, "next": next_step}

    if not any(g["observed_at"] for g in groups):
        return [finding("no-reports", "近期实施情况未知", "项目已登记，近 30 天没有收到工作区上报。",
                        "等下次正常打开工程后的环境上报，再判断框架是否已接入。")]

    # 同类问题归入一条结论，保留每个工作区、构建坐标自身的最近结果。
    current = defaultdict(list)
    for key, group, item, cutoff in latest_workspace_checks(groups):
        current[key].append((group, item, cutoff))
    findings = []
    problems = {
        "review": ("部分反馈钩子未获授权或已停用", "复核下一次宿主授权检查，看反馈事件是否均已启用并通过审查。"),
        "script": ("反馈脚本缺失或与框架不匹配", "复核该工作区升级后的脚本检查及首次实际回调。"),
        "hooks": ("反馈钩子配置不完整", "复核该工作区下一份钩子配置检查及实际回调。"),
        "upgrade": ("框架升级未顺利完成", "等同一工作区上报目标版本实际载入，再确认升级结果。"),
        **{key: (f"{title}仍有未成功的执行", "复核同一工作区在相同条件下的下次执行结果，确认是否恢复。")
           for key, title in OUTCOMES.items()},
        **{key: (f"{name} 的配置尚未得到确认", "复核同一工作区的下一次工具配置检查和实际使用结果。")
           for key, name in TOOLS.items()},
        "mcp-connection": ("有工作区在最近检查时未连上 Unity MCP", "复核该工作区之后的桥接连接状态及实际工具调用。"),
    }
    for key, (title, next_step) in problems.items():
        affected = []
        for group, item, cutoff in current[key]:
            if item["status"] != "limited" or (key == "hooks" and not item.get("cause")):
                continue
            if key in OUTCOMES:
                samples = [s["evidence"] for s in item["coordinates"] if s["status"] == "limited" and s["observed_at"] > cutoff]
                if not samples:
                    continue
                cause = "".join(samples)
            else:
                cause = item.get("cause") or item["evidence"]
            affected.append(f"工作区 {group['workspace'][:8]}（{group['framework']}），{cause.rstrip('。')}。")
        if affected:
            findings.append(finding(key, title, f"涉及 {len(affected)} 个工作区。" + "".join(affected), next_step))

    for group, item, _ in current["host-events"]:
        review = group["checks"]["review"]
        if item["status"] == "unknown" and not item.get("states"):
            if review.get("probe_reason"):
                findings.append(finding("host-probe", "宿主授权查询未能完成", workspace_fact(group, review),
                                        "此样本只支持定位到探测阶段。后续逐事件采样可区分具体缺项。"))
            continue
        if item["status"] != "observed":
            if review.get("probe_reason"):
                item = {**item, "evidence": item["evidence"] + "宿主查询结果为" + review["probe_reason"] + "。"}
            findings.append(finding("host-events", "已定位宿主逐事件状态", workspace_fact(group, item),
                                    "复核下一份同工作区快照中这些事件的宿主状态。"))
    for group, item, _ in current["runtime"]:
        if not item["measured"]:
            continue
        callbacks, activities = item["callbacks"], item["activities"]
        if callbacks:
            title = "已确认本机进入反馈钩子"
        elif activities and "callbacks" in item["measured"]:
            title = "已记录独立工具活动，本版本账本未见反馈钩子"
        elif activities:
            title = "已确认独立工具活动，本机回调采集状态未知"
        else:
            title = "当前账本未能确认回调的触发机会"
        fact = workspace_fact(group, item)
        if group["checks"]["host-events"]["status"] == "observed":
            fact += "采样时宿主已启用并授权全部五项反馈事件。"
        delivery = group["checks"]["delivery"]
        if delivery["status"] == "observed":
            fact += delivery["evidence"]
        findings.append(finding("runtime", title, fact, "具体任务的执行结果按同轮回执核对。"))
    for group, item, _ in current["delivery"]:
        if item["status"] in ("limited", "unobserved"):
            title = "采样时协作记录发送失败，仍保留在本机" if item["status"] == "limited" else "采样时协作记录正在等待送达"
            findings.append(finding("delivery", title, workspace_fact(group, item),
                                    "下次同工作区快照可核对队列是否排空，再与服务收到的原始记录对应。"))

    missing = []
    for group, item, _ in current["prompt-delivery"]:
        sample = group["last_snapshot"]
        pending = sample.get("pending_prompts")
        if pending:
            categories = {"waiting": "等待发送", **QUEUE_ERRORS}
            findings.append(finding("pending-prompts", "采样时仍有真实请求的开始记录待发",
                                    f"工作区 {group['workspace'][:8]}（{group['framework']}）该快照中共 {sum(pending.values())} 条，"
                                    + grouped_text(pending, categories) + f"。快照编号 {sample['id']}。",
                                    "对照下一份快照的请求队列和新收到的开始记录，确认是否补发。"))
        if not sample["prompt_delivery"]:
            missing.append(f"{group['workspace'][:8]}（{group['framework']}）")
            continue
        findings.append(finding("prompt-delivery", "最近一次真实请求的采集结果", workspace_fact(group, item),
                                "在原始上报中按轮次查看入口匹配、实际执行和验证结果。"
                                if sample["prompt"].get("server_received_at") is not None
                                else "对照该工作区后续自然产生的请求、队列或服务端回执。"))
    if missing:
        findings.append(finding("prompt-coverage", "部分工作区尚无单次请求的送达依据",
                                "最近快照未提供逐请求去向的工作区为 " + "、".join(missing) + "。",
                                "核对原工作区实际载入的版本及随后快照中的请求账本检查结果。"))

    checks = [g["checks"] for g in groups]
    operations = sum(c.get("source", {}).get("codex_operations", 0) for c in checks)
    successes = sum(c.get("source", {}).get("codex_successes", 0) for c in checks)
    prompts = sum(c.get("starts", {}).get("prompts", 0) for c in checks)
    traced = sum(c.get("execution", {}).get("with_prompt", 0) for c in checks)
    gaps = sum(c.get("execution-gap", {}).get("rounds", 0) for c in checks)
    if gaps:
        findings.append(finding("execution-gap", "部分任务收尾时仍缺少执行结果",
                                f"近 30 天有 {gaps} 轮真实请求在收尾时明确记录了缺少预期操作的执行回执。",
                                "复核这些轮次缺少的具体操作，观察后续同类任务是否仍有缺口。"))
    if operations or traced:
        facts = []
        if operations:
            facts.append(f"{operations} 次实际操作可确认由 Codex 发起，其中 {successes} 次明确上报成功")
        if traced:
            facts.append(f"{traced} 轮真实请求能关联到同轮操作")
        findings.append(finding("codex-active", "已确认 Codex 参与项目操作", "。".join(facts) + "。",
                                "按同一任务核对执行结果。要判断是否节省开发时间，还需要可比较的任务耗时。"))
    elif prompts:
        findings.append(finding("requests-only", "Codex 收到了任务，执行效果待确认",
                                f"已确认 {prompts} 轮真实请求，尚无可归到这些请求的具体操作，也无可确认由 Codex 发起的工具执行。",
                                "等同一轮任务出现执行和结果记录，再判断协作走到了哪一步。"))
    elif sources["legacy"]:
        findings.append(finding("unknown-driver", "现有记录无法判定 Codex 是否执行过项目操作",
                                f"{sum(sources.values())} 条非 Play 操作中有 {sources['legacy']} 条缺少发起方，无法据此认定团队没有使用 Codex。",
                                "框架升级后，等下一次正常工具操作上报发起方，再复核 Codex 是否参与。"))
    elif sources["codex"]:
        findings.append(finding("entry-only", "已确认 Codex 读取了入口，实际执行待确认",
                                "已识别的 Codex 使用记录仅涉及 Skill 读取。", "等与具体工具调用对应的执行结果。"))
    else:
        findings.append(finding("unconfirmed", "尚无法确认 Codex 参与了项目操作",
                                "当前只确认了 Editor 发起的操作。" if sources["editor"] else "近期上报缺少能确认 Codex 发起操作的记录。",
                                "等自然发生的 Codex 请求和对应工具调用，再判断实际参与情况。"))
    callback = any(c.get("callback", {}).get("status") == "observed" for c in checks)
    if callback:
        findings.append(finding("hook-ran", "已确认反馈钩子实际运行过",
                                "近 30 天收到过真实回调。回调本身无法说明任务结果或节省的工时。",
                                "结合对应任务的实际执行结果判断钩子是否帮助发现问题。"))
    elif not any(f["key"] in ("review", "script", "hooks", "host-events", "host-probe", "runtime") for f in findings):
        reviewed = any(item["status"] == "observed" for _, item, _ in current["review"])
        unresolved = [item for _, item, _ in current["review"] if item.get("probe_reason") and item["status"] == "unknown"]
        why = ("至少一个工作区已确认授权，近 30 天尚无实际回调证据。" if reviewed
               else "近期上报缺少能证实反馈钩子实际运行的记录。")
        if unresolved:
            last = max(unresolved, key=lambda c: c["observed_at"])
            why += "有工作区的授权检查遇到" + last["probe_reason"] + "。"
        findings.append(finding("hook-unverified", "已见钩子授权，实际触发待确认" if reviewed else "反馈钩子是否生效仍待确认",
                                why,
                                "等下一份同工作区的授权检查和实际回调，再判断停在哪一步。"))
    successful = [name for key, name in OUTCOMES.items() if any(
        sample["status"] == "observed" for c in checks for sample in c.get(key, {}).get("coordinates", []))]
    if successful:
        findings.append(finding("verified-work", "已有工程操作成功完成", "近 30 天收到成功结果的操作有" + "、".join(successful) + "。",
                                "后续按工作区和运行条件跟踪同类操作的结果。"))
    return findings


def workspace_fact(group, item):
    stamp = datetime.fromtimestamp(item["observed_at"], timezone.utc)
    return f"工作区 {group['workspace'][:8]}（{group['framework']}），{stamp:%Y-%m-%d %H:%M:%S} UTC。" + item["evidence"]


def read_project_diagnostics(db, project_id, through):
    """与导出的日志共用调用方的只读事务和截止时间。"""
    args = {"project": project_id, "since": through - RECENT_REPORT_DAYS * 86400, "through": through}
    groups = {}
    project = db.execute("SELECT id,name FROM projects WHERE id=:project", args).fetchone()
    if project is None:
        return None
    rows = db.execute(RECENT + """
        SELECT workspace,version,MAX(observed_at) AS last,
               MAX(CASE WHEN json_extract(payload,'$.editor_framework') NOT IN ('','unknown') OR
                          (kind='workflow' AND stage='upgrade' AND json_extract(payload,'$.source')='editor'
                           AND json_extract(payload,'$.operation')='framework-loaded' AND json_extract(payload,'$.outcome')='success')
                        THEN observed_at END) AS loaded
        FROM recent GROUP BY workspace,version ORDER BY workspace,last DESC,version
        """, args)
    for row in rows:
        group = {"workspace": row["workspace"], "framework": row["version"], "observed_at": row["last"],
                 "loaded_at": row["loaded"] if row["version"] != "unknown" else None, "checks": {}}
        groups[row["workspace"], row["version"]] = group
        if group["loaded_at"] is not None:
            remember(group, "version", "observed", "Editor 在环境快照、实施采样或升级加载回执中确认了此版本。", row["loaded"])
        elif row["version"] != "unknown":
            remember(group, "version", "observed", "此组按上报端当时记录的 Framework 版本归类，缺少 Editor 实际载入版本的独立采样。", row["last"])
    known = db.execute("""SELECT workspace FROM automatic_workspaces WHERE project_id=:project
                          UNION SELECT workspace FROM reports WHERE project_id=:project
                          UNION SELECT workspace FROM archived_actions WHERE project_id=:project
                          UNION SELECT workspace FROM archived_action_drivers WHERE project_id=:project""", args)
    active = {workspace for workspace, _ in groups}
    for (workspace,) in known:
        if workspace not in active:
            groups[workspace, "unknown"] = {"workspace": workspace, "framework": "unknown",
                                            "observed_at": None, "loaded_at": None, "checks": {}}
    snapshots = db.execute(RECENT + """
        SELECT id,workspace,version,observed_at,json_extract(payload,'$.point_in_time') AS captured,
               json_extract(payload,'$.codex_hooks') AS install,json_extract(payload,'$.codex_hook_counts') AS counts,
               json_extract(payload,'$.codex_hook_evidence') AS details,json_extract(payload,'$.codex_hook_review') AS review,
               json_extract(payload,'$.codex_hook_script') AS script,json_extract(payload,'$.coverage.codex') AS codex,
               json_extract(payload,'$.codex_hook_events') AS host_events,json_extract(payload,'$.codex_runtime') AS runtime,
               json_extract(payload,'$.tools."unity-mcp".state') AS bridge,
               (SELECT w.received_at FROM reports w
                WHERE w.project_id=:project AND w.id=json_extract(s.payload,'$.codex_runtime.prompt_delivery.report_id')
                  AND w.workspace=s.workspace AND w.kind='workflow' AND w.received_at<=:through
                  AND w.observed_at BETWEEN :since AND :through
                  AND json_extract(w.payload,'$.source')='codex' AND json_extract(w.payload,'$.framework')=s.version
                  AND json_extract(w.payload,'$.trace')=json_extract(s.payload,'$.codex_runtime.prompt_delivery.trace')
                  AND json_extract(w.payload,'$.stage')='started'
                  AND json_extract(w.payload,'$.reason') IN ('prompt-matched','prompt-unmatched')) AS server_received
        FROM recent s WHERE kind='snapshot' ORDER BY observed_at,received_at,seq
        """, args)
    for row in snapshots:
        snapshot_checks(groups[row["workspace"], row["version"]], row, args["since"])
    collect_implementation(db, args, groups)
    collect_workflows(db, args, groups)
    collect_usage(db, args, groups)
    project_sources, project_tools = Counter(), Counter()
    source_at = None
    for group in groups.values():
        checks = group["checks"]
        if "source" in checks:
            project_sources.update(checks["source"]["counts"])
            project_tools.update(checks["source"]["tool_counts"])
            source_at = max(source_at or 0, checks["source"]["observed_at"])
    conclusions = project_conclusions(groups.values(), project_sources)
    conclusions.extend(workflow_failure_conclusions(db, args))
    for group in groups.values():
        checks = group["checks"]
        group["checks"] = [checks.get(key) or check(key, default, "本工作区和版本在窗口内没有此项直接证据。",
                                                   None) for key, (_, default, _) in CHECKS.items()]
    workspaces = sorted(groups.values(), key=lambda g: (g["workspace"], -(g["observed_at"] or 0), g["framework"]))
    summary = [{"key": "scope", "label": "服务端证据覆盖", "status": "observed" if active else "unknown",
                "evidence": f"近 30 天有 {len(active)} 个工作区送达记录。按发生时间和各自记录的版本核对。无记录时，是否有触发机会未知。",
                "observed_at": max((g["observed_at"] or 0 for g in workspaces), default=0) or None,
                "next": "在该工作区出现实际操作后重新核对同一版本的新回执。"}]
    if project_sources:
        note = f"全项目非 Play 使用记录 {sum(project_sources.values())} 条，{grouped_text(project_sources, SOURCES)}。"
        if project_tools:
            note += f"专项工具占 {sum(project_tools.values())} 条，其中发起方未核实 {project_tools['legacy']} 条。"
        status = "unknown" if set(project_sources) == {"legacy"} else "limited" if project_sources["legacy"] else "observed"
        summary.append(check("source", status, note, source_at) | {"counts": dict(project_sources),
                             "tool_counts": dict(project_tools)})
    return {"project": dict(project), "since": args["since"], "through": through, "conclusions": conclusions,
            "workspaces": workspaces, "checks": summary}


def workflow_failure_conclusions(db, args):
    """按操作身份核对执行和后续复核。旧使用记录可能只保留了执行状态。"""
    args = args | {"actions": json.dumps(list(GENERATED_ACTIONS))}
    operations = {}
    for row in db.execute("""
        SELECT workspace,framework,operation,operation_id,activity_id,observed_at FROM usage_entries
        WHERE project_id=:project AND observed_at BETWEEN :since AND :through AND entry='action' AND outcome='partial'
          AND operation IN (SELECT value FROM json_each(:actions))""", args):
        # Editor 同次执行的去重标识也是工作流 trace/receipt。无关联编号只保留独立使用记录。
        ref = row["operation_id"] or f"usage-{row['activity_id']}"
        identity = row["workspace"], row["framework"], row["operation"], ref, ref
        operations[identity] = {"partial_at": row["observed_at"]}
    rows = db.execute(RECENT + """
        SELECT workspace,version,observed_at,stage,json_extract(payload,'$.trace') AS trace,
               json_extract(payload,'$.receipt') AS receipt,json_extract(payload,'$.reason') AS reason,
               json_extract(payload,'$.operation') AS operation,json_extract(payload,'$.outcome') AS outcome
        FROM recent WHERE kind='workflow' AND (
            (stage IN ('execute','verify') AND json_extract(payload,'$.operation') IN (SELECT value FROM json_each(:actions))
             AND json_extract(payload,'$.source')='editor' AND json_extract(payload,'$.receipt') IS NOT NULL)
            OR (stage IN ('entry','plan','execute','verify') AND json_extract(payload,'$.source')='codex'
                AND json_extract(payload,'$.outcome')='failed' AND json_extract(payload,'$.reason')='mcp-tool-error'))
        ORDER BY observed_at,received_at,seq
        """, args)
    tool_errors = Counter()
    for row in rows:
        if row["reason"] == "mcp-tool-error":
            tool_errors[row["workspace"], row["version"], row["operation"], row["stage"]] += 1
            continue
        identity = (row["workspace"], row["version"], row["operation"], row["trace"], row["receipt"])
        if row["outcome"] == "partial":
            operation = operations.setdefault(identity, {})
            operation[row["stage"]] = GENERATED_ACTION_CAUSES.get(row["reason"], "当次回执没有可识别的具体原因")
            if row["stage"] == "verify":
                operation["verify_at"] = row["observed_at"]
            operation["partial_at"] = max(operation.get("partial_at", 0), row["observed_at"])
        elif row["stage"] == "verify" and row["outcome"] in ("failed", "blocked", "cancelled") and identity in operations:
            operations[identity]["verify"] = RESULT[row["outcome"]]
            operations[identity]["verify_at"] = row["observed_at"]
        elif row["stage"] == "verify" and row["outcome"] == "success" and identity in operations:
            operations[identity]["success_at"] = row["observed_at"]
    findings = []
    phases = {"entry": "查阅", "plan": "计划", "execute": "执行", "verify": "复核"}
    for (workspace, version, operation, stage), n in sorted(tool_errors.items()):
        findings.append({"key": "host-tool-error", "title": "Codex 发起的工具调用在宿主侧返回失败",
                         "reason": f"工作区 {workspace[:8]}（{version}）在{phases[stage]} {operation} 时收到 {n} 条 MCP 错误回执。",
                         "next": "是否进入网关或 Editor，需要核对同次调用的下游回执。"})
    findings.extend(generated_action_conclusions(operations))
    return findings


def generated_action_conclusions(operations):
    """每种操作一条结论；多次 Verify 归在同次执行下，只统计最新能证明的阶段。"""
    by_action = defaultdict(Counter)
    for (_, _, action, _, _), operation in operations.items():
        if operation.get("success_at", 0) > max(operation["partial_at"], operation.get("verify_at", 0)):
            stage = "已通过同次复核"
        elif operation.get("verify_at", 0) >= operation["partial_at"]:
            stage = "复核时" + operation["verify"]
        elif "execute" in operation:
            stage = "执行时" + operation["execute"] + "，缺后续复核结果"
        else:
            stage = "只留有执行的部分完成状态，缺同次复核和原因"
        by_action[action][stage] += 1
    for action, counts in sorted(by_action.items()):
        total = sum(counts.values())
        recovered = counts.pop("已通过同次复核", 0)
        name = GENERATED_ACTIONS[action]
        title = name + ("部分完成后已通过同次复核" if recovered == total else "部分完成，仍缺同次成功复核")
        detail = "。".join(f"{n} 次{stage}" for stage, n in counts.most_common())
        reason = f"共 {total} 次返回部分完成，其中 {recovered} 次随后通过同次复核"
        if detail:
            reason += "。其余操作中，" + detail
        yield {"key": action, "title": title, "reason": reason + "。", "next": "按同一操作的执行与复核回执核对。"}


def collect_implementation(db, args, groups):
    # 只取固定字段，按工作区、版本和不同结果各取最近一份。保留失败样本和时间，避免一次成功遮住此前失败。
    rows = db.execute(RECENT + """
        , facts AS (
            SELECT *,json_extract(payload,'$.outcome') AS outcome,json_extract(payload,'$.platform') AS platform,
                   json_extract(payload,'$.channel') AS channel,json_extract(payload,'$.mode') AS mode,
                   json_extract(payload,'$.development') AS development,json_extract(payload,'$.batch_mode') AS batch_mode,
                   json_extract(payload,'$.build_kind') AS build_kind,json_extract(payload,'$.state') AS state
            FROM recent WHERE kind='implementation' AND stage IN
                ('workspace','config-export','config-load','pipify-batch','plugpals-query','bundle-build',
                 'player-build','unity-mcp-connection')
        ), last_samples AS (
            SELECT *,ROW_NUMBER() OVER (PARTITION BY workspace,version,stage,outcome,platform,channel,mode,build_kind,
                         development,batch_mode,state,
                         CASE WHEN stage='workspace' THEN json_extract(payload,'$.tools') END
                         ORDER BY observed_at DESC,received_at DESC,seq DESC) AS rn
            FROM facts WHERE stage!='player-build' OR (build_kind IN ('player','project')
                         AND (platform IN ('Android','iOS') OR json_type(payload,'$.batch_mode') IS NOT NULL))
        )
        SELECT workspace,version,observed_at,stage,outcome,platform,channel,mode,build_kind,development,batch_mode,state,
               json_extract(payload,'$.step') AS step,json_extract(payload,'$.tools') AS tools,
               json_extract(payload,'$.failure_reason') AS failure_reason,json_extract(payload,'$.http_status') AS http_status,
               json_extract(payload,'$.provider_code') AS provider_code
        FROM last_samples WHERE rn=1 ORDER BY observed_at,received_at,seq
        """, args)
    coordinates = defaultdict(dict)
    for row in rows:
        group = groups[row["workspace"], row["version"]]
        stage, at = row["stage"], row["observed_at"]
        if stage == "workspace":
            for key, value in json.loads(row["tools"]).items():
                state = "observed" if value == "configured" else "limited"
                observed = "已找到持久化配置" if value == "configured" else "当次未确认持久化配置"
                remember(group, key, state, f"Editor 实施采样记录{TOOLS[key]}{observed}。", at)
        elif stage == "unity-mcp-connection":
            bridge_check(group, row["state"], at, "工作区桥接心跳")
        else:
            key = tuple(row[f] for f in ("platform", "channel", "mode", "build_kind", "development", "batch_mode"))
            by_target = coordinates[row["workspace"], row["version"], stage]
            history = by_target.setdefault(key, {"checks": {}})
            target = " / ".join(v or "未记录" for v in key[:3])
            if row["build_kind"]:
                target += " / " + ("工程导出" if row["build_kind"] == "project" else "Player")
                target += " / " + ("开发构建" if row["development"] else "正式构建")
                if row["batch_mode"] is not None:
                    target += " / " + ("批处理" if row["batch_mode"] else "交互式")
            step = f"，上报步骤 {row['step']}" if row["step"] else ""
            if row["step"] == "notification.feishu_webhook" and row["outcome"] == "failed":
                cause = FEISHU_CAUSES.get(row["failure_reason"], "这次失败未采集具体原因")
                if row["http_status"] is not None:
                    cause += f"（HTTP {row['http_status']}）"
                if row["provider_code"] is not None:
                    cause += f"（飞书返回码 {row['provider_code']}）"
                step += "，" + cause
            remember(history, stage, "observed" if row["outcome"] == "success" else "limited",
                     f"{target}，{RESULT[row['outcome']]}{step}。", at)
    for (workspace, version, stage), targets in coordinates.items():
        group = groups[workspace, version]
        states = sorted((history["checks"][stage] for history in targets.values()), key=lambda c: -c["observed_at"])
        limited = [c for c in states if c["status"] == "limited"]
        examples = (limited or states)[:3]
        summary = (f"Editor 有 {len(states)} 组平台／渠道／模式和构建类型的结果，{len(limited)} 组最近记录受限。"
                   + "".join(c["evidence"] for c in examples))
        remember(group, stage, "limited" if limited else "observed", summary, examples[0]["observed_at"])
        result = group["checks"][stage]
        result["coordinates"] = [{k: v for k, v in c.items() if k in ("status", "observed_at", "evidence", "last_limited")}
                                 for c in states]
        prior = [c["last_limited"] for c in states if c.get("last_limited")]
        if prior:
            result["last_limited"] = max(prior, key=lambda c: c["observed_at"])
    for row in db.execute(RECENT + """
        SELECT workspace,version,observed_at,json_extract(payload,'$.previous_version') AS previous,
               json_extract(payload,'$.target_version') AS target,json_extract(payload,'$.operation') AS operation,
               json_extract(payload,'$.outcome') AS outcome
        FROM recent WHERE kind='workflow' AND stage='upgrade' AND json_extract(payload,'$.source')='editor'
        ORDER BY observed_at,received_at,seq
        """, args):
        src, target = row["previous"] or "未知", row["target"] or "未知"
        loaded = row["operation"] == "framework-loaded" and row["outcome"] == "success"
        fact = "已收到目标版本的实际加载回执" if loaded else f"升级阶段记录{RESULT.get(row['outcome'], '已观察')}，目标版本的加载仍须独立核实"
        remember(groups[row["workspace"], row["version"]], "upgrade", "observed" if loaded else
                 "limited" if row["outcome"] in ("failed", "blocked", "cancelled") else "unknown",
                 f"Editor 升级记录从 {src} 到 {target}，{fact}。", row["observed_at"])


def collect_workflows(db, args, groups):
    facts = db.execute(RECENT + """
        SELECT workspace,version,kind,COUNT(*) AS n,MAX(observed_at) AS at FROM recent
        WHERE kind IN ('hook_activity','task') GROUP BY workspace,version,kind
        """, args)
    old_tasks = {}
    for row in facts:
        identity = row["workspace"], row["version"]
        if row["kind"] == "hook_activity":
            group = groups[identity]
            previous = group["checks"].get("callback")
            if previous and previous["status"] == "unobserved":
                del group["checks"]["callback"]
            remember(group, "callback", "observed", f"收到 {row['n']} 份实际钩子运行记录，持续活动会限频。", row["at"])
        else:
            old_tasks[identity] = row
    traces = db.execute(workflow_traces_sql(by_framework=True) + """
        SELECT workspace,framework,SUM(prompt) AS prompts,SUM(unmatched) AS unmatched,
               SUM(prompt AND terminal IS NOT NULL) AS closed,SUM(missing_terminal) AS unfinished,
               SUM(NOT prompt AND started) AS legacy,SUM(NOT prompt AND missing) AS absent,
               SUM(terminal IS NOT NULL AND NOT started) AS orphan,SUM(prompt AND terminal IS 'pending-evidence') AS pending,
               SUM(prompt AND terminal IS 'interrupted') AS interrupted,MAX(identity_gap) AS unidentified,
               SUM(entry_at IS NOT NULL) AS entries, MAX(entry_at) AS entry_at,
               SUM(lookup_at IS NOT NULL) AS lookups, MAX(lookup_at) AS lookup_at,
               SUM(execution_at IS NOT NULL) AS executions, SUM(prompt AND executed) AS traced, MAX(execution_at) AS execution_at,
               SUM(missing_execution_receipt) AS gaps, MAX(CASE WHEN prompt THEN receipt_gap_at END) AS gap_at,
               MAX(event_at) AS at,MAX(prompt_at) AS prompt_at,MAX(terminal_at) AS terminal_at
        FROM flags GROUP BY workspace,framework""", args)
    for row in traces:
        identity = row["workspace"], row["framework"]
        group = groups[identity]
        n, closed = row["prompts"], row["closed"]
        note = (f"Codex 实际提交指令 {n} 轮，其中未匹配入口 {row['unmatched']} 轮。"
                f"旧式开始 {row['legacy']} 轮，明确缺开始检查 {row['absent']} 轮。")
        if row["unmatched"]:
            note += "一般咨询也可能没有匹配入口。"
        if identity in old_tasks:
            note += f"另有旧版任务报告 {old_tasks.pop(identity)['n']} 份。"
        if row["unidentified"]:
            note += "还收到无法关联任务标识的回调，轮数未知。"
        callback_at = max(row["prompt_at"] or 0, row["unidentified"] or 0)
        if callback_at:
            previous = group["checks"].get("callback")
            if previous and previous["status"] == "unobserved":
                del group["checks"]["callback"]
            remember(group, "callback", "observed", "协作记录中有真实提交指令或宿主缺标识检查产生的钩子回执。", callback_at)
        remember(group, "starts", "limited" if row["absent"] or row["unidentified"] else "observed" if n else "unknown",
                 note, row["prompt_at"] or row["at"])
        group["checks"]["starts"]["prompts"] = n
        terminal = (f"真实开始的 {n} 轮中，{closed} 轮有终态，{row['unfinished']} 轮缺终态。"
                    f"终态中缺证据 {row['pending']} 轮，已中断 {row['interrupted']} 轮。"
                    f"另有 {row['orphan']} 轮只有终态、未见开始。")
        status = "limited" if row["unfinished"] or row["orphan"] or row["pending"] else "observed" if closed else "unobserved"
        remember(group, "terminals", status, terminal, row["terminal_at"] or row["at"])
        for key, count, at, description in (
            ("entry", "entries", "entry_at", "有实际入口读取或入口检查回执"),
            ("lookup", "lookups", "lookup_at", "有规则或知识资料的实际查阅回执"),
            ("execution", "executions", "execution_at", "有实际操作的执行回执，结果可能成功或失败"),
            ("execution-gap", "gaps", "gap_at", "有真实指令且在收尾时明确记录了缺少具体操作的执行回执"),
        ):
            if row[count]:
                remember(group, key, "limited" if key == "execution-gap" else "observed",
                         f"{row[count]} 个独立追踪轮次{description}。", row[at])
        if row["executions"]:
            group["checks"]["execution"]["with_prompt"] = row["traced"]
        if row["gaps"]:
            group["checks"]["execution-gap"]["rounds"] = row["gaps"]
    for identity, row in old_tasks.items():
        remember(groups[identity], "starts", "unknown", f"收到 {row['n']} 份旧版任务报告，无法逐轮核实真实指令或收尾。", row["at"])


def collect_usage(db, args, groups):
    # 同执行先按使用分析的规则归并；仅把与窗内 Action 有同一关联键的旧观察纳入这一步。
    # 历史归档的父操作仍可说明发起方；它们本身不构成本窗的执行次数。
    actions = current_usage_select(with_version_conflicts=True).format(report_source="action_observations")
    entries = USAGE_ENTRIES_SELECT.format(usage_source="actions")
    implementation = implementation_events_sql("(SELECT * FROM reports WHERE project_id=:project "
                                                "AND observed_at BETWEEN :since AND :through)")
    rows = db.execute(f"""WITH recent_usage AS (
        SELECT * FROM current_reports WHERE project_id=:project AND kind='usage' AND observed_at BETWEEN :since AND :through
    ), keys AS (
        SELECT DISTINCT workspace,{action_key_sql('r')} AS key FROM recent_usage r WHERE {action_key_sql('r')} IS NOT NULL
    ), action_observations AS (
        SELECT * FROM recent_usage UNION ALL
        SELECT older.* FROM keys JOIN current_reports older ON older.workspace=keys.workspace
            AND older.project_id=:project AND older.kind='usage' AND {action_key_sql('older')}=keys.key
            WHERE older.observed_at<:since
    ), actions AS ({actions}), entries AS ({entries}), all_entries AS (
        SELECT e.workspace,e.framework,e.source,e.entry,e.outcome,e.observed_at,a.version_min,a.version_max
        FROM entries e JOIN actions a USING(activity_id)
        UNION ALL
        SELECT workspace,framework,source,'editor-tool',outcome,observed_at,NULL,NULL
        FROM ({implementation}) WHERE development_call
    )
        SELECT workspace,COALESCE(NULLIF(framework,''),'unknown') AS framework,source,entry,outcome,COUNT(*) AS n,MAX(observed_at) AS at,
               SUM(CASE WHEN version_min!=version_max THEN 1 ELSE 0 END) AS conflicts,
               MIN(CASE WHEN version_min!=version_max THEN version_min END) AS first_conflict_version,
               MAX(CASE WHEN version_min!=version_max THEN version_max END) AS last_conflict_version,
               MAX(CASE WHEN version_min!=version_max THEN observed_at END) AS conflict_at
        FROM all_entries WHERE observed_at BETWEEN :since AND :through
        GROUP BY workspace,COALESCE(NULLIF(framework,''),'unknown'),entry,source,outcome
        """, args)
    entries_by_group = defaultdict(list)
    for row in rows:
        entries_by_group[row["workspace"], row["framework"]].append(row)
    for group_id, rows in entries_by_group.items():
        group = groups[group_id]
        by_entry = defaultdict(list)
        sources, tool_sources = Counter(), Counter()
        for row in rows:
            by_entry[row["entry"]].append(row)
            sources[row["source"]] += row["n"]
            if row["entry"] == "editor-tool":
                tool_sources[row["source"]] += row["n"]
        status = "unknown" if set(sources) == {"legacy"} else "limited" if sources["legacy"] else "observed"
        note = f"非 Play 使用记录 {sum(sources.values())} 条，按发起方分为{grouped_text(sources, SOURCES)}。"
        note += (f"其中专项工具回执 {sum(tool_sources.values())} 条，{grouped_text(tool_sources, SOURCES)}。"
                 if tool_sources else "其中没有专项工具回执。")
        remember(group, "source", status, note, max(r["at"] for r in rows))
        group["checks"]["source"]["counts"] = dict(sources)
        group["checks"]["source"]["tool_counts"] = dict(tool_sources)
        codex_ops = [r for r in rows if r["source"] == "codex" and r["entry"] != "skill"]
        group["checks"]["source"]["codex_operations"] = sum(r["n"] for r in codex_ops)
        group["checks"]["source"]["codex_successes"] = sum(r["n"] for r in codex_ops if r["outcome"] == "success")
        conflicts = [r for r in rows if r["conflicts"]]
        if conflicts:
            versions = sorted({r[key] for r in conflicts for key in ("first_conflict_version", "last_conflict_version")})
            remember(group, "action-version", "limited", f"同次执行的两侧写有不同版本（{'、'.join(versions)}），"
                     f"共 {sum(r['conflicts'] for r in conflicts)} 条。按维护台的执行端回执归入本组一次。", max(r["conflict_at"] for r in conflicts))
        elif by_entry.get("action"):
            remember(group, "action-version", "observed", "已收到 Action 回执，本窗可关联的回执中未见版本冲突；单端回执无法核对另一端。",
                     max(r["at"] for r in by_entry["action"]))
        for entry in ("skill", "action", "nova-cli", "unity-cli", "unity-mcp"):
            entry_rows = by_entry.get(entry)
            if not entry_rows:
                continue
            origins, outcomes = Counter(), Counter()
            for row in entry_rows:
                origins[row["source"]] += row["n"]
                outcomes[row["outcome"]] += row["n"]
            extra = "这里只能确认入口读取。" if entry == "skill" else ""
            remember(group, entry, "observed", f"使用回执中{grouped_text(outcomes, RESULT)}。发起方为"
                     f"{grouped_text(origins, SOURCES)}。{extra}", max(r["at"] for r in entry_rows))
