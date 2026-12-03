# IAdPlugin

**类签名**：`public interface IAdPlugin : ISDKPlugin, IBannerControl`  
**命名空间**：`NovaFramework.Runtime`

IAA 广告主接口。用 `IsReady` 查询全屏广告是否就绪，已有缓存时可直接调用 `ShowAsync`。需要按需加载时调用 `RequestAsync`。Banner 通过 `IBannerControl` 控制，也可以用广告聚合包具体类的 `RequestBannerAsync` 一次加载并显示。 [Banner 控制](IBannerControl.md)

## 当前公开 API

```csharp
public interface IAdPlugin : ISDKPlugin, IBannerControl
{
    bool IsAdPlaying(AdFormat format);
    bool IsUserConsentSet();
    bool HasUserConsent();
    UniTask WaitForPrivacyFlowAsync(CancellationToken ct = default);
    UniTask<string> GetCountryCodeAsync(CancellationToken ct = default);
    UniTask<AdLoadResult> RequestAsync(AdFormat format, Dictionary<string, object> customProps = null, CancellationToken ct = default);
    bool IsReady(AdFormat format);
    UniTask ShowAsync(AdFormat format, Dictionary<string, object> customProps = null, CancellationToken ct = default);
}
```

## 即时读取广告国家码

项目需要马上取值时，先找已注册的广告插件，再读它本次运行最近一次发布的国家码。

```csharp
using NovaFramework.Runtime;

// 在项目的业务方法内调用。
if (Nova.SDK.TryGet<IAdPlugin>(out var ad) && ad.TryGetCountryCode(out string countryCode))
{
    // 使用渠道已发布的值，例如 "JP"。
}
```

`TryGetCountryCode` 是 Framework 提供的扩展方法。它只读插件内存，渠道尚未发布有效值时立即返回 `false` 和空字符串。后续调用能读到最新发布的值，插件释放时清空。读取不会触发渠道刷新，渠道也未提供这个值的采集时间或有效期。该值表示广告渠道判断的地区。[TryGetCountryCode 实现](../../../../../../Scripts/Runtime/Modules/SDK/Plugins/Ad/AdPluginExtensions.cs)

接入 Nova 广告聚合即可复用已有发布逻辑。自定义广告插件可继承 `SDKPluginBase`，将规范化后的值发布到 `SDKDataKeys.AdCountryCode`。旧项目可继续使用 `GetCountryCodeAsync(ct)` 等待渠道发布。Nova 广告聚合默认最多等 5 秒，超时返回空字符串，调用方取消会向上传播。配置为 0 时异步接口直接返回空字符串。

## 关键语义

- Nova 广告聚合接入 MAX 和独立 AdMob 时，各渠道初始化成功后会预加载已配置的激励视频、插屏和开屏。业务展示前查询就绪，Banner 由页面按需请求。其他广告渠道的启动策略由各自实现决定。 [定位广告聚合包](../../INDEX.md#sdk--kit-包文档发现)（`com.solotopia.nova.framework.sdk.ad` 的 `Nova/Doc/AdPlugin.md#启动预加载与直接展示`）
- `RequestAsync()` 的具体调度由实现负责；当前广告聚合实现并行请求已注册渠道，不支持该格式的渠道返回失败。渠道内广告组、重试和缓存策略由广告包文档维护。
- `RequestAsync()` 在首个渠道成功或全部渠道失败时完成。首个成功后，聚合层会收回本次业务等待，其他渠道仍能完成原厂加载和重试，供后续请求使用。调用方可以取消自己的等待。
- `ShowAsync()` 发起展示前应先查询 `IsReady()`。开启竞价时，聚合层选择当前可播创意中加载报价最高的渠道。上一条曝光的实收按笔通知业务。关闭竞价时，按配置顺序选择首个就绪渠道。没有就绪渠道时会记录警告并跳过展示。
- Ready 是当前缓存状态快照，不保证稍后展示成功；当前聚合的 `IsAdPlaying(format)` 查询任意渠道是否占用，业务取消等待不会自行清除原生播放状态。
- Banner 的显示、隐藏、销毁与位置更新不走 `ShowAsync()`，而是走 `IBannerControl`。
- `IsUserConsentSet()` 表示用户是否已经作出广告隐私授权决定；只有它为 `true` 时，`HasUserConsent()` 的结果才表示明确同意或拒绝。
- 尚未设置、没有支持查询的渠道以及明确拒绝时，`HasUserConsent()` 都返回 `false`。
- `WaitForPrivacyFlowAsync()` 等待渠道初始化期间触发的隐私流程结束，不保证一定获得个性化同意，也不表示广告已就绪。调用前应先等待 `Nova.SDK.InitializeTask` 或确认广告插件已创建；等待与取消能力须按实际渠道实现核对。

`ShowAsync()` 返回 `UniTask`，不返回广告结果；展示、关闭和奖励通知由具体广告实现的事件 API 提供。业务取消只结束实现支持的本地等待，不能据此推断原生广告已关闭。

当前聚合的全屏占用跨格式互斥：已有全屏广告时新展示发布 `ShowFailed` 的 `Busy(-12)` 并正常返回。`ShowCompleted` 表示原厂 displayed 成功，`AdClosed` 才是关闭终态；激励资格须以渠道奖励回调为准，不能以 `ShowAsync` 返回或 displayed 通知直接发奖。广告收益业务事件、分析打点和后台收益协议也有各自入口，不能由一次展示调用完成推断它们均已成功。

MAX 与 AdMob 的插屏、开屏在成功展示和正常关闭时都返回 `RewardGranted=true`、`UserCompleted=false`。激励视频展示时两者为 `false`，关闭时两者取本次渠道奖励回调状态。三种格式展示失败时，`RewardGranted` 均为 `false`。

本接口继承的初始化与释放契约不统一规定对象可再次初始化。每个实现的复用条件、事件清理和取消边界由对应包声明；业务通过 SDKManager 获取和使用插件，整体释放交给其所有者。

`customProps` 默认 null，由广告实现传给渠道和统计入口，不表示所有厂商会接收同一类型全集。当前聚合发布国家码前去除首尾空白、转换为大写，并跳过空值和 `IV`。

## 关联文档

- [IBannerControl.md](IBannerControl.md)
- [AdLoadEvent.md](AdLoadEvent.md)
- [../../Definitions/Data.md](../../Definitions/Data.md)
