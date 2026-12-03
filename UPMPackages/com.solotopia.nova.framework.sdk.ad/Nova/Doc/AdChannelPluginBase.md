# AdChannelPluginBase

**类签名**：`public abstract partial class AdChannelPluginBase : IAdInternalPlugin, IAdChannelLifecycle`
**命名空间**：`NovaFramework.SDK.AdPlugin.Runtime`
**源码目录**：[Nova/Scripts/Runtime/AdChannelPluginBase/](../Scripts/Runtime/AdChannelPluginBase/)

广告渠道共享基类，封装广告组加载、真实 Ready 查询、收益候选选择、展示生命周期、七类事件和通用打点。具体渠道负责初始化原厂 SDK，以及单个真实广告位的 Load / Ready / Show 调用；业务通过聚合层 `IAdPlugin` 使用广告，不传组 ID 或广告位 ID。

全屏广告默认组间并行、组内串行，无额外模式开关。注册了哪些格式的槽位，就具备哪些格式的调度能力；实际可用性还取决于配置校验、渠道初始化和原厂 Ready。

---

## §2 文件表

| 文件 | 职责 |
|---|---|
| `AdChannelPluginBase.cs` | 公开 API、初始化与释放模板、Ready 查询、展示入口及 Banner 默认实现 |
| `AdChannelPluginBase.Visitors.cs` | 渠道全局配置、组与槽位集合、请求批次、生命周期及回调队列字段 |
| `AdChannelPluginBase.Definitions.cs` | `AdUnit`、`AdGroup`、`RequestBatch`、状态枚举、展示占用和 `AdUnitOptions` |
| `AdChannelPluginBase.Groups.cs` | 组注册、轮次观察、组内推进、循环间隔重试及原厂缓存替换 |
| `AdGroupConfigParser.cs` | 组表达式解析、校验及与源配置隔离的深只读计划 |
| `AdChannelPluginBase.Methods.cs` | 单 ID 注册入口、真实 Ready 候选、原厂调用异常处理及展示收尾 |
| `AdChannelPluginBase.Threading.cs` | 回调快照、Unity 主线程 FIFO 队列和即时收益入口 |
| `AdChannelPluginBase.Track.cs` | `Raise*` 入口、通用打点、属性合并和 Banner 累计持久化 |
| `AdChannelPluginBase.RevenueReport.cs` | 收益回调后的 收益上报调度、生命周期取消和结果日志 |
| `Services/AdRevenueReportNetService.cs` | 收益请求参数校验、`PbNetIAAReportReq` 构造和 `NetService` 发送 |
| `AdChannelConfigList.cs` | 渠道配置列表、全局开关和共享重试间隔配置 |

所有文件均位于上述源码目录。

---

## §3 继承关系

~~~mermaid
classDiagram
    IBannerControl <|-- IAdInternalPlugin
    IAdInternalPlugin <|-- AdChannelPluginBase
    IAdChannelLifecycle <|-- AdChannelPluginBase
    AdChannelPluginBase <|-- MaxAdPlugin
~~~

`IAdInternalPlugin` 继承 `IBannerControl`。广告聚合插件 `AdPlugin` 负责创建和管理渠道，并选择本次显示哪一个 Banner。MAX 和 AdMob 共用本基类的显隐、刷新恢复和销毁流程，分别对接各自 SDK 的视图与事件。

---

## §4 关键字段与嵌套类型

### 渠道字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `m_AdGroups` | `Dictionary<AdFormat, List<AdGroup>>` | 按格式保存广告组，注册顺序用于同收益候选排序 |
| `m_AdUnits` | `Dictionary<AdFormat, List<AdUnit>>` | 按格式保存所有真实广告位槽位 |
| `m_AdUnitsById` | `ConcurrentDictionary<string, AdUnit>` | 按真实广告位查找同一槽位，使后台 Banner 通知可在入队前记住原轮次 |
| `m_PendingBatches` | `List<RequestBatch>` | 尚未完成的业务请求，各批次独立观察组轮次 |
| `m_AdConfigFailures` | `Dictionary<AdFormat, string>` | 格式配置错误；该格式不再进入 Load / Ready / Show 调度 |
| `m_ActiveAdShow` | `ActiveAdShow` | 本渠道三种全屏格式共用的展示占用 |
| `m_ChannelLifetimeCts` | `CancellationTokenSource` | 渠道托管生命周期；释放时取消 |
| `m_IsDisposed` | `bool` | 释放门，阻止新请求、旧回调和旧等待重新推进 |
| `m_ChannelDisposeCompletion` | `UniTaskCompletionSource` | 共享释放结果；重复调用等待同一次清理完成 |
| `m_AdCallbackQueue` | `Queue<Action>` | SDK 回调进入 Unity 主线程的 FIFO 队列 |
| `m_AdCallbackGeneration` | `int` | 释放时失效已排队动作的版本号 |
| `m_TrackPlugins` | `IReadOnlyList<ITrackPlugin>` | 初始化时从 `SDKComponent.GetAll<ITrackPlugin>()` 缓存的通用打点目标 |
| `m_BannerIlrdPersistManager` | `IFileFragmentManager` | 初始化时获取，累计回调复用，释放时清除 |
| `m_RevenueReportCmdName` | `string` | 广告收益上报 NetworkCmd 名称；为空时跳过自动上报 |
| `m_RevenueReportNetService` | `AdRevenueReportNetService` | 统一构造并发送广告收益上报请求 |

### 配置与派生类属性

| 属性 | 可见性 | 默认值 / 行为 |
|---|---|---|
| `EnableBidding` | internal | `true`；聚合层开启后按渠道收益选择，否则按渠道配置顺序；渠道内仍按最高收益选择槽位 |
| `BannerIlrdInterval` | protected internal | `5`；MAX 的 ad_ilrd 与后台收益协议共用一份渠道累计及存档；小于等于 0 时停止累计上传并清除批次 |
| `MuteAd` | protected internal | `false`；渠道初始化时向原厂应用静音设置 |
| `GroupRetryIntervalsSeconds` | internal | `[2, 4, 8, 16, 32]` 秒；所有组使用同一配置序列，各组独立推进下标 |
| `IsChannelInitialized` | protected virtual | 默认 `true`；具备异步原厂初始化的渠道应重写，以真实成功结果开放加载 |
| `IsDisposed` | protected | 渠道是否已释放 |
| `ChannelLifetimeToken` | protected | 渠道生命周期令牌；不表示原厂提供了 CancelLoad / CancelShow |

ApplyGlobalConfig 在主线程执行；空配置或已释放渠道会忽略，其余调用会写入开关并复制有效间隔数组，正常由聚合在初始化前调用。运行中的渠道与后续配置编辑隔离。源列表为空，或任意间隔不是有限正数时，整个序列回退默认值，配置细节见 [AdPluginConfig.md](./AdPluginConfig.md)。

### 组、槽位和请求批次

