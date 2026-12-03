/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdMobAdPlugin.cs
 * author:    Codex
 * created:   2026/5/14
 * descrip:   独立 Google Mobile Ads 渠道；复用广告基类与聚合公开接口
 ***************************************************************/

using System;
using System.Collections.Generic;
using System.Threading;
using Cysharp.Threading.Tasks;
using NovaFramework.Runtime;
using NovaFramework.SDK.AdPlugin.Runtime;
using UnityEngine;
using GoogleMobileAds.Api;
using AdFormat = NovaFramework.Runtime.AdFormat;

namespace NovaFramework.SDK.AdMobAdPlugin.Runtime
{
    /// <summary>
    /// 独立 Google Mobile Ads 渠道，按内嵌配置由 AdPlugin 创建并托管。
    /// 四格式复用基类槽位、加载批次、重试与七类事件；不调用 MAX mediation 门面。
    /// </summary>
    [AdChannel(typeof(AdMobAdChannelConfig))]
    public sealed partial class AdMobAdPlugin : AdChannelPluginBase
    {
        /// <summary>沿用 Framework 0.7.11 的广告标签前缀，供日志按渠道筛选。</summary>
        private const string c_AdMobLogTag = LogTag.AD + "[AdMob]";

        /// <summary>渠道唯一名称，参与日志与 Banner 累计存储键。</summary>
        public override string Name => "AdMobAdPlugin";
        /// <summary>当前渠道类型为独立 AdMob。</summary>
        public override AdChannelType Channel => AdChannelType.AdMob;

        /// <summary>请求打开 Google Ad Inspector，将原厂返回的错误转到 Unity 主线程。</summary>
        /// <param name="onError">可选的错误反馈。正常关闭检查器时不触发。</param>
        /// <returns>已向 Google 发出打开请求时为 true。</returns>
        protected override bool TryOpenDebugger(Action<string> onError)
        {
            if (IsDisposed || m_Lifetime == null) return false;
            MobileAds.OpenAdInspector(error =>
            {
                if (error == null) return;
                string message = error.GetMessage();
                PostAdCallbackToMainThread(() =>
                {
                    Log.Warning(c_AdMobLogTag, $"Ad Inspector 打开失败：{message}");
                    onError?.Invoke(message);
                });
            });
            return true;
        }

        private readonly Dictionary<string, AdSession> m_Ads = new Dictionary<string, AdSession>();
        private object m_Lifetime;
        private CancellationToken m_LifetimeToken;
        private string m_BannerPlacementId;
        private Vector2? m_BannerCustomPosition;
        private BannerPosition m_BannerPosition = BannerPosition.Bottom;

        /// <summary>持有单次加载的原厂对象、准确退订操作与展示完成源；同 ID 新加载不接受旧回调。</summary>
        private sealed class AdSession
        {
            public readonly AdFormat Format;
            public readonly string PlacementId;
            public readonly object Lifetime;
            public readonly CancellationToken LifetimeToken;
            public readonly List<Action> Unsubscribe = new List<Action>();
            public Action Destroy;
            public Func<bool> Ready;
            public Action<Action<Reward>> Show;
            public BannerView Banner;
            public UniTaskCompletionSource<AdResult> Showing;
            public DateTime LoadedAtUtc;
            // 原厂收益可能在后台线程到达；释放对象后停止接收新回调。
            public volatile bool Active = true;
            public bool Loaded;
            public bool Rewarded;

            /// <summary>保存当前广告对象所属格式、ID 与聚合生命周期，不创建原厂资源。</summary>
            /// <param name="format">广告格式。</param>
            /// <param name="placementId">配置的广告位 ID。</param>
            /// <param name="lifetime">渠道本轮身份。</param>
            /// <param name="lifetimeToken">渠道生命周期令牌。</param>
            public AdSession(AdFormat format, string placementId, object lifetime, CancellationToken lifetimeToken)
            {
                Format = format;
                PlacementId = placementId;
                Lifetime = lifetime;
                LifetimeToken = lifetimeToken;
            }
        }

