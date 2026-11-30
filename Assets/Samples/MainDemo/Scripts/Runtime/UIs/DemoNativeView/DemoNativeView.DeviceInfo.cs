/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  DemoNativeView.DeviceInfo.cs
 * author:    Codex
 * created:   2026/11/30
 * descrip:   手机端设备字段和指定目标查询演示
 ***************************************************************/

using System;
using NovaFramework.Runtime;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace NovaFramework.Samples.Runtime
{
    public sealed partial class DemoNativeView
    {
        [SerializeField] private Toggle m_FieldToggleTemplate;
        [SerializeField] private Button m_ReadDeviceButton;
        [SerializeField] private TextMeshProUGUI m_DeviceResult;
        [SerializeField] private Button m_ExampleTargetButton;
        [SerializeField] private TMP_InputField m_QueryTarget;
        [SerializeField] private Button m_QueryPackageButton;
        [SerializeField] private Button m_CanOpenUrlButton;
        [SerializeField] private TextMeshProUGUI m_TargetResult;

        private static readonly (DeviceRegionFields Field, string Label)[] s_Fields =
        {
            (DeviceRegionFields.TimeZoneId, "时区"),
            (DeviceRegionFields.LanguageCode, "首选语言"),
            (DeviceRegionFields.RegionCode, "系统地区"),
            (DeviceRegionFields.SimState, "SIM 状态"),
            (DeviceRegionFields.SimOperatorCode, "运营商代码"),
            (DeviceRegionFields.SimCountryCode, "SIM 归属国"),
            (DeviceRegionFields.CellularNetworkCountryCode, "蜂窝网络国家"),
            (DeviceRegionFields.TelephoneServiceAvailable, "电话系统服务"),
            (DeviceRegionFields.VpnActive, "可见网络 VPN"),
        };

        // 第三个目标在主线程上读取实际包名，消费项目改包名后仍能测试本应用的可见性。
        private readonly string[] m_AndroidTargets = { "com.android.settings", "com.solotopia.demo.missing", null };
        private static readonly string[] s_IosTargets =
            { "https://example.com/", "nova-demo-missing://check", "nova-demo-undeclared://check" };

        private int m_ExampleIndex;
        private readonly Toggle[] m_FieldToggles = new Toggle[s_Fields.Length];

        /// <summary>从页面内的勾选模板生成九项，绑定三个查询按钮；进入页面时不读取手机信息。</summary>
        private void InitializeDeviceControls()
        {
            if (m_FieldToggleTemplate == null) return;
            for (int i = 0; i < s_Fields.Length; i++)
            {
                Toggle toggle = i == 0 ? m_FieldToggleTemplate
                    : Instantiate(m_FieldToggleTemplate, m_FieldToggleTemplate.transform.parent, false);
                toggle.name = s_Fields[i].Field.ToString();
                toggle.transform.Find("Text").GetComponent<TMP_Text>().text = s_Fields[i].Label;
                m_FieldToggles[i] = toggle;
            }
            m_AndroidTargets[2] = Application.identifier;
            m_ExampleTargetButton.onClick.AddListener(NextExample);
            m_ReadDeviceButton.onClick.AddListener(ReadDeviceFields);
            m_QueryPackageButton.onClick.AddListener(QueryAndroidPackage);
            m_CanOpenUrlButton.onClick.AddListener(QueryIosUrl);
        }

        /// <summary>每次打开清除上次快照和输入，在手机上只展示当前平台的目标查询按钮。</summary>
        private void ResetDeviceControls()
        {
            if (m_QueryTarget == null) return;
            bool ios = Application.platform == RuntimePlatform.IPhonePlayer;
            m_ExampleIndex = 0;
            m_QueryTarget.SetTextWithoutNotify((ios ? s_IosTargets : m_AndroidTargets)[0]);
            SetButtonApiHint(m_ExampleTargetButton, ios
                ? "网页链接 / 通常无处理程序 / 未登记 Scheme"
                : "系统设置 / 通常查不到 / 本应用");
            m_QueryPackageButton.gameObject.SetActive(!ios);
            m_CanOpenUrlButton.gameObject.SetActive(Application.platform != RuntimePlatform.Android);
            foreach (Toggle toggle in m_FieldToggles)
                if (toggle != null) toggle.SetIsOnWithoutNotify(true);
            m_DeviceResult.text = "尚未读取设备信息";
            m_DeviceResult.rectTransform.SetSizeWithCurrentAnchors(RectTransform.Axis.Vertical, 50f);
            m_TargetResult.text = "尚未查询目标";
        }

        /// <summary>按当前平台切换三个查询样例；只填写输入框，用户点击查询后才会访问系统。</summary>
        private void NextExample()
        {
            bool ios = Application.platform == RuntimePlatform.IPhonePlayer;
            string[] examples = ios ? s_IosTargets : m_AndroidTargets;
            m_ExampleIndex = (m_ExampleIndex + 1) % examples.Length;
            m_QueryTarget.SetTextWithoutNotify(examples[m_ExampleIndex]);
            m_TargetResult.text = m_ExampleIndex switch
            {
                0 => "已选择常用目标，点击查询",
                1 => "已选择测试目标，通常查不到",
                _ => ios ? "已选择未登记的 Scheme" : "已选择本应用，Android 默认可见"
            };
        }

        /// <summary>点击时组成字段掩码并读取一次最新结果；每行分别保留请求状态或有效值。</summary>
        private void ReadDeviceFields()
        {
            if (!TryGetNative(out _)) return;
            DeviceRegionFields fields = DeviceRegionFields.None;
            for (int i = 0; i < s_Fields.Length; i++)
                if (m_FieldToggles[i].isOn) fields |= s_Fields[i].Field;

            var info = Nova.Native.ReadDeviceRegionInfo(fields);
            ShowDeviceResult(string.Join("\n",
                "时区　" + FormatValue(info.TimeZoneId),
                "首选语言　" + FormatValue(info.LanguageCode),
                "系统地区　" + FormatValue(info.RegionCode),
                "SIM 状态　" + FormatValue(info.SimState, DescribeSimState),
                "运营商代码（MCC+MNC）　" + FormatValue(info.SimOperatorCode),
                "SIM 归属国　" + FormatValue(info.SimCountryCode),
                "蜂窝网络国家　" + FormatValue(info.CellularNetworkCountryCode),
                "电话系统服务　" + FormatValue(info.TelephoneServiceAvailable, value => value ? "可用" : "不可用"),
                "可见网络 VPN　" + FormatValue(info.VpnActive, value => value ? "有" : "无")));
        }

        /// <summary>按实际宽度展开多行读数，让小屏用户能在现有滚动区读完结果。</summary>
        private void ShowDeviceResult(string message)
        {
            m_DeviceResult.text = message;
            float width = Mathf.Max(1f, m_DeviceResult.rectTransform.rect.width);
            float height = m_DeviceResult.GetPreferredValues(message, width, Mathf.Infinity).y;
            m_DeviceResult.rectTransform.SetSizeWithCurrentAnchors(RectTransform.Axis.Vertical, Mathf.Max(50f, height + 8f));
        }

        /// <summary>只在用户点击时查输入框里的 Android 包，未看见不等同于确认设备未安装。</summary>
        private void QueryAndroidPackage()
        {
            if (!TryGetNative(out _)) return;
            string packageName = m_QueryTarget.text.Trim();
            if (!NativeManagerConfig.IsValidAndroidPackage(packageName))
            {
                m_TargetResult.text = "请输入有效的 Android 包名";
                return;
            }
            var result = Nova.Native.QueryPackageAvailability(packageName);
            m_TargetResult.text = FormatValue(result, value => value ? "已安装，对本应用可见" : "未安装或对本应用不可见");
        }

        /// <summary>只检查输入的完整 URL 能否交给系统处理，不打开链接，不回显其中的参数。</summary>
        private void QueryIosUrl()
        {
            if (!TryGetNative(out _)) return;
            var result = Nova.Native.CanOpenUrl(m_QueryTarget.text.Trim());
            m_TargetResult.text = FormatValue(result, value => value ? "系统有应用能打开这个链接" : "系统没有可用的链接处理程序",
                "链接无效或其 Scheme 未在此包登记");
        }

        /// <summary>仅对有效值做展示，避免把未勾选、不可用或未启用误显示成零或否。</summary>
        private static string FormatValue<T>(NativeReadResult<T> result, Func<T, string> format = null,
            string disabledMessage = "项目未启用此项")
        {
            return result.Status switch
            {
                NativeReadStatus.Available => format == null ? result.Value.ToString() : format(result.Value),
                NativeReadStatus.NotRequested => "未勾选",
                NativeReadStatus.Disabled => disabledMessage,
                NativeReadStatus.Unavailable => "本次未取得结果",
                NativeReadStatus.Unsupported => "当前平台不支持",
                _ => result.Status.ToString()
            };
        }

        /// <summary>解释常见 Android SIM 状态并保留系统原始编号，其他状态直接展示编号。</summary>
        private static string DescribeSimState(int state)
        {
            return state switch
            {
                0 => "状态未知 (0)",
                1 => "无卡 (1)",
                2 => "需要 PIN (2)",
                3 => "需要 PUK (3)",
                5 => "就绪 (5)",
                _ => state.ToString()
            };
        }
    }
}
