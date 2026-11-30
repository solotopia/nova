/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  MaxAdPlugin.Banner.cs
 * author:    yingzheng
 * created:   2026/5/15
 * descrip:   MaxAdPlugin Banner 广告逻辑与基类虚方法重写
 ***************************************************************/

using System;
using NovaFramework.Runtime;
using NovaFramework.SDK.AdPlugin.Runtime;
using UnityEngine;

namespace NovaFramework.SDK.MaxAdPlugin.Runtime
{
    public sealed partial class MaxAdPlugin
    {
#if NOVA_APPLOVIN_MAX
        /// <summary>
        /// Banner 控制固定操作配置首个 ID，就绪和收益查询必须使用同一广告位。
        /// </summary>
        protected override string ManagedBannerPlacementId => BannerPlacementId ?? string.Empty;

        /// <inheritdoc/>
        protected override string BannerLogTag => LogTag.Max;

        /// <summary>读取当前视图的身份标识。MAX 的全局回调只提供广告位 ID。</summary>
        /// <param name="placementId">已注册的真实广告位。</param>
        protected override object GetBannerView(string placementId)
            => m_IsSdkInitialized && m_CreatedBannerViews.TryGetValue(placementId, out var view) ? view : null;

        /// <summary>
        /// 首次请求时创建 Banner 并登记视图；原厂创建失败时撤回登记，允许下一次请求重建。
        /// </summary>
        /// <param name="placementId">广告位 ID。</param>
        private void RequestBanner(string placementId)
        {
            if (string.IsNullOrEmpty(placementId))
            {
                return;
            }

            if (m_CreatedBannerViews.TryGetValue(placementId, out var existing))
            {
                RestoreBannerVisibility(placementId, existing);
                return;
            }
            if (!m_CreatedBannerViews.TryAdd(placementId, new object())) return;
            try
            {
                MaxSdk.CreateBanner(placementId, new MaxSdkBase.AdViewConfiguration(m_BannerPosition));
            }
            catch
            {
                m_CreatedBannerViews.TryRemove(placementId, out _);
                throw;
            }
            try { MaxSdk.SetBannerBackgroundColor(placementId, Color.white); }
            catch (Exception ex) { Log.Warning(LogTag.Max, $"Banner 背景色设置失败：placement={placementId}，{ex.Message}"); }
        }

        /// <inheritdoc/>
        protected override void SetBannerViewVisible(string placementId, object view, bool visible, bool afterLoad)
        {
            if (visible)
            {
                Log.Debug(LogTag.Max, $"Banner 发起原厂展示：format={AdFormat.Banner}，placement={placementId}。");
                MaxSdk.ShowBanner(placementId);
            }
            else if (!afterLoad)
            {
                // MAX 新建视图保持隐藏，被动刷新时无需再次停止或隐藏它。
                MaxSdk.HideBanner(placementId);
            }
        }

        /// <inheritdoc/>
        protected override void DestroyBannerView(string placementId)
        {
            if (m_CreatedBannerViews.TryRemove(placementId, out _)) MaxSdk.DestroyBanner(placementId);
        }

        /// <summary>
        /// 更新 Banner 停靠位置枚举。
        /// </summary>
        /// <param name="position">目标停靠位置。</param>
        public override void UpdateBannerPosition(BannerPosition position)
        {
            m_BannerPosition = ToMaxPosition(position);
            MaxSdk.UpdateBannerPosition(BannerPlacementId, m_BannerPosition);
        }

        /// <summary>
        /// 更新 Banner 屏幕坐标位置。
        /// </summary>
        /// <param name="position">目标原生坐标；Android 使用 dp，iOS 使用 points，当前直接取整传给 MAX。</param>
        public override void UpdateBannerPosition(Vector2 position)
            => MaxSdk.UpdateBannerPosition(BannerPlacementId, (int)position.x, (int)position.y);

        /// <summary>
        /// 按配置写入刷新间隔后开启 Banner 自动刷新。
        /// </summary>
        public override void StartBannerAutoRefresh()
        {
            MaxSdk.SetBannerExtraParameter(
                BannerPlacementId,
                "ad_refresh_seconds",
                m_BannerAutoRefreshIntervalSeconds.ToString());
            MaxSdk.StartBannerAutoRefresh(BannerPlacementId);
        }

