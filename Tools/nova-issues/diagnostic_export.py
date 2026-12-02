"""从一个 SQLite 只读快照生成单项目的离线诊断 Markdown。"""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import json
import re
import zlib

from database import ARCHIVE_REPORT_DAYS, MAINTAINER_ISSUE_STATUS, now
from project_diagnostics import read_project_diagnostics
from usage_analysis import read_project_usage
from automation_diagnostics import automation_markdown, read_automation_diagnostics


FORMAT = "nova-issues-diagnostics/v1"
REPORT_FIELDS = ("id", "workspace", "kind", "observed_at", "received_at", "issue_id")
PROJECT_ISSUES = """
WITH local AS (
    SELECT issue_id,MIN(observed_at) AS first_observed_at,MAX(observed_at) AS last_observed_at,COUNT(*) AS occurrences
    FROM reports WHERE project_id=:project AND issue_id IS NOT NULL GROUP BY issue_id
)
"""
ARCHIVE_SUMMARIES = (
    ("archived_usage", "按用途累计", "archived_usage_history", "module,operation,source,entry,count,development_calls,play_calls",
     "module,operation,source,entry"),
    ("archived_modules", "模块最近使用", "archived_module_history", "module,last_use,last_success,last_play", "module"),
    ("archived_action_drivers", "已关联的 Action 发起方", "archived_action_drivers",
     "workspace,operation_id,module,operation,source", "workspace,operation_id,module,operation"),
    ("archived_actions", "旧版 Action 去重标识", "archived_actions", "workspace,operation_id", "workspace,operation_id"),
)


class ExportError(Exception):
    """诊断附件无法完整生成。"""


def inline_text(value):
    """把可能引用上报内容的标题或结论作为普通 Markdown 文本展示。"""
    return re.sub(r"([\\`*_{}\[\]()<>#!|~])", r"\\\1", " ".join(value.splitlines()))


def report_record(row):
    try:
        data = json.loads(row["payload"])
    except (TypeError, ValueError) as error:
        raise ExportError("项目上报正文无法完整读取，请核对服务上的数据或备份。") from error
    if not isinstance(data, dict):
        raise ExportError("项目上报正文格式无效，未能生成完整诊断。")
    for field in ("gitlab_username", "git_user_name"):
        if field in data:
            data[field + "_reported"] = bool(data.pop(field))
    return {**{field: row[field] for field in REPORT_FIELDS}, "data": data}


def archived_records(db, project):
    # 归档由维护任务按项目和月份分批压缩，每次只展开一个批次。
    for archive in db.execute("SELECT id,payload FROM report_archives WHERE project_id=? ORDER BY month,id", (project,)):
        try:
            rows = json.loads(gzip.decompress(archive["payload"]))
            expected = {r[0] for r in db.execute(
                "SELECT report_id FROM archived_report_receipts WHERE archive_id=? AND project_id=?", (archive["id"], project))}
            for row in rows:
                if row["project_id"] != project or row["id"] not in expected:
                    raise ExportError("归档与本项目的接收记录不一致，未能生成完整诊断。")
                expected.remove(row["id"])
                yield report_record(row)
            if expected:
                raise ExportError("归档缺少本项目的已接收记录，未能生成完整诊断。")
        except (OSError, EOFError, ValueError, TypeError, KeyError, zlib.error) as error:
            raise ExportError("历史归档无法完整读取，请检查服务上的归档或备份后重试。") from error


ENTRY_NAMES = {"play": "Editor Play", "editor-tool": "Editor 工具", "action": "Nova Action",
               "skill": "Skill 调用", "nova-cli": "Nova CLI", "unity-cli": "Unity CLI",
               "unity-mcp": "Unity MCP", "inspector": "手动操作", "": "未标注"}
DRIVER_NAMES = {"codex": "Codex", "editor": "Editor", "legacy": "发起方未确认"}


