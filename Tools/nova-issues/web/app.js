"use strict";

const byId = (id) => document.getElementById(id);
const statusNames = { open: "待处理", closed: "已处理" };
const outcomeNames = {
  executed: "已执行", success: "成功", partial: "部分完成", blocked: "有阻塞",
  failed: "失败", cancelled: "已取消", observed: "已观察",
};
const completedOutcomes = new Set(["executed", "success", "advanced", "recovered"]);
const usageSources = { codex: "Codex", editor: "Editor", legacy: "发起方未确认" };
const usageEntries = {
  action: "Nova Action", skill: "Skill 调用", "unity-cli": "Unity CLI", "nova-cli": "Nova CLI",
  inspector: "手动操作", "unity-mcp": "Unity MCP", "editor-tool": "Editor 工具", play: "Editor Play",
};
const coverageNames = {
  observed: "已观察", waiting: "待采集", registered: "已注册", not_observed: "未验证",
  connected: "已连接", installed: "已安装", unavailable: "未获得证据", ready: "可用",
  static: "静态证据", interrupted: "已中断", pending: "待分析",
  disconnected: "未连接", not_installed: "未安装", unknown: "本次未能核实", unverified: "本次未能核实",
};
const readyCoverageStates = new Set(["observed", "registered", "connected", "installed", "ready"]);
const unityMcpStates = {
  connected: "已连接", listening: "已监听", disconnected: "未连接", unknown: "本次未能核实", not_installed: "未安装", stale: "近期未上报",
};
const operatingSystemNames = { macos: "macOS", windows: "Windows", linux: "Linux" };
const hookStatuses = {
  complete: ["已加全", "success", "项目钩子已配置，绑定文件校验通过。任务反馈脚本版本和授权另行显示。"],
  pending: ["待追加", "warning", "工作区中还没有 Nova 自动反馈钩子。"],
  incomplete: ["不完整", "urgent", "工作区的反馈钩子或绑定脚本缺失，或校验未通过。"],
};
const reviewLabels = {
  ready: "已授权并启用", unapproved: "有待授权项", disabled: "有停用项",
  mixed: "有待授权和停用项", unknown: "本次未能核实",
};
const scriptLabels = {
  current: "与当时安装包一致", outdated: "仍绑定旧脚本，任务记录可能不完整",
  missing: "反馈入口或脚本缺失", unknown: "本次未能核实",
};
const hookConfigFacts = {
  ready: "已读到 Nova 钩子定义。",
  missing_file: "工程中未找到 .codex/hooks.json。",
  missing_hooks: "已读取 .codex/hooks.json，文件内没有 hooks 配置。",
  no_nova: "已读取项目钩子配置，其中没有 Nova 反馈条目。",
  invalid_json: "项目钩子文件无法解析。请检查 .codex/hooks.json 的 JSON 内容。",
  invalid_shape: "钩子配置结构无效。请检查 .codex/hooks.json 中的 hooks 对象。",
  too_large: "项目钩子文件超过 64 KiB 的读取上限。请检查文件内容和大小。",
  unsafe_path: "钩子配置路径存在文件类型或链接冲突。请检查工程内的 .codex 和 hooks.json。",
  access_denied: "读取项目钩子配置时被拒绝。请检查 Unity 运行账号的读取权限。",
  io_error: "读取项目钩子配置时发生文件读写错误。请在该工作区核对文件可读性。",
};
const hookPreparationFacts = {
  not_observed: "采样时没有可用的准备记录。请在当前工程的 Unity Console 查看反馈入口准备结果。",
  current: "已有 Nova 反馈入口通过准备检查。",
  updated: "Unity 已写入 Nova 反馈入口。",
  no_repository: "Git 未识别到此工程所属的仓库。请核对工程目录是否位于预期的 Git 工作区。",
  git_unavailable: "Git 已返回失败结果。请在该工程核对 Git 状态和 Unity Console 的提示。",
  git_timeout: "Git 查询超过等待时间。请核对工作站响应情况及后续自动重试结果。",
  git_process_error: "Unity 未取得 Git 进程退出结果。请核对 Unity 运行账号能否启动和访问 Git。",
  config_path_conflict: "工程的钩子配置路径被其他文件、目录或链接占用。请核对 .codex/hooks.json。",
  config_tracked: "Git 已跟踪项目钩子配置。请与项目维护者核对该文件的管理方式。",
  custom_config: "已有配置未通过 Nova 自有配置识别，Unity 已保留原文件。请核对项目自定义钩子。",
  invalid_config: "已有配置无法解析。请检查 .codex/hooks.json 的 JSON 内容。",
  access_denied: "准备反馈文件时被拒绝。请核对 Unity 运行账号对相关目录的权限。",
  io_error: "读写反馈文件时出错。请核对工作区文件状态并查看下一次准备结果。",
  script_path_conflict: "反馈脚本路径存在文件类型或链接冲突。请检查 Library/Nova/Issues。",
  script_modified: "本地反馈脚本内容与预期不符。请与项目维护者核对已有更改。",
  package_script_missing: "安装包内的反馈脚本尚未就绪。请核对 Framework 包解析结果。",
  config_changed: "准备期间项目配置发生变化。请在配置稳定后查看下一次准备结果。",
  explicit_include: "工程 Git 规则显式保留钩子配置。请与维护者核对这条规则。",
  exclude_unverified: "无法确认 Git 本机排除文件的位置。请核对工程仓库与 Git 配置。",
  exclude_link: "Git 本机排除文件路径含有链接。请核对仓库的 info/exclude 路径。",
  not_ignored: "准备后 Git 仍会显示钩子配置。请核对该文件的忽略规则。",
  ledger_unavailable: "本地反馈记录目录未就绪。请在该工程的 Unity Console 查看目录检查结果。",
};
const hookEventLabels = {
  SessionStart: "会话开始", UserPromptSubmit: "任务开始", PostToolUse: "框架功能使用",
  Stop: "任务收尾", Interrupt: "任务中断", UnityMcp: "Unity MCP 调用",
};
const hookEventFacts = {
  missing_entry: "缺少条目，请核对项目钩子配置",
  definition_mismatch: "条目与预期定义不匹配，请核对事件配置及绑定命令",
  script_missing: "绑定的脚本文件缺失，请核对 Library/Nova/Issues 中的脚本",
  script_path_conflict: "脚本路径存在类型或链接冲突，请核对绑定目标",
  script_digest_mismatch: "脚本内容与绑定时的摘要不同，请核对文件是否被修改",
  access_denied: "校验脚本时读取被拒绝，请检查文件权限",
  io_error: "校验脚本时发生读写错误，请检查该工作区的反馈文件",
};
const titles = { overview: "总览", projects: "项目", issues: "问题", analysis: "使用分析", usage: "使用记录", disk: "磁盘清理" };
const sortOptions = [["latest", "最新时间"], ["count", "触发次数"]];
const pageSizes = [10, 50, 100, 200];
const listPages = new Map();
const unreadSections = ["projects", "issues", "usage"];
const unreadUnits = { projects: "个项目", issues: "个问题", usage: "条操作记录" };
const unreadOnly = new Set();
const legacyReadStoragePrefix = "nova-issues.read.v1:";
const readStoragePrefix = "nova-issues.read.v2:";
const date = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
const usageNumber = new Intl.NumberFormat("zh-CN");
const usagePercent = new Intl.NumberFormat("zh-CN", { style: "percent", maximumFractionDigits: 1 });
const usageDimensions = [["module", "模块"], ["project_modules", "项目 × 模块"], ["editor_operations", "Editor 驱动操作"],
  ["codex_operations", "Codex 驱动操作"], ["entry", "操作类型"]];
const operationDrivers = { editor_operations: "editor", codex_operations: "codex" };
const usageChart = { dimension: "module", search: "", historyOnly: false };
let session = null;
let data = null;
let readProgress = {};
let unreadRows = {};
let unreadUsageIds = new Set();
const displayedUsageCalls = new Map();
let view = "overview";
let loadCounter = 0;
let refreshing = false;
const diskCleanupPath = "/api/maintainer/disk-cleanup";
const diskConfirmation = "清空全部历史数据";
const diskScopes = {
  routine: {
    name: "日常清理",
    description: "保留最近一份可用的自动备份，删除其余自动备份和临时备份文件，并清空服务日志。项目历史数据会保留。",
  },
  all: {
    name: "清空全部历史数据",
    description: "永久删除所有项目的上报历史、问题、使用统计、归档和自动备份，并清空本服务日志。保留项目登记、上报凭据、团队设置和维护台账号。",
  },
};
let disk = {};
let days = 14;
let paintLists = null;
let paintUnreadList = null;
let unreadListNeedsPaint = false;
let projectLive = null;
let dialogHasEdits = null;
const filters = {
  projectActivity: "",
  search: "", issueProject: "", status: "open", includeRecurred: true, issueSort: "latest",
  projectModuleSort: "count",
};

const timelineDimensions = {
  source: "来源", entry: "操作类型", project: "项目", module: "模块", operation: "操作",
  reporter: "上报人", framework: "Framework", unity: "Unity", outcome: "结果", os: "操作系统", days: "最近",
};
const usagePeriods = ["1", "7", "14", "30"];
const analysisPrimaryKeys = ["days", "project", "module", "source", "entry"];
const analysisExtraKeys = ["operation", "outcome", "reporter", "framework", "unity", "os"];
const analysisFilters = createUsageFilters([...analysisPrimaryKeys, ...analysisExtraKeys]);
const extraTimelineKeys = ["source", "entry", "reporter", "framework", "unity", "os"];
const expandedUsageFilters = new Set();
const timelineFilters = createUsageFilters(Object.keys(timelineDimensions));
const projectReportDimensions = {
  team: ["团队", "未设置团队"], framework: ["Framework 版本", "待上报"], unity: ["Unity 版本", "暂无"],
};
const projectReportFilters = createUsageFilters(Object.keys(projectReportDimensions));
const projectListFilters = createUsageFilters(Object.keys(projectReportDimensions));

/** 全选时只存被取消的值，清空后只存重新勾选的值。 */
function createUsageFilters(keys) {
  return Object.fromEntries(keys.map(key => [key, { all: true, values: new Set() }]));
}

function resetUsageFilters(fields, period) {
  for (const field of Object.values(fields)) {
    field.all = true;
    field.values.clear();
  }
  if (period) {
    fields.days.all = false;
    fields.days.values.add(String(period));
  }
}

function usageMatches(field, value) {
  return field.all !== field.values.has(value);
}

function noUsageSelection(fields) {
  return Object.values(fields).some(field => !field.all && field.values.size === 0);
}

function usageWindowDays(fields) {
  return Math.max(0, ...usagePeriods.filter(value => usageMatches(fields.days, value)));
}

function usageFilterQuery(fields) {
  const query = new URLSearchParams({ days: usageWindowDays(fields) });
  for (const [key, field] of Object.entries(fields)) {
    if (key === "days") continue;
    for (const value of field.values) query.append(field.all ? `exclude_${key}` : key, value);
  }
  return query;
}

function node(tag, text, className) {
  const value = document.createElement(tag);
  if (text !== undefined && text !== null) value.textContent = String(text);
  if (className) value.className = className;
  return value;
}

function button(text, action, className = "secondary") {
  const element = node("button", text, className);
  element.type = "button";
  element.addEventListener("click", action);
  return element;
}

function showError(element, message) {
  element.textContent = message || "";
  element.hidden = !message;
}

function stamp(value) {
  return value ? date.format(new Date(value * 1000)) : "暂无";
}

function projectName(id) {
  return data.projects.find((project) => project.id === id)?.name || id;
}

