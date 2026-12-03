"""Durable server storage and project-scoped ingestion."""

from collections import OrderedDict
from contextlib import contextmanager
import hashlib
import hmac
from itertools import groupby
import json
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Condition, Lock
import time

from protocol import INSPECTOR_OPERATIONS, RETIRED_SDK_ISSUE, VERSION, retired_feedback, validate_issue_attribution
from registries import package_version
from snapshot_reasons import snapshot_reasons


# 维护台按两种状态读取历史记录，旧版上报和项目查询继续使用原有字段。
MAINTAINER_ISSUE_STATUS = "CASE WHEN status IN ('closed', 'duplicate') THEN 'closed' ELSE 'open' END"
# 未登记修复版本时沿用实际发生时间；登记后按所属包最后一次达到修复版本的时间提醒。
ISSUE_ELIGIBLE_AT = "(CASE WHEN i.fixed_version='' THEN i.last_seen ELSE i.last_at_fix END)"
ISSUE_RECURRED = f"(i.status='closed' AND i.duplicate_of IS NULL AND COALESCE({ISSUE_ELIGIBLE_AT}>i.handled_through,0))"
ISSUE_DISPLAY_AT = f"(CASE WHEN {ISSUE_RECURRED} THEN {ISSUE_ELIGIBLE_AT} ELSE i.last_seen END)"
ISSUE_FIX_MATCH = "(i.fixed_version='' OR issue_reaches_fix(r.payload,i.package_id,i.fixed_version))"
ISSUE_NOTIFY = f"(i.status!='closed' OR i.fixed_version='' OR (r.observed_at>i.handled_through AND {ISSUE_FIX_MATCH}))"
FRAMEWORK_PACKAGE = "com.solotopia.nova.framework"
ISSUE_PACKAGE_LOCATION = re.compile(rf"Packages/({re.escape(FRAMEWORK_PACKAGE)}(?:\.[a-z0-9_.-]+)?)/[^\r\n]+")
ISSUE_PACKAGE_VERSION = re.compile(r"包版本 ([a-zA-Z0-9.+-]+)。")
ISSUE_LATEST_PAYLOAD = f"""(
    SELECT r.payload FROM current_reports r WHERE r.issue_id=i.id AND r.kind='issue'
    AND r.observed_at={ISSUE_DISPLAY_AT} AND (NOT {ISSUE_RECURRED} OR {ISSUE_FIX_MATCH})
    ORDER BY r.received_at DESC,r.rowid DESC LIMIT 1
)"""
ACTIVITY_SECTIONS = ("projects", "issues", "usage")
DEVELOPMENT_ENTRIES = ("action", "unity-cli", "nova-cli", "inspector", "unity-mcp", "skill")
MODULE_ALIASES = {"persist": "persistence", "vibrate": "vibration"}
RECENT_REPORT_DAYS = 30
ARCHIVE_REPORT_DAYS = 365
DATABASE_WAIT_SECONDS = 5

WORKFLOW_GAPS = ("unmatched", "missing_terminal", "missing_execution_receipt")

# 一轮收尾时已明确缺回执的事实予以保留；同名执行可能是另一调用，不能覆盖该检查。
def workflow_traces_sql(by_framework=False):
    """普通协作记录按轮合并；版本诊断仅关联同一版本的阶段。"""
    partition = "workspace,framework,trace" if by_framework else "workspace,trace"
    return f"""
WITH events AS (
    SELECT workspace, observed_at, received_at, rowid AS seq, json_extract(payload,'$.trace') AS trace,
           COALESCE(NULLIF(json_extract(payload,'$.framework'),''),'unknown') AS framework,
           json_extract(payload,'$.stage') AS stage, json_extract(payload,'$.reason') AS reason,
           json_extract(payload,'$.operation') AS operation, json_extract(payload,'$.outcome') AS outcome
    FROM reports WHERE project_id=:project AND kind='workflow' AND observed_at BETWEEN :since AND :through
          AND json_extract(payload,'$.source')='codex'
), evidence AS (
    SELECT *, stage='started' AND reason IN ('prompt-matched','prompt-unmatched') AS is_prompt,
           CASE WHEN stage='finished' THEN COALESCE(reason,'unspecified')
                WHEN stage='interrupted' AND reason IS NULL THEN 'interrupted' END AS terminal_reason,
           stage='execute' AND outcome IN ('executed','success','partial','blocked','failed','cancelled') AS execution,
           stage='check' AND reason IS 'execution-receipt-missing' AS receipt_gap
    FROM events
), stages AS (
    SELECT *, FIRST_VALUE(terminal_reason) OVER (PARTITION BY {partition}
               ORDER BY (terminal_reason IS NOT NULL) DESC,observed_at DESC,(stage='finished') DESC,
                        received_at DESC,seq DESC) AS terminal
    FROM evidence
), traces AS (
    SELECT {partition},terminal,MAX(observed_at) AS event_at,
           MAX(CASE WHEN is_prompt THEN observed_at END) AS prompt_at,
           MAX(CASE WHEN terminal_reason IS NOT NULL THEN observed_at END) AS terminal_at,
           MAX(CASE WHEN stage='entry' THEN observed_at END) AS entry_at,
           MAX(CASE WHEN stage='lookup' THEN observed_at END) AS lookup_at,
           MAX(CASE WHEN execution THEN observed_at END) AS execution_at,
           MAX(CASE WHEN receipt_gap THEN observed_at END) AS receipt_gap_at,
           MAX(CASE WHEN is_prompt THEN 1 ELSE 0 END) AS prompt,
           MAX(CASE WHEN stage='started' AND reason='prompt-matched' THEN 1 ELSE 0 END) AS matched,
           MAX(stage='started') AS started, MAX(stage='entry') AS entry, MAX(execution) AS executed,
           MAX(receipt_gap) AS receipt_missing,
           MIN(CASE WHEN receipt_gap THEN operation END) AS missing_operation,
           MAX(CASE WHEN stage='check' AND operation='nova-task' AND reason='prompt-not-observed'
                    THEN 1 ELSE 0 END) AS missing,
           MAX(CASE WHEN stage='check' AND operation='nova-task' AND reason='hook-identity-missing'
                    THEN observed_at END) AS identity_gap
    FROM stages GROUP BY {partition},terminal
), flags AS (
    SELECT *, prompt AND NOT matched AS unmatched, prompt AND terminal IS NULL AS missing_terminal,
           prompt AND receipt_missing AS missing_execution_receipt
    FROM traces
)
"""


WORKFLOW_TRACES = workflow_traces_sql()


def action_key_sql(alias=""):
    """旧本地 Action 补发记录使用执行摘要作为上报编号。仅该入口允许用编号对齐回执。"""
    prefix = f"{alias}." if alias else ""
    payload = prefix + "payload"
    return f"""COALESCE(json_extract({payload},'$.action_operation'), CASE
        WHEN json_type({payload},'$.driver') IS NULL AND json_extract({payload},'$.source')='editor'
         AND json_extract({payload},'$.entry')='action'
         AND json_extract({payload},'$.operation') GLOB ('nova.project.' || json_extract({payload},'$.module') || '.?*')
        THEN {prefix}id END)"""


def latest_action_verification(receipt, executed_at, checks):
    """按发生时间选同次执行最后的复核；同秒结果矛盾时保留冲突。"""
    matching = [row for row in checks if receipt and row["observed_at"] >= executed_at]
    if not matching:
        return ("not-observed" if receipt else "no-receipt"), []
    last = max(row["observed_at"] for row in matching)
    latest = [row for row in matching if row["observed_at"] == last]
    states = {row["outcome"] for row in latest}
    return (next(iter(states)) if len(states) == 1 else "conflicting"), latest


# 同一次 Action 沿用首次接收的编号；Editor 的终态保留实际发生时间，Codex 观察可确认发起方。
def current_usage_select(with_version_conflicts=False):
    """按同一执行去重，诊断时同时给出两端记录的版本范围。"""
    version_fields = ",version_min,version_max" if with_version_conflicts else ""
    version_window = "" if not with_version_conflicts else """
           MIN(json_extract(payload,'$.framework')) OVER operation AS version_min,
           MAX(json_extract(payload,'$.framework')) OVER operation AS version_max,"""
    return f"""
WITH observed_actions AS (
    SELECT r.*, {action_key_sql('r')} AS operation_id
    FROM {{report_source}} r WHERE r.kind='usage'
)
SELECT rowid,project_id,workspace,observed_at,received_at,activity_id,operation_id{version_fields},
       CASE WHEN codex_seen=1 THEN json_set(payload,'$.driver','codex') ELSE payload END AS payload
FROM (
    SELECT r.*, MIN(a.id) OVER operation AS activity_id,{version_window}
           MAX(CASE WHEN json_extract(payload,'$.source')='codex' AND r.operation_id IS NOT NULL
                    THEN 1 ELSE 0 END) OVER operation AS codex_seen,
           ROW_NUMBER() OVER (operation ORDER BY (json_extract(payload,'$.source') IS 'editor') DESC,
                             (json_extract(payload,'$.driver') IN ('editor','codex')) IS TRUE DESC,
                             (json_type(payload,'$.driver') IS NOT NULL) DESC,observed_at,received_at,r.rowid) AS n
    FROM observed_actions r JOIN activity_receipts a ON a.project_id=r.project_id AND a.report_id=r.id
    WHERE NOT EXISTS (
        SELECT 1 FROM archived_actions past WHERE past.project_id=r.project_id AND past.workspace=r.workspace
        AND past.operation_id=r.operation_id
    ) AND NOT EXISTS (
        SELECT 1 FROM archived_action_drivers past WHERE past.project_id=r.project_id AND past.workspace=r.workspace
        AND past.operation_id=r.operation_id
        AND past.module=json_extract(r.payload,'$.module') AND past.operation=json_extract(r.payload,'$.operation')
    )
    WINDOW operation AS (PARTITION BY r.project_id,workspace,json_extract(payload,'$.module'),json_extract(payload,'$.operation'),
                         r.operation_id IS NOT NULL,COALESCE(r.operation_id,r.id))
) WHERE n=1
"""
CURRENT_USAGE_SELECT = current_usage_select()
CURRENT_USAGE = "CREATE VIEW IF NOT EXISTS current_usage AS\n" + CURRENT_USAGE_SELECT.format(report_source="current_reports")

# 列表与未读记录共用分组字段和历史入口识别规则。
USAGE_GROUP = "project_id,module,operation,outcome,framework,source,entry"
EDITOR_PLAY_MODULE_USAGE = "entry='play' AND operation='editor-module'"
USAGE_OCCURRENCE_ORDER = "usage.observed_at DESC,usage.activity_id DESC,usage.play_calls DESC,usage.workspace"
USAGE_SNAPSHOT_QUERY = """
SELECT candidate.rowid FROM reports AS candidate
WHERE candidate.kind='snapshot' AND candidate.project_id=usage.project_id
  AND candidate.workspace=usage.workspace AND candidate.observed_at<=usage.observed_at
  {receipt_scope}
ORDER BY candidate.observed_at DESC,candidate.received_at DESC,candidate.rowid DESC LIMIT 1
"""
USAGE_SNAPSHOT_REPORT = USAGE_SNAPSHOT_QUERY.format(receipt_scope="")

# 逐次时间按同一批内连续的相同秒保存区间。即使数万次调用发生在同一秒，分页也只读所需行。
TIMELINE_ORDER = "observed_at DESC, activity_id DESC, project_id, report_id, last_index DESC"
USAGE_SCOPE = """
    observed_at>=:since AND (:project='' OR project_id=:project)
    AND (:module='' OR module=:module OR module=CASE :module
        WHEN 'persistence' THEN 'persist' WHEN 'persist' THEN 'persistence'
        WHEN 'vibration' THEN 'vibrate' WHEN 'vibrate' THEN 'vibration' END)
    AND (:source='' OR source=:source) AND (:entry IS NULL OR entry=:entry)
"""
USAGE_ENTRIES_SELECT = f"""
WITH recorded AS (
    SELECT project_id,json_extract(payload,'$.module') AS module,
           json_extract(payload,'$.operation') AS operation,json_extract(payload,'$.outcome') AS outcome,
           json_extract(payload,'$.framework') AS framework,json_extract(payload,'$.source') AS recorded_source,
           json_extract(payload,'$.entry') AS recorded_entry,json_extract(payload,'$.driver') AS driver,
           operation_id,observed_at,activity_id,workspace
    FROM {{usage_source}}
), editor_entries AS (
    SELECT *, CASE
        WHEN recorded_source='editor' AND COALESCE(recorded_entry,'inspector')='inspector'
             AND operation IN {INSPECTOR_OPERATIONS} AND operation GLOB ('editor.' || module || '.export-*') THEN 'inspector'
        WHEN recorded_entry IS NOT NULL OR COALESCE(recorded_source,'editor')!='editor' THEN NULL
        WHEN operation GLOB ('nova.project.' || module || '.?*') AND outcome!='executed' THEN 'action'
    END AS editor_entry FROM recorded
)
SELECT project_id,module,operation,outcome,framework,observed_at,activity_id,
       CASE WHEN driver IN ('codex','editor') THEN driver
            WHEN driver IS NULL AND recorded_source='codex' THEN 'codex'
            WHEN driver IS NULL AND editor_entry='inspector' THEN 'editor' ELSE 'legacy' END AS source,
       COALESCE(recorded_entry, editor_entry, '') AS entry,workspace,operation_id
FROM editor_entries
"""
USAGE_ENTRIES = "CREATE VIEW IF NOT EXISTS usage_entries AS\n" + USAGE_ENTRIES_SELECT.format(usage_source="current_usage")

# 这四种 Action 的实际执行由专项工具上报，模块汇总只计执行回执。
MODULE_DEVELOPMENT_CALL = """CASE WHEN entry IS NOT 'skill' AND operation IN (
    'nova.project.config.export-runtime','nova.project.pipify.run-batch',
    'nova.project.bundle.build-asset','nova.project.bundle.build-raw-file'
) THEN 0 ELSE 1 END"""
USAGE_DEVELOPMENT_CALL = f"CASE WHEN entry IN {DEVELOPMENT_ENTRIES} THEN {MODULE_DEVELOPMENT_CALL} ELSE 0 END"

# 模块排行和项目详情共用执行证据。没有 calls 的旧记录只提供场次。
MODULE_IMPLEMENTATION_SELECT = """
SELECT project_id,report_id,workspace,observed_at,framework,outcome,stage,
       COALESCE(CASE WHEN parent_id IS NOT NULL THEN (
           SELECT CASE WHEN COUNT(DISTINCT json_array(module,action))=1 THEN MIN(source) END FROM (
               SELECT json_extract(parent.payload,'$.module') AS module,json_extract(parent.payload,'$.operation') AS action,
                      CASE WHEN json_extract(parent.payload,'$.source')='codex' OR json_extract(parent.payload,'$.driver')='codex'
                           THEN 'codex' WHEN json_extract(parent.payload,'$.driver')='editor' THEN 'editor' END AS source
               FROM {parent_source} parent WHERE parent.kind='usage' AND parent.project_id=event.project_id
               AND parent.workspace=event.workspace AND {parent_key}=event.parent_id
               UNION ALL
               SELECT module,operation,NULLIF(source,'legacy') FROM archived_action_drivers parent
               WHERE parent.project_id=event.project_id AND parent.workspace=event.workspace AND parent.operation_id=event.parent_id
           )
       ) END, CASE WHEN driver IN ('codex','editor') THEN driver
                   WHEN driver IS NULL AND stage IN ('editor-module','config-load','plugpals-query') THEN 'editor'
                   ELSE 'legacy' END) AS source,
       CASE stage WHEN 'config-export' THEN 'config' WHEN 'config-load' THEN 'config'
                  WHEN 'pipify-batch' THEN 'pipify' WHEN 'plugpals-query' THEN 'upm'
                  WHEN 'bundle-build' THEN 'bundle' ELSE step END AS module,
       CASE WHEN stage IN ('config-export','pipify-batch','plugpals-query','bundle-build')
            THEN 1 ELSE 0 END AS development_call,
       CASE WHEN stage='editor-module' AND outcome='success' AND calls IS NULL
            THEN 1 ELSE 0 END AS play_session,
       CASE WHEN stage='editor-module' AND outcome='success' THEN calls
            WHEN stage='config-load' AND outcome='success' THEN 1 END AS play_calls,
       unity
FROM (
    SELECT project_id,id AS report_id,workspace,observed_at,json_extract(payload,'$.framework') AS framework,
           json_extract(payload,'$.stage') AS stage,json_extract(payload,'$.step') AS step,
           json_extract(payload,'$.outcome') AS outcome,json_extract(payload,'$.calls') AS calls,
           json_extract(payload,'$.unity') AS unity,json_extract(payload,'$.driver') AS driver,
           json_extract(payload,'$.parent_action_operation') AS parent_id
    FROM {report_source} WHERE kind='implementation'
) event
WHERE stage IN ('config-export','pipify-batch','plugpals-query','bundle-build','config-load','editor-module')
"""
def implementation_events_sql(report_source, parent_source="reports"):
    return MODULE_IMPLEMENTATION_SELECT.format(report_source=report_source, parent_source=parent_source,
                                             parent_key=action_key_sql("parent"))