| 类型 | 主要字段 | 含义 |
|---|---|---|
| `AdGroup` | `Format`、`Units`、`State`、`ActiveUnitIndex` | 一种格式中的有序广告位组，当前项可以是加载项、缓存项或展示项 |
| `AdGroup` | `RoundId` | 当前托管轮次，用于匹配业务观察、计时器和排队动作；不是原厂请求 token |
| `AdGroup` | `RetryIntervalIndex`、`RetryCancellation` | 下一次整组失败所用的间隔下标，以及本组当前等待任务 |
| `AdGroup` | `LastFailure`、`Reason`、`RequestCustomProps` | 当前轮最近失败、启动原因和属性快照 |
| `AdUnit` | `PlacementId`、`Format`、`Group`、`State` | 唯一真实广告位及所属组、格式和槽位状态 |
| `AdUnit` | `Revenue`、`CachedLoadResult` | 当前创意的单次展示美元报价及完整加载快照。消费或失效时一同清除 |
| `AdUnit` | `LoadTerminalReceived`、`LastErrorMessage` | 当前加载终态是否已收到，以及最近失败说明 |
| `AdUnit` | `LastReason`、`RequestCustomProps`、`ShowCustomProps` | 单次请求与展示打点使用的属性 |
| `AdUnit` | `RewardGranted` | 收益到达标记；不用于推导业务 `AdResult.RewardGranted` |
| `RequestBatch` | `Tcs`、`PendingRounds`、`LastFailure`、`Registration` | 单次 `RequestAsync` 的完成源、待观察组轮次、最近失败和取消注册 |
| `ActiveAdShow` | `Format`、`PlacementId`、`Displayed` | 当前全屏占用及首次 displayed 防重状态 |

`AdUnitState` 为 `Idle / Loading / Ready / Showing`；`AdGroupState` 另有 `WaitingRetry`。重试计数和等待属于广告组，旧逐广告重试字段与最大重试次数配置已删除。

---

## §5 完整公开 API 与派生类入口

以下签名均来自当前基类；非 virtual 模板方法由基类统一实现。

### 初始化、配置与释放

~~~csharp
public abstract string Name { get; }
public abstract AdChannelType Channel { get; }

public void ApplyGlobalConfig(AdChannelConfigList globals);
public void ApplyGlobalConfig(AdChannelConfigList globals, string revenueReportCmdName);
public UniTask InitializeAsync(IAdChannelConfig config, CancellationToken ct);
public UniTask DisposeAsync(CancellationToken ct);

protected abstract UniTask InitChannelSDKAsync(IAdChannelConfig config, CancellationToken ct);
protected virtual UniTask DisposeChannelSDKAsync(CancellationToken ct);
protected virtual bool IsChannelInitialized { get; }
protected internal virtual bool TryOpenDebugger(Action<string> onError);
protected bool IsDisposed { get; }
protected CancellationToken ChannelLifetimeToken { get; }
~~~

- `Name` 写入 `nova_ad_channel`，也用于渠道日志和 Banner 存储键；`Channel` 返回实际渠道枚举。
- 支持原厂调试器的渠道可重写 `TryOpenDebugger`。聚合收到该渠道成功的初始化结果后才会派发。已向原厂发出打开请求时返回 `true`，基类默认返回 `false`。原厂异步错误应在 Unity 主线程传给可选的 `onError`。
- 聚合层在构造成功后先登记释放所有权，再应用全局配置、桥接七类事件、登记业务渠道，最后启动一次渠道初始化。
- InitializeAsync 在 Unity 主线程缓存存储接口与打点插件，将调用方令牌和渠道生命周期链接后传给 InitChannelSDKAsync。该局部链接在方法退出时释放，不把成功初始化后的原调用方令牌长期绑定到渠道；聚合准备流程在返回后还会检查初始化取消。
- 派生类负责注册槽位、原厂事件和 SDK 初始化。按真实原厂结果开放 `IsChannelInitialized`，并调用 `RaiseInitResult`。需要启动预加载的渠道在初始化成功后调用 `RaiseInitResultAndPreloadFullscreen(ct)`，依次将成功通知和全屏首轮请求加入主线程队列。请求使用已注册且有效的格式，填充不阻塞初始化，渠道释放会取消排队动作和加载等待。当前 MAX 和独立 AdMob 使用该入口。
- `DisposeAsync` 首次调用先保存共享完成源，再关闭入口、失效回调队列、取消渠道生命周期及组等待与业务批次，以 `CancellationToken.None` 调用原厂清理，最后在主线程清除状态、引用和事件。原厂清理不因调用方令牌已取消而跳过；重复调用等待同一次清理，清理失败时观察到同一异常。单阶段取消或原厂清理失败仍继续后续必要清理。
- 基类实现可选接口 IAdChannelLifecycle，MAX、AdMob 等派生类自动具备该契约，原有模板方法签名保持不变。聚合层先等待准备与初始化方法退出，再调用渠道释放；派生初始化必须响应取消，且不能反向等待所属聚合插件的释放任务。
- 已释放的基类渠道不可再次 Initialize，聚合本身也不支持释放后同对象再初始化。SDKManager 新一轮创建新聚合和新渠道，每个新渠道仍只初始化一次；业务重新获取聚合并建立订阅。直接重复初始化一个尚未释放的实例没有统一幂等门，不应绕过聚合所有权调用。

### 注册与配置错误

~~~csharp
protected void RegisterAdGroups(AdFormat format, IReadOnlyList<string> groupExpressions);
protected IReadOnlyList<string> GetRegisteredPlacementIds(AdFormat format);
protected void RegisterAdConfigFailure(AdFormat format, string message);

protected void RegisterAdUnits(AdFormat format, IReadOnlyList<AdUnitOptions> options);

public readonly struct AdUnitOptions
{
    public readonly string PlacementId;
    public AdUnitOptions(string placementId);
}
~~~

`RegisterAdGroups` 先解析并校验整份计划，再累加组与槽位；一份计划失败不会只注册其中一部分。表达式规则与跨格式冲突见 §9。`RegisterAdConfigFailure` 可供渠道完整配置校验器记录格式错误。`GetRegisteredPlacementIds` 返回按组序及组内顺序展开的只读快照，未配置、配置无效或已释放时为空。

配置注册属于初始化阶段，不能当作运行时热替换协议。登记格式失败会阻止后续新请求，但不会主动删除旧槽位、终止在途原厂加载或结算既有观察批次；已开始的一轮不保证因后来修改配置而自动退出。需要另一份拓扑时应沿完整生命周期创建新渠道。

`RegisterAdUnits` 保留既有调用签名，每个真实 ID 注册为一个独立单 ID 组，并累加到已有注册；空 ID 或已注册 ID 会 Warning 后跳过。该入口不拆字符串，避免改写外部渠道的真实 ID。单 ID 组首次请求仍并行，失败后使用统一组间隔序列。

### 渠道配置、类型绑定与共享解析器

以下类型同属 `NovaFramework.SDK.AdPlugin.Runtime`，源码分别位于 `Interfaces/`、`Types/` 和 `AdChannelPluginBase/AdGroupConfigParser.cs`。

