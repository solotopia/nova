# NativeComponent

**类签名**：`[DisallowMultipleComponent] public sealed partial class NativeComponent : FrameworkComponent`  
**命名空间**：`NovaFramework.Runtime`  
**全局访问**：`Nova.Native`

`NativeComponent` 是 Nova 访问操作系统原生能力的场景门面。当前正式能力覆盖**通知授权状态查询、显式请求、打开应用设置、精准打开通知设置、应用内评价请求、可选自身 APK 安装、设备地区信息和指定外部应用查询**；JNI、P/Invoke、平台状态映射、并发请求协调与回调清理由 `NativeManager` 承担。

它不负责 APNs / FCM Token 注册、远程消息接收、通知展示策略或业务弹窗策略。这些能力属于对应 SDK 或业务层。

## 文件拆分

| 文件 | 说明 |
|---|---|
| [NativeComponent.cs](../../../../Scripts/Runtime/Modules/Native/NativeComponent.cs) | `Awake` / `Start` / `OnDestroy` 与公开原生能力 API |
| [NativeComponent.AppInstall.cs](../../../../Scripts/Runtime/Modules/Native/NativeComponent.AppInstall.cs) | 可选自身 APK 安装、来源许可查询与显式设置薄门面 |
| [NativeComponent.Visitors.cs](../../../../Scripts/Runtime/Modules/Native/NativeComponent.Visitors.cs) | Manager 类型、初始化配置与私有 Manager 引用 |
| [Managers/Interfaces/INativeManager.cs](../../../../Scripts/Runtime/Modules/Native/Managers/Interfaces/INativeManager.cs) | 原生能力 Manager 公共契约 |
| [NativeManager 实现目录（Managers/Implements/）](../../../../Scripts/Runtime/Modules/Native/Managers/Implements/) | 默认实现、并发协调与 Android / iOS / 非移动平台分发 |

## 公开 API

```csharp
public string CurNativeManagerTypeName { get; }
public NativeManagerConfig NativeManagerConfig { get; }

public UniTask<NotificationPermissionStatus> GetNotificationPermissionStatusAsync(
    CancellationToken ct = default);

public UniTask<NotificationPermissionResult> RequestNotificationPermissionAsync(
    NotificationAuthorizationOptions options = NotificationAuthorizationOptions.Alert |
                                               NotificationAuthorizationOptions.Sound |
                                               NotificationAuthorizationOptions.Badge,
    CancellationToken ct = default);

public UniTask<InAppReviewRequestResult> RequestInAppReviewAsync(
    CancellationToken ct = default);

public UniTask<bool> OpenAppSettingsAsync();

public UniTask<bool> OpenNotificationSettingsAsync();

public DeviceRegionInfo ReadDeviceRegionInfo(DeviceRegionFields fields);
public NativeReadResult<bool> QueryPackageAvailability(string packageName);
public NativeReadResult<bool> CanOpenUrl(string url);

public bool IsAppInstallEnabled { get; }
public UniTask<bool> CanRequestPackageInstallsAsync(CancellationToken ct = default);
public UniTask<bool> OpenPackageInstallSettingsAsync();
public UniTask<NativeAppInstallResult> InstallApkAsync(string apkPath, CancellationToken ct = default);
```

- `GetNotificationPermissionStatusAsync` 返回当前操作系统状态。
- `RequestNotificationPermissionAsync` 是 Native 模块提供的显式请求入口；Native 模块初始化和场景启动不会自动弹窗。其他 SDK 插件可按自身配置调用该门面，例如 Firebase 插件的 `AutoRequestNotificationPermission` 默认会在 Firebase 依赖初始化成功后调度一次请求，实际请求等待全 SDK 初始化完成并确认应用仍在前台后执行。
- `RequestInAppReviewAsync` 只能由业务在完成有价值流程后的合适时机显式调用；框架初始化、场景启动和方法所在页面打开时都不会自动请求。
- `OpenAppSettingsAsync` 打开当前应用的系统设置根页。
- `OpenNotificationSettingsAsync` 只打开当前应用的通知设置页；不支持或无法精准跳转时直接返回 `false`，绝不回退到应用设置页。
- 两个设置入口返回 `true` 都只表示框架已成功发起对应的系统跳转请求，不保证用户已经看到目标页面或修改了任何设置。
- 通知/评价的 `CancellationToken` 只取消当前调用方等待；APK 安装为独占操作，取消会停止准备并放弃未完成 session。

