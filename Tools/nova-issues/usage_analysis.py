"""使用分析页与单项目下载共用的操作分类、目录和统计。"""

import json
from pathlib import Path

from database import Database, DEVELOPMENT_ENTRIES, MODULE_ALIASES, RECENT_REPORT_DAYS
from protocol import INSPECTOR_EXPORTS, retired_feedback


ROOT = Path(__file__).resolve().parent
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


def read_project_usage(db, project, through_unix, days=RECENT_REPORT_DAYS, *, descriptions=None, module_names=None):
    """固定项目和发生时间窗，复用维护台的统计，附上按工作区、版本和结果分组的实际记录。"""
    rows, activity, daily = Database.usage_analysis_rows(db, days, through_unix, project_id=project, include_activity=True)
    result = usage_breakdown(rows, load_usage_descriptions() if descriptions is None else descriptions,
                             load_usage_modules() if module_names is None else module_names, [], [])
    missing = sorted(item["id"] for item in result["dimensions"]["module"]
                     if item["tracked"] and not (item["history"] or item.get("tool_history") or item.get("play_history")))
    result.update(days=days, since=through_unix - days * 86400, through=through_unix, never_reported_modules=missing,
                  unmeasured_play_reports=sum(row["unmeasured_play_reports"] for row in activity),
                  activity=activity, non_play_daily=daily)
    return result
