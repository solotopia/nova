# IBannerControl

**类签名**：`public interface IBannerControl`  
**命名空间**：`NovaFramework.Runtime`

Banner 广告专属控制接口，供 `IAdPlugin` 聚合使用。MAX 与独立 AdMob 的启动预加载只处理全屏广告，Banner 由页面按需请求。

## 当前公开 API

```csharp
public interface IBannerControl
{
    void ShowBanner();
    void HideBanner();
    void DestroyBanner();
    void UpdateBannerPosition(BannerPosition position);
    void UpdateBannerPosition(Vector2 position);
    void StartBannerAutoRefresh();
    void StopBannerAutoRefresh();
    void SetBannerWidth(float width);
    float GetAdaptiveBannerHeight(float width = -1f);
    void SetBannerBackgroundColor(Color color);
}
```

## 关键语义

- `ShowBanner()` 只尝试立即显示。`HideBanner()` 在 `RequestBannerAsync` 等待期间会撤回本次自动显示，让加载继续。
- 首次加载时先隐藏，再在没有就绪 Banner 时调用 `ShowBanner()`，加载成功后仍保持隐藏。此时若页面仍需展示，再调用 `ShowBanner()` 即可复用已加载的横幅。
- `DestroyBanner()` 释放当前 Banner。MAX 和 AdMob 支持在同一帧重新请求同一广告位，新视图等待自己的加载结果。
- 枚举位置与像素位置两套定位 API 并存。
- 自动刷新、宽度、自适应高度、背景色只对支持这些能力的渠道实现生效。

当前聚合首次 `ShowBanner()` 会重新选择当前就绪渠道，支持先前请求失败后后台加载成功、或业务取消等待后才完成的加载；已有显示实例则继续使用原渠道，不因新的预加载结果或刷新期间 Ready 暂时变化而切换归属。预加载成功只建立候选，不表示已经显示。

隐藏、销毁、位置、刷新、尺寸和背景色控制优先投递给已显示实例所属渠道，首次显示前才回退到有效的预加载候选；两者都没有时可能无操作。`HideBanner()` 保留归属，`DestroyBanner()` 清除归属和候选，旧请求返回也不会恢复本轮候选。不能据 void 返回证明原生 UI 已改变；具体 `AdPlugin` 另有 `TryShowBanner()`，其 true 仅代表显示调用正常发出且归属仍有效，不能当作曝光回调，它不是 `IBannerControl` 的新增成员。

MAX 实现刷新、宽度、自适应高度和背景色控制。调用 `GetAdaptiveBannerHeight()` 时 MAX 按当前方向的屏幕逻辑宽度计算。指定宽度和读取高度时，Android 使用 dp，iOS 使用 points。无有效控制目标或渠道不支持时返回 `-1f`。独立 AdMob 支持显示、隐藏、销毁和位置更新。

具体类 `Nova.SDK.Get<AdPlugin>()` 提供 `RequestBannerAsync(ct: ct)`，默认加载后自动显示一个 Banner。传 `AdChannelType.AdMob` 或 `AdChannelType.MAX` 可指定渠道，传 `autoShow: false` 可仅预加载。请求中隐藏会保留缓存，销毁则结束本次请求。定向调用使用 `HideChannelBanner(channel)`、`DestroyChannelBanner(channel)` 和 `TryShowChannelBanner(channel)`。[广告聚合包 API 定位](../../INDEX.md#sdk--kit-包文档发现)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/AdPlugin.md#一次请求并显示-banner`）

## 关联文档

- [IAdPlugin.md](IAdPlugin.md)
- [../../Definitions/Data.md](../../Definitions/Data.md)