MODULE_IMPLEMENTATION_EVENTS = implementation_events_sql("current_reports")

# 把已计入模块统计的执行上报投影为明细。旧上报可查询，现有已读进度沿用接收编号。
IMPLEMENTATION_USAGE_SELECT = """
SELECT e.project_id,e.report_id,e.module,e.stage AS operation,e.outcome,e.framework,e.observed_at,
       a.id AS activity_id,e.source,CASE WHEN e.development_call THEN 'editor-tool' ELSE 'play' END AS entry,
       e.development_call,e.play_calls,e.workspace,e.unity
FROM ({implementation_events}) e
LEFT JOIN activity_receipts a ON a.project_id=e.project_id AND a.report_id=e.report_id
WHERE e.development_call OR e.play_session OR e.play_calls IS NOT NULL OR e.stage='config-load'
"""

IMPLEMENTATION_USAGE = ("CREATE VIEW IF NOT EXISTS implementation_usage AS\n" +
                        IMPLEMENTATION_USAGE_SELECT.format(implementation_events=MODULE_IMPLEMENTATION_EVENTS))

# 同一个明细来源同时提供上报条数、开发次数和 Play 调用次数。
MAINTAINER_USAGE = f"""
CREATE VIEW IF NOT EXISTS maintainer_usage AS
SELECT project_id,module,operation,outcome,framework,observed_at,activity_id,source,entry,
       {USAGE_DEVELOPMENT_CALL} AS development_call,
       NULL AS play_calls,workspace,NULL AS unity
FROM usage_entries
UNION ALL
SELECT project_id,module,operation,outcome,framework,observed_at,activity_id,source,entry,
       development_call,play_calls,workspace,unity FROM implementation_usage
"""

# 全量接收记录独立于列表筛选和显示上限。自动登记与首次环境上报只计一次。
MAINTAINER_ACTIVITY = f"""
CREATE VIEW IF NOT EXISTS maintainer_activity AS
WITH first_reports AS (
    SELECT project_id, MIN(rowid) AS first_report FROM current_reports GROUP BY project_id
), registered_with_environment AS (
    SELECT f.project_id FROM first_reports f JOIN reports r ON r.rowid=f.first_report
    WHERE r.kind IN ('snapshot', 'hook_activity') AND EXISTS (
        SELECT 1 FROM automatic_workspaces w WHERE w.project_id=f.project_id
    )
)
SELECT id, 'projects' AS section, project_id AS item FROM activity_receipts
WHERE kind IN ('snapshot', 'hook_activity', 'project-change')
   OR (kind='project' AND project_id NOT IN (SELECT project_id FROM registered_with_environment))
UNION ALL
SELECT a.id, 'issues', CAST(r.issue_id AS TEXT)
FROM current_reports r JOIN activity_receipts a ON a.project_id=r.project_id AND a.report_id=r.id
JOIN issues i ON i.id=r.issue_id WHERE r.kind='issue' AND {ISSUE_NOTIFY}
UNION ALL
SELECT activity_id, 'usage', json_array({USAGE_GROUP}) FROM usage_entries
"""

DASHBOARD_ACTIVITY = f"""
CREATE VIEW IF NOT EXISTS dashboard_activity AS
SELECT id,section,item FROM maintainer_activity
UNION ALL
SELECT activity_id,'usage',json_array({USAGE_GROUP})
FROM implementation_usage WHERE activity_id IS NOT NULL
"""

# 使用记录的侧栏与未读筛选都只提醒维护台可查的上报。
RECENT_USAGE_ACTIVITY = f"""
SELECT activity_id AS id,'usage' AS section,json_array({USAGE_GROUP}) AS item
FROM {{source}} WHERE observed_at>=:usage_unread_since
"""

UNREAD_IDS = """
id>:unread_after AND id<=:unread_through
  AND id NOT IN (SELECT value FROM json_each(:unread_viewed))
"""

UNREAD_SCOPE = f"""
FROM dashboard_activity WHERE section=:unread_section AND {UNREAD_IDS}
"""

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, team TEXT NOT NULL, token_hash TEXT NOT NULL,
    created_at INTEGER NOT NULL, last_seen INTEGER
);
CREATE TABLE IF NOT EXISTS automatic_workspaces (
    workspace TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), token_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS automatic_workspaces_project ON automatic_workspaces(project_id);
CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, code TEXT NOT NULL, area TEXT NOT NULL,
    title TEXT NOT NULL, priority TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
    assignee TEXT NOT NULL DEFAULT '', fixed_version TEXT NOT NULL DEFAULT '',
    duplicate_of INTEGER REFERENCES issues(id), revision INTEGER NOT NULL DEFAULT 1,
    first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL, handled_through INTEGER,
    package_id TEXT, last_at_fix INTEGER
);
CREATE TABLE IF NOT EXISTS issue_sequence (
    singleton INTEGER PRIMARY KEY CHECK (singleton=1), last_id INTEGER NOT NULL
);
INSERT OR IGNORE INTO issue_sequence SELECT 1, COALESCE(MAX(id),0) FROM issues;
CREATE TABLE IF NOT EXISTS reports (
    project_id TEXT NOT NULL REFERENCES projects(id), id TEXT NOT NULL, workspace TEXT NOT NULL,
    kind TEXT NOT NULL, digest TEXT NOT NULL, payload TEXT NOT NULL, observed_at INTEGER NOT NULL,
    received_at INTEGER NOT NULL, issue_id INTEGER REFERENCES issues(id),
    PRIMARY KEY (project_id, id)
);
CREATE INDEX IF NOT EXISTS reports_project_kind_time ON reports(project_id, kind, received_at DESC);
CREATE INDEX IF NOT EXISTS reports_kind_time ON reports(kind, received_at DESC);
CREATE INDEX IF NOT EXISTS reports_kind_observed ON reports(kind, observed_at DESC);
CREATE INDEX IF NOT EXISTS reports_project_workspace ON reports(project_id, workspace);
CREATE INDEX IF NOT EXISTS reports_project_observed ON reports(project_id, observed_at DESC);
CREATE INDEX IF NOT EXISTS reports_workflow_window ON reports(project_id, observed_at DESC) WHERE kind='workflow';
CREATE INDEX IF NOT EXISTS reports_snapshot_workspace ON reports(project_id, workspace, observed_at DESC, received_at DESC)
    WHERE kind='snapshot';
CREATE INDEX IF NOT EXISTS reports_mcp_workspace ON reports(project_id, workspace, observed_at DESC, received_at DESC)
    WHERE kind='implementation' AND json_extract(payload,'$.stage')='unity-mcp-connection';
