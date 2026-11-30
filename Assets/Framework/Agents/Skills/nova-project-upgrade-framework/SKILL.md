---
name: nova-project-upgrade-framework
description: Use when Nova 项目组要升级同一 registry 的 direct Framework，或说“继续上次升级验收”，需要在新会话中只读核对上次提交及重载后的 Skills、工具链和 MCP。
---

# Nova 消费项目 Framework 升级与验收

触发后先读取当前 Framework 的 [Docs/START_HERE.md](../../../Docs/START_HERE.md)，作为所有 `nova-project-*` Skill 的共同底线。

## 渐进式披露

读取 [references/contract.json](references/contract.json) 选择用户目标。明确要求继续上次验收、断线后复查或重载后只查结果，先进入[继续上次升级验收](#继续上次升级验收)，即使机器上已经是目标版本。仅在用户发起新升级时比较目标版本并查询包外 UPM 宿主的实时写入能力。下文命令中的 `<FrameworkRoot>` 为当前工程实际解析的 Framework 包根。

## 发起新的升级

1. 只读冻结唯一项目根、direct `com.solotopia.nova.framework` 的 manifest 与 lock、脱敏后的 registry 身份和可达性、目标元数据及目标 Framework → Nova MCP 包 → 默认 Provider Adapter 的可解析闭包。把同一来源的 `latest` 固定为精确版本。新请求当前版本等于或高于目标、历史版本、降级、Git/file/local、来源切换、批量升级或发布均为 `not_applicable`。
2. 用跨 reload 独立于 Framework 的包外 UPM 宿主核对 live Schema、工程归属、单包升级和 Resolve 能力。展示唯一版本差异、依赖和重载影响，以及项目本地回执的写入范围。用户确认冻结计划后再发起一次升级。来源、宿主、闭包或安全提交能力不明时返回 `blocked`。不手写 manifest，不用 Framework Action、菜单、反射或任意 C# 自升级。
3. 用包外宿主已有的持久回执定位原调用。它须在新会话中仍可按工程、精确目标、registry 和已提交作业唯一读取。使用 Coplay `manage_packages` 时，其 `job_id` 随 Unity 的 SessionState 保存，退出 Editor 后可能丢失，按下面两步保留提交证据。旧版升级没有这些记录时按恢复分支判定；不从版本相等倒推是哪次升级。
   - 发起前用宿主 `mcpforunity://project/info` 的 `data.projectRoot` 核实工程。执行 `python3 -B "<FrameworkRoot>/Agents/Tools/nova_framework_upgrade.py" --project-root <projectRoot> begin --target <精确版本>`，记下返回的 `attempt`。这一步只记录已确认的计划，不证明已提交。回执库固定在项目 `Library/Nova/AgentActions/FrameworkUpgrade/receipts.sqlite3`，不包含 registry 地址或凭据。Windows 的 Python 命令用 `py -3 -B`。
   - 包外宿主以精确包名和版本提交。把该次 `manage_packages` 返回的原始响应 JSON（含 `success`、`data.job_id`、`data.operation`、`data.package_`），通过标准输入交给 `python3 -B "<FrameworkRoot>/Agents/Tools/nova_framework_upgrade.py" --project-root <projectRoot> submitted --attempt <attempt> --host-project <宿主返回的工程根>`。它只登记原作业编号及已知失败，不再发起 UPM 请求。如果只有计划、调用断线且没有返回值，留下“提交未证实”，不重试或补造回执。
4. 当前会话提交后的 Resolve、断线或重载保持 `partial`。重连到同一项目后核对 manifest、lock、实际安装的 package.json 和编译结果，再以新包的 Catalog 和 `nova_skills.py doctor` 验证受管投影。按[工具链安装与验证](../../../Docs/Editor/EditorUtil/EditorUtil.AgentSkills/EditorUtil.AgentSkills.md)等待已触发的安装、绑定和复核；本次完整升级允许使用固定菜单 `Nova/Check and Setup AI Toolchain` 重试。菜单返回只表示已安排，缺项、超时或连接未证实保持 `partial`。
5. 在当前会话确认本项目 Provider 的 MCP `tools/list` 可见 `nova_project_action`，再执行其只读 `describe`。CLI 可执行与实际连接当前 Editor 分别核验。新包提供自动反馈时按[任务开始时的审查检查](../../../Docs/Onboarding/NOVA_ISSUES.md#在-codex-任务开始时检查审查状态)核对；如需成员授权或暂缓，保留已安装结果，按该页处理。目标包的[重要更新说明](../../../Docs/Editor/EditorUtil/EditorUtil.ImportantUpdates/EditorUtil.ImportantUpdates.md)由成员亲自阅读确认。

## 继续上次升级验收

1. 选择只读任务 `package.framework.upgrade.resume`。在同一工程运行 `python3 -B "<FrameworkRoot>/Agents/Tools/nova_framework_upgrade.py" --project-root <projectRoot> inspect` 读取最近一次记录；用户指明原作业时加 `--attempt <attempt>`，给出目标时加 `--target <精确版本>`。来自其他包外宿主或旧版安装时，也可使用原宿主持久记录，或原调用的可查回执及其冻结计划。必须对应同一项目根、direct Framework、精确目标、同一 registry 和宿主**已提交**的那一次作业。没有唯一可归属的记录、只有计划、项目或指定目标不符时返回 `blocked` 并说明缺哪项；不回退到更早记录或新升级。原目标是 `latest` 时沿用当时精确版本，不重新选今天的 latest。
2. 已确认提交后，只读比对当前 direct manifest、packages-lock 中的来源与版本，以及**实际解析**包的身份、版本、包根和默认 Adapter 依赖。上述工具的 `manifest_and_lock_verified` 只覆盖 manifest 与 lock。校验同项目、该目标加载后的稳定编译结果。读取目标包的 [Catalog](../../catalog.json)，按实际数量运行 [nova_skills.py](../../Tools/nova_skills.py) 的 `doctor --project-root <projectRoot>`。核对六类结果 missing、modified、sourceChanged、resolutionChanged、uninitialized、interrupted 均为空。
3. 只读取该目标安装后已有的 `[Nova AI 工具链]` 最终报告，核对官方插件启用、Unity CLI 与该 Editor 的连接、Coplay Unity MCP、Nova MCP 和 Nova Skills；安装包、CLI 可执行、安装目录和本地绑定不能代替当前连接。先用宿主只读项确认连到同一工程，再从**当前会话**的 `tools/list` 找到 `nova_project_action`，执行 `{"operation":"describe"}` 并核对成功响应。缺工具、会话尚未刷新或旧包未提供某项证据，逐项列出。
4. 若目标版本提供反馈审查，只复用同工程、当前版本与当前成员有效的宿主审查结果；暂缓决定须在当日有效。审查状态未知或待成员处理时，说明状态并保留安装结果。重要提示只观察已有窗口或当前阅读状态，单独报告。此分支不执行升级或 Resolve、不准备或修复工具链、不重建 Skills 投影、不运行会创建临时文件的反馈查询，不提交反馈或写入暂缓记录，也不代替成员授权、确认弹窗或写已读标记。
5. 只有同源安装、编译、Skills 投影、工具链、当前会话只读连接和适用反馈审查都有证据时，整体验收为 `success`。提交已证实但解析有漂移、原作业失败或任一必要证据欠缺，保留 `partial` 并列出已通过项和下一项可只读复核的证据；人工阅读状态另列。验收不修改回执、业务配置或包缓存，也不回滚、重放、发布或部署。