| 类型 / 成员 | 当前契约 |
|---|---|
| `IAdChannelConfig.Channel` | `AdChannelType`，渠道标识 |
| `IAdChannelConfig.PluginType` | `Type`，聚合层实际创建的渠道类型 |
| `IAdChannelConfig.Enabled` | `bool`，是否启用该配置 |
| `RVPlacementIds` / `InterPlacementIds` / `BannerPlacementIds` / `AppOpenPlacementIds` | `IReadOnlyList<string>`，真实广告 ID；不应把含分隔符的组表达式传给原厂 |
| `AdChannelType` | `MAX=0`、`AdMob=1`、`IronSource=2`；枚举存在不表示已有可用渠道实现 |
| `AdChannelAttribute.ConfigType` | `Type`，声明插件对应的配置类型；构造器为 `AdChannelAttribute(Type configType)` |

当前 MAX / AdMob 配置额外提供三类全屏的 PlacementGroups 原始表达式；这些属性不在 IAdChannelConfig 上，旧 PlacementIds 访问器返回解析后的真实 ID 快照。MAX 按表达式调用 RegisterAdGroups，当前 AdMob 展开后调用 RegisterAdUnits，实际是多个独立单 ID 组。Banner 继续使用真实 ID 列表。创建渠道按配置的 `PluginType` 执行，当前运行时不会依靠 `AdChannelAttribute` 扫描、发现或查找配置；该特性只声明类型关联，也不执行配置类型合法性校验。

IAdInternalPlugin : IBannerControl 供聚合层调度渠道，不继承 ISDKPlugin；业务优先使用 IAdPlugin。它声明 Channel、用户身份 / 国家码 / 隐私方法、GetMaxRevenue、RequestAsync、IsReady、ShowAsync 和下文七类 C# 事件。IAdChannelLifecycle 是独立可选接口，声明 InitializeAsync(IAdChannelConfig, CancellationToken) 与 DisposeAsync(CancellationToken)；基类已实现，但不能从旧内部接口推断任意自定义渠道都具备生命周期。未实现它的旧渠道不自动初始化，释放时仅在实现 IDisposable 时同步兜底，否则资源由渠道自行管理。

