/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  DemoAdView.Methods.cs
 * author:    nova-create-sample
 * created:   2026/06/03
 * descrip:   DemoAdView 演示 View — 私有方法
 ***************************************************************/

using System;
using System.Collections.Generic;
using System.Globalization;
using System.Threading;
using Cysharp.Threading.Tasks;
using NovaFramework.Kit.Network.GameLogin.Runtime;
using NovaFramework.Runtime;
using NovaFramework.SDK.AdPlugin.Runtime;
using TMPro;
using UnityEngine;

namespace NovaFramework.Sdk.Ad.Samples.Runtime
{
    /// <summary>
    /// DemoAdView 演示 View 的私有方法。
    /// </summary>
    public sealed partial class DemoAdView
    {
        /// <summary>
        /// 绑定登录按钮，并按当前页面登录状态显示广告交互区。
        /// </summary>
        private void BindLoginButton()
        {
            if (m_LoginButton == null) return;
            m_LoginButton.onClick.RemoveAllListeners();
            m_LoginButton.onClick.AddListener(OnLoginClicked);
            SetAuthenticatedContentActive(m_LoggedIn);
        }

        /// <summary>
        /// 发起游戏账号登录；重复点击由登录任务入口拦截。
        /// </summary>
        public void OnLoginClicked()
        {
            LoginAsync().Forget();
        }

        /// <summary>
        /// 登录成功后开放广告操作；GameLogin 不支持页面取消，关闭后仅丢弃旧页面结果。
        /// </summary>
        private async UniTaskVoid LoginAsync()
        {
            CancellationTokenSource session = m_AdViewCts;
            if (this == null || !Available || session == null || m_LoggedIn || m_LoginInProgress) return;

            m_LoginInProgress = true;
            SetLoginButtonState(false, "登录中…");
            try
            {
                NetResponse<PbNetLoginResp> response = await Nova.Network.Kit<Login>().Async(string.Empty, string.Empty, false);
                if (this == null || !Available || !ReferenceEquals(m_AdViewCts, session)) return;
                if (response == null || !response.IsSuccess)
                {
                    AppendFeedback("登录失败：" + (response?.ErrorCode ?? 0) + "，" + (response?.ErrorMessage ?? "null"), FeedbackLevel.Error);
                    return;
                }

                m_LoggedIn = true;
                SetAuthenticatedContentActive(true);
                AppendFeedback("登录成功，已开放广告操作。", FeedbackLevel.Success);
            }
            catch (OperationCanceledException)
            {
                if (this != null && Available && ReferenceEquals(m_AdViewCts, session)) AppendFeedback("登录请求已取消。", FeedbackLevel.Warn);
            }
            catch (Exception ex)
            {
                if (this != null && Available && ReferenceEquals(m_AdViewCts, session)) AppendFeedback("登录异常：" + ex.Message, FeedbackLevel.Error);
            }
            finally
            {
                if (this != null && ReferenceEquals(m_AdViewCts, session))
                {
                    m_LoginInProgress = false;
                    if (!m_LoggedIn) SetLoginButtonState(true, "登录");
                }
            }
        }

        /// <summary>
        /// 拒绝登录前的广告业务调用，防止直接调用按钮回调绕过显隐限制。
        /// </summary>
        /// <returns>当前页面已登录时返回 true。</returns>
        private bool EnsureLoggedIn()
        {
            if (m_LoggedIn) return true;
            AppendFeedback("请先登录后再使用广告操作。", FeedbackLevel.Warn);
            return false;
        }

        /// <summary>
        /// 互斥显示登录按钮与交互区的广告控件，保留标题和反馈区。
        /// </summary>
        /// <param name="active">是否显示登录后的广告控件。</param>
        private void SetAuthenticatedContentActive(bool active)
        {
            if (m_LoginButton != null) m_LoginButton.gameObject.SetActive(!active);
            if (m_InteractionRoot == null) return;
            for (int i = 0; i < m_InteractionRoot.childCount; i++)
            {
                Transform child = m_InteractionRoot.GetChild(i);
                if (m_LoginButton != null && child == m_LoginButton.transform) continue;
                child.gameObject.SetActive(active);
            }
        }