        /// <summary>
        /// 停止 Banner 自动刷新。
        /// </summary>
        public override void StopBannerAutoRefresh()
        {
            MaxSdk.StopBannerAutoRefresh(BannerPlacementId);
        }

        /// <summary>
        /// 设置 Banner 宽度。
        /// </summary>
        /// <param name="width">目标原生宽度；Android 使用 dp，iOS 使用 points，当前直接取整传给 MAX。</param>
        public override void SetBannerWidth(float width)
            => MaxSdk.SetBannerWidth(BannerPlacementId, (int)width);

        /// <summary>
        /// 获取 Banner 自适应高度，缺省时由原厂读取当前方向的屏幕逻辑宽度。
        /// </summary>
        /// <param name="width">参考宽度，Android 使用 dp，iOS 使用 points。负值使用原厂全屏宽度。</param>
        /// <returns>原厂返回的逻辑高度。</returns>
        public override float GetAdaptiveBannerHeight(float width = -1f)
            => MaxSdkUtils.GetAdaptiveBannerHeight(width < 0f ? -1f : width);

        /// <summary>
        /// 设置 Banner 背景色。
        /// </summary>
        /// <param name="color">目标背景颜色。</param>
        public override void SetBannerBackgroundColor(Color color)
            => MaxSdk.SetBannerBackgroundColor(BannerPlacementId, color);

        /// <summary>
        /// 将 Nova BannerPosition 枚举映射到 MaxSdk 停靠位置。
        /// </summary>
        /// <param name="pos">Nova 定义的停靠位置枚举值。</param>
        /// <returns>对应的 MaxSdk 广告视图停靠位置。</returns>
        private static MaxSdkBase.AdViewPosition ToMaxPosition(BannerPosition pos) => pos switch
        {
            BannerPosition.Top => MaxSdkBase.AdViewPosition.TopCenter,
            BannerPosition.Bottom => MaxSdkBase.AdViewPosition.BottomCenter,
            BannerPosition.TopLeft => MaxSdkBase.AdViewPosition.TopLeft,
            BannerPosition.TopRight => MaxSdkBase.AdViewPosition.TopRight,
            BannerPosition.BottomLeft => MaxSdkBase.AdViewPosition.BottomLeft,
            BannerPosition.BottomRight => MaxSdkBase.AdViewPosition.BottomRight,
            _ => MaxSdkBase.AdViewPosition.BottomCenter,
        };

        /// <summary>
        /// 复制 Banner 加载响应后于主线程推进状态并按既有业务期望恢复可见性。
        /// </summary>
        /// <param name="adUnitId">已注册的 Banner 真实 ID。</param>
        /// <param name="info">厂商加载响应，回调返回前复制。</param>
        private void OnBannerLoaded(string adUnitId, MaxSdkBase.AdInfo info)
        {
            Log.Debug(LogTag.Max, $"收到原厂 Banner 加载成功回调：format={AdFormat.Banner}，placement={adUnitId}，network={info?.NetworkName}，revenueUSD={FormatRevenue((decimal)GetMaxRevenue(info))}，precision={info?.RevenuePrecision}。");
            if (!AcceptMaxCallback(AdFormat.Banner, adUnitId, nameof(OnBannerLoaded))) return;
            if (!m_CreatedBannerViews.TryGetValue(adUnitId, out var view)) return;
            var result = BuildMaxLoadResult(AdFormat.Banner, adUnitId, info);
            PostAdCallbackToMainThread(() =>
            {
                // 入队后可能销毁并重建同 ID 视图，只有原身份仍有效时才接受结果。
                if (!m_CreatedBannerViews.TryGetValue(adUnitId, out var current) || !ReferenceEquals(current, view)) return;
                RaiseAdLoaded(result);
            });
        }

