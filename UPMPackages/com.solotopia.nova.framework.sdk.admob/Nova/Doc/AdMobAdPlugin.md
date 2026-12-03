# AdMobAdPlugin

## 1. 简介

`AdMobAdPlugin` 是独立 AdMob 渠道适配层，位于 `NovaFramework.SDK.AdMobAdPlugin.Runtime` 命名空间：

- 继承 `AdChannelPluginBase`
- 通过 `[AdChannel(typeof(AdMobAdChannelConfig))]` 绑定配置类型
- 声明渠道身份；在匹配官方 SDK 已安装的 Android / iOS Player 中直接执行 SDK 初始化并注册四格式广告位

当前代码已实现 Rewarded、Interstitial、Banner、AppOpen 的原厂加载、展示、收入回调与 Ready 查询，业务仍使用父广告聚合接口。本包 [package.json](../../package.json) 强制依赖官方 `com.google.ads.mobile` `11.7.0`，安装时由 UPM 自动拉取。适配代码不再以 SDK 存在宏裁剪；依赖缺失直接触发解析或编译错误。Editor / 非移动平台仍报告渠道初始化失败，不自动请求测试广告。源码具备实现不代表原生构建或设备广告效果已验收。

## 2. 当前成员与可见性

| 成员 | 可见性 | 说明 |
|---|---|---|
| `Name => "AdMobAdPlugin"` | public override | 渠道插件名称 |
| `Channel => AdChannelType.AdMob` | public override | 渠道类型标识 |
| `TryOpenDebugger(Action<string> onError)` | protected override | 通过 `MobileAds.OpenAdInspector` 打开 Google Ad Inspector |
| `InitChannelSDKAsync(IAdChannelConfig config, CancellationToken ct)` | protected override | 直接初始化官方 SDK，成功后应用静音、注册广告位并安排全屏广告预加载 |
| `WaitForPrivacyFlowAsync(CancellationToken ct)` | public inherited | 当前没有独立隐私流程，继承基类默认行为并立即完成 |
| `OnRequestAsync` / `OnShowAsync` / `OnIsReady` | protected override | 实现四格式原厂加载、全屏展示与真实 Ready 查询，由基类公开广告接口调用 |
| `ShowBanner()` / `HideBanner()` / `DestroyBanner()` | public inherited | 基类控制配置中首个 Banner ID 对应的 Google 视图 |
| `TryShowBanner()` | public inherited | 视图失效或原厂显示抛错时记录 Warning 并返回 `false`。`true` 表示已发出显示调用，实际曝光由广告平台记录 |
| `UpdateBannerPosition(BannerPosition)` / `UpdateBannerPosition(Vector2)` | public override | 更新首个 Banner 的停靠或逻辑像素位置，未创建时保存供后续创建 |
| `DisposeChannelSDKAsync(CancellationToken ct)` | protected override | 失效本轮并收回本渠道四格式对象，由基类释放模板调用 |

## 3. 运行时行为