async function request(path, body, method = body === undefined ? "GET" : "POST") {
  const headers = method === "GET" ? {} : { "X-Nova-CSRF": session?.csrf || "" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method,
    cache: "no-store",
    headers,
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (response.status === 401 && session) setSession(null);
  if (!response.ok) throw new Error(result.error || `请求失败（${response.status}）`);
  return result;
}

/** 同一浏览器按账号和栏目保存连续已读位置及单独查阅的上报。 */
function readKey(section, prefix = readStoragePrefix) {
  return `${prefix}${session.username}:${section}`;
}

/** 合并同一批调用在多个标签页分别查阅的行。整批读完后沿用上报编号保存进度。 */
function mergePartialReads(partial, saved, after, viewed) {
  const batches = new Map();
  for (const [id, batch] of partial || []) {
    if (id > after && !viewed.has(id)) batches.set(id, { size: batch.size, indices: new Set(batch.indices) });
  }
  for (const entry of Array.isArray(saved) ? saved : []) {
    if (!Array.isArray(entry)) continue;
    const [id, size, indices] = entry;
    if (!Number.isSafeInteger(id) || id <= after || viewed.has(id) ||
        !Number.isSafeInteger(size) || size < 2 || !Array.isArray(indices)) continue;
    const batch = batches.get(id) || { size, indices: new Set() };
    for (const index of indices) {
      if (Number.isSafeInteger(index) && index >= 1 && index <= batch.size) batch.indices.add(index);
    }
    batches.set(id, batch);
  }
  for (const [id, batch] of batches) {
    if (batch.indices.size === batch.size) {
      viewed.add(id);
      batches.delete(id);
    }
  }
  return batches;
}

/** 合并当前页面和其它标签页记录的已读进度。 */
function currentReadProgress(section) {
  const current = readProgress[section];
  let saved;
  try {
    const value = JSON.parse(localStorage.getItem(readKey(section)));
    if (Number.isSafeInteger(value?.after) && value.after >= 0 && Array.isArray(value.viewed)) saved = value;
  } catch {
    // 浏览器存储不可用时使用当前页面的进度。
  }
  if (!current && !saved) return undefined;
  const after = Math.max(current?.after ?? 0, saved?.after ?? 0);
  const viewed = new Set([...(current?.viewed || []), ...(saved?.viewed || []).filter(Number.isSafeInteger)]);
  const partial = section === "usage" ? mergePartialReads(current?.partial, saved?.partial, after, viewed) : undefined;
  return { after, viewed, partial };
}

/** 带上本机已有的栏目版本与已读位置，首次使用时沿用旧版进度。 */
function dashboardQuery() {
  const query = new URLSearchParams({ days });
  for (const section of unreadSections) {
    if (data?.versions[section]) query.set(`${section}_version`, data.versions[section]);
    const progress = currentReadProgress(section);
    if (progress) query.set(`${section}_after`, progress.after);
    else {
      try {
        const count = Number(localStorage.getItem(readKey(section, legacyReadStoragePrefix)) ?? -1);
        if (Number.isSafeInteger(count) && count >= 0) query.set(`${section}_seen`, count);
      } catch {
        // 没有已保存的进度时，从服务器当前数据开始计数。
      }
    }
  }
  return query;
}

/** 按操作明细的调用序号计算未读行数。跨过 30 天边界的批次可能只剩几个不连续的区间。 */
function unreadCallCount(ranges, batch) {
  if (!ranges) return 1;
  const seen = batch ? [...batch.indices].sort((a, b) => a - b) : [];
  let count = 0;
  let cursor = 0;
  for (const [first, last] of ranges) {
    count += last - first + 1;
    while (cursor < seen.length && seen[cursor] < first) cursor++;
    while (cursor < seen.length && seen[cursor] <= last) {
      count--;
      cursor++;
    }
  }
  return count;
}

/** 更新侧栏的未读条目数，按需同步已展示的条目红点和次数增量。 */
function updateUnread({ sidebarOnly = false } = {}) {
  const activity = data?.activity;
  for (const section of unreadSections) {
    const rows = new Map();
    const ranges = section === "usage" && activity?.sections.usage?.call_ranges;
    let unreadCalls = 0;
    if (session && activity) {
      const { after, items } = activity.sections[section];
      const progress = currentReadProgress(section) || { after, viewed: new Set() };
      let nextAfter = activity.latest;
      for (const [id, key] of items) {
        if (id <= progress.after || progress.viewed.has(id)) continue;
        if (ranges) {
          const remaining = unreadCallCount(ranges[id], progress.partial?.get(id));
          if (!remaining) {
            progress.viewed.add(id);
            progress.partial?.delete(id);
            continue;
          }
          unreadCalls += remaining;
        }
        if (!rows.has(key)) rows.set(key, []);
        rows.get(key).push(id);
        nextAfter = Math.min(nextAfter, id - 1);
      }
      nextAfter = Math.max(progress.after, nextAfter);
      const viewed = [...progress.viewed].filter((id) => id > nextAfter).sort((a, b) => a - b);
      const partial = [];
      for (const [id, batch] of progress.partial || []) {
        if (id > nextAfter) partial.push([id, batch.size, [...batch.indices].sort((a, b) => a - b)]);
        else progress.partial.delete(id);
      }
      partial.sort((a, b) => a[0] - b[0]);
      readProgress[section] = { after: nextAfter, viewed: new Set(viewed), partial: progress.partial };
      try {
        const key = readKey(section);
        const value = JSON.stringify({ after: nextAfter, viewed, partial: partial.length ? partial : undefined });
        if (localStorage.getItem(key) !== value) localStorage.setItem(key, value);
      } catch {
        // 继续使用本页已读进度。
      }
    }
    unreadRows[section] = rows;
    if (section === "usage") {
      unreadUsageIds = new Set([...rows.values()].flat());
    }
    const count = ranges ? unreadCalls : rows.size;
    const unknownCallCount = section === "usage" && !ranges && count > 0;
    const item = byId("nav").querySelector(`[data-view="${section}"]`);
    const badge = item.querySelector(".nav-unread");
    badge.textContent = unknownCallCount ? "•" : count || "";
    badge.hidden = count === 0;
    if (count) {
      const suffix = section === "usage" ? "未读" : "有未读上报";
      const label = unknownCallCount ? "有未读记录，当前服务未提供批次行数" : `${count} ${unreadUnits[section]}${suffix}`;
      item.title = label;
      item.setAttribute("aria-label", `${titles[section]}，${label}`);
    } else {
      item.removeAttribute("title");
      item.removeAttribute("aria-label");
    }
  }
  const markAll = byId("mark-all-read");
  if (markAll) markAll.disabled = !unreadRows[view]?.size;
  for (const item of document.querySelectorAll("button[data-usage-receipt]")) updateTimelineReadButton(item);
  if (sidebarOnly) {
    for (const item of document.querySelectorAll('button[data-unread-section="projects"]')) {
      item.dataset.unreadThrough = activity?.latest ?? 0;
      updateUnreadButton(item);
    }
    return;
  }
  for (const item of document.querySelectorAll("button[data-unread-section]")) updateUnreadButton(item);
  for (const item of document.querySelectorAll(".unread-increment")) updateUnreadIncrement(item);
}

/** 将本栏截至最近一次刷新收到的上报全部标为已读。 */
function markSectionRead(section) {
  if (!unreadRows[section]?.size) return;
  const progress = readProgress[section];
  progress.after = Math.max(progress.after, data.activity.latest);
  updateUnread();
  refreshUnreadList(section);
}

/** 已读后更新当前筛选结果，详情打开期间保留原有列表。 */
function refreshUnreadList(section) {
  if ((view !== section && !(view === "analysis" && section === "usage")) || !unreadOnly.has(view)) return;
  if (byId("details").open) unreadListNeedsPaint = true;
  else paintUnreadList?.({ background: true });
}

/** 只取当前条目渲染时已到达的上报，避免把后台新收到的上报计入旧列表。 */
function unreadItemIds(item) {
  const through = Number(item.dataset.unreadThrough);
  const ids = unreadRows[item.dataset.unreadSection]?.get(item.dataset.unreadKey) || [];
  return ids.filter((id) => id <= through);
}

/** 显示条目红点，并向读屏软件提供该条目的未读数量。 */
function updateUnreadButton(item) {
  const indicator = item.querySelector(".row-unread");
  const count = unreadItemIds(item).length;
  indicator.hidden = count === 0;
  indicator.setAttribute("aria-label", `${count} 条未读`);
}

function markProjectChange(element, changed) {
  let indicator = element.querySelector(":scope > .project-unread");
  if (!indicator && changed) {
    indicator = node("span", null, "row-unread project-unread");
    indicator.setAttribute("role", "img");
    indicator.setAttribute("aria-label", "有更新");
    element.prepend(indicator);
  }
  if (indicator) indicator.hidden = !changed;
}

function projectChangeValue(value, changed) {
  if (!changed) return value;
  const wrapper = node("span");
  wrapper.append(value);
  markProjectChange(wrapper, true);
  return wrapper;
}

/** 在当前条目显示渲染时已收到且尚未查阅的上报数量。 */
function updateUnreadIncrement(item) {
  const count = unreadItemIds(item).length;
  item.textContent = count ? `+${count}` : "";
  item.hidden = count === 0;
}

/** 在同一条目的总次数后显示当前浏览器尚未查看的上报数。 */
function countWithUnread(section, key, total) {
  const count = node("span", String(total), "count-with-unread");
  const increment = node("span", null, "unread-increment");
  increment.dataset.unreadSection = section;
  increment.dataset.unreadKey = key;
  increment.dataset.unreadThrough = data.activity.latest;
  increment.setAttribute("aria-hidden", "true");
  count.append(increment);
  updateUnreadIncrement(increment);
  return count;
}

/** 打开条目成功后，只标记点击时已出现在该条目上的上报。 */
function unreadButton(section, key, label, open) {
  const item = button(null, async () => {
    const account = session;
    const ids = unreadItemIds(item);
    if (!await open(ids) || account !== session || !ids.length) return;
    const progress = readProgress[section];
    for (const id of ids) progress.viewed.add(id);
    updateUnread();
    refreshUnreadList(section);
  }, "link");
  item.append(label);
  addUnreadIndicator(item, section, key);
  return item;
}

/** 项目或问题的红点只对应渲染时已到达的上报。 */
function addUnreadIndicator(item, section, key) {
  item.dataset.unreadSection = section;
  item.dataset.unreadKey = key;
  item.dataset.unreadThrough = data.activity.latest;
  const indicator = node("span", null, "row-unread");
  indicator.setAttribute("role", "img");
  item.prepend(indicator);
  updateUnreadButton(item);
}

/** 清除上一会话的页面数据与临时已读进度。 */
function setSession(value) {
  saveDisplayedUsage();
  displayedUsageCalls.clear();
  session = value;
  data = null;
  disk = {};
  readProgress = {};
  unreadRows = {};
  unreadOnly.clear();
  listPages.clear();
  expandedUsageFilters.clear();
  resetUsageFilters(projectReportFilters);
  resetUsageFilters(projectListFilters);
  resetUsageFilters(analysisFilters, days);
  resetUsageFilters(timelineFilters, days);
  Object.assign(usageChart, { dimension: "module", search: "", historyOnly: false });
  paintLists = null;
  paintUnreadList = null;
  unreadListNeedsPaint = false;
  refreshing = false;
  loadCounter++;
  byId("login").hidden = Boolean(value);
  byId("workspace").hidden = !value;
  byId("account").textContent = value?.username || "";
  byId("content").replaceChildren();
  updateUnread();
  if (!value && byId("details").open) byId("details").close();
}

function pill(text, tone = "") {
  return node("span", text, `pill ${tone}`.trim());
}

/** 用文字和颜色同时标记已通过、已完成或待核对的状态。 */
function statusPill(text, complete) {
  return pill(text, complete ? "success" : "warning");
}

/** 按环境快照的上报值显示工具版本和状态。 */
function snapshotToolStatus(item) {
  const status = node("span", item.version ? `${item.version} ` : "");
  status.append(statusPill(coverageNames[item.state] || item.state, readyCoverageStates.has(item.state)));
  return status;
}

function table(headers, rows) {
  if (!rows.length) return node("p", "暂无符合条件的记录", "empty");
  const wrapper = node("div", null, "scroll");
  const element = node("table");
  const head = element.createTHead().insertRow();
  headers.forEach((title) => head.append(node("th", title)));
  const body = element.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const cell of row) {
      const td = tr.insertCell();
      if (cell instanceof Node) td.append(cell);
      else td.textContent = cell ?? "—";
    }
  }
  wrapper.append(element);
  return wrapper;
}

function panel(title, ...content) {
  const box = node("section", null, "panel");
  if (title) box.append(node("h2", title));
  box.append(...content);
  return box;
}

/** 创建带标签的下拉框，筛选控件可以在选项变化时刷新结果。 */
function control(label, field, options, run) {
  const box = node("label", label);
  const select = node("select");
  for (const [value, name] of options) {
    const option = node("option", name);
    option.value = value;
    select.append(option);
  }
  select.value = String(field);
  if (run) select.addEventListener("change", () => run(select.value));
  box.append(select);
  return box;
}

function filter(name, label, options, repaint) {
  return control(label, filters[name], options, (value) => {
    filters[name] = value;
    repaint();
  });
}

/** 各栏目独立开关未读筛选，并从筛选结果的第一页开始查看。 */
function unreadFilter(section, repaint) {
  const label = node("label", null, "unread-filter");
  const input = node("input");
  input.type = "checkbox";
  input.checked = unreadOnly.has(section);
  input.addEventListener("change", () => {
    if (input.checked) unreadOnly.add(section);
    else unreadOnly.delete(section);
    repaint({ reset: true, background: true });
  });
  label.append(input, "仅未读");
  return label;
}

/** 筛选范围改变时回到第一页，保留该列表选定的每页条数。 */
function resetListPage(id) {
  const state = listPages.get(id);
  if (state) state.page = 1;
}

/** 在浏览器中对已加载的结果取页，筛选后页码最多到新的末页。 */
function localListPage(items, page, size) {
  const total = items.length;
  const number = Math.min(page, Math.max(1, Math.ceil(total / size)));
  return { items: items.slice((number - 1) * size, number * size), page: number, total };
}

/** 分析和列表沿用当前浏览器收到的上报及其已读进度。 */
function unreadSelection(section, includePartial = false) {
  const through = data.activity.latest;
  const { after, viewed, partial } = currentReadProgress(section) || { after: through, viewed: [] };
  const selection = { after, through, viewed: [...viewed].filter((id) => id > after && id <= through) };
  if (includePartial && partial?.size) {
    selection.partial = [];
    for (const [id, batch] of partial) {
      if (id > after && id <= through) {
        for (const index of batch.indices) selection.partial.push([id, index]);
      }
    }
  }
  return selection;
}

/** 让服务端在分页前应用筛选。 */
async function remoteListPage(resource, filters, page, size, onlyUnread = false) {
  const query = new URLSearchParams(filters);
  query.set("page", page);
  query.set("page_size", size);
  const timeline = resource === "usage-timeline";
  const section = timeline ? "usage" : resource;
  if (onlyUnread && !unreadRows[section]?.size) return localListPage([], page, size);
  const selection = onlyUnread ? unreadSelection(section, timeline) : undefined;
  const result = await request(`/api/maintainer/${resource}?${query}`, selection);
  return { items: result[resource], ...result.pagination };
}

/** 每张列表独立保存页码和条数，过期请求不能覆盖新的翻页或筛选结果。 */
function paginatedList(id, title, defaultSize, readPage, renderRows, availableSizes = pageSizes.filter(size => size >= defaultSize), topControls, onDisplayed) {
  const state = listPages.get(id) || { page: 1, size: defaultSize };
  listPages.set(id, state);
  const element = node("div");
  const results = node("div");
  const footer = node("div", null, "pagination");
  footer.setAttribute("role", "group");
  footer.setAttribute("aria-label", `${title}分页`);
  const summary = node("span", null, "pagination-summary");
  summary.setAttribute("role", "status");
  const sizes = availableSizes.map((size) => [size, `${size} 条`]);
  const sizeControl = control("每页", state.size, sizes, (value) => {
    state.size = Number(value);
    paint({ reset: true });
  });
  sizeControl.querySelector("select").setAttribute("aria-label", `${title}每页条数`);
  const previous = button("上一页", () => move(-1));
  const next = button("下一页", () => move(1));
  previous.disabled = next.disabled = true;
  const navigation = node("div", null, "pagination-buttons");
  navigation.append(previous, next);
  const topSummary = topControls && node("span", null, "pagination-summary");
  const topPrevious = topControls && button("上一页", () => move(-1));
  const topNext = topControls && button("下一页", () => move(1));
  if (topControls) {
    topControls.setAttribute("role", "group");
    topControls.setAttribute("aria-label", `${title}顶部翻页`);
    topControls.append(topSummary, sizeControl, topPrevious, topNext);
    footer.append(summary, navigation);
  } else {
    footer.append(summary, sizeControl, navigation);
  }
  element.append(results, footer);

  let timer;
  let latest = 0;
  let lastPage = 1;

  /** 翻页时保留页脚和键盘焦点，待新一页返回后替换表格。 */
  function move(delta) {
    state.page = Math.max(1, Math.min(lastPage, state.page + delta));
    paint({ background: true });
  }

  /** 读取当前页，筛选时清除旧结果，翻页时继续显示现有表格。 */
  function paint({ reset = false, delay = 0, background = false } = {}) {
    if (reset) state.page = 1;
    clearTimeout(timer);
    const run = ++latest;
    if (!background) {
      results.replaceChildren(node("p", "正在读取…", "empty"));
      summary.textContent = "";
      previous.disabled = next.disabled = true;
    }
    syncTopControls();
    results.setAttribute("aria-busy", "true");
    timer = setTimeout(async () => {
      if (!element.isConnected) return;
      try {
        const { items, page, total } = await readPage(state.page, state.size);
        if (run !== latest || !element.isConnected) return;
        state.page = page;
        lastPage = Math.max(1, Math.ceil(total / state.size));
        const content = renderRows(items, page);
        if (results.firstChild !== content) results.replaceChildren(content);
        onDisplayed?.();
        summary.textContent = total ? `第 ${page} / ${lastPage} 页 · 共 ${total} 条` : "共 0 条";
        previous.disabled = page <= 1;
        next.disabled = page >= lastPage;
      } catch (error) {
        if (run === latest && element.isConnected) {
          results.replaceChildren(node("p", error.message, "error"));
          summary.textContent = "";
          previous.disabled = next.disabled = true;
        }
      } finally {
        if (run === latest) {
          results.removeAttribute("aria-busy");
          syncTopControls();
        }
      }
    }, delay);
  }
  function syncTopControls() {
    if (!topControls) return;
    topSummary.textContent = summary.textContent;
    topPrevious.disabled = previous.disabled;
    topNext.disabled = next.disabled;
  }
  return { element, paint };
}

/** 显示上报确认的包标识及版本，缺少归因时由调用处省略。 */
function issuePackage(packageInfo) {
  if (!packageInfo) return null;
  const label = packageInfo.version ? `${packageInfo.id}@${packageInfo.version}` : packageInfo.id;
  return node("code", label, "issue-package");
}

/** 复发记录缺少包归属时，单独说明上报时的 Framework 版本。 */
function issueVersion(issue) {
  if (!issue.recurred || issue.package?.version) return issuePackage(issue.package);
  if (issue.package) return node("code", `${issue.package.id}（版本未知）`, "issue-package");
  return issue.framework_version ? `所属包未知，上报时 Framework ${issue.framework_version}` : "所属包和发生版本未知";
}

/** 总览和问题列表共用同一张表，并标记有新发生记录的问题。 */
function issueRows(issues, checkboxFor) {
  const headers = ["问题", "所属包 / 版本", "状态", "影响项目", "发生次数", "最近发生"];
  if (checkboxFor) headers.unshift("选择");
  return table(headers, issues.map((item) => {
    const projects = button(item.projects, () => openIssueProjects(item.id), "link issue-project-count");
    projects.setAttribute("aria-label", `查看问题 #${item.id} 影响的 ${item.projects} 个项目`);
    const title = unreadButton("issues", String(item.id), `#${item.id}  ${item.title}`, () => openIssue(item.id));
    const status = node("span");
    status.append(statusPill(statusNames[item.status], item.status === "closed"));
    if (item.recurred) status.append(" ", pill("处理后有新发生", "warning"));
    const cells = [title, issueVersion(item), status, projects,
      countWithUnread("issues", String(item.id), item.occurrences), preciseStamp(item.last_seen)];
    if (checkboxFor) cells.unshift(checkboxFor(item));
    return cells;
  }));
}

/** 读取当前问题的项目名单，关闭弹窗后忽略该次查询结果。 */
async function openIssueProjects(id) {
  const title = `#${id} 受影响的项目`;
  const loading = node("p", "正在读取项目…", "empty");
  const options = { closeOnBackdrop: true };
  openDialog(title, [loading], options);
  try {
    const { projects } = await request(`/api/maintainer/issues/${id}/projects`);
    if (!loading.isConnected || !byId("details").open) return;
    const list = node("ul", null, "issue-projects");
    for (const project of projects) {
      const item = node("li");
      item.append(unreadButton("projects", project.id, project.name, () => openProject(project.id)));
      list.append(item);
    }
    openDialog(title, [projects.length ? list : node("p", "暂无受影响的项目", "empty")], options);
  } catch (failure) {
    if (loading.isConnected && byId("details").open) openDialog(title, [node("p", failure.message, "error")], options);
  }
}

function activeProject(project) {
  return project.last_seen && data.server_time - project.last_seen <= 86400;
}

function teamControl(project, returnToProject = false) {
  const control = node("div", null, "project-team");
  if (project.team) control.append(node("span", project.team));
  const edit = button(project.team ? "修改" : "设置团队", () => editTeam(project, returnToProject), "link");
  edit.setAttribute("aria-label", `修改 ${project.name} 的团队`);
  control.append(edit);
  return control;
}

/** 工作区已按上报时间倒序排列。筛选选项和表格读取同一份项目汇总，每列取最近的有效版本。 */
function projectReports() {
  const reports = new Map(data.projects.map(project => [project.id, {
    ...project, framework: "", unity: "", snapshotAt: 0, hasImplementation: false,
  }]));
  for (const item of data.workspaces) {
    const report = reports.get(item.project_id);
    if (!report) continue;
    report.unity ||= reportedVersion(item.unity, "");
    report.snapshotAt = Math.max(report.snapshotAt, item.observed_at);
  }
  for (const item of data.implementation || []) {
    const report = reports.get(item.project_id);
    if (!report) continue;
    report.framework ||= reportedVersion(item.editor_framework, "");
    report.hasImplementation = true;
  }
  return [...reports.values()];
}