        /// <summary>
        /// 复制 Banner 加载错误，主线程仅处理回调到达时所属视图的失败。
        /// </summary>
        /// <param name="adUnitId">失败 Banner 真实 ID。</param>
        /// <param name="err">原厂错误，保留错误码和消息。</param>
        private void OnBannerLoadFailed(string adUnitId, MaxSdkBase.ErrorInfo err)
        {
            Log.Debug(LogTag.Max, $"Banner 加载失败回调：format={AdFormat.Banner}，placement={adUnitId}，code={(err == null ? -1 : (int)err.Code)}，message={err?.Message}。");
            if (!AcceptMaxCallback(AdFormat.Banner, adUnitId, nameof(OnBannerLoadFailed))) return;
            if (!m_CreatedBannerViews.TryGetValue(adUnitId, out var view)) return;
            var result = new AdLoadResult
            {
                Success = false,
                Format = AdFormat.Banner,
                PlacementId = adUnitId,
                ErrorCode = err == null ? -1 : (int)err.Code,
                ErrorMessage = err?.Message ?? "MAX 未提供 Banner 加载错误。",
            };
            PostAdCallbackToMainThread(() =>
            {
                if (m_CreatedBannerViews.TryGetValue(adUnitId, out var current) && ReferenceEquals(current, view))
                    RaiseAdLoadFailed(result);
            });
        }

        /// <summary>
        /// 已注册 Banner 点击回调排入主线程上报。
        /// </summary>
        /// <param name="adUnitId">点击的 Banner 真实 ID。</param>
        /// <param name="info">厂商响应，此处不保留。</param>
        private void OnBannerClicked(string adUnitId, MaxSdkBase.AdInfo info)
        {
            Log.Debug(LogTag.Max, $"Banner 点击回调：format={AdFormat.Banner}，placement={adUnitId}，network={info?.NetworkName}。");
            if (!AcceptMaxCallback(AdFormat.Banner, adUnitId, nameof(OnBannerClicked))) return;
            PostAdCallbackToMainThread(() => TrackAdClick(AdFormat.Banner, adUnitId));
        }

        /// <summary>
        /// 每次 Banner impression 立即上报；当前渠道内全部 Banner 累计 ILRD，保留主线程文件片段持久化。
        /// </summary>
        /// <param name="adUnitId">收益 Banner 真实 ID。</param>
        /// <param name="info">厂商收益响应，立即复制后使用。</param>
        private void OnBannerRevenuePaid(string adUnitId, MaxSdkBase.AdInfo info)
        {
            Log.Debug(LogTag.Max, $"Banner 收益回调：format={AdFormat.Banner}，placement={adUnitId}，network={info?.NetworkName}，revenueUSD={FormatRevenue((decimal)GetMaxRevenue(info))}，precision={info?.RevenuePrecision}。");
            if (!AcceptMaxCallback(AdFormat.Banner, adUnitId, nameof(OnBannerRevenuePaid))) return;
            var snapshot = new MaxAdInfoSnapshot(info);
            RaiseRevenueImmediately(new AdEvent
            {
                Format = AdFormat.Banner,
                PlacementId = adUnitId,
                Network = snapshot.NetworkName,
                Revenue = snapshot.Revenue,
                Currency = "USD",
                Precision = snapshot.RevenuePrecision,
            }, () =>
            {
                TrackMaxAdImpression(AdFormat.Banner, adUnitId, snapshot);
                TrackMaxBannerIlrdAggregated(adUnitId, snapshot);
            });
        }

        /// <summary>
        /// 记录展开页收起。原厂继续展示同一横幅，保留其就绪状态和报价。
        /// </summary>
        /// <param name="adUnitId">折叠的 Banner 真实 ID。</param>
        /// <param name="info">厂商响应，此处不保留。</param>
        private void OnBannerCollapsed(string adUnitId, MaxSdkBase.AdInfo info)
        {
            Log.Debug(LogTag.Max, $"Banner 展开页收起回调：format={AdFormat.Banner}，placement={adUnitId}，network={info?.NetworkName}。");
            AcceptMaxCallback(AdFormat.Banner, adUnitId, nameof(OnBannerCollapsed));
        }
#endif
    }
}