## 读取手机地区、时区和外部应用

在 `NativeComponent.Start` 完成后的业务入口，从 Unity 主线程调用。一次传入需要的字段，当场得到结果。系统设置、漫游、换卡或网络切换后，需要最新结果就再读一次。

| 项目组想知道什么 | 使用的字段或接口 | 返回值能说明什么 |
|---|---|---|
| 手机设置的地区、语言、时区 | `RegionCode`、`LanguageCode`、`TimeZoneId` | Android、iOS 均支持。iOS 的语言代码来自系统提供给当前应用的首选语言，可能受应用单独设置影响。时区 ID 例如 `Asia/Shanghai`。用户可以修改这些设置。 |
| SIM 归属国、运营商、卡状态 | `SimCountryCode`、`SimOperatorCode`、`SimState` | Android 读取默认电话订阅的国家码、运营商数字代码（MCC+MNC）与 Android 原生卡状态整数。双卡手机的其他卡不在结果内。iOS 返回 `Unsupported`。 |
| 当前蜂窝网所在国家、设备有无电话系统服务 | `CellularNetworkCountryCode`、`TelephoneServiceAvailable` | Android 的蜂窝国家码可能与 SIM 归属国不同。电话服务可用只说明能取得该系统服务，不能证明已插卡或蜂窝网络已连接。iOS 返回 `Unsupported`。 |
| 当前应用可见的网络中有无 VPN | `VpnActive` | Android 按需启用，先检查活动网络，再检查其余可见网络。发现任一 VPN 为 `true`；所有可见网络均已查清且没有 VPN（含没有可见网络）为 `false`。缺少权限或服务，或有网络无法查清且未发现 VPN 时，为 `Unavailable`。iOS 返回 `Unsupported`。 |
| Android 能否看到指定应用 | `QueryPackageAvailability(packageName)` | 可直接传入任意合法 Android 包名，每次查一个。返回 `Available / true` 表示游戏能看到该包；`Available / false` 表示目标未安装或对游戏不可见，无法区分两种情况。包名格式无效返回 `Unavailable`。 |
| iOS 能否打开外部应用链接 | `CanOpenUrl(url)` | 传完整 URL，先登记其 scheme。有效结果为 `true` 表示至少有一个处理程序可以打开这个 URL；调用时不会打开它，也无法据此确定特定应用的身份。 |

```csharp
using NovaFramework.Runtime;

// 放在已有业务方法内。只查手机地区与时区。
var info = Nova.Native.ReadDeviceRegionInfo(DeviceRegionFields.RegionCode | DeviceRegionFields.TimeZoneId);
if (info.RegionCode.Status == NativeReadStatus.Available)
{
    string deviceRegion = info.RegionCode.Value;
    // 在这里使用项目需要的地区设置。
}
```

九个字段以及两种外部应用查询均先检查 `.Status`，仅在 `Available` 时使用 `.Value`。`NotRequested` 指该字段这次没有查；`Disabled` 适用于未开启的 Android VPN 查询或未登记的 iOS scheme；`Unsupported` 指平台或所选 Manager 没有这项能力；`Unavailable` 指本次没有有效结果。不要把后三者当作“无 SIM”“无 VPN”或“未安装”。Editor 不能代替 Android/iOS 真机。已有自定义 Manager 可选择实现 `INativeDeviceInfo`。