        /// <summary>
        /// 更新登录按钮的交互状态与主文字。
        /// </summary>
        /// <param name="interactable">是否允许点击登录。</param>
        /// <param name="label">按钮主文字。</param>
        private void SetLoginButtonState(bool interactable, string label)
        {
            if (m_LoginButton == null) return;
            m_LoginButton.interactable = interactable;
            TMP_Text text = m_LoginButton.GetComponentInChildren<TMP_Text>(true);
            if (text != null) text.text = label;
        }

        /// <summary>
        /// 视图初始化钩子，仅在首次创建实例时触发。
        /// 设置广告 Demo 标题；交互事件由 prefab 持久化绑定。
        /// 子类重写须调用 base.OnInit(userData)。
        /// </summary>
        /// <param name="userData">用户自定义数据。</param>
        protected override void OnInit(object userData)
        {
            base.OnInit(userData);

            SetTitle("Ad 演示");
        }

        /// <summary>
        /// 订阅 AdPlugin.Events，确保 Demo 能看到全局初始化、加载、播放、收益和关闭回调。
        /// </summary>
        private void SubscribeAdEvents()
        {
            if (m_EventsSubscribed)
            {
                return;
            }

            if (!TryGetAdPlugin(out AdPlugin adPlugin))
            {
                return;
            }

            adPlugin.Events.InitResult.Subscribe(OnAdInitResult);
            adPlugin.Events.AdLoaded.Subscribe(OnAdLoaded);
            adPlugin.Events.AdLoadFailed.Subscribe(OnAdLoadFailed);
            adPlugin.Events.ShowCompleted.Subscribe(OnAdShowCompleted);
            adPlugin.Events.ShowFailed.Subscribe(OnAdShowFailed);
            adPlugin.Events.AdClosed.Subscribe(OnAdClosed);
            adPlugin.Events.RevenuePaid.Subscribe(OnAdRevenuePaid);
            m_AdPlugin = adPlugin;
            m_EventsSubscribed = true;
        }

        /// <summary>
        /// 取消当前 Demo 持有的 AdPlugin.Events 订阅。
        /// </summary>
        private void UnsubscribeAdEvents()
        {
            if (!m_EventsSubscribed || m_AdPlugin == null)
            {
                return;
            }

            m_AdPlugin.Events.InitResult.Unsubscribe(OnAdInitResult);
            m_AdPlugin.Events.AdLoaded.Unsubscribe(OnAdLoaded);
            m_AdPlugin.Events.AdLoadFailed.Unsubscribe(OnAdLoadFailed);
            m_AdPlugin.Events.ShowCompleted.Unsubscribe(OnAdShowCompleted);
            m_AdPlugin.Events.ShowFailed.Unsubscribe(OnAdShowFailed);
            m_AdPlugin.Events.AdClosed.Unsubscribe(OnAdClosed);
            m_AdPlugin.Events.RevenuePaid.Unsubscribe(OnAdRevenuePaid);
            m_EventsSubscribed = false;
            m_AdPlugin = null;
        }

