/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdMobAdPlugin.Callbacks.cs
 * author:    Codex
 * created:   2026/10/13
 * descrip:   Google 官方四格式对象的准确回调绑定与释放
 ***************************************************************/

using System;
using GoogleMobileAds.Api;
using AdFormat = NovaFramework.Runtime.AdFormat;
using Cysharp.Threading.Tasks;
using NovaFramework.Runtime;
using NovaFramework.SDK.AdPlugin.Runtime;

namespace NovaFramework.SDK.AdMobAdPlugin.Runtime
{
    public sealed partial class AdMobAdPlugin
    {
        /// <summary>原厂加载不可撤销；即使渠道已释放，也切主线程销毁晚到对象，不进入已停用的基类队列。</summary>
        /// <param name="session">加载时捕获的记录。</param>
        /// <param name="destroy">晚到原厂对象的销毁操作；空对象可为 null。</param>
        /// <param name="accept">对象有效时绑定准确事件与加载结果。</param>
        /// <returns>接受或销毁完成任务。</returns>
        private async UniTaskVoid AcceptNativeAd(AdSession session, Action destroy, Action accept)
        {
            await UniTask.SwitchToMainThread();
            if (!IsCurrent(session))
            {
                try { destroy?.Invoke(); }
                catch (Exception ex) { Log.Warning(c_AdMobLogTag, $"AdMob 晚到对象销毁失败：{ex.Message}"); }
                return;
            }
            try { accept(); }
            catch (Exception ex)
            {
                if (session.Destroy == null) session.Destroy = destroy;
                Log.Warning(c_AdMobLogTag, $"接收原厂广告对象失败：format={session.Format}，placement={session.PlacementId}，{ex.Message}");
                ReleaseAd(session);
                RaiseAdLoadFailed(new AdLoadResult { Format = session.Format, PlacementId = session.PlacementId, ErrorCode = -11, ErrorMessage = ex.Message });
            }
        }

        /// <summary>接收激励加载对象；晚到失效对象也必须调用原厂 Destroy，避免取消后原生资源泄漏。</summary>
        /// <param name="session">本次加载身份。</param>
        /// <param name="ad">官方激励对象，失败可为 null。</param>
        /// <param name="error">官方加载错误，成功为 null。</param>
        private void AcceptRewarded(AdSession session, RewardedAd ad, LoadAdError error)
            => AcceptNativeAd(session, ad == null ? null : (Action)ad.Destroy, () =>
            {
                if (error != null || ad == null) { ad?.Destroy(); FailLoad(session, error); return; }
                session.Destroy = ad.Destroy;
                session.Ready = ad.CanShowAd;
                session.Show = ad.Show;
                Action opened = () => PostAd(session, () => Opened(session));
                Action closed = () => PostAd(session, () => Closed(session));
                Action<AdError> failed = e => PostAd(session, () => FailedShow(session, e));
                Action clicked = () => PostAd(session, () => TrackAdClick(session.Format, session.PlacementId));
                Action<AdValue> paid = value => PostPaid(session, value);
                ad.OnAdFullScreenContentOpened += opened;
                ad.OnAdFullScreenContentClosed += closed;
                ad.OnAdFullScreenContentFailed += failed;
                ad.OnAdClicked += clicked;
                ad.OnAdPaid += paid;
                session.Unsubscribe.Add(() => ad.OnAdFullScreenContentOpened -= opened);
                session.Unsubscribe.Add(() => ad.OnAdFullScreenContentClosed -= closed);
                session.Unsubscribe.Add(() => ad.OnAdFullScreenContentFailed -= failed);
                session.Unsubscribe.Add(() => ad.OnAdClicked -= clicked);
                session.Unsubscribe.Add(() => ad.OnAdPaid -= paid);
                Loaded(session, ad);
            }).Forget();

