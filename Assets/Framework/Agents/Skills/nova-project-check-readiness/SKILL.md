---
name: nova-project-check-readiness
description: Use when 项目组需评估 Unity 工程能否接入或继续使用 Nova、只读检查 Nova 自动反馈授权入口，或在修改前确认阻塞项与所需证据时使用。
---

# Nova 项目就绪检查

触发后先读取当前 Framework 的 [Docs/START_HERE.md](../../../Docs/START_HERE.md)，作为所有 `nova-project-*` Skill 的共同底线。

再读取 [references/contract.json](references/contract.json)，只检查用户声明的项目范围。该 Skill 只报告，不安装包、不修复配置、不删除缓存。

## 渐进式披露

- L0：先用 frontmatter、Catalog 与共同底线判断是否是项目就绪评估。
- L1：只读取本 Skill 与 [references/contract.json](references/contract.json)，锁定用户声明的项目范围。
- L2：仅在目标已明确时读取对应的项目文件、包解析结果和所需模块 Docs；若已安装或本次范围点名 Nova SDK/Kit，先定向读取其解析元数据与包内 [Nova/{Doc,Docs,DOCS}/INDEX.md（包内定位）](../../../Docs/Runtime/Modules/SDK/INDEX.md#sdk--kit-包文档发现)，再按该 INDEX 路由所需资料；需要 Unity 证据时再确认并连接 Unity。
- L3：只调用只读检查 Adapter，不把诊断变成修复。
- L4：按实际取得的静态、Unity 或 Play 证据分级报告，缺口保持 `partial`。

## 检查步骤

只检查 Nova 自动反馈授权入口时，按 [审查检查](../../../Docs/Onboarding/NOVA_ISSUES.md#在-codex-任务开始时检查审查状态) 核对本机准备和实际审查状态，在当前对话中给出审查入口或具体待核对项。建议启用时使用同页的[提示文案](../../../Docs/Onboarding/NOVA_ISSUES.md#建议启用反馈的提示文案)。

首装收尾只需要交接入口场景时，把检查限定在构建列表、入口拓扑和 Nova 实例来源。交付时按[首装后的入口场景交接](../../../Docs/Onboarding/PROJECT_STRUCTURE.md#首装后的入口场景交接)标明已接入的事实或待核对项，并交给现有场景操作接续。

新项目完整首装收尾按[首装工程文件](../../../Docs/Onboarding/PROJECT_STRUCTURE.md#首装收尾的工程文件)核对引导退出、采集配置、项目编辑器设置与 Excel 源表目录、Unity 模板资产、Config 命名空间、Runtime 与 Editor 程序集、资产分类及空目录。核对 `Editor/Settings` 里的工作区资产与实际绑定，以及 `Assets/Editor/Excels` 下的源表和实际导出配置。通过 `nova.project.config.inspect-bundle-collector(masterGuid)` 定位当前激活坐标的采集资产，并只读检查根目录候选、用途与引用。写入需求交给本次获授权的准备步骤，读取采集配置时使用显式路径以避免触发 YooAsset 的默认创建。

新项目或开工准备评估先按 [Docs/Onboarding/PROJECT_STRUCTURE.md](../../../Docs/Onboarding/PROJECT_STRUCTURE.md) 的“新项目开工准备”逐项只读建立前置清单，报告真实状态、依据和后续 Operation；一般工程层级可以说明不适用，标准预加载节点按下段核对。默认 MainDemo 启动 Resources 与预加载基线不能仅凭 canonical Prefab 或路径字段判齐备；HybridCLR 按环境文档分别核对包、本地安装、启用及所需产物。只读评估不负责安装、复制资源或配置；清单交给获授权的准备步骤，必需项未齐不称整套环境 ready。

清单同时记录各准备项的 Skill/contract、实际 Adapter、输入来源与依赖；参数声明、项目现值和有效业务输入分别判断。按 [NA-014：授权范围、实时合同和恢复回执约束实际执行](../../../Docs/Onboarding/DEVELOPMENT_CONSTRAINTS.md#na-014授权范围实时合同和恢复回执约束实际执行) 区分可复用本地素材、应首次准备的项目本地值和外部服务缺配，真实 Demo 凭据只是可选来源。分别报告本地启动与外部服务状态，不能仅因缺 App 后台物料就判整个游戏启动受阻；当前校验或等待确实卡住时，报告不满足 NA-002 启动底线的具体实现差距。ConfigMaster/App/Privacy 参数转配置 Skill；本只读检查不生成密钥、分配后台编号或代填配置。

新游戏或产品基础能力评估按同页“标准产品预加载基线”核 MainDemo 八节点，记录来源、本地配置/加载与外部服务结果；不以小游戏、单机或离线省略模块，平台限制保留在节点内。SDK 全局任务完成或空表加载不证明完整基线已具备；SDK 与各 Sample 的初始化、就绪判断按现有契约核对。按[缺外部物料的启动验收](../../../Docs/Onboarding/VALIDATION.md#缺外部物料的启动验收) 分别核对 Editor 与目标手机的证据或待验证项；本地缺项与服务待准备分别报告，不借只读评估启动测试或修改工程。

同时按[三平台构建与 HybridCLR 基线](../../../Docs/Onboarding/PROJECT_STRUCTURE.md#三平台构建与-hybridclr-基线)核对 HybridCLR 安装、启用、真实业务程序集、Config DLL/link 映射与资源收集，以及目标 Batch 的 Config/Network 导出、生成、DLL 部署、Bundle/Player 顺序。缺项列待准备或阻塞，不能将单机项目自行归为非热更、不适用；普通 IL2CPP 包或仅包存在不证明基线就绪。三平台配置存在与逐平台生成、构建、运行证据分别报告，本 Operation 仍保持只读。

1. 用已解析宿主的 Python 3.9+ 运行 `nova_skills.py resolve` 确认消费项目实际解析到的 Framework 包：macOS/Linux 使用 `python3`，Windows 使用 `py -3`；记录 Unity 版本、Framework 版本、目标平台、当前场景和 Build Settings 的可见事实。
   Unity 已打开时，按共同入口只读确认窗口归属、阻塞提示和忙碌状态，MCP 无响应不直接判进程卡死。新项目或后续包含 UI 布局时，按 [Docs/Runtime/Modules/UI/UIComponent.md](../../../Docs/Runtime/Modules/UI/UIComponent.md) 记录已有屏幕适配方案、有效配置及缺项，交给写入 Operation 在制作布局前补齐；完整产品检查包含独立启动画布的闪屏/Loading/启动弹窗和玩法/暂停/结算；只覆盖产品声明的方向，并区分内容避让与整页收缩。本检查不点击窗口或更改设置。
2. 从项目事实而非 Sample 推断拓扑：检查 Nova 托管场景是否使用完整 canonical [Nova.prefab（定位）](../../../Docs/Onboarding/PROJECT_STRUCTURE.md)、运行拓扑是否唯一、Content 场景是否声明加载/卸载责任、资源和配置入口由谁管理。
3. 按[三工具基线](../../../Docs/Onboarding/PROJECT_STRUCTURE.md#configpipifyplugpals-基线) 只读核对 Config（ConfigMaster）、Pipify、PlugPals 的配置及实际使用证据，三者适用于所有 Nova 项目；ConfigMaster/PipifySettings 工作区配对、正式导出及消费、适用 Batch 的保存/运行、仓库查询与依赖解析分别判断。缺项列为待准备/阻塞，证据不足列为待验证，转相应 Skill，不将未使用 Pipify 或 PlugPals 视为无关项；本检查不运行 Batch 或安装包。已有有效证据可复用，局部评估只报告相关缺项，不扩展整项目整改；普通 Warning 依实际影响分级。继续核对任务所需的业务 asmdef、UIGroup、Table/资源及构建入口，直接 Build 不替代三工具基线。
4. 对已安装或被点名的 `com.solotopia.nova.framework.sdk.*` / `com.solotopia.nova.framework.kit.*` 进入只读扩展包分支：从 [Packages/manifest.json（定位）](../../../Docs/START_HERE.md#先确定框架位置与文档入口)、[Packages/packages-lock.json（定位）](../../../Docs/START_HERE.md#先确定框架位置与文档入口) 与实际解析包根记录 package id、声明与解析版本、source 和根路径；先读取包内首个存在的 [Nova/Doc/INDEX.md（包内定位）](../../../Docs/Runtime/Modules/SDK/INDEX.md#sdk--kit-包文档发现)、[Nova/Docs/INDEX.md（包内定位）](../../../Docs/Runtime/Modules/SDK/INDEX.md#sdk--kit-包文档发现) 或 [Nova/DOCS/INDEX.md（包内定位）](../../../Docs/Runtime/Modules/SDK/INDEX.md#sdk--kit-包文档发现)，不要因没有 INDEX 而宽扫全包。
5. 只沿该包 INDEX 的必要入口确认精确 Config 类型及其完整名称、配置路由/协议、资源归属与地址、目标平台或厂商前置。需要 Unity 类型证据时，通过 `nova_project_action` 调用只读 Action `nova.project.config.inspect-plugin-types`，按 `kind=sdk|kit|all` 取得稳定元数据；不要直接调用 Scanner 或构造消费项目插件类型。扫描只证明 Editor 已发现类型，不证明已启用、路由可达、资源存在或运行时成功。Tool 尚不可用时保留为 `partial`，不得退化为任意 C#。
6. 缺少包内 INDEX、Config 类型、路由、资源、平台前置或 Unity 扫描证据时，逐项列为 `unknown` 或 `partial`，不猜测、不安装包、不改版本、不补配置或尝试修复。包未安装也不是默认 Hard Error，除非它是用户已冻结目标的必需前置。
7. 仅在 Unity 已打开且用户允许时收集编译、场景层级、受控类型扫描或 Play 证据；区分确定错误、建议与证据缺口，不把静态检查写成运行验证。
8. 对“接入 Nova”额外确认目标 Nova 版本、替换还是并存既有框架、私有依赖可用性、目标平台和允许的迁移范围；这些信息不足时保持 `blocked`。

Android 新工程交接时，读取 `nova.project.build.inspect-readiness` 的 `NOVA-BUILD-013` 和实际配置路径。缺少项目自有的 Android Build Profile 列为首装待准备，交给[入口场景操作](../nova-project-setup-entry-scene/SKILL.md)。活动目标、Pipify 批次和 Profile 资产分别核对。

## 报告格式

按 `ready`、`blocked`、`risk`、`unknown` 四类列出每项结论的文件、版本、规则 ID 或日志证据；扩展包项还应给出 package id、版本、source、INDEX 路径以及未取得的 Config/路由/资源/平台证据。最终结果只能是：

- `success`：本次只读评估已完整交付，不等于项目已通过运行验证；
- `partial`：部分证据不可获取，明确缺口；
- `blocked`：关键目标或前置条件缺失；
- `not_applicable`：目标不是 Nova 项目组消费端范围。

不要基于引用数量判断是否接入成功，不要修改 [Packages/manifest.json（定位）](../../../Docs/START_HERE.md#先确定框架位置与文档入口)、[Packages/packages-lock.json（定位）](../../../Docs/START_HERE.md#先确定框架位置与文档入口)、PackageCache、已解析 SDK/Kit 或 Framework 包、场景或 Prefab，也不要建议删除 [Library/（项目本地位置）](../../../Docs/START_HERE.md#执行任务与清场的共同约束) 作为默认诊断动作。