        /// <summary>直接初始化官方 SDK，成功后安排全屏广告预加载。取消后旧回调不能注册广告位。</summary>
        /// <param name="config">由聚合传入的 AdMob 内嵌配置。</param>
        /// <param name="ct">聚合生命周期与初始化调用方的取消令牌。</param>
        /// <returns>真实渠道初始化任务。</returns>
        protected override async UniTask InitChannelSDKAsync(IAdChannelConfig config, CancellationToken ct)
        {
            object lifetime = null;
            try
            {
                ct.ThrowIfCancellationRequested();
                if (!(config is AdMobAdChannelConfig cfg)) throw new ArgumentException("AdMob 渠道配置类型不匹配。", nameof(config));
                Log.Debug(c_AdMobLogTag, $"渠道初始化开始：platform={Application.platform}。");
                if (Application.platform != RuntimePlatform.Android && Application.platform != RuntimePlatform.IPhonePlayer)
                {
                    Log.Warning(c_AdMobLogTag, "独立 AdMob 广告仅在 Android / iOS Player 初始化；Editor 不自动请求测试广告。");
                    RaiseInitResult(false);
                    return;
                }
                string appId = Application.platform == RuntimePlatform.Android ? cfg.AppIdAndroid : cfg.AppIdIOS;
                if (string.IsNullOrWhiteSpace(appId)) throw new InvalidOperationException("目标平台 AdMob App ID 缺失，请先配置并核对构建注入。");
                lifetime = new object();
                m_Lifetime = lifetime;
                m_LifetimeToken = ct;
                m_BannerPlacementId = cfg.BannerPlacementIds.Count > 0 ? cfg.BannerPlacementIds[0] : null;
                var initialized = new UniTaskCompletionSource();
                Log.Debug(c_AdMobLogTag, "开始初始化 Google Mobile Ads SDK。");
                MobileAds.Initialize(status => PostInitialization(lifetime, ct, () =>
                {
                    if (status == null) initialized.TrySetException(new InvalidOperationException("AdMob SDK 初始化未返回状态。"));
                    else initialized.TrySetResult();
                }, initialized));
                await initialized.Task.AttachExternalCancellation(ct);
                ct.ThrowIfCancellationRequested();
                // Android 原厂要求先完成 MobileAds.Initialize，再设置应用静音状态。
                MobileAds.SetApplicationMuted(MuteAd);
                CompleteInitialization(cfg, ct);
            }
            catch (Exception ex)
            {
                if (ex is OperationCanceledException) Log.Debug(c_AdMobLogTag, "渠道初始化等待已取消。");
                else Log.Warning(c_AdMobLogTag, $"渠道初始化失败：{ex.GetType().Name}，{ex.Message}");
                if (ReferenceEquals(m_Lifetime, lifetime)) m_Lifetime = null;
                throw;
            }
        }

        /// <summary>在原厂初始化成功后注册广告位、通知业务并安排全屏广告预加载。</summary>
        /// <param name="config">当前渠道广告位配置。</param>
        /// <param name="ct">本次初始化令牌，取消后不注册广告位。</param>
        private void CompleteInitialization(AdMobAdChannelConfig config, CancellationToken ct)
        {
            ct.ThrowIfCancellationRequested();
            RegisterPlacements(AdFormat.Rewarded, config.RVPlacementIds);
            RegisterPlacements(AdFormat.Interstitial, config.InterPlacementIds);
            RegisterPlacements(AdFormat.Banner, config.BannerPlacementIds);
            RegisterPlacements(AdFormat.AppOpen, config.AppOpenPlacementIds);
            Log.Debug(c_AdMobLogTag, "渠道初始化成功，安排已配置的全屏广告预加载。");
            RaiseInitResultAndPreloadFullscreen(ct);
        }

        /// <summary>将初始化回调切回主线程并再次核对身份和取消，防止旧初始化恢复渠道。</summary>
        /// <param name="lifetime">回调捕获的渠道身份。</param>
        /// <param name="ct">初始化取消令牌。</param>
        /// <param name="action">当前有效初始化阶段操作。</param>
        /// <param name="completion">该阶段完成源，处理异常明确结算而非留下永久等待。</param>
        private void PostInitialization(object lifetime, CancellationToken ct, Action action, UniTaskCompletionSource completion)
            => PostAdCallbackToMainThread(() =>
            {
                if (!ReferenceEquals(m_Lifetime, lifetime) || ct.IsCancellationRequested) return;
                try { action(); }
                catch (Exception ex) { completion.TrySetException(ex); }
            });