/** 汇总项目环境和实施状态，并标记新登记或收到新上报的项目。 */
function projectRows(projects) {
  return table(["项目", "团队", "Framework版本", "Unity", "实施状态", "最近环境上报", "下载诊断"], projects.map((project) => {
    const name = unreadButton("projects", project.id, project.name, (ids) => openProject(project.id, ids));
    const download = node("a", "下载 Markdown", "diagnostic-download");
    download.href = `/api/maintainer/projects/${encodeURIComponent(project.id)}/diagnostics.md`;
    download.setAttribute("aria-label", `下载 ${project.name} 的诊断 Markdown`);
    return [
      name, teamControl(project), project.framework || "待上报", project.unity || "暂无",
      implementationSummary(project.id, project.hasImplementation),
      stamp(project.snapshotAt), download,
    ];
  }));
}

/** 显示项目已确认的三工具配置进度。 */
function implementationSummary(projectId, hasReport) {
  const tools = data.configured_tools?.[projectId];
  const summary = Array.isArray(tools) ? statusPill(`三工具已配置 ${tools.length}/3`, tools.length === 3)
    : hasReport ? node("span", "配置汇总待取得", "muted") : statusPill("待上报", false);
  summary.dataset.toolSummaryProject = projectId;
  return summary;
}

/** 两个项目列表共用筛选和分页，各自保存勾选；栏目的额外条件也在分页前匹配。 */
function projectReportList(id, title, selections, includeProject = () => true) {
  const reports = projectReports();
  const dimensions = Object.keys(projectReportDimensions);
  const list = paginatedList(id, title, 10, (page, size) => {
    const matches = reports.filter(project => includeProject(project) &&
      dimensions.every(key => usageMatches(selections[key], project[key] || "")));
    return localListPage(matches, page, size);
  }, projectRows);
  const controls = node("div", null, "timeline-filters project-report-filters");
  for (const key of dimensions) {
    const [label, missing] = projectReportDimensions[key];
    const picker = multiSelectFilter(label, selections[key], value => value || missing, () => list.paint({ reset: true }));
    const values = new Set(reports.map(project => project[key] || ""));
    picker.setOptions([...values].sort((a, b) => a.localeCompare(b, "zh-CN", { numeric: true })));
    controls.append(picker.field);
  }
  return { ...list, controls };
}

/** 展示总览数量，点击卡片打开对应栏目并套用筛选。 */
function overview() {
  const grid = node("div", null, "metrics");
  const issueScope = { issueProject: "", search: "", includeRecurred: false };
  for (const [label, value, section, preset] of [
    ["已登记项目", data.projects.length, "projects", { projectActivity: "" }],
    ["过去 24 小时有上报", data.projects.filter(activeProject).length, "projects", { projectActivity: "24h" }],
    ["待处理问题", data.issue_counts.active, "issues", { ...issueScope, status: "open" }],
    ["已处理问题", data.issue_counts.handled, "issues", { ...issueScope, status: "closed" }],
  ]) {
    const entry = button(null, () => {
      Object.assign(filters, preset);
      if (section === "projects") resetUsageFilters(projectListFilters);
      unreadOnly.delete(section);
      resetListPage(section);
      openView(section);
      byId("page-title").focus();
    }, "metric");
    entry.append(node("strong", value), node("span", label));
    grid.append(entry);
  }
  const issues = paginatedList("overviewIssues", "待处理问题", 10,
    (page, size) => remoteListPage("issues", { status: "open", sort: "latest" }, page, size), items => issueRows(items));
  const projects = projectReportList("overviewProjects", "项目上报", projectReportFilters);
  paintLists = (options) => {
    issues.paint(options);
    projects.paint(options);
  };
  return [grid, panel("待处理问题", issues.element), panel("项目上报", projects.controls, projects.element)];
}

/** 项目列表与总览共用 24 小时上报口径，切换筛选时只刷新表格。 */
function projectsPage() {
  const toolbar = node("div", null, "toolbar");
  const list = projectReportList("projects", "项目", projectListFilters, project =>
    (filters.projectActivity !== "24h" || activeProject(project)) &&
    (!unreadOnly.has("projects") || unreadRows.projects?.has(project.id)));
  toolbar.append(filter("projectActivity", "上报时间", [["", "全部项目"], ["24h", "过去 24 小时有上报"]],
    () => list.paint({ reset: true })), unreadFilter("projects", list.paint));
  paintLists = paintUnreadList = list.paint;
  return panel(null, toolbar, list.controls,
    node("p", `近 24 小时上报环境快照 ${usageNumber.format(data.snapshot_count_24h)} 份`, "muted"), list.element);
}

/** 本页选择随表格一起重建，批处理只提交用户看到并勾选的版本。 */
function selectableIssueRows(items, onSaved) {
  if (!items.length) return issueRows(items);
  const wrapper = node("div", null, "issue-selection");
  const bar = node("div", null, "issue-batch-bar");
  const all = node("input");
  all.type = "checkbox";
  const label = node("label");
  label.append(all, "全选本页");
  const count = node("span", "", "muted");
  count.setAttribute("role", "status");
  const error = node("p", "", "error");
  error.hidden = true;
  error.setAttribute("role", "alert");
  const selected = new Map();
  const inputs = new Map();
  let deleting = false;

  /** 冻结弹窗打开时的问题编号与版本，不从筛选条件重新推算。 */
  function targets() {
    return [...selected.values()].map(({ id, revision }) => ({ id, revision }));
  }

  const edit = button("批量处理", () => {
    const issues = targets();
    const editor = issueForm(null, data.assignees, async (changes, form) => {
      const result = await request("/api/maintainer/issues/batch", { action: "update", issues, changes });
      if (form.isConnected && byId("details").open) byId("details").close();
      onSaved(`已处理 ${result.count} 个问题。`);
    });
    openDialog(`批量处理 · ${issues.length} 个问题`, [editor.form], { closeOnBackdrop: true, hasEdits: editor.hasEdits });
  }, "primary");
  const remove = button("批量删除", async () => {
    const issues = targets();
    if (!window.confirm(`确定删除选中的 ${issues.length} 个问题吗？这些问题的发生记录和处理记录也会删除。此操作不可撤销。`)) return;
    deleting = true;
    sync();
    showError(error, "");
    try {
      const result = await request("/api/maintainer/issues/batch", { action: "delete", issues });
      onSaved(`已删除 ${result.count} 个问题。`);
    } catch (failure) {
      showError(error, failure.message);
    } finally {
      deleting = false;
      sync();
    }
  }, "danger");

  /** 同步半选状态，旧合并记录仍可选中删除。 */
  function sync() {
    const merged = [...selected.values()].some(item => item.duplicate_of);
    all.checked = selected.size === items.length;
    all.indeterminate = selected.size > 0 && !all.checked;
    all.disabled = deleting;
    count.textContent = `已选 ${selected.size} 个问题` + (merged ? "（含已合并的问题，仅可删除）" : "");
    edit.disabled = deleting || !selected.size || merged;
    remove.disabled = deleting || !selected.size;
    for (const [id, input] of inputs) {
      input.checked = selected.has(id);
      input.disabled = deleting;
    }
  }
  all.addEventListener("change", () => {
    selected.clear();
    if (all.checked) for (const item of items) selected.set(item.id, item);
    sync();
  });
  const rows = issueRows(items, item => {
    const input = node("input");
    input.type = "checkbox";
    input.setAttribute("aria-label", `选择问题 #${item.id}`);
    inputs.set(item.id, input);
    input.addEventListener("change", () => {
      if (input.checked) selected.set(item.id, item);
      else selected.delete(item.id);
      sync();
    });
    return input;
  });
  sync();
  bar.append(label, count, edit, remove);
  wrapper.append(bar, error, rows);
  return wrapper;
}

/** 将筛选条件和排序一起交给服务端查询问题。 */
function issuesPage() {
  const fields = node("div", null, "issue-filter-fields");
  const options = node("div", null, "issue-filter-options");
  const nameCounts = new Map();
  for (const { name } of data.projects) nameCounts.set(name, (nameCounts.get(name) || 0) + 1);
  const projects = data.projects.map(({ id, name }) => [id, nameCounts.get(name) > 1 ? `${name}（${id}）` : name]);
  if (filters.issueProject && !projects.some(([id]) => id === filters.issueProject)) {
    filters.issueProject = "";
    resetListPage("issues");
  }
  const search = node("label", "搜索问题");
  const input = node("input");
  input.type = "search";
  input.placeholder = "编号、模块或标题";
  input.value = filters.search;
  const receipt = node("p", "", "muted");
  receipt.hidden = true;
  receipt.setAttribute("role", "status");
  const list = paginatedList("issues", "问题", 50, (page, size) => remoteListPage("issues", {
    sort: filters.issueSort, q: filters.search.trim(), project: filters.issueProject, status: filters.status,
    include_recurred: filters.status === "open" && filters.includeRecurred ? "1" : "0",
  }, page, size, unreadOnly.has("issues")), items => selectableIssueRows(items, message => {
    if (!receipt.isConnected) return;
    receipt.textContent = message;
    receipt.hidden = false;
    list.paint();
  }));
  input.addEventListener("input", () => {
    filters.search = input.value;
    list.paint({ reset: true, delay: 180 });
  });
  search.append(input);
  const applyFilters = () => list.paint({ reset: true });
  const recurrences = node("label", null, "unread-filter");
  const include = node("input");
  include.type = "checkbox";
  include.checked = filters.includeRecurred;
  recurrences.hidden = filters.status !== "open";
  recurrences.append(include, "包含处理后新发生");
  include.addEventListener("change", () => {
    filters.includeRecurred = include.checked;
    applyFilters();
  });
  fields.append(search, filter("issueProject", "项目", [["", "全部项目"], ...projects], applyFilters),
    filter("status", "状态", [["", "全部"], ...Object.entries(statusNames)], () => {
      include.checked = filters.includeRecurred = false;
      recurrences.hidden = filters.status !== "open";
      applyFilters();
    }), filter("issueSort", "排序", sortOptions, applyFilters));
  options.append(recurrences, unreadFilter("issues", list.paint));
  paintLists = paintUnreadList = list.paint;
  const box = panel(null, fields, options, receipt, list.element);
  box.classList.add("issues-panel");
  return box;
}

function usageReporter(record, snapshotAt = record.snapshot_at) {
  const name = record.git_user_name;
  const reporter = node("span", name || (snapshotAt ? "未上报 Git 名称" : "暂无对应环境快照"));
  if (snapshotAt) reporter.title = `工程的 Git user.name · 环境快照 ${preciseStamp(snapshotAt)}`;
  return reporter;
}

/** 标记单次操作时，保留同批其它行及其它页的未读状态。 */
function updateTimelineReadButton(item) {
  const id = Number(item.dataset.usageReceipt);
  const index = Number(item.dataset.callIndex);
  const ranges = data?.activity?.sections.usage?.call_ranges?.[id];
  item.hidden = !unreadUsageIds.has(id) || Boolean(readProgress.usage?.partial?.get(id)?.indices.has(index))
    || Boolean(ranges && !ranges.some(([first, last]) => index >= first && index <= last));
}

/** 只登记已挂到使用记录当前页且显示红点的行。切页、改筛选时保留之前展示过的行。 */
function rememberDisplayedUsage() {
  if (view !== "usage" || document.hidden) return;
  for (const dot of byId("content").querySelectorAll("button[data-usage-receipt]:not([hidden])")) {
    const { usageReceipt, callIndex, batchSize } = dot.dataset;
    displayedUsageCalls.set(`${usageReceipt}:${callIndex}`, [Number(usageReceipt), Number(callIndex), Number(batchSize)]);
  }
}

/** 单行点击和主动刷新共用逐次调用的已读进度，跨页批次保留尚未展示的行。 */
function markUsageCallsRead(calls) {
  if (!calls.length) return false;
  const progress = currentReadProgress("usage");
  if (!progress) return false;
  let changed = false;
  for (const [id, index, size] of calls) {
    displayedUsageCalls.delete(`${id}:${index}`);
    if (id <= progress.after || progress.viewed.has(id)) continue;
    if (size === 1) progress.viewed.add(id);
    else {
      const batch = progress.partial.get(id) || { size, indices: new Set() };
      if (batch.indices.has(index)) continue;
      batch.indices.add(index);
      progress.partial.set(id, batch);
    }
    changed = true;
  }
  readProgress.usage = progress;
  return changed;
}

/** 整页重载或退出账号前，用同一份浏览器已读进度保存已经展示过的行。 */
function saveDisplayedUsage() {
  if (markUsageCallsRead([...displayedUsageCalls.values()])) updateUnread();
}

document.addEventListener("visibilitychange", rememberDisplayedUsage);
window.addEventListener("pagehide", saveDisplayedUsage);

function timelineReadButton(record) {
  const id = record.activity_id;
  const index = record.call_index;
  const size = record.batch_size;
  const item = button(null, () => {
    if (item.hidden || !markUsageCallsRead([[id, index, size]])) return;
    updateUnread();
    refreshUnreadList("usage");
  }, "timeline-read");
  const label = "将这条操作标为已读";
  item.title = label;
  item.setAttribute("aria-label", label);
  item.dataset.usageReceipt = id;
  item.dataset.callIndex = index;
  item.dataset.batchSize = size;
  item.append(node("span", null, "row-unread"));
  updateTimelineReadButton(item);
  return item;
}

function closeUsageHint() {
  const hint = document.getElementById("usage-operation-hint");
  if (!hint) return;
  hint.previousElementSibling.removeAttribute("aria-describedby");
  hint.remove();
}

/** 横向滚动和键盘自动滚动后，说明仍紧贴可见的操作名称。 */
function positionUsageHint() {
  const hint = document.getElementById("usage-operation-hint");
  if (!hint) return;
  const bounds = hint.previousElementSibling.getBoundingClientRect();
  const table = hint.closest(".usage-details-table").getBoundingClientRect();
  if (bounds.bottom <= 0 || bounds.top >= window.innerHeight ||
      bounds.right <= Math.max(0, table.left) || bounds.left >= Math.min(window.innerWidth, table.right)) {
    closeUsageHint();
    return;
  }
  const left = Math.max(8, Math.min(bounds.left, document.documentElement.clientWidth - hint.offsetWidth - 8));
  const below = bounds.bottom + hint.offsetHeight <= window.innerHeight;
  hint.style.left = `${left}px`;
  hint.style.top = `${below ? bounds.bottom : Math.max(0, bounds.top - hint.offsetHeight)}px`;
}

function showUsageHint(event) {
  const operation = event.target.closest(".usage-operation");
  if (!operation || operation.hasAttribute("aria-describedby")) return;
  closeUsageHint();
  const hint = node("span", operation.getAttribute("aria-description"), "usage-operation-hint");
  hint.id = "usage-operation-hint";
  hint.setAttribute("role", "tooltip");
  operation.after(hint);
  operation.setAttribute("aria-describedby", hint.id);
  positionUsageHint();
}

function leaveUsageHint(event) {
  const hint = document.getElementById("usage-operation-hint");
  if (!hint) return;
  const operation = hint.previousElementSibling;
  if (operation.contains(event.relatedTarget) || hint.contains(event.relatedTarget)) return;
  if (event.type === "pointerout" && operation === document.activeElement) return;
  closeUsageHint();
}

document.addEventListener("keydown", event => { if (event.key === "Escape") closeUsageHint(); });
document.addEventListener("scroll", positionUsageHint, true);
window.addEventListener("resize", positionUsageHint);

/** 所有调用直接按时间排列；早期批次或场次只注明实际留存的时间。 */
function usageRows(items) {
  const details = table(["发生时间", "项目", "模块", "操作", "来源", "操作类型", "结果", "上报人", "Framework", "Unity", "操作系统"], items.map((item) => {
    const time = node("span", preciseStamp(item.observed_at ?? item.batch_observed_at));
    if (item.time_kind === "batch" || item.time_kind === "session") {
      time.append(node("small", item.time_kind === "batch" ? "仅知批末时间" : "旧版场次记录", "timeline-time-note"));
    }
    const name = usageOperationName(item.operation);
    const operation = node(name === item.operation ? "code" : "span", name, "usage-operation");
    operation.tabIndex = 0;
    operation.setAttribute("aria-description", item.description || "暂无该操作的说明。");
    const label = node("span");
    if (unreadUsageIds.has(item.activity_id)) label.append(timelineReadButton(item));
    label.append(operation);
    return [time, projectName(item.project_id), usageCategoryLabel("module", { id: item.module }), label,
      usageSources[item.source] || "未标注", usageCategoryLabel("entry", { id: item.entry }),
      statusPill(outcomeNames[item.outcome] || item.outcome, completedOutcomes.has(item.outcome)),
      usageReporter(item), reportedVersion(item.framework), reportedVersion(item.unity),
      operatingSystemNames[item.operating_system] || "待上报"];
  }));
  details.classList.add("usage-details-table");
  details.addEventListener("pointerover", showUsageHint);
  details.addEventListener("focusin", showUsageHint);
  details.addEventListener("pointerout", leaveUsageHint);
  details.addEventListener("focusout", leaveUsageHint);
  return details;
}

function usageOperationName(id) {
  return Object.hasOwn(implementationStages, id) ? implementationStages[id] : id;
}

/** 显示工具的产品名称，筛选查询仍使用原标识。 */
function usageModuleName(id) {
  if (id === "upm") return implementationModules.upm;
  return id === "unity-mcp" ? usageEntries[id] : id;
}

function resetUsageRankings() {
  for (const id of ["usageAnalysis", "usageDevelopment", "usagePlay", "usageProjectModules"]) resetListPage(id);
}