        /// <summary>接收插屏加载对象，并准确保存每个原厂委托供释放；失效对象立即销毁。</summary>
        /// <param name="session">本次加载身份。</param>
        /// <param name="ad">官方插屏对象。</param>
        /// <param name="error">官方加载错误。</param>
        private void AcceptInterstitial(AdSession session, InterstitialAd ad, LoadAdError error)
            => AcceptNativeAd(session, ad == null ? null : (Action)ad.Destroy, () =>
            {
                if (error != null || ad == null) { ad?.Destroy(); FailLoad(session, error); return; }
                session.Destroy = ad.Destroy;
                session.Ready = ad.CanShowAd;
                session.Show = _ => ad.Show();
                Action opened = () => PostAd(session, () => Opened(session));
                Action closed = () => PostAd(session, () => Closed(session));
                Action<AdError> failed = e => PostAd(session, () => FailedShow(session, e));
                Action clicked = () => PostAd(session, () => TrackAdClick(session.Format, session.PlacementId));
                Action<AdValue> paid = value => PostPaid(session, value);
                ad.OnAdFullScreenContentOpened += opened;
                ad.OnAdFullScreenContentClosed += closed;
                ad.OnAdFullScreenContentFailed += failed;
                ad.OnAdClicked += clicked;
                ad.OnAdPaid += paid;
                session.Unsubscribe.Add(() => ad.OnAdFullScreenContentOpened -= opened);
                session.Unsubscribe.Add(() => ad.OnAdFullScreenContentClosed -= closed);
                session.Unsubscribe.Add(() => ad.OnAdFullScreenContentFailed -= failed);
                session.Unsubscribe.Add(() => ad.OnAdClicked -= clicked);
                session.Unsubscribe.Add(() => ad.OnAdPaid -= paid);
                Loaded(session, ad);
            }).Forget();

        /// <summary>接收开屏加载对象，绑定当前对象事件；四小时过期检查沿用渠道统一就绪入口。</summary>
        /// <param name="session">本次加载身份。</param>
        /// <param name="ad">官方开屏对象。</param>
        /// <param name="error">官方加载错误。</param>
        private void AcceptAppOpen(AdSession session, AppOpenAd ad, LoadAdError error)
            => AcceptNativeAd(session, ad == null ? null : (Action)ad.Destroy, () =>
            {
                if (error != null || ad == null) { ad?.Destroy(); FailLoad(session, error); return; }
                session.Destroy = ad.Destroy;
                session.Ready = ad.CanShowAd;
                session.Show = _ => ad.Show();
                Action opened = () => PostAd(session, () => Opened(session));
                Action closed = () => PostAd(session, () => Closed(session));
                Action<AdError> failed = e => PostAd(session, () => FailedShow(session, e));
                Action clicked = () => PostAd(session, () => TrackAdClick(session.Format, session.PlacementId));
                Action<AdValue> paid = value => PostPaid(session, value);
                ad.OnAdFullScreenContentOpened += opened;
                ad.OnAdFullScreenContentClosed += closed;
                ad.OnAdFullScreenContentFailed += failed;
                ad.OnAdClicked += clicked;
                ad.OnAdPaid += paid;
                session.Unsubscribe.Add(() => ad.OnAdFullScreenContentOpened -= opened);
                session.Unsubscribe.Add(() => ad.OnAdFullScreenContentClosed -= closed);
                session.Unsubscribe.Add(() => ad.OnAdFullScreenContentFailed -= failed);
                session.Unsubscribe.Add(() => ad.OnAdClicked -= clicked);
                session.Unsubscribe.Add(() => ad.OnAdPaid -= paid);
                Loaded(session, ad);
            }).Forget();

