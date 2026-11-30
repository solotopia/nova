/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  DemoAdView.Visitors.cs
 * author:    nova-create-sample
 * created:   2026/06/03
 * descrip:   DemoAdView 演示 View — 字段与属性
 ***************************************************************/

using System.Threading;
using NovaFramework.SDK.AdPlugin.Runtime;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace NovaFramework.Sdk.Ad.Samples.Runtime
{
    /// <summary>
    /// DemoAdView 演示 View 的字段声明。
    /// </summary>
    public sealed partial class DemoAdView
    {
        /// <summary>
        /// 登录成功前显示的游戏账号登录按钮。
        /// </summary>
        [SerializeField] private Button m_LoginButton;

        /// <summary>按需打开原厂调试器的下拉框，选完后回到「无」，方便重复打开。</summary>
        [SerializeField] private TMP_Dropdown m_DebuggerDropdown;

        /// <summary>
        /// 插屏广告回传数据输入框。
        /// </summary>
        [SerializeField] private TMP_InputField m_InterstitialCustomDataInput;

        /// <summary>
        /// 激励视频广告回传数据输入框。
        /// </summary>
        [SerializeField] private TMP_InputField m_RewardedCustomDataInput;

        /// <summary>
        /// 开屏广告回传数据输入框。
        /// </summary>
        [SerializeField] private TMP_InputField m_AppOpenCustomDataInput;

        /// <summary>
        /// Banner 回传数据输入框。
        /// </summary>
        [SerializeField] private TMP_InputField m_BannerCustomDataInput;

        /// <summary>
        /// 当前页面打开会话是否已完成登录。
        /// </summary>
        private bool m_LoggedIn;

        /// <summary>
        /// 当前页面是否正在等待登录结果，防止重复请求。
        /// </summary>
        private bool m_LoginInProgress;

        /// <summary>
        /// 当前页面实际请求、查询、展示及 Banner 操作使用的广告渠道。
        /// </summary>
        private AdChannelType m_SelectedAdChannel = AdChannelType.MAX;

        /// <summary>
        /// 当前 Demo 直接持有的广告聚合插件实例，用于访问 AdPlugin.Events。
        /// </summary>
        private AdPlugin m_AdPlugin;

        /// <summary>
        /// 是否已经订阅 AdPlugin.Events，防止 OnOpen 重入导致重复注册。
        /// </summary>
        private bool m_EventsSubscribed;

        /// <summary>
        /// 当前页面打开期间的业务等待令牌，关闭页面只取消等待。
        /// </summary>
        private CancellationTokenSource m_AdViewCts;
    }
}