/** 维度名称沿用使用记录与模块清单，保留历史未知类型。 */
function usageCategoryLabel(dimension, item) {
  if (dimension === "operation") return usageOperationName(item.id);
  if (dimension === "source") return usageSources[item.id] || item.id || "未标注";
  if (dimension === "entry") return usageEntries[item.id] || item.id || "未标注";
  if (dimension === "module") {
    const id = moduleAliases.get(item.id) || item.id;
    if (Object.hasOwn(implementationModules, id)) return implementationModules[id];
    if (id === "bundle") return implementationStages["bundle-build"];
    return item.label || usageModuleName(id);
  }
  return item.id;
}

/** 有采集入口且没有任何已保留调用证据的模块可归入历史无上报。 */
function unreportedUsageModule(item) {
  return item.tracked && !item.history && !item.tool_history && !item.play_history;
}

/** 以当前排行的总次数为分母，保留未采集次数的条目。 */
function usageChartRow(dimension, { item, title, count }, total) {
  const row = node("li", null, "usage-chart-row");
  const label = node("span", null, "usage-chart-label");
  const name = node(dimension === "operation" && title === item.id ? "code" : "span", title);
  name.title = item.description || item.id;
  label.append(name);
  if (dimension !== "module" && !count) {
    label.append(node("small", item.history ? "有历史记录" : "历史无上报",
      item.history ? "muted" : "usage-history-empty"));
  }

  const share = total && count !== null ? count / total : 0;
  const bar = node("span", null, "usage-chart-track");
  bar.setAttribute("aria-hidden", "true");
  if (share) {
    const fill = node("span");
    fill.style.width = `${share * 100}%`;
    bar.append(fill);
  }
  const percent = share > 0 && share < .001 ? "<0.1%" : usagePercent.format(share);
  row.append(label, bar, node("span", count === null ? "—" : usageNumber.format(count), "usage-chart-value"),
    node("span", count === null ? "—" : percent, "usage-chart-value"));
  return row;
}

/** 各排行独立排序和翻页，占比使用搜索前的总次数。 */
function usageRanking(id, title, emptyMessage = "没有匹配的类型") {
  let rows = [];
  let total = 0;
  let dimension = "module";
  const chart = paginatedList(id, title, 10, (page, size) => localListPage(rows, page, size), (visible) => {
    if (!visible.length) return node("p", emptyMessage, "empty");
    const header = node("div", null, "usage-chart-row usage-chart-header");
    header.append(node("span", "名称"), node("span"), node("span", "次数"), node("span", "占比"));
    const list = node("ul", null, "usage-chart-list");
    for (const row of visible) list.append(usageChartRow(dimension, row, total));
    const content = document.createDocumentFragment();
    content.append(header, list);
    return content;
  });
  chart.element.classList.add("usage-ranking-list");
  chart.element.setAttribute("role", "region");
  chart.element.setAttribute("aria-label", title);
  return {
    element: chart.element,
    show(items, chartDimension, chartTotal, countFor) {
      dimension = chartDimension;
      total = chartTotal;
      rows = items.map(({ item, title }) => ({ item, title, count: countFor(item) }))
        .sort((a, b) => (b.count ?? -1) - (a.count ?? -1) || a.title.localeCompare(b.title, "zh-CN"));
      chart.paint({ background: true });
    },
  };
}

/** 按项目和模块展示同一筛选范围内的记录、调用与失败情况。 */
function projectModuleRanking() {
  const projects = new Map(data.projects.map(project => [project.id, project.name]));
  let rows = [];
  const list = paginatedList("usageProjectModules", "项目 × 模块", 10,
    (page, size) => localListPage(rows, page, size),
    items => table(["项目", "模块", "记录数", "开发调用", "其中 Skill 调用", "Play 调用", "失败或阻塞", "最近使用"],
      items.map(row => [row.project, row.moduleName, usageNumber.format(row.count), usageNumber.format(row.development_calls),
        usageNumber.format(row.skill_calls), row.play_calls == null ? "—" : usageNumber.format(row.play_calls),
        usageNumber.format(row.problems), stamp(row.last_used)])));
  list.element.classList.add("usage-project-modules");
  list.element.setAttribute("role", "region");
  list.element.setAttribute("aria-label", "项目与模块排行");
  const order = filter("projectModuleSort", "排序", [["count", "记录数"], ["development_calls", "开发调用"],
    ["skill_calls", "Skill 调用"], ["play_calls", "Play 调用"], ["problems", "失败或阻塞"], ["last_used", "最近使用"]],
    () => paint({ reset: true }));
  order.classList.add("usage-rank-sort");
  function paint(options) {
    const key = filters.projectModuleSort;
    rows.sort((a, b) => (b[key] ?? -1) - (a[key] ?? -1) || a.project.localeCompare(b.project, "zh-CN")
      || a.moduleName.localeCompare(b.moduleName, "zh-CN") || a.project_id.localeCompare(b.project_id));
    list.paint(options);
  }
  return {
    element: list.element, order,
    show(items, query) {
      rows = items.map(row => ({ ...row, project: projects.get(row.project_id) || row.project_id,
        moduleName: usageCategoryLabel("module", { id: row.module }) }))
        .filter(row => !query || `${row.project} ${row.moduleName} ${row.project_id} ${row.module}`.toLowerCase().includes(query));
      paint({ background: true });
    },
  };
}

/** 按页显示使用分析，切换维度、搜索和翻页复用已加载的数据。 */
function usageAnalysis(updateModuleOptions) {
  const through = data.activity.latest;
  const element = node("section", null, "usage-analysis");
  const totals = node("div", null, "usage-analysis-totals");
  const metrics = ["记录数", "开发调用", "其中 Skill 调用", "历史无调用上报的模块"].map((label) => {
    const tile = node("div", null, "usage-analysis-metric");
    const number = node("strong", "—");
    tile.append(node("span", label), number);
    totals.append(tile);
    return number;
  });
  const controls = node("div", null, "usage-analysis-controls");
  const rankingTitle = node("div", null, "usage-ranking-title");
  rankingTitle.append(node("h2", "使用排行"));
  const tabs = node("div", null, "usage-analysis-dimensions");
  tabs.setAttribute("role", "group");
  tabs.setAttribute("aria-label", "使用分析维度");
  const search = node("input");
  search.type = "search";
  search.placeholder = "搜索名称";
  search.setAttribute("aria-label", "搜索当前维度");
  search.value = usageChart.search;
  search.addEventListener("input", () => {
    usageChart.search = search.value;
    showChart({ reset: true });
  });
  const choices = usageDimensions.map(([id, label]) => button(label, () => {
    if (usageChart.dimension === id) return;
    Object.assign(usageChart, { dimension: id, search: "" });
    search.value = "";
    showChart({ reset: true });
  }, "secondary"));
  tabs.append(...choices);
  rankingTitle.append(tabs);
  const projectModules = projectModuleRanking();
  const tools = node("div", null, "usage-ranking-tools");
  tools.append(projectModules.order, search);
  controls.append(rankingTitle, tools);
  const historyControl = node("label");
  const history = node("input");
  history.type = "checkbox";
  history.checked = usageChart.historyOnly;
  history.addEventListener("change", () => {
    usageChart.historyOnly = history.checked;
    resetListPage("usageDevelopment");
    showChart();
  });
  historyControl.append(history, "只看历史无上报");

  const note = node("p", null, "usage-analysis-note muted");
  const status = node("p", "正在读取使用分析…", "empty");
  status.setAttribute("role", "status");
  const chart = usageRanking("usageAnalysis", "使用分析");
  chart.element.setAttribute("aria-label", "使用次数与占比");
  const development = usageRanking("usageDevelopment", "开发次数");
  const play = usageRanking("usagePlay", "Play 次数", "暂无匹配的 Play 上报");
  const rankings = node("div", null, "usage-module-rankings");
  const developmentHeading = node("div", null, "usage-ranking-heading");
  developmentHeading.append(node("h3", "开发次数"), historyControl);
  const playHeading = node("div", null, "usage-ranking-heading");
  playHeading.append(node("h3", "Play 次数"));
  const developmentSection = node("section");
  developmentSection.append(developmentHeading, development.element);
  const playSection = node("section");
  playSection.append(playHeading, play.element);
  rankings.append(developmentSection, playSection);
  element.append(totals, panel(null, controls, note, rankings, projectModules.element, chart.element, status));

  let payload = null;
  let scope = "";
  let latest = 0;

  /** 更新当前维度的完整排行，再用分页展示符合条件的条目。 */
  function showChart({ reset = false } = {}) {
    if (reset) resetUsageRankings();
    const dimension = usageChart.dimension;
    const driver = operationDrivers[dimension];
    const category = driver ? "operation" : dimension;
    choices.forEach((choice, index) => choice.setAttribute("aria-pressed", String(usageDimensions[index][0] === dimension)));
    search.hidden = dimension === "entry";
    const modules = dimension === "module";
    const byProject = dimension === "project_modules";
    search.placeholder = byProject ? "搜索项目或模块" : "搜索名称";
    search.setAttribute("aria-label", search.placeholder);
    projectModules.order.hidden = !byProject;
    if (modules) {
      note.textContent = "开发次数包含 Skill 调用和手动操作。一次 Play 上报可包含多次调用，旧版只记录场次时显示「—」。";
    } else if (byProject) {
      note.textContent = "开发调用包含 Skill 调用。Play 调用列统计已上报的次数，仅有旧版场次时显示「—」。";
    } else if (driver) {
      note.textContent = "";
    } else {
      note.textContent = "占比按收到的上报条数计算，含 Skill 调用。历史状态查看所选项目的全部上报时间。";
    }
    rankings.hidden = !payload || !modules;
    projectModules.element.hidden = !payload || !byProject;
    chart.element.hidden = !payload || modules || byProject;
    if (!payload) return;
    const query = usageChart.search.trim().toLowerCase();
    if (byProject) {
      projectModules.show(payload.project_modules, query);
      return;
    }
    let items = payload.dimensions[dimension];
    let total = payload.total;
    if (driver) {
      const sources = payload.dimensions.source;
      total = sources.find(item => item.id === driver).count;
      const legacy = sources.find(item => item.id === "legacy").count;
      if (usageMatches(analysisFilters.source, driver)) {
        const share = payload.total ? total / payload.total : 0;
        note.textContent = `${usageSources[driver]} 共 ${usageNumber.format(total)} 条上报，占当前筛选记录的 ${usagePercent.format(share)}。表内占比按该来源计算。`;
      } else {
        items = [];
        note.textContent = `当前来源筛选未包含 ${usageSources[driver]}。`;
      }
      if (legacy) note.textContent += ` 另有 ${usageNumber.format(legacy)} 条记录的发起方未确认。`;
    }
    const field = analysisFilters[category];
    const rows = items.filter(item => !field || usageMatches(field, item.id || "legacy"))
      .map((item) => ({ item, title: usageCategoryLabel(category, item) }))
      .filter(({ item, title }) => !query || `${title} ${item.id} ${item.description || ""}`.toLowerCase().includes(query));
    if (!modules) {
      chart.show(rows, category, total, (item) => item.count);
      return;
    }
    const developmentRows = usageChart.historyOnly ? rows.filter(({ item }) => unreportedUsageModule(item)) : rows;
    const playRows = usageMatches(analysisFilters.source, "editor")
      ? rows.filter(({ item }) => item.play_history) : [];
    development.show(developmentRows, dimension, payload.development_calls,
      (item) => item.tracked ? item.development_calls : null);
    play.show(playRows, dimension, payload.play_calls, (item) => item.play_calls);
  }

  /** 按当前筛选更新图表，旧请求返回时不覆盖新范围。 */
  async function paint() {
    const query = usageFilterQuery(analysisFilters);
    query.set("through", through);
    const selection = unreadOnly.has("analysis") ? unreadSelection("usage") : undefined;
    const empty = noUsageSelection(analysisFilters);
    const scopeKey = JSON.stringify([query.toString(), selection, empty]);
    const run = ++latest;
    if (scopeKey !== scope) {
      const reset = Boolean(scope);
      scope = scopeKey;
      payload = null;
      for (const metric of metrics) metric.textContent = "—";
      status.textContent = "正在读取使用分析…";
      status.hidden = false;
      showChart({ reset });
    }
    if (empty) {
      for (const metric of metrics) metric.textContent = "0";
      status.textContent = "暂无符合条件的记录";
      status.hidden = false;
      return;
    }
    try {
      const result = await request(`/api/maintainer/usage-analysis?${query}`, selection);
      if (run !== latest || !element.isConnected) return;
      payload = result;
      const neverReported = result.dimensions.module.filter(item =>
        usageMatches(analysisFilters.module, item.id) && unreportedUsageModule(item)).length;
      [result.total, result.development_calls, result.skill_calls, neverReported].forEach((value, index) => {
        metrics[index].textContent = usageNumber.format(value);
      });
      status.hidden = true;
      showChart();
      updateModuleOptions(result.dimensions.module);
    } catch (error) {
      if (run === latest && element.isConnected) {
        status.textContent = error.message;
        status.hidden = false;
      }
    }
  }
  return { element, paint };
}

/** 按选定范围展示调用统计和各维度排行。 */
function analysisPage() {
  const moduleIds = new Set(data.usage_modules.map(id => moduleAliases.get(id) || id));
  const options = {
    source: Object.keys(usageSources), entry: [...Object.keys(usageEntries), "legacy"],
    project: data.projects.map(item => item.id), module: [...moduleIds], days: usagePeriods,
  };
  const analysis = usageAnalysis(modules => {
    const previous = moduleIds.size;
    for (const item of modules) moduleIds.add(item.id);
    if (moduleIds.size !== previous) controls.pickers.get("module").setOptions([...moduleIds].sort());
  });
  const controls = usageFilterPanel("analysis", analysisFilters, analysisPrimaryKeys, analysisExtraKeys, options, () => {
    resetUsageRankings();
    analysis.paint();
  });
  paintUnreadList = analysis.paint;
  paintLists = () => { void controls.loadOptions(); void analysis.paint(); };
  return [controls.element, analysis.element];
}

function timelineLabel(key, value) {
  switch (key) {
    case "days": return `${value} 天`;
    case "project": return projectName(value);
    case "operation": return usageOperationName(value);
    case "module": return usageCategoryLabel("module", { id: value });
    case "entry": return usageEntries[value] || (value === "legacy" ? "未标注" : value);
    case "source": return usageSources[value] || value;
    case "outcome": return outcomeNames[value] || value;
    case "os": return operatingSystemNames[value] || value || "待上报";
    case "reporter": return value || "未上报 Git 名称";
    default: return reportedVersion(value);
  }
}

/** 点击选项立即筛选，面板保持打开，便于继续勾选同一维度的其他值。 */
function multiSelectFilter(title, selection, optionLabel, onChange) {
  let choices = [];
  const field = node("div", null, "timeline-field");
  const caption = node("span", title);
  const picker = node("details", null, "timeline-picker");
  picker.name = "timeline-filters";
  const summary = node("summary");
  const current = node("span");
  summary.append(current);
  const menu = node("div", null, "timeline-menu");
  menu.setAttribute("role", "group");
  menu.setAttribute("aria-label", title);
  const search = node("input");
  search.type = "search";
  search.placeholder = `搜索${title}`;
  search.setAttribute("aria-label", search.placeholder);
  const all = node("label", null, "usage-select-all");
  const master = node("input");
  master.type = "checkbox";
  all.append(master, "全部");
  master.addEventListener("change", () => {
    selection.all = master.checked;
    selection.values.clear();
    for (const input of list.querySelectorAll("input")) input.checked = selection.all;
    updateSummary();
    onChange();
  });
  const list = node("div", null, "timeline-choices");
  const empty = node("span", "暂无匹配项", "muted");

  function updateSummary() {
    const names = choices.filter(value => usageMatches(selection, value)).map(optionLabel);
    master.checked = choices.length ? names.length === choices.length : selection.all;
    master.indeterminate = names.length > 0 && !master.checked;
    current.textContent = master.checked ? "全部" : names.length > 1 ? `${names[0]} 等 ${names.length} 项` : names[0] || "未选择";
    summary.setAttribute("aria-label", `${title}，${current.textContent}`);
    summary.title = master.indeterminate ? names.join("、") : current.textContent;
    picker.classList.toggle("has-selection", !master.checked);
  }

  function searchOptions() {
    const text = search.value.trim().toLowerCase();
    let count = 0;
    for (const row of list.children) {
      row.hidden = !row.dataset.search.includes(text);
      if (!row.hidden) count++;
    }
    empty.hidden = count > 0;
  }

  function setOptions(values) {
    list.replaceChildren();
    // 窄时间窗中暂时消失的已选值仍可取消。
    choices = [...new Set([...values, ...selection.values])];
    for (const value of choices) {
      const row = node("label");
      const name = optionLabel(value);
      row.dataset.search = `${name} ${value}`.toLowerCase();
      const input = node("input");
      input.type = "checkbox";
      input.value = value;
      input.checked = usageMatches(selection, value);
      input.addEventListener("change", () => {
        if (input.checked !== selection.all) selection.values.add(value);
        else selection.values.delete(value);
        if (selection.values.size === choices.length) {
          selection.all = !selection.all;
          selection.values.clear();
        }
        updateSummary();
        onChange();
      });
      row.append(input, node("span", name));
      list.append(row);
    }
    search.hidden = choices.length < 7;
    if (search.hidden) search.value = "";
    searchOptions();
    updateSummary();
  }

  search.addEventListener("input", searchOptions);
  picker.addEventListener("toggle", () => {
    if (!picker.open) {
      search.value = "";
      searchOptions();
    }
  });
  picker.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      picker.open = false;
      summary.focus();
    }
  });
  menu.append(search, all, list, empty);
  picker.append(summary, menu);
  field.append(caption, picker);
  updateSummary();
  function sync() {
    for (const input of list.querySelectorAll("input")) input.checked = usageMatches(selection, input.value);
    updateSummary();
  }
  return { field, setOptions, sync };
}

