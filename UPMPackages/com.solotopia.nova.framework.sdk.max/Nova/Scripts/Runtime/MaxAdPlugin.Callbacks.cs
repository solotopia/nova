/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  MaxAdPlugin.Callbacks.cs
 * author:    yingzheng
 * created:   2026/5/15
 * descrip:   MaxSdk 全局事件回调注册与反注册
 ***************************************************************/

using System.Threading;
using Cysharp.Threading.Tasks;
using NovaFramework.Runtime;
using NovaFramework.SDK.AdPlugin.Runtime;

namespace NovaFramework.SDK.MaxAdPlugin.Runtime
{
    public sealed partial class MaxAdPlugin
    {
#if NOVA_APPLOVIN_MAX
        /// <summary>
        /// 订阅各格式 MaxSdk 回调；计划注册完成后、SDK 初始化成功后调用，不创建组或槽位。
        /// 只订阅已配置广告位的格式，同一格式的回调通过 adUnitId 区分广告位。
        /// </summary>
        private void RegisterCallbacks()
        {
            RegisterRVCallbacks();
            RegisterInterCallbacks();
            RegisterBannerCallbacks();
            RegisterAppOpenCallbacks();
        }

        /// <summary>
        /// 注册激励视频广告事件回调；m_RVPlacementIds 为空时跳过。
        /// 广告播放成功后先触发 OnAdDisplayedEvent，关闭后触发 OnAdHiddenEvent；
        /// 播放失败时 OnAdDisplayFailedEvent 必然触发，OnAdHiddenEvent 不一定触发。
        /// </summary>
        private void RegisterRVCallbacks()
        {
            if (m_RVPlacementIds == null || m_RVPlacementIds.Count == 0) return;

            // 激励视频加载成功时，将广告位和本次加载报价交给广告组。
            MaxSdkCallbacks.Rewarded.OnAdLoadedEvent += OnRVLoaded;
            // 加载失败时，将 MAX 的错误码和原因交给广告组。
            MaxSdkCallbacks.Rewarded.OnAdLoadFailedEvent += OnRVLoadFailed;
            // 激励视频开始展示时，通知业务展示成功。
            MaxSdkCallbacks.Rewarded.OnAdDisplayedEvent += OnRVDisplayed;
            // 展示失败时，返回失败结果并结束本次展示等待。
            MaxSdkCallbacks.Rewarded.OnAdDisplayFailedEvent += OnRVDisplayFailed;
            // 玩家点击激励视频时，上报该广告位的点击事件。
            MaxSdkCallbacks.Rewarded.OnAdClickedEvent += OnRVClicked;
            // 激励视频关闭时，把本次奖励状态随关闭结果通知业务。
            MaxSdkCallbacks.Rewarded.OnAdHiddenEvent += OnRVHidden;
            // 收到 MAX 的奖励通知时，标记本次展示已满足奖励条件。
            MaxSdkCallbacks.Rewarded.OnAdReceivedRewardEvent += OnRVReceivedReward;
            // 收到展示收益时，逐笔上报激励视频的曝光收入。
            MaxSdkCallbacks.Rewarded.OnAdRevenuePaidEvent += OnRVRevenuePaid;
            // 缓存的激励视频过期并重新加载后，更新广告信息和报价。
            MaxSdkCallbacks.Rewarded.OnExpiredAdReloadedEvent += OnRVExpiredAdReloaded;
        }

