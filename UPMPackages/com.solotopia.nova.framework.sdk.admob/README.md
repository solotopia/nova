# Nova Framework - SDK - AdMob

> 包名：`com.solotopia.nova.framework.sdk.admob`
> 当前版本：`0.0.5`

本包提供独立 Google AdMob 渠道配置与运行时适配，供 Nova 广告聚合插件创建和托管。当前源码实现 Google Mobile Ads SDK 初始化，以及 Rewarded、Interstitial、Banner、AppOpen 的原厂加载、展示、收入回调与真实 Ready 查询；暂不主动执行 UMP 更新、表单或请求许可检查。业务仍通过父包 `AdPlugin` / `IAdPlugin` 调用。

Android 和 iOS 的插屏、激励加载成功后，Nova 尝试从本次广告对象读取单次展示美元价格，将它填入 `AdLoadResult.Revenue` 供聚合比价。取不到时填 0，广告仍可展示。筛选 `AD_OBJ_PRICE` 看加载价，筛选 `原厂收益回调` 看 Google 在 `OnAdPaid` 提供的展示金额和精度。Banner 和开屏的加载价均为 0。[单位换算与同次广告对照](Nova/Doc/AdMobAdPlugin.md#插屏和激励的加载价格)

Google 报告展示收益时，Nova 保存当次金额、币种和广告位，并通过 `RevenuePaid` 逐笔通知业务。在渠道仍运行时，销毁 Banner 或重新加载同一广告位，已经收到的收益仍会结算。配置 `AdPluginConfig.RevenueReportCmdName=AdRevenueReport` 后，非 Banner 收益按笔发往后台，Banner 收益在本渠道统一累计，默认每 5 笔合并一次。当前 AdMob 没有独立的分析事件 `ad_ilrd`。[父包收益文档定位](README.md#跨包文档定位)

这些实现只在安装匹配官方 SDK 的 Android / iOS Player 中执行，不能据此认定 Unity 编译、原生构建或真机广告已经验收。

## 安装

使用源码版时，在 Unity Package Manager 选择 **Install package from disk…**，先选广告基础包 `com.solotopia.nova.framework.sdk.ad` 候选 `1.2.5` 的 `package.json`，再选本包的 `package.json`。已发布版本可在 **Nova → Open PlugPals → 内部云仓库** 按包名查找，需有该仓库的访问权限。源码版包含待发布修复。[包清单](package.json) · [变更记录](CHANGELOG.md)

当前 [package.json](package.json) 声明的直接依赖如下：

| 包 | 声明版本 |
|---|---|
| `com.solotopia.nova.framework` | `0.7.11` |
| `com.solotopia.nova.framework.sdk.ad` | `1.2.5` |
| `com.google.ads.mobile` | `11.7.0` |

最低 Unity 版本为 `6000.4.2f1`。已接入 Nova 的项目，在 OpenUPM（`https://package.openupm.com`）的 scopes 中加入 `com.google.ads.mobile`。首次安装 Framework `0.7.11` 的项目还需在 Nova 内部 registry 配置 `com.solotopia`，在 OpenUPM 保留 `com.coplaydev.unity-mcp`。Google Unity SDK `11.7.0` 会从 Unity 默认 registry 自动解析 `com.unity.external-dependency-manager` `2.1.1`。独立渠道可直接请求 Google 广告，原厂初始化及展示在 Android 或 iOS Player 中执行。[Google Unity 接入说明](https://developers.google.com/admob/unity/quick-start)

标准 Unity 3D 模板通过 Timeline 带入 Audio 模块。若项目自行裁剪了内置模块，须保留 `com.unity.modules.audio`，Framework 的振动依赖会使用它。

接入时在 ConfigWindow 的广告聚合渠道列表中保留一项启用的 `AdMobAdChannelConfig`，填写目标平台 App ID、所需格式的真实广告位 ID ，保存 ConfigMaster 并正式导出当前坐标的 ConfigRuntime。App ID 使用 `~`，广告位 ID 使用 `/`，两者不可混填；配置保存或导出成功不等于原厂初始化或广告可播。

业务通常通过 `IAdPlugin` 请求广告并由聚合选择渠道。需要单独验证 AdMob 时，通过具体的 `AdPlugin` 调用 `RequestChannelAsync`、`IsChannelReady` 和 `ShowChannelAsync`，三步都传 `AdChannelType.AdMob`。AdDemo 的渠道下拉框使用这组入口。[定向播放示例](Nova/Doc/AdMobAdPlugin.md#5-使用示例)

通过 `await Nova.SDK.Get<AdPlugin>().RequestBannerAsync(AdChannelType.AdMob, ct: ct)` 加载并显示配置中的首个 Banner。加载期间隐藏会保留缓存，销毁会结束请求。需要仅预加载时传 `autoShow: false`。[AdMob 渠道行为](Nova/Doc/AdMobAdPlugin.md)

## 广告组配置

本包使用 `sdk.ad` 的共享广告组解析器。`AdMobAdChannelConfig` 的 `RVPlacementGroups`、`InterPlacementGroups`、`AppOpenPlacementGroups` 每个列表项表示一组，项内用英文逗号 `,` 或竖线 `|` 分隔真实广告 ID。例如列表 `["A1,A2", "B1|B2"]` 表示两组；引号与方括号仅用于说明列表结构，Inspector 每项分别填写 `A1,A2` 和 `B1|B2`。示例 ID 需要替换成广告后台的真实 ID。

旧的单 ID 列表自然成为多个单 ID 组。空列表表示未配置对应格式；解析时 Trim 并过滤空项，同一格式内重复 ID、分号、中文逗号、顿号及 JSON 结构会报错，不会自动去重或猜测语法。`BannerPlacementIds` 仍是每项一个真实 ID 的列表，不支持分组表达式。

旧 `RVPlacementIds`、`InterPlacementIds`、`AppOpenPlacementIds` 访问器保留，每次按当前组顺序解析并返回展开后的真实 ID 快照；表达式无效时返回空列表。Unity 旧序列化字段通过 `FormerlySerializedAs` 迁移，新的 `*PlacementGroups` 访问器提供原始表达式的不可写视图。

父包的完整广告组调度契约为组间并行、组内串行，没有广告组选择模式。组内单个 ID 失败只推进后项；整组本轮全部失败后才使用 `AdPluginConfig.ChannelConfigs.GroupRetryIntervalsSeconds` 等待。全部渠道与格式共用同一间隔配置，各组独立维护下标；本组任意 ID 加载成功后归零，到末项后循环回首项。默认等待为 `2、4、8、16、32、2……` 秒；空列表或任意非有限正数使整个序列回退默认值。

当前 `AdMobAdPlugin` 读取兼容 `*PlacementIds` 快照，将全屏表达式展开后调用 `RegisterAdUnits`，每个真实 ID 实际注册为独立单 ID 组。业务请求时，各 ID 可以并行加载，各自失败后按共享间隔循环重试；原始表达式的组内串行拓扑没有保留，不能把上述完整组契约当作本渠道已经实现的 waterfall。详细契约见 [AdMobAdChannelConfig](./Nova/Doc/AdMobAdChannelConfig.md)，共享间隔见 [AdPluginConfig](README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/AdPluginConfig.md`）。

Android 构建从已导出的独立 AdMob 渠道配置读取 App ID。iOS 根据本次启用的独立 AdMob 和 MAX 渠道确定 Google App ID，写入 `GoogleMobileAdsSettings.asset`，并在导出结束时写入 `Info.plist` 的 `GADApplicationIdentifier`。双渠道都填写了 iOS App ID 时，两处必须一致，否则构建会提示修正。只启用 MAX 且已安装本包时，使用 MAX 配置中的有效 ID。[构建配置写入](Nova/Doc/AdMobAdPlugin.md#4-构建配置写入)

配置可以放在项目 `Assets` 下任意 `Resources` 目录的第一层。Nova 和 Google 的构建处理器通过同一个 `LoadInstance()` 读取它。Google 另会在构建前按需生成 `Assets/GoogleMobileAds/link.xml`。看到这个 XML 时，可以按文件名区分裁剪规则和广告配置。[配置位置、重复资产与裁剪规则](Nova/Doc/AdMobAdPlugin.md#4-构建配置写入)

渠道每个实例只承担一轮生命周期；释放时注销准确订阅、取消本轮等待并销毁本渠道原厂广告对象，重复释放复用同一次清理结果，不重置原厂全局隐私状态。同一 `AdPlugin` / `AdMobAdPlugin` 释放后不重新初始化，SDKManager 完整释放后，新的初始化周期创建新的聚合插件和渠道实例。本渠道暂不编排 UMP 隐私流程，真实填充、展示、奖励与收入仍须设备和厂商证据。

独立 AdMob 不提供国家码或通用授权 bool；单独使用本渠道时，聚合国家码等待按配置超时返回空字符串，授权查询保持不支持查询的默认 false。插屏和开屏成功展示与正常关闭时，`RewardGranted` 均为 `true`。激励视频的奖励资格在关闭时按本次 Google 奖励回调给出。业务显式请求和展示开屏广告。[运行文档](./Nova/Doc/AdMobAdPlugin.md)

运行时日志统一使用 `[SDK][AD][AdMob]`，可在设备控制台按这段文字筛选。带有 AdMob 专属标签的 Framework 版本也可在 RuntimeDebugger 选择 `SDK → AD → AdMob`。初始化、加载、展示、关闭、Banner 操作及收益明细使用 Debug，失败使用 Warning。Player 须启用相应日志级别。[日志与 Tag 筛选](Nova/Doc/AdMobAdPlugin.md#日志与-tag-筛选)

## 维护

详细入口见 [包内文档索引](./Nova/Doc/INDEX.md)，变更记录见 [CHANGELOG.md](./CHANGELOG.md)。日常变更写入 `[Unreleased]`；正式发版时生成对应版本节，发布脚本会检查变更记录。

## 跨包文档定位

本页链接相对于当前文件；独立包之间不假定相邻安装。先用 `UnityEditor.PackageManager.PackageInfo.GetAllRegisteredPackages()` 按下表精确包名查找，以该包的 `resolvedPath` 为根读取文档入口，再按包内相对链接进入目标。无 Editor 通道时使用当前有效 manifest 或解析工具给出的实际包位置。

| 包名 | 包内文档入口 | 本文引用的包内位置 |
|---|---|---|
| `com.solotopia.nova.framework` | `Docs/INDEX.md` | `Docs/Editor/Windows/PlugPalsWindow.md` |
| `com.solotopia.nova.framework.sdk.ad` | `Nova/Doc/INDEX.md` | `Nova/Doc/AdPlugin.md#显式选择广告渠道`<br>`Nova/Doc/AdChannelPluginBase.md`<br>`Nova/Doc/AdPluginConfig.md`<br>`Nova/Doc/AdPluginConfig.md#4-关键字段表`<br>`Nova/Doc/AdPluginEvents.md#11-使用示例`<br>`Nova/Doc/INDEX.md#广告收益上报-proto-协议层` |
| `com.solotopia.nova.framework.sdk.max` | `Nova/Doc/INDEX.md` | `Nova/Doc/MaxAdPluginBuildProcessor.md` |
