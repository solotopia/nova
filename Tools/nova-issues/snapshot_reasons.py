"""按同一份现场证据解释环境快照，供维护台与 Markdown 诊断共用。"""

REVIEW_CAUSES = {
    "definitions_incomplete": "工程的五个反馈事件定义有缺项", "definitions_ambiguous": "同一反馈事件匹配到多条项目定义",
    "ambiguous_native_entry": "Codex 返回多条匹配同一事件的记录", "not_discovered": "Codex 宿主未返回足够的条目，无法核对全部反馈事件",
    "codex_unavailable": "未找到可用于查询的 Codex 程序", "definitions_changed": "查询期间反馈配置或脚本发生变化",
    "probe_timeout": "授权查询超时，这份快照没有记录超时阶段",
    "probe_failed": "采集端只记录了授权查询执行失败，没有保存失败步骤或退出原因",
    "python_unavailable": "未能启动查询所需的 Python", "invalid_response": "授权查询返回的内容无法解析",
    "project_unavailable": "查询未能识别当前 Nova 工程", "workspace_missing": "宿主未返回当前工作区的钩子信息",
    "host_rpc_error": "Codex 宿主返回查询错误", "invalid_host_response": "Codex 宿主返回的信息格式无效",
    "timeout_initialize": "与 Codex 宿主建立握手时超时", "timeout_hooks_list": "读取宿主钩子列表时超时",
    "timeout_features": "查询宿主钩子总开关时超时", "timeout_project_config": "读取项目信任或配置层状态时超时",
    "python_sqlite_unavailable": "Python 无法加载检查脚本依赖的 SQLite 模块",
    "probe_agent_missing": "授权检查脚本无法导入 Framework 随包的反馈程序",
    "probe_script_missing": "安装包中缺少授权检查脚本", "python_incompatible": "找到的 Python 无法运行授权检查脚本",
    "probe_exit_nonzero": "授权检查进程以非零状态退出，没有返回可用的授权结果",
    "probe_launch_denied": "系统拒绝启动授权检查进程", "config_unreadable": "授权检查无法读取工程钩子配置",
    "codex_launch_failed": "找到 Codex 程序，但启动宿主查询失败",
    "host_pipe_closed": "Codex 宿主在返回结果前关闭了通信管道", "probe_io_error": "授权检查遇到读写错误",
}
SCRIPT_CAUSES = {
    "definitions_ambiguous": "同一反馈事件有重复定义，无法确定应比对的脚本",
    "definitions_changed": "校验期间绑定定义或脚本发生变化",
    "config_unreadable": "无法读取用于确定脚本绑定的工程配置",
    "package_unreadable": "无法读取已安装 Framework 中用于比对的脚本",
    "script_path_conflict": "绑定路径存在文件类型或链接冲突",
    "script_digest_mismatch": "本地脚本内容与绑定声明的摘要不符，无法确认脚本版本",
    "script_unreadable": "无法读取本地绑定的反馈脚本", "probe_unavailable": "本次采样未取得独立脚本比对结果",
}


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


REVIEW_NEXT = {
    "project_untrusted": "核对 Codex 中该工程的信任设置。",
    "unapproved": "在 Codex 的钩子审查列表核对待授权的事件。",
    "global_disabled": "核对 Codex 的钩子总开关。",
    "project_layer_disabled": "核对该工程在 Codex 中的配置层启用状态。",
    "probe_failed": "同一工作区升级 Framework 后，核对下一份快照的失败步骤。",
    "python_sqlite_unavailable": "核对 Unity 启动环境的 Python 3 安装是否带可加载的 sqlite3。",
    "probe_agent_missing": "核对 Framework 安装中反馈程序是否完整可读。",
    "probe_script_missing": "核对安装的 Framework 是否含授权检查脚本。",
    "python_unavailable": "核对 Unity 启动环境下 Python 3 是否可用。",
    "python_incompatible": "核对 Unity 启动环境实际使用的 Python 版本。",
    "probe_exit_nonzero": "检查该工作区的 Python 是否能运行随包授权检查脚本。",
    "probe_launch_denied": "核对采集进程启动检查程序的权限。",
    "codex_unavailable": "核对 Unity 启动环境能找到的 Codex 程序。",
    "codex_launch_failed": "核对 Codex 宿主程序能否从该工程启动。",
    "config_unreadable": "核对当前工程钩子配置的格式和读取权限。",
    "host_pipe_closed": "核对该工作区的 Codex 宿主是否提前退出。",
}


def review_reason(states, evidence):
    reason = evidence.get("review")
    groups = {}
    for event, label in HOST_EVENT_NAMES.items():
        state = states.get(event)
        if state and state not in ("ready", "probe_unavailable", "trust_unknown"):
            groups.setdefault(state, []).append(label)
    facts = []
    for state, labels in groups.items():
        scope = "五个反馈事件" if len(labels) == len(HOST_EVENT_NAMES) else "、".join(labels)
        facts.append(f"{scope}：{HOST_STATE_NAMES[state]}。{REVIEW_NEXT.get(state, '')}")
    if reason and (not facts or reason != "not_discovered"):
        failure = REVIEW_CAUSES[reason]
        if reason == "probe_exit_nonzero" and "exit" in evidence:
            failure += f"（退出码 {evidence['exit']}）"
        facts.append(failure + "。" + REVIEW_NEXT.get(reason, ""))
    return "".join(facts)


def snapshot_reasons(snapshot):
    evidence = snapshot.get("codex_hook_evidence", {})
    result = {}
    review = snapshot.get("codex_hook_review")
    review_detail = review_reason(snapshot.get("codex_hook_events", {}), evidence)
    if review_detail:
        result["review"] = review_detail
    elif review == "unknown":
        result["review"] = "本次快照未保存足以判断授权状态的逐事件结果或查询失败步骤。"
    if snapshot.get("codex_hook_script") == "unknown":
        if "script" in evidence:
            result["script"] = SCRIPT_CAUSES[evidence["script"]]
        elif evidence.get("review") == "probe_failed":
            result["script"] = "同次授权检查失败，快照没有独立的脚本比对结果。已追加数量只说明绑定检查通过的项数。"
        else:
            result["script"] = "本次快照未保存绑定脚本与安装包的比对结果或失败步骤。"
    return result