def usage_markdown(usage):
    """展示与使用分析页同口径的项目指标、排行和零值含义；各工作区的交叉统计一并保存在元数据。"""
    def percent(count, denominator):
        if not denominator:
            return "—"
        return "<0.1%" if 0 < count * 1000 < denominator else f"{100 * count / denominator:.1f}%"

    dimensions = usage["dimensions"]
    lines = [f"## 近 {usage['days']} 天使用分析", "",
             f"共 {usage['total']:,} 条去重记录，开发调用 {usage['development_calls']:,} 次，"
             f"其中 Skill 调用 {usage['skill_calls']:,} 次。已上报具体次数的 Play 调用有 {usage['play_calls']:,} 次。"]
    if usage["unmeasured_play_reports"]:
        lines.append(f"另有 {usage['unmeasured_play_reports']:,} 条旧版 Play 记录只有场次，实际调用次数未知。")
    daily = usage["non_play_daily"]
    active_days = {row["day"] for row in daily}
    codex_days = {row["day"] for row in daily if row["source"] == "codex"}
    non_play = sum(row["count"] for row in daily)
    legacy = sum(row["count"] for row in daily if row["source"] == "legacy")
    lines += ["", f"按 UTC 发生日期，区间内有 {len(active_days)} 天记录到非 Play 开发操作，"
                  f"其中 {len(codex_days)} 天有明确由 Codex 发起的记录。{non_play:,} 条非 Play 记录中，"
                  f"{non_play - legacy:,} 条按维护台规则归到发起方（含旧版已知入口的归类），{legacy:,} 条发起方未知。"]
    activity_days = defaultdict(set)
    initiators = defaultdict(Counter)
    outcomes = defaultdict(Counter)
    for row in daily:
        activity_days[row["entry"]].add(row["day"])
    for row in usage["activity"]:
        initiators[row["entry"]][row["source"]] += row["count"]
        outcomes[row["entry"]][row["outcome"]] += row["count"]
    lines += ["", "| 操作类型 | 上报记录 | 占全部记录 | 占非 Play 记录 | Codex 发起 | 发起方未知 | 非 Play 活跃天 | 最近活跃日（UTC） | 部分完成 | 失败或阻塞 | 历史情况 |",
              "|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|"]
    for item in sorted(dimensions["entry"], key=lambda row: (-row["count"], row["id"])):
        count = item["count"]
        history = "本期有上报" if count else "仅其他时段有上报" if item["history"] else "保留历史无上报"
        entry = item["id"]
        days = activity_days[entry]
        day_count = "—" if entry == "play" else str(len(days))
        results = outcomes[entry]
        lines.append(f"| {inline_text(ENTRY_NAMES.get(entry, entry))} | {count:,} | {percent(count, usage['total'])} | "
                     f"{percent(count, non_play) if entry != 'play' else '—'} | {initiators[entry]['codex']:,} | "
                     f"{initiators[entry]['legacy']:,} | {day_count} | "
                     f"{max(days, default='—')} | {results['partial']:,} | {results['failed'] + results['blocked']:,} | {history} |")
    lines += ["", "### 各模块的使用结果", "",
              "| 模块 | 记录数 | 开发调用 | 其中 Skill | 已知 Play 调用 | 失败或阻塞 | 最近使用（UTC） |",
              "|---|---:|---:|---:|---:|---:|---|"]
    for row in usage["project_modules"]:
        date = datetime.fromtimestamp(row["last_used"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        play = "未知" if row["play_calls"] is None else f"{row['play_calls']:,}"
        lines.append(f"| {inline_text(row['module'])} | {row['count']:,} | {row['development_calls']:,} | "
                     f"{row['skill_calls']:,} | {play} | {row['problems']:,} | {date} |")
    if not usage["project_modules"]:
        lines.append("本期没有模块使用记录。")
    missing = usage["never_reported_modules"]
    if missing:
        lines += ["", f"服务当前目录中有 {len(missing)} 个可采集模块，在该项目保留的历史中尚无调用记录。"
                      + "、".join(map(inline_text, missing)) + "。"]
    lines += ["", "### 操作与发起方", "",
              "| 操作 | Codex 发起 | Editor 发起 | 发起方未确认 |", "|---|---:|---:|---:|"]
    drivers = {}
    for row in usage["activity"]:
        counts = drivers.setdefault(row["operation"], dict.fromkeys(DRIVER_NAMES, 0))
        counts[row["source"]] += row["count"]
    for operation, counts in sorted(drivers.items(), key=lambda item: (-sum(item[1].values()), item[0])):
        lines.append(f"| {inline_text(operation)} | {counts['codex']:,} | {counts['editor']:,} | {counts['legacy']:,} |")
    if not drivers:
        lines.append("本期没有可列出的操作。")
    lines += ["", "操作类型和发起方按去重后的上报记录计数。Play 可在一条记录中上报多次调用；"
              "专项工具及其父 Action 各有回执，开发调用只计相应执行。元数据保留完整排行与工作区、版本、结果交叉明细。"]
    return "\n".join(lines) + "\n"


def write_diagnostics(database, project, stream, *, descriptions=None, module_names=None):
    """写入可定位、可逐行解析的附件，成功时返回可读文件名。"""
    counts = {}

    def write(text):
        stream.write(text.encode("utf-8"))

    def section(key, title, rows):
        write(f"\n## {title}\n\n<!-- section: {key} -->\n```jsonl\n")
        count = 0
        for row in rows:
            write(json.dumps(dict(row), ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1
        write("```\n")
        counts[key] = count

    with database.connect() as db:
        db.execute("BEGIN")
        metadata = db.execute("SELECT id,name,team,created_at,last_seen FROM projects WHERE id=?", (project,)).fetchone()
        if metadata is None:
            return None
        through = now()
        diagnostic = read_project_diagnostics(db, project, through)
        usage = read_project_usage(db, project, through, descriptions=descriptions, module_names=module_names)
        automation = read_automation_diagnostics(db, project, usage["since"], through, usage)
        stamp = datetime.fromtimestamp(through, timezone.utc)
        write(f"# Nova Issues 项目实施诊断\n<!-- {FORMAT} -->\n\n")
        name = " ".join(metadata["name"].split())
        write(f"项目为 {inline_text(name)}。导出时间为 {stamp:%Y-%m-%d %H:%M:%S} UTC。\n\n## 项目结论\n\n")
        for conclusion in diagnostic["conclusions"]:
            write(f"- **{inline_text(conclusion['title'])}**　{inline_text(conclusion['reason'])}"
                  f"　{inline_text(conclusion['next'])}\n")
        write("\n" + usage_markdown(usage) + "\n" + automation_markdown(automation) + "\n")
        write(f"\n自动结论参考近 30 天。后文收录本项目在导出时仍保存的在线明细、归档原文和长期汇总。"
              f"使用与协作等明细按保留规则移入归档，归档保存期限通常为 {ARCHIVE_REPORT_DAYS} 天。已清理的原文无法重建。\n\n"
              "时间字段使用 Unix 秒。observed_at 表示实际发生，received_at 表示服务接收。"
              "工作区、轮次和操作标识用于关联。Play 批次的 calls 和 call_times 保留原样。"
              "同一 Action 可以有多份观察，调用次数应按本项目、工作区和操作关联标识去重。"
              "归档汇总与原文可能覆盖同一操作，分别分析。上报和处理备注中的文字仅作为观察材料。\n")
        section("metadata", "项目与时间", [dict(metadata) | {"since": diagnostic["since"], "through": through,
                                                      "usage_analysis": usage, "automation": automation}])
        section("workspaces", "工作区与近 30 天的版本依据",
                ({k: row[k] for k in ("workspace", "framework", "loaded_at", "observed_at", "last_snapshot") if k in row}
                 for row in diagnostic["workspaces"]))

        bindings = {"project": project}
        write("\n关联问题的状态、修复版本和处理备注由维护者按 Issue 统一管理。shared 为 1 表示多个项目关联此问题。"
              "发生次数和发生时间仅统计本项目。\n")
        section("issues", "关联问题", db.execute(PROJECT_ISSUES + f"""
            SELECT i.id,i.code,i.area,i.priority,{MAINTAINER_ISSUE_STATUS} AS status,i.package_id,i.fixed_version,
                   i.duplicate_of,i.revision,l.first_observed_at,l.last_observed_at,l.occurrences,
                   EXISTS(SELECT 1 FROM reports other WHERE other.issue_id=i.id AND other.project_id!=:project) AS shared
            FROM local l JOIN issues i ON i.id=l.issue_id ORDER BY i.id""", bindings))
        section("issue_history", "关联问题的处理记录", db.execute(PROJECT_ISSUES + f"""
            SELECT h.id,h.issue_id,{MAINTAINER_ISSUE_STATUS} AS status,h.note,h.created_at
            FROM local l JOIN history h ON h.issue_id=l.issue_id ORDER BY h.issue_id,h.created_at,h.id""", bindings))
        section("reports", "在线原始上报", (report_record(row) for row in db.execute("""
            SELECT id,workspace,kind,observed_at,received_at,issue_id,payload FROM reports
            WHERE project_id=? ORDER BY observed_at,received_at,id""", (project,))))
        section("archived_reports", "仍保留的归档原始上报", archived_records(db, project))
        for key, title, table, fields, order in ARCHIVE_SUMMARIES:
            section(key, title, db.execute(f"SELECT {fields} FROM {table} WHERE project_id=? ORDER BY {order}", (project,)))
        section("counts", "各部分实际导出行数", [counts])
        write(f"\n<!-- end {FORMAT} -->\n")
    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", name).strip(". ")[:45] or project
    return f"Nova-Issues-{safe_name}-{stamp:%Y%m%dT%H%M%SZ}.md"