        /// <summary>记录本次加载，将插屏和激励的单次展示美元价格交给聚合比价。</summary>
        /// <param name="session">当前已绑定原厂对象。</param>
        /// <param name="fullScreenAd">本次原厂加载回调交付的全屏广告，Banner 刷新时为空。</param>
        private void Loaded(AdSession session, object fullScreenAd = null)
        {
            session.Loaded = true;
            session.LoadedAtUtc = DateTime.UtcNow;
            decimal revenueUsd = 0m;
            if (session.Format == AdFormat.Interstitial || session.Format == AdFormat.Rewarded)
            {
                long micros = AdMobLoadedPriceProxy.ReadUsdMicros(fullScreenAd, out string reason);
                if (micros >= 0) revenueUsd = micros / 1_000_000m;
#if !UNITY_EDITOR && (UNITY_ANDROID || UNITY_IOS) && (ENABLE_LOG || ENABLE_DEBUG_LOG || ENABLE_DEBUG_AND_ABOVE_LOG)
                string price = micros < 0
                    ? $"AD_OBJ_PRICE status=unavailable reason={reason} revenueUSD=0"
                    : FormattableString.Invariant($"AD_OBJ_PRICE status=found currency=USD valueMicros={micros} ecpmUSD={micros / 1_000m} revenueUSD={revenueUsd}");
                Log.Debug(c_AdMobLogTag, $"[LoadedValueProbe] format={session.Format}, placement={session.PlacementId}, loadTicks={session.LoadedAtUtc.Ticks} | {price}");
#endif
            }
#if UNITY_ANDROID && !UNITY_EDITOR && (ENABLE_LOG || ENABLE_DEBUG_LOG || ENABLE_DEBUG_AND_ABOVE_LOG)
            else if (fullScreenAd is AppOpenAd appOpen) DumpAndroidAppOpen(session, appOpen);
#elif UNITY_IOS && !UNITY_EDITOR && (ENABLE_LOG || ENABLE_DEBUG_LOG || ENABLE_DEBUG_AND_ABOVE_LOG)
            else if (fullScreenAd is AppOpenAd appOpen) DumpIOSAppOpen(session, appOpen);
#endif
            Log.Debug(c_AdMobLogTag, $"原厂加载成功回调：format={session.Format}，placement={session.PlacementId}。");
            RaiseAdLoaded(new AdLoadResult
            {
                Format = session.Format,
                PlacementId = session.PlacementId,
                Network = "AdMob",
                Currency = "USD",
                Revenue = (double)revenueUsd
            });
        }

        /// <summary>准确保留官方错误码并进入基类加载失败/重试链。</summary>
        /// <param name="session">当前加载身份。</param>
        /// <param name="error">官方错误或空对象失败。</param>
        private void FailLoad(AdSession session, LoadAdError error)
        {
            Log.Warning(c_AdMobLogTag, $"原厂加载失败回调：format={session.Format}，placement={session.PlacementId}，code={error?.GetCode() ?? -1}，message={error?.GetMessage() ?? "未返回广告对象"}。");
            ReleaseAd(session);
            RaiseAdLoadFailed(new AdLoadResult { Format = session.Format, PlacementId = session.PlacementId, ErrorCode = error?.GetCode() ?? -1, ErrorMessage = error?.GetMessage() ?? "AdMob 未返回广告对象。" });
        }

        /// <summary>生成全屏展示成功或关闭的业务结果，插屏和开屏在这两个时点均具有奖励资格。</summary>
        /// <param name="session">本次展示所属的原厂广告对象。</param>
        /// <param name="userCompleted">激励视频关闭时传入本次官方奖励回调状态，展示时传入 false。</param>
        /// <returns>记录本次回调状态的独立结果。</returns>
        private static AdResult CreateSuccessfulShowResult(AdSession session, bool userCompleted)
        {
            return new AdResult
            {
                Success = true,
                Format = session.Format,
                PlacementId = session.PlacementId,
                UserCompleted = userCompleted,
                RewardGranted = userCompleted || session.Format == AdFormat.Interstitial || session.Format == AdFormat.AppOpen,
            };
        }

        /// <summary>原厂确认全屏已打开时发布展示成功，激励视频的奖励资格在关闭时结算。</summary>
        /// <param name="session">当前展示对象。</param>
        private void Opened(AdSession session)
        {
            if (session.Showing == null) return;
            Log.Debug(c_AdMobLogTag, $"原厂展示成功回调：format={session.Format}，placement={session.PlacementId}。");
            RaiseShowCompleted(CreateSuccessfulShowResult(session, userCompleted: false));
        }

        /// <summary>原厂关闭时发布当前格式的奖励结果，释放广告对象并结束展示等待。</summary>
        /// <param name="session">当前关闭对象。</param>
        private void Closed(AdSession session)
        {
            var completion = session.Showing;
            session.Showing = null;
            var result = CreateSuccessfulShowResult(session, session.Rewarded);
            Log.Debug(c_AdMobLogTag, $"原厂关闭回调：format={session.Format}，placement={session.PlacementId}，rewardGranted={result.RewardGranted}。");
            ReleaseAd(session);
            RaiseAdClosed(result, session.Rewarded);
            completion?.TrySetResult(result);
        }

