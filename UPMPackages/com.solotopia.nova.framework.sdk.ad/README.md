# AdPlugin

> 包名：`com.solotopia.nova.framework.sdk.ad`
> 源码版本见 [package.json](package.json)。

广告聚合插件基类，调度 Rewarded / Interstitial / Banner / AppOpen / Native 格式（具体支持由渠道实现决定，当前 MAX 与独立 AdMob 支持前四种），内置多渠道调度、广告位状态机、重试与打点。

## 安装

在 **Nova → Open PlugPals → SDK** 的外网仓库选择 `com.solotopia.nova.framework.sdk.ad`。使用下列指定版本时，先确认外网仓库已显示该版本，再将它加入工程的 `Packages/manifest.json`。

```json
{
  "dependencies": {
    "com.solotopia.nova.framework.sdk.ad": "1.2.6"
  }
}
```

展示广告还需要安装并配置所选渠道。当前四格式渠道见 [MAX](README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.max` 包内 `README.md`） 与 [独立 AdMob](README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.admob` 包内 `README.md`），各自的官方外网依赖、安装条件与平台边界以渠道说明为准。`Native` 枚举存在不表示这两个渠道已实现原生广告展示。

## 当前行为

- MAX 和独立 AdMob 初始化成功后默认在后台预加载已配置的激励视频、插屏和开屏。业务查询就绪后可以直接播放缓存中的广告。 [全屏广告使用方式](./Nova/Doc/AdPlugin.md#启动预加载与直接展示)
- AdDemo 登录后的「广告调试器」可独立打开 Google Ad Inspector 或 MAX Mediation Debugger。项目也可通过 `TryOpenChannelDebugger` 在真机上打开已初始化的渠道调试器。[指定渠道调用](Nova/Doc/AdPlugin.md#显式选择广告渠道)
- Banner 由页面按需请求。调用 `await Nova.SDK.Get<AdPlugin>().RequestBannerAsync(ct: ct)` 后，MAX 或 AdMob 在加载成功时自动显示一个 Banner。加载期间可隐藏并保留缓存，也可销毁后重新请求。只加载可传 `autoShow: false`。 [调用示例](./Nova/Doc/AdPlugin.md#一次请求并显示-banner)
- Banner 首次显示重新选择当前就绪渠道，后台重试或取消等待后加载成功仍可显示。显示后固定实例归属，Hide 保留、Destroy 清除；具体类 `AdPlugin.TryShowBanner()` 可查询是否发出调用，无广告或显示失败记录 Warning，不代表曝光。详见 [Banner 控制](./Nova/Doc/AdPlugin.md)。

- 配置 `AdPluginConfig.RevenueReportCmdName=AdRevenueReport` 后，MAX 在 `TrackMaxAdIlrd` 派发时上报，独立 AdMob 按 Google 的 `OnAdPaid` 回调上报。自定义渠道通过 `AdChannelPluginBase.StartRevenueReport` 发送协议，通过 `RaiseRevenue` 或 `RaiseRevenueImmediately` 逐笔通知业务。
- IAA 协议类型为 `PbIAAReportData`、`PbNetIAAReportReq` 和 `PbNetIAAReportResp`，请求通过 `ad_channel` 与 `iaa` 传递数据，由 `Services/AdRevenueReportNetService.cs` 统一校验、构造并调用 `NetService.SendAsync`。
- `RevenueReportCmdName` 为空时兼容旧资产并跳过自动上报；`RevenuePaid` 仍只是 Unity 主线程业务通知，不代表网络上报已成功。实际发送采用应用 AES 加密的 Protobuf POST，参数和网络结果日志均为 Debug，协议、失败边界和排查顺序见[收益上报说明](./Nova/Doc/INDEX.md#广告收益上报-proto-协议层)。
- MAX Banner 后台协议与 ad_ilrd 共用一份渠道累计及存档（默认 5 次），在同一次派发中使用相同金额和最后一次回调的广告位。全部打点目标不可用时保留累计，协议同步等待；网络失败只记录警告。AdMob 尚无分析 ad_ilrd，显式复用渠道累计。非 Banner 不受阈值影响，ad_impression 仍逐次派发，详见[收益累计说明](./Nova/Doc/AdChannelPluginBase.md#广告收益上报)。
- `AdPlugin.RequestAsync` 并行请求已登记的渠道，首个成功就结束本次业务等待。其他渠道已发起的加载、后台重试和其他调用方的等待继续。基类组间并行、组内串行，末项失败后按配置间隔回到首项，成功后重置间隔。
- 同一条广告再次命中缓存，返回它的加载报价、网络、币种和附加属性副本。展示时按当前创意的加载报价比价，每笔实际收入通过收益事件通知。[请求与展示](Nova/Doc/AdPlugin.md#7-请求展示和渠道所有权)
- `ShowCompleted` 表示渠道 SDK 已回调 displayed，不代表广告已关闭或激励已完成；非 Banner 在关闭或展示失败后自动续杯。
- MAX 和 AdMob 的插屏、开屏在展示成功和正常关闭时均返回 `RewardGranted=true`。激励视频展示时为 `false`，关闭时按本次渠道奖励回调返回。展示失败时各格式均为 `false`。[事件取值表](Nova/Doc/AdPluginEvents.md#奖励资格与回调时点)
- `RaiseAdClosed` 保留原有签名，并提供带渠道附加属性的重载；MAX 全屏关闭埋点因此携带本次展示的 `nova_ad_impression_id`。
- 基类渠道的加载、展示、关闭和收益等业务事件统一回到 Unity 主线程；组状态、批次结算与 SDK Load / Ready / Show 统一主线程，纯收益打点保留 SDK 原线程即时上报。
- 读取广告国家码时，提供 `TryGetCountryCode` 扩展方法的 Framework 可直接读取本次运行已发布的值。需要等待渠道出值时使用 `IAdPlugin.GetCountryCodeAsync(...)`，默认最多等 5 秒。详见 [广告国家码用法](Nova/Doc/IAdPlugin.md#即时读取广告国家码)。
- `IAdPlugin.IsUserConsentSet()` 与 `HasUserConsent()` 提供广告隐私授权查询；必须组合判断，以区分“尚未设置”和“明确拒绝”。
- `IAdPlugin.WaitForPrivacyFlowAsync` 供启动页等待各渠道的隐私流程。MAX 处理自己的隐私等待，独立 AdMob 当前不发起 UMP，继承基类的立即完成行为。授权和广告就绪分别查询。

聚合插件初始化完成表示渠道列表与事件桥接已创建。`Events.InitResult` 转发单个渠道的初始化结果，展示前用 `IsReady` 确认可播状态。

正常生命周期由 SDKManager 每轮创建新聚合和新渠道；已释放 AdPlugin 不支持同对象再初始化，重复释放共享同一次清理结果。SDKManager 完整释放后开启新初始化轮时，业务需重新获取新 IAdPlugin / AdPlugin 并重订阅；重复等待组件缓存的 InitializeTask 不会重启 SDK。初始化 ct 仅关联尚未结束的渠道准备与初始化，成功后不长期控制该渠道的事件与业务等待。

需要固定渠道时，使用 `Nova.SDK.Get<AdPlugin>()` 的 `RequestChannelAsync`、`IsChannelReady`、`ShowChannelAsync` 和定向 Banner 入口；未就绪不会回退到其他渠道。原聚合接口仍自动选路，具体语义见 [指定渠道调用](Nova/Doc/AdPlugin.md#显式选择广告渠道)。

## 广告组配置

MAX的RVPlacementGroups、InterPlacementGroups、AppOpenPlacementGroups保持字符串List，每项是一组，项内用英文`,`或`|`分隔。`["A1,A2,A3", "B1"]`先请求A1和B1；旧`["A1","A2"]`是两个单ID组。统一等待配置在`ChannelConfigs.GroupRetryIntervalsSeconds`，默认`[2,4,8,16,32]`秒，只有整组失败才推进一次下标，到末尾循环；任意项成功归零，各组独立计时。没有加载模式选择。

基类渠道取消业务等待不取消原生加载或展示，全屏占用保持到真实关闭 / 展示失败或释放。原厂无回调时不自动超时切 ID。聚合 Request 自身能结束外层取消等待；Show 与隐私等待仅透传 ct，非基类自定义渠道须自行响应取消、结算释放等待并保证主线程事件和展示占用，详见[取消令牌边界](./Nova/Doc/AdPlugin.md#取消令牌的作用范围)。

独立 AdMob 在 Android / iOS Player 上支持激励、插屏、Banner 和开屏。全屏组会展开成独立的单 ID 组，各 ID 可以并行请求。激励和插屏按本次加载对象的单次美元价参与比价，缺价填 0，实际展示收益取 Google 的 `OnAdPaid` 回调。测试某一渠道时可显式传入 `AdChannelType.AdMob`。[定向请求和展示](Nova/Doc/AdPlugin.md#显式选择广告渠道)

## 文档

- [Nova/Doc/INDEX.md](./Nova/Doc/INDEX.md)
- [Nova/Doc/IAdPlugin.md](./Nova/Doc/IAdPlugin.md)
- [Nova/Doc/AdChannelPluginBase.md](./Nova/Doc/AdChannelPluginBase.md)
- [Nova/Doc/AdPlugin.md](./Nova/Doc/AdPlugin.md)
- [Nova/Doc/AdPluginConfig.md](./Nova/Doc/AdPluginConfig.md)
- [奖励资格与回调时点](./Nova/Doc/AdPluginEvents.md#奖励资格与回调时点)

## 维护

变更记录见 [CHANGELOG.md](./CHANGELOG.md)。日常变更写入 CHANGELOG 的 `[Unreleased]`，发版时由发布流程归入版本节；已发布历史保持不变。

## 跨包文档定位

本页链接相对于当前文件；独立包之间不假定相邻安装。先用 `UnityEditor.PackageManager.PackageInfo.GetAllRegisteredPackages()` 按下表精确包名查找，以该包的 `resolvedPath` 为根读取文档入口，再按包内相对链接进入目标。无 Editor 通道时使用当前有效 manifest 或解析工具给出的实际包位置。

| 包名 | 包内文档入口 | 本文引用的包内位置 |
|---|---|---|
| `com.solotopia.nova.framework` | `Docs/INDEX.md` | `Docs/Editor/Windows/PlugPalsWindow.md`<br>`Docs/Runtime/Modules/Network/NetService.md`<br>`Docs/Runtime/Modules/SDK/Definitions/Data.md`<br>`Docs/Runtime/Modules/SDK/Definitions/ISDKPlugin.md`<br>`Docs/Runtime/Modules/SDK/Definitions/ISDKPluginConfig.md`<br>`Docs/Runtime/Modules/SDK/Events/ObservableEvent.md`<br>`Scripts/Runtime/Modules/SDK/Plugins/Ad/IAdPlugin.cs`<br>`Scripts/Runtime/Modules/SDK/Plugins/Ad/IBannerControl.cs` |
| `com.solotopia.nova.framework.sdk.ad` | `Nova/Doc/INDEX.md` | `Sample AdDemo / README.md#先登录再操作广告` |
| `com.solotopia.nova.framework.sdk.admob` | `Nova/Doc/INDEX.md` | `Nova/Doc/AdMobAdPlugin.md`<br>`README.md` |
| `com.solotopia.nova.framework.sdk.max` | `Nova/Doc/INDEX.md` | `Nova/Doc/MaxAdPlugin.md`<br>`Nova/Doc/MaxAdPlugin.md#本地调用与回调日志`<br>`Nova/Scripts/Runtime/MaxAdPlugin.RV.cs`<br>`README.md` |

`Sample 名称 / 相对路径` 表示该包导入的示例内容；通过 Package Manager 和实际导入清单定位当前副本，再从其 README 进入。不要把开发仓源目录或某个版本的导入目录当作固定位置。