document.addEventListener("pointerdown", event => {
  const open = document.querySelector(".timeline-picker[open]");
  if (open && !open.contains(event.target)) open.open = false;
});

/** 两页共用的筛选区，收起次要条件时仍保留选择。 */
function usageFilterPanel(section, fields, primary, extra, presets, onChange) {
  const heading = node("div", null, "usage-filter-heading");
  const actions = node("div", null, "timeline-actions");
  const main = node("div", null, "timeline-filters");
  const more = node("div", null, "timeline-filters usage-extra-filters");
  const pickers = new Map();
  const dynamicKeys = [...primary, ...extra].filter(key => !Object.hasOwn(presets, key));
  const through = data.activity.latest;
  const feedback = node("p", "", "error");
  feedback.setAttribute("role", "alert");
  feedback.hidden = true;
  let lastWindow;
  let optionsRevision;
  let expiresAt;
  let pendingOptions;
  let optionRequest = 0;
  const clear = button("清除筛选", () => {
    resetUsageFilters(fields);
    unreadOnly.delete(section);
    unread.querySelector("input").checked = false;
    for (const picker of pickers.values()) picker.sync();
    changed("days");
  }, "link");
  const unread = unreadFilter(section, () => changed());
  const expanded = button(null, () => {
    if (expandedUsageFilters.has(section)) expandedUsageFilters.delete(section);
    else expandedUsageFilters.add(section);
    updateControls();
    if (!more.hidden) void loadOptions();
  }, "link more-filters");
  more.id = `${section}-extra-filters`;
  expanded.setAttribute("aria-controls", more.id);
  function active(key) {
    const field = fields[key];
    return !field.all || field.values.size > 0;
  }
  function updateControls() {
    clear.disabled = !unreadOnly.has(section) && !Object.keys(fields).some(active);
    const count = extra.filter(active).length;
    more.hidden = !expandedUsageFilters.has(section);
    expanded.setAttribute("aria-expanded", String(!more.hidden));
    expanded.textContent = (more.hidden ? "更多筛选" : "收起筛选") + (count ? `（已用 ${count} 项）` : "");
  }
  function changed(key) {
    updateControls();
    if (key === "days" && section === "analysis") void loadOptions();
    onChange();
  }
  for (const key of [...primary, ...extra]) {
    const picker = multiSelectFilter(timelineDimensions[key], fields[key], value => timelineLabel(key, value), () => changed(key));
    picker.setOptions(presets[key] || []);
    pickers.set(key, picker);
    (extra.includes(key) ? more : main).append(picker.field);
  }
  actions.append(unread, clear);
  heading.append(node("h2", "筛选"), actions);
  const element = panel(null, heading, main);
  element.classList.add("usage-filter-panel");
  element.append(expanded, more, feedback);
  updateControls();

  /** 翻页按服务端版本和时间复用候选项；本地空列表没有版本时传 null 单独核实候选。 */
  async function loadOptions(revision, asOf) {
    const days = usageWindowDays(fields);
    if (lastWindow === days && pendingOptions) {
      const current = optionRequest;
      try { await pendingOptions; } catch { return; }
      if (optionRequest !== current || lastWindow !== days || !element.isConnected || revision === null) return;
    }
    if (lastWindow === days && (revision === undefined ||
        (revision !== null && optionsRevision === revision && (expiresAt == null || asOf < expiresAt)))) return;
    const run = ++optionRequest;
    // 分析页的常用项已就绪，只在展开时读取其余实际取值。
    if (more.hidden && dynamicKeys.every(key => extra.includes(key))) {
      lastWindow = undefined;
      return;
    }
    lastWindow = days;
    showError(feedback, "");
    try {
      pendingOptions = days ? request(`/api/maintainer/usage-timeline-options?${new URLSearchParams({ days, through })}`) : Promise.resolve({ options: {} });
      const result = await pendingOptions;
      if (run !== optionRequest || !element.isConnected) return;
      optionsRevision = result.revision;
      expiresAt = result.expires_at;
      for (const key of dynamicKeys) pickers.get(key).setOptions(result.options[key] || []);
    } catch (error) {
      if (run === optionRequest && element.isConnected) {
        lastWindow = undefined;
        showError(feedback, error.message);
      }
    } finally {
      if (run === optionRequest) pendingOptions = null;
    }
  }
  return { element, pickers, loadOptions };
}

/** 所有明细条件在服务端先匹配，再对选中的操作逐次分页。 */
function usagePage() {
  const heading = node("div", null, "usage-list-heading");
  const caption = node("div", null, "usage-list-title");
  caption.append(node("h2", "操作明细"));
  const topControls = node("div", null, "usage-list-controls");
  heading.append(caption, topControls);
  const through = data.activity.latest;
  const details = paginatedList("usageDetails", "操作明细", 50, async (page, size) => {
    if (noUsageSelection(timelineFilters)) {
      void controls.loadOptions(null);
      return localListPage([], page, size);
    }
    const query = usageFilterQuery(timelineFilters);
    query.set("match", "exact");
    query.set("through", through);
    const result = await remoteListPage("usage-timeline", query, page, size, unreadOnly.has("usage"));
    if (controls.element.isConnected) void controls.loadOptions(result.revision ?? null, result.as_of);
    return result;
  }, usageRows, [...pageSizes, 500], topControls, rememberDisplayedUsage);
  const controls = usageFilterPanel("usage", timelineFilters, ["days", "project", "module", "operation", "outcome"],
    extraTimelineKeys, { days: usagePeriods }, () => details.paint({ reset: true }));
  paintUnreadList = details.paint;
  paintLists = () => { void controls.loadOptions(); details.paint(); };
  const records = panel(null, heading, details.element);
  return [controls.element, records];
}

function pageHeading() {
  byId("page-title").textContent = titles[view];
  for (const item of byId("nav").querySelectorAll("button")) {
    if (item.dataset.view === view) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
}

function diskSize(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return "未知";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let size = bytes;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit++;
  }
  return `${size.toLocaleString("zh-CN", { maximumFractionDigits: 2 })} ${units[unit]}`;
}

function diskUsage(stats) {
  const backupCount = Number.isInteger(stats.backup_count) ? `自动备份 ${stats.backup_count} 份` : "自动备份份数未知";
  return fields([
    ["磁盘可用空间", `${diskSize(stats.volume_free_bytes)} / 共 ${diskSize(stats.volume_total_bytes)}`],
    ["数据库", diskSize(stats.database_bytes)],
    ["数据库辅助文件", diskSize(stats.wal_bytes)],
    ["备份及临时文件", `${diskSize(stats.backup_bytes)}（${backupCount}）`],
    ["服务日志（macOS 后台服务）", diskSize(stats.log_bytes)],
    ["日常清理预计可释放", diskSize(stats.routine_reclaimable_bytes)],
  ]);
}

function renderDisk() {
  pageHeading();
  byId("updated").textContent = disk.updated ? `最近刷新 ${stamp(disk.updated)}` : "";
  const refreshButton = button("刷新", () => refresh(true));
  const busy = refreshing || disk.previewing || disk.running;
  refreshButton.disabled = Boolean(busy);
  byId("page-actions").replaceChildren(refreshButton);
  showError(byId("page-error"), disk.error);
  const content = byId("content");
  content.replaceChildren();
  if (disk.receipt) {
    const result = disk.receipt;
    const details = fields([
      ["服务文件实际释放空间", diskSize(result.reclaimed_bytes)],
      ["清理前磁盘可用", diskSize(result.before.volume_free_bytes)],
      ["清理后磁盘可用", diskSize(result.after.volume_free_bytes)],
    ]);
    const receipt = panel(`${diskScopes[disk.lastScope].name}${result.complete ? "已完成" : "部分完成"}`, details);
    receipt.setAttribute("role", "status");
    if (result.notes?.length) {
      const notes = node("ul");
      for (const note of result.notes) notes.append(node("li", note));
      receipt.append(notes);
    }
    content.append(receipt);
  }
  if (!disk.stats) {
    if (refreshing) content.append(node("p", "正在读取磁盘占用…", "empty"));
    return;
  }
  content.append(panel("磁盘占用", diskUsage(disk.stats)));
  const choices = node("div", null, "disk-choices");
  for (const [scope, option] of Object.entries(diskScopes)) {
    const preview = button("预览" + option.name, () => previewDisk(scope), scope === "all" ? "danger" : "secondary");
    preview.disabled = Boolean(busy);
    choices.append(panel(option.name, node("p", option.description), preview));
  }
  if (disk.running || disk.previewing) {
    const status = node("p", disk.running ? "正在清理，请稍候…" : "正在核对清理范围…");
    status.setAttribute("role", "status");
    content.append(status);
  }
  content.append(choices);
}

async function loadDisk(run) {
  if (disk.running) {
    refreshing = false;
    renderDisk();
    return;
  }
  disk.error = "";
  refreshing = true;
  renderDisk();
  try {
    const stats = await request(diskCleanupPath);
    if (run !== loadCounter) return;
    disk.stats = stats;
    disk.updated = Date.now() / 1000;
  } catch (error) {
    if (run === loadCounter) disk.error = error.message;
  } finally {
    if (run === loadCounter) {
      refreshing = false;
      renderDisk();
    }
  }
}

async function previewDisk(scope) {
  if (view !== "disk" || refreshing || disk.previewing || disk.running) return;
  const run = loadCounter;
  disk.previewing = true;
  disk.error = "";
  renderDisk();
  try {
    const preview = await request(diskCleanupPath + "/preview", { scope });
    if (run !== loadCounter) return;
    if (preview.scope !== scope || !preview.token) throw new Error("未取得所选范围的清理预览，请重新预览。");
    disk.stats = preview;
    disk.updated = Date.now() / 1000;
    confirmDisk(preview, run);
  } catch (error) {
    if (run === loadCounter) disk.error = error.message;
  } finally {
    if (run === loadCounter) {
      disk.previewing = false;
      renderDisk();
    }
  }
}

function confirmDisk(preview, run) {
  const { scope, token } = preview;
  const option = diskScopes[scope];
  const parts = [node("p", option.description), diskUsage(preview)];
  let input;
  if (scope === "all") {
    const label = node("label", `请输入“${diskConfirmation}”以确认永久删除`);
    input = node("input");
    input.autocomplete = "off";
    input.spellcheck = false;
    label.append(input);
    parts.push(label);
  }
  const submit = button(scope === "all" ? "确认永久删除" : "确认日常清理", async () => {
    const confirmation = input?.value || "";
    if (run !== loadCounter || disk.running || (scope === "all" && confirmation !== diskConfirmation)) return;
    const owner = disk;
    disk.running = true;
    disk.receipt = null;
    byId("details").close();
    renderDisk();
    try {
      const result = await request(diskCleanupPath, { scope, token, confirmation });
      if (disk !== owner) return;
      disk.receipt = result;
      disk.lastScope = scope;
      disk.stats = result.after;
      disk.updated = Date.now() / 1000;
    } catch (error) {
      if (disk === owner) disk.error = `${error.message}。请刷新磁盘占用，重新预览后再操作。`;
    } finally {
      owner.running = false;
      if (view === "disk" && disk === owner) renderDisk();
    }
  }, scope === "all" ? "danger" : "primary");
  if (input) {
    submit.disabled = true;
    input.addEventListener("input", () => { submit.disabled = input.value !== diskConfirmation; });
  }
  const actions = node("div", null, "actions disk-confirm");
  actions.append(button("取消", closeDialog), submit);
  openDialog(option.name + "预览", [...parts, actions]);
}

/** 根据当前栏目更新标题、侧栏、操作按钮和内容。 */
function render() {
  if (!session || !data || view === "disk") return;
  byId("updated").textContent = `最近刷新 ${stamp(data.server_time)}`;
  pageHeading();
  const actions = byId("page-actions");
  actions.replaceChildren(button("刷新", () => refresh(true)));
  if (unreadSections.includes(view)) {
    const section = view;
    const markAll = button("全部已读", () => markSectionRead(section));
    markAll.id = "mark-all-read";
    markAll.title = "标记本栏全部未读上报，包括筛选隐藏的条目";
    markAll.disabled = !unreadRows[section]?.size;
    actions.append(markAll);
  }
  if (view === "projects") actions.append(button("添加项目", registerProject, "primary"));
  const pages = { overview, issues: issuesPage, projects: projectsPage, analysis: analysisPage, usage: usagePage };
  paintUnreadList = null;
  unreadListNeedsPaint = false;
  const content = pages[view]();
  byId("content").replaceChildren(...(Array.isArray(content) ? content : [content]));
  paintLists();
}

/** 定时轮询只同步上报。主动刷新或重新进入使用记录时，才确认此前展示过的行。 */
async function refresh(refreshPage = false) {
  if (!session || (!refreshPage && refreshing)) return;
  if (view === "disk" && !refreshPage) return;
  const run = ++loadCounter;
  if (view === "disk") return loadDisk(run);
  const displayed = refreshPage && view === "usage" ? [...displayedUsageCalls.values()] : [];
  refreshing = true;
  try {
    const renderPage = refreshPage || !paintLists;
    const query = dashboardQuery();
    if (renderPage) query.set("view", view);
    const latest = await request(`/api/maintainer/${renderPage ? "page" : "changes"}?${query}`);
    if (run !== loadCounter) return;
    const oldActivity = data?.activity;
    const changed = latest.activity.sections;
    // 同一份快照只替换实际返回的栏目；保留其它栏的未读明细和项目变化红点。
    latest.activity.sections = { ...oldActivity?.sections, ...changed };
    if (!changed.projects) latest.activity.project_changes = oldActivity?.project_changes || {};
    data = renderPage ? latest : { ...data, ...latest };
    // 请求成功后只确认发起主动刷新时已经展示的行。
    if (displayed.length) markUsageCallsRead(displayed);
    if (renderPage || Object.keys(changed).length || latest.activity.latest !== oldActivity?.latest) {
      updateUnread({ sidebarOnly: !renderPage });
    }
    if (renderPage) {
      showError(byId("page-error"), "");
      render();
    }
    void refreshProjectDetail();
  } catch (error) {
    if (refreshPage && session && run === loadCounter) showError(byId("page-error"), error.message);
  } finally {
    if (run === loadCounter) refreshing = false;
  }
}

/** 打开共用弹窗，按当前内容设置遮罩关闭和草稿检查。 */
function openDialog(title, children, { closeOnBackdrop = false, hasEdits = null } = {}) {
  projectLive = null;
  dialogHasEdits = hasEdits;
  const dialog = byId("details");
  dialog.toggleAttribute("data-close-on-backdrop", closeOnBackdrop);
  byId("detail-title").textContent = title;
  byId("detail-body").replaceChildren(...children);
  if (!dialog.open) dialog.showModal();
}

function reportedVersion(value, missing = "待上报") {
  return value && value !== "unknown" ? value : missing;
}

function closeDialog() {
  if (dialogHasEdits?.() && !window.confirm("有未保存的修改。确定放弃修改并关闭吗？")) return;
  byId("details").close();
}

/** 先确认，再删除服务端记录。失败时保留详情和错误提示。 */
function deleteAction(path, message) {
  const footer = node("div", null, "dialog-delete");
  const error = node("p", "", "error");
  error.hidden = true;
  error.setAttribute("role", "alert");
  const remove = button("删除", async () => {
    if (!window.confirm(message)) return;
    remove.disabled = true;
    showError(error, "");
    try {
      await request(path, undefined, "DELETE");
      if (footer.isConnected && byId("details").open) byId("details").close();
      await refresh(true);
    } catch (failure) {
      showError(error, failure.message);
      remove.disabled = false;
    }
  }, "danger");
  footer.append(remove, error);
  return footer;
}

/** 原生 dialog 会把遮罩点击交给自身，按弹窗边界识别外部空位。 */
function isDialogBackdrop(event) {
  const dialog = event.currentTarget;
  if (event.target !== dialog || !dialog.hasAttribute("data-close-on-backdrop")) return false;
  const bounds = dialog.getBoundingClientRect();
  return event.clientX < bounds.left || event.clientX >= bounds.right ||
    event.clientY < bounds.top || event.clientY >= bounds.bottom;
}

function fields(entries, changes) {
  const list = node("dl");
  for (const [name, value, key] of entries) {
    const term = node("dt", name);
    if (key) {
      term.dataset.projectChange = key;
      markProjectChange(term, changes?.has(key));
    }
    const detail = node("dd");
    detail.append(value || "—");
    list.append(term, detail);
  }
  return list;
}

function textField(label, name, value = "", limit = 100) {
  const box = node("label", label);
  const input = node("input");
  Object.assign(input, { name, value, maxLength: limit });
  box.append(input);
  return [box, input];
}