        /// <summary>将配置 ID 转成基类槽位；无效与重复项仍由统一注册方法处理。</summary>
        /// <param name="format">广告格式。</param>
        /// <param name="ids">配置的广告位列表。</param>
        private void RegisterPlacements(AdFormat format, IReadOnlyList<string> ids)
        {
            if (ids == null || ids.Count == 0) return;
            var options = new AdUnitOptions[ids.Count];
            for (int i = 0; i < ids.Count; i++) options[i] = new AdUnitOptions(ids[i]);
            RegisterAdUnits(format, options);
        }

        /// <summary>核对原厂广告对象仍属于当前 ID 与生命周期；取消后旧回调不能发事件或续杯。</summary>
        /// <param name="session">回调捕获的广告对象记录。</param>
        /// <returns>本轮且该 ID 仍持有同一记录时为 true。</returns>
        private bool IsCurrent(AdSession session)
            => session.Active && !session.LifetimeToken.IsCancellationRequested && ReferenceEquals(m_Lifetime, session.Lifetime)
               && m_Ads.TryGetValue(session.PlacementId, out var current) && ReferenceEquals(current, session);

        /// <summary>原厂回调统一进入基类主线程 FIFO，执行时再核对广告对象身份。</summary>
        /// <param name="session">回调所属对象。</param>
        /// <param name="action">有效对象才执行的操作。</param>
        private void PostAd(AdSession session, Action action)
            => PostAdCallbackToMainThread(() => { if (IsCurrent(session)) action(); });

        /// <summary>按真实格式 API 加载；替换对象前准确注销和销毁旧对象。</summary>
        /// <param name="format">已注册格式。</param>
        /// <param name="placementId">本次广告位。</param>
        /// <param name="ct">当前加载等待令牌，不取消原厂已经发起的请求。</param>
        /// <returns>加载命令已发起；结果由原厂回调结算基类批次。</returns>
        protected override UniTask OnRequestAsync(AdFormat format, string placementId, CancellationToken ct)
        {
            ct.ThrowIfCancellationRequested();
            if (m_Lifetime == null || m_LifetimeToken.IsCancellationRequested) throw new OperationCanceledException(m_LifetimeToken);
            if (format == AdFormat.Banner && m_Ads.TryGetValue(placementId, out var existing) && IsCurrent(existing) && existing.Banner != null)
            {
                Log.Debug(c_AdMobLogTag, $"发起原厂加载：format={format}，placement={placementId}，复用已有 Banner 对象。");
                existing.Banner.LoadAd(new AdRequest());
                return UniTask.CompletedTask;
            }
            if (m_Ads.TryGetValue(placementId, out var old))
            {
                if (old.Showing != null) return UniTask.CompletedTask; // 业务等待取消不撤销仍在展示的原厂对象。
                ReleaseAd(old);
            }
            var session = new AdSession(format, placementId, m_Lifetime, m_LifetimeToken);
            m_Ads[placementId] = session;
            Log.Debug(c_AdMobLogTag, $"发起原厂加载：format={format}，placement={placementId}。");
            switch (format)
            {
                case AdFormat.Rewarded: RewardedAd.Load(placementId, new AdRequest(), (ad, error) => AcceptRewarded(session, ad, error)); break;
                case AdFormat.Interstitial: InterstitialAd.Load(placementId, new AdRequest(), (ad, error) => AcceptInterstitial(session, ad, error)); break;
                case AdFormat.AppOpen: AppOpenAd.Load(placementId, new AdRequest(), (ad, error) => AcceptAppOpen(session, ad, error)); break;
                case AdFormat.Banner: CreateBanner(session); break;
                default: throw new AdFormatNotSupportedException(Name, format);
            }
            return UniTask.CompletedTask;
        }

        /// <summary>就绪查询核对原厂 CanShowAd 和缓存有效期。过期时释放旧对象，后续请求等待新加载的原厂结果。</summary>
        /// <param name="format">广告格式。</param>
        /// <param name="placementId">目标广告位。</param>
        /// <returns>对象有效、已加载且未过期并由原厂确认可播时为 true。</returns>
        protected override bool OnIsReady(AdFormat format, string placementId)
        {
            if (!m_Ads.TryGetValue(placementId, out var session) || !IsCurrent(session) || !session.Loaded) return false;
            if (format == AdFormat.Banner) return session.Banner != null && !session.Banner.IsDestroyed;
            TimeSpan lifetime = TimeSpan.FromHours(format == AdFormat.AppOpen ? 4 : 1);
            if (DateTime.UtcNow - session.LoadedAtUtc >= lifetime)
            {
                Log.Debug(c_AdMobLogTag, $"广告缓存已过期：format={format}，placement={placementId}。");
                ReleaseAd(session);
                return false;
            }
            return session.Ready != null && session.Ready();
        }

