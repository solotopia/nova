/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  NativeQueryBuildSettings.cs
 * author:    taoye
 * created:   2026/11/30
 * descrip:   合并启用场景的按需应用与 VPN 查询声明
 ***************************************************************/

using System;
using System.Collections.Generic;
using System.Xml;
using NovaFramework.Runtime;
using UnityEditor;
using UnityEditor.Build;
#if UNITY_IOS
using System.IO;
using Path = System.IO.Path;
using UnityEditor.iOS.Xcode;
#endif

namespace NovaFramework.Editor
{
    /// <summary>从启用的 Native 配置合并单一目标平台的应用查询和网络状态声明。</summary>
    internal sealed class NativeQueryBuildSettings
    {
        private readonly BuildTarget m_Target;
        private readonly SortedSet<string> m_Names = new SortedSet<string>(StringComparer.Ordinal);
        private bool m_QueryVpn;

        /// <summary>创建本次构建的目标平台配置集合。</summary>
        internal NativeQueryBuildSettings(BuildTarget target) { m_Target = target; }

        /// <summary>读取一个激活组件的配置；无效值会在打包时指出场景和填写格式。</summary>
        internal void Include(NativeManagerConfig config, string scenePath)
        {
            bool android = m_Target == BuildTarget.Android;
            if (android) m_QueryVpn |= config.EnableAndroidVpnQuery;
            string[] entries = android ? config.AndroidQueryPackages : config.IOSQuerySchemes;
            if (entries == null) return;
            foreach (string entry in entries)
            {
                if (string.IsNullOrWhiteSpace(entry)) continue;
                string value = entry.Trim();
                if (android ? !NativeManagerConfig.IsValidAndroidPackage(value) : !Uri.CheckSchemeName(value))
                {
                    string expected = android ? "Android 包名（例如 com.example.game）" : "iOS scheme 名称（例如 mygame）";
                    throw new BuildFailedException($"场景 {scenePath} 的 Native 查询名单含无效值“{value}”。请填写{expected}。");
                }
                m_Names.Add(android ? value : value.ToLowerInvariant());
            }
        }

        /// <summary>在当前构建的清单中合并指定包名，并通过已有权限规则登记网络状态权限。</summary>
        internal void ApplyAndroid(NovaBuildContext context)
        {
            if (m_QueryVpn)
                context.AddManifestRules(new ManifestRuleSet
                { Permissions = new[] { new PermissionRule("android.permission.ACCESS_NETWORK_STATE") } });
            if (m_Names.Count == 0) return;
            ApplyAndroidPackages(context.AndroidManifest, m_Names);
        }

        /// <summary>把已校验并排序的包名加入传入的 XML 树，构建与产物预测复用同一合并规则。</summary>
        internal static void ApplyAndroidPackages(CustomAndroidManifest manifest, IEnumerable<string> names)
        {
            var declared = new HashSet<string>(StringComparer.Ordinal);
            foreach (XmlElement package in manifest.ManifestElement.SelectNodes("queries/package"))
                declared.Add(package.GetAttribute("name", manifest.AndroidXmlNamespace));
            XmlElement queries = manifest.ManifestElement["queries"];
            foreach (string name in names)
            {
                if (!declared.Add(name)) continue;
                if (queries == null)
                {
                    queries = manifest.CreateElement("queries");
                    manifest.ManifestElement.AppendChild(queries);
                }
                XmlElement package = manifest.CreateElement("package");
                package.Attributes.Append(manifest.CreateAndroidAttribute("name", name));
                queries.AppendChild(package);
            }
        }

#if UNITY_IOS
        private const string c_QueryKey = "LSApplicationQueriesSchemes";
        internal const string IOSLimitGuardPath = "Libraries/NovaNativeQuerySchemeLimit.c";
        internal const string IOSLimitGuardSource =
            "#include <Availability.h>\n" +
            "#if __IPHONE_OS_VERSION_MAX_ALLOWED >= 270000\n" +
            "#error \"Nova: iOS 27 and later SDKs allow up to 25 LSApplicationQueriesSchemes. Reduce the combined Native and SDK query list.\"\n" +
            "#endif\n";
        // 保存到导出工程根目录，未加入 Xcode 工程、应用 Target 或 Resources。
        private const string c_OwnedSchemesFile = ".nova-native-query-schemes";