        /// <summary>
        /// 用当前输入框提供的业务参数请求所选渠道。Banner 成功后按页面的显示或隐藏操作决定是否显示。
        /// 固定本次打开的会话与令牌，关闭或重开后不再回写旧任务反馈。
        /// </summary>
        /// <param name="format">要请求的广告类型。</param>
        /// <param name="customDataInput">当前广告类型对应的参数回传输入框。</param>
        private async UniTaskVoid RequestAdAsync(AdFormat format, TMP_InputField customDataInput)
        {
            CancellationTokenSource session = m_AdViewCts;
            if (this == null || !Available || session == null) return;
            CancellationToken token = session.Token;
            AdChannelType channel = m_SelectedAdChannel;
            if (token.IsCancellationRequested) return;
            if (!EnsureLoggedIn()) return;
            if (!TryGetAdPlugin(out AdPlugin adPlugin))
            {
                return;
            }

            try
            {
                AppendFeedback("正在向 " + channel + " 请求" + GetFormatDisplayName(format) + "。");
                var props = BuildAdCustomProps(format, customDataInput);
                AdLoadResult result = format == AdFormat.Banner
                    ? await adPlugin.RequestBannerAsync(channel, customProps: props, ct: token)
                    : await adPlugin.RequestChannelAsync(channel, format, props, token);
                if (this == null || !Available || token.IsCancellationRequested || !ReferenceEquals(m_AdViewCts, session)) return;
                if (result == null || !result.Success)
                {
                    AppendFeedback(GetFormatDisplayName(format) + "本轮请求失败：code=" + (result?.ErrorCode ?? 0) + "，message=" + (result?.ErrorMessage ?? "null"), FeedbackLevel.Error);
                    return;
                }

                AppendFeedback(GetFormatDisplayName(format) + "请求成功：placement=" + result.PlacementId + "，revenue=" + FormatRevenue(result.Revenue), FeedbackLevel.Success);
            }
            catch (OperationCanceledException)
            {
                if (this == null || !Available || token.IsCancellationRequested || !ReferenceEquals(m_AdViewCts, session)) return;
                AppendFeedback(GetFormatDisplayName(format) + "请求已取消。", FeedbackLevel.Warn);
            }
            catch (Exception ex)
            {
                if (this == null || !Available || token.IsCancellationRequested || !ReferenceEquals(m_AdViewCts, session)) return;
                AppendFeedback(GetFormatDisplayName(format) + "请求异常：" + ex.Message, FeedbackLevel.Error);
            }
        }

        /// <summary>
        /// 查询指定广告类型是否已经可播放，并把结果输出到反馈区。
        /// </summary>
        /// <param name="format">要检查的广告类型。</param>
        private void CheckAdReady(AdFormat format)
        {
            if (!EnsureLoggedIn()) return;
            if (!TryGetAdPlugin(out AdPlugin adPlugin))
            {
                return;
            }

            bool ready = adPlugin.IsChannelReady(m_SelectedAdChannel, format);
            AppendFeedback(m_SelectedAdChannel + " " + GetFormatDisplayName(format) + " Ready=" + ready, ready ? FeedbackLevel.Success : FeedbackLevel.Warn);
        }

        /// <summary>
        /// 播放指定广告类型，并把当前类型对应的参数回传输入框内容放入 customProps。
        /// 固定本次打开的会话与令牌；等待结束或异常时先确认页面仍属于本次打开。
        /// </summary>
        /// <param name="format">要播放的广告类型。</param>
        /// <param name="customDataInput">当前广告类型对应的参数回传输入框。</param>
        private async UniTaskVoid ShowAdAsync(AdFormat format, TMP_InputField customDataInput)
        {
            CancellationTokenSource session = m_AdViewCts;
            if (this == null || !Available || session == null) return;
            CancellationToken token = session.Token;
            AdChannelType channel = m_SelectedAdChannel;
            if (token.IsCancellationRequested) return;
            if (!EnsureLoggedIn()) return;
            if (!TryGetAdPlugin(out AdPlugin adPlugin))
            {
                return;
            }

            try
            {
                if (!adPlugin.IsChannelReady(channel, format))
                {
                    AppendFeedback(channel + " 当前没有可播放的" + GetFormatDisplayName(format) + "，请确认渠道已启用并请求成功。", FeedbackLevel.Warn);
                    return;
                }
                AppendFeedback("正在通过 " + channel + " 播放" + GetFormatDisplayName(format) + "。");
                await adPlugin.ShowChannelAsync(channel, format, BuildAdCustomProps(format, customDataInput), token);
                if (this == null || !Available || token.IsCancellationRequested || !ReferenceEquals(m_AdViewCts, session)) return;
                AppendFeedback(GetFormatDisplayName(format) + "播放调用完成。", FeedbackLevel.Success);
            }
            catch (OperationCanceledException)
            {
                if (this == null || !Available || token.IsCancellationRequested || !ReferenceEquals(m_AdViewCts, session)) return;
                AppendFeedback(GetFormatDisplayName(format) + "播放等待已取消，原生展示仍以关闭事件结束。", FeedbackLevel.Warn);
            }
            catch (Exception ex)
            {
                if (this == null || !Available || token.IsCancellationRequested || !ReferenceEquals(m_AdViewCts, session)) return;
                AppendFeedback(GetFormatDisplayName(format) + "播放失败：" + ex.Message, FeedbackLevel.Error);
            }
        }