- `AdPlugin` 从 `AdPluginConfig.ChannelConfigs.Items` 读取渠道配置，并按启用配置的 `PluginType` 反射创建实例；`Enabled=false` 的配置会被跳过。
- 目标平台须有有效 App ID，并已安装官方 SDK。本渠道直接调用 `MobileAds.Initialize`，等待成功回调并核对取消后应用静音配置，再注册真实广告位。
- 初始化成功后在后台预加载已配置的激励视频、插屏和开屏。加载成功后缓存广告，业务查询就绪即可展示。初始化无需等待广告填充。Banner 继续由业务按需请求。
- 激励和插屏缓存一小时，开屏缓存四小时。全屏就绪查询同时核对有效期与原厂 `CanShowAd()`。缓存到期后，下一次请求会重新加载，并返回这次加载的结果。Banner 查询已加载且仍有效的视图。单独验证 AdMob 时，可使用 `IsChannelReady(AdChannelType.AdMob, format)`。
- 插屏和激励加载成功时从当前广告读取单次展示美元价格，通过 `AdLoadResult.Revenue` 写入槽位参与聚合比价。取价失败时广告仍按加载成功处理，价格填 0。Banner 和开屏的加载收益为 0。[加载价格与日志示例](#插屏和激励的加载价格)
- `GetCountryCode`、`SetUserId` 未重写，分别继承空字符串与空操作。SDK 登录通知不会由本适配层设置 AdMob 用户 ID，国家码也不从 UMP 状态或设备地区推导。
- 渠道类型和配置可被扫描、序列化；全屏组表达式由配置类的兼容真实 ID 访问器解析展开。当前初始化用这些快照调用 `RegisterAdUnits`，每个 ID 实际注册为独立单 ID 组：请求时各 ID 可以并行加载，各自失败后循环使用父包 `GroupRetryIntervalsSeconds`，成功后各自归零。没有调用 `RegisterAdGroups` 保留原组拓扑，因此 `A1,A2` 不会形成 A1 失败后才加载 A2 的组内串行 waterfall；表达式无效时该格式快照为空，不注册广告位。
- 构建处理器从已导出的配置选择当前启用渠道的 Google App ID，供官方构建处理器读取。iOS 还将选定值写入最终 `Info.plist`。配置来源和冲突处理见下节。
- `WaitForPrivacyFlowAsync(ct)` 继承基类无独立隐私流程的默认行为，立即完成；这不表示取得用户授权，也不代表广告 SDK 已初始化。
- 加载、展示和点击回调在主线程核对所属广告对象。旧对象的加载回调晚到时，渠道会销毁它，新一轮请求继续等待自己的结果。全屏打开时发布展示成功，官方奖励回调记录资格，关闭时结算奖励并完成展示等待。展示失败会立即结算。页面取消等待后，已经发起的原生展示仍由原厂控制。
- 插屏和开屏的 `ShowCompleted`、`AdClosed` 均返回 `RewardGranted=true` 和 `UserCompleted=false`。激励视频展示时两个字段均为 `false`，关闭时按本次 Google 奖励回调返回。展示失败时 `RewardGranted=false`。
- 收益、币种和网络信息从 `RevenuePaid` 读取。独立 AdMob 没有 MAX 的 `nova_ad_impression_id` 关联属性。开屏预加载后，由业务决定展示时机。
- 收到 `OnAdPaid` 时，渠道记录本次广告位、微美元金额、币种、精度和时间。在渠道仍运行时，即使随后销毁 Banner 或在同一广告位换了新广告，已经收到的有效 USD 收益仍逐笔通知业务并按配置上报。渠道释放会取消待处理回调。其他币种或无效金额会记录诊断。[加载价、展示收益与上报](#插屏和激励的加载价格)
- `await Nova.SDK.Get<AdPlugin>().RequestBannerAsync(AdChannelType.AdMob, ct: ct)` 默认加载并显示配置中的首个 Banner。传 `autoShow: false` 可仅预加载。显示、隐藏、销毁、位置、就绪和收益查询都使用这个广告位。
- 首次加载中隐藏会撤回自动显示并保留加载。随后若在就绪前调用 `TryShowChannelBanner(AdChannelType.AdMob)`，会返回 `false`。等原请求成功后再次调用即可显示。加载中销毁会结束请求。
- Google 的加载、点击和收益事件绑定在对应的 `BannerView` 上，释放视图时按原委托退订。标准视图使用 `AdSize.Banner`，创建时隐藏。后续刷新沿用该视图已记录的显隐状态。位置更新由本适配器执行，宽度、自适应高度和背景色沿用基类的默认实现。
- 每个渠道实例只承担一轮生命周期。释放准确注销订阅、取消展示及加载观察等待并销毁本渠道四格式对象，不重置原厂全局隐私状态，也不清理其他使用者；重复释放等待同一次清理。已释放的 `AdPlugin` / `AdMobAdPlugin` 不重新初始化，SDKManager 完整释放后，新的初始化周期创建新的聚合插件和渠道实例。

## 4. 构建配置写入

`AdMobAdPluginBuildProcessor` 属于 `NovaFramework.SDK.AdMobAdPlugin.Editor`，继承 `NovaSDKBuildProcessor`。它在 Nova 预处理顺序 `599` 运行，先于 MAX 的 `600`。它读取当前平台、渠道和开发模式已正式导出的 `AdPluginConfig`。修改 ConfigMaster 后须重新导出。

| 本次启用的渠道 | Google App ID 的来源 |
|---|---|
| Android 独立 AdMob | 读取独立 AdMob 的 `AppIdAndroid`，写入 Google Settings。 |
| iOS 独立 AdMob | 读取独立 AdMob 的 `AppIdIOS`。禁用的 MAX 配置即使留有旧值，最终 plist 也使用本次的 ID。 |
| iOS 仅 MAX，同时安装本包 | MAX 填有 `AdMobAppIdIOS` 时，使用该值。 |
| iOS 同时启用两者 | 使用独立 AdMob 的 `AppIdIOS`。若 MAX 也填写了 ID，两者须一致，否则预处理会指出两处字段并终止构建。 |

本包只向当前目标写入已选定的 ID。iOS 预处理写 Google Settings，Nova 的最终后处理再写 `Info.plist` 的 `GADApplicationIdentifier`。没有启用的 Google 配置时，此处理器跳过写入，已安装的原厂处理器仍会执行自身的校验。重复启用独立 AdMob、启用独立渠道但未填 ID、选定 ID 不符合 `^ca-app-pub-\d{16}~\d{10}$`、官方 Settings 类型或字段变化，以及目标路径存在其他类型的资产时，构建会报错。

在 Unity 的 Project 窗口把已有的 `GoogleMobileAdsSettings.asset` 移到所选 `Resources` 目录的第一层，保留文件名和 GUID。Nova、Android Manifest 和 iOS plist 构建处理器都通过 Google 的 `GoogleMobileAdsSettings.LoadInstance()` 取得配置。该方法按资源名 `GoogleMobileAdsSettings` 查找，放在普通 `Assets` 目录里的同类文件无法通过这个键读取。若没有可读取的配置，Google 会创建 `Assets/GoogleMobileAds/Resources/GoogleMobileAdsSettings.asset` 并调用 `AssetDatabase.SaveAssets()`。多个 `Resources` 目录中有同名配置时，Nova 在调用前列出冲突路径。

Google Mobile Ads Unity 11.7.0 的 `GoogleMobileAds.Editor.BuildPreProcessor.OnPreprocessBuild` 在每次构建前检查固定路径 `Assets/GoogleMobileAds/link.xml`。路径缺少文件时，它创建所需目录，并从 Google 包复制原厂裁剪规则。移动 Settings 或在其他位置保存同名 XML 都不会改变这项路径检查。Nova 包另外声明了加载取价所需的托管字段。[Nova 广告对象字段裁剪规则](../Scripts/Runtime/link.xml)

Settings 写入是持久项目改动，后续构建失败不自动恢复它；故障处理须核对实际资产与目标配置，不能把已写入当作原生依赖解析、构建或真机初始化已经成功。官方 SDK 的安装入口与版本边界见 [README](../../README.md#安装)。

## 5. 使用示例

在 Android 或 iOS 测试设备上，等 AdMob 初始化成功后，调用 `Nova.SDK.Get<AdPlugin>().TryOpenChannelDebugger(AdChannelType.AdMob, onError)` 即可请求打开 Google Ad Inspector。打开失败时，`onError` 在 Unity 主线程收到 Google 的错误消息。正常关闭检查器时无需处理回调。[Google Ad Inspector](https://developers.google.com/admob/unity/ad-inspector)

构建预处理写入的官方 Settings 是项目中的正式持久资产，必要时会创建目录和资产，不在构建失败后自动还原。目标平台 App ID、原厂广告位 ID 和用户同意是不同输入；`TagForUnderAgeOfConsent` 当前为不生效的预留字段。Banner 的 Vector2 位置按逻辑像素取整，拒绝 NaN/Infinity，位置会保留供下一次创建；原厂 SetPosition 失败不回滚已保存的位置期望。全屏过期在读取 Ready 时清理，没有后台过期计时器。

在 ConfigWindow 启用 AdMob 并导出目标坐标配置后，可以直接展示已缓存的插屏。以下片段使用广告聚合包的定向 API。 [广告聚合包 API 定位](../../README.md#跨包文档定位)

```csharp
async UniTask ShowAdMobInterstitialAsync(CancellationToken ct)
{
    await Nova.SDK.InitializeTask;
    if (!Nova.SDK.TryGet(out AdPlugin ad)) return;

    const AdChannelType channel = AdChannelType.AdMob;
    const AdFormat format = AdFormat.Interstitial;
    if (!ad.IsChannelReady(channel, format)) return;
    await ad.ShowChannelAsync(channel, format, ct: ct);
}
```

所选渠道未就绪时，示例结束本次操作。业务也可用 `RequestChannelAsync(channel, format, ct: ct)` 主动请求或等待正在加载的同一轮。需要让多个渠道共同参与时，可通过 `IAdPlugin.RequestAsync` 请求，再用 `IsReady` 和 `ShowAsync` 走聚合选择。展示通知和激励关闭结果由 `AdPlugin.Events` 发布。 [奖励示例](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/AdPluginEvents.md#11-使用示例`）

业务通过父包 `AdPlugin` / `IAdPlugin` 请求广告。MAX 的 Google adapter 广告位继续在 MAX 后台配置。iOS 双渠道共用应用级 Google App ID，两套渠道可以使用各自的广告位。

初始化顺序为等待 `MobileAds.Initialize` 成功回调 → 核对取消状态 → 应用静音配置 → 注册广告位 → 通知业务并安排全屏预加载。Android 原厂 SDK 要求在初始化后调用 `SetApplicationMuted`。本渠道当前不主动执行 UMP 更新、表单或 `CanRequestAds()` 检查。

## 日志与 Tag 筛选

排查首次播放时，先在广告请求日志中查 `reason=StartupPreload`，再看 `[SDK][AD][AdMob]` 的加载回调。加载成功后用 `IsChannelReady(AdChannelType.AdMob, format)` 确认当前可播状态。Banner 请求由页面触发，对应日志可在业务调用后查找。

在设备控制台筛选 `[SDK][AD][AdMob]` 可以查看本渠道的日志。RuntimeDebugger 的标签树由已安装的 Framework 提供。含 AdMob 专属节点的版本可选择 `SDK → AD → AdMob`，使用 Framework `0.7.11` 时可按完整标签文字筛选设备日志。初始化、加载成功、展示、关闭、Banner 操作及收益明细使用 Debug。加载失败的 Warning 会保留原厂错误码和消息，排查时一起核对 `format`、`placement` 和 `message`。

移动端加载价明细在 Android 或 iOS Player 中输出，编译时需要 `ENABLE_LOG`、`ENABLE_DEBUG_LOG`、`ENABLE_DEBUG_AND_ABOVE_LOG` 中任一宏，查看时打开 Debug 级别。Development Build 开关本身不决定这条日志是否编入。Editor 只能看到平台提示。在 Windows 上可同时筛选加载价与展示收益。

```bat
adb logcat -v time | findstr /C:"AD_OBJ_PRICE" /C:"原厂收益回调"
```

### 加载失败时看原厂消息

| 原厂消息 | 可以核对的内容 |
|---|---|
| `Ad unit doesn't match format` | 核对日志中的 `format`，再到 AdMob 后台确认该 `placement` 的广告格式。例如插屏请求需要插屏广告位。 |
| `No fill` | 本次请求没有可返回的广告。可以使用 Google 的对应平台和格式的测试广告位验证加载链路。 |
| `Publisher data not found` 或 `HTTP response code: 403` | 核对目标平台的 App ID、广告位的所属应用及 AdMob 后台的投放状态。单条 HTTP 状态码无法定位具体账号原因。 |

Google 的测试广告位按平台和格式分别列出。排查正式广告位时保留原始错误消息，便于对照厂商说明。[测试广告位](https://developers.google.com/admob/unity/test-ads) · [Google 加载错误说明](https://support.google.com/admob/answer/9905175)

## 插屏和激励的加载价格

Android 和 iOS 在当前广告的主线程加载成功回调内本地取价。正式构建关闭日志后也会执行。聚合比价使用单次展示美元，展示实收和后台收益上报由 `OnAdPaid` 触发。

| 平台 | 从本次广告读取的金额 |
|---|---|
| Android | 从原生广告的 `ResponseInfo` 取得胜出广告源，读取对应交易或该源直接持有的 USD 微单位金额。[Java 取价入口](../Plugins/Android/AdMobLoadedValueProbe.java) |
| iOS | 在全屏内容的 `GADPaidEventMonitor` 中核对消息源与本次内容对象相同，读取其 `_estimatedValue`，将 `GADAdValue.value` 的美元换算为微美元。[iOS 取价入口](../Plugins/iOS/AdMobLoadedPrice.mm) |

两端都校验币种和金额。Google 未提供金额、字段布局变化或候选金额冲突时，本次加载价为 0。取价依赖 SDK 内部字段。Unity 插件 11.7.0 声明 Android 原生依赖 25.5.0，iOS 的 Swift Package 从 13.12.0 起、CocoaPods 约束为 `~> 13.12`。升级后应按实际解析的原生版本对照同一广告的加载与展示日志。[C# 取价代理](../Scripts/Runtime/AdMobLoadedPriceProxy.cs)

在 Logcat 或 Xcode 控制台筛选 `AD_OBJ_PRICE`。单次展示美元价为 `valueMicros / 1,000,000`，千次展示美元价为 `valueMicros / 1,000`。例如，下面的广告以 `0.000988` USD 参与聚合比价。

```text
AD_OBJ_PRICE status=found currency=USD valueMicros=988 ecpmUSD=0.988 revenueUSD=0.000988
```

有效零价会同时记录 `status=found` 和 `valueMicros=0`，缺价会记录 `status=unavailable` 并给出 `reason`。展示后可用相同的 `format`、`placement` 和 `loadTicks` 找到「原厂收益回调」，对照两条日志的 `valueMicros`。同一广告位后续加载会得到新的 `loadTicks`。

展示金额以 Google 的 `OnAdPaid` 和其中的 `Precision` 为准。只看到加载价时，先核对是否已展示该条广告，以及 AdMob 账号是否启用了展示级广告收入。Nova 在有效 USD 收益回调中按单次美元金额通知业务，并按配置发起后台上报。加载价不会触发这两项动作。[Google 展示级广告收入说明](https://developers.google.com/admob/unity/impression-level-ad-revenue) · [加载与收益回调实现](../Scripts/Runtime/AdMobAdPlugin.Callbacks.cs)

配置 `AdPluginConfig.RevenueReportCmdName=AdRevenueReport` 后，`TrackAdMobRevenue` 通过基类 `StartRevenueReport` 发起协议。非 Banner 按次发送，Banner 在渠道内共用一份累计和存档，默认每 5 次发送累计金额及最后一次回调的广告位。派发后清批，网络失败会记录警告。独立 AdMob 当前没有单独的分析事件 `ad_ilrd`。[协议字段、加密及上报日志](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/INDEX.md#广告收益上报-proto-协议层`）

开屏保留已有 Debug 诊断。Android 可筛选 `AD_OBJ_PRICE`，iOS 可筛选 `[LoadedValueProbe] platform=iOS` 查看候选路径。开屏的加载结果固定填 0。

## 6. 关联

- 配置类型：[AdMobAdChannelConfig.md](./AdMobAdChannelConfig.md)
- 渠道基类：[AdChannelPluginBase.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/AdChannelPluginBase.md`）
- MAX 构建处理器：[MaxAdPluginBuildProcessor.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.max` 包内 `Nova/Doc/MaxAdPluginBuildProcessor.md`）
