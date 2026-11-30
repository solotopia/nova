/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  DemoAdView.cs
 * author:    nova-create-sample
 * created:   2026/06/03
 * descrip:   DemoAdView 演示 View — 生命周期与公开接口
 ***************************************************************/

using System.Threading;
using Cysharp.Threading.Tasks;
using NovaFramework.Runtime;
using NovaFramework.SDK.AdPlugin.Runtime;

namespace NovaFramework.Sdk.Ad.Samples.Runtime
{
    /// <summary>
    /// DemoAdView 演示 View，派生自 BaseDemoView，遵循三段式骨架（TitleBar / InteractionArea / FeedbackArea）。
    /// </summary>
    public sealed partial class DemoAdView : BaseDemoView
    {
        /// <summary>
        /// 视图打开钩子，每次 OpenUIViewAsync 调用时触发。
        /// 子类重写须调用 base.OnOpen(userData)。
        /// </summary>
        /// <param name="userData">用户自定义数据。</param>
        public override void OnOpen(object userData)
        {
            base.OnOpen(userData);

            BindLoginButton();
            if (m_DebuggerDropdown != null) m_DebuggerDropdown.SetValueWithoutNotify(0);

            m_AdViewCts?.Cancel();
            m_AdViewCts?.Dispose();
            m_AdViewCts = new CancellationTokenSource();
            SubscribeAdEvents();
            AppendFeedback("Ad 演示已打开，请先登录后再请求、检查和播放广告。");
        }

        /// <summary>
        /// 视图关闭钩子，每次 CloseUIView 调用时触发。
        /// 子类重写须调用 base.OnClose(isShutdown, userData)。
        /// </summary>
        /// <param name="isShutdown">是否由 UI 管理器关闭流程触发。</param>
        /// <param name="userData">用户自定义数据。</param>
        public override void OnClose(bool isShutdown, object userData)
        {
            m_AdViewCts?.Cancel();
            m_AdViewCts?.Dispose();
            m_AdViewCts = null;
            UnsubscribeAdEvents();

            m_LoggedIn = false;
            m_LoginInProgress = false;
            SetAuthenticatedContentActive(false);
            SetLoginButtonState(true, "登录");

            base.OnClose(isShutdown, userData);
        }

        /// <summary>
        /// 广告渠道下拉框值变更回调，由 prefab 中 TMP_Dropdown.onValueChanged 持久化绑定。
        /// 选项顺序为 MAX、AdMob；后续广告操作仅使用所选渠道，切换前结束旧 Banner 控制周期。
        /// </summary>
        /// <param name="value">下拉框选项索引。</param>
        public void OnAdChannelChanged(int value)
        {
            AdChannelType selected;
            switch (value)
            {
                case 0: selected = AdChannelType.MAX; break;
                case 1: selected = AdChannelType.AdMob; break;
                default:
                    AppendFeedback("无法识别所选广告渠道。", FeedbackLevel.Warn);
                    return;
            }
            if (selected != m_SelectedAdChannel && TryGetAdPlugin(out AdPlugin adPlugin))
                adPlugin.DestroyChannelBanner(m_SelectedAdChannel);
            m_SelectedAdChannel = selected;
            AppendFeedback("广告渠道已切换为 " + selected + "，请求、检查与播放仅使用此渠道，不会回退到其他渠道。");
        }

        /// <summary>打开所选广告调试器，并让下拉框恢复「无」。原厂迟到的错误只反馈给发起请求的页面。</summary>
        /// <param name="value">0 为无，1 为 AdMob，2 为 MAX。</param>
        public void OnDebuggerChanged(int value)
        {
            if (m_DebuggerDropdown != null) m_DebuggerDropdown.SetValueWithoutNotify(0);
            if ((value != 1 && value != 2) || !EnsureLoggedIn()) return;
            if (!UnityEngine.Application.isMobilePlatform)
            {
                AppendFeedback("请在 Android 或 iOS 真机上打开广告调试器。", FeedbackLevel.Warn);
                return;
            }
            if (!TryGetAdPlugin(out AdPlugin adPlugin)) return;

            AdChannelType channel = value == 1 ? AdChannelType.AdMob : AdChannelType.MAX;
            var session = m_AdViewCts;
            bool dispatched = adPlugin.TryOpenChannelDebugger(channel, error =>
            {
                if (this != null && session != null && session == m_AdViewCts)
                    AppendFeedback(channel + " 调试器打开失败：" + error, FeedbackLevel.Error);
            });
            if (dispatched) AppendFeedback("已请求打开 " + channel + " 调试器。");
            else AppendFeedback("无法打开 " + channel + " 调试器，请确认该渠道已启用并初始化成功。详情见渠道日志。", FeedbackLevel.Warn);
        }

        /// <summary>
        /// 请求插屏广告按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnRequestInterstitialClicked()
        {
            RequestAdAsync(AdFormat.Interstitial, m_InterstitialCustomDataInput).Forget();
        }

        /// <summary>
        /// 检查插屏广告是否就绪按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnCheckInterstitialReadyClicked()
        {
            CheckAdReady(AdFormat.Interstitial);
        }

        /// <summary>
        /// 播放插屏广告按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnShowInterstitialClicked()
        {
            ShowAdAsync(AdFormat.Interstitial, m_InterstitialCustomDataInput).Forget();
        }

        /// <summary>
        /// 请求激励视频广告按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnRequestRewardedClicked()
        {
            RequestAdAsync(AdFormat.Rewarded, m_RewardedCustomDataInput).Forget();
        }

        /// <summary>
        /// 检查激励视频广告是否就绪按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnCheckRewardedReadyClicked()
        {
            CheckAdReady(AdFormat.Rewarded);
        }

        /// <summary>
        /// 播放激励视频广告按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnShowRewardedClicked()
        {
            ShowAdAsync(AdFormat.Rewarded, m_RewardedCustomDataInput).Forget();
        }

        /// <summary>
        /// 请求所选渠道的 Banner 并在就绪后自动显示。Prefab 按钮绑定此回调。
        /// </summary>
        public void OnRequestBannerClicked()
        {
            RequestAdAsync(AdFormat.Banner, m_BannerCustomDataInput).Forget();
        }

        /// <summary>
        /// 显示 Banner 广告按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnShowBannerClicked()
        {
            ShowBanner();
        }

        /// <summary>
        /// 隐藏 Banner 广告按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnHideBannerClicked()
        {
            HideBanner();
        }

        /// <summary>
        /// 销毁 Banner 广告按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnDestroyBannerClicked()
        {
            DestroyBanner();
        }

        /// <summary>
        /// 请求开屏广告按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnRequestAppOpenClicked()
        {
            RequestAdAsync(AdFormat.AppOpen, m_AppOpenCustomDataInput).Forget();
        }

        /// <summary>
        /// 检查开屏广告是否就绪按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnCheckAppOpenReadyClicked()
        {
            CheckAdReady(AdFormat.AppOpen);
        }

        /// <summary>
        /// 播放开屏广告按钮回调，由 prefab 中 Button.onClick 持久化绑定。
        /// </summary>
        public void OnShowAppOpenClicked()
        {
            ShowAdAsync(AdFormat.AppOpen, m_AppOpenCustomDataInput).Forget();
        }
    }
}