        /// <summary>
        /// 注册插屏广告事件回调；m_InterPlacementIds 为空时跳过。
        /// 广告播放成功后先触发 OnAdDisplayedEvent，关闭后触发 OnAdHiddenEvent；
        /// 播放失败时 OnAdDisplayFailedEvent 必然触发，OnAdHiddenEvent 不一定触发。
        /// </summary>
        private void RegisterInterCallbacks()
        {
            if (m_InterPlacementIds == null || m_InterPlacementIds.Count == 0) return;

            // 插屏加载成功时，将广告位和本次加载报价交给广告组。
            MaxSdkCallbacks.Interstitial.OnAdLoadedEvent += OnInterLoaded;
            // 加载失败时，将 MAX 的错误码和原因交给广告组。
            MaxSdkCallbacks.Interstitial.OnAdLoadFailedEvent += OnInterLoadFailed;
            // 插屏开始展示时，通知业务展示成功。
            MaxSdkCallbacks.Interstitial.OnAdDisplayedEvent += OnInterDisplayed;
            // 展示失败时，返回失败结果并结束本次展示等待。
            MaxSdkCallbacks.Interstitial.OnAdDisplayFailedEvent += OnInterDisplayFailed;
            // 玩家点击插屏时，上报该广告位的点击事件。
            MaxSdkCallbacks.Interstitial.OnAdClickedEvent += OnInterClicked;
            // 插屏关闭时，通知业务并结束本次展示等待。
            MaxSdkCallbacks.Interstitial.OnAdHiddenEvent += OnInterHidden;
            // 收到展示收益时，逐笔上报插屏的曝光收入。
            MaxSdkCallbacks.Interstitial.OnAdRevenuePaidEvent += OnInterRevenuePaid;
            // 缓存的插屏过期并重新加载后，更新广告信息和报价。
            MaxSdkCallbacks.Interstitial.OnExpiredAdReloadedEvent += OnInterExpiredAdReloaded;
        }

        /// <summary>
        /// 渠道初始化成功后订阅 Banner 事件。销毁或重建单个视图时沿用同一组订阅。
        /// </summary>
        private void RegisterBannerCallbacks()
        {
            if (m_BannerCallbacksRegistered || m_BannerPlacementIds == null || m_BannerPlacementIds.Count == 0) return;
            m_BannerCallbacksRegistered = true;
            try
            {
                // 横幅首次加载或刷新成功时，核对视图身份后交给基类处理。
                MaxSdkCallbacks.Banner.OnAdLoadedEvent += OnBannerLoaded;
                // 横幅加载失败时，核对视图身份后传递 MAX 的错误码和原因。
                MaxSdkCallbacks.Banner.OnAdLoadFailedEvent += OnBannerLoadFailed;
                // 玩家点击横幅时，上报该广告位的点击事件。
                MaxSdkCallbacks.Banner.OnAdClickedEvent += OnBannerClicked;
                // 收到横幅展示收益时，逐笔上报曝光收入，并计入本渠道的 Banner 累计收益。
                MaxSdkCallbacks.Banner.OnAdRevenuePaidEvent += OnBannerRevenuePaid;
                // 玩家收起横幅展开页时，记录收起事件，保留横幅的就绪状态。
                MaxSdkCallbacks.Banner.OnAdCollapsedEvent += OnBannerCollapsed;
            }
            catch
            {
                UnregisterBannerCallbacks();
                throw;
            }
        }

        /// <summary>
        /// 注册开屏广告事件回调；m_AppOpenPlacementIds 为空时跳过。
        /// 广告播放成功后先触发 OnAdDisplayedEvent，关闭后触发 OnAdHiddenEvent；
        /// 播放失败时 OnAdDisplayFailedEvent 必然触发，OnAdHiddenEvent 不一定触发。
        /// </summary>
        private void RegisterAppOpenCallbacks()
        {
            if (m_AppOpenPlacementIds == null || m_AppOpenPlacementIds.Count == 0) return;

            // 开屏广告加载成功时，将广告位和本次加载报价交给广告组。
            MaxSdkCallbacks.AppOpen.OnAdLoadedEvent += OnAppOpenLoaded;
            // 加载失败时，将 MAX 的错误码和原因交给广告组。
            MaxSdkCallbacks.AppOpen.OnAdLoadFailedEvent += OnAppOpenLoadFailed;
            // 开屏广告开始展示时，通知业务展示成功。
            MaxSdkCallbacks.AppOpen.OnAdDisplayedEvent += OnAppOpenDisplayed;
            // 展示失败时，返回失败结果并结束本次展示等待。
            MaxSdkCallbacks.AppOpen.OnAdDisplayFailedEvent += OnAppOpenDisplayFailed;
            // 玩家点击开屏广告时，上报该广告位的点击事件。
            MaxSdkCallbacks.AppOpen.OnAdClickedEvent += OnAppOpenClicked;
            // 开屏广告关闭时，通知业务并结束本次展示等待。
            MaxSdkCallbacks.AppOpen.OnAdHiddenEvent += OnAppOpenHidden;
            // 收到展示收益时，逐笔上报开屏广告的曝光收入。
            MaxSdkCallbacks.AppOpen.OnAdRevenuePaidEvent += OnAppOpenRevenuePaid;
            // 缓存的开屏广告过期并重新加载后，更新广告信息和报价。
            MaxSdkCallbacks.AppOpen.OnExpiredAdReloadedEvent += OnAppOpenExpiredAdReloaded;
        }

