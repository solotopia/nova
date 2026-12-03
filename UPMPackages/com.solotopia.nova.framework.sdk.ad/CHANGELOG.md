# Changelog

## [Unreleased]

## [1.2.6] - 2026-12-03

### Changed

- MAX 和独立 AdMob 的全屏广告启动预加载共用原有缓存和重试逻辑。广告请求事件可单独识别启动预加载。

## [1.2.5] - 2026-11-30

### Fixed

- AdDemo 渠道下拉框支持 MAX 和 AdMob，`debug_ad_channel` 记录当前选项。

- 修复 AdDemo 选择 AdMob 后仍由 MAX 播放：新增明确指定渠道的请求、就绪查询、全屏与 Banner 入口，Demo 全部操作遵循所选渠道且不回退；切换时清理旧 Banner 并防止迟到加载恢复旧候选，原聚合接口行为保持兼容。

- 修复同一帧销毁并重新请求 Banner 时旧回调干扰新请求的问题。多个渠道并行加载时，首个成功会结束本批业务等待，其他渠道仍可完成原厂加载并形成缓存。

- 广告缓存保留当前创意的报价、网络、币种和附加属性。上一条展示的迟到实收继续逐笔通知业务，下一条广告按自己的加载报价参与竞价。

- AdDemo 默认使用 MAX，可单独构建示例资源。独立 AdMob 改为按需启用和配置 AOT 元数据，示例说明补齐了默认包依赖和广告基础包的外网安装入口。

### Changed

- MAX 和 AdMob 的插屏、开屏在展示成功与正常关闭时都返回 RewardGranted=true。激励视频在关闭时按本次渠道奖励回调返回。

- 补充广告国家码即时读取用法。新版 Framework 可直接读取本次运行已发布的值，项目仍可按原有配置等待渠道返回。

### Added

- 新增 RequestBannerAsync，默认加载并显示一个 Banner，支持指定渠道或仅预加载。加载中隐藏会保留缓存，销毁会释放视图并结束本次请求。原有通用请求仍只预加载。

- AdDemo 登录后可在独立的「广告调试器」中选择 AdMob 或 MAX。默认选中「无」，可重复打开同一调试器。打开调试器时保留当前广告渠道和 Banner。业务也可通过 TryOpenChannelDebugger 打开已初始化渠道的调试器。

## [1.2.4] - 2026-11-13

### Fixed

- AdDemo 的八步预加载检查模块返回结果及广告聚合插件的就绪状态，避免初始化等待结束但插件不可用时进入演示页面。加载失败时停留启动界面；重试从零进度开始，离开流程后忽略旧任务和旧弹窗回调。

### Changed

- 随包示例在网络配置加载后等待本次启动的同一轮 GM 应用配置，再继续后续步骤；拉取失败、超时或未配置时沿用当前配置，预加载重试不会重复发起拉取。示例需 Framework 0.7.9，安装本包时最低 Framework 依赖同步提升至 0.7.9。

- 完善广告请求、Banner 控制及收益上报文档的源码链接，按实际安装包和示例导入位置查阅相关说明。

## [1.2.3] - 2026-11-11

### Added

- 新增后台广告收益上报，提供 PbNetIAAReportReq/Resp、RevenueReportCmdName 配置与 AdRevenueReportNetService；MAX、AdMob 在收益派发入口显式调用 StartRevenueReport，自定义渠道如需上报须自行接入，原有原始收益业务通知保持。

### Changed

- 同步广告基础包、MAX、AdMob 与 AdDemo 文档，统一说明 AdRevenueReport 命令、PbNetIAAReport 协议、AdRevenueReportNetService 以及 RevenuePaid 与网络成功的边界。

- AdDemo 增加游戏账号登录前置：登录成功后开放广告请求、就绪检查、展示和 Banner 操作；页面关闭后丢弃旧登录任务的界面结果。

- IAA 收益上报发送前打印业务参数，收到结果后打印网络状态和解析后的响应数据，便于按 report_id 核对；请求认证头不输出。

- MAX Banner 后台收益协议随 ad_ilrd 派发，共用一份渠道累计及存档（默认 5 次），使用相同金额与最后一次回调的广告位；全部打点目标不可用时保留批次且不发协议，派发后清批，不等待网络确认。网络失败只警告，不新增持久重试队列；非 Banner 随单次收益派发，ad_impression 保持逐次上报，协议条数按批次计数。

### Fixed

- 修复 Banner 请求失败或取消等待后后台加载成功仍无法显示、重复请求改变显示归属的问题；新增 TryShowBanner 反馈，显示失败仅记录警告，Demo 不再无条件提示成功。

- 补全广告收益上报诊断：初始化记录实际路由与未启用状态，收益到达、跳过、准备发送和网络结果可关联查询；缺少路由或参数无效明确警告，正常生命周期取消不影响广告回调。