        /// <summary>展示指定原厂对象；官方奖励仅标记本次激励状态，关闭时才发布奖励结果。</summary>
        /// <param name="format">Rewarded、Interstitial 或 AppOpen。</param>
        /// <param name="placementId">已就绪广告位。</param>
        /// <param name="ct">业务等待取消令牌，不撤销正在展示的原生广告。</param>
        /// <returns>关闭或展示失败结果。</returns>
        protected override async UniTask<AdResult> OnShowAsync(AdFormat format, string placementId, CancellationToken ct)
        {
            ct.ThrowIfCancellationRequested();
            if (m_Ads.TryGetValue(placementId, out var playing) && playing.Showing != null)
                throw new InvalidOperationException("该 AdMob 原厂广告仍在展示，取消业务等待不撤销当前展示。");
            if (!OnIsReady(format, placementId) || !m_Ads.TryGetValue(placementId, out var session) || session.Show == null)
            {
                Log.Warning(c_AdMobLogTag, $"展示已跳过：format={format}，placement={placementId}，广告当前未就绪。");
                var failed = new AdResult { Success = false, Format = format, PlacementId = placementId, ErrorMessage = "AdMob 广告当前不可展示。" };
                RaiseShowFailed(failed);
                return failed;
            }
            if (session.Showing != null) throw new InvalidOperationException("该 AdMob 广告仍在展示。");
            var completion = new UniTaskCompletionSource<AdResult>();
            session.Showing = completion;
            session.Rewarded = false;
            session.Loaded = false;
            TrackAdShow(format, placementId);
            Log.Debug(c_AdMobLogTag, $"发起原厂展示：format={format}，placement={placementId}，等待展示与关闭回调。");
            try { session.Show(reward => PostAd(session, () => session.Rewarded = true)); }
            catch (Exception ex)
            {
                session.Showing = null;
                ReleaseAd(session);
                Log.Warning(c_AdMobLogTag, $"原厂展示调用失败：format={format}，placement={placementId}，{ex.Message}");
                var failed = new AdResult { Success = false, Format = format, PlacementId = placementId, ErrorMessage = ex.Message };
                RaiseShowFailed(failed);
                return failed;
            }
            return await completion.Task.AttachExternalCancellation(ct);
        }

        /// <summary>释放失效对象的准确订阅与全部原厂资源，取消展示等待；单条原厂失败不跳过其他清理。</summary>
        /// <param name="session">需要收回的广告记录。</param>
        private void ReleaseAd(AdSession session)
        {
            session.Active = false;
            if (m_Ads.TryGetValue(session.PlacementId, out var current) && ReferenceEquals(current, session)) m_Ads.Remove(session.PlacementId);
            session.Showing?.TrySetCanceled();
            session.Showing = null;
            foreach (var unsubscribe in session.Unsubscribe)
            {
                try { unsubscribe(); }
                catch (Exception ex) { Log.Warning(c_AdMobLogTag, $"AdMob 回调退订失败：{ex.Message}"); }
            }
            session.Unsubscribe.Clear();
            try { session.Destroy?.Invoke(); }
            catch (Exception ex) { Log.Warning(c_AdMobLogTag, $"AdMob 广告资源释放失败：{ex.Message}"); }
            session.Destroy = null;
            session.Banner = null;
            session.Loaded = false;
        }

        /// <summary>失效本轮并收回全部四格式原厂对象；不清原厂全局其他使用者或重置用户隐私状态。</summary>
        /// <param name="ct">基类释放令牌，完整清理不受外部取消中断。</param>
        /// <returns>全部本渠道对象清理完成任务。</returns>
        protected override UniTask DisposeChannelSDKAsync(CancellationToken ct)
        {
            Log.Debug(c_AdMobLogTag, $"渠道释放：清理 {m_Ads.Count} 个原厂广告对象及其回调。");
            m_Lifetime = null;
            var sessions = new List<AdSession>(m_Ads.Values);
            foreach (var session in sessions) ReleaseAd(session);
            m_Ads.Clear();
            m_BannerPlacementId = null;
            return UniTask.CompletedTask;
        }
    }
}
