# Nova Framework - SDK - AdMob 文档索引

> 本包提供独立 Google AdMob 配置与渠道适配层，基于父包 `com.solotopia.nova.framework.sdk.ad` 的 `AdChannelPluginBase` 建立类型与配置对应关系，复用聚合公开接口。
> 当前源码接入官方 SDK 初始化、四格式广告位注册与加载/展示/真实 Ready 查询，暂不主动执行 UMP 流程；仅安装匹配官方 SDK 后在 Android / iOS Player 执行。这些源码事实不代表已完成 Unity 编译、原生构建或真机广告验收。

## 业务侧公开 API

| 类型 | 说明 | 文档 |
|---|---|---|
| `AdMobAdPlugin` | 独立 AdMob 渠道，声明 `Channel=AdMob`；源码实现官方初始化和 Rewarded / Interstitial / Banner / AppOpen 适配，暂不主动执行 UMP | [AdMobAdPlugin.md](./AdMobAdPlugin.md) |
| `AdMobAdChannelConfig` | AdMob 配置，承载 Android / iOS App ID、Rewarded / Inter / AppOpen 广告组及 Banner 单 ID 列表 | [AdMobAdChannelConfig.md](./AdMobAdChannelConfig.md) |
| `AdMobAdPluginBuildProcessor` | 选择当前启用渠道的 Google App ID，校验 iOS 双渠道配置并写入最终 `Info.plist` | [构建配置写入](./AdMobAdPlugin.md#4-构建配置写入) |

## 按任务查阅

| 要做的事 | 入口 |
|---|---|
| 安装独立 AdMob 和 Google Unity SDK | [包版本、安装入口与依赖](../../README.md#安装) |
| 填写 App ID 和广告位，理解全屏 ID 的并行请求 | [渠道配置字段](AdMobAdChannelConfig.md#2-配置字段) · [注册与重试](AdMobAdChannelConfig.md#3-契约行为) |
| 移动 Settings 或排查重复生成的文件 | [Settings 的 Resources 路径与原厂 link.xml](AdMobAdPlugin.md#4-构建配置写入) |
| 查看 AdMob 启动预加载，直接展示已就绪的插屏 | [定向插屏示例](AdMobAdPlugin.md#5-使用示例) |
| 根据设备日志排查格式不匹配、No fill 或 403 | [加载失败时看原厂消息](AdMobAdPlugin.md#加载失败时看原厂消息) |
| 核对单次美元、eCPM 和 Google 展示收益 | [单位换算与同次广告日志](AdMobAdPlugin.md#插屏和激励的加载价格) |

## 当前状态

- `InitChannelSDKAsync(IAdChannelConfig, CancellationToken)` 是受保护的初始化钩子，直接等待 `MobileAds.Initialize` 成功回调，再应用静音配置并注册四格式真实 ID；业务不直接调用。本渠道暂不执行 UMP 更新、表单或请求许可检查。Editor / 非移动平台仍报告渠道初始化失败。
- `AdPlugin` 按 `IAdChannelConfig.PluginType` 创建启用的 AdMob 渠道。初始化成功后默认预加载已配置的激励视频、插屏和开屏，Banner 由业务按需请求。全屏 Ready 核对 `CanShowAd()` 与缓存有效期，Banner 核对当前已加载对象。没有有效广告位或未完成填充时，AdMob 对应格式仍未就绪。
- 配置可被序列化、扫描和解析；ConfigWindow 保存、导出或聚合 SDK 生命周期就绪不等于原厂 AdMob SDK 初始化或广告可播。当前不主动编排 UMP，也不据此声称用户允许个性化广告，通用授权 bool 查询仍不支持；真实填充、展示、奖励与收入需另取设备和厂商证据。
- 当前渠道会保留原厂已经回调的收益，销毁 Banner 或更换同广告位的视图后仍逐笔发出 `RevenuePaid`。配置 `AdPluginConfig.RevenueReportCmdName=AdRevenueReport` 后，Banner 共用渠道累计和存档，其他格式按次发送。当前尚无独立分析事件 `ad_ilrd`。[原厂回调与上报](AdMobAdPlugin.md#插屏和激励的加载价格) · [父包协议文档定位](../../README.md#跨包文档定位)
- 当前包依赖官方 Google Unity SDK `11.7.0` 和广告基础包 `1.2.5`。iOS 根据本次启用的渠道确定 Google App ID，在预处理写 Google Settings，在导出结束时写 `Info.plist`。Framework 版本、安装入口和 registry 见[安装说明](../../README.md#安装)。
- 全屏配置仍遵循共享解析规则：List 每项一组，项内英文逗号与竖线同义；完整组契约为组间并行、组内串行，无广告组选择模式。当前 AdMob 初始化读取兼容 `*PlacementIds` 快照，将表达式展开后调用 `RegisterAdUnits`，每个真实 ID 注册为独立单 ID 组，各 ID 可以并行加载并各自使用共享循环间隔。没有调用 `RegisterAdGroups` 保留原组拓扑，因此不能把 MAX 的组内串行行为套到本渠道；某格式表达式无效时该格式快照为空，不注册广告位。
- `TagForUnderAgeOfConsent` 保留以兼容旧配置，当前不执行 UMP，因此该字段暂不生效；标准 Banner 的显示、隐藏、销毁与位置只控制配置首个 ID。每个渠道实例只承担一轮生命周期，释放准确退订并收回本渠道原厂对象；重复释放共享同次结果，释放后的聚合和渠道不重新初始化，SDKManager 完整释放后，新的初始化周期创建新的聚合插件和渠道实例。
- Android 和 iOS 的插屏、激励在加载成功时将当前广告的单次美元价格交给聚合比价，缺价填 0。Banner 和开屏的加载收益为 0。展示实收由原厂 `OnAdPaid` 提供。
- 国家码继承空字符串。MAX Google adapter 与独立 AdMob SDK 的安装和配置边界见 [README](../../README.md#安装)。

## 相关

- 在移动端 Debug 日志中用 `AD_OBJ_PRICE` 查加载价或缺价原因，用 `原厂收益回调` 查展示收益。按 `format`、`placement` 和 `loadTicks` 核对同一次加载。[筛选命令](AdMobAdPlugin.md#日志与-tag-筛选)
- [AdMobAdPlugin.md](./AdMobAdPlugin.md) — AdMob 渠道适配与运行边界
- [AdMobAdChannelConfig.md](./AdMobAdChannelConfig.md) — AdMob 渠道配置与兼容访问器
- [AdPluginConfig.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/AdPluginConfig.md`） — 广告聚合配置与共享重试间隔
- [AdChannelPluginBase.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/AdChannelPluginBase.md`） — 已注册渠道的公共运行时契约
- [MaxAdPluginBuildProcessor.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.max` 包内 `Nova/Doc/MaxAdPluginBuildProcessor.md`） — MAX 配置的 AdMob App ID 构建注入
- [README.md](../../README.md) — 安装、依赖声明与当前能力边界
