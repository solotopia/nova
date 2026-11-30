/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  MaxAdPlugin.Visitors.cs
 * author:    yingzheng
 * created:   2026/5/15
 * descrip:   MaxAdPlugin 私有字段
 ***************************************************************/

using System.Threading;
using Cysharp.Threading.Tasks;
using System.Collections.Generic;
using System.Collections.Concurrent;
using NovaFramework.Runtime;
using NovaFramework.SDK.AdPlugin.Runtime;

namespace NovaFramework.SDK.MaxAdPlugin.Runtime
{
    public sealed partial class MaxAdPlugin
    {

        /// <summary>
        /// 插件唯一名称。
        /// </summary>
        public override string Name => "Max";

        /// <summary>
        /// 当前渠道枚举标识，返回 AppLovin MAX。
        /// </summary>
        public override AdChannelType Channel => AdChannelType.MAX;
#if NOVA_APPLOVIN_MAX

        /// <summary>
        /// 激励视频广告位 ID 列表，初始化后从已注册分组计划缓存，仅包含真实 ID。
        /// </summary>
        private IReadOnlyList<string> m_RVPlacementIds;

        /// <summary>
        /// 插屏广告位 ID 列表，初始化后从已注册分组计划缓存，仅包含真实 ID。
        /// </summary>
        private IReadOnlyList<string> m_InterPlacementIds;

        /// <summary>
        /// Banner 广告位 ID 列表，初始化后从已注册分组计划缓存，仅包含真实 ID。
        /// </summary>
        private IReadOnlyList<string> m_BannerPlacementIds;
        /// <summary>
        /// Banner 操作用的首个广告位 ID；列表为空时返回 null。
        /// </summary>
        private string BannerPlacementId => m_BannerPlacementIds?.Count > 0 ? m_BannerPlacementIds[0] : null;

        /// <summary>
        /// Banner 自动刷新间隔，初始化时从 MaxAdChannelConfig 缓存，单位为秒。
        /// </summary>
        private int m_BannerAutoRefreshIntervalSeconds = 10;

        /// <summary>
        /// AppOpen 广告位 ID 列表，初始化后从已注册分组计划缓存，仅包含真实 ID。
        /// </summary>
        private IReadOnlyList<string> m_AppOpenPlacementIds;

        /// <summary>
        /// 当前全屏展示的真实广告位 ID，用于匹配原厂回调；终态或释放时清空。
        /// 全屏互斥由广告聚合层与渠道基类保证。
        /// </summary>
        private string m_ActiveFullscreenPlacementId;

        /// <summary>
        /// 激励视频展示挂起句柄；OnRVHidden / OnRVDisplayFailed 时 TrySetResult。
        /// </summary>
        private UniTaskCompletionSource<AdResult> m_RVTcs;

        /// <summary>
        /// 插屏展示挂起句柄；OnInterHidden / OnInterDisplayFailed 时 TrySetResult。
        /// </summary>
        private UniTaskCompletionSource<AdResult> m_InterTcs;

        /// <summary>
        /// AppOpen 展示挂起句柄；OnAppOpenHidden / OnAppOpenDisplayFailed 时 TrySetResult。
        /// </summary>
        private UniTaskCompletionSource<AdResult> m_AppOpenTcs;

        /// <summary>
        /// RV 奖励标记：OnRVReceivedReward 置 true，OnRVHidden 读取后清零。
        /// </summary>
        private bool m_RVRewarded;

        /// <summary>
        /// Banner 当前停靠位置，默认 BottomCenter。
        /// </summary>
        private MaxSdkBase.AdViewPosition m_BannerPosition = MaxSdkBase.AdViewPosition.BottomCenter;

        /// <summary>
        /// 已创建 native Banner view 的身份记录；同 ID 重建会获得新标识，拒绝已入队的旧回调。
        /// 原厂回调可来自后台线程，身份读取使用并发字典。
        /// </summary>
        private readonly ConcurrentDictionary<string, object> m_CreatedBannerViews = new();

        /// <summary>本渠道是否持有 MAX 的静态 Banner 订阅，独立于当前视图数量。</summary>
        private bool m_BannerCallbacksRegistered;

        /// <summary>
        /// MAX SDK 返回的国家代码，InitializedCallback 中赋值，用于调试和数据上报。
        /// </summary>
        private string m_CountryCode;

        /// <summary>
        /// MAX 初始化完成时缓存的用户是否已作出广告隐私授权决定。
        /// </summary>
        private bool m_IsUserConsentSet;

        /// <summary>
        /// MAX 初始化完成时缓存的用户广告隐私授权结果；仅在 m_IsUserConsentSet 为 true 时有明确语义。
        /// </summary>
        private bool m_HasUserConsent;

        /// <summary>
        /// MAX 初始化期间 Consent Flow 的业务等待信号；初始化完成、取消或失败时结束等待。
        /// </summary>
        private readonly UniTaskCompletionSource m_PrivacyFlowCompletionSource = new UniTaskCompletionSource();

        /// <summary>
        /// 收益打点用的变现插件缓存，由 GetRevenueMonetizeTracker 在首次可用时获取并保存。
        /// </summary>
        private IMonetizeTrackPlugin m_RevenueMonetizeTracker;

        /// <summary>
        /// 收益打点用的归因插件缓存，由 GetRevenueAttributionTracker 在首次可用时获取并保存。
        /// </summary>
        private IAttributionPlugin m_RevenueAttributionTracker;

        /// <summary>
        /// 收益打点用的通用插件缓存，由 GetRevenueEventTracker 在首次可用时获取并保存。
        /// </summary>
        private ITrackPlugin m_RevenueEventTracker;

        /// <summary>
        /// 当前收益派发会话，初始化时创建、释放时置空；派发时比对会话，避免继续调用已释放的插件。
        /// </summary>
        private object m_RevenueTrackingSession;

        /// <summary>
        /// 全屏广告曝光关联状态锁；MAX 回调可能来自非 Unity 主线程。
        /// </summary>
        private readonly object m_FullscreenImpressionLock = new object();

        /// <summary>
        /// 各全屏格式、广告位最近一次展示的关联状态，其他广告位的晚到收益仍能找到原曝光。
        /// </summary>
        private readonly Dictionary<(AdFormat Format, string PlacementId), FullscreenImpressionContext> m_FullscreenImpressions = new();

        /// <summary>
        /// SDK 真实初始化成功门，启动中、失败、取消与释放均关闭加载与 Ready 查询。
        /// </summary>
        private bool m_IsSdkInitialized;

#endif

    }
}