        /// <summary>
        /// 只显示所选渠道已请求的 Banner，不回退到其他渠道。
        /// </summary>
        private void ShowBanner()
        {
            if (!EnsureLoggedIn()) return;
            if (!TryGetAdPlugin(out AdPlugin adPlugin))
            {
                return;
            }

            try
            {
                bool dispatched = adPlugin.TryShowChannelBanner(m_SelectedAdChannel);
                AppendFeedback(dispatched ? "已发出 Banner 显示调用。" : "当前没有可显示的 Banner，请先请求并等待加载成功。", dispatched ? FeedbackLevel.Info : FeedbackLevel.Warn);
            }
            catch (Exception ex)
            {
                AppendFeedback("Banner 显示调用失败：" + ex.Message, FeedbackLevel.Error);
            }
        }

        /// <summary>
        /// 只隐藏所选渠道的 Banner。
        /// </summary>
        private void HideBanner()
        {
            if (!EnsureLoggedIn()) return;
            if (!TryGetAdPlugin(out AdPlugin adPlugin))
            {
                return;
            }

            adPlugin.HideChannelBanner(m_SelectedAdChannel);
            AppendFeedback("隐藏 Banner。", FeedbackLevel.Info);
        }

        /// <summary>
        /// 只销毁所选渠道的 Banner。
        /// </summary>
        private void DestroyBanner()
        {
            if (!EnsureLoggedIn()) return;
            if (!TryGetAdPlugin(out AdPlugin adPlugin))
            {
                return;
            }

            adPlugin.DestroyChannelBanner(m_SelectedAdChannel);
            AppendFeedback("销毁 Banner。", FeedbackLevel.Warn);
        }

        /// <summary>
        /// 从 Nova.SDK 中获取广告聚合插件；未注册时统一向反馈区输出警告。
        /// </summary>
        /// <param name="adPlugin">找到的广告聚合插件实例。</param>
        /// <returns>找到可用插件时返回 true。</returns>
        private bool TryGetAdPlugin(out AdPlugin adPlugin)
        {
            adPlugin = null;
            if (Nova.SDK != null && Nova.SDK.TryGet(out adPlugin) && adPlugin != null)
            {
                return true;
            }

            AppendFeedback("未找到广告聚合插件，Debug UI 暂不可用。", FeedbackLevel.Warn);
            return false;
        }

        /// <summary>
        /// 构造传给广告 SDK 的调试参数。
        /// 固定写入 Demo 标记、当前渠道和广告类型；输入框有内容时额外写入 debug_custom_data。
        /// </summary>
        /// <param name="format">当前请求或播放的广告类型。</param>
        /// <param name="customDataInput">当前广告类型对应的参数回传输入框。</param>
        /// <returns>传给广告插件的 customProps 字典。</returns>
        private Dictionary<string, object> BuildAdCustomProps(AdFormat format, TMP_InputField customDataInput)
        {
            var props = new Dictionary<string, object>
            {
                ["debug_ui"] = true,
                ["debug_ad_channel"] = m_SelectedAdChannel.ToString(),
                ["debug_format"] = format.ToString(),
            };

            string customData = customDataInput != null ? customDataInput.text : string.Empty;
            if (!string.IsNullOrEmpty(customData))
            {
                props["debug_custom_data"] = customData;
            }

            return props;
        }

        /// <summary>
        /// AdPlugin.Events.InitResult 全局事件回调。
        /// </summary>
        /// <param name="success">初始化是否成功。</param>
        private void OnAdInitResult(bool success)
        {
            AppendFeedback("【全局事件】AdPlugin.Events.InitResult：Success=" + success, success ? FeedbackLevel.Success : FeedbackLevel.Error);
        }

        /// <summary>
        /// AdPlugin.Events.AdLoaded 全局事件回调。
        /// </summary>
        /// <param name="result">广告加载结果。</param>
        private void OnAdLoaded(AdLoadResult result)
        {
            AppendFeedback("【全局事件】AdPlugin.Events.AdLoaded：" + FormatLoadResult(result), FeedbackLevel.Success);
        }

