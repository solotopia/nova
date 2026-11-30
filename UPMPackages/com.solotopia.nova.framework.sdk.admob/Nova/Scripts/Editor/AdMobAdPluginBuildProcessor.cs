/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  AdMobAdPluginBuildProcessor.cs
 * author:    Codex
 * created:   2026/10/13
 * descrip:   复用 Nova 构建链把内嵌 AdMob App ID 写入项目的官方配置资产
 ***************************************************************/

using System;
using System.IO;
using System.Linq;
using System.Reflection;
using NovaFramework.Editor;
using NovaFramework.Runtime;
using NovaFramework.SDK.AdPlugin.Runtime;
using NovaFramework.SDK.AdMobAdPlugin.Runtime;
using UnityEditor;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;
using UnityEngine;

namespace NovaFramework.SDK.AdMobAdPlugin.Editor
{
    /// <summary>在 Nova 的 -1 预处理链内注入官方 GoogleMobileAdsSettings，先于官方 callbackOrder=0 消费；不修改厂商源码或 resolver。</summary>
    public sealed class AdMobAdPluginBuildProcessor : NovaSDKBuildProcessor
    {
        /// <summary>先校验已启用渠道的 App ID，再让 MAX 写入本次构建的原厂配置。</summary>
        public override int PreprocessPriority => 599;

        /// <summary>从激活的 ConfigRuntimeSO 写目标 Android App ID；缺失和重复启用渠道阻断构建。</summary>
        /// <param name="report">当前构建报告。</param>
        /// <param name="context">统一 Nova 构建上下文。</param>
        public override void OnPreprocessBuildOnAndroid(BuildReport report, NovaBuildContext context) => ApplySettings(true);

        /// <summary>从激活的 ConfigRuntimeSO 写目标 iOS App ID，保留官方 plist 和依赖处理链。</summary>
        /// <param name="report">当前构建报告。</param>
        /// <param name="context">统一 Nova 构建上下文。</param>
        public override void OnPreprocessBuildOniOS(BuildReport report, NovaBuildContext context) => ApplySettings(false);

        /// <summary>将本次构建选定的 App ID 写入项目中的 Google 设置，供官方处理器读取。</summary>
        /// <param name="android">当前是否 Android 构建。</param>
        private void ApplySettings(bool android)
        {
            string appId = ResolveAppId(GetSDKConfig<AdPluginConfig>(), android);
            if (appId == null) return;
            ScriptableObject settings = LoadSettings();
            var serialized = new SerializedObject(settings);
            SerializedProperty property = serialized.FindProperty(android ? "adMobAndroidAppId" : "adMobIOSAppId");
            if (property == null) throw new BuildFailedException("官方 Settings 序列化字段已变化，请核对匹配 SDK 适配后再构建。");
            property.stringValue = appId;
            serialized.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(settings);
            AssetDatabase.SaveAssetIfDirty(settings);
        }