CREATE INDEX IF NOT EXISTS reports_issue ON reports(issue_id, received_at DESC);
CREATE INDEX IF NOT EXISTS reports_retention_received ON reports(received_at);
CREATE TABLE IF NOT EXISTS play_call_spans (
    project_id TEXT NOT NULL, report_id TEXT NOT NULL, first_index INTEGER NOT NULL,
    last_index INTEGER NOT NULL, observed_at INTEGER NOT NULL,
    PRIMARY KEY (project_id,report_id,first_index),
    FOREIGN KEY (project_id,report_id) REFERENCES reports(project_id,id) ON DELETE CASCADE
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS play_call_spans_observed ON play_call_spans(observed_at);
CREATE INDEX IF NOT EXISTS reports_archivable_actions
    ON reports(project_id,workspace,json_extract(payload,'$.action_operation')) WHERE kind='usage';
CREATE INDEX IF NOT EXISTS reports_usage_action_key
    ON reports(project_id,workspace,{action_key_sql()}) WHERE kind='usage';
CREATE TABLE IF NOT EXISTS report_archives (
    id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    month TEXT NOT NULL, expires_at INTEGER NOT NULL, payload BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS report_archives_by_expiry ON report_archives(expires_at);
CREATE TABLE IF NOT EXISTS archived_report_receipts (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, report_id TEXT NOT NULL,
    archive_id INTEGER NOT NULL REFERENCES report_archives(id) ON DELETE CASCADE,
    digest TEXT NOT NULL, received_at INTEGER NOT NULL, PRIMARY KEY (project_id,report_id)
);
CREATE INDEX IF NOT EXISTS archived_receipts_by_archive ON archived_report_receipts(archive_id);
CREATE TABLE IF NOT EXISTS archived_actions (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace TEXT NOT NULL, operation_id TEXT NOT NULL, PRIMARY KEY (project_id,workspace,operation_id)
);
-- archived_actions 保留升级前的去重编号，新归档同时保存操作与已确认发起方。
CREATE TABLE IF NOT EXISTS archived_action_drivers (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, workspace TEXT NOT NULL,
    operation_id TEXT NOT NULL, module TEXT NOT NULL, operation TEXT NOT NULL, source TEXT NOT NULL,
    PRIMARY KEY (project_id,workspace,operation_id,module,operation)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS archived_usage_history (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, module TEXT NOT NULL,
    operation TEXT NOT NULL, source TEXT NOT NULL, entry TEXT NOT NULL,
    count INTEGER NOT NULL, development_calls INTEGER NOT NULL, play_calls INTEGER,
    PRIMARY KEY (project_id,module,operation,source,entry)
);
CREATE TABLE IF NOT EXISTS archived_module_history (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, module TEXT NOT NULL,
    last_use INTEGER NOT NULL, last_success INTEGER NOT NULL, last_play INTEGER NOT NULL,
    PRIMARY KEY (project_id,module)
);
CREATE TABLE IF NOT EXISTS database_maintenance (
    id INTEGER PRIMARY KEY CHECK(id=1), last_success INTEGER NOT NULL DEFAULT 0,
    lease_until INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO database_maintenance(id) VALUES (1);
-- 历史 SDK 运行记录留在原表，维护台只读取当前支持的证据。
CREATE VIEW IF NOT EXISTS current_reports AS
SELECT rowid, * FROM reports WHERE CASE kind
    WHEN 'usage' THEN COALESCE(json_extract(payload,'$.operation'),'')!='editor.preload.sdk'
    WHEN 'issue' THEN COALESCE(json_extract(payload,'$.code'),'')!='{RETIRED_SDK_ISSUE}'
    WHEN 'implementation' THEN COALESCE(json_extract(payload,'$.stage'),'') NOT IN ('sdk-device','sdk-preload')
        AND NOT (COALESCE(json_extract(payload,'$.stage'),'')='startup-stage'
                 AND COALESCE(json_extract(payload,'$.step'),'')='sdk')
    ELSE 1 END;
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY, issue_id INTEGER NOT NULL REFERENCES issues(id),
    actor TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS history_issue ON history(issue_id, id DESC);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, csrf TEXT NOT NULL,
    expires_at INTEGER NOT NULL, account_version TEXT
);
"""


class Conflict(Exception):
    pass


class EnrollmentLimit(Exception):
    """自动登记的来源达到当前窗口内的容量。"""


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def now():
    return int(time.time())


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def select_list_page(db, query, count_query, bindings, page):
    """在同一份查询快照中读取总数及当前页，末页消失时回到新的末页。"""
    limit, offset = 500, 0
    pagination = None
    if page is not None:
        number, limit = page
        total = db.execute(count_query, bindings).fetchone()[0]
        number = min(number, max(1, (total + limit - 1) // limit))
        offset = (number - 1) * limit
        pagination = {"page": number, "page_size": limit, "total": total}
    rows = db.execute(f"{query} LIMIT :limit OFFSET :offset", bindings | {"limit": limit, "offset": offset})
    return rows, pagination


# 筛选项与实际流水共用取值。缺失版本、Git 名称和操作系统以空串作为可选值。
TIMELINE_FIELDS = {
    "project": "project_id", "module": "module", "source": "source",
    "entry": "CASE WHEN entry='' THEN 'legacy' ELSE entry END", "operation": "operation", "outcome": "outcome",
    "framework": "COALESCE(NULLIF(framework,'unknown'),'')", "unity": "COALESCE(NULLIF(unity,'unknown'),'')",
    "reporter": "COALESCE(git_user_name,'') COLLATE NOCASE", "os": "COALESCE(operating_system,'')",
}
TIMELINE_ENV_FIELDS = ("unity", "reporter", "os")


def usage_filter_conditions(bindings, included, excluded):
    """每个维度的包含和排除选项各用一个参数；相邻条件取交集。"""
    for filters, prefix, operator in ((included, "selected", "IN"), (excluded, "excluded", "NOT IN")):
        for field, values in (filters or {}).items():
            if not values:
                continue
            if field == "module":
                canonical = {MODULE_ALIASES.get(value, value) for value in values}
                values = sorted(canonical | {old for old, new in MODULE_ALIASES.items() if new in canonical})
            binding = f"{prefix}_{field}"
            bindings[binding] = encoded(values)
            yield field, f"{TIMELINE_FIELDS[field]} {operator} (SELECT value FROM json_each(:{binding}))"


def timeline_spans(through, scope):
    """列表和筛选选项读取同一批次时间区间，保留当前浏览的接收截止编号。"""
    ctes = []
    entries = "usage_entries"
    implementations = "implementation_usage"
    implementation_cutoff = ""
    if through is not None:
        # 跨页冻结 Action 的两侧回执；后来到达的 Editor 结果不应改变旧页中的 Codex 记录。
        available = """(SELECT r.* FROM current_reports r JOIN activity_receipts a
                       ON a.project_id=r.project_id AND a.report_id=r.id WHERE a.id<=:through)"""
        ctes.append("available_usage AS (" + CURRENT_USAGE_SELECT.format(report_source=available) + ")")
        ctes.append("available_entries AS (" + USAGE_ENTRIES_SELECT.format(usage_source="available_usage") + ")")
        entries = "available_entries"
        implementations = "available_implementation"
        events = implementation_events_sql("current_reports", available)
        ctes.append(implementations + " AS (" + IMPLEMENTATION_USAGE_SELECT.format(implementation_events=events) + ")")
        implementation_cutoff = "WHERE activity_id<=:through OR activity_id IS NULL"
    ctes.append(f"""timeline_reports AS (
        SELECT project_id,module,operation,outcome,framework,observed_at,activity_id,source,entry,workspace,
               NULL AS report_id,NULL AS reported_unity,NULL AS play_calls,{USAGE_DEVELOPMENT_CALL} AS development_call
        FROM {entries}
        UNION ALL
        SELECT project_id,module,operation,outcome,framework,observed_at,activity_id,source,entry,workspace,
               report_id,unity,play_calls,development_call FROM {implementations} {implementation_cutoff}
    )""")
    ctes.append(f"matching AS (SELECT * FROM timeline_reports WHERE {scope})")
    ctes.append("""spans AS (
        SELECT m.project_id,m.module,m.operation,m.outcome,m.framework,m.activity_id,m.source,m.entry,
               m.workspace,m.report_id,m.reported_unity,m.development_call,m.play_calls,m.observed_at AS batch_observed_at,
               COALESCE(s.observed_at,m.observed_at) AS observed_at,COALESCE(s.first_index,1) AS first_index,
               COALESCE(s.last_index,m.play_calls,1) AS last_index,COALESCE(m.play_calls,1) AS batch_size,
               s.first_index IS NULL AND m.play_calls>1 AS legacy_batch,
               m.operation='editor-module' AND m.entry='play' AND m.play_calls IS NULL AS session_only
        FROM matching m LEFT JOIN play_call_spans s ON s.project_id=m.project_id AND s.report_id=m.report_id
        WHERE COALESCE(s.observed_at,m.observed_at)>=:since
    )""")
    return ctes


def timeline_environment(source, through):
    """按调用发生时工作区已有的快照补齐显示和筛选字段，跨页沿用同一个接收截止编号。"""
    receipt_scope = "" if through is None else """
        AND NOT EXISTS (SELECT 1 FROM activity_receipts receipt WHERE receipt.project_id=candidate.project_id
                        AND receipt.report_id=candidate.id AND receipt.id>:through)
        """
    snapshot = USAGE_SNAPSHOT_QUERY.format(receipt_scope=receipt_scope)
    return f"""
        SELECT usage.*,COALESCE(NULLIF(usage.reported_unity,'unknown'),json_extract(s.payload,'$.unity')) AS unity,
               json_extract(s.payload,'$.git_user_name') AS git_user_name,
               json_extract(s.payload,'$.gitlab_username') AS gitlab_username,
               json_extract(s.payload,'$.operating_system') AS operating_system,s.observed_at AS snapshot_at
        FROM {source} AS usage LEFT JOIN reports AS s ON s.rowid=({snapshot})
        """


def filtered_timeline_spans(ctes, through, environment):
    """只有按环境筛选时才在统计及分页前关联每个时间区间的快照。"""
    if not environment:
        return "spans"
    ctes.append("filtered_spans AS (SELECT * FROM (" + timeline_environment("spans", through) +
                ") WHERE " + " AND ".join(environment) + ")")
    return "filtered_spans"


def timeline_page_items(rows, partial, offset, limit):
    """只展开与本页相交的调用编号。旧版只上报次数的大批也不会逐次遍历。"""
    items = []
    for row in rows:
        record = dict(row)
        first, last = record.pop("first_index"), record.pop("last_index")
        skipped = max(0, offset - (record.pop("end_rank") - record.pop("slots")))
        index = last - skipped
        hidden = partial.get(record["activity_id"], ())
        for seen in sorted((i for i in hidden if first <= i <= last), reverse=True):
            if seen < index:
                break
            index -= 1
        legacy_batch = record.pop("legacy_batch")
        session_only = record.pop("session_only")
        for field in ("workspace", "reported_unity", "report_id", "development_call", "play_calls"):
            record.pop(field)
        while index >= first and len(items) < limit:
            if index not in hidden:
                kind = "session" if session_only else "exact"
                if legacy_batch and index < record["batch_size"]:
                    kind = "batch"
                items.append({**record, "call_index": index, "time_kind": kind,
                              "observed_at": None if kind == "batch" else record["observed_at"]})
            index -= 1
    return items


def issue_report_details(data):
    """从新旧报告保留的归因中读取包版本和可展示的诊断内容。"""
    diagnostic = next((entry for entry in data["evidence"]
                       if entry["source"] in ("unity.compiler", "unity.package-import")), None)
    package = None
    version = None
    error_log = None
    if diagnostic:
        location = data["summary"]
        path = ISSUE_PACKAGE_LOCATION.fullmatch(location)
        if path:
            package = path[1]
            compact_version = ISSUE_PACKAGE_VERSION.fullmatch(diagnostic["detail"])
            version = compact_version[1] if compact_version else data.get("version")
            code = data["code"].split(".", 2)
            error = code[1] if len(code) == 3 and code[0] == "unity" else data["code"]
            actual = data["actual"]
            text = f"{location}\n{error}: {actual}"
            if not compact_version and diagnostic["detail"] != f"{location}。{actual}":
                text += f"\n{diagnostic['detail']}"
            error_log = {"source": diagnostic["source"], "text": text}
    elif data.get("source") == "local-agent" and any(e["source"] == "package.source" for e in data["evidence"]):
        package = next((e["detail"] for e in data["evidence"] if e["source"] == "nova.package"
                        and re.fullmatch(re.escape(FRAMEWORK_PACKAGE) + r"(?:\.[a-z0-9][a-z0-9-]*)+", e["detail"])), None)
        version = data.get("version")
    elif any(entry["source"] == "framework.source" for entry in data["evidence"]):
        package = FRAMEWORK_PACKAGE

    if package == FRAMEWORK_PACKAGE and version in (None, "", "unknown"):
        version = data["framework"]
    known_version = version if version and version != "unknown" and VERSION.fullmatch(version) else None
    return ({"id": package, "version": known_version} if package else None), error_log


def issue_fingerprint(data, package):
    """沿用既有问题归属，区分不同扩展包提交的同名线索。"""
    identity = [data["area"], data["code"]]
    if data["source"] == "local-agent" and package and package["id"] != FRAMEWORK_PACKAGE:
        identity.append(package["id"])
    return digest(encoded(identity))


def package_reaches_fix(package, owner, fixed_version):
    """只比较问题所属包可确认的版本，缺少版本或归属时保留为历史记录。"""
    if not fixed_version or not package or package["id"] != owner:
        return False
    observed = package_version(package["version"])
    fixed = package_version(fixed_version)
    return observed is not None and fixed is not None and observed >= fixed


def report_reaches_fix(payload, owner, fixed_version):
    """SQLite 回查历史上报时，与新上报复用同一份版本证据。"""
    return package_reaches_fix(issue_report_details(json.loads(payload))[0], owner, fixed_version)


def refresh_last_at_fix(db, issue_id):
    """变更修复版本、删除项目上报或迁移旧库后，按剩余记录重新计算最近达标时间。"""
    db.execute("""
        UPDATE issues AS i SET last_at_fix=CASE WHEN fixed_version<>'' AND package_id IS NOT NULL THEN (
            SELECT MAX(r.observed_at) FROM current_reports r WHERE r.issue_id=i.id AND r.kind='issue'
            AND issue_reaches_fix(r.payload,i.package_id,i.fixed_version)
        ) END WHERE i.id=?
        """, (issue_id,))


def issue_summary(row):
    """有复发时显示最近一次达标记录的包和时间，其余情况显示最近发生。"""
    issue = dict(row)
    payload = json.loads(issue.pop("latest_payload") or "null")
    issue["package"] = issue_report_details(payload)[0] if payload else None
    issue["recurred"] = bool(issue["recurred"])
    framework = payload.get("framework") if payload else None
    issue["framework_version"] = framework if framework and framework != "unknown" and VERSION.fullmatch(framework) else None
    return issue


def recurrence_receipt(db, issue_id):
    """只跟踪本轮符合复发条件的报告，用接收编号区分同秒发生和迟到的报告。"""
    row = db.execute(f"""
        SELECT MAX(a.id) FROM issues i JOIN current_reports r ON r.issue_id=i.id
        JOIN activity_receipts a ON a.project_id=r.project_id AND a.report_id=r.id
        WHERE i.id=? AND r.kind='issue' AND r.observed_at>i.handled_through AND {ISSUE_FIX_MATCH}
        """, (issue_id,)).fetchone()
    return row[0]


class Database:
    def __init__(self, path):
        """初始化服务库，并为历史上报补齐列表使用的接收顺序。"""
        self._timeline_cache = OrderedDict()
        self._timeline_lock = Lock()
        self._connections = Condition()
        self._active_connections = 0
        self._resetting = False
        self.path = Path(path)
        self.dashboard_instance = secrets.token_hex(8)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in range(15):
                raise ValueError("数据库版本不受支持。")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            if version < 14:
                db.execute("BEGIN IMMEDIATE")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version < 2:
                    db.execute("""
                        UPDATE projects SET team='' WHERE team='自动登记'
                        AND id IN (SELECT project_id FROM automatic_workspaces)
                        """)
                if version < 4:
                    self.migrate_activity(db)
                if version < 5:
                    if not any(column["name"] == "account_version" for column in db.execute("PRAGMA table_info(sessions)")):
                        db.execute("ALTER TABLE sessions ADD COLUMN account_version TEXT")
                if version < 6:
                    db.execute("DROP VIEW IF EXISTS current_usage")
                    db.execute(CURRENT_USAGE)
                if version < 7:
                    for view in ("maintainer_usage", "implementation_usage", "usage_entries"):
                        db.execute(f"DROP VIEW IF EXISTS {view}")
                    db.execute(USAGE_ENTRIES)
                if version < 8:
                    if not any(column["name"] == "project_fields" for column in db.execute("PRAGMA table_info(activity_receipts)")):
                        db.execute("ALTER TABLE activity_receipts ADD COLUMN project_fields TEXT")
                if version < 9:
                    db.execute("DROP VIEW IF EXISTS implementation_usage")
                    db.execute(IMPLEMENTATION_USAGE)
                if version < 10:
                    db.execute("DROP VIEW IF EXISTS maintainer_usage")
                    db.execute(MAINTAINER_USAGE)
                    db.execute("UPDATE archived_usage_history SET development_calls=count WHERE entry='skill'")
                if version < 11:
                    for name, definition in (("current_usage", CURRENT_USAGE), ("usage_entries", USAGE_ENTRIES),
                                             ("implementation_usage", IMPLEMENTATION_USAGE)):
                        db.execute(f"DROP VIEW IF EXISTS {name}")
                        db.execute(definition)
                    # 旧汇总保留能确认的面板和运行时入口，其余 Editor 来源回到未确认。
                    unconfirmed = f"""source='editor' AND NOT (
                        (entry='inspector' AND operation IN {INSPECTOR_OPERATIONS}
                         AND operation GLOB ('editor.' || module || '.export-*'))
                        OR (entry='play' AND operation IN ('editor-module','config-load'))
                        OR (entry='editor-tool' AND operation='plugpals-query'))"""
                    db.execute(f"""
                        INSERT INTO archived_usage_history
                        SELECT project_id,module,operation,'legacy',entry,count,development_calls,play_calls
                        FROM archived_usage_history WHERE {unconfirmed}
                        ON CONFLICT(project_id,module,operation,source,entry) DO UPDATE SET
                            count=count+excluded.count,development_calls=development_calls+excluded.development_calls,
                            play_calls=CASE WHEN play_calls IS NOT NULL OR excluded.play_calls IS NOT NULL
                                THEN COALESCE(play_calls,0)+COALESCE(excluded.play_calls,0) END
                        """)
                    db.execute(f"DELETE FROM archived_usage_history WHERE {unconfirmed}")
                if version < 12:
                    if not any(column["name"] == "handled_through" for column in db.execute("PRAGMA table_info(issues)")):
                        db.execute("ALTER TABLE issues ADD COLUMN handled_through INTEGER")
                    # 旧表每次保存都会记下当时状态。取本轮首次关闭，避免后续备注掩盖新发生。
                    db.execute("""
                        UPDATE issues SET handled_through=(
                            SELECT h.created_at FROM history h WHERE h.issue_id=issues.id
                            AND h.id>COALESCE((SELECT MAX(id) FROM history WHERE issue_id=issues.id
                                              AND status NOT IN ('closed','duplicate')),0)
                            ORDER BY h.id LIMIT 1
                        ) WHERE status='closed' AND duplicate_of IS NULL AND handled_through IS NULL
                        """)
                    db.execute("PRAGMA user_version=12")
                if version < 14:
                    self.migrate_issue_fix_versions(db, restore_notes=version < 13)
                    db.execute("DROP VIEW IF EXISTS maintainer_activity")
                    db.execute(MAINTAINER_ACTIVITY)
                    db.execute("PRAGMA user_version=14")
            db.execute(IMPLEMENTATION_USAGE)
            db.execute(MAINTAINER_USAGE)
            db.execute(DASHBOARD_ACTIVITY)
            self.init_dashboard_clock(db)

    @staticmethod
    def init_dashboard_clock(db):
        """与业务写入一起更新变更编号；浏览器轮询只读一行，回滚、会话续期不会制造数据变化。"""
        db.execute("""CREATE TABLE IF NOT EXISTS dashboard_clock (
            id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL DEFAULT 0,
            projects INTEGER NOT NULL DEFAULT 0, issues INTEGER NOT NULL DEFAULT 0,
            usage INTEGER NOT NULL DEFAULT 0, history_edits INTEGER NOT NULL DEFAULT 0)""")
        db.execute("INSERT OR IGNORE INTO dashboard_clock(id) VALUES(1)")
        for operation, row in (("INSERT", "NEW"), ("DELETE", "OLD")):
            # 删除可以改变旧快照归因及最初登记的提醒。普通追加的流水不改变已冻结的接收范围。
            removed = int(operation == "DELETE")
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS dashboard_report_{operation}
                AFTER {operation} ON reports BEGIN UPDATE dashboard_clock SET revision=revision+1,
                projects=projects+({removed} OR {row}.kind IN ('snapshot','hook_activity')),
                issues=issues+({row}.kind='issue'), usage=usage+({row}.kind IN ('usage','implementation')),
                history_edits=history_edits+({removed} OR {row}.kind='implementation') WHERE id=1; END""")
        # 新实施上报与它的接收编号同事务提交。两次计数相抵，已冻结页面可继续复用；
        # 只有缺少编号的旧式直接写入需要让所有截止范围重新统计。
        db.execute("""CREATE TRIGGER IF NOT EXISTS dashboard_receipted_implementation
            AFTER INSERT ON activity_receipts WHEN NEW.kind IN ('implementation','project-change')
            BEGIN UPDATE dashboard_clock SET history_edits=history_edits-1,
                projects=projects+(NEW.kind='project-change') WHERE id=1; END""")
        for name, table, action, counters in (
            ("project_add", "projects", "INSERT", "projects=projects+1"),
            ("project_edit", "projects", "UPDATE OF name,team", "projects=projects+1"),
            ("project_drop", "projects", "DELETE", "projects=projects+1,history_edits=history_edits+1"),
            ("workspace_add", "automatic_workspaces", "INSERT", "projects=projects+1"),
            ("issue_edit", "issues", "UPDATE OF revision,status,assignee,duplicate_of", "issues=issues+1"),
            ("issue_drop", "issues", "DELETE", "issues=issues+1"),
        ):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS dashboard_{name} AFTER {action} ON {table}
                BEGIN UPDATE dashboard_clock SET revision=revision+1,{counters} WHERE id=1; END""")

    def dashboard_revision(self, db):
        """读取当前事务对应的维护台数据版本，进程重启后旧客户端缓存自动失效。"""
        return f"{self.dashboard_instance}:{db.execute('SELECT revision FROM dashboard_clock WHERE id=1').fetchone()[0]}"

    def timeline_revision(self, db, through):
        """固定截止编号后复用普通新上报之前的流水，删除、归档或旧实施上报使旧页失效。"""
        if through is None:
            return self.dashboard_revision(db)
        row = db.execute("""SELECT history_edits, COALESCE((SELECT seq FROM sqlite_sequence
                           WHERE name='activity_receipts'),0) FROM dashboard_clock WHERE id=1""").fetchone()
        return f"{self.dashboard_instance}:{row[0]}:{min(through, row[1])}"

    @staticmethod
    def migrate_activity(db):
        """为历史条目补齐接收编号，后续登记和上报在同一写入事务分配编号。"""
        db.execute("""
            CREATE TABLE IF NOT EXISTS activity_receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                report_id TEXT, kind TEXT NOT NULL,
                UNIQUE (project_id, report_id),
                FOREIGN KEY (project_id, report_id) REFERENCES reports(project_id, id) ON DELETE CASCADE
            )
            """)
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_activity'").fetchone():
            db.execute("""
                INSERT INTO activity_receipts(project_id,report_id,kind)
                SELECT a.project_id,a.report_id,COALESCE(r.kind,'project')
                FROM project_activity a LEFT JOIN reports r ON r.project_id=a.project_id AND r.id=a.report_id
                ORDER BY a.id
                """)
            db.execute("DROP TRIGGER IF EXISTS project_registration_activity")
            db.execute("DROP TRIGGER IF EXISTS project_report_activity")
            db.execute("DROP TABLE project_activity")
        db.execute("""
            WITH events AS (
                SELECT id AS project_id,NULL AS report_id,'project' AS kind,created_at AS received_at,
                       0 AS from_report,rowid AS source_order FROM projects
                UNION ALL
                SELECT project_id,id,kind,received_at,1,rowid FROM reports
                WHERE kind IN ('snapshot','hook_activity')
            )
            INSERT INTO activity_receipts(project_id,report_id,kind)
            SELECT e.project_id,e.report_id,e.kind FROM events e
            WHERE NOT EXISTS (
                SELECT 1 FROM activity_receipts a WHERE a.project_id=e.project_id AND a.report_id IS e.report_id
            )
            ORDER BY e.received_at,e.from_report,e.source_order
            """)
        db.execute("""
            INSERT OR IGNORE INTO activity_receipts(project_id,report_id,kind)
            SELECT project_id,id,kind FROM reports WHERE kind IN ('issue','usage') ORDER BY rowid
            """)
        db.execute("""
            CREATE TRIGGER IF NOT EXISTS activity_registration AFTER INSERT ON projects
            BEGIN
                INSERT INTO activity_receipts(project_id,report_id,kind) VALUES (NEW.id,NULL,'project');
            END
            """)
        db.execute("""
            CREATE TRIGGER IF NOT EXISTS activity_report AFTER INSERT ON reports
            WHEN NEW.kind IN ('issue','usage','snapshot','hook_activity')
            BEGIN
                INSERT INTO activity_receipts(project_id,report_id,kind) VALUES (NEW.project_id,NEW.id,NEW.kind);
            END
            """)
        db.execute("DROP VIEW IF EXISTS current_usage")
        db.execute(CURRENT_USAGE)
        db.execute(USAGE_ENTRIES)

    @staticmethod
    def migrate_issue_fix_versions(db, *, restore_notes):
        """补齐所属包和最近达标时间；首次迁移可从本轮关闭记录的唯一明确备注恢复修复版本。"""
        columns = {row["name"] for row in db.execute("PRAGMA table_info(issues)")}
        for name, kind in (("package_id", "TEXT"), ("last_at_fix", "INTEGER")):
            if name not in columns:
                db.execute(f"ALTER TABLE issues ADD COLUMN {name} {kind}")
        release_note = re.compile(r"已修复\s*[，,]\s*随\s*([A-Za-z0-9.+-]+)\s*发布[。.]?")
        for issue in db.execute("SELECT id,fingerprint,status,fixed_version,duplicate_of,package_id FROM issues").fetchall():
            issue_id = issue["id"]
            if not issue["package_id"]:
                reports = db.execute("""
                    SELECT payload FROM current_reports WHERE issue_id=? AND kind='issue' ORDER BY received_at,rowid
                    """, (issue_id,))
                for report in reports:
                    data = json.loads(report["payload"])
                    package, _ = issue_report_details(data)
                    if package and issue_fingerprint(data, package) == issue["fingerprint"]:
                        db.execute("UPDATE issues SET package_id=? WHERE id=?", (package["id"], issue_id))
                        break
            if restore_notes and issue["status"] == "closed" and issue["duplicate_of"] is None and not issue["fixed_version"]:
                notes = db.execute("""
                    SELECT note FROM history WHERE issue_id=:id AND status='closed' AND id>COALESCE((
                        SELECT MAX(id) FROM history WHERE issue_id=:id AND status NOT IN ('closed','duplicate')
                    ),0)
                    """, {"id": issue_id})
                versions = {match[1] for row in notes if (match := release_note.fullmatch(row["note"].strip()))
                            and package_version(match[1]) is not None}
                if len(versions) == 1:
                    db.execute("UPDATE issues SET fixed_version=? WHERE id=?", (versions.pop(), issue_id))
            refresh_last_at_fix(db, issue_id)

    @contextmanager
    def connect(self):
        """等待清理提交后打开新连接；普通上报及查询仍可并行。"""
        with self._connections:
            if not self._connections.wait_for(lambda: not self._resetting, DATABASE_WAIT_SECONDS):
                raise sqlite3.OperationalError("历史记录正在清理，请稍后重试。")
            self._active_connections += 1
        try:
            with self._open(self.path) as db:
                yield db
        finally:
            with self._connections:
                self._active_connections -= 1
                if not self._active_connections:
                    self._connections.notify_all()

    @staticmethod
    @contextmanager
    def _open(path):
        db = sqlite3.connect(path, timeout=DATABASE_WAIT_SECONDS)
        try:
            db.row_factory = sqlite3.Row
            db.create_function("issue_reaches_fix", 3, report_reaches_fix, deterministic=True)
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _retained_database(live, compact):
        """按现有库的实际结构重建，只复制继续接收上报和维护登录所需的数据。"""
        page_size = live.execute("PRAGMA page_size").fetchone()[0]
        compact.execute(f"PRAGMA page_size={page_size}")
        schema = live.execute("""
            SELECT type,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT GLOB 'sqlite_*'
            ORDER BY CASE type WHEN 'table' THEN 1 WHEN 'index' THEN 2 WHEN 'view' THEN 3 ELSE 4 END
            """).fetchall()
        for entry in schema:
            if entry["type"] != "trigger":
                compact.execute(entry["sql"])
        # 先保留登记，再启用登记触发器，避免把旧项目标为新到。
        for table, cols in (("projects", "id,name,team,token_hash,created_at"),
                            ("automatic_workspaces", "workspace,project_id,token_hash"),
                            ("issue_sequence", "singleton,last_id"),
                            ("database_maintenance", "id,last_success"),
                            ("sqlite_sequence", "name,seq")):
            placeholders = ",".join("?" for _ in cols.split(","))
            compact.executemany(f"INSERT INTO {table}({cols}) VALUES ({placeholders})",
                                live.execute(f"SELECT {cols} FROM {table}"))
        compact.executemany("INSERT INTO sessions(token_hash,username,csrf,expires_at,account_version) VALUES (?,?,?,?,?)",
                            live.execute("""SELECT token_hash,username,csrf,expires_at,account_version FROM sessions
                                 WHERE expires_at>? OR (expires_at=0 AND account_version IS NOT NULL)""", (now(),)))
        compact.execute("INSERT INTO dashboard_clock(id,revision,projects,issues,usage,history_edits) VALUES (?,?,?,?,?,?)",
                        tuple(live.execute("""SELECT id,revision+1,projects+1,issues+1,usage+1,history_edits+1
                                              FROM dashboard_clock WHERE id=1""").fetchone()))
        for entry in schema:
            if entry["type"] == "trigger":
                compact.execute(entry["sql"])
        version = live.execute("PRAGMA user_version").fetchone()[0]
        compact.execute(f"PRAGMA user_version={version}")
        compact.commit()

    def reset_history(self):
        """原子清空所有项目历史。仅最终回收文件空间失败时返回已提交的警告。"""
        with self._connections:
            if self._resetting:
                raise Conflict("历史记录正在清理，请稍后重试。")
            self._resetting = True
        try:
            with self._connections:
                if not self._connections.wait_for(lambda: self._active_connections == 0, DATABASE_WAIT_SECONDS):
                    raise Conflict("还有查询或上报正在使用数据库，请稍后重试清理。")
            with self._open(self.path) as live, self._open(":memory:") as compact:
                # SQLite 独占模式在 COMMIT 后仍持锁，其他进程也不能在复制凭据与写回之间插入记录。
                live.execute("PRAGMA locking_mode=EXCLUSIVE")
                live.execute("BEGIN EXCLUSIVE")
                if live.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                    raise Conflict("数据库未使用 WAL 模式，请重启服务后重试清理。")
                self._retained_database(live, compact)
                live.commit()
                # WAL 只写入保留内容所占的页面。进程中断由 SQLite 恢复整笔事务。
                compact.backup(live)
                self.dashboard_instance = secrets.token_hex(8)
                with self._timeline_lock:
                    self._timeline_cache.clear()
                try:
                    busy = live.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
                except sqlite3.Error as exc:
                    return f"历史记录已清空，SQLite 归还文件空间失败（{exc}），请释放可用空间后重试。"
                if busy:
                    return "历史记录已清空，数据库正忙，归还文件空间需要稍后重试。"
        except sqlite3.OperationalError as exc:
            if str(exc) in ("database is locked", "database table is locked"):
                raise Conflict("其他数据库连接正在查询或写入，请稍后重试清理。") from exc
            if str(exc) == "database or disk is full":
                raise Conflict("数据库磁盘没有足够空间写入清理事务，请先释放少量空间后重试。") from exc
            if str(exc) == "disk I/O error":
                raise Conflict("数据库文件读写失败，请检查服务磁盘的可用空间和读写状态后重试。") from exc
            raise
        finally:
            with self._connections:
                self._resetting = False
                self._connections.notify_all()

    def register(self, project_id, name, team):
        token = secrets.token_urlsafe(36)
        try:
            with self.connect() as db:
                db.execute("INSERT INTO projects VALUES (?, ?, ?, ?, ?, NULL)",
                           (project_id, name, team, digest(token), now()))
        except sqlite3.IntegrityError as exc:
            raise Conflict("该项目标识已存在。") from exc
        return token

    def rotate(self, project_id):
        token = secrets.token_urlsafe(36)
        with self.connect() as db:
            changed = db.execute("UPDATE projects SET token_hash=? WHERE id=?", (digest(token), project_id))
            if not changed.rowcount:
                return None
        return token

    def update_team(self, project_id, team, previous):
        """更新维护者填写的团队。相同结果可以重试，过期编辑需要重新读取。"""
        with self.connect() as db:
            updated = db.execute("UPDATE projects SET team=? WHERE id=? AND team IN (?,?)",
                                 (team, project_id, previous, team))
            if updated.rowcount:
                return {"id": project_id, "team": team}
            if db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                return None
            raise Conflict("团队已被更新，请重新打开后再修改。")

    def delete_project(self, project_id):
        """删除项目及其上报，按剩余发生记录更新共享问题。"""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            affected = db.execute("SELECT DISTINCT issue_id FROM reports WHERE project_id=? AND issue_id IS NOT NULL",
                                  (project_id,)).fetchall()
            db.execute("DELETE FROM reports WHERE project_id=?", (project_id,))
            db.execute("DELETE FROM automatic_workspaces WHERE project_id=?", (project_id,))
            deleted = db.execute("DELETE FROM projects WHERE id=?", (project_id,)).rowcount
            for (issue_id,) in affected:
                first, last = db.execute("SELECT MIN(observed_at), MAX(observed_at) FROM reports WHERE issue_id=?",
                                         (issue_id,)).fetchone()
                if first is None:
                    self._delete_issue_records(db, [issue_id])
                else:
                    db.execute("UPDATE issues SET first_seen=?,last_seen=? WHERE id=?", (first, last, issue_id))
                    refresh_last_at_fix(db, issue_id)
            return bool(deleted)

    def authorize_project(self, project_id, token):
        with self.connect() as db:
            row = db.execute("SELECT token_hash FROM projects WHERE id=?", (project_id,)).fetchone()
        return row is not None and hmac.compare_digest(row["token_hash"], digest(token))

    def start_session(self, user, account_version):
        """旧会话按原期限清理，新会话通过登录时的账号版本验证。"""
        token, csrf = secrets.token_urlsafe(36), secrets.token_urlsafe(24)
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE expires_at>0 AND expires_at<=?", (now(),))
            db.execute("DELETE FROM sessions WHERE username=? AND account_version<>?", (user, account_version))
            db.execute("INSERT INTO sessions(token_hash,username,csrf,expires_at,account_version) VALUES (?,?,?,0,?)",
                       (digest(token), user, csrf, account_version))
        return token, csrf

    def session(self, token):
        with self.connect() as db:
            row = db.execute("""
                SELECT username,csrf,account_version FROM sessions WHERE token_hash=?
                AND (expires_at>? OR (expires_at=0 AND account_version IS NOT NULL))
                """, (digest(token), now())).fetchone()
        return dict(row) if row is not None else None

    def end_session(self, token):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (digest(token),))

    @staticmethod
    def authorize_workspace(db, project_id, workspace, token, name, allow_registration):
        """在接收事务内登记工作区，后续请求只接收该工作区自己的凭据。"""
        credential = db.execute("SELECT project_id, token_hash FROM automatic_workspaces WHERE workspace=?",
                                (workspace,)).fetchone()
        token_hash = digest(token)
        if credential is not None:
            if credential["project_id"] != project_id or not hmac.compare_digest(credential["token_hash"], token_hash):
                raise PermissionError()
            return
        project = db.execute("SELECT id FROM projects WHERE id=?", (project_id,)).fetchone()
        if project is not None and db.execute("SELECT 1 FROM automatic_workspaces WHERE project_id=? LIMIT 1",
                                             (project_id,)).fetchone() is None:
            raise Conflict("此项目标识已用于维护端登记。")
        if not allow_registration():
            raise EnrollmentLimit()
        if project is None:
            db.execute("INSERT INTO projects VALUES (?, ?, ?, ?, ?, NULL)",
                       (project_id, name, "", "", now()))
        db.execute("INSERT INTO automatic_workspaces VALUES (?, ?, ?)", (workspace, project_id, token_hash))

    def ingest(self, project_id, event, token, *, automatic_name=None, allow_registration=None):
        """接受与凭据绑定的上报，同一项目的同一记录重复提交时复用回执。"""
        stamp = now()
        content = encoded(event)
        payload_hash = digest(content)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if automatic_name is None:
                auth = db.execute("SELECT token_hash FROM projects WHERE id=?", (project_id,)).fetchone()
                if auth is None or not hmac.compare_digest(auth["token_hash"], digest(token)):
                    raise PermissionError()
            else:
                self.authorize_workspace(db, project_id, event["workspace"], token, automatic_name, allow_registration)
            if retired_feedback(event["kind"], event["data"]):
                return (False, None, stamp)
            existing = db.execute("""
                SELECT digest,issue_id,received_at FROM reports WHERE project_id=:project AND id=:id
                UNION ALL
                SELECT digest,NULL,received_at FROM archived_report_receipts WHERE project_id=:project AND report_id=:id
                LIMIT 1
                """, {"project": project_id, "id": event["id"]}).fetchone()
            if existing is not None:
                if existing["digest"] != payload_hash:
                    raise Conflict("同一个记录标识已经关联到不同内容。")
                return (False, existing["issue_id"], existing["received_at"])
            if event["kind"] == "issue":
                validate_issue_attribution(event["data"])
            historical_detail = event["kind"] in ("usage", "task", "workflow") or (
                event["kind"] == "implementation" and event["data"]["stage"] == "editor-module"
            )
            if historical_detail and event["observed_at"] < stamp - ARCHIVE_REPORT_DAYS * 86400:
                return (False, None, stamp)
            issue_id = self.attach_issue(db, event) if event["kind"] == "issue" else None
            data = event["data"]
            # 已归档的执行遇到迟到回执时只补足其历史发起方，保持一个操作身份。
            if event["kind"] == "usage" and data.get("action_operation"):
                driver = data.get("driver") or ("codex" if data.get("source") == "codex" else None)
                if driver in ("editor", "codex"):
                    db.execute("""
                        UPDATE archived_action_drivers SET source=:driver WHERE project_id=:project
                        AND workspace=:workspace AND operation_id=:operation_id AND module=:module AND operation=:operation
                        AND (source='legacy' OR (source='editor' AND :driver='codex'))
                        """, {"project": project_id, "workspace": event["workspace"], "operation_id": data["action_operation"],
                              "module": data["module"], "operation": data["operation"], "driver": driver})
            project_fields = []
            if event["kind"] == "implementation":
                data = {key: value for key, value in data.items() if key not in ("attempt", "sequence", "milliseconds")}
                project_fields = self.implementation_project_changes(db, project_id, event, data)
            db.execute("INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (project_id, event["id"], event["workspace"], event["kind"],
                        payload_hash, encoded(data), event["observed_at"], stamp, issue_id))
            if event["kind"] == "implementation" and "call_times" in data:
                first = 1
                for call_time, same_second in groupby(data["call_times"]):
                    last = first + sum(1 for _ in same_second) - 1
                    db.execute("INSERT INTO play_call_spans VALUES (?,?,?,?,?)",
                               (project_id, event["id"], first, last, call_time))
                    first = last + 1
            if project_fields:
                db.execute("""
                    INSERT INTO activity_receipts(project_id,report_id,kind,project_fields) VALUES (?,?,'project-change',?)
                    """, (project_id, event["id"], encoded(project_fields)))
            elif event["kind"] == "implementation":
                db.execute("""
                    INSERT INTO activity_receipts(project_id,report_id,kind)
                    SELECT project_id,report_id,'implementation' FROM implementation_usage
                    WHERE project_id=? AND report_id=?
                    """, (project_id, event["id"]))
            db.execute("UPDATE projects SET last_seen=? WHERE id=?", (stamp, project_id))
            return (True, issue_id, stamp)

    @staticmethod
    def implementation_project_changes(db, project_id, event, data):
        """项目提醒只跟随实施配置、连接状态和构建结果的实际变化。"""
        stage = data["stage"]
        if stage == "player-build":
            if data["platform"] not in ("Android", "iOS", "WebGL") or data["build_kind"] == "scripts":
                return []
            development = str(data["development"]).lower()
            batch_mode = str(bool(data.get("batch_mode"))).lower()
            key = f"build:{data['platform']}:{data['build_kind']}:{development}:{batch_mode}"
            return [key]
        if stage not in ("workspace", "unity-mcp-connection"):
            return []

        previous = db.execute("""
            SELECT observed_at,payload FROM reports WHERE project_id=? AND workspace=? AND kind='implementation'
              AND json_extract(payload,'$.stage')=?
            ORDER BY observed_at DESC,received_at DESC,rowid DESC LIMIT 1
            """, (project_id, event["workspace"], stage)).fetchone()
        if previous is not None and previous["observed_at"] > event["observed_at"]:
            return []
        before = json.loads(previous["payload"]) if previous is not None else {}
        if stage == "unity-mcp-connection":
            return ["unity-mcp"] if before.get("state") != data["state"] else []

        fields = [tool for tool, state in data["tools"].items() if before.get("tools", {}).get(tool) != state]
        if any(before.get(field) != data.get(field) for field in ("platform", "channel", "mode")):
            fields.append("coordinate")
        return fields

    @staticmethod
    def attach_issue(db, event):
        """按稳定归属累计全部发生，另记所属包达到修复版本的最近时间。"""
        item = event["data"]
        timestamp = event["observed_at"]
        package, _ = issue_report_details(item)
        package_id = package["id"] if package else None
        fingerprint = issue_fingerprint(item, package)
        row = db.execute("""
            SELECT target.id,target.package_id,target.fixed_version,i.duplicate_of FROM issues i
            JOIN issues target ON target.id=COALESCE(i.duplicate_of,i.id) WHERE i.fingerprint=?
            """, (fingerprint,)).fetchone()
        if row is None:
            # 已删除的问题编号不能重新指向不同的问题。旧数据库从当前最大编号继续分配。
            db.execute("UPDATE issue_sequence SET last_id=MAX(last_id,(SELECT COALESCE(MAX(id),0) FROM issues))+1")
            result = db.execute(
                """INSERT INTO issues (id, fingerprint, code, area, title, priority, first_seen, last_seen, package_id)
                   VALUES ((SELECT last_id FROM issue_sequence), ?, ?, ?, ?, ?, ?, ?, ?)""",
                (fingerprint, item["code"], item["area"], item["title"], item.get("priority", "P2"), timestamp, timestamp, package_id))
            return result.lastrowid
        # 合并进来的其他问题不能替目标问题指定所属包。
        owner = row["package_id"] or (package_id if row["duplicate_of"] is None else None)
        if owner and not row["package_id"] and row["fixed_version"]:
            # 首次取得目标问题的所属包后，此前并入的报告也有了可比较的对象。
            db.execute("UPDATE issues SET package_id=? WHERE id=?", (owner, row["id"]))
            refresh_last_at_fix(db, row["id"])
        qualifies = package_reaches_fix(package, owner, row["fixed_version"])
        db.execute("""
            UPDATE issues SET first_seen=MIN(first_seen,:seen),last_seen=MAX(last_seen,:seen),package_id=:owner,
                last_at_fix=CASE WHEN :qualifies THEN MAX(:seen,COALESCE(last_at_fix,:seen)) ELSE last_at_fix END
            WHERE id=:id
            """, {"seen": timestamp, "owner": owner, "qualifies": qualifies, "id": row["id"]})
        return row["id"]

    @staticmethod
    def project_report_summary(db):
        """两张项目列表共用各工作区的环境、实际载入版本和项目已确认的工具配置。"""
        latest = db.execute("""
            SELECT workspace, project_id, observed_at, received_at, json_extract(payload,'$.framework') AS framework,
                   json_extract(payload,'$.unity') AS unity,
                   json_extract(payload,'$.coverage') AS coverage
            FROM (
                SELECT *, rowid AS report_order, ROW_NUMBER() OVER (
                    PARTITION BY project_id, workspace ORDER BY observed_at DESC, received_at DESC, rowid DESC) AS n
                FROM reports WHERE kind='snapshot'
            ) WHERE n=1 ORDER BY observed_at DESC,received_at DESC,report_order DESC
            """)
        implementation = db.execute("""
            SELECT project_id,workspace,observed_at,received_at,
                   json_extract(payload,'$.tools') AS tools,
                   json_extract(payload,'$.framework') AS framework,
                   json_extract(payload,'$.requested_framework') AS requested_framework,
                   json_extract(payload,'$.editor_framework') AS editor_framework
            FROM (
                SELECT *, rowid AS report_order, ROW_NUMBER() OVER (
                    PARTITION BY project_id,workspace ORDER BY observed_at DESC,received_at DESC,rowid DESC
                ) AS n FROM reports WHERE kind='implementation' AND json_extract(payload,'$.stage')='workspace'
            ) WHERE n=1 ORDER BY observed_at DESC,received_at DESC,report_order DESC
            """)
        return {"workspaces": list(map(dict, latest)),
                "configured_tools": Database.configured_implementation_tools(db),
                "implementation": [{**dict(item), "tools": json.loads(item["tools"])} for item in implementation]}

    @staticmethod
    def issue_counts(db):
        """按维护台两种状态统计全部有效问题。"""
        return dict(db.execute(f"""
            SELECT COUNT(CASE WHEN status='open' THEN 1 END) AS active,
                   COUNT(CASE WHEN status='closed' THEN 1 END) AS handled
            FROM (SELECT {MAINTAINER_ISSUE_STATUS} AS status FROM issues WHERE code!=?)
            """, (RETIRED_SDK_ISSUE,)).fetchone())

    def overview(self, days, *, activity_after=None, previous_read=None, include_lists=True):
        """从同一份数据库快照读取维护台数据和浏览器尚需判断的上报。"""
        stamp = now()
        since = stamp - days * 86400
        with self.connect() as db:
            db.execute("BEGIN")
            projects = db.execute("""
                SELECT p.id, p.name, p.team, p.created_at, p.last_seen, h.last_hook_run
                FROM projects AS p LEFT JOIN (
                    SELECT project_id, MAX(observed_at) AS last_hook_run
                    FROM reports WHERE kind='hook_activity' GROUP BY project_id
                ) AS h ON h.project_id=p.id ORDER BY p.name, p.id
                """)
            snapshot_count = db.execute("SELECT COUNT(*) FROM reports WHERE kind='snapshot' AND observed_at>=?",
                                        (now() - 86400,)).fetchone()[0]
            usage_modules = db.execute("""
                SELECT DISTINCT module FROM maintainer_usage WHERE observed_at>=? ORDER BY module
                """, (since,))
            codex_activity = db.execute("""
                SELECT project_id, COUNT(*) AS turns, COUNT(DISTINCT workspace) AS workspaces,
                       MAX(observed_at) AS last_task, MAX(received_at) AS last_report
                FROM reports WHERE kind='task' AND observed_at>=? GROUP BY project_id
                """, (since,))
            codex_modules = db.execute("""
                SELECT project_id,module,COUNT(*) AS calls,
                       COUNT(CASE WHEN entry='skill' THEN 1 END) AS skill_calls,
                       COUNT(CASE WHEN outcome IN ('failed','blocked') THEN 1 END) AS problems,
                       MAX(observed_at) AS last_used
                FROM usage_entries WHERE observed_at>=? AND source='codex'
                GROUP BY project_id,module ORDER BY calls DESC,skill_calls DESC,module,project_id
                """, (since,))
            activity_totals = dict.fromkeys(ACTIVITY_SECTIONS, 0)
            activity_totals.update(db.execute("SELECT section, COUNT(*) FROM dashboard_activity GROUP BY section"))
            result = {"projects": list(map(dict, projects)), **self.project_report_summary(db),
                      "usage_modules": [row["module"] for row in usage_modules],
                      "issue_counts": self.issue_counts(db), "activity_totals": activity_totals,
                      "codex_activity": list(map(dict, codex_activity)),
                      "codex_modules": [dict(row, skill_turns=row["skill_calls"]) for row in codex_modules],
                      "snapshot_count_24h": snapshot_count, "server_time": now(), "days": days}
            if include_lists:
                result["usage"], _ = self.usage_rows(db, since)
                result["issues"], _ = self.issue_rows(db)
            if activity_after is not None:
                result["activity"] = self.activity_since(db, activity_totals, activity_after, previous_read or {},
                                                         stamp - RECENT_REPORT_DAYS * 86400)
            return result

    def dashboard_page(self, view, days, after, previous_read, known):
        """按栏目读取页面数据；只返回发生变化的未读分组，并与本次变更编号共用读事务。"""
        stamp = now()
        with self.connect() as db:
            db.execute("BEGIN")
            clock = db.execute("SELECT * FROM dashboard_clock WHERE id=1").fetchone()
            versions = {key: f"{self.dashboard_instance}:{clock[key]}" for key in ACTIVITY_SECTIONS}
            # 跨过单条上报或批中某次调用的时间都要刷新；三个时间下界均可通过索引直接定位。
            cutoff = stamp - RECENT_REPORT_DAYS * 86400
            first = [db.execute("SELECT MIN(observed_at) FROM reports WHERE kind=? AND observed_at>=?",
                                (kind, cutoff)).fetchone()[0] for kind in ("usage", "implementation")]
            first.append(db.execute("SELECT MIN(observed_at) FROM play_call_spans WHERE observed_at>=?", (cutoff,)).fetchone()[0])
            versions["usage"] += ":" + str(min((value for value in first if value is not None), default=0))
            changed = [key for key in versions if versions[key] != known.get(key)]
            totals = {}
            for key in changed:
                if key in previous_read and key not in after:
                    totals[key] = db.execute("SELECT COUNT(*) FROM dashboard_activity WHERE section=?", (key,)).fetchone()[0]
            result = {"server_time": stamp, "revision": f"{self.dashboard_instance}:{clock['revision']}",
                      "versions": versions, "activity": self.activity_since(db, totals, after, previous_read, cutoff, changed)}
            if view == "changes":
                return result
            result["projects"] = list(map(dict, db.execute(
                "SELECT id,name,team,created_at,last_seen FROM projects ORDER BY name,id")))
            if view in ("projects", "overview"):
                result.update(self.project_report_summary(db))
            if view == "overview":
                result["issue_counts"] = self.issue_counts(db)
            elif view == "projects":
                result["snapshot_count_24h"] = db.execute(
                    "SELECT COUNT(*) FROM reports WHERE kind='snapshot' AND observed_at>=?", (stamp - 86400,)).fetchone()[0]
            elif view == "analysis":
                result["usage_modules"] = [row[0] for row in db.execute(
                    "SELECT DISTINCT module FROM maintainer_usage WHERE observed_at>=? ORDER BY module", (stamp - days * 86400,))]
            return result

    @staticmethod
    def activity_since(db, totals, after, previous_read, cutoff, selected=ACTIVITY_SECTIONS):
        """按栏目返回接收编号与所属条目，首次读取得出起点，兼容旧版已读数量。"""
        latest = db.execute("SELECT COALESCE(MAX(seq),0) FROM sqlite_sequence WHERE name='activity_receipts'").fetchone()[0]
        starts = dict.fromkeys(selected, latest)
        for section in selected:
            if section in after:
                starts[section] = min(after[section], latest)
            elif 0 <= (seen := previous_read.get(section, -1)) < totals.get(section, 0):
                starts[section] = 0 if not seen else db.execute("""
                    SELECT id FROM dashboard_activity WHERE section=? ORDER BY id LIMIT 1 OFFSET ?
                    """, (section, seen - 1)).fetchone()[0]
        sections = {section: {"after": start, "items": []} for section, start in starts.items()}
        queries = {
            "projects": """SELECT a.id,a.project_id FROM activity_receipts a WHERE a.id>:start AND (
                a.kind IN ('snapshot','hook_activity','project-change') OR (a.kind='project' AND NOT EXISTS (
                    SELECT 1 FROM automatic_workspaces w WHERE w.project_id=a.project_id AND
                    (SELECT kind FROM current_reports r WHERE r.project_id=a.project_id ORDER BY rowid LIMIT 1)
                    IN ('snapshot','hook_activity')))) ORDER BY a.id""",
            "issues": f"""SELECT a.id,CAST(r.issue_id AS TEXT) FROM activity_receipts a
                JOIN current_reports r ON r.project_id=a.project_id AND r.id=a.report_id JOIN issues i ON i.id=r.issue_id
                WHERE a.id>:start AND a.kind='issue' AND r.kind='issue' AND {ISSUE_NOTIFY} ORDER BY a.id""",
        }
        for section, start in starts.items():
            if section == "usage":
                sections[section]["call_ranges"] = {}
            if start >= latest:
                continue
            if section == "usage":
                Database.usage_activity(db, sections[section], start, cutoff)
            else:
                sections[section]["items"] = [tuple(row) for row in db.execute(queries[section], {"start": start})]
        project_changes = {}
        project_ids = [number for number, _ in sections.get("projects", {}).get("items", [])]
        if project_ids:
            for row in db.execute("""
                SELECT id,kind,report_id,project_fields FROM activity_receipts
                WHERE id IN (SELECT value FROM json_each(?))
                """, (encoded(project_ids),)):
                project_changes[row["id"]] = {
                    "kind": row["kind"], "report_id": row["report_id"],
                    "fields": json.loads(row["project_fields"] or "[]"),
                }
        return {"latest": latest, "sections": sections, "project_changes": project_changes}

    @staticmethod
    def usage_activity(db, section, start, cutoff):
        """按时间线的原始调用序号合并可见区间；普通单行只保留原有接收编号和分组键。"""
        ctes = timeline_spans(None, "activity_id>:start AND observed_at>=:since")
        rows = db.execute("WITH " + ",\n".join(ctes) + f"""
            SELECT activity_id,json_array({USAGE_GROUP}) AS item,first_index,last_index,batch_size
            FROM spans ORDER BY activity_id,first_index
            """, {"start": start, "since": cutoff})
        items = section["items"]
        for receipt, key, first, last, size in rows:
            if not items or items[-1][0] != receipt:
                items.append((receipt, key))
            if size > 1:
                # 历史客户端允许乱序调用时间；跨窗后，同批可见序号不一定连续。
                ranges = section["call_ranges"].setdefault(receipt, [])
                if ranges and ranges[-1][1] + 1 == first:
                    ranges[-1][1] = last
                else:
                    ranges.append([first, last])

    def list_usage(self, days, *, project_id="", module="", source="", entry=None, sort="count", page=None, unread=None,
                   play_view=""):
        """读取选定时间范围及筛选条件下的使用汇总。"""
        with self.connect() as db:
            db.execute("BEGIN")
            return self.usage_rows(db, now() - days * 86400, project_id=project_id, module=module,
                                   source=source, entry=entry, sort=sort, page=page, unread=unread, play_view=play_view)

    @staticmethod
    def usage_scope(bindings, unread, activity_source="maintainer_usage"):
        """分析与列表均保留匹配未读条目的完整期内次数。"""
        if unread is None:
            return USAGE_SCOPE
        bindings.update(unread, usage_unread_since=now() - RECENT_REPORT_DAYS * 86400)
        return f"""
        {USAGE_SCOPE} AND json_array({USAGE_GROUP}) IN (
            SELECT item FROM ({RECENT_USAGE_ACTIVITY.format(source=activity_source)}) WHERE {UNREAD_IDS}
        )
        """

    @staticmethod
    def usage_rows(db, since, *, project_id="", module="", source="", entry=None, sort="count", page=None, unread=None,
                   play_view=""):
        """汇总筛选范围内的次数，并从最近一次发生记录关联上报人。"""
        order = "last_used DESC, count DESC" if sort == "latest" else "count DESC, last_used DESC"
        bindings = {"since": since, "project": project_id, "module": module, "source": source, "entry": entry}
        scope = Database.usage_scope(bindings, unread)
        matching = f"WITH matching_usage AS (SELECT * FROM maintainer_usage WHERE {scope})"
        operation_filter = {
            "grouped": f"WHERE NOT ({EDITOR_PLAY_MODULE_USAGE})",
            "modules": f"WHERE {EDITOR_PLAY_MODULE_USAGE}",
        }.get(play_view, "")
        groups = f"SELECT 1 FROM matching_usage {operation_filter} GROUP BY {USAGE_GROUP}"
        query = f"""
            {matching}, ranked AS (
                SELECT usage.*, COUNT(*) OVER same_operation AS count,
                       SUM(development_call) OVER same_operation AS development_calls,
                       SUM(play_calls) OVER same_operation AS total_play_calls,
                       ROW_NUMBER() OVER (same_operation ORDER BY {USAGE_OCCURRENCE_ORDER}) AS recent
                FROM matching_usage AS usage {operation_filter}
                WINDOW same_operation AS (PARTITION BY {USAGE_GROUP})
            ), operation_rows AS (
                SELECT {USAGE_GROUP}, json_array({USAGE_GROUP}) AS activity_key,
                       count,development_calls,total_play_calls AS play_calls,usage.observed_at AS last_used,
                       json_extract(snapshot.payload,'$.git_user_name') AS git_user_name,
                       json_extract(snapshot.payload,'$.gitlab_username') AS gitlab_username,
                       snapshot.observed_at AS snapshot_at
                FROM ranked AS usage
                LEFT JOIN (SELECT rowid,payload,observed_at FROM reports WHERE kind='snapshot') AS snapshot
                  ON snapshot.rowid=({USAGE_SNAPSHOT_REPORT})
                WHERE usage.recent=1
            )
            """
        if play_view == "grouped":
            # Play 摘要先压成每项目一行，再参与排序与分页；明细继续使用原有未读标识。
            groups += f" UNION ALL SELECT 1 FROM matching_usage WHERE {EDITOR_PLAY_MODULE_USAGE} GROUP BY project_id"
            query += f"""
                SELECT * FROM (
                    SELECT *, NULL AS play_groups FROM operation_rows
                    UNION ALL
                    SELECT project_id,'','editor-module','','','editor','play',NULL,
                           COUNT(*),0,SUM(play_calls),MAX(observed_at),NULL,NULL,NULL,
                           json_group_array(DISTINCT json_array({USAGE_GROUP}))
                    FROM matching_usage WHERE {EDITOR_PLAY_MODULE_USAGE}
                    GROUP BY project_id
                ) ORDER BY {order}, {USAGE_GROUP}
                """
        else:
            query += f"SELECT * FROM operation_rows ORDER BY {order}, {USAGE_GROUP}"
        rows, pagination = select_list_page(db, query, f"{matching} SELECT COUNT(*) FROM ({groups})", bindings, page)
        items = list(map(dict, rows))
        if play_view == "grouped":
            for item in items:
                groups_json = item.pop("play_groups")
                if groups_json is not None:
                    keys = json.loads(groups_json)
                    item["play_summary"] = {
                        "module_count": len({MODULE_ALIASES.get(key[1], key[1]) for key in keys}),
                        "activity_keys": [encoded(key) for key in keys],
                    }
        return items, pagination

    def list_usage_occurrences(self, days, activity_key, page):
        """读取去重后的每次操作及同一工作区当时已有的环境。"""
        with self.connect() as db:
            db.execute("BEGIN")
            scope = f"FROM maintainer_usage WHERE observed_at>=:since AND json_array({USAGE_GROUP})=:item"
            query = f"""
                SELECT usage.observed_at,usage.play_calls,usage.framework,
                       COALESCE(NULLIF(usage.unity,'unknown'),json_extract(snapshot.payload,'$.unity')) AS unity,
                       json_extract(snapshot.payload,'$.git_user_name') AS git_user_name,
                       json_extract(snapshot.payload,'$.gitlab_username') AS gitlab_username,
                       json_extract(snapshot.payload,'$.operating_system') AS operating_system,
                       snapshot.observed_at AS snapshot_at
                FROM (SELECT project_id,workspace,observed_at,play_calls,framework,unity,activity_id {scope}) AS usage
                LEFT JOIN reports AS snapshot ON snapshot.rowid=({USAGE_SNAPSHOT_REPORT})
                ORDER BY {USAGE_OCCURRENCE_ORDER}
                """
            rows, pagination = select_list_page(db, query, f"SELECT COUNT(*) {scope}",
                                                {"since": now() - days * 86400, "item": activity_key}, page)
            return list(map(dict, rows)), pagination

    def _timeline_summary(self, key, revision, since, read):
        """在相同数据版本内复用统计，窗口越过最早一条记录时重新读取。仅保留最近 64 个筛选。"""
        key = (key, revision)
        with self._timeline_lock:
            cached = self._timeline_cache.get(key)
            if cached is not None:
                original_since, oldest, result = cached
                if original_since <= since and (oldest is None or since <= oldest):
                    self._timeline_cache.move_to_end(key)
                    return result, oldest
        result, oldest = read()
        with self._timeline_lock:
            self._timeline_cache[key] = (since, oldest, result)
            self._timeline_cache.move_to_end(key)
            if len(self._timeline_cache) > 64:
                self._timeline_cache.popitem(last=False)
        return result, oldest

    def usage_timeline_options(self, days, through=None, *, with_validity=False):
        """从同一快照返回筛选候选和最早失效时间，供翻页时判断能否继续使用。"""
        ctes = timeline_spans(through, "observed_at>=:since")
        ctes.append("options_source AS (" + timeline_environment("spans", through) + ")")
        fields = ", ".join(f"json_group_array(DISTINCT {expr}) AS {field}" for field, expr in TIMELINE_FIELDS.items())
        with self.connect() as db:
            db.execute("BEGIN")
            revision = self.timeline_revision(db, through)
            since = now() - days * 86400

            def read_options():
                """提取本窗口可选值和最早发生时间，同一秒的记录同时移出窗口。"""
                row = db.execute("WITH " + ",\n".join(ctes) + f" SELECT MIN(observed_at) AS oldest,{fields} FROM options_source",
                                 {"since": since, "through": through}).fetchone()
                options = {field: sorted(json.loads(row[field])) for field in TIMELINE_FIELDS}
                options["module"] = sorted({MODULE_ALIASES.get(value, value) for value in options["module"]})
                return options, row["oldest"]

            options, oldest = self._timeline_summary(("options", days, through), revision, since, read_options)
        if with_validity:
            return {"options": options, "revision": revision,
                    "expires_at": None if oldest is None else oldest + days * 86400 + 1}
        return options

    def list_usage_timeline(self, days, *, project_id="", module="", source="", entry=None, operation="", outcome="",
                            framework="", unity="", reporter="", os="", page=(1, 50), unread=None, through=None,
                            exact_filters=None, excluded_filters=None):
        """逐次返回操作流水。筛选、同秒并列顺序和总行数均在分页前确定。"""
        number, size = page
        bindings = {"project": project_id, "module": module, "source": source,
                    "entry": entry, "operation": operation, "outcome": outcome, "framework": framework,
                    "unity": unity, "reporter": reporter, "os": os, "through": through}
        scope = USAGE_SCOPE
        if unread is not None:
            bindings.update(unread)
            scope += """ AND activity_id>:unread_after AND activity_id<=:unread_through
                         AND activity_id NOT IN (SELECT value FROM json_each(:unread_viewed))"""
        for column in ("operation", "framework"):
            if bindings[column]:
                scope += f" AND instr(lower({column}),lower(:{column}))>0"
        if outcome:
            scope += " AND outcome=:outcome"
        env_filters = []
        for value, column in (("unity", "unity"), ("reporter", "git_user_name")):
            if bindings[value]:
                env_filters.append(f"instr(lower({column}),lower(:{value}))>0")
        if os:
            env_filters.append("operating_system=:os")
        for field, condition in usage_filter_conditions(bindings, exact_filters, excluded_filters):
            if field in TIMELINE_ENV_FIELDS:
                env_filters.append(condition)
            else:
                scope += " AND " + condition
        ctes = timeline_spans(through, scope)
        source_spans = filtered_timeline_spans(ctes, through, env_filters)
        partial = {}
        for receipt, index in json.loads(bindings.get("unread_partial", "[]")):
            partial.setdefault(receipt, set()).add(index)
        slots = "last_index-first_index+1"
        if partial:
            slots += """-(SELECT COUNT(*) FROM timeline_viewed v WHERE v.receipt=u.activity_id
                          AND v.call_index BETWEEN u.first_index AND u.last_index)"""
        ctes.append(f"eligible AS (SELECT u.*,{slots} AS slots FROM {source_spans} u)")
        base = "WITH " + ",\n".join(ctes)
        with self.connect() as db:
            db.execute("BEGIN")
            revision = self.timeline_revision(db, through)
            cache_key = ("total", days, digest(encoded(bindings)))
            bindings.update(since=now() - days * 86400, limit=size)
            if partial:
                db.execute("""CREATE TEMP TABLE timeline_viewed (
                    receipt INTEGER,call_index INTEGER,PRIMARY KEY(receipt,call_index)) WITHOUT ROWID""")
                db.executemany("INSERT INTO timeline_viewed VALUES (?,?)",
                               ((receipt, i) for receipt, indices in partial.items() for i in indices))
            def read_total():
                """同一次统计确定总调用数、是否有跨行批次和窗口失效边界。"""
                row = db.execute(base + """
                    SELECT COALESCE(SUM(slots),0),MAX(slots),MIN(observed_at)
                    FROM eligible WHERE slots>0
                    """, bindings).fetchone()
                return (row[0], row[1]), row[2]

            (total, max_slots), _ = self._timeline_summary(cache_key, revision, bindings["since"], read_total)
            number = min(number, max(1, (total + size - 1) // size))
            offset = (number - 1) * size
            pagination = {"page": number, "page_size": size, "total": total, "revision": revision,
                          "as_of": bindings["since"] + days * 86400}
            if not total:
                return [], pagination
            if offset and max_slots > 1:
                # 每段至少有一次可见调用，超出本页末位的段不会影响页内排名。
                base += f""", candidates AS (
                    SELECT * FROM eligible WHERE slots>0 ORDER BY {TIMELINE_ORDER} LIMIT :offset+:limit
                ), ranked AS (
                    SELECT *,SUM(slots) OVER (ORDER BY {TIMELINE_ORDER} ROWS UNBOUNDED PRECEDING) AS end_rank
                    FROM candidates
                ), page_spans AS (SELECT * FROM ranked WHERE end_rank>:offset AND end_rank-slots<:offset+:limit)"""
            else:
                # 每段只有一次可见调用时直接按段翻页，等价于按展开后的调用翻页。
                base += f""", page_spans AS (
                    SELECT *,slots+:offset AS end_rank FROM eligible WHERE slots>0
                    ORDER BY {TIMELINE_ORDER} LIMIT :limit OFFSET :offset
                )"""
            page_query = "SELECT * FROM page_spans" if env_filters else timeline_environment("page_spans", through)
            query = f"{base} {page_query} ORDER BY {TIMELINE_ORDER}"
            rows = db.execute(query, bindings | {"offset": offset})
            return timeline_page_items(rows, partial, offset, size), pagination

    def list_workflow(self, project_id, trace, page):
        """兼容内部调用方只取协作记录和分页的接口。"""
        result = self.workflow_page(project_id, trace, page, include_coverage=False)
        return result["workflow"], result["pagination"]

    def workflow_page(self, project_id, trace, page, *, workspace="", gap="", as_of=None, include_coverage=True):
        """在同一读取事务中返回明细，并为无追踪筛选的首页汇总整窗证据。"""
        through = now() if as_of is None else as_of
        with self.connect() as db:
            db.execute("BEGIN")
            bindings = {"project": project_id, "trace": trace, "workspace": workspace,
                        "since": through - RECENT_REPORT_DAYS * 86400, "through": through}
            if gap:
                return self.workflow_gaps(db, bindings, gap, page)
            scope = "FROM reports WHERE project_id=:project AND kind='workflow' AND observed_at BETWEEN :since AND :through"
            if trace:
                scope += " AND (json_extract(payload,'$.trace')=:trace OR json_extract(payload,'$.receipt')=:trace)"
            if workspace:
                scope += " AND workspace=:workspace"
            rows, pagination = select_list_page(db, f"SELECT workspace,observed_at,payload {scope} "
                                                "ORDER BY observed_at DESC,rowid DESC",
                                                f"SELECT COUNT(*) {scope}", bindings, page)
            result = {"workflow": list(map(self.decode, rows)), "pagination": pagination}
            if include_coverage and not trace and not workspace and page[0] == 1:
                result["coverage"] = self.workflow_coverage(db, bindings)
            return result

    @staticmethod
    def workflow_gaps(db, bindings, gap, page):
        """缺口共用汇总的逐轮判据，只返回当前页的时间、操作和追踪键。"""
        if gap not in WORKFLOW_GAPS:
            raise ValueError("未知的协作缺口。")
        number, size = page
        # 本页和总数在同一次查询计算；超过末页时与其他列表一样回到最后一页。
        rows = db.execute(WORKFLOW_TRACES + f"""
            , starts AS (
                SELECT workspace,trace,operation, MIN(observed_at) AS observed_at
                FROM evidence WHERE is_prompt GROUP BY workspace,trace
            ), ranked AS (
                SELECT workspace,trace,observed_at,
                       CASE WHEN :gap='missing_execution_receipt' THEN missing_operation ELSE starts.operation END AS operation,
                       ROW_NUMBER() OVER (ORDER BY observed_at DESC,workspace,trace) AS position, COUNT(*) OVER () AS total
                FROM flags JOIN starts USING(workspace,trace)
                WHERE flags.{gap} AND (:workspace='' OR workspace=:workspace)
            )
            SELECT workspace,trace,observed_at,operation,total FROM ranked
            WHERE position BETWEEN MIN(:page-1,(total-1)/:size)*:size+1 AND (MIN(:page-1,(total-1)/:size)+1)*:size
            ORDER BY position
            """, bindings | {"page": number, "size": size, "gap": gap})
        gaps = []
        total = 0
        for row in rows:
            total = row["total"]
            gaps.append({name: row[name] for name in ("workspace", "trace", "observed_at", "operation")})
        return {"gaps": gaps, "pagination": {"page": min(number, max(1, (total + size - 1) // size)),
                "page_size": size, "total": total}}

    @staticmethod
    def workflow_coverage(db, bindings):
        """只计本窗实际观察到的 Codex 请求。旧开始、缺开始和无法归属回调独立保留。"""
        # 初始事件可能迟到，且新旧钩子可在同一工作区记录同一轮，只按工作区、trace 合并。
        counts = db.execute(WORKFLOW_TRACES + """
            SELECT workspace, SUM(prompt) AS prompts, SUM(unmatched) AS unmatched, SUM(missing_terminal) AS missing_terminal,
                   SUM(CASE WHEN prompt AND terminal='pending-evidence' THEN 1 ELSE 0 END) AS pending_evidence,
                   SUM(missing_execution_receipt) AS missing_execution_receipt,
                   SUM(prompt AND entry AND NOT executed) AS entry_only, SUM(prompt AND executed) AS with_execution,
                   SUM(CASE WHEN prompt AND terminal='interrupted' THEN 1 ELSE 0 END) AS interrupted,
                   SUM(CASE WHEN prompt AND terminal='not-assessed' THEN 1 ELSE 0 END) AS not_assessed,
                   SUM(NOT prompt AND missing) AS missing_prompt,
                   SUM(started AND NOT prompt AND NOT missing) AS legacy_starts,
                   SUM(terminal IS NOT NULL AND NOT started) AS terminal_without_start,
                   MAX(identity_gap) AS last_identity_gap_at
            FROM flags GROUP BY workspace
            """, bindings)
        names = [column[0] for column in counts.description if column[0] not in ("workspace", "last_identity_gap_at")]
        observed = {row["workspace"]: row for row in counts}
        # 工作区清单只读登记和索引。旧快照只取最新一份，另在窗口内查最近一次明确受限的现场取样。
        environments = db.execute("""
            WITH known AS (
                SELECT workspace FROM automatic_workspaces WHERE project_id=:project
                UNION SELECT workspace FROM reports WHERE project_id=:project
                UNION SELECT workspace FROM archived_actions WHERE project_id=:project
                UNION SELECT workspace FROM archived_action_drivers WHERE project_id=:project
            )
            SELECT known.workspace, snap.observed_at, json_extract(snap.payload,'$.point_in_time') AS captured,
                   json_extract(snap.payload,'$.codex_hook_review') AS review,
                   json_extract(snap.payload,'$.codex_hook_script') AS script,
                   limited.observed_at AS limited_at,json_extract(limited.payload,'$.codex_hook_review') AS limited_review,
                   json_extract(limited.payload,'$.codex_hook_script') AS limited_script
            FROM known LEFT JOIN reports snap ON snap.rowid=(
                SELECT rowid FROM reports WHERE project_id=:project AND workspace=known.workspace AND kind='snapshot'
                AND observed_at<=:through ORDER BY observed_at DESC,received_at DESC,rowid DESC LIMIT 1)
            LEFT JOIN reports limited ON limited.rowid=(
                SELECT rowid FROM reports WHERE project_id=:project AND workspace=known.workspace AND kind='snapshot'
                AND observed_at BETWEEN :since AND :through AND json_extract(payload,'$.point_in_time')=1
                AND (json_extract(payload,'$.codex_hook_review') IN ('disabled','unapproved','mixed')
                     OR json_extract(payload,'$.codex_hook_script') IN ('missing','outdated'))
                ORDER BY observed_at DESC,received_at DESC,rowid DESC LIMIT 1)
            ORDER BY known.workspace
            """, bindings)
        total = dict.fromkeys(names, 0)
        workspaces = []
        last_gap = None
        for environment in environments:
            row = observed.get(environment["workspace"])
            values = {name: row[name] if row else 0 for name in names}
            for name, value in values.items():
                total[name] += value
            snapshot = None
            if environment["observed_at"] is not None:
                snapshot = {"observed_at": environment["observed_at"],
                            "review": environment["review"] if environment["captured"] else None,
                            "script": environment["script"] if environment["captured"] else None}
            gap = row["last_identity_gap_at"] if row else None
            if gap is not None:
                last_gap = max(last_gap or 0, gap)
            limited = None
            if environment["limited_at"] is not None:
                limited = {"observed_at": environment["limited_at"], "review": environment["limited_review"],
                           "script": environment["limited_script"]}
            workspaces.append({"workspace": environment["workspace"], "counts": values, "snapshot": snapshot,
                               "last_limited_snapshot": limited, "last_identity_gap_at": gap})
        return {"days": RECENT_REPORT_DAYS, "since": bindings["since"], "through": bindings["through"],
                "counts": total, "workspaces": workspaces, "last_identity_gap_at": last_gap}

    def usage_analysis(self, days, *, project_id="", module="", source="", entry=None, unread=None, through=None,
                       exact_filters=None, excluded_filters=None):
        """按命中的调用区间统计 Play 次数，同一上报只计一次，历史证据只随项目筛选。"""
        with self.connect() as db:
            rows, _, _ = self.usage_analysis_rows(db, days, now(), project_id=project_id, module=module, source=source,
                                                  entry=entry, unread=unread, through=through,
                                                  exact_filters=exact_filters, excluded_filters=excluded_filters)
            return rows

    @staticmethod
    def usage_analysis_rows(db, days, until, *, project_id="", module="", source="", entry=None, unread=None,
                            through=None, exact_filters=None, excluded_filters=None, include_activity=False):
        """在当前读事务内按发生时间统计。through 单独冻结接收编号，可同时导出工作区和结果明细。"""
        bindings = {"since": until - days * 86400, "until": until, "project": project_id, "module": module,
                    "source": source, "entry": entry, "through": through}
        scope = Database.usage_scope(bindings, unread, "timeline_reports")
        project_scope = "(:project='' OR project_id=:project)"
        environment = []
        for field, condition in usage_filter_conditions(bindings, exact_filters, excluded_filters):
            if field in TIMELINE_ENV_FIELDS:
                environment.append(condition)
            else:
                scope += " AND " + condition
            if field == "project":
                project_scope += " AND " + condition
        ctes = timeline_spans(through, scope)
        source_spans = filtered_timeline_spans(ctes, through, environment)
        # 普通上报有接收编号，早期专项上报可能只有 report_id。这两个标识均保留以区分同秒记录。
        ctes.append(f"""matching_reports AS (
            SELECT project_id,module,operation,source,entry,outcome,development_call,workspace,framework,
                   SUM(CASE WHEN play_calls IS NOT NULL THEN last_index-first_index+1 END) AS matched_calls,
                   MAX(observed_at) AS last_used,MAX(session_only) AS unmeasured_play
            FROM {source_spans} WHERE observed_at<=:until GROUP BY project_id,activity_id,report_id
        )""")
        ctes.append(f"""totals AS (
            SELECT project_id,module,operation,source,entry,1 AS count,0 AS history,development_call AS development_calls,
                   matched_calls AS play_calls,outcome IN ('failed','blocked') AS problems,last_used
            FROM matching_reports
            UNION ALL
            SELECT project_id,module,operation,source,entry,0,1,0,CASE WHEN play_calls IS NOT NULL THEN 0 END,0,NULL
            FROM timeline_reports WHERE {project_scope} AND observed_at<=:until
            UNION ALL
            SELECT project_id,module,operation,source,entry,0,count,0,CASE WHEN play_calls IS NOT NULL THEN 0 END,0,NULL
            FROM archived_usage_history WHERE {project_scope}
            UNION ALL
            SELECT project_id,module,operation,source,'action',0,1,0,NULL,0,NULL
            FROM archived_action_drivers WHERE {project_scope}
        )""")
        summary = """
            SELECT project_id,module,operation,source,entry,SUM(count) AS count,SUM(history) AS history,
                   SUM(development_calls) AS development_calls,SUM(play_calls) AS play_calls,
                   SUM(CASE WHEN count>0 THEN play_calls END) AS matched_play_calls,
                   SUM(problems) AS problems,MAX(last_used) AS last_used
            FROM totals GROUP BY project_id,module,operation,source,entry"""
        query = "WITH " + ",\n".join(ctes) + "\n"
        if not include_activity:
            return list(map(dict, db.execute(query + summary, bindings))), [], []
        # 同一批匹配记录只求一次。历史汇总没有工作区或结果，不能用来推算区间内的执行情况。
        details = """
            SELECT project_id,module,operation,source,entry,COUNT(*),NULL,SUM(development_call),SUM(matched_calls),
                   NULL,NULL,MAX(last_used),workspace,framework,outcome,SUM(unmeasured_play),NULL
            FROM matching_reports GROUP BY project_id,workspace,framework,module,operation,source,entry,outcome"""
        # 仅汇总日常开发记录。跨日的 Play 批次及采不到次数的旧场次不进入开发频次的分母。
        daily = """
            SELECT project_id,NULL,NULL,source,entry,COUNT(*),NULL,SUM(development_call),NULL,NULL,NULL,NULL,
                   NULL,NULL,NULL,NULL,date(last_used,'unixepoch') AS day
            FROM matching_reports WHERE entry!='play' GROUP BY project_id,day,source,entry"""
        rows = db.execute(query + f"SELECT summary.*,NULL AS workspace,NULL AS framework,NULL AS outcome,"
                          f"NULL AS unmeasured_play_reports,NULL AS day FROM ({summary}) summary"
                          + " UNION ALL " + details + " UNION ALL " + daily, bindings)
        summary_rows, activity, days_observed = [], [], []
        for row in rows:
            item = dict(row)
            if item["day"] is not None:
                days_observed.append({key: item[key] for key in ("day", "source", "entry", "count", "development_calls")})
                continue
            del item["day"]
            if item["workspace"] is None:
                for key in ("workspace", "framework", "outcome", "unmeasured_play_reports"):
                    del item[key]
                summary_rows.append(item)
            else:
                for key in ("project_id", "history", "matched_play_calls", "problems"):
                    del item[key]
                activity.append(item)
        return summary_rows, activity, days_observed

    def list_issues(self, *, project_id="", status="", search="", sort="", page=None, unread=None, include_recurred=False):
        """按维护台选择的筛选与排序读取问题列表。"""
        with self.connect() as db:
            db.execute("BEGIN")
            return self.issue_rows(db, project_id, status, search, sort, page=page, unread=unread,
                                   include_recurred=include_recurred)

    @staticmethod
    def issue_rows(db, project_id="", status="", search="", sort="", *, page=None, unread=None, include_recurred=False):
        """按项目、状态及未读条件筛选问题，保留匹配问题的全部发生次数。"""
        conditions = ["i.code!=:retired_code"]
        bindings = {"retired_code": RETIRED_SDK_ISSUE}
        if project_id:
            conditions.append("i.id IN (SELECT issue_id FROM current_reports WHERE project_id=:project AND kind='issue')")
            bindings["project"] = project_id
        if status:
            match = f"({MAINTAINER_ISSUE_STATUS})=:status"
            conditions.append(f"({match} OR {ISSUE_RECURRED})" if status == "open" and include_recurred else match)
            bindings["status"] = status
        if search:
            db.create_function("issue_text_lower", 1, str.lower, deterministic=True)
            conditions.append("instr(issue_text_lower('#' || i.id || ' ' || i.area || ' ' || i.title || ' ' || i.code), :search) > 0")
            bindings["search"] = search.lower()
        if unread is not None:
            conditions.append(f"i.id IN (SELECT CAST(item AS INTEGER) {UNREAD_SCOPE})")
            bindings.update(unread, unread_section="issues")
        where = "WHERE " + " AND ".join(conditions)
        # 仅发生次数排序需要先统计所有匹配问题；时间排序直接从问题表选出本页编号。
        rank = f"SELECT i.id FROM issues i {where}"
        order = f"{ISSUE_DISPLAY_AT} DESC, i.id DESC"
        if sort == "count":
            rank = f"SELECT i.id FROM issues i LEFT JOIN current_reports r ON r.issue_id=i.id {where} GROUP BY i.id"
            order = f"COUNT(r.id) DESC, {order}"
        elif sort != "latest":
            order = f"({MAINTAINER_ISSUE_STATUS})='closed', {order}"
        ranked, pagination = select_list_page(db, f"{rank} ORDER BY {order}",
                                             f"SELECT COUNT(*) FROM issues i {where}", bindings, page)
        ids = [row["id"] for row in ranked]
        if not ids:
            return [], pagination

        # 两次读取共用调用方的事务快照，按选定编号保留跨项目发生总数及最新包归属。
        rows = db.execute(f"""
            SELECT i.id,i.code,i.area,i.title,{MAINTAINER_ISSUE_STATUS} AS status,i.assignee,
                   i.first_seen,{ISSUE_DISPLAY_AT} AS last_seen,i.duplicate_of,i.revision,{ISSUE_RECURRED} AS recurred,
                   COUNT(r.id) AS occurrences, COUNT(DISTINCT r.project_id) AS projects,
                   {ISSUE_LATEST_PAYLOAD} AS latest_payload
            FROM issues i LEFT JOIN current_reports r ON r.issue_id=i.id
            WHERE i.id IN (SELECT value FROM json_each(?))
            GROUP BY i.id
            ORDER BY {order}
            """, (encoded(ids),))
        return list(map(issue_summary, rows)), pagination

    def issue_projects(self, issue_id):
        """读取该问题全部发生记录对应的去重项目，包含较早的上报。"""
        with self.connect() as db:
            rows = db.execute("""
                SELECT DISTINCT p.id,p.name FROM issues i
                LEFT JOIN current_reports r ON r.issue_id=i.id
                LEFT JOIN projects p ON p.id=r.project_id
                WHERE i.id=? AND i.code!=? ORDER BY p.name COLLATE NOCASE,p.id
                """, (issue_id, RETIRED_SDK_ISSUE)).fetchall()
            return {"projects": [dict(row) for row in rows if row["id"] is not None]} if rows else None

    @staticmethod
    def decode(row):
        item = dict(row)
        item["data"] = json.loads(item.pop("payload"))
        return item

    @staticmethod
    def decode_snapshot(row):
        """从原始上报读取现场状态，与同工作区前一份快照可展示的字段比较。"""
        item = Database.decode(row)
        snapshot = item["data"]
        item["diagnosis"] = snapshot_reasons(snapshot)
        mcp = snapshot["tools"].get("unity-mcp") if snapshot.get("point_in_time") else None
        # 兼容已有读取端的字段；连接观察现在属于快照本身。
        item["unity_mcp_report_id"] = None
        item["unity_mcp_state"] = mcp["state"] if mcp else None
        item["unity_mcp_observed_at"] = item["observed_at"] if mcp else None
        previous = item.pop("previous_payload")
        if previous is None:
            item["changed_fields"] = []
            return item

        def visible_fields(snapshot):
            captured = snapshot.get("point_in_time")
            return {
                "framework": snapshot.get("editor_framework", snapshot.get("framework")),
                "unity": snapshot.get("unity"),
                "reporter": snapshot.get("git_user_name"),
                "system": snapshot.get("operating_system"),
                "application-identifiers": snapshot.get("application_identifiers"),
                "hooks": (snapshot.get("codex_hooks"), snapshot.get("codex_hook_counts"), snapshot.get("codex_hook_evidence")),
                "hook-review": (snapshot.get("codex_hook_review"), snapshot.get("codex_hook_events"),
                                (snapshot.get("codex_hook_evidence") or {}).get("review")),
                "hook-script": (snapshot.get("codex_hook_script"), (snapshot.get("codex_hook_evidence") or {}).get("script")),
                "enabled": set(snapshot["enabled"]) if "enabled" in snapshot else None,
                "packages": {(p["id"], p["version"], p["source"], p.get("latest_compatible")) for p in snapshot["packages"]},
                **{f"coverage:{name}": state for name, state in snapshot["coverage"].items() if captured},
                **{f"tool:{name}": value for name, value in snapshot["tools"].items()
                   if captured and name in ("unity-cli", "unity-mcp", "codex")},
            }

        before, after = visible_fields(json.loads(previous)), visible_fields(item["data"])
        item["changed_fields"] = sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))
        return item

    @staticmethod
    def configured_implementation_tools(db, project_id=None):
        """汇总各工作区曾确认的配置。已报三工具但均待检查的项目返回空列表。"""
        scope = "AND project_id=?" if project_id is not None else ""
        params = (project_id,) if project_id is not None else ()
        rows = db.execute(f"""
            SELECT project_id, tool.key AS tool, MAX(tool.value='configured') AS configured
            FROM reports, json_each(reports.payload, '$.tools') AS tool
            WHERE kind='implementation' AND json_extract(payload,'$.stage')='workspace'
              {scope}
            GROUP BY project_id, tool.key ORDER BY project_id, tool.key
            """, params)
        configured = {}
        for row in rows:
            project_tools = configured.setdefault(row["project_id"], [])
            if row["configured"]:
                project_tools.append(row["tool"])
        return configured

    @staticmethod
    def snapshot_rows(db, project_id, page=None):
        """项目详情和分页沿用同一份采集时间排序。"""
        scope = "WHERE snapshot.project_id=:project AND snapshot.kind='snapshot'"
        query = f"""
            SELECT snapshot.id,snapshot.workspace,snapshot.observed_at,snapshot.received_at,snapshot.payload,
                   previous.payload AS previous_payload
            FROM reports AS snapshot
            LEFT JOIN reports AS previous ON previous.rowid=(
                SELECT candidate.rowid FROM reports AS candidate
                WHERE candidate.kind='snapshot' AND candidate.project_id=snapshot.project_id
                  AND candidate.workspace=snapshot.workspace
                  AND (candidate.observed_at,candidate.received_at,candidate.rowid)
                      < (snapshot.observed_at,snapshot.received_at,snapshot.rowid)
                ORDER BY candidate.observed_at DESC,candidate.received_at DESC,candidate.rowid DESC LIMIT 1
            )
            {scope}
            ORDER BY snapshot.observed_at DESC,snapshot.received_at DESC,snapshot.rowid DESC
        """
        bindings = {"project": project_id}
        if page is None:
            return db.execute(f"{query} LIMIT 100", bindings), None
        return select_list_page(db, query, f"SELECT COUNT(*) FROM reports AS snapshot {scope}", bindings, page)

    def list_project_snapshots(self, project_id, page):
        """按项目分页读取环境快照，在同一数据库快照中计算总数。"""
        with self.connect() as db:
            db.execute("BEGIN")
            if db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                return None
            rows, pagination = self.snapshot_rows(db, project_id, page)
            return {"snapshots": list(map(self.decode_snapshot, rows)), "pagination": pagination}

    def project_detail(self, project_id):
        """从同一份数据库快照读取项目环境、实施进展和上报来源。"""
        with self.connect() as db:
            db.execute("BEGIN")
            project = db.execute("SELECT id,name,team,created_at,last_seen FROM projects WHERE id=?",
                                 (project_id,)).fetchone()
            if project is None:
                return None
            snapshots, _ = self.snapshot_rows(db, project_id)
            since = now() - RECENT_REPORT_DAYS * 86400
            tasks = db.execute("""
                SELECT workspace, observed_at, received_at, payload FROM reports
                WHERE project_id=? AND kind='task' AND observed_at>=?
                ORDER BY received_at DESC, rowid DESC LIMIT 30
                """, (project_id, since))
            hook_activity = db.execute("""
                SELECT workspace, observed_at AS last_run, json_extract(payload,'$.framework') AS framework
                FROM (
                    SELECT workspace, observed_at, payload, ROW_NUMBER() OVER (
                        PARTITION BY workspace ORDER BY observed_at DESC, received_at DESC, rowid DESC
                    ) AS n FROM reports WHERE project_id=? AND kind='hook_activity'
                ) WHERE n=1 ORDER BY last_run DESC, workspace
                """, (project_id,))
            unity_mcp_connections = db.execute("""
                SELECT workspace,observed_at,received_at,payload FROM (
                    SELECT *, rowid AS report_order, ROW_NUMBER() OVER (
                        PARTITION BY workspace ORDER BY observed_at DESC,received_at DESC,rowid DESC
                    ) AS n FROM reports WHERE project_id=? AND kind='implementation'
                      AND json_extract(payload,'$.stage')='unity-mcp-connection'
                ) WHERE n=1 ORDER BY observed_at DESC,received_at DESC,report_order DESC
                """, (project_id,))
            implementation = db.execute("""
                SELECT workspace,observed_at,received_at,payload FROM (
                    SELECT *, ROW_NUMBER() OVER (
                        PARTITION BY workspace ORDER BY observed_at DESC,received_at DESC,rowid DESC
                    ) AS n FROM current_reports WHERE project_id=? AND kind='implementation'
                      AND json_extract(payload,'$.stage')='workspace'
                ) WHERE n=1 ORDER BY observed_at DESC,received_at DESC,rowid DESC LIMIT 400
                """, (project_id,))
            # 成功和其余结果各取最近一条，保留早于当前结果的验证证据。
            outcomes = db.execute("""
                WITH facts AS (
                    SELECT rowid,workspace,observed_at,received_at,payload,
                           json_extract(payload,'$.stage') AS stage,
                           json_extract(payload,'$.outcome')='success' AS succeeded
                    FROM current_reports WHERE project_id=? AND kind='implementation'
                      AND (json_extract(payload,'$.stage') IN ('config-export','config-load','pipify-batch',
                           'plugpals-query','bundle-build','editor-module','table-ready')
                           OR (json_extract(payload,'$.stage')='player-build'
                               AND (json_extract(payload,'$.platform') IN ('Android','iOS')
                                    OR json_type(payload,'$.batch_mode') IS NOT NULL)
                               AND json_extract(payload,'$.build_kind') IN ('player','project')))
                )
                SELECT workspace,observed_at,received_at,
                       json_remove(payload,'$.attempt','$.sequence','$.milliseconds') AS payload FROM (
                    SELECT *, ROW_NUMBER() OVER (
                        PARTITION BY stage,succeeded,workspace,
                            json_extract(payload,'$.framework'),json_extract(payload,'$.unity'),
                            CASE WHEN stage IN ('player-build','bundle-build') THEN json_extract(payload,'$.platform') END,
                            CASE WHEN stage IN ('plugpals-query','editor-module') THEN json_extract(payload,'$.step') END,
                            json_extract(payload,'$.build_kind'),json_extract(payload,'$.development'),
                            COALESCE(json_extract(payload,'$.batch_mode'),0)
                        ORDER BY observed_at DESC,received_at DESC,rowid DESC
                    ) AS n FROM facts
                ) WHERE n=1 ORDER BY observed_at DESC,received_at DESC,rowid DESC
                """, (project_id,))
            modules = list(map(dict, db.execute(f"""
                WITH tool_events AS ({MODULE_IMPLEMENTATION_EVENTS}), usage_events AS (
                    SELECT workspace,observed_at,json_extract(payload,'$.framework') AS framework,
                           json_extract(payload,'$.module') AS module,json_extract(payload,'$.outcome') AS outcome,
                           json_extract(payload,'$.operation') AS operation,json_extract(payload,'$.entry') AS entry,
                           CASE WHEN json_extract(payload,'$.source')='editor'
                                AND json_extract(payload,'$.operation')
                                    GLOB ('editor.' || json_extract(payload,'$.module') || '.export-*')
                                THEN 1 ELSE 0 END AS manual_export
                    FROM current_usage WHERE project_id=:project
                ), events AS (
                    SELECT workspace,observed_at,framework,
                           CASE WHEN operation IN ('nova.project.bundle.build-asset','nova.project.bundle.build-raw-file')
                                THEN 'asset' ELSE module END AS module,
                           CASE WHEN entry='skill' AND outcome='success' THEN 'executed' ELSE outcome END AS outcome,
                           1 AS usage_call,manual_export,
                           {MODULE_DEVELOPMENT_CALL} AS development_call,
                           0 AS play_session,0 AS play_calls
                    FROM usage_events
                    UNION ALL
                    SELECT workspace,observed_at,framework,
                           CASE module WHEN 'bundle' THEN 'asset' ELSE module END,
                           outcome,0,0,development_call,play_session,COALESCE(play_calls,0)
                    FROM tool_events WHERE project_id=:project
                ), recent AS (
                    SELECT workspace,framework,module,SUM(usage_call) AS count,SUM(play_session) AS play_sessions,
                           MAX(observed_at) AS last_use,
                           MAX(CASE WHEN outcome='success' THEN observed_at END) AS last_success,
                           SUM(CASE WHEN outcome IN ('failed','blocked') THEN usage_call ELSE 0 END) AS problems,
                           SUM(manual_export) AS manual_exports,
                           SUM(development_call) AS development_calls,SUM(play_calls) AS play_calls
                    FROM events WHERE observed_at>=:since
                    GROUP BY workspace,framework,module ORDER BY last_use DESC LIMIT 500
                ), summary_events AS (
                    SELECT * FROM events
                    UNION ALL
                    SELECT NULL,last_use,NULL,module,NULL,0,0,0,0,0
                    FROM archived_module_history WHERE project_id=:project
                    UNION ALL
                    SELECT NULL,last_success,NULL,module,'success',0,0,0,0,0
                    FROM archived_module_history WHERE project_id=:project AND last_success>0
                )
                SELECT * FROM recent
                UNION ALL
                SELECT NULL,NULL,COALESCE(aliases.value,evidence.module),
                       SUM(CASE WHEN observed_at>=:since THEN usage_call ELSE 0 END),
                       SUM(CASE WHEN observed_at>=:since THEN play_session ELSE 0 END),
                       MAX(observed_at) AS last_use,
                       MAX(CASE WHEN outcome='success' THEN observed_at END) AS last_success,
                       SUM(CASE WHEN observed_at>=:since AND outcome IN ('failed','blocked') THEN usage_call ELSE 0 END),
                       SUM(CASE WHEN observed_at>=:since THEN manual_export ELSE 0 END),
                       SUM(CASE WHEN observed_at>=:since THEN development_call ELSE 0 END),
                       SUM(CASE WHEN observed_at>=:since THEN play_calls ELSE 0 END)
                FROM summary_events AS evidence
                LEFT JOIN json_each(:module_aliases) AS aliases ON aliases.key=evidence.module
                GROUP BY COALESCE(aliases.value,evidence.module)
                """, {"project": project_id, "since": since, "module_aliases": encoded(MODULE_ALIASES)})))
            upgrade_issues = db.execute("""
                SELECT workspace,observed_at,received_at,issue_id,payload FROM (
                    SELECT *, ROW_NUMBER() OVER (
                        PARTITION BY workspace,json_extract(payload,'$.framework')
                        ORDER BY observed_at DESC,received_at DESC,rowid DESC
                    ) AS n FROM reports WHERE project_id=? AND kind='issue'
                        AND json_extract(payload,'$.area') IN ('editor-compilation','package-import')
                ) WHERE n=1 ORDER BY observed_at DESC LIMIT 100
                """, (project_id,))
            archived_play_at = db.execute("SELECT COALESCE(MAX(last_play),0) FROM archived_module_history WHERE project_id=?",
                                          (project_id,)).fetchone()[0]
            return {"project": dict(project), "snapshots": list(map(self.decode_snapshot, snapshots)),
                    "tasks": list(map(self.decode, tasks)), "hook_activity": list(map(dict, hook_activity)),
                    "archived_play_at": archived_play_at,
                    "unity_mcp_connections": list(map(self.decode, unity_mcp_connections)),
                    "implementation": list(map(self.decode, implementation)),
                    "configured_tools": self.configured_implementation_tools(db, project_id).get(project_id, []),
                    "implementation_outcomes": list(map(self.decode, outcomes)),
                    "module_evidence": [row for row in modules if row["workspace"] is not None],
                    "project_module_evidence": [row for row in modules if row["workspace"] is None],
                    "tracks_verification": self.tracks_verification(db, project_id, since),
                    "upgrade_issues": list(map(self.decode, upgrade_issues))}

    @staticmethod
    def tracks_verification(db, project_id, since):
        """近 30 天的 Tracks 汇总生成沿用开发调用去重，只给同次执行补充验证状态。"""
        args = {"project": project_id, "since": since, "operation": "nova.project.tracks.generate-registry"}
        executions = db.execute("""
            SELECT workspace,framework,operation_id,observed_at,outcome FROM usage_entries
            WHERE project_id=:project AND module='tracks' AND operation=:operation AND entry='action'
              AND observed_at>=:since
            """, args).fetchall()
        if not executions:
            return []
        checks = {}
        for row in db.execute("""
            SELECT workspace,observed_at,json_extract(payload,'$.framework') AS framework,
                   json_extract(payload,'$.receipt') AS receipt,json_extract(payload,'$.outcome') AS outcome
            FROM reports WHERE project_id=:project AND kind='workflow' AND observed_at>=:since
              AND json_extract(payload,'$.operation')=:operation AND json_extract(payload,'$.stage')='verify'
              AND json_extract(payload,'$.reason') IS NOT 'mcp-tool-error'
              AND (json_extract(payload,'$.source')='codex' OR (json_extract(payload,'$.source')='editor'
                   AND json_extract(payload,'$.trace')=json_extract(payload,'$.receipt')))
              AND framework NOT IN ('','unknown') AND receipt IS NOT NULL
              AND outcome IN ('success','partial','failed','blocked','cancelled')
            """, args):
            checks.setdefault((row["workspace"], row["framework"], row["receipt"]), []).append(row)
        summary = {}
        for row in executions:
            key = row["workspace"], row["framework"], row["operation_id"]
            state, latest = latest_action_verification(row["operation_id"], row["observed_at"], checks.get(key, ()))
            if not latest:
                state = "execute-" + row["outcome"] if row["outcome"] in ("failed", "blocked", "cancelled") else "not-observed"
            at = latest[0]["observed_at"] if latest else row["observed_at"]
            group = summary.setdefault(state, {"state": state, "count": 0, "last_at": at})
            group["count"] += 1
            group["last_at"] = max(group["last_at"], at)
        return sorted(summary.values(), key=lambda group: (-group["last_at"], group["state"]))

    def project_snapshot(self, project_id, report_id):
        """读取归属当前项目的单份环境快照。"""
        with self.connect() as db:
            row = db.execute("SELECT payload FROM reports WHERE project_id=? AND id=? AND kind='snapshot'",
                             (project_id, report_id)).fetchone()
            return json.loads(row["payload"]) if row is not None else None

    def issue_detail(self, issue_id):
        """从同一数据库快照读取维护状态、发生记录和处理备注。"""
        with self.connect() as db:
            db.execute("BEGIN")
            issue = db.execute(f"""
                SELECT id,area,title,{MAINTAINER_ISSUE_STATUS} AS status,assignee,duplicate_of,fixed_version,package_id,
                       revision,first_seen,{ISSUE_DISPLAY_AT} AS last_seen,{ISSUE_RECURRED} AS recurred,{ISSUE_LATEST_PAYLOAD} AS latest_payload
                FROM issues i WHERE id=? AND code!=?
                """, (issue_id, RETIRED_SDK_ISSUE)).fetchone()
            if issue is None:
                return None
            summary = issue_summary(issue)
            if summary["recurred"]:
                summary["recurrence_receipt"] = recurrence_receipt(db, issue_id)
            reports = db.execute("""
                SELECT r.project_id, p.name, r.workspace, r.observed_at, r.received_at, r.payload
                FROM current_reports r JOIN projects p ON p.id=r.project_id WHERE r.issue_id=?
                ORDER BY r.received_at DESC, r.rowid DESC LIMIT 200
                """, (issue_id,))
            history = db.execute(f"""
                SELECT actor,{MAINTAINER_ISSUE_STATUS} AS status,note,created_at FROM history
                WHERE issue_id=? ORDER BY id DESC LIMIT 100
                """, (issue_id,))
            occurrences = list(map(self.decode, reports))
            for occurrence in occurrences:
                occurrence["package"], occurrence["error_log"] = issue_report_details(occurrence["data"])
            return {"issue": summary, "occurrences": occurrences,
                    "history": list(map(dict, history))}

    def project_issue(self, project_id, issue_id):
        with self.connect() as db:
            row = db.execute("""
                SELECT i.id,target.status,target.fixed_version,i.duplicate_of
                FROM issues i JOIN issues target ON target.id=COALESCE(i.duplicate_of,i.id)
                WHERE i.id=? AND i.code!=? AND target.code!=?
                  AND EXISTS (SELECT 1 FROM current_reports r WHERE r.issue_id=target.id AND r.project_id=?)
                """, (issue_id, RETIRED_SDK_ISSUE, RETIRED_SDK_ISSUE, project_id)).fetchone()
            return dict(row) if row is not None else None

    def delete_issue(self, issue_id):
        """在同一事务中删除问题、发生记录及处理记录。"""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return bool(self._delete_issue_records(db, [issue_id]))

    @staticmethod
    def _delete_issue_records(db, ids):
        """按所选编号清理发生与处理记录，同时解除指向这些问题的旧合并链接。"""
        slots = ",".join("?" for _ in ids)
        db.execute(f"DELETE FROM reports WHERE issue_id IN ({slots})", ids)
        db.execute(f"DELETE FROM history WHERE issue_id IN ({slots})", ids)
        db.execute(f"UPDATE issues SET duplicate_of=NULL,revision=revision+1 WHERE duplicate_of IN ({slots})", ids)
        deleted = db.execute(f"DELETE FROM issues WHERE id IN ({slots})", ids).rowcount
        if deleted:
            db.execute("UPDATE issue_sequence SET last_id=MAX(last_id,?)", (max(ids),))
        return deleted

    def update_issue(self, issue_id, update, actor):
        """单条快速处理与批量处理共用版本检查和历史记录写入。"""
        return self.manage_issues({issue_id: update["revision"]}, update, actor) is not None

    def manage_issues(self, revisions, changes, actor):
        """锁定所选问题并核对全部版本；changes 为 None 时删除，否则逐条保留未指定的字段。"""
        ids = list(revisions)
        slots = ",".join("?" for _ in ids)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(f"""
                SELECT id,status,assignee,duplicate_of,revision,fixed_version,handled_through,
                       {ISSUE_ELIGIBLE_AT} AS eligible_at,{ISSUE_RECURRED} AS recurred
                FROM issues i WHERE id IN ({slots}) AND code!=?
                """, [*ids, RETIRED_SDK_ISSUE]).fetchall()
            if len(rows) != len(ids):
                return None
            for row in rows:
                if row["revision"] != revisions[row["id"]]:
                    raise Conflict(f"问题 #{row['id']} 已被更新，请刷新列表后重试。")
                if changes is not None and row["duplicate_of"] is not None:
                    raise Conflict(f"问题 #{row['id']} 已合并，请在合并目标上继续处理。")
            if changes is None:
                return self._delete_issue_records(db, ids)
            stamp = now()
            confirmed = changes.get("confirmed_receipt")
            note = changes.get("note", "")
            if confirmed is not None:
                row = rows[0]
                if changes.get("fixed_version", row["fixed_version"]) != row["fixed_version"]:
                    raise Conflict("请先保存修复版本，再核对新发生记录。")
                if not row["recurred"] or recurrence_receipt(db, row["id"]) != confirmed:
                    raise Conflict("发生记录已更新，请重新打开问题核对。")
                note = "已核对本次新发生，保持已处理。" + ("\n" + note if note else "")
            updates = []
            for row in rows:
                status = changes.get("status", row["status"])
                through = row["handled_through"]
                if confirmed is not None:
                    # 客户端时钟可能稍快，显式核对至少覆盖维护者看到的那次发生。
                    through = max(stamp, row["eligible_at"])
                elif status == "closed" and row["status"] != "closed":
                    through = stamp
                elif status != "closed":
                    through = None
                updates.append((status, changes.get("assignee", row["assignee"]), through,
                                changes.get("fixed_version", row["fixed_version"]), row["id"]))
            db.executemany("""
                UPDATE issues SET status=?,assignee=?,handled_through=?,fixed_version=?,revision=revision+1 WHERE id=?
                """, updates)
            if "fixed_version" in changes and changes["fixed_version"] != rows[0]["fixed_version"]:
                refresh_last_at_fix(db, rows[0]["id"])
                version_note = "修复版本：" + (changes["fixed_version"] or "已清除")
                note = version_note + ("\n" + note if note else "")
            db.executemany("INSERT INTO history (issue_id,actor,status,note,created_at) VALUES (?,?,?,?,?)",
                           ((issue_id, actor, status, note, stamp) for status, _, _, _, issue_id in updates))
            return len(rows)