        /// <summary>
        /// AdPlugin.Events.AdLoadFailed 全局事件回调。
        /// </summary>
        /// <param name="result">广告加载结果。</param>
        private void OnAdLoadFailed(AdLoadResult result)
        {
            AppendFeedback("【全局事件】AdPlugin.Events.AdLoadFailed：" + FormatLoadResult(result), FeedbackLevel.Error);
        }

        /// <summary>
        /// AdPlugin.Events.ShowCompleted 全局事件回调。
        /// </summary>
        /// <param name="result">广告展示结果。</param>
        private void OnAdShowCompleted(AdResult result)
        {
            AppendFeedback("【全局事件】AdPlugin.Events.ShowCompleted：" + FormatAdResult(result), FeedbackLevel.Success);
        }

        /// <summary>
        /// AdPlugin.Events.ShowFailed 全局事件回调。
        /// </summary>
        /// <param name="result">广告展示结果。</param>
        private void OnAdShowFailed(AdResult result)
        {
            AppendFeedback("【全局事件】AdPlugin.Events.ShowFailed：" + FormatAdResult(result), FeedbackLevel.Error);
        }

        /// <summary>
        /// AdPlugin.Events.AdClosed 全局事件回调。
        /// </summary>
        /// <param name="result">广告关闭结果。</param>
        private void OnAdClosed(AdResult result)
        {
            AppendFeedback("【全局事件】AdPlugin.Events.AdClosed：" + FormatAdResult(result), FeedbackLevel.Info);
        }

        /// <summary>
        /// AdPlugin.Events.RevenuePaid 全局事件回调。
        /// </summary>
        /// <param name="e">广告收益事件。</param>
        private void OnAdRevenuePaid(AdEvent e)
        {
            AppendFeedback("【全局事件】AdPlugin.Events.RevenuePaid：format=" + e.Format + "，placement=" + e.PlacementId + "，revenue=" + FormatRevenue(e.Revenue), FeedbackLevel.Success);
        }

        /// <summary>
        /// 格式化广告加载结果，供反馈区展示。
        /// </summary>
        /// <param name="result">广告加载结果。</param>
        /// <returns>可读文本。</returns>
        private static string FormatLoadResult(AdLoadResult result)
        {
            if (result == null)
            {
                return "null";
            }

            return "Success=" + result.Success + "，format=" + result.Format + "，placement=" + result.PlacementId + "，code=" + result.ErrorCode + "，message=" + result.ErrorMessage + "，revenue=" + FormatRevenue(result.Revenue);
        }

        /// <summary>
        /// 格式化广告展示结果，供反馈区展示。
        /// </summary>
        /// <param name="result">广告展示结果。</param>
        /// <returns>可读文本。</returns>
        private static string FormatAdResult(AdResult result)
        {
            if (result == null)
            {
                return "null";
            }

            return "Success=" + result.Success + "，Completed=" + result.UserCompleted + "，format=" + result.Format + "，placement=" + result.PlacementId + "，message=" + result.ErrorMessage + "，revenue=" + FormatRevenue(result.Revenue) + "，rewardGranted=" + result.RewardGranted;
        }

        /// <summary>
        /// 将收益格式化为不使用科学计数法的展示文本。
        /// </summary>
        /// <param name="revenue">收益数值。</param>
        /// <returns>面向 Demo 反馈区的收益文本。</returns>
        private static string FormatRevenue(double revenue)
        {
            return ((decimal)revenue).ToString("0.#############################", CultureInfo.InvariantCulture);
        }

        /// <summary>
        /// 获取广告类型在反馈区中使用的中文显示名。
        /// </summary>
        /// <param name="format">广告类型。</param>
        /// <returns>广告类型中文显示名。</returns>
        private static string GetFormatDisplayName(AdFormat format)
        {
            switch (format)
            {
                case AdFormat.Interstitial:
                    return "插屏广告";
                case AdFormat.Rewarded:
                    return "激励视频广告";
                case AdFormat.Banner:
                    return "条幅广告";
                case AdFormat.AppOpen:
                    return "开屏广告";
                default:
                    return format.ToString();
            }
        }
    }
}