直接实现旧接口的渠道不会自动获得基类广告组、真实 Ready、回调排队或展示占用。聚合事件桥接直接转发原事件线程；其 Show 与隐私等待只透传业务 ct，自定义渠道应自行响应取消并在释放时结束等待，详见[聚合取消边界](./AdPlugin.md#取消令牌的作用范围)。

~~~csharp
public static AdGroupPlanValidationResult Parse(AdFormat format, IReadOnlyList<string> groupExpressions);

public sealed class AdGroupPlanValidationResult
{
    public IReadOnlyList<IReadOnlyList<string>> Groups { get; }
    public IReadOnlyList<string> EffectivePlacementIds { get; }
    public IReadOnlyList<string> Errors { get; }
    public IReadOnlyList<string> Warnings { get; }
    public bool IsValid { get; }
    public AdGroupPlanValidationResult(IReadOnlyList<IReadOnlyList<string>> groups, IReadOnlyList<string> effectivePlacementIds, IReadOnlyList<string> errors, IReadOnlyList<string> warnings);
}
~~~

`Parse` 属于 `AdGroupConfigParser`，不调用原厂或缓存可编辑配置。`Groups` 按组及尝试顺序保存 ID，`EffectivePlacementIds` 按同序展开且不去重；`Errors` 阻止注册，`Warnings` 只诊断，`IsValid` 等于没有错误。未配置格式是合法空计划。无效计划仍可能保留已识别拓扑，必须先检查 `IsValid`。构造器深复制并包装所有集合，空输入转为空只读集合；它不会重新执行解析或完整配置校验。

### 请求、Ready 与展示

~~~csharp
public UniTask<AdLoadResult> RequestAsync(AdFormat format, AdRequestReason reason = AdRequestReason.Auto, Dictionary<string, object> customProps = null, CancellationToken ct = default);
public bool IsReady(AdFormat format);
public virtual float GetMaxRevenue(AdFormat format);
public UniTask<AdResult> ShowAsync(AdFormat format, Dictionary<string, object> customProps = null, CancellationToken ct = default);
public bool IsAdPlaying(AdFormat format);

protected virtual bool OnIsReady(AdFormat format, string placementId);
protected virtual string GetBannerControlPlacementId();
protected virtual UniTask OnRequestAsync(AdFormat format, string placementId, CancellationToken ct);
protected virtual UniTask<AdResult> OnShowAsync(AdFormat format, string placementId, CancellationToken ct);
protected virtual UniTask WaitForGroupRetryAsync(float seconds, CancellationToken ct);
~~~

- `RequestAsync` 启动空闲组、观察正在加载的组轮次。首个被观察组成功即返回；全部被观察轮失败时返回最后一次实际失败，后台组重试继续。
- `GetBannerControlPlacementId()` 默认读取 `ManagedBannerPlacementId`。MAX 和 AdMob 返回各自配置的首个 Banner ID，未配置时返回空字符串。`IsReady(Banner)` 和 `GetMaxRevenue(Banner)` 只查询该 ID。旧渠道仍可重写查询方法，默认的 null 允许查询任意就绪项。
- MAX 和 AdMob 共用基类的 `TryShowBanner()`。基类检查当前视图并调用渠道的显示方法，视图失效或调用抛错时返回 `false`。沿用旧接口的渠道若保留 `ManagedBannerPlacementId` 的默认值 `null`，基类仍调用其 `ShowBanner()`，正常返回即记为 `true`。实际曝光由广告平台记录。
- 已有可播缓存时，先启动其他空闲组，再按注册顺序返回首个缓存的副本。结果保留当次广告的网络、币种、报价和附加属性字典。展示候选及 `GetMaxRevenue` 按当前加载报价选择。
- `IsReady`、默认 `GetMaxRevenue` 和 `ShowAsync` 候选都同时检查本地 Ready 与 `OnIsReady`。查询发现失效缓存会重置该组；单纯查询不会发 Load。
- `GetMaxRevenue` 无候选时返回 0，保持 virtual 签名，允许外部渠道重写。
- `ShowAsync` 选择收益最高的真实 Ready 槽位；收益相同保留注册顺序。三种全屏格式在本渠道互斥，聚合层还检查跨渠道占用。
- `OnRequestAsync` 每次只处理基类选定的一个真实 ID；任务完成表示调用已发出，加载终态由 `RaiseAdLoaded / RaiseAdLoadFailed` 提供。
- `OnShowAsync` 必须等待真实关闭或展示失败，并调用对应 `Raise*` 入口。仅返回一个结果不能替代状态收尾。业务取消只结束外层等待，传入上述两种原厂调用的令牌是 `ChannelLifetimeToken`。
- `OnIsReady` 默认返回 true，仅适合完全依赖本地状态的既有渠道；有原厂 Ready API 的渠道应接入真实查询，查询异常按不可播处理。
- 原厂调用默认实现抛 `AdFormatNotSupportedException`；支持相关格式的渠道必须重写。
- `WaitForGroupRetryAsync` 默认按真实秒数等待，不受 `Time.timeScale` 影响；该 protected virtual 入口允许派生渠道替换等待实现。

请求失败与取消的区分：

| 场景 | 返回 / 行为 |
|---|---|
| 格式配置错误 | `Success=false`，`ErrorCode=-10`，不发 Load |
| 渠道尚未初始化成功 | `Success=false`，`ErrorCode=-11` |
| 未注册格式 | `Success=false`，`ErrorCode=-1` |
| 只有展示中等不可请求的组 | `Success=false`，`ErrorCode=-2`；WaitingRetry 有最近失败时直接返回该失败 |
| `OnRequestAsync` 异常，或渠道未释放时该调用取消 | 当前活动项失败，`ErrorCode=-3`，继续按组规则推进 |
| loaded 后一次 Update 复查仍不可播 | 当前活动项失败，`ErrorCode=-13` |
| 调用方预取消或渠道已释放 | 取消任务，不发新的原厂调用 |
| 原厂返回加载失败 | 保留原厂错误码、消息和真实 ID |

ShowAsync 无真实 Ready、未初始化或已有全屏占用时返回失败 AdResult，不发 Show；调用方已取消或渠道已释放时返回取消任务。聚合层 Busy 通知另见 [AdPlugin.md](./AdPlugin.md)。已发出的展示不会因业务取消而解除占用。

### 用户身份、国家码与隐私

~~~csharp
public virtual void SetUserId(string userId);
public virtual string GetCountryCode();
public virtual bool IsUserConsentSet();
public virtual bool HasUserConsent();
public virtual UniTask WaitForPrivacyFlowAsync(CancellationToken ct = default);
~~~

基类默认的 `SetUserId` 为空实现，国家码为空字符串，授权查询返回 false，隐私等待立即完成。独立 AdMob 沿用这些默认值。MAX 自行处理隐私等待的取消与释放。业务应结合 `IsUserConsentSet` 判断是否已取得明确决定，并通过对应格式的 Ready 查询判断广告可用性。

聚合层通过 `ISDKLoginReceiver` 接收 SDKManager 当前账号，并逐渠道调用 `SetUserId`；单渠道异常被隔离。渠道不自行订阅旧 UserLogin 事件，原厂是否要求初始化后才能设置身份由渠道适配负责。

### Banner 控制

~~~csharp
public virtual void ShowBanner();
public virtual bool TryShowBanner();
public virtual void HideBanner();
public virtual void DestroyBanner();
public virtual void UpdateBannerPosition(BannerPosition position);
public virtual void UpdateBannerPosition(Vector2 position);
public virtual void StartBannerAutoRefresh();
public virtual void StopBannerAutoRefresh();
public virtual void SetBannerWidth(float width);
public virtual float GetAdaptiveBannerHeight(float width = -1f);
public virtual void SetBannerBackgroundColor(Color color);

protected void MarkBannerHidden(string placementId);
~~~

首次加载后是否自动显示、显示哪个渠道，都由聚合决定。基类记录实际传给该渠道的显隐操作。原厂加载或刷新成功时，基类先通知业务，再按当前视图记录的状态显示或隐藏。若业务已在通知中显示、隐藏或销毁视图，基类跳过这次恢复。[请求期间的显隐规则](AdPlugin.md#一次请求并显示-banner)

MAX 和 AdMob 通过以下入口接入基类。旧渠道可继续重写公开的 `ShowBanner()` 等方法。

| 渠道实现 | 职责 |
|---|---|
| `ManagedBannerPlacementId` | 返回基类要控制的广告位。MAX 和 AdMob 均为首个 Banner ID |
| `GetBannerView(placementId)` | 返回当前视图或其唯一身份。每次重建使用新对象 |
| `SetBannerViewVisible(placementId, view, visible, afterLoad)` | 对指定视图执行 SDK 的显隐操作。`afterLoad` 表示加载或刷新后恢复状态 |
| `DestroyBannerView(placementId)` | 使视图身份失效并释放 SDK 对象。基类随后调用 `MarkBannerHidden`，结束旧请求并允许同帧重建 |

MAX 的静态加载事件随渠道订阅。AdMob 的加载事件随 Google 的 `BannerView` 绑定和解除。两种适配器都在回调进入 Nova 主线程队列时保留视图身份，执行时核对身份后才接受加载结果。

### 回调与状态入口

~~~csharp
protected void RaiseInitResult(bool success);
protected void RaiseInitResultAndPreloadFullscreen(CancellationToken ct);
protected void RaiseAdLoaded(AdLoadResult e);
protected void RaiseAdLoadFailed(AdLoadResult e);
protected void RaiseRevenue(AdEvent e);
protected void RaiseRevenueImmediately(AdEvent e, Action immediateAction = null);
protected void StartRevenueReport(AdEvent revenue);
protected void PostAdCallbackToMainThread(Action action);

protected void RaiseShowCompleted(AdResult result);
protected void RaiseShowCompleted(AdResult result, Dictionary<string, object> extraProps);
protected void RaiseShowFailed(AdResult result);
protected void RaiseShowFailed(AdResult result, Dictionary<string, object> extraProps);
protected void RaiseAdClosed(AdResult result, bool rewarded = false);
protected void RaiseAdClosed(AdResult result, bool rewarded, Dictionary<string, object> extraProps);

protected void RaiseAdCacheReplaced(AdFormat format, string placementId, double revenue);
protected void RaiseAdCacheReplaced(AdLoadResult replacement);
~~~

结果类 Raise* 复制结果及属性字典结构，RaiseInitResult 使用 bool，然后在主线程更新状态和通知业务；字典值中的业务对象不承诺深复制。直接在 SDK 回调中调用 `Raise*` 即可；原厂可复用的 `AdInfo / ErrorInfo` 必须由渠道先复制所需字段，不能延后读取原厂对象。

`PostAdCallbackToMainThread` 用于还需操作渠道字段、原厂 API 或完成源的回调。已在正式 FIFO drain 内的嵌套 `Raise*` 会同步推进，便于渠道先结束状态再完成自己的展示等待。传入空 action 会抛异常。

`RaiseRevenueImmediately` 在原 SDK 回调线程执行 `immediateAction`，然后由 `RaiseRevenue` 在主线程逐笔通知业务。当前就绪广告的报价来自它自己的加载或过期替换。即时操作异常会记录日志，业务仍可收到收益通知。需要访问 Unity 状态或存储的操作应安排在主线程。派生渠道在自己的收益派发入口调用 `StartRevenueReport`，传入单笔或已累计金额。后台线程调用会先复制载荷并转主线程。

原厂过期重载时，`RaiseAdCacheReplaced(AdLoadResult)` 可传入新创意的网络、USD 报价、币种和附加属性。已有的三参数重载继续接受广告格式、广告位和美元报价，网络与附加属性留空。具体采纳边界见下文的「原厂过期重载与被动刷新」。

### 打点辅助方法

~~~csharp
protected void TrackAdRequest(AdFormat format, string placementId, AdRequestReason reason, Dictionary<string, object> customProps);
protected void TrackAdShow(AdFormat format, string placementId);
protected void TrackAdShow(AdFormat format, string placementId, Dictionary<string, object> extraProps);
protected void TrackAdClick(AdFormat format, string placementId);
protected void TrackBannerIlrdAggregated(double revenue, Func<decimal, bool> trackAction);
protected void TrackBannerIlrdAggregated(string placementId, double revenue, Func<decimal, bool> trackAction);
~~~

`TrackAdRequest` 由基类在每次实际调用 `OnRequestAsync` 前自动上报，渠道不再重复调用。`TrackAdShow` 由渠道在实际调用原厂 Show 前记录展示尝试；displayed 回调只调用 `RaiseShowCompleted`，避免重复 show。点击入口在主线程取本次展示属性后上报。

Banner 不带 `placementId` 的累计重载汇总当前渠道全部 Banner；带 ID 的重载保持按广告位累计的既有语义。`trackAction` 收到 decimal 累计收益，返回 true 表示已尝试派发，基类据此清除批次，不表示分析后台已确认入库。

### 七类事件

| 事件 | 类型 | 含义 / 通用打点 |
|---|---|---|
| `OnInitResult` | `Action<bool>` | 原厂初始化结果；`nova_ad_init` |
| `OnAdLoaded` | `Action<AdLoadResult>` | 已接受的单 ID 加载成功；`nova_ad_fill`；也允许 Banner 被动刷新成功 |
| `OnAdLoadFailed` | `Action<AdLoadResult>` | 已接受的单 ID 尝试失败；`nova_ad_fill_fail`，不代表整个业务 Request 失败 |
| `OnShowCompleted` | `Action<AdResult>` | 首次匹配 displayed；`nova_ad_show_result`（`nova_ad_result=1`），不代表关闭或激励完成 |
| `OnShowFailed` | `Action<AdResult>` | 匹配的展示失败；`nova_ad_show_result`（`nova_ad_result=0`） |
| `OnAdClosed` | `Action<AdResult>` | 匹配的关闭；`nova_ad_hidden` |
| `OnAdRevenuePaid` | `Action<AdEvent>` | 收益业务通知；具体收益打点由渠道的即时操作处理 |

七类事件均在主线程触发，由 `AdPlugin` 桥接到 `AdPluginEvents`。渠道只调用基类 `Raise*`，业务通过聚合层订阅事件。

---

## §6 生命周期状态机

### 插件级生命周期

~~~text
创建渠道
  → ApplyGlobalConfig
  → 桥接事件并登记渠道
  → InitializeAsync：缓存存储与打点插件
  → InitChannelSDKAsync：注册广告组与原厂事件、等待真实初始化结果
  → 初始化成功后开放 Request / Ready / Show

DisposeAsync
  → 关闭入口、失效排队回调、取消渠道生命周期
  → 取消组计时器与业务请求批次、清除全屏展示占用
  → DisposeChannelSDKAsync：解绑原厂事件、销毁视图、结束渠道原生等待
  → 清除组、槽位、引用与七类事件
~~~

释放后回调和旧 timer 不再发新 Load，同一渠道实例不能再次初始化。初始化调用方令牌在方法退出后解除链接，成功后再取消它不等于释放渠道；取消托管初始化等待也不能撤销已经启动的原厂 SDK 初始化。

### 组与槽位状态

~~~text
Idle
  → Request：从组首项开始当前轮
  → Loading
      ├─ 当前项失败且有后项：保持 Loading，串行尝试下一项
      ├─ 任意项成功且真实 Ready：Ready，停止后项，重试下标归零
      └─ 末项失败：WaitingRetry
           → 等待本组当前间隔
           → 新轮从首项 Loading

Ready
  ├─ 原厂缓存已失效：Idle，等待普通请求补充
  └─ Show：Showing
       ├─ displayed：保持 Showing，不补载
       └─ hidden / displayFailed：Idle
            → 全屏格式 AutoRefill 检查全部组
~~~

槽位随组当前项进入 Loading / Ready / Showing。组等待重试时，失败槽位回 Idle。每个 Banner 组对应一个广告位，独立于全屏展示。原厂刷新成功可更新缓存。隐藏保留当前加载或缓存，销毁则结束该视图所在组的当前轮次。

---

## §8 初始化时序与线程

1. AdPlugin 按已启用的 IAdChannelConfig.PluginType 创建渠道实例，立即登记释放所有权，再应用 AdPluginConfig.ChannelConfigs 中的全局配置。
2. 聚合层先桥接事件并登记渠道，再启动 `InitializeAsync`，避免同步原厂回调早于事件订阅。
3. 基类缓存 IFileFragmentManager 和 SDKComponent.GetAll<ITrackPlugin>()，仅在初始化方法内链接初始化令牌与渠道生命周期。
4. 派生渠道校验并注册真实广告位，完成原厂初始化，以实际成功结果驱动 `IsChannelInitialized`，调用 `RaiseInitResult`。
5. 聚合层转发初始化结果及国家码。业务可以主动请求广告，采用启动预加载的渠道也复用同一请求入口。

状态查询、请求、展示、配置和注册入口由 Unity 主线程调用，这些基类入口在后台线程会明确抛错。DisposeAsync 自行切回主线程。派生渠道的 Banner 控制和身份 / 国家码 / 隐私方法也应从主线程调用。SDK 回调通过 `Raise*` 或 `PostAdCallbackToMainThread` 串行进入主线程 FIFO，原厂 Load / Ready / Show、组与槽位、业务批次、完成源以及通用打点均在该流程推进。

队列先切主线程并让出一次 PlayerLoop 再执行，避免在原厂同步 Load 回调栈中递归切换广告位。单个队列动作异常有日志，后续动作继续；通用打点单目标异常隔离，不阻断其他打点目标。

业务广告事件本身通过普通 C# 委托同步调用，不会逐个隔离订阅者异常。某个订阅者抛错会跳过同次委托后续订阅者及当前队列动作尚未执行的语句；外层 FIFO 记录该动作异常后继续处理后续动作。不要将“队列继续”解释为当前通知已完整交付或全部业务回调都成功。

纯收益即时上传保留原 SDK 线程路径。Banner 累计、存档及阈值派发在主线程执行。初始化缓存存储引用不等于加载存档，启动链必须先完成 `Persist.LoadAsync()`。

### 广告收益上报

渠道在收益派发时调用受保护方法 `StartRevenueReport(AdEvent)`。MAX 在 `TrackMaxAdIlrd` 已向至少一个目标尝试派发后调用，Banner 传入同一批累计金额。AdMob 从 Google `OnAdPaid` 取得有效 USD 收益，由 `TrackAdMobRevenue` 按格式派发。`RaiseRevenue` / `RaiseRevenueImmediately` 更新收益到达标记并逐笔通知业务。基类复制后台线程传入的载荷并转到 Unity 主线程，为每次协议上报生成 `report_id`，交给收益服务构造 `iaa` 请求并发送。自定义渠道要发送协议，须在自己的收益入口调用 `StartRevenueReport`。[收益服务源码](../Scripts/Runtime/Services/AdRevenueReportNetService.cs)

请求字段固定映射为：`AdFormat.ToString()` 写入 `ad_type`，`AdChannelType.ToString()` 写入 `ad_channel`，`PlacementId` 映射到 `ad_id`，`Revenue` 映射到 `price_usd`。仅接受 USD、非负有限金额和非空广告位；所有已定义的渠道和广告格式都按枚举字符串上报。`duplicate=true` 是幂等成功确认，不视为失败；Network 层 `NetResponse.ErrorCode` 与响应体的 `error_code` 分开处理。

收益日志的实际级别、字段和排查顺序统一见[收益日志排查](./INDEX.md#收益日志排查)。配置生效使用 Info，收益进入入口、Service 参数和网络结果使用 Debug，参数或请求失败使用 Warning；当前没有单独的 Info“准备发送”日志。原厂收益回调、入口日志、网络请求和服务端入账是不同阶段，不能互相替代。

实际传输是 Protobuf 二进制经应用 AES 加密后 POST，回复先解密并解析统一外层，再解析收益业务体；字段号、公共身份头和传输头区别见[协议与网络发送方式](./INDEX.md#广告收益上报-proto-协议层)。`PbNetIAAReportResp.ToString()` 输出的 JSON 可能省略默认值，不保证明确打印 false / 0。

业务名称统一使用 RevenueReport；`PbNetIAAReportReq/Resp`、`PbIAAReportData`、`iaa` 与 `iaa_report_id` 是服务端协议契约，继续保留。Service 不再提供未生效的 SetDebugMode 覆盖。

网络请求绑定 `ChannelLifetimeToken`，释放时取消尚未完成的请求；发送失败、路由缺失和参数无效只记录警告，不向原厂回调抛出异常。MAX 非 Banner 协议随单次 `ad_ilrd` 派发；Banner 与 `ad_ilrd` 共用 `BannerIlrdInterval`（默认 5）、累计金额和存档，达到阈值后使用同一批金额及最后一次回调的广告位发送。1 为逐次，0 或负数停止累计并清理旧批次。`ad_impression` 和收益业务通知仍逐次触发。独立 AdMob 的 `TrackAdMobRevenue` 对 Banner 复用本渠道的累计入口，对全屏按笔派发协议。

MAX Banner 所有打点目标均不可用时，`ad_ilrd` 不派发，后台协议也不触发，原累计继续保存；插件恢复后，下一笔收益进入同一批再尝试派发，不由独立定时器补发。非 Banner 没有持久补发队列。协议不维护第二套累计或存档；批次清理沿用 ILRD 的“已尝试派发”口径，插件调用抛异常也可能已接收，因此不会以该异常证明未派发。网络失败只记录警告，不恢复已经清理的批次。同一网络请求的传输候选复用该批次 report_id；重新进入收益派发入口会生成新 ID。协议条数代表收益批次数，不携带真实曝光次数；多广告位合并金额归到最后一次回调的广告位。

---

## §9 关键算法与边界

### 广告组配置与注册

`List<string>` 每项为一组；项内英文逗号或竖线分隔串行 ID，允许混用。Trim 后过滤空项并保持顺序。重复 ID 按大小写敏感的原值判错，不自动去重；分号、中文分隔符和 JSON 结构 / 字符串语法无效。

~~~csharp
// 两个并行组：第一组依次尝试 a1 → a2 → a3，第二组只有 b1。
RegisterAdGroups(AdFormat.Rewarded, new[] { "a1,a2|a3", "b1" });

// Banner 每项必须是单个真实 ID，不允许组内分隔符。
RegisterAdGroups(AdFormat.Banner, new[] { "banner1", "banner2" });
~~~

同一渠道中的 ID 只能归属一个组、一个格式。解析器检查本次格式计划内重复，基类再检查已有注册冲突；跨格式冲突会标记双方格式失败。MAX 在注册前还有完整配置校验器，其他合法格式仍可使用。不同渠道的 ID 不受这一渠道内约束。

### 请求批次与组轮次

~~~text
RequestAsync：
  检查取消、释放、配置和初始化门
  扫描全部组：
    Ready 且原厂 Ready → 记住首个缓存
    Ready 但已失效 → 重置该组并预留新轮
    Idle → 预留首项，记录要启动的组和本批观察轮次
    Loading → 观察已有轮次，不重复 Load
    WaitingRetry → 不提前启动，保留最近失败
    Showing → 不抢占，不加入等待
  若无缓存且有观察轮次 → 先登记完整批次和取消注册
  再发所有预留 Load，即使已有缓存也补其他空组
  返回缓存 / 本批任务 / 当前不可请求失败

组当前轮成功：
  停止后项并保存缓存 → fill → 先移除完成批次再完成 TCS → OnAdLoaded

当前项失败：
  预留后项并排队，或整组耗尽后建立 timer
  → fill_fail
  → 仅整组耗尽才通知观察批次
  → OnAdLoadFailed
~~~

每次调用独立持有 `RequestBatch`，观察的是组和 `RoundId`，切到组内后项不会失去等待目标。任一观察组成功完成本批；全部观察轮失败才返回最近实际失败。批次完成前先移出集合并释放取消注册，再触发可能重入请求的续体。

业务令牌取消只移除自身观察者，原厂 Load、其他观察者和后台重试继续。仅 WaitingRetry / Showing 时立即返回，不创建无限等待批次。SDK 一直没有终态时不自动换 ID，也不新增加载超时；业务通过自己的令牌限制等待。

新轮启动者的 `reason / customProps` 会保存到组和当前槽位，组内后项沿用；加入 Loading 轮的请求只观察，不覆盖它们。属性复制字典结构。后台重试新轮使用 `Retry` 和空属性，展示后补量使用 `AutoRefill` 和空属性。

### 整组失败后的循环间隔

只有末项失败使整组耗尽时，才取 `GroupRetryIntervalsSeconds[RetryIntervalIndex]` 并推进一次下标；到末尾后回到首项。组内前项失败只尝试后项，不增加等待下标。默认循环为：

| 连续整组失败次数 | 等待时间 |
|---|---|
| 1 | 2 秒 |
| 2 | 4 秒 |
| 3 | 8 秒 |
| 4 | 16 秒 |
| 5 | 32 秒 |
| 6 | 2 秒 |
| 后续 | 继续按 2、4、8、16、32 秒循环 |

任意项成功后本组下标归零，后续再次整组失败从配置首项开始等待（默认 2 秒）。各组 timer、轮次和下标独立，共用的是配置序列，没有最大重试轮数。等待期间主动 Request 不抢跑；到期后仍是同一 WaitingRetry 轮且渠道有效，才从首项发新轮。

### 真实 Ready 与展示收尾

loaded 回调必须确认原厂真实 Ready；首次查询不可播时等待一次 Update 后复查，仍不可播按当前项失败推进，不盲目重复当前 ID。重复终态、未知 ID、错误格式或非当前 Loading 项不会推进组。

全屏 Show 在原厂调用前预留占用。displayed 只派发一次展示成功，不消费缓存；hidden / displayFailed 匹配格式、真实 ID 和当前 Showing 状态后收尾一次。先释放占用并保存本次展示属性，再记录结果或 hidden、重置消费组、以 `AutoRefill` 检查该格式全部组，最后通知业务。随后普通检查全部组：真实可播 Ready 缓存保留，Loading / WaitingRetry 沿用既有调度，其他空闲组或失效缓存按普通请求规则补充；消费组从首项补载。

`OnShowAsync` 的普通异常按展示失败收口；取消异常不被当作原厂关闭。渠道终态回调应保证事件处理异常时仍完成本次原生等待，MAX 使用 `finally` 完成已取出的本地 TCS。

原厂 void Show 内部静默返回无法证明广告没有展示。基类不创建未 displayed 的诊断计时器，也不以超时合成关闭、补载或解锁；占用仍由匹配的真实终态或渠道释放解除，业务通过自己的令牌限制等待。

渠道负责填写 `AdResult`。MAX 和 AdMob 的插屏、开屏在展示成功和关闭时均返回 `RewardGranted=true`、`UserCompleted=false`。激励视频关闭时，这两个字段取本次官方奖励回调的状态。基类将结果转发给业务，另用 `RaiseAdClosed` 的 `rewarded` 参数填写关闭埋点 `nova_can_get_reward`。实际发奖由业务决定。

### 本地流程日志

基类使用现有 `Log.Debug(LogTag.AD, ...)`，渠道名由 `[{Name}]` 标识。常规流程只保留实际调用渠道请求，以及展示后补量（`AutoRefill`）和自动重试（`Retry`）时的广告组新轮日志；手动或默认业务请求不额外记录新轮。Warning / Error 异常诊断保留。Editor 中 Debug 调用始终编入；Player 需要 `ENABLE_LOG`、`ENABLE_DEBUG_LOG` 或 `ENABLE_DEBUG_AND_ABOVE_LOG` 之一，实际可见性还受 LogHelper 和 Console 过滤影响。MAX 的 `LogEnable` 只控制原厂详细日志。

| 阶段 | 日志可核对的内容 |
|---|---|
| 广告组准备新一轮加载 | 仅 `reason=AutoRefill`（展示后补量）或 `reason=Retry`（自动重试）时记录 `format / group / round / reason / placement / items`；`placement` 为首项真实 ID，`items` 为本组项数 |
| 实际调用渠道请求 | `format / group / round / reason / placement / item`；调用前记录本次真实广告 ID 及组内位置，渠道接口返回不表示加载成功，实际结果由原厂回调决定 |

`group` 使用本组首个真实广告 ID，与渠道及格式组合关联；`round` 是现有托管轮次，不能当作 MAX 请求 token。`item` 从 1 开始显示，运行时 `ActiveUnitIndex` 仍从 0 开始。平台加载失败后，同组还有下一项时继续串行请求该项，可通过失败回调与随后请求的 `placement / item` 核对；整组失败后按配置间隔重试，新轮仍从首项开始。

业务准备请求与展示见 [AdPlugin.md](./AdPlugin.md#本地请求与展示日志)，MAX 实际原厂展示与回调日志见 [MaxAdPlugin.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.max` 包内 `Nova/Doc/MaxAdPlugin.md#本地调用与回调日志`）。

### 原厂过期重载与被动刷新

`RaiseAdCacheReplaced` 仅在原厂真实 Ready 时采纳：同组当前 Ready 项，或无活动加载 / 展示的 Idle / WaitingRetry 项。成功采纳后更新当前缓存、取消旧 timer 并归零间隔下标；不完成主动加载轮、不复活已结束批次，也不虚构 request / fill。

Loading / Showing 时的 expiry 仅用于诊断，不当作主动 Load 终态。当前 MAX 适配的 Load 回调只有真实 ID，没有加载请求 token，Nova 也没有撤销原厂加载的入口：托管 `RoundId` 能过滤旧 timer、排队动作和业务观察，无法识别所有同 ID 跨轮迟到回调，也不能禁止原厂自主 expiry / mediation 请求。MAX 原厂细节见 [MaxAdPlugin.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.max` 包内 `Nova/Doc/MaxAdPlugin.md`）。

Banner 每组只含一个真实 ID，多组可以并行；不进行组内多 ID waterfall，也不参加全屏互斥；主动单 ID 加载失败仍走组重试间隔。MAX 的 Banner 视图刷新由原厂驱动：被动成功可更新已注册缓存并派发 fill，被动失败因没有当前主动 Loading 项而不发起 Nova 重试。重复 Request 已创建视图不保证触发一次新的原厂加载。

### Banner 收益累计存储

- 所有存储读写、删除只通过初始化缓存的 `IFileFragmentManager`，并在 Unity 主线程执行；启动链先完成 `Persist.LoadAsync()`。
- MAX 使用不带 ID 的累计入口，同渠道全部 Banner 共用次数和金额；默认第 5 次收益回调尝试派发 `ad_ilrd`。不同渠道隔离，上传广告信息来自触发阈值的回调，收益为整批累计值。
- 分类为 `NovaAdBannerIlrd`；渠道汇总键为 `Nova.Ad.BannerIlrd.{Name}.Count` 和 `Nova.Ad.BannerIlrd.{Name}.Revenue`。
- 后台收益协议在渠道收益派发入口复用这一批累计金额，不再单独累计或存档；MAX 的 `ad_ilrd` 未派发时不会提前发送协议。
- 带 ID 重载使用 `Nova.Ad.BannerIlrd.{Name}.{placementId}.Count / Revenue`，保持按广告位累计语义；它与渠道汇总批次独立，不自动合并旧数据。
- 次数存 int，金额按 decimal 累计并使用 `InvariantCulture` 文本保存。未满阈值或 `trackAction` 未派发时保存当前批次，并调用 `Save(classify)`。
- 已派发，或间隔小于等于 0 时清除批次，再调用无参数 `Save()` 处理待删分类及备份，避免重启恢复旧批次。
- 存储引用未缓存或保存失败会明确报错，不回退其他存储后端，不迁移旧 Unity `PlayerPrefs`。
- ad_impression 仍由 MAX 每次收益回调即时派发，不随 Banner 累计阈值节流；收益业务事件也不因阈值而省略。
- 渠道释放清除存储接口引用，不删除未满阈值的正式累计存档；后续新渠道按相同存储键继续累计。

### 通用打点与属性合并

`BuildBaseProps` 构造 `nova_ad_channel / nova_ad_format / nova_ad_id`；ID 为空时用空字符串。通用事件扇出到初始化缓存的 `ITrackPlugin`，单目标异常隔离。本次广告组调度沿用既有事件字段，没有新增组埋点字段。

| 事件 | 记录时机 / 额外属性 |
|---|---|
| `nova_ad_init` | 初始化结果；`nova_success / nova_ad_channel` |
| `nova_ad_request` | 实际调用单 ID Load 前；`nova_ad_reason` |
| `nova_ad_fill` | 接受加载成功且真实 Ready；`nova_ad_result=1 / nova_ad_network` |
| `nova_ad_fill_fail` | 接受单 ID 失败；`nova_ad_result=0 / nova_ad_errorcode / nova_ad_error_message` |
| `nova_ad_show` | 原厂 Show 调用前的一次尝试 |
| `nova_ad_show_result` | displayed / displayFailed；`nova_ad_result=1 / 0` |
| `nova_ad_click` | 广告点击 |
| `nova_ad_hidden` | 匹配关闭；`nova_can_get_reward` |

请求属性来自新轮启动者；fill 还合并结果 `CustomProps`。展示事件先合并基础字段，再合并业务 `ShowCustomProps`，最后合并渠道 `extraProps`；已有键不覆盖。失败和关闭在消费组清空前保留展示属性，保证后续补载不丢失本次埋点维度。

没有进入原厂 Show 的预取消、无缓存或 Busy 不记录展示尝试。收益 `ad_ilrd / ad_impression` 的原厂属性和具体目标由渠道适配负责，详见 [AdPluginEvents.md](./AdPluginEvents.md)。

---

## §10 常见误区

- 重写公开模板方法：初始化、释放、请求、Ready 和展示由基类管理；渠道只实现对应 protected abstract / virtual 入口。
- 在 `OnRequestAsync` 内再次遍历全部广告 ID：该方法每次只收到组当前项，额外循环会破坏组内串行。
- 只收到 loaded 就认为可播：必须接入 `OnIsReady`，基类会复查真实状态。
- 把 `OnAdLoadFailed` 当作业务请求最终失败：它是单 ID 结果，组内后项和其他组仍可能成功；以 await `RequestAsync` 的结果为准。
- 请求返回缓存就停止其他组加载：基类仍会启动其他空闲组；业务取消也只影响自身等待。
- 业务取消后立即发下一次全屏 Show：原生占用保留到真实终态或释放，聚合层会拒绝重叠展示。
- 将 displayed 当作关闭或激励完成：displayed 不补载，激励奖励看官方奖励回调及最终关闭结果。
- 收益状态在后台线程更新：只有纯收益上传保留即时路径，槽位、业务事件和 Banner 持久化在主线程执行。
- 原厂回调返回后继续读取其 `AdInfo`：渠道先复制需要的字段，基类再复制统一结果结构。
- 使用基类 `DestroyBanner()` 的渠道在 `DestroyBannerView` 中释放原生视图，随后基类调用 `MarkBannerHidden` 结束旧轮次。自行重写 `DestroyBanner()` 的渠道应在释放旧视图后调用 `MarkBannerHidden`。
- 没有注册槽位还期待广告加载：未注册格式会明确返回失败，Ready 为 false。
- 原厂 expiry 能结束正在加载的组：自主刷新不能替代主动 Load 终态，也不复活旧业务批次。

---

## §11 使用示例

### 渠道注册与单 ID 加载

以下片段位于已继承基类的 MAX 渠道中；原厂 SDK 初始化、事件注册和释放仍由渠道初始化流程负责。

~~~csharp
// 在 InitChannelSDKAsync 中注册有序组计划。
RegisterAdGroups(AdFormat.Rewarded, new[] { "a1,a2,a3", "b1" });
var rewardedIds = GetRegisteredPlacementIds(AdFormat.Rewarded);
~~~

~~~csharp
/// <summary>
/// 对当前组当前真实 ID 发起一次原厂加载。
/// </summary>
protected override UniTask OnRequestAsync(AdFormat format, string placementId, CancellationToken ct)
{
    ct.ThrowIfCancellationRequested();
    MaxSdk.LoadRewardedAd(placementId);
    return UniTask.CompletedTask;
}

/// <summary>
/// 查询该真实广告位是否仍可播放。
/// </summary>
protected override bool OnIsReady(AdFormat format, string placementId)
{
    return MaxSdk.IsRewardedAdReady(placementId);
}
~~~

此片段只注册 Rewarded；多格式渠道按 `format` 分发单次 SDK 调用，不再自行循环组内 ID。真实项目中使用渠道配置字段替代示例 ID。

### 加载回调与展示等待

~~~csharp
/// <summary>
/// 在 SDK 回调返回前复制加载结果，交给基类主线程状态入口。
/// </summary>
private void OnRewardedLoaded(string placementId, MaxSdkBase.AdInfo info)
{
    RaiseAdLoaded(new AdLoadResult
    {
        Format = AdFormat.Rewarded,
        PlacementId = placementId,
        Network = info?.NetworkName,
        Revenue = info?.Revenue ?? 0d,
        Currency = "USD",
    });
}
~~~

加载失败同样先复制错误字段，再调用 `RaiseAdLoadFailed`。展示调用前记录 `TrackAdShow`；displayed 调用 `RaiseShowCompleted`；匹配关闭或展示失败后调用 `RaiseAdClosed / RaiseShowFailed`，再完成渠道自己的展示 TCS。涉及渠道字段和完成源时先通过 `PostAdCallbackToMainThread` 执行，终态领取一次并在 `finally` 完成等待。完整实现见 [MaxAdPlugin.RV.cs](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.max` 包内 `Nova/Scripts/Runtime/MaxAdPlugin.RV.cs`）。

### 业务层请求与展示

~~~csharp
// 业务通过聚合接口，不传广告位 ID 或组 ID。
var ad = Nova.SDK.Get<IAdPlugin>();
var requestProps = new Dictionary<string, object> { { "scene", "level_end" } };
var loaded = await ad.RequestAsync(AdFormat.Rewarded, requestProps, ct);
if (loaded.Success)
{
    await ad.ShowAsync(AdFormat.Rewarded, ct: ct);
}

// Banner：预加载后使用专属控制接口。
var bannerLoaded = await ad.RequestAsync(AdFormat.Banner, ct: ct);
if (bannerLoaded.Success)
{
    ad.ShowBanner();
}
~~~

聚合层 `ShowAsync` 返回 `UniTask`，展示结果从 `AdPlugin.Events` 的展示成功、失败及关闭事件获取；渠道基类 `ShowAsync` 才返回 `UniTask<AdResult>`。订阅方式和奖励处理见 [IAdPlugin.md](./IAdPlugin.md) 与 [AdPluginEvents.md](./AdPluginEvents.md)。

---

## §12 注意事项

- 基类与聚合层的收益选择分两层：渠道内最高收益槽位始终使用真实 Ready；`EnableBidding` 决定聚合层是否按最高收益选渠道。
- 基类没有最大加载重试轮数；业务请求失败与后台重试生命周期独立。外部渠道升级后，单 ID 注册也采用整组失败后的循环间隔。
- 托管轮次与释放版本只能识别本地动作，原厂没有请求 token 时不能完全归属同 ID 跨轮回调；不得在文档中宣称原厂所有请求都受 Nova 串行控制。
- `SetUserId` 默认空实现足以满足无原厂身份 API 的渠道；账号派发与渠道原厂初始化的先后约束在渠道适配中处理。
- 修改 `Name` 会改变 Banner 累计存储键和打点渠道值，应作为兼容性变化评估。
- 数据存储与收益上传结果不是同一概念：`trackAction=true` 只表示派发尝试，不能作为分析后台已入库的证据。

---

## §13 关联文档

- [AdPlugin.md](./AdPlugin.md) — 多渠道创建、调度、事件桥接与释放
- [AdPluginConfig.md](./AdPluginConfig.md) — 全局重试序列及广告配置
- [AdRequestReason.md](./AdRequestReason.md) — 请求原因与轮次属性
- [IAdPlugin.md](./IAdPlugin.md) — 业务接口、结果获取和示例
- [IBannerControl.md](./IBannerControl.md) — Banner 控制接口
- [AdPluginEvents.md](./AdPluginEvents.md) — 七类事件与奖励资格
- [ObservableEvent.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework` 包内 `Docs/Runtime/Modules/SDK/Events/ObservableEvent.md`） — 事件订阅、补发与生命周期
- [IAdInternalPlugin.cs](../Scripts/Runtime/Interfaces/IAdInternalPlugin.cs) — 渠道接口源码
- [AdGroupConfigParser.cs](../Scripts/Runtime/AdChannelPluginBase/AdGroupConfigParser.cs) — 配置解析与只读校验结果
- [MaxAdPlugin.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.max` 包内 `Nova/Doc/MaxAdPlugin.md`） — MAX 原厂回调与平台边界