        /// <summary>展示失败立即结算，不等不存在的关闭回调；基类记录失败并负责一次续杯。</summary>
        /// <param name="session">当前失败对象。</param>
        /// <param name="error">官方展示错误。</param>
        private void FailedShow(AdSession session, AdError error)
        {
            var completion = session.Showing;
            session.Showing = null;
            Log.Warning(c_AdMobLogTag, $"原厂展示失败回调：format={session.Format}，placement={session.PlacementId}，code={error?.GetCode() ?? -1}，message={error?.GetMessage() ?? "未知错误"}。");
            var result = new AdResult { Success = false, Format = session.Format, PlacementId = session.PlacementId, ErrorMessage = error?.GetMessage() ?? "AdMob 广告展示失败。" };
            ReleaseAd(session);
            RaiseShowFailed(result);
            completion?.TrySetResult(result);
        }

        /// <summary>收到原厂收益时冻结金额和发生时间。主线程按原广告归属结算，等待期间销毁视图或加载同一广告位不会丢掉已收到的收益。</summary>
        /// <param name="session">收到收益的广告对象及其渠道生命周期。</param>
        /// <param name="value">官方收益，1,000,000 微单位等于一货币单位。</param>
        private void PostPaid(AdSession session, AdValue value)
        {
            if (!session.Active) return;
            long micros = value?.Value ?? -1;
            string currency = value?.CurrencyCode;
            var precision = value?.Precision;
            DateTime receivedAt = DateTime.UtcNow;
            PostAdCallbackToMainThread(() =>
            {
                if (session.LifetimeToken.IsCancellationRequested || !ReferenceEquals(m_Lifetime, session.Lifetime)) return;
                if (micros < 0 || !string.Equals(currency, "USD", StringComparison.OrdinalIgnoreCase))
                {
#if UNITY_IOS && !UNITY_EDITOR && (ENABLE_LOG || ENABLE_DEBUG_LOG || ENABLE_DEBUG_AND_ABOVE_LOG)
                    if (session.Format != AdFormat.Banner && precision.HasValue)
                        Log.Debug(c_AdMobLogTag, $"原厂收益回调：format={session.Format}，placement={session.PlacementId}，loadTicks={session.LoadedAtUtc.Ticks}，currency={currency}，valueMicros={micros}，precision={precision}。");
#endif
                    Log.Warning(c_AdMobLogTag, "AdMob 收益回调不是有效 USD 金额，当前共享收益接口不执行自动换汇。");
                    return;
                }
                var revenue = new AdEvent
                {
                    EventType = AdEventType.Revenue, Format = session.Format, PlacementId = session.PlacementId,
                    Network = "AdMob", Revenue = micros / 1_000_000d, Currency = "USD",
                    Precision = precision.ToString(), Timestamp = receivedAt
                };
                Log.Debug(c_AdMobLogTag, $"原厂收益回调：format={session.Format}，placement={session.PlacementId}，loadTicks={session.LoadedAtUtc.Ticks}，valueMicros={micros}，revenueUSD={revenue.Revenue}，precision={revenue.Precision}；不代表后台已收件。");
                TrackAdMobRevenue(revenue);
                RaiseRevenue(revenue);
            });
        }

        /// <summary>AdMob 尚无独立 ad_ilrd 分析事件；后台派发复用共享累计入口，不维护第二套存档。</summary>
        /// <param name="revenue">本次原始收益，保持不变以供逐次业务通知。</param>
        private void TrackAdMobRevenue(AdEvent revenue)
        {
            if (revenue.Format != AdFormat.Banner)
            {
                StartRevenueReport(revenue);
                return;
            }
            try
            {
                TrackBannerIlrdAggregated(revenue.Revenue, total =>
                {
                    StartRevenueReport(new AdEvent { EventType = AdEventType.Revenue, Format = revenue.Format, PlacementId = revenue.PlacementId, Network = revenue.Network, Revenue = (double)total, Currency = revenue.Currency, Precision = revenue.Precision, Timestamp = revenue.Timestamp });
                    return true;
                });
            }
            catch (Exception ex) { Log.Warning(c_AdMobLogTag, $"AdMob Banner 收益累计失败：{ex.Message}"); }
        }
    }
}