function tokenDialog(id, token) {
  const [field, input] = textField("项目上报凭据", "token", token);
  input.readOnly = true;
  input.className = "token";
  input.addEventListener("focus", () => input.select());
  openDialog(`接入 ${id}`, [node("p", "请将此凭据保存在维护端的项目部署配置中。凭据只在生成时显示。"), field]);
  input.focus();
}

function registerProject() {
  const group = node("form", null, "form-grid");
  const [idField, id] = textField("项目标识", "id", "", 96);
  id.pattern = "[A-Za-z0-9][A-Za-z0-9_.\\-]{0,95}";
  id.required = true;
  const [nameField, name] = textField("项目名称", "name");
  name.required = true;
  const [teamField] = textField("项目组", "team");
  const error = node("p", "", "error");
  error.setAttribute("role", "alert");
  error.hidden = true;
  const save = node("button", "创建项目和凭据", "primary");
  group.append(idField, nameField, teamField, error, save);
  group.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    try {
      const result = await request("/api/maintainer/projects", Object.fromEntries(new FormData(group)));
      tokenDialog(result.id, result.token);
      refresh(true);
    } catch (failure) {
      showError(error, failure.message);
    } finally {
      save.disabled = false;
    }
  });
  openDialog("添加项目", [group]);
}

function editTeam(project, returnToProject) {
  const form = node("form", null, "form-grid");
  const [teamField, team] = textField("团队", "team", project.team);
  const save = node("button", "保存", "primary");
  const error = node("p", "", "error");
  error.setAttribute("role", "alert");
  error.hidden = true;
  function finish() {
    if (returnToProject) openProject(project.id);
    else byId("details").close();
  }
  const actions = node("div", null, "actions");
  actions.append(save, button("取消", finish));
  form.append(teamField, error, actions);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    try {
      await request(`/api/maintainer/projects/${encodeURIComponent(project.id)}/team`, {
        team: team.value, previous_team: project.team,
      });
      if (form.isConnected && byId("details").open) finish();
      refresh(true);
    } catch (failure) {
      showError(error, failure.message);
    } finally {
      save.disabled = false;
    }
  });
  openDialog(`修改团队 · ${project.name}`, [form]);
  team.focus();
  team.select();
}

/** 按包名汇总已上报的平台，标记缺少上报或未配置的状态。 */
function gamePackageNames(identifiers) {
  if (!identifiers) return "本次未采集";
  const platforms = new Map();
  for (const [platform, identifier] of Object.entries(identifiers)) {
    if (!platforms.has(identifier)) platforms.set(identifier, []);
    platforms.get(identifier).push(platform);
  }
  return [...platforms].map(([identifier, targets]) => `${identifier}（${targets.join(" / ")}）`).join("、") ||
    statusPill("未配置", false);
}

/** 显示该份快照上报的钩子状态和实测数量。 */
function hookStatus(snapshot) {
  const status = hookStatuses[snapshot.codex_hooks];
  if (!status) return statusPill("待上报", false);
  const [text, tone, title] = status;
  const counts = snapshot.codex_hook_counts;
  const value = pill(counts ? `${text}（${counts.added}/${counts.expected}）` : text, tone);
  value.title = counts ? title : `${title} 这份快照未记录钩子数量。`;
  return value;
}

/** 将同一次采样的文件、最近准备和逐项校验结果分开显示，相同故障合并列出受影响事件。 */
function hookEvidence(snapshot) {
  const evidence = snapshot.data.codex_hook_evidence;
  if (!evidence?.config) return null;
  const facts = node("details", null, "hook-evidence");
  facts.append(node("summary", "查看配置和准备记录"));
  if (evidence.config) facts.append(node("div", hookConfigFacts[evidence.config]));
  if (evidence.prepare) facts.append(node("div", `最近一次准备检查　${hookPreparationFacts[evidence.prepare]}`));
  const failures = new Map();
  for (const [key, label] of Object.entries(hookEventLabels)) {
    const code = evidence[key];
    if (!code || code === "verified") continue;
    if (!failures.has(code)) failures.set(code, []);
    failures.get(code).push(label);
  }
  facts.open = failures.size > 0 || evidence.config !== "ready";
  for (const [code, labels] of failures) {
    facts.append(node("div", `${labels.join("、")} · ${hookEventFacts[code]}。`));
  }
  return facts;
}

/** 按该份快照记录的 Unity 兼容版本分组。 */
function renderPackageGroups(element, packages) {
  const groups = {
    different: { label: "非最新版本", rows: [] },
    latest: { label: "最新版本", rows: [] },
    builtin: { label: "随 Unity 版本", rows: [] },
    other: { label: "其他版本", rows: [] },
  };
  const ordered = [...packages].sort((a, b) =>
    Number(b.id.startsWith("com.solotopia.")) - Number(a.id.startsWith("com.solotopia.")) || a.id.localeCompare(b.id));
  for (const item of ordered) {
    const followsUnity = item.source === "builtin";
    const latest = followsUnity ? null : item.latest_compatible;
    const canCompare = latest && item.version && item.version !== "unknown";
    let current = node("span", item.version);
    let group = followsUnity ? groups.builtin : groups.other;
    if (canCompare) {
      const isLatest = item.version === latest;
      group = isLatest ? groups.latest : groups.different;
      const status = isLatest ? "采集时 Unity 提供的最新兼容版本" : "与采集时 Unity 提供的最新兼容版本不同";
      current = pill(item.version, isLatest ? "success" : "warning");
      current.title = status;
      current.setAttribute("aria-label", `${item.version}，${status}`);
    }
    group.rows.push([node("code", item.id), current, latest || (followsUnity ? "随 Unity" : "本次未采集")]);
  }
  for (const { label, rows } of Object.values(groups)) {
    const section = node("details");
    const list = table(["已发现包", "采集版本", "采集时最新兼容版本"], rows);
    list.classList.add("package-list");
    section.append(node("summary", `${label}（${rows.length}）`), list);
    element.append(section);
  }
}

const implementationStages = {
  "config-export": "Config 导出", "config-load": "Editor 读取 Config",
  "pipify-batch": "Pipify Batch", "plugpals-query": "PlugPals 仓库查询",
  "bundle-build": "Bundle 构建", "player-build": "目标平台构建", "editor-module": "Play 模块调用",
};
const moduleAliases = new Map([["persist", "persistence"], ["vibrate", "vibration"]]);
const implementationModules = {
  config: "Config", pipify: "Pipify", upm: "PlugPals", procedure: "流程", asset: "资源",
  table: "表", localization: "本地化", ui: "UI", network: "网络", sdk: "SDK",
  persistence: "存档", event: "事件", sound: "声音", vibration: "振动",
};
const buildKinds = { player: "Player", project: "平台工程" };
const workflowStages = {
  started: "任务开始", entry: "使用入口", lookup: "查阅资料", check: "执行检查",
  plan: "计划", execute: "执行", verify: "验证", wait: "等待回执", finished: "本轮结束",
  interrupted: "中断", startup: "Editor 启动", upgrade: "Framework 升级",
  queue: "队列恢复", sign: "打包签名", registry: "仓库发布", github: "GitHub 同步",
};
const workflowOperations = {
  "nova-task": "Nova 任务", "project-rules": "工程协作规则", "nova-project-action": "Nova Action 发现",
  "nova-constraints": "Nova 开发约束", "nova-docs": "Nova 文档", "nova-minds": "Nova 知识库",
  "editor-ready": "Editor 就绪", "editor-compilation": "Editor 编译",
  "framework-loaded": "Framework 已载入", "framework-compilation": "Framework 编译",
  "reports-resumed": "待发上报恢复", "public-sync": "公开仓同步",
};
const workflowReasons = {
  "mcp-tool-error": "Codex 宿主返回 MCP 工具调用失败，尚未确认网关或 Editor 的执行结果",
  "prompt-matched": "已收到请求并匹配入口",
  "prompt-unmatched": "已收到请求，未匹配入口",
  "prompt-not-observed": "已收到其他回执，缺少原始请求记录",
  "hook-identity-missing": "宿主回调缺少可关联的轮次标识",
  "execution-receipt-missing": "该操作缺少执行回执",
  "business-execution-unverified": "业务接线效果需核实",
  "entry-observed": "已读取操作入口",
  "execution-observed": "已取得各项操作的执行回执",
  "not-assessed": "本轮未识别出可核对的操作",
  "pending-evidence": "证据待核对",
  confirmed: "已登记问题",
  "alternate-after-entry": "读取入口后执行了其他命令",
  "entry-after-alternate": "执行其他命令后补读入口",
  "action-after-alternate": "执行其他命令后补做对应操作",
};
const preciseDate = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "medium" });

function preciseStamp(value) {
  return value ? preciseDate.format(value * 1000) : "—";
}

function workflowCount(counts, key) {
  const count = counts?.[key];
  return Number.isSafeInteger(count) && count >= 0 ? String(count) : "未提供";
}

const workflowGaps = {
  unmatched: "未匹配入口", missing_terminal: "未见收尾", missing_execution_receipt: "收尾时缺执行回执",
};

/** 显示最后一次环境采样，并保留过期、未采集和成员停用的区别。 */
function workflowWorkspace(row, since) {
  const snapshot = row.snapshot;
  const sample = snapshot?.observed_at;
  const status = node("div");
  const old = sample && sample < since;
  if (snapshot) {
    status.append(node("div", `授权 · ${reviewLabels[snapshot.review] || "未采集"}`),
      node("div", `脚本 · ${scriptLabels[snapshot.script] || "未采集"}`));
  } else status.append("尚无环境快照");
  const hints = [];
  if (!sample || old) hints.push("在此工作区打开 Unity 工程，再查看新环境快照。");
  if (snapshot && snapshot.script !== "current") hints.push("在 Unity Console 核对反馈脚本准备结果。");
  if (snapshot && (snapshot.review !== "ready" || snapshot.script === "outdated")) {
    hints.push("成员可在当前工程的 Codex 设置 → Hooks 或 CLI 的 /hooks 核对授权和停用项。");
  }
  if (row.last_identity_gap_at) hints.push(`最近有宿主回调缺少轮次标识（${preciseStamp(row.last_identity_gap_at)}），请核对该工作区的 Codex 和反馈脚本版本。`);
  if (hints.length) status.append(node("p", hints.join(""), "muted"));
  const limited = row.last_limited_snapshot;
  if (limited && (limited.observed_at !== sample || limited.review !== snapshot?.review || limited.script !== snapshot?.script)) {
    const reasons = [];
    if (["disabled", "unapproved", "mixed"].includes(limited.review)) reasons.push(reviewLabels[limited.review]);
    if (["missing", "outdated"].includes(limited.script)) reasons.push(scriptLabels[limited.script]);
    if (reasons.length) status.append(node("p", `统计期内最近一次反馈受限采样 · ${preciseStamp(limited.observed_at)} · ${reasons.join("，")}。`, "muted"));
  }
  const workspace = node("code", row.workspace);
  return [workspace, workflowCount(row.counts, "prompts"),
    sample ? preciseStamp(sample) + (old ? "（早于统计期）" : "") : "未知", status];
}

function workflowCoverage(project, coverage) {
  const section = panel("最近 30 天的任务可见范围");
  if (!coverage?.counts) {
    section.append(node("p", "当前服务未提供任务可见范围。请核对维护服务版本，已有阶段记录可在下方查阅。", "muted"));
    return section;
  }
  section.append(node("p", `${preciseStamp(coverage.since)} 至 ${preciseStamp(coverage.through)}。按任务去重，只计已收到的回执。未上报的工作区和请求数量未知。`, "muted"));
  const metrics = node("dl", null, "workflow-counts");
  for (const [key, label] of [["prompts", "实收请求"], ...Object.entries(workflowGaps)]) {
    const group = node("div");
    const value = node("dd", workflowCount(coverage.counts, key));
    if (Object.hasOwn(workflowGaps, key) && Number(value.textContent) > 0) {
      const link = button(value.textContent, () => openWorkflowGaps(project, key, coverage.through), "link");
      link.setAttribute("aria-label", `查看${label}的 ${value.textContent} 个任务`);
      value.replaceChildren(link);
    }
    group.append(node("dt", label), value);
    metrics.append(group);
  }
  section.append(metrics, node("p", "未见收尾的请求可能仍在进行。收尾时缺执行回执按当时的核对结果统计，后续补到的执行回执可在任务明细中查看。", "muted"));
  const details = node("details");
  const counts = [
    ["有执行回执（含失败）", "with_execution"], ["只见入口，未见执行", "entry_only"],
    ["收尾证据待核对", "pending_evidence"], ["已中断", "interrupted"], ["收尾未评估", "not_assessed"],
    ["缺少原始请求记录", "missing_prompt"], ["仅见旧版开始记录的任务", "legacy_starts"],
    ["有收尾，未见开始", "terminal_without_start"],
  ];
  details.append(node("summary", "查看阶段统计和缺少请求依据的记录"),
    fields(counts.map(([label, key]) => [label, workflowCount(coverage.counts, key)])),
    node("p", "同一任务可出现在多项统计中。缺少原始请求、仅见旧版开始、有收尾未见开始的记录单独列示。", "muted"));
  section.append(details, node("h3", "已知工作区的最近快照"));
  if (coverage.last_identity_gap_at) section.append(node("p", `最近一次无法关联任务的宿主回调发生在 ${preciseStamp(coverage.last_identity_gap_at)}，已从任务计数中排除。`, "muted"));
  if (coverage.workspaces?.length) {
    section.append(table(["工作区", "实收请求", "采样时间", "采样时的反馈状态"],
      coverage.workspaces.map((row) => workflowWorkspace(row, coverage.since))));
  } else section.append(node("p", Array.isArray(coverage.workspaces) ? "尚无已知工作区。" : "当前服务未提供工作区明细。", "empty"));
  return section;
}

/** 缺口列表按工作区和任务去重。查看明细后沿用同一筛选和页码。 */
function openWorkflowGaps(project, gap, asOf, restorePage = false) {
  const title = workflowGaps[gap];
  const operationLabel = gap === "missing_execution_receipt" ? "收尾时缺少回执的操作" : "请求时识别的入口";
  const list = paginatedList(`workflowGaps:${project.id}:${gap}`, title, 10, async (page, size) => {
    const query = new URLSearchParams({ gap, page, page_size: size });
    if (asOf) query.set("as_of", asOf);
    const result = await request(`/api/maintainer/projects/${encodeURIComponent(project.id)}/workflow?${query}`);
    if (!Array.isArray(result.gaps)) throw new Error("当前服务未提供缺口任务明细，请核对维护服务版本。");
    return { items: result.gaps, ...result.pagination };
  }, (items) => table(["请求时间", "工作区", operationLabel, "任务编号"], items.map((row) => {
    const operation = workflowOperations[row.operation] || row.description?.match(/「([^」]+)」/)?.[1] || row.operation;
    const id = button(row.trace.slice(0, 8), () => openWorkflow(project, { trace: row.trace, workspace: row.workspace, gap, asOf }), "link");
    id.title = row.trace;
    return [preciseStamp(row.observed_at), node("code", row.workspace), gap === "unmatched" ? "未匹配入口" : operation, id];
  })));
  const controls = node("div", null, "toolbar");
  controls.append(button("查看全部记录", () => openWorkflow(project)));
  openDialog(`${title} · ${project.name}`, [controls, list.element], { closeOnBackdrop: true });
  list.paint({ reset: !restorePage });
}

function workflowRows(project, items, gap, asOf) {
  return table(["发生时间", "工作区", "来源", "阶段", "记录", "状态", "编号"], items.map((row) => {
    const item = row.data;
    const outcome = node("span", outcomeNames[item.outcome] || item.outcome);
    if (item.reason) {
      const reason = Object.hasOwn(workflowReasons, item.reason) ? workflowReasons[item.reason] : item.reason;
      outcome.append(` · ${reason}`);
    }
    if (item.stage === "queue") outcome.append(` · 待发 ${item.pending} · 重试 ${item.retries}`);
    const scope = node("div");
    const identityGap = item.stage === "check" && item.reason === "hook-identity-missing";
    for (const [id, label] of identityGap ? [] : [[item.trace, "任务"], [item.receipt, "操作"]]) {
      if (!id || (label === "操作" && id === item.trace)) continue;
      const entry = button(`${label} ${id.slice(0, 8)}`, () => openWorkflow(project, { trace: id, workspace: row.workspace, gap, asOf }), "link");
      entry.title = id;
      scope.append(entry, " ");
    }
    if (identityGap) scope.append("工作区诊断");
    const operation = workflowOperations[item.operation] || item.operation;
    const versions = [item.previous_version, item.target_version].filter(Boolean);
    const source = item.stage === "queue" ? "本地队列" : usageSources[item.source] || "发布工具";
    const legacyStart = item.source === "codex" && item.stage === "started" && !item.reason;
    const stage = legacyStart ? "旧版开始记录" : workflowStages[item.stage] || item.stage;
    return [preciseStamp(row.observed_at), row.workspace.slice(0, 8), source, stage,
      [identityGap ? "工作区反馈" : operation, versions.join(" → ")].filter(Boolean).join(" · "), outcome, scope];
  }));
}