**构建时按需声明。** 在启动场景实际使用的 Native 组件设置中，`EnableAndroidVpnQuery` 默认关闭，`AndroidQueryPackages` 和 `IOSQuerySchemes` 默认空。Android 包查询可直接调用。需要扩大已知目标的系统可见范围时，再把其包名填入 `AndroidQueryPackages` 并重新构建。iOS 则先登记要查询的 scheme 并重新构建。Android VPN 用普通权限 `ACCESS_NETWORK_STATE`，已有 SDK 或构建模板也可能声明它；SIM/蜂窝基础查询无需电话状态或定位权限。配置的 Android 包名写入 Manifest 的 `<queries>`。空列表仍能查询系统已对游戏可见的包，本功能不申请 `QUERY_ALL_PACKAGES`；iOS 生成 `Info.plist` 的 `LSApplicationQueriesSchemes`，按链接时使用的 iOS SDK 计算所有来源的总数。iOS 15–26 SDK 最多 50 项，iOS 27 及以上 SDK 最多 25 项；Apple 从 iOS 27 起将此查询标记为弃用。合并后超过 50 项会阻止 Unity 导出；26–50 项由 Xcode 按实际链接的 SDK 检查。以上查询均不会弹系统授权框。核对最终清单和实际用途，若向服务器发送结果，按项目实际数据用途填写商店披露。 [Android 定向包查询](https://developer.android.com/training/package-visibility/declaring) · [Apple 可打开的 URL 与声明上限](https://developer.apple.com/documentation/uikit/uiapplication/canopenurl%28_%3A%29)

**另外两种国家码。** 项目若要知道当前出口 IP 所在国家，使用项目已有服务与 `Nova.Network` 发起查询。请求时刻、缓存有效期和失败处理由该服务约定。若要立即读取广告渠道已给出的国家码，在 SDK 初始化后的业务入口使用下方示例。返回 `false` 表示当前没有可用的渠道值，调用不发网络请求、不等待渠道初始化。项目自行决定如何处理缺值。

```csharp
using NovaFramework.Runtime;

// 放在已有业务方法内。
if (Nova.SDK.TryGet<IAdPlugin>(out var ad) && ad.TryGetCountryCode(out string countryCode))
{
    // countryCode 为广告渠道已提供的国家码。
}
```

## 通知状态与请求选项

### NotificationPermissionStatus

| 状态 | 含义 |
|---|---|
| `Unknown` | 原生层返回未知值或查询失败。 |
| `Unsupported` | 当前平台不支持该通知权限能力。 |
| `NotDetermined` | 用户尚未作出通知授权选择。 |
| `Denied` | 用户拒绝，或系统通知总开关已关闭。 |
| `Authorized` | 已获得完整通知授权。 |
| `Provisional` | iOS 静默临时授权，通知默认只进入通知中心。 |
| `Ephemeral` | iOS App Clip 临时授权。 |

`NotificationAuthorizationOptions` 支持 `Alert`、`Sound`、`Badge` 与 iOS 专用的 `Provisional`；`None` 及未知位不能用于请求。默认值为 `Alert | Sound | Badge`。

`NotificationPermissionResult` 同时返回原生请求流程是否完成（`IsOperationSuccessful`）、请求后重新读取的权威 `Status`，以及可选的 `ErrorCode`、`ErrorDomain`、`ErrorMessage`。用户拒绝是已完成的系统请求，不等同于原生调用失败。

## 应用内评价请求

`RequestInAppReviewAsync` 的结果只描述 Nova 是否已将请求交给平台原生流程。系统控制是否展示提示，且不会向 Nova 回传用户是否评价、评价内容或提交结果。

| `InAppReviewRequestStatus` | 含义 |
|---|---|
| `Unsupported` | 当前平台或系统版本不支持该能力。 |
| `Unavailable` | 当前没有可用于发起请求的前台原生界面。 |
| `RequestDispatched` | 已交给平台原生流程；不表示系统实际展示提示或用户完成评价。 |
| `Failed` | 原生桥接或平台请求链报告技术失败，详情见 `ErrorMessage`。 |

`InAppReviewRequestResult.IsRequestDispatched` 仅在 `Status == RequestDispatched` 时为 `true`。业务层应自行决定触发时机与频率，不要把它当作用户评价完成事件，也不要在每次按钮点击时连续请求。

## 生命周期与并发语义

1. `Awake()` 通过 `Util.TypeCreator` 创建 `INativeManager`，但 Native 模块自身不查询、不请求权限也不发起应用内评价。
2. `Start()` 调用 `Initialize(NativeManagerConfig)`；Native 初始化同样不会发起系统提示，上层 SDK 插件或业务仍可在之后显式调用通知权限请求门面。
3. 相同 `NotificationAuthorizationOptions` 的并发请求共享同一次底层系统请求。
4. 不同选项的请求会等待前一请求完成后再执行，后续参数不会被静默覆盖。
5. 并发 `RequestInAppReviewAsync` 共享同一次底层系统请求；每个调用方仍可独立取消等待。
6. Nova 的 Manager 关闭链负责统一取消等待者并丢弃迟到回调；`NativeComponent.OnDestroy()` 只断开自身引用。

## 平台行为

- **Android**：Android 13（API 33）及以上通过 `POST_NOTIFICATIONS` 请求运行时权限；Android 7（API 24）及以上同时读取应用通知总开关。`OpenAppSettingsAsync` 打开当前应用详情设置，`OpenNotificationSettingsAsync` 仅在 Android 8（API 26）及以上通过 `ACTION_APP_NOTIFICATION_SETTINGS` 精准打开当前应用通知设置。Android 的 `options` 仅用于保持统一 API，具体展示能力仍由通知渠道决定。
- **iOS**：原生桥接在 `requestAuthorization` 完成后再次读取 `UNNotificationSettings`，并将回调切回主队列后进入 Unity 托管层。`OpenAppSettingsAsync` 打开当前应用设置根页；`OpenNotificationSettingsAsync` 仅在 iOS 15.4 及以上精准打开当前应用通知设置。
- **应用内评价**：Android 在当前 Activity 上执行平台两阶段原生请求；iOS 仅在 iOS 16 及以上、主线程且存在 `foregroundActive` 的 `UIWindowScene` 时调用系统接口。iOS 多窗口时会选择首个前台活动场景；低于 iOS 16 返回 `Unsupported`，没有前台场景返回 `Unavailable`。
- **Editor / 非移动平台**：通知查询返回 `Unsupported`；通知请求以成功完成且状态为 `Unsupported` 结束；应用内评价返回 `Unsupported`；两种设置页入口都返回 `false`。

构建链会向 Android 受控主 Manifest 声明 `POST_NOTIFICATIONS`，并在 iOS 工程链接 `UserNotifications.framework` 与 `StoreKit.framework`；它不会注入 Push capability、`aps-environment` 或 APNs 后台模式。

## 使用示例

```csharp
NotificationPermissionStatus status =
    await Nova.Native.GetNotificationPermissionStatusAsync(ct);

if (status == NotificationPermissionStatus.NotDetermined)
{
    NotificationPermissionResult result = await Nova.Native.RequestNotificationPermissionAsync(ct: ct);
    if (!result.IsOperationSuccessful)
    {
        Log.Warning(LogTag.Base, "通知权限请求失败：{0}", result.ErrorMessage);
    }
}
else if (status == NotificationPermissionStatus.Denied)
{
    await Nova.Native.OpenNotificationSettingsAsync();
}
```

上例只演示业务主动触发的路径；是否关闭 SDK 插件的自动请求、何时由业务再次提示用户、拒绝后的产品策略均由业务决定。若业务希望打开应用设置根页而非通知页，应显式调用 `OpenAppSettingsAsync()`；不能把 `false` 自动改为调用后者。

## 应用内评价使用示例

```csharp
InAppReviewRequestResult result = await Nova.Native.RequestInAppReviewAsync(ct);
if (result.Status == InAppReviewRequestStatus.Failed)
{
    Log.Warning(LogTag.Base, "应用内评价请求失败：{0}", result.ErrorMessage);
}
```

上例只代表业务在合适时机请求系统流程。`RequestDispatched` 不是用户评价完成、系统提示展示或提交成功的信号。

## Sample 演示位置

要在手机上实测，运行 **MainDemo → 2.Modules 模块库 → 2.17 Native 原生能力组件**。在页面前部勾选本次要看的地区、时区、SIM、蜂窝网或 VPN 字段，点“读取所选字段”后逐项看状态和值。查询外部应用时，可点“切换示例目标”对比已登记和未登记的结果，也可在 Android 输入准确包名、在 iOS 输入完整 URL。Android 可直接输入未登记的合法包名并查询；要为已知目标扩大可见范围，再登记包名并重建。iOS 换用新的 scheme 要先登记并重新构建。VPN 开关与示例名单只配置在 MainDemo 场景实例中，框架默认设置保持关闭、空列表。若正式包也启用 MainDemo 为构建场景，演示配置会一同进入最终清单。发行前可移出演示场景或关闭它的查询配置。

MainDemo 的 `2.Modules > 2.17 Native` 页面演示查询通知权限、请求 `Alert | Sound | Badge`、请求 iOS `Provisional`、打开当前应用设置根页，以及精准打开当前应用通知设置。精准入口返回 `false` 时 Demo 只显示“不支持或启动失败”，不会自动回退到应用设置；用户可在从系统设置返回后点击“查询通知状态”手动刷新。

同页另有「Android 应用内评价测试」与「iOS 应用内评价测试」两个显式按钮；二者均调用唯一公开门面 `Nova.Native.RequestInAppReviewAsync()`，不会伪造两套平台 API。Android / iOS 真机只启用当前平台对应按钮；Editor 与其他平台保留两个入口，以展示真实 `Unsupported` 回退。评价结果单独显示，`RequestDispatched` 只表示请求已交给系统流程，不表示系统提示实际展示、用户评价或提交成功。

先从 [当前 Framework 的 samples 声明](../../../../package.json) 找到 MainDemo，并以实际导入目录及其 `SamplePathManifest` 定位；按 [Sample 导入定位规则](../../../Onboarding/PROJECT_STRUCTURE.md#sample-的导入辅助工具与页面边界) 核实后，以下路径均相对于该 Sample 根，不能从 Framework 包根直接跨目录拼接。

- 页面源码：`Scripts/Runtime/UIs/DemoNativeView/DemoNativeView.cs`
- 页面 Prefab：`Prefabs/UIs/DemoNativeView/DemoNativeView.prefab`

Editor 中页面会展示真实的 `Unsupported` 结果，不模拟移动平台授权或应用内评价；系统弹窗、设置页跳转和应用内评价提示需要在目标设备上验证。iOS 应用内评价仅支持 iOS 16 及以上；系统是否显示提示和用户交互结果不向 Nova 回传。

## 验证边界

本文记录当前代码与构建链事实，不宣称已完成 Android 或 iOS 真机授权、应用内评价提示或设置页跳转验证。系统频控、平台差异和用户交互结果仍应在目标设备上定向验证。

## 关联文档

- [INativeManager.md](Managers/Interfaces/INativeManager.md)
- [NativeManagerBase.md](Managers/Implements/NativeManagerBase.md)
- [NativeManager.md](Managers/Implements/NativeManager.md)
- [NativeManagerConfig.md](Managers/Definitions/NativeManagerConfig.md)
- [NativeComponentInspector.md](../../../Editor/Inspectors/NativeComponentInspector/NativeComponentInspector.md)

## 可选自身 APK 安装

`IsAppInstallEnabled` 只说明当前 Manager 实现可选 `INativeAppInstaller` 且配置总门开启，不代表系统已授权或当前平台支持。`CanRequestPackageInstallsAsync(ct)` 查询来源许可，`OpenPackageInstallSettingsAsync()` 显式打开当前应用来源设置，`InstallApkAsync(apkPath, ct)` 显式安装；门面不承载 JNI 或验证算法。旧自定义 Manager 未实现扩展时安装返回 `Unsupported`，查询和设置入口返回 `false`。

```csharp
string apkPath = await Nova.App.DownloadAsync(ct); // 文件已提交，不代表已安装
NativeAppInstallResult result = await Nova.Native.InstallApkAsync(apkPath, ct);
if (result.Status == NativeAppInstallStatus.PermissionRequired)
{
    // 仅在用户选择允许来源后显式调用；返回应用后由用户再次发起安装。
    await Nova.Native.OpenPackageInstallSettingsAsync();
}
```

安装默认关闭，先在 Native Inspector 开启“允许 Android APK 安装”并重新构建。只支持 Android API 28+ 的完整自身包，同包名、严格有效签名、当前 signer 集合相同和递增 `versionCode`；系统来源许可与用户安装确认仍必需。此安装令牌会停止本次准备和未完成 session，语义与通知/评价的共享等待取消不同；已成功安装不可回滚。详细状态与依赖见 [INativeAppInstaller](Managers/Interfaces/INativeAppInstaller.md)。
