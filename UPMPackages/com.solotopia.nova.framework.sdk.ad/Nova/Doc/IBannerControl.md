# IBannerControl

**类签名**：`public interface IBannerControl`
**命名空间**：`NovaFramework.Runtime`

Banner 广告专属控制接口，聚合 Banner 超出三段式之外的额外控制方法；`IAdPlugin` 继承此接口。

---

## §2 文件表

| 文件 | 类 | 说明 |
|---|---|---|
| [IBannerControl.cs](../../README.md#跨包文档定位)（`com.solotopia.nova.framework` 包内 `Scripts/Runtime/Modules/SDK/Plugins/Ad/IBannerControl.cs`） | `IBannerControl` | 接口全部定义 |

---

## §5 完整公开 API

```csharp
public interface IBannerControl
{
    /// 显示已加载的 Banner 广告。
    void ShowBanner();

    /// 隐藏 Banner 广告（不销毁，可再次 ShowBanner 恢复）。
    void HideBanner();

    /// 销毁 Banner 广告实例并释放资源。
    void DestroyBanner();

    /// 通过枚举更新 Banner 停靠位置。
    void UpdateBannerPosition(BannerPosition position);

    /// 更新 Banner 原生视图坐标；单位由渠道实现约定。
    void UpdateBannerPosition(Vector2 position);

    /// 开启 Banner 自动刷新（仅 MAX 有效）。
    void StartBannerAutoRefresh();

    /// 停止 Banner 自动刷新（仅 MAX 有效）。
    void StopBannerAutoRefresh();

    /// 设置 Banner 原生宽度（MAX：Android dp / iOS points）。
    void SetBannerWidth(float width);

    /// 获取原生自适应高度（MAX：Android dp / iOS points）；不支持时返回 -1。
    float GetAdaptiveBannerHeight(float width = -1f);

    /// 设置 Banner 背景色（仅 MAX 有效）。
    void SetBannerBackgroundColor(Color color);
}
```

> 各控制方法在 Unity 主线程调用。首次显示时聚合选择就绪渠道，之后沿用该实例。`AdPlugin.TryShowBanner()` 返回是否发出显示调用，实际曝光由广告平台记录。[Banner 归属](./AdPlugin.md#7-请求展示和渠道所有权)

`RequestBannerAsync` 首次加载期间，隐藏会撤回本次自动显示。此时若还没有就绪的 Banner，调用 `ShowBanner()` 只会尝试立即显示。等原请求成功且页面仍需展示，再手动显示即可。加载期间销毁会结束本次请求。[请求期间各项操作的结果](./AdPlugin.md#一次请求并显示-banner)

MAX 的 Banner 使用原生逻辑单位，Android 为 dp，iOS 为 points。`GetAdaptiveBannerHeight()` 默认把 `-1f` 传给 MAX，由原厂按当前屏幕方向的逻辑宽度计算高度。指定宽度时按相同单位传入，返回高度也按原生逻辑单位换算到 Canvas。`SetBannerWidth` 和向量坐标仍先取整数再传给 MAX。

在主线程销毁 Banner 后，可以同一帧再次请求。对于通用预加载 `RequestAsync(AdFormat.Banner)`，销毁正在加载的视图会结束该视图所在组的等待，其他仍在加载的组可以完成通用请求。

---

## §11 使用示例

MAX 和独立 AdMob 的启动预加载只处理全屏广告。页面需要 Banner 时，使用具体类 `Nova.SDK.Get<AdPlugin>().RequestBannerAsync(ct: ct)` 主动加载，成功后默认显示。加载中也可以调用下方的隐藏或销毁接口。以下示例演示按需加载后手动显示。 [默认自动显示与取消规则](./AdPlugin.md#一次请求并显示-banner)

```csharp
// 通过 IAdPlugin 直接调用（IAdPlugin 继承 IBannerControl，无需额外转型）
var ad = Nova.SDK.Get<IAdPlugin>();

async UniTask ShowBanner(CancellationToken ct)
{
    // 未注册或加载失败返回 Success=false；仅成功后操作 Banner。
    var loaded = await ad.RequestAsync(AdFormat.Banner, ct: ct);
    if (!loaded.Success) return;

    // 设置位置后展示
    ad.UpdateBannerPosition(BannerPosition.Bottom);
    ad.ShowBanner();
}

// 隐藏与销毁
void HideBanner() => ad.HideBanner();
void DestroyBanner() => ad.DestroyBanner();

// 查询原生自适应高度；布局使用时按目标平台与 Canvas 进行单位换算。
float nativeHeight = ad.GetAdaptiveBannerHeight();
```

---

## §13 关联文档

- [IAdPlugin.md](./IAdPlugin.md) — 继承 IBannerControl 的聚合调度接口
- [AdChannelPluginBase.md](./AdChannelPluginBase.md#banner-控制) — MAX 和 AdMob 共用的显隐、刷新和销毁流程
- [Data.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework` 包内 `Docs/Runtime/Modules/SDK/Definitions/Data.md`） — BannerPosition 枚举