function openWorkflow(project, { trace = "", workspace = "", gap = "", asOf = null } = {}) {
  const overview = node("div");
  const list = paginatedList("projectWorkflow", "协作记录", 10, async (page, size) => {
    const query = new URLSearchParams({ trace, page, page_size: size });
    if (workspace) query.set("workspace", workspace);
    if (asOf) query.set("as_of", asOf);
    const result = await request(`/api/maintainer/projects/${encodeURIComponent(project.id)}/workflow?${query}`);
    if (workspace && result.workflow.some((row) => row.workspace !== workspace)) {
      throw new Error("当前服务返回了其他工作区的记录，请核对维护服务版本后再查看本轮明细。");
    }
    return { items: { ...result, requestedPage: page }, ...result.pagination };
  }, (result) => {
    if (!trace && result.requestedPage === 1) overview.replaceChildren(workflowCoverage(project, result.coverage));
    return workflowRows(project, result.workflow, gap, asOf);
  });
  const controls = node("div", null, "toolbar");
  controls.append(button("返回项目", () => openProject(project.id)));
  if (gap) controls.append(button(`返回${workflowGaps[gap]}任务`, () => openWorkflowGaps(project, gap, asOf, true)));
  if (trace) controls.append(button("查看全部记录", () => openWorkflow(project)));
  const intro = trace ? node("p", `仅显示与所选编号关联的阶段记录。${workspace ? `工作区 ${workspace}` : ""}`, "muted") : overview;
  openDialog(`协作记录 · ${project.name}${trace ? ` · ${trace.slice(0, 8)}` : ""}`, [controls, intro, list.element],
    { closeOnBackdrop: true });
  list.paint({ reset: true });
}

// 环境快照用短名展示已启用的 SDK 和 Kit。
const enabledModuleNames = new Map([
  ["NovaFramework.SDK.AdPlugin.Runtime.AdPluginConfig", "Ad"],
  ["NovaFramework.SDK.AIHelp.Runtime.AIHelpPluginConfig", "AIHelp"],
  ["NovaFramework.SDK.AppleSignIn.AppleSignInPluginConfig", "AppleSignIn"],
  ["NovaFramework.SDK.AppsFlyerPlugin.Runtime.AppsFlyerPluginConfig", "AppsFlyer"],
  ["NovaFramework.SDK.StarlusDataMaster.ABTest.Runtime.DataMasterPluginConfig", "DataMaster"],
  ["NovaFramework.SDK.Facebook.FacebookPluginConfig", "Facebook"],
  ["NovaFramework.SDK.FirebasePlugin.Runtime.FirebasePluginConfig", "Firebase"],
  ["NovaFramework.SDK.GoogleSignIn.GoogleSignInPluginConfig", "GoogleSignIn"],
  ["NovaFramework.SDK.IAP.Runtime.IAPPluginConfig", "IAP"],
  ["NovaFramework.SDK.TGAPlugin.Runtime.TGAPluginConfig", "TGA"],
  ["NovaFramework.SDK.WeChatMiniGame.Runtime.WeChatMiniGamePluginConfig", "WeChatMiniGame"],
  ["NovaFramework.Kit.Network.GameLogin.Runtime.LoginKitConfig", "GameLogin"],
  ["NovaFramework.Kit.Network.GameSave.Runtime.SaveKitConfig", "GameSave"],
  ["NovaFramework.Kit.Network.GameBind.Runtime.BindKitConfig", "GameBind"],
]);

/** 在快照中按上报顺序列出 SDK 和 Kit，旧类型或自定义类型取其简短类名。 */
function enabledModuleList(types = []) {
  if (!types.length) return "无";
  const list = node("ul", null, "enabled-modules");
  for (const type of new Set(types)) {
    const className = type.split(".").filter(Boolean).at(-1);
    const name = enabledModuleNames.get(type) || className.replace(/(?:PluginConfig|KitConfig|Config)$/, "") || className;
    list.append(node("li", name));
  }
  return list;
}

/** 显示实际执行结果及其版本和工作区。 */
function implementationResult(fact) {
  const item = fact.data;
  const label = outcomeNames[item.outcome] || item.outcome;
  const status = statusPill(label, completedOutcomes.has(item.outcome));
  status.title = `Framework ${item.framework} · Unity ${item.unity} · 本地工程 ${fact.workspace.slice(0, 8)}`;
  return status;
}

function implementationVerification(success) {
  const status = statusPill(success ? "已验证" : "待验证", Boolean(success));
  if (success) {
    const { stage, framework, unity } = success.data;
    status.title = `${implementationStages[stage]} · ${stamp(success.observed_at)} · Framework ${framework} · Unity ${unity} · 本地工程 ${success.workspace.slice(0, 8)}`;
    status.setAttribute("aria-label", `已验证 · ${status.title}`);
  }
  return status;
}

function sameVerificationScope(first, second) {
  return first.workspace === second.workspace && first.data.framework === second.data.framework && first.data.unity === second.data.unity;
}

function timedImplementationResult(row, label = "") {
  const value = node("span", label ? `${label} · ` : null);
  value.append(implementationResult(row), ` · ${stamp(row.observed_at)}`);
  return value;
}

function implementationLabel({ data }) {
  const stage = implementationStages[data.stage];
  return data.step && data.stage === "pipify-batch" ? `${stage} · ${data.step}` : stage;
}

/** 按构建类型汇总最近结果，每个项目独立翻页。 */
function projectBuildPanel(projectId, outcomes, changes) {
  const builds = new Map();
  for (const row of outcomes) {
    const item = row.data;
    if (item.stage !== "player-build" || !["Android", "iOS", "WebGL"].includes(item.platform) || item.build_kind === "scripts") continue;
    const key = `${item.platform}:${item.build_kind}:${item.development}:${Boolean(item.batch_mode)}`;
    if (!builds.has(key)) builds.set(key, { latest: row, success: null });
    if (item.outcome === "success" && sameVerificationScope(row, builds.get(key).latest)) builds.get(key).success = row;
  }
  const title = "项目构建记录";
  if (!builds.size) return panel(title, node("p", "暂无 Android / iOS / WebGL 构建记录", "empty"));
  const items = [...builds];
  const list = paginatedList(`projectBuilds:${projectId}`, title, 10,
    (page, size) => localListPage(items, page, size),
    (rows) => table(["构建", "入口", "验证", "最近结果"], rows.map(([key, { latest, success }]) => {
      const { platform, build_kind, development, batch_mode } = latest.data;
      const result = projectChangeValue(timedImplementationResult(latest), changes.has(`build:${key}`));
      return [`${platform} ${buildKinds[build_kind]} · ${development ? "开发构建" : "普通构建"}`, batch_mode ? "批处理" : "Editor",
        implementationVerification(success), result];
    })));
  list.paint();
  const box = panel(title, list.element);
  markProjectChange(box.firstElementChild, items.some(([key]) => changes.has(`build:${key}`)));
  return box;
}

/** 从按采集时间倒序排列的环境快照中取最近一次 Unity CLI 状态。 */
function latestUnityCliStatus(snapshots = []) {
  const snapshot = snapshots.find(({ data }) => data.tools?.["unity-cli"]);
  if (!snapshot) return null;
  return { tool: snapshot.data.tools["unity-cli"], observedAt: snapshot.observed_at };
}

/** 连接上报已按观察时间倒序排列，项目详情只取最新一条。 */
function latestUnityMcpStatus(result) {
  const row = result.unity_mcp_connections?.[0];
  if (!row) return null;
  return {
    observedAt: row.observed_at,
    state: (data?.server_time || 0) - row.observed_at > 600 ? "stale" : row.data.state,
  };
}

/** 区分尚无工作区上报、未取得配置汇总和已取得的配置状态。 */
function toolConfigurationStatus(hasWorkspaceReport, configured) {
  if (!hasWorkspaceReport) return node("span", "暂无配置上报", "muted");
  if (configured === undefined) return node("span", "配置汇总待取得", "muted");
  return statusPill(configured ? "已配置" : "待检查", configured);
}

/** 普通模块按实际上报显示使用状态。 */
function moduleUseStatus(evidence, registeredAt) {
  if (evidence?.last_success) {
    const status = statusPill("有成功记录", true);
    status.title = `最近成功 · ${stamp(evidence.last_success)}`;
    return status;
  }
  if (registeredAt) return statusPill("已注册", true);
  return evidence?.last_use ? statusPill("待验证", false) : node("span", "暂无上报", "muted");
}

/** 按本次生成的最后一次验证归类，重复验证不会增加开发调用数。 */
function tracksVerificationStatus(groups) {
  const labels = { success: "已验证", partial: "验证部分完成", failed: "验证失败", blocked: "验证受阻",
    cancelled: "验证已取消", conflicting: "验证结果冲突", "not-observed": "缺少验证记录",
    "execute-failed": "生成失败", "execute-blocked": "生成受阻", "execute-cancelled": "生成已取消" };
  const box = node("span");
  for (const group of groups) {
    const badge = statusPill(`${labels[group.state]} · ${group.count} 次`, group.state === "success");
    badge.title = `近 30 天的 Tracks 汇总表生成 · 最近记录 ${preciseStamp(group.last_at)}`;
    box.append(badge, " ");
  }
  return box;
}

/** 显示各模块的状态和两类调用次数，最近时间在末列统一显示。 */
function moduleUsagePanel(usage, hasWorkspaceReport, configuredTools, outcomes, unityCli, unityMcp, tracksVerification, changes) {
  const modules = new Set([...Object.keys(implementationModules), ...usage.keys()]);
  if (unityCli) modules.add("unity-cli");
  if (unityMcp) modules.add("unity-mcp");
  const toolKeys = { config: "config", pipify: "pipify", upm: "plugpals" };
  const tableReadyAt = outcomes.find(({ data }) => data.stage === "table-ready")?.observed_at || 0;
  const rows = [...modules].map((id) => {
    const evidence = usage.get(id);
    const isUnityCli = id === "unity-cli";
    const isUnityMcp = id === "unity-mcp";
    const tool = toolKeys[id];
    const registeredAt = id === "table" ? tableReadyAt : 0;
    let configuration;
    if (tool) {
      configuration = toolConfigurationStatus(hasWorkspaceReport, configuredTools?.has(tool));
    } else if (id === "sdk" && !evidence?.last_success) {
      configuration = node("span", "暂无成功记录", "muted");
    } else if (id === "tracks" && tracksVerification.length) {
      configuration = tracksVerificationStatus(tracksVerification);
    } else if (isUnityCli) {
      configuration = unityCli ? snapshotToolStatus(unityCli.tool) : node("span", "暂无状态上报", "muted");
      if (unityCli) configuration.title = `环境快照 · ${stamp(unityCli.observedAt)}`;
    } else if (isUnityMcp) {
      if (unityMcp) {
        const { state, observedAt } = unityMcp;
        configuration = statusPill(unityMcpStates[state], state === "connected" || state === "listening");
        configuration.title = `最近连接上报 · ${stamp(observedAt)}`;
      } else {
        configuration = node("span", "暂无状态上报", "muted");
      }
      configuration = projectChangeValue(configuration, changes.has("unity-mcp"));
    } else {
      configuration = moduleUseStatus(evidence, registeredAt);
    }

    const latest = Math.max(evidence?.last_use || 0, registeredAt,
      id === "tracks" ? tracksVerification[0]?.last_at || 0 : 0,
      isUnityCli ? unityCli?.observedAt || 0 : 0, isUnityMcp ? unityMcp?.observedAt || 0 : 0);
    return [implementationModules[id] || usageModuleName(id), configuration,
      evidence?.development_calls || 0, evidence?.play_calls || 0, stamp(latest)];
  });
  const summary = table(["模块", "状态", "开发调用次数", "Play 调用次数", "最近记录"], rows);
  const headers = summary.querySelectorAll("th");
  headers[2].title = "Skill 调用、开发工具执行、导出和命令调用的总次数。";
  headers[3].title = "Unity Editor Play 中成功调用模块入口的次数。旧版按场次上报的记录不计入。";
  summary.classList.add("module-usage");
  return panel("模块接入与使用", node("p", "次数按项目统计近 30 天。", "muted"), summary);
}

/** 汇总项目的工具验证、模块使用和构建记录。 */
function implementationPanel(result, changes) {
  const workspaceFacts = (result.implementation || []).filter((row) => row.data.stage === "workspace");
  const workspaces = workspaceFacts.map((row) => row.data);
  const outcomes = result.implementation_outcomes || [];
  const issue = result.upgrade_issues?.[0];
  const usage = new Map((result.project_module_evidence || []).map((row) => [row.module, row]));
  const unityCli = latestUnityCliStatus(result.snapshots);
  const unityMcp = latestUnityMcpStatus(result);
  const hasWorkspaceReport = workspaces.length > 0;
  if (!hasWorkspaceReport && !outcomes.length && !usage.size && !issue && !unityCli && !unityMcp && !result.snapshots?.length) {
    return panel("工程实施", node("p", "等待项目首次上报实施记录。", "empty"));
  }
  const configuredTools = Array.isArray(result.configured_tools) ? new Set(result.configured_tools) : null;
  const scopeName = (item) => [item.platform, item.channel, item.mode].filter(Boolean).join(" · ") || "工程级";
  const latestAt = Math.max(result.archived_play_at || 0, ...[...workspaceFacts, ...outcomes].map((item) => item.observed_at),
    issue?.observed_at || 0);
  const box = panel("工程实施",
    fields([["最近上报坐标", workspaces.length ? scopeName(workspaces[0]) : "待上报", "coordinate"],
      ["最近实施记录", stamp(latestAt)],
      ["最近编译或导入异常", issue ? button(`#${issue.issue_id} · ${stamp(issue.observed_at)}`,
        () => openIssue(issue.issue_id), "link") : "暂无记录"]], changes),
    table(["工具", "配置", "验证", "最近结果"], [["config", "Config", ["config-load", "config-export"]],
      ["pipify", "Pipify", ["pipify-batch"]], ["plugpals", "PlugPals", ["plugpals-query"]]].map(([id, label, stages]) => {
      const recent = outcomes.find((row) => stages.includes(row.data.stage));
      const success = recent && outcomes.find((row) => stages.includes(row.data.stage) &&
        row.data.outcome === "success" && sameVerificationScope(row, recent));
      const configured = configuredTools?.has(id);
      const configuration = projectChangeValue(toolConfigurationStatus(hasWorkspaceReport, configured), changes.has(id));
      return [label, configuration, implementationVerification(success),
        recent ? timedImplementationResult(recent, implementationLabel(recent)) : "暂无记录"];
    })),
    moduleUsagePanel(usage, hasWorkspaceReport, configuredTools, outcomes, unityCli, unityMcp, result.tracks_verification || [], changes),
    projectBuildPanel(result.project.id, outcomes, changes));
  markProjectChange(box.firstElementChild, changes.size > 0);
  return box;
}

/** 提取会影响工程实施面板的上报，工具状态变化时同样刷新。 */
function implementationEvidence(result) {
  return JSON.stringify([result.implementation, result.configured_tools, result.implementation_outcomes,
    result.project_module_evidence, Boolean(result.snapshots?.length), result.tracks_verification, result.archived_play_at,
    result.upgrade_issues, latestUnityCliStatus(result.snapshots),
    latestUnityMcpStatus(result)]);
}

/** 展示环境信息、采集状态及按需读取的包清单。 */
function snapshotPanel(snapshot) {
  const snap = snapshot.data;
  const missing = "本次未采集";
  const nova = reportedVersion(snap.editor_framework ?? snap.framework, missing);
  const unity = reportedVersion(snap.unity, missing);
  const reasons = snapshot.diagnosis || {};
  const reporter = usageReporter(snap, snapshot.observed_at);
  const configEvidence = hookEvidence(snapshot);
  const section = node("details");
  const packageSection = node("section", null, "snapshot-packages");
  const packages = node("div", null, "snapshot-package-groups");
  const packageHeading = node("h3", "包清单");
  packageHeading.dataset.projectChange = "packages";
  packageSection.append(packageHeading, packages);
  section.addEventListener("toggle", () => {
    if (!section.open || packages.childElementCount) return;
    if (snap.packages.length) renderPackageGroups(packages, snap.packages);
    else packages.append(node("p", "暂无已发现包", "empty"));
  });
  // 旧版工具和采集状态可能取自本地缓存，只展示明确属于本次观察的值。
  const coverage = snap.point_in_time ? snap.coverage : {};
  const tools = snap.point_in_time ? snap.tools : {};
  const review = snap.codex_hook_review;
  const reviewValue = reasons.review || (review ? statusPill(reviewLabels[review], review === "ready") : missing);
  const mcp = tools["unity-mcp"]?.state;
  const toolNames = new Set([...Object.keys(tools), ...(snapshot.changed_fields || [])
    .filter((key) => key.startsWith("tool:")).map((key) => key.slice(5))]);
  const heading = node("summary", `Unity ${unity} · Nova ${nova} · ${reporter.textContent} · ${stamp(snapshot.observed_at)}${snap.point_in_time ? "" : " · 旧版上报"}`);
  if (snap.capture_started_at) heading.title = `采样开始 ${preciseStamp(snap.capture_started_at)} · 完成 ${preciseStamp(snapshot.observed_at)}`;
  section.append(heading);
  if (!snap.point_in_time) section.append(node("p", "以下为旧版客户端当时提交的内容，无法逐项核实采样时间。", "muted"));
  section.append(fields([["Framework版本", nova, "framework"], ["Unity", unity, "unity"], ["上报人", reporter, "reporter"],
      ["本地工作区", snapshot.workspace.slice(0, 8)],
      ["操作系统", operatingSystemNames[snap.operating_system] || missing, "system"],
      ["游戏包名", gamePackageNames(snap.application_identifiers), "application-identifiers"],
      ["钩子追加", snap.codex_hooks ? hookStatus(snap) : (snap.codex_hook_evidence?.config ? hookConfigFacts[snap.codex_hook_evidence.config] : missing), "hooks"],
      ["Codex 钩子授权", reviewValue, "hook-review"],
      ["任务反馈脚本", reasons.script || scriptLabels[snap.codex_hook_script] || missing, "hook-script"],
      ...(configEvidence ? [["钩子核对依据", configEvidence, "hooks"]] : []),
      ["已启用", snap.enabled ? enabledModuleList(snap.enabled) : missing, "enabled"],
      ...["agent", "codex", "editor"].map((name) => {
        const state = coverage[name];
        let value = missing;
        if (name === "codex" && state === "unverified") value = "本次未观测到执行";
        else if (name === "codex" && state === "observed") value = statusPill("本次已观测到执行", true);
        else if (state) value = statusPill(coverageNames[state] || state, readyCoverageStates.has(state));
        return [name === "codex" ? "Codex 钩子执行" : `${name} 采集`, value, `coverage:${name}`];
      }),
      ...[...toolNames].filter((name) => !["mcp", "pipeline", "unity-cli", "unity-mcp"].includes(name))
        .map((name) => [name, tools[name] ? snapshotToolStatus(tools[name]) : missing, `tool:${name}`]),
      ["unity-cli", tools["unity-cli"] ? snapshotToolStatus(tools["unity-cli"]) : missing, "tool:unity-cli"],
      ["unity-mcp", mcp ? statusPill(unityMcpStates[mcp], mcp === "connected" || mcp === "listening") : missing, "tool:unity-mcp"]]),
    packageSection);
  return section;
}