- 补齐 AdDemo 对 GameLogin 的示例依赖声明与安装说明；仅运行广告基础包时不强制安装登录 Kit。

## [1.2.2] - 2026-10-29

### Fixed

- 修复新导入示例在尚未生成平台 DLL 时因必要目录缺失而无法进行 Editor 演示的问题；发布保留生成目录骨架，导入后可重复恢复缺失目录，并保留已有文件。

## [1.2.1] - 2026-10-23

### Changed

- 对齐依赖版本：com.solotopia.nova.framework 0.7.0 → 0.7.3。

- 兼容声明调整为 Unity 6000.4.2f1，配合 Nova Framework 的 Unity 6000.4.x 支持范围。

## [1.2.0] - 2026-10-23

### Changed

- 全屏广告组间并行、组内串行；仅整组失败按 GroupRetryIntervalsSeconds（默认 2/4/8/16/32 秒）循环等待后从首项重试，各组独立、任一成功归零，统一 RequestGroups 和组状态语义。

- 补齐 AdChannelPluginBase 公开/派生接口、事件、生命周期、Banner 累计持久化、请求原因及组轮参数接入文档。

- 移除全屏 Show 十秒未 displayed 的诊断任务、日志和取消源；常规日志仅保留业务准备、真实渠道请求及广告组新轮，删除比价、缓存、观察取消和展示收尾等重复 Debug，加载、重试、比价和展示语义保持。

- 最低依赖对齐至Nova Framework 0.7.0，与本轮发布的框架及 SDK 接口配套。

### Fixed

- 修复同步回调、跨渠道单次任务汇聚、取消及释放时序，统一真实 Ready 收益选择和全屏占用；隔离构造、准备、订阅及埋点异常，失败实例仍在初始化退出后准确退订释放。

- 修正聚合就绪、渠道通知、请求取消、国家码等待及配置/事件载荷说明，奖励示例不将历史回放用于本次发奖；明确释放后不可复用，新 SDKManager 周期需重建实例与订阅，旧自定义渠道取消边界保持。

- 聚合和渠道共享释放完成结果，重复调用等待同次实际清理；支持可选 IAdChannelLifecycle/IDisposable，取消回调或厂商清理异常仍继续清空状态、缓存和事件，向重复调用返回同一失败。

### Breaking

- 最低支持 Unity 6000.6.7f1，与 Nova Framework 基线一致。

- 删除 public 配置访问器 AdChannelConfigList.RetryLoadAdMaxNum/RetryLoadAdInterv，以及 protected 嵌套类型中的 AdUnit.RetryCount/RetryCts、RequestBatch.PendingPlacementIds；自定义渠道须改用广告组接口与 PendingRounds，重试配置改为 GroupRetryIntervalsSeconds。旧 m_RetryLoadAdMaxNum/m_RetryLoadAdInterv 序列化值不会自动迁移，升级后须重新确认广告组重试间隔。

### Important

新增广告组加载：多个组可以同时准备，同组内的广告位依次尝试；整组加载失败后，按配置的间隔自动重试。项目可自行调整重试节奏。升级时需重新检查重试配置，自定义广告渠道也需同步适配。

## [1.1.16] - 2026-10-10

### Added

- RaiseAdClosed 新增带渠道附加属性的重载，将曝光关联信息合并到 nova_ad_hidden；保留原调用签名、状态推进和关闭通知，Tracks 同步登记关闭曝光 ID；奖励资格字段的行为变化见 Breaking。

### Changed

- Banner 次数与收益通过 IFileFragmentManager 在主线程累计、即时保存和清理，按渠道与广告位隔离；新增渠道内合并累计入口并保留按广告位兼容重载，初始化缓存管理器、释放时清空，旧 PlayerPrefs 累计不自动迁移。

- README、事件文档、源码注释和 Tracks 同步奖励资格与 MAX 各格式回调口径，说明 Replay 容量、初始化依赖、按需获取收益插件及缺失告警；RewardGranted 不代表业务已实际发奖。

### Fixed

- 统一广告展示结果打点：成功与失败分别上报 nova_ad_show_result（nova_ad_result=1/0），保留业务展示属性及渠道关联属性；既有回调入口保持兼容。

- 修复打点源表插行后的事件分组与合并范围，恢复展示结果及后续事件登记，并明确 nova_ad_show 为播放接口调用前的展示尝试。

### Breaking

- `RaiseAdClosed` 不再根据 `rewarded` 参数或收益回调到达标记推导 `AdResult.RewardGranted`，改为保留渠道传入值；旧调用签名保留，自定义渠道须显式填写该字段，`rewarded` 仅控制 `nova_can_get_reward` 埋点属性。