        /// <summary>
        /// 反注册所有 MaxSdk 广告事件回调；由 DisposeChannelSDKAsync 调用，防止资源泄露。
        /// 结束隐私与原生展示等待并销毁本渠道创建的 Banner；已取消 ct 不跳过清理。
        /// 基类取消生命周期后，初始化方法通过自身 finally 解绑初始化事件。
        /// 清除国家代码与授权缓存，使已释放实例的查询恢复默认值。
        /// </summary>
        /// <param name="ct">调用方取消令牌；清理不因令牌已取消而跳过。</param>
        /// <returns>全部同步清理步骤执行后的完成任务。</returns>
        protected override UniTask DisposeChannelSDKAsync(CancellationToken ct)
        {
            m_IsSdkInitialized = false;
            m_PrivacyFlowCompletionSource.TrySetResult();
            // 先清空成员，再取消局部完成源，释放续体不会读取到旧展示句柄。
            var rvCompletion = m_RVTcs;
            var interCompletion = m_InterTcs;
            var appOpenCompletion = m_AppOpenTcs;
            m_RVTcs = null;
            m_InterTcs = null;
            m_AppOpenTcs = null;
            m_ActiveFullscreenPlacementId = null;
            m_RVRewarded = false;
            rvCompletion?.TrySetCanceled();
            interCompletion?.TrySetCanceled();
            appOpenCompletion?.TrySetCanceled();
            lock (m_FullscreenImpressionLock) m_FullscreenImpressions.Clear();
            ClearMaxRevenueTrackers();
            UnregisterRVCallbacks();
            UnregisterInterCallbacks();
            UnregisterBannerCallbacks();
            UnregisterAppOpenCallbacks();
            foreach (string placementId in m_CreatedBannerViews.Keys)
            {
                try { DestroyBannerView(placementId); }
                catch (System.Exception ex) { Log.Warning(LogTag.Max, $"MAX Banner 释放失败：placement={placementId}，{ex.Message}"); }
            }
            m_CreatedBannerViews.Clear();
            m_CountryCode = null;
            m_IsUserConsentSet = false;
            m_HasUserConsent = false;
            return UniTask.CompletedTask;
        }


        /// <summary>
        /// 反注册激励视频广告事件回调；m_RVPlacementIds 为空时跳过。
        /// </summary>
        private void UnregisterRVCallbacks()
        {
            if (m_RVPlacementIds == null || m_RVPlacementIds.Count == 0) return;

            // 反注册激励视频加载成功回调
            MaxSdkCallbacks.Rewarded.OnAdLoadedEvent -= OnRVLoaded;
            // 反注册激励视频加载失败回调
            MaxSdkCallbacks.Rewarded.OnAdLoadFailedEvent -= OnRVLoadFailed;
            // 反注册激励视频展示成功回调
            MaxSdkCallbacks.Rewarded.OnAdDisplayedEvent -= OnRVDisplayed;
            // 反注册激励视频展示失败回调
            MaxSdkCallbacks.Rewarded.OnAdDisplayFailedEvent -= OnRVDisplayFailed;
            // 反注册激励视频点击回调
            MaxSdkCallbacks.Rewarded.OnAdClickedEvent -= OnRVClicked;
            // 反注册激励视频关闭回调
            MaxSdkCallbacks.Rewarded.OnAdHiddenEvent -= OnRVHidden;
            // 反注册激励视频奖励发放回调
            MaxSdkCallbacks.Rewarded.OnAdReceivedRewardEvent -= OnRVReceivedReward;
            // 反注册激励视频收益回调
            MaxSdkCallbacks.Rewarded.OnAdRevenuePaidEvent -= OnRVRevenuePaid;
            // 退订激励视频过期后重新加载的回调。
            MaxSdkCallbacks.Rewarded.OnExpiredAdReloadedEvent -= OnRVExpiredAdReloaded;
        }