        /// <summary>读取本次导出中启用的渠道。iOS 两个原厂处理器共用一个 Google App ID。</summary>
        /// <param name="adConfig">当前平台、渠道和开发模式已导出的广告配置。</param>
        /// <param name="android">Android 仅使用独立 AdMob 的设置。</param>
        /// <returns>应写入的 App ID；没有启用的 Google 配置时返回 null。</returns>
        private static string ResolveAppId(AdPluginConfig adConfig, bool android)
        {
            if (adConfig == null) return null;
            AdMobAdChannelConfig direct = null;
            IAdChannelConfig max = null;
            foreach (var channel in adConfig.ChannelConfigs.Items)
            {
                if (channel == null || !channel.Enabled) continue;
                if (channel is AdMobAdChannelConfig config)
                {
                    if (direct != null) throw new BuildFailedException("当前配置启用了多项独立 AdMob 渠道，请保留一项。");
                    direct = config;
                }
                else if (!android && channel.Channel == AdChannelType.MAX && max == null)
                {
                    max = channel;
                }
            }

            // MAX 是独立可选包。仅在 Editor 读取其公开配置属性，使只安装 AdMob 的项目也能编译。
            string maxId = (max?.GetType().GetProperty("AdMobAppIdIOS")?.GetValue(max) as string)?.Trim();
            string appId = direct == null ? maxId : (android ? direct.AppIdAndroid : direct.AppIdIOS)?.Trim();
            if (direct == null && string.IsNullOrEmpty(appId)) return null;
            if (string.IsNullOrEmpty(appId) || !System.Text.RegularExpressions.Regex.IsMatch(appId, @"^ca-app-pub-\d{16}~\d{10}$"))
                throw new BuildFailedException("目标平台的 Google App ID 缺失或格式不正确。请填写带 ~ 的应用 ID。");
            if (direct != null && !string.IsNullOrEmpty(maxId) && !string.Equals(appId, maxId, StringComparison.Ordinal))
                throw new BuildFailedException("iOS 的独立 AdMob AppIdIOS 与 MAX AdMobAppIdIOS 不一致。请在当前构建配置中填写同一个 Google App ID，重新导出配置后构建。");
            return appId;
        }

#if UNITY_IOS
        /// <summary>在原厂后处理结束后写回本次启用渠道的 App ID，覆盖禁用渠道遗留的 plist 值。</summary>
        /// <param name="report">当前 iOS 构建报告。</param>
        /// <param name="context">Nova 收口时读取的最终 Info.plist。</param>
        public override void OnPostprocessBuildOniOS(BuildReport report, NovaBuildContext context)
        {
            base.OnPostprocessBuildOniOS(report, context);
            string appId = ResolveAppId(GetSDKConfig<AdPluginConfig>(), false);
            if (appId != null) context.XPlistDict.SetString("GADApplicationIdentifier", appId);
        }
#endif

        /// <summary>检查同名配置冲突，再用 Google 构建处理器的 LoadInstance 取得当前配置。</summary>
        /// <returns>Google SDK 加载或首次创建的项目配置资产。</returns>
        private static ScriptableObject LoadSettings()
        {
            const string resourceName = "GoogleMobileAdsSettings";
            const string resourceSuffix = "/Resources/" + resourceName + ".asset";
            // Google Mobile Ads Unity 11.7.0 的 Settings 类和 LoadInstance 都是 internal。
            Type settingsType = Type.GetType("GoogleMobileAds.Editor.GoogleMobileAdsSettings, GoogleMobileAds.Editor", false);
            MethodInfo loadInstance = settingsType?.GetMethod("LoadInstance", BindingFlags.NonPublic | BindingFlags.Static,
                null, Type.EmptyTypes, null);
            if (loadInstance == null || loadInstance.ReturnType != settingsType)
                throw new BuildFailedException("找不到 GoogleMobileAdsSettings.LoadInstance()，请核对 Google Mobile Ads Unity SDK 的版本。");

            string[] paths = AssetDatabase.FindAssets(resourceName)
                .Select(AssetDatabase.GUIDToAssetPath)
                .Where(path => path.EndsWith(resourceSuffix, StringComparison.OrdinalIgnoreCase))
                .OrderBy(path => path, StringComparer.Ordinal)
                .ToArray();
            if (paths.Length > 1)
                throw new BuildFailedException("多个 Resources 目录有同名 GoogleMobileAdsSettings，请保留一份：" + string.Join("、", paths));

            // 默认路径只用于保护已有但无法导入的文件，实际配置由原厂加载。
            string expectedPath = paths.Length == 1 ? paths[0] : "Assets/GoogleMobileAds" + resourceSuffix;
            if (!expectedPath.StartsWith("Assets/", StringComparison.Ordinal))
                throw new BuildFailedException($"请将 GoogleMobileAdsSettings 放在项目 Assets 下的 Resources 目录，再构建：{expectedPath}");
            if (File.Exists(expectedPath) && AssetDatabase.LoadAssetAtPath(expectedPath, settingsType) == null)
                throw new BuildFailedException($"GoogleMobileAdsSettings 已存在但无法读取，请检查类型及导入状态：{expectedPath}");

            var settings = loadInstance.Invoke(null, null) as ScriptableObject;
            if (settings == null || AssetDatabase.GetAssetPath(settings) != expectedPath)
                throw new BuildFailedException($"GoogleMobileAdsSettings.LoadInstance() 未返回预期的项目资产：{expectedPath}");
            return settings;
        }
    }
}