/** 分页读取快照，后台刷新时复用当前页已展开的内容。 */
function projectSnapshotList(id, path, changes) {
  const sections = node("div");
  return paginatedList(`projectSnapshots:${id}`, "环境快照", 10, async (page, size) => {
    const query = new URLSearchParams({ page, page_size: size });
    const { snapshots, pagination } = await request(`${path}/snapshots?${query}`);
    return { items: snapshots, ...pagination };
  }, (snapshots, page) => {
    const existing = new Map([...sections.children].map((section) => [section.dataset.snapshot, section]));
    const changedSnapshots = new Set();
    for (const change of changes.values()) {
      if (change.kind === "snapshot") changedSnapshots.add(change.report_id);
    }
    snapshots.forEach((snapshot, index) => {
      const previous = existing.get(snapshot.id);
      const section = previous || snapshotPanel(snapshot);
      const newSnapshot = changedSnapshots.has(snapshot.id);
      const changedFields = new Set(newSnapshot ? snapshot.changed_fields : []);
      markProjectChange(section.firstElementChild, newSnapshot || changedFields.size > 0);
      for (const label of section.querySelectorAll("[data-project-change]")) {
        markProjectChange(label, changedFields.has(label.dataset.projectChange));
      }
      section.dataset.snapshot = snapshot.id;
      const atIndex = sections.children[index];
      if (section !== atIndex) sections.insertBefore(section, atIndex || null);
      existing.delete(snapshot.id);
      if (!previous && page === 1 && index === 0 && !sections.querySelector(":scope > details[open]")) section.open = true;
    });
    for (const section of existing.values()) section.remove();
    if (!snapshots.length) sections.append(node("p", "等待该项目的首次上报。", "empty"));
    return sections;
  });
}

function unreadProjectChanges(projectId, ids = unreadRows.projects?.get(projectId) || []) {
  const changes = data?.activity?.project_changes || {};
  return new Map(ids.filter((id) => changes[id]).map((id) => [id, changes[id]]));
}

function projectImplementationFields(changes) {
  return new Set([...changes.values()].flatMap((change) => change.fields));
}

function paintProjectChanges(current, result) {
  // 详情可能比列表更新，只同步该项目的配置单元格，保留列表分页和阅读位置。
  if ((view === "overview" || view === "projects") && Array.isArray(result.configured_tools) &&
      result.implementation?.some(row => row.data.stage === "workspace")) {
    data.configured_tools ??= {};
    data.configured_tools[current.id] = result.configured_tools;
    const previous = byId("content").querySelector(`[data-tool-summary-project="${CSS.escape(current.id)}"]`);
    if (previous) {
      const summary = implementationSummary(current.id, true);
      if (summary.textContent !== previous.textContent) previous.replaceWith(summary);
    }
  }
  const changes = [...current.changes.values()];
  current.hookField.textContent = stamp(result.hook_activity?.[0]?.last_run);
  markProjectChange(current.basics.querySelector('[data-project-change="hook"]'),
    changes.some((change) => change.kind === "hook_activity"));
  markProjectChange(current.basics.querySelector('[data-project-change="registration"]'),
    changes.some((change) => change.kind === "project"));
  markProjectChange(current.snapshotSection.firstElementChild, changes.some((change) => change.kind === "snapshot"));
}

/** 在弹窗顶部更新项目详情，滚动阅读时将更新留到下一轮。 */
async function refreshProjectDetail() {
  const current = projectLive;
  const dialog = byId("details");
  if (!current || current.pending || !current.implementation.isConnected || !dialog.open || dialog.scrollTop) return;
  const revision = data.revision;
  const incoming = unreadProjectChanges(current.id);
  const hasNewChanges = [...incoming.keys()].some((id) => !current.changes.has(id));
  if (revision === current.revision && !hasNewChanges && data.server_time < current.nextExpiry) return;
  current.pending = true;
  try {
    const result = await request(current.path);
    if (projectLive !== current || !session || !dialog.open || dialog.scrollTop) return;
    for (const [id, change] of incoming) current.changes.set(id, change);
    const changedFields = projectImplementationFields(current.changes);
    const evidence = implementationEvidence(result);
    if (evidence !== current.evidence || changedFields.size !== current.implementationChanges.size) {
      const next = implementationPanel(result, changedFields);
      current.implementation.replaceWith(next);
      current.implementation = next;
      current.evidence = evidence;
      current.implementationChanges = changedFields;
    }
    paintProjectChanges(current, result);
    current.snapshots.paint({ background: true });
    if (current.team !== result.project.team) current.teamField.replaceChildren(teamControl(result.project, true));
    current.team = result.project.team;
    current.revision = revision;
    current.nextExpiry = projectDetailExpiry(result);
  } catch {
    // 短暂断线时保留当前详情，下一轮刷新继续读取。
  } finally {
    current.pending = false;
  }
}

/** 到达连接十分钟有效期时重新显示状态，即使这段时间没有收到新上报。 */
function projectDetailExpiry(result) {
  const expires = (result.unity_mcp_connections?.[0]?.observed_at || 0) + 601;
  return expires > data.server_time ? expires : Infinity;
}

/** 打开项目详情，详情成功显示后返回查阅结果。 */
async function openProject(id, receiptIds) {
  const changes = unreadProjectChanges(id, receiptIds);
  const loading = node("p", "正在读取项目…", "empty");
  const options = { closeOnBackdrop: true };
  openDialog("读取项目", [loading], options);
  const path = `/api/maintainer/projects/${encodeURIComponent(id)}`;
  const revision = data?.revision;
  try {
    const result = await request(path);
    if (!session || !loading.isConnected || !byId("details").open) return;
    const changedFields = projectImplementationFields(changes);
    const snapshots = projectSnapshotList(id, path, changes);
    const teamField = node("span");
    const hookField = node("span");
    const current = {
      id, path, revision, team: result.project.team, nextExpiry: projectDetailExpiry(result),
      changes, implementationChanges: changedFields, implementation: implementationPanel(result, changedFields),
      snapshots, snapshotSection: panel("环境快照", snapshots.element), teamField, hookField,
      basics: fields([["标识", id, "registration"], ["团队", teamField], ["最近钩子运行", hookField, "hook"]]),
      evidence: implementationEvidence(result),
    };
    teamField.append(teamControl(result.project, true));
    paintProjectChanges(current, result);
    const records = node("div", null, "toolbar");
    records.append(button("协作记录", () => openWorkflow(result.project)));
    openDialog(result.project.name, [
      current.basics,
      records,
      current.implementation,
      current.snapshotSection,
      deleteAction(path, `确定删除项目「${result.project.name}」吗？项目的上报和仅由该项目上报的问题会一并删除。此操作不可撤销。今后的自动上报仍可重新登记该项目。`),
    ], options);
    projectLive = current;
    current.snapshots.paint();
    return true;
  } catch (failure) {
    if (session && loading.isConnected && byId("details").open) {
      openDialog("读取项目失败", [node("p", failure.message, "error")], options);
    }
  }
}

/** 单条处理显示当前值，批量处理默认保留每个问题原有的状态与负责人。 */
function issueForm(issue, assignees, submit) {
  const form = node("form", null, "form-grid");
  const row = node("div", null, "fields");
  const keep = "__keep__";
  const unchanged = issue ? [] : [[keep, "保持原值"]];
  const status = control("状态", issue?.status ?? keep, [...unchanged, ...Object.entries(statusNames)]);
  status.querySelector("select").name = "status";
  const currentAssignee = issue && assignees.includes(issue.assignee) ? issue.assignee : "";
  const assignee = control("负责人", issue ? currentAssignee : keep,
    [...unchanged, ["", "未分配"], ...assignees.map((name) => [name, name])]);
  assignee.querySelector("select").name = "assignee";
  const noteBox = node("label", "补充处理记录");
  const note = node("textarea");
  Object.assign(note, { name: "note", maxLength: 1000 });
  noteBox.append(note);
  row.append(status, assignee);
  if (issue) {
    const [field, input] = textField("所属包的修复版本（选填）", "fixed_version", issue.fixed_version || "", 80);
    input.placeholder = "例如 0.7.16";
    field.append(node("small", "填写后，只有能确认发生在该版本或更高版本的记录才会提醒。", "muted"));
    row.append(field);
  }
  const actions = node("div", null, "actions");
  const save = node("button", "保存", "primary");
  actions.append(save);
  const confirm = issue?.recurred ? node("button", "确认本次新发生，保持已处理") : null;
  if (confirm) actions.append(confirm);
  const error = node("p", "", "error");
  error.hidden = true;
  error.setAttribute("role", "alert");
  form.append(row, noteBox, error, actions);
  const saved = Object.fromEntries(new FormData(form));
  const hasEdits = () => Object.entries(saved).some(([name, value]) => form.elements[name].value !== value);
  let saving = false;
  /** 批量保存需要至少一项修改；发送中阻止重复提交。 */
  function syncSave() {
    save.disabled = saving || (!issue && status.querySelector("select").value === keep &&
      assignee.querySelector("select").value === keep && !note.value.trim());
    if (confirm) confirm.disabled = saving || form.elements.status.value !== "closed" ||
      form.elements.fixed_version.value.trim() !== saved.fixed_version;
  }
  form.addEventListener("input", syncSave);
  syncSave();
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (save.disabled) return;
    const payload = Object.fromEntries(new FormData(form));
    if (issue) {
      payload.fixed_version = payload.fixed_version.trim();
      if (payload.fixed_version === saved.fixed_version) delete payload.fixed_version;
    }
    if (confirm && event.submitter === confirm) payload.confirmed_receipt = issue.recurrence_receipt;
    if (!issue) {
      if (payload.status === keep) delete payload.status;
      if (payload.assignee === keep) delete payload.assignee;
    }
    saving = true;
    syncSave();
    showError(error, "");
    try {
      await submit(payload, form);
    } catch (failure) {
      showError(error, failure.message);
    } finally {
      saving = false;
      syncSave();
    }
  });
  return { form, hasEdits };
}

/** 展示单次发生的包版本和已上报的诊断，方便复制错误内容。 */
function occurrence(item) {
  const box = node("section", null, "occurrence");
  const report = item.data;
  const title = node("h3", item.name);
  const packageInfo = issuePackage(item.package);
  if (packageInfo) title.append(" · ", packageInfo);
  box.append(title, node("p", stamp(item.observed_at), "muted"));
  const details = [["预期", report.expected], ["触发步骤", report.steps],
    ["绕行", report.workaround], ["来源", report.source]];
  if (item.error_log) {
    box.append(node("p", "错误日志"), node("pre", item.error_log.text, "issue-error-log"));
  } else {
    box.append(node("p", report.summary));
    details.splice(1, 0, ["实际", report.actual]);
  }
  box.append(fields(details));
  const evidence = report.evidence.filter((entry) => entry.source !== item.error_log?.source);
  if (evidence.length) {
    const list = node("ul");
    for (const entry of evidence) list.append(node("li", `${entry.source} · ${entry.detail}`));
    box.append(list);
  }
  return box;
}

/** 打开问题详情和快速处理，详情成功显示后返回查阅结果。 */
async function openIssue(id) {
  const loading = node("p", "正在读取问题…", "empty");
  const options = { closeOnBackdrop: true };
  const path = `/api/maintainer/issues/${id}`;
  openDialog(`#${id}`, [loading], options);
  try {
    const result = await request(path);
    if (!loading.isConnected || !byId("details").open) return;
    const issue = result.issue;
    const editor = issue.duplicate_of ? null : issueForm(issue, result.assignees, async (changes, form) => {
      await request(path, { ...changes, revision: issue.revision });
      refresh(true);
      if (form.isConnected && byId("details").open) openIssue(issue.id);
    });
    const management = editor?.form || button(`打开合并目标 #${issue.duplicate_of}`, () => openIssue(issue.duplicate_of));
    const history = result.history.length ? [table(["时间", "维护者", "状态", "处理记录"], result.history.map((entry) =>
      [stamp(entry.created_at), entry.actor, statusPill(statusNames[entry.status], entry.status === "closed"),
        node("span", entry.note, "issue-note")]))] : [];
    openDialog(`#${id}  ${issue.title}`, [
      fields([["所属包 / 版本", issueVersion(issue)], ["模块", issue.area], ["首次发现", stamp(issue.first_seen)],
        [issue.recurred ? "处理后最近发生" : "最近发生", preciseStamp(issue.last_seen)]]),
      panel("快速处理", management, ...history),
      panel("发生记录", ...(result.occurrences.length ? result.occurrences.map(occurrence)
        : [node("p", "暂无发生记录", "empty")])),
      deleteAction(path, `确定删除问题 #${id}「${issue.title}」吗？发生记录和处理记录会一并删除。此操作不可撤销。`),
    ], { ...options, hasEdits: editor?.hasEdits });
    return true;
  } catch (failure) {
    if (loading.isConnected && byId("details").open) {
      openDialog("读取问题失败", [node("p", failure.message, "error")], options);
    }
  }
}

// 按下和点击都落在遮罩上时关闭，避免拖选弹窗内文本时误关。
let pointerDownOnBackdrop = false;
const detailDialog = byId("details");
byId("detail-close").addEventListener("click", closeDialog);
detailDialog.addEventListener("cancel", (event) => {
  event.preventDefault();
  closeDialog();
});
detailDialog.addEventListener("close", () => {
  if (!detailDialog.open) {
    projectLive = null;
    dialogHasEdits = null;
    if (unreadListNeedsPaint) {
      unreadListNeedsPaint = false;
      refreshUnreadList(view);
    }
  }
});
detailDialog.addEventListener("pointerdown", (event) => {
  pointerDownOnBackdrop = event.isPrimary && event.button === 0 && isDialogBackdrop(event);
});
detailDialog.addEventListener("click", (event) => {
  if (pointerDownOnBackdrop && isDialogBackdrop(event)) closeDialog();
  pointerDownOnBackdrop = false;
});

/** 从侧栏或总览打开栏目，保留各条目的未读状态。 */
function openView(next) {
  rememberDisplayedUsage();
  if (view === "disk") {
    disk.previewing = false;
    if (byId("details").open) byId("details").close();
  }
  showError(byId("page-error"), "");
  view = next;
  paintLists = paintUnreadList = null;
  pageHeading();
  byId("page-actions").replaceChildren();
  byId("content").replaceChildren(node("p", "正在读取…", "empty"));
  void refresh(true);
}

byId("nav").addEventListener("click", (event) => {
  const next = event.target.closest("button")?.dataset.view;
  if (next && titles[next]) openView(next);
});

window.addEventListener("storage", (event) => {
  if (!session || !unreadSections.some((section) => event.key === readKey(section))) return;
  const section = view === "analysis" ? "usage" : view;
  const previous = unreadRows[section];
  updateUnread();
  if (unreadOnly.has(view) && event.key === readKey(section) &&
      (section === "usage" || [...previous.keys()].some((key) => !unreadRows[section].has(key)))) refreshUnreadList(section);
});

byId("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector("button");
  submit.disabled = true;
  showError(byId("login-error"), "");
  try {
    const user = await request("/api/session", Object.fromEntries(new FormData(form)));
    form.reset();
    setSession(user);
    await refresh(true);
  } catch (error) {
    showError(byId("login-error"), error.message);
  } finally {
    form.elements.password.value = "";
    submit.disabled = false;
  }
});

byId("logout").addEventListener("click", async () => {
  try {
    await request("/api/session/logout", {});
    setSession(null);
  } catch (error) {
    if (session) showError(byId("page-error"), error.message);
  }
});

request("/api/session").then((user) => {
  setSession(user);
  return refresh(true);
}).catch(() => setSession(null));
setInterval(() => refresh(), 15000);