        /// <summary>在 Unity 和 SDK 写入本次产物前，撤回上次 Nova 独自追加的值。</summary>
        internal static void RemovePreviousIOSSchemes(string buildPath)
        {
            string record = Path.Combine(buildPath, c_OwnedSchemesFile);
            if (!File.Exists(record)) return;
            string path = Path.Combine(buildPath, "Info.plist");
            if (File.Exists(path))
            {
                var plist = new PlistDocument();
                plist.ReadFromFile(path);
                if (plist.root[c_QueryKey] is PlistElementArray array)
                {
                    foreach (string name in File.ReadAllLines(record))
                    {
                        int index = array.values.FindIndex(item => item is PlistElementString text && text.value == name);
                        if (index >= 0) array.values.RemoveAt(index);
                    }
                    if (array.values.Count == 0) plist.root.values.Remove(c_QueryKey);
                    plist.WriteToFile(path);
                }
            }
            File.Delete(record);
        }

        /// <summary>所有常规 SDK 的 plist 写入结束后，再合并已有声明并按最终链接的 Apple SDK 检查 25 / 50 项上限。</summary>
        internal void ApplyIOS(string buildPath)
        {
            if (m_Names.Count == 0)
            {
                UpdateIOSLimitGuard(buildPath, false);
                return;
            }
            var plist = new PlistDocument();
            string path = Path.Combine(buildPath, "Info.plist");
            plist.ReadFromFile(path);
            PlistElementArray array;
            if (!plist.root.values.TryGetValue(c_QueryKey, out PlistElement element))
                array = plist.root.CreateArray(c_QueryKey);
            else if (element is PlistElementArray existing)
                array = existing;
            else
                throw new BuildFailedException($"{path} 的 {c_QueryKey} 应为字符串数组，请检查项目或 SDK 的声明。");

            var schemes = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 0; i < array.values.Count; i++)
            {
                if (!(array.values[i] is PlistElementString text) || !Uri.CheckSchemeName(text.value))
                    throw new BuildFailedException($"{path} 的 {c_QueryKey} 包含无效的 scheme，请检查项目或 SDK 的声明。");
                if (!schemes.Add(text.value)) array.values.RemoveAt(i--);
            }
            var added = new List<string>();
            foreach (string name in m_Names)
            {
                if (!schemes.Add(name)) continue;
                added.Add(name);
                array.AddString(name);
            }
            if (schemes.Count > 50)
                throw new BuildFailedException($"iOS 合并项目及 SDK 的查询 scheme 后共有 {schemes.Count} 项，最多 50 项。请减少名单。");
            UpdateIOSLimitGuard(buildPath, schemes.Count > 25);
            // 先记录，再写 plist。若写入中断，下一次预处理仍能撤回本次声明。
            if (added.Count > 0)
                File.WriteAllLines(Path.Combine(buildPath, c_OwnedSchemesFile), added);
            plist.WriteToFile(path);
        }

        /// <summary>26–50 项时在应用主 Target 编译一个 SDK 版本校验，允许导出与实际 Archive 使用不同的 Xcode。</summary>
        private static void UpdateIOSLimitGuard(string buildPath, bool required)
        {
            string path = Path.Combine(buildPath, IOSLimitGuardPath);
            string projectPath = PBXProject.GetPBXProjectPath(buildPath);
            if (!required && !File.Exists(projectPath)) return;
            var project = new PBXProject();
            project.ReadFromFile(projectPath);
            string guid = project.FindFileGuidByProjectPath(IOSLimitGuardPath);
            if (required)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                File.WriteAllText(path, IOSLimitGuardSource);
                if (!string.IsNullOrEmpty(guid)) return;
                guid = project.AddFile(IOSLimitGuardPath, IOSLimitGuardPath, PBXSourceTree.Source);
                project.AddFileToBuild(project.GetUnityMainTargetGuid(), guid);
            }
            else
            {
                if (File.Exists(path)) File.Delete(path);
                if (string.IsNullOrEmpty(guid)) return;
                project.RemoveFile(guid);
            }
            project.WriteToFile(projectPath);
        }
#endif
    }
}