## [1.1.15] - 2026-09-28

### Changed

- 登录 UID 由 SDKManager 补交，初始化只等待已启用的埋点能力，配置缺失时明确失败。

- Framework 依赖下界提升至 0.6.35，以匹配本包使用的 SDK 初始化与登录会话新接口。

## [1.1.14] - 2026-09-23

### Changed

- 广告打点表为 `ad_impression` 登记 `nova_ad_format` 属性，与其他 Nova 广告事件统一广告格式筛选口径。
- `AdChannelPluginBase.TrackAdShow` 增加可选渠道附加属性重载，供渠道把同一次展示的关联信息并入 `nova_ad_show`，原有调用方式保持兼容。

### Fixed

- 修复广告全局配置项下方说明框额外缩进、未与对应配置项对齐的问题。

## [1.1.13] - 2026-09-18

### Changed

- `IAdPlugin.GetCountryCodeAsync` 不再读取广告模块本地国家码缓存，超时或无有效运行时国家码时直接返回空字符串。

## [1.1.12] - 2026-09-14

### Changed

- AdDemo 补齐当前 SDK 配置默认值，并将 YooAsset 数据目录由 `yooasset` 对齐为 `yoo`，使导入后的示例配置与当前工程约定一致。

### Fixed

- 自动重试真正发起渠道请求前补充 `nova_ad_request`，使每次实际广告请求与后续 `nova_ad_fill` / `nova_ad_fill_fail` 结果打点按请求粒度对齐。

## [1.1.11] - 2026-09-04

### Changed

- AdDemo 适配 Framework `0.6.26` 的 `IUIManager.OnOpenUIViewFail` 事件；最低 Framework 依赖同步提升至 `0.6.26`。

## [1.1.10] - 2026-09-02

### Changed

- 为 Ad 插件补充静态配置类型元数据，使 Framework 可在构造插件前完成启用过滤。

## [1.1.9] - 2026-08-28

### Changed

- AdDemo 移除 Launcher Prefab 上重复的 `TextLocalizing` 组件，统一由 Framework Launcher UI 文本渲染链处理。

## [1.1.8] - 2026-08-27

### Changed

- AdDemo 在 Network 初始化前完成 Localization 加载与当前语言初始化。

## [1.1.7] - 2026-08-27

### Fixed

- 修复 AdDemo 覆盖导入或包升级后路径重写遗漏的问题。

## [1.1.6] - 2026-08-21

### Added

- `IAdPlugin` 新增广告隐私授权等待与状态查询；业务层可通过 `WaitForPrivacyFlowAsync()` 等待初始化期隐私流程结束，并通过 `IsUserConsentSet()` 与 `HasUserConsent()` 组合区分尚未设置、明确拒绝和明确同意。

## [1.1.5] - 2026-08-20

### Changed

- AdDemo 移除重复场景监听，改由 Framework `0.6.16` 的统一 `SceneRoute` 接管；最低 Framework 依赖同步提升至 `0.6.16`。

## [1.1.4] - 2026-08-18

### Added

- 新增广告国家码统一获取能力：渠道初始化后可返回国家或地区代码，广告聚合层负责等待、超时和上次成功缓存兜底，并把空值或 `IV` 统一视为不可用。
- 新增广告国家码等待超时配置，默认 5 秒；其他 SDK 可异步获取最终国家码，无需自行轮询广告数据或使用系统区域兜底。

### Changed

- 将 Framework 最低依赖提升至 `0.6.15`，并同步本轮 Sample ConfigMaster 的国家码等待默认值。

## [1.1.3] - 2026-08-13

### Changed

- 将 Framework 最低依赖提升至 `0.6.10`，使广告基础能力解析到本轮统一契约。

## [1.1.2] - 2026-08-03

### Changed

- AdDemo 同步 Localization 支持语言表与 JSON / Binary 数据格式能力，并将 Framework 最低依赖提升至 `0.6.3`。

## [1.1.1] - 2026-07-31

### Changed

- 将 `AdPlugin` 初始化优先级调整为 `80`，保持在收益打点与支付插件之后初始化。
- 明确 `ShowCompleted` 在渠道 SDK 的 displayed 回调时发布，不代表广告已关闭或激励已完成；最终结果通过 `ShowFailed` / `AdClosed` 获取。
- 明确加载、展示、关闭事件回到 Unity 主线程，收益事件保持即时分发。
- 补记非 Banner 广告在关闭或展示失败后自动续杯的现有行为。

## [1.1.0] - 2026-07-29

### Changed

- 将 Nova Framework 最低依赖版本提升至 `0.6.0`。
- AdDemo 同步启动应用配置网络命令、运行时配置与场景覆盖。

## [1.0.21] - 2026-07-28

### Fixed