        /// <summary>
        /// 反注册插屏广告事件回调；m_InterPlacementIds 为空时跳过。
        /// </summary>
        private void UnregisterInterCallbacks()
        {
            if (m_InterPlacementIds == null || m_InterPlacementIds.Count == 0) return;

            // 反注册插屏广告加载成功回调
            MaxSdkCallbacks.Interstitial.OnAdLoadedEvent -= OnInterLoaded;
            // 反注册插屏广告加载失败回调
            MaxSdkCallbacks.Interstitial.OnAdLoadFailedEvent -= OnInterLoadFailed;
            // 反注册插屏广告展示成功回调
            MaxSdkCallbacks.Interstitial.OnAdDisplayedEvent -= OnInterDisplayed;
            // 反注册插屏广告展示失败回调
            MaxSdkCallbacks.Interstitial.OnAdDisplayFailedEvent -= OnInterDisplayFailed;
            // 反注册插屏广告点击回调
            MaxSdkCallbacks.Interstitial.OnAdClickedEvent -= OnInterClicked;
            // 反注册插屏广告关闭回调
            MaxSdkCallbacks.Interstitial.OnAdHiddenEvent -= OnInterHidden;
            // 反注册插屏广告收益回调
            MaxSdkCallbacks.Interstitial.OnAdRevenuePaidEvent -= OnInterRevenuePaid;
            // 退订插屏过期后重新加载的回调。
            MaxSdkCallbacks.Interstitial.OnExpiredAdReloadedEvent -= OnInterExpiredAdReloaded;
        }

        /// <summary>
        /// 渠道释放或注册过程中抛出异常时，成对解除本渠道的 Banner 订阅。
        /// </summary>
        private void UnregisterBannerCallbacks()
        {
            if (!m_BannerCallbacksRegistered) return;
            m_BannerCallbacksRegistered = false;
            // 退订 Banner 加载和刷新成功回调。
            MaxSdkCallbacks.Banner.OnAdLoadedEvent -= OnBannerLoaded;
            // 退订 Banner 加载失败回调。
            MaxSdkCallbacks.Banner.OnAdLoadFailedEvent -= OnBannerLoadFailed;
            // 退订 Banner 点击打点回调。
            MaxSdkCallbacks.Banner.OnAdClickedEvent -= OnBannerClicked;
            // 退订 Banner 单次展示收益回调。
            MaxSdkCallbacks.Banner.OnAdRevenuePaidEvent -= OnBannerRevenuePaid;
            // 退订 Banner 展开页收起回调。
            MaxSdkCallbacks.Banner.OnAdCollapsedEvent -= OnBannerCollapsed;
        }

        /// <summary>
        /// 反注册开屏广告事件回调；m_AppOpenPlacementIds 为空时跳过。
        /// </summary>
        private void UnregisterAppOpenCallbacks()
        {
            if (m_AppOpenPlacementIds == null || m_AppOpenPlacementIds.Count == 0) return;

            // 反注册开屏广告加载成功回调
            MaxSdkCallbacks.AppOpen.OnAdLoadedEvent -= OnAppOpenLoaded;
            // 反注册开屏广告加载失败回调
            MaxSdkCallbacks.AppOpen.OnAdLoadFailedEvent -= OnAppOpenLoadFailed;
            // 反注册开屏广告展示成功回调
            MaxSdkCallbacks.AppOpen.OnAdDisplayedEvent -= OnAppOpenDisplayed;
            // 反注册开屏广告展示失败回调
            MaxSdkCallbacks.AppOpen.OnAdDisplayFailedEvent -= OnAppOpenDisplayFailed;
            // 反注册开屏广告点击回调
            MaxSdkCallbacks.AppOpen.OnAdClickedEvent -= OnAppOpenClicked;
            // 反注册开屏广告关闭回调
            MaxSdkCallbacks.AppOpen.OnAdHiddenEvent -= OnAppOpenHidden;
            // 反注册开屏广告收益回调
            MaxSdkCallbacks.AppOpen.OnAdRevenuePaidEvent -= OnAppOpenRevenuePaid;
            // 退订开屏广告过期后重新加载的回调。
            MaxSdkCallbacks.AppOpen.OnExpiredAdReloadedEvent -= OnAppOpenExpiredAdReloaded;
        }
#endif
    }
}
