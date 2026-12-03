# Changelog

本文件记录该 UPM 包各版本的变更内容，遵循 [Keep a Changelog](https://keepachangelog.com/) 格式。

---

## [Unreleased]

### Changed

- 全屏配置改为 PlacementGroups，兼容旧 Unity 字段和真实 ID 访问器，补齐广告基础包依赖；文档按现有初始化、四格式广告和构建处理器说明官方 SDK 条件、组拓扑与设备验收。

- 包清单直接依赖 Nova Framework 0.7.3 和广告聚合包 1.2.1，声明所需 Framework API 版本为 0.7.11。

- 兼容声明调整为 Unity 6000.4.2f1，配合 Nova Framework 的 Unity 6000.4.x 支持范围。

- 同步 AdMob README、文档索引与插件说明，明确收益回调复用 AdChannelPluginBase 的 IAA 上报链路及 AdRevenueReport 配置。

- 对齐基础广告包 RevenueReport 命名、配置与收益上报诊断文档，服务端协议保持不变。

- 收益协议在 Paid 的显式收益入口发送；Banner 使用共享渠道累计入口及唯一存档（默认 5 次），非 Banner 按次上报，原始收益通知不重复发送协议。当前尚未接入独立分析 ad_ilrd。

- 安装本包自动依赖 Google Mobile Ads Unity SDK 11.7.0，移除 SDK 存在宏及缺 SDK 的降级分支；Editor 与非移动平台仍不初始化广告。

- AdMob 暂不主动执行 UMP 更新、表单及请求许可检查，直接初始化官方 SDK；隐私等待立即完成，保留初始化成功后设置静音的修复，旧年龄标记字段兼容保留但暂不生效。

- Android 和 iOS 的插屏、激励在加载成功时读取本次广告的单次美元价格参与聚合比价，缺价填 0。Banner 和开屏的加载价为 0。通过 Debug 日志的 `AD_OBJ_PRICE` 和 `loadTicks` 可对照同一广告的 `OnAdPaid` 金额及精度。

- 插屏和开屏的展示成功、正常关闭回调都返回 RewardGranted=true。激励视频仍须收到 Google 奖励回调才有奖励资格。

- AdMob 支持通过广告聚合的一步请求加载并显示首个 Banner 广告位。首次加载中隐藏会撤回自动显示，加载成功后可手动显示。后续刷新沿用当前视图的显隐状态。

- AdMob 初始化成功后在后台预加载已配置的激励视频、插屏和开屏广告，广告就绪后可直接展示。Banner 继续按需请求。

### Fixed

- 移除已被实际实现取代的“仅骨架、无构建处理器”旧说明；明确 UMP 年龄配置、展开 ID 独立并发重试、统一组间隔和释放后不可复用，MAX 构建处理器不读取独立 AdMob 配置。

- Banner 就绪和收益查询统一使用实际控制的首个配置 ID；对象未创建、已销毁或显示调用异常时仅记录警告并反馈失败，避免虚假显示成功。

- 补齐独立 AdMob 初始化、加载、展示、关闭、Banner 操作与收益日志。按 `[SDK][AD][AdMob]` 筛选，正常流程使用 Debug，失败使用 Warning。

- 修复 Android AdMob 初始化前设置静音导致 IllegalStateException：等待官方 SDK 初始化成功并核对取消状态后再应用静音配置。

- Android 和 iOS 构建通过 Google 的 `LoadInstance()` 复用项目已有的 `Resources/GoogleMobileAdsSettings.asset`，在原位置写入目标平台 App ID。多个 Resources 目录存在同名配置时，Nova 会列出冲突路径。

- 已收到的展示收益按原广告结算，退出页面销毁横幅也能计入当前渠道的收益批次。全屏缓存过期后，重新请求只由新一轮加载结果结算。

- 源码版使用广告基础包 1.2.5 和 Framework 0.7.11。iOS 按已启用渠道选取并写入最终的 Google App ID，两个启用渠道填写不同 ID 时会在导出前提示修正。

### Added

- Android Player 开启 Debug 日志后，开屏广告可通过 `AD_OBJ_PRICE` 查看原生对象中的金额或缺价原因。

- iOS Player 开启 Debug 日志后，开屏广告可通过 `[LoadedValueProbe] platform=iOS` 查看原生对象中的金额候选。

- 支持在 Android 或 iOS 测试设备上通过广告聚合打开 Google Ad Inspector。打开失败时可在 Unity 主线程获取 Google 的错误消息。

## [0.0.5] - 2026-06-15

### Changed
- 补发上次 release 后的包内变更，并对齐本轮 UPM 发布版本。

## [0.0.4] - 2026-06-10

### Changed
- 批量执行签名 UPM 重新发布，刷新包版本并对齐内网仓库分发批次。

---

## [0.0.3] - 2026-06-09

### Changed
- 刷新 AdMob 子包文档索引与接入说明，统一配置字段描述与文档结构。

## [0.0.2] - 2026-05-21

### Changed
- 包内结构调整与冗余资源优化。

---

## [0.0.1] - 2026-05-21

### Added
- 接入 Nova Framework UPM 包结构，补齐 `CHANGELOG.md` / `LICENSE.md` / `README.md` 三件套，纳入发版强制校验。