- 调整广告聚合插件初始化顺序，使其在现有收益打点插件之后初始化，避免广告渠道初始化时缓存不到可用的打点实例。

## [1.0.20] - 2026-07-23

### Changed

- 收敛广告通道状态机与打点设计文档，以当前 `AdChannelPluginBase` 和统一埋点表作为包内事实入口。

## [1.0.19] - 2026-07-23

### Added

- 埋点表新增 `ad_ilrd` 广告收益明细与 `ad_impression` 单次曝光收益定义，明确 Banner 聚合和即时曝光上报口径。

## [1.0.18] - 2026-07-21

### Changed

- 广告加载、关闭与奖励回调统一切回主线程，收益回调保持即时分发。
- 新增 Banner ILRD 按配置间隔聚合上报能力，并补齐广告埋点表。

## [1.0.17] - 2026-07-13

### Changed

- 将 Nova Framework 的最低依赖版本提升至 `0.5.38`，使独立安装链通过 Framework 获取 `unitask@10.0.6`。

## [1.0.16] - 2026-07-13

### Changed

- 将 Nova Framework 的最低依赖版本提升至 `0.5.37`，避免安装时解析到仍使用旧契约的框架版本。

## [1.0.15] - 2026-07-08

### Fixed

- 清理 sample asmdef 克隆残留引用：删除代码未使用的 gamelogin / gamesave / tga / appsflyer 跨包程序集引用（从 MainDemo 模板克隆时带入，AdDemo 实际未调用），避免消费工程未安装这些无关包时编译报 CS0234。

## [1.0.14] - 2026-06-30

### Changed

- 依赖对齐：`com.solotopia.nova.framework`→`0.5.32`，修复公网 registry 仅有 0.5.32 而旧声明 0.5.31 缺失导致安装 404 的问题。

## [1.0.13] - 2026-06-19

### Changed

- 依赖对齐：`com.solotopia.nova.framework`→`0.5.31`。

## [1.0.12] - 2026-06-18

### Changed

- 例行版本升级。

本文件记录该 UPM 包各版本的变更内容，遵循 [Keep a Changelog](https://keepachangelog.com/) 格式。

---

## [1.0.11] - 2026-06-16

### Changed
- `dependencies` 中 `com.solotopia.nova.framework` 最低版本提升到 `0.5.28`（`AdLoadResult` 统一加载结果接口所在版本，确保下游装包时 framework 同步升级）。

## [1.0.10] - 2026-06-16

### Changed
- 广告插件适配统一加载结果模型：`AdChannelPluginBase` / `AdPlugin` 改用 `AdLoadResult`，`RequestAsync` 返回成功/失败统一结果。
- 广告奖励字段与打点（Track）流程优化。

## [1.0.9] - 2026-06-15

### Changed
- AdDemo sample 字体资源随包发布同步刷新。

## [1.0.8] - 2026-06-15

### Changed
- 补发上次 release 后的广告 SDK 包内变更，并对齐本轮 UPM 发布版本。

## [1.0.7] - 2026-06-10

### Changed
- 批量执行签名 UPM 重新发布，刷新包版本并对齐内网仓库分发批次。

---

## [1.0.6] - 2026-06-09

### Changed
- 刷新广告 SDK 包内设计文档、接口说明与索引，统一术语与章节结构，便于接入时检索。

## [1.0.5] - 2026-06-04

### Fixed
- 修复发布产物中 SamplePathManifest 未填充重写目标的问题：发布描述符 `nova-samples.json` 的 `sampleManifestRelative` 误指向 `Configs/`（实际在 `Editor/`），导致外部工程 import 后场景 / Prefab 内资产路径仍为开发工程目录 `Assets/Samples/<Demo>/...` 而未替换为真实 import 路径。

---

## [1.0.4] - 2026-06-04

### Added
- 新增 AdDemo 示例工程。

### Changed
- 重构广告渠道配置列表绘制器（AdChannelConfigListDrawer），大幅精简代码。

---

## [1.0.3] - 2026-05-28

### Changed
- 调整 UPM 包 displayName 为 "Nova Framework - SDK - AD"，与其它 SDK 子包命名风格统一。

---

## [1.0.2] - 2026-05-22

### Changed
- `AdChannelPluginBase` / `AdChannelPluginBase.Methods` / `AdChannelPluginBase.Track` 与 `AdPlugin` / `AdPlugin.Methods` 接口与内部实现同步刷新。

---

## [1.0.1] - 2026-05-21

### Changed
- 包内结构调整与冗余资源优化。

---

## [1.0.0] - 2026-05-21

### Added
- 接入 Nova Framework UPM 包结构，补齐 `CHANGELOG.md` / `LICENSE.md` / `README.md` 三件套，纳入发版强制校验。
