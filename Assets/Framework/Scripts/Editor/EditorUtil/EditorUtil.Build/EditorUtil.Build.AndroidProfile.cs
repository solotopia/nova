/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  EditorUtil.Build.AndroidProfile.cs
 * author:    Nova
 * created:   2026/12/01
 * descrip:   新工程的 Android 构建配置准备与只读检查
 ***************************************************************/

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Build.Profile;
using UnityEngine;

namespace NovaFramework.Editor
{
    public static partial class EditorUtil
    {
        public static partial class Build
        {
            // Unity 6000.4 的标准 Android 平台标识。其他基于 Android 的派生平台使用自己的标识。
            private const string c_AndroidPlatformId = "b9b35072a6f44c2e863f17467ea3dc13";

            /// <summary>在活动 Android 工程中复用项目自有的配置；缺少时创建一份沿用全局场景的配置，返回资产路径。</summary>
            public static string EnsureAndroidBuildProfile()
            {
                if (EditorUserBuildSettings.activeBuildTarget != BuildTarget.Android)
                    throw new InvalidOperationException("请先将当前工程切换到 Android。");
                return EnsureAndroidBuildProfile("Assets");
            }

            /// <summary>在指定工程资产根下查找并按需创建配置，仅写入新资产及其缺少的父目录。</summary>
            internal static string EnsureAndroidBuildProfile(string assetRoot)
            {
                string existing = FindAndroidBuildProfiles(assetRoot).FirstOrDefault();
                if (existing != null) return existing;
                if (!BuildPipeline.IsBuildTargetSupported(BuildTargetGroup.Android, BuildTarget.Android))
                    throw new InvalidOperationException("当前 Unity 编辑器缺少 Android Build Support。");

                string settings = assetRoot + "/Settings";
                string folder = settings + "/Build Profiles";
                string destination = folder + "/Android.asset";
                var createdFolders = new List<(string path, string guid)>();
                string temporary = null;
                string createdGuid = null;
                BuildProfile draft = null;
                BuildProfile profile = null;
                try
                {
                    if (ProfilePathIsOccupied(destination))
                        throw new IOException("Android 构建配置的目标路径已被占用：" + destination);

                    // Unity 6000.4 通过序列化字段保存目标平台。实例化副本时引擎会解析平台标识并初始化原生平台设置。
                    draft = ScriptableObject.CreateInstance<BuildProfile>();
                    using (var serialized = new SerializedObject(draft))
                    {
                        var target = serialized.FindProperty("m_BuildTarget");
                        if (target == null || (target.propertyType != SerializedPropertyType.Enum && target.propertyType != SerializedPropertyType.Integer))
                            throw new InvalidOperationException("当前 Unity 版本的 Build Profile 平台字段不受支持。");
                        target.intValue = (int)BuildTarget.Android;
                        serialized.ApplyModifiedPropertiesWithoutUndo();
                    }
                    profile = UnityEngine.Object.Instantiate(draft);
                    profile.name = "Android";
                    if (!IsAndroidBuildProfile(profile) || profile.overrideGlobalScenes)
                        throw new InvalidOperationException("Unity 未能初始化沿用全局场景的 Android 构建配置。");

                    CreateProfileFolder(assetRoot, "Settings", createdFolders);
                    CreateProfileFolder(settings, "Build Profiles", createdFolders);
                    // MoveAsset 在目标被占用时拒绝移动；避免 CreateAsset 在最终路径覆盖其他配置。
                    temporary = folder + "/NovaAndroid-" + Guid.NewGuid().ToString("N") + ".asset";
                    AssetDatabase.CreateAsset(profile, temporary);
                    createdGuid = AssetDatabase.AssetPathToGUID(temporary);
                    if (string.IsNullOrEmpty(createdGuid)) throw new IOException("Unity 未保存 Android 构建配置。");
                    string error = AssetDatabase.MoveAsset(temporary, destination);
                    if (!string.IsNullOrEmpty(error)) throw new IOException(error);
                    AssetDatabase.ImportAsset(destination, ImportAssetOptions.ForceSynchronousImport | ImportAssetOptions.ForceUpdate);
                    var saved = AssetDatabase.LoadAssetAtPath<BuildProfile>(destination);
                    if (AssetDatabase.AssetPathToGUID(destination) != createdGuid || !IsAndroidBuildProfile(saved) || saved.overrideGlobalScenes)
                        throw new IOException("Android 构建配置保存后无法核对：" + destination);
                    return destination;
                }
                catch
                {
                    string owned = !string.IsNullOrEmpty(createdGuid) ? AssetDatabase.GUIDToAssetPath(createdGuid) :
                        profile != null ? AssetDatabase.GetAssetPath(profile) : null;
                    if (owned != null && (owned == temporary || owned == destination))
                    {
                        if (!AssetDatabase.DeleteAsset(owned)) UnityEngine.Debug.LogWarning("无法清理本次创建的构建配置：" + owned);
                    }
                    for (int i = createdFolders.Count - 1; i >= 0; i--)
                    {
                        var (path, guid) = createdFolders[i];
                        if (AssetDatabase.GUIDToAssetPath(guid) == path && AssetDatabase.IsValidFolder(path) &&
                            !Directory.EnumerateFileSystemEntries(ProfilePhysicalPath(path)).Any() && !AssetDatabase.DeleteAsset(path))
                            UnityEngine.Debug.LogWarning("无法清理本次创建的空目录：" + path);
                    }
                    throw;
                }
                finally
                {
                    if (draft != null) UnityEngine.Object.DestroyImmediate(draft);
                    if (profile != null && !EditorUtility.IsPersistent(profile)) UnityEngine.Object.DestroyImmediate(profile);
                }
            }

            /// <summary>通过 AssetDatabase 创建固定父目录，记录本次创建的 GUID 供失败时回收空目录。</summary>
            private static void CreateProfileFolder(string parent, string name, ICollection<(string path, string guid)> createdFolders)
            {
                string path = parent + "/" + name;
                if (AssetDatabase.IsValidFolder(path)) return;
                if (ProfilePathIsOccupied(path))
                    throw new IOException("构建配置目录的路径已被占用：" + path);
                string guid = AssetDatabase.CreateFolder(parent, name);
                string actual = AssetDatabase.GUIDToAssetPath(guid);
                if (!string.IsNullOrEmpty(actual)) createdFolders.Add((actual, guid));
                if (actual != path)
                    throw new IOException("无法创建构建配置目录：" + path);
            }

            /// <summary>相对当前 Unity 项目的 Assets 解析磁盘位置，兼容从其他工作目录启动的批处理。</summary>
            private static string ProfilePhysicalPath(string assetPath) =>
                Path.Combine(Application.dataPath, assetPath.Substring("Assets/".Length));

            /// <summary>文件、目录和待导入的独立 meta 都占用目标，不能被创建操作替换。</summary>
            private static bool ProfilePathIsOccupied(string assetPath)
            {
                string path = ProfilePhysicalPath(assetPath);
                return File.Exists(path) || Directory.Exists(path) || File.Exists(path + ".meta");
            }

            /// <summary>按实际资产类型、构建目标和平台标识查找工程配置，排除版本化 Sample 中的示例。</summary>
            private static string[] FindAndroidBuildProfiles(string assetRoot)
            {
                return AssetDatabase.FindAssets("t:BuildProfile", new[] { assetRoot })
                    .Select(AssetDatabase.GUIDToAssetPath)
                    .Where(path => !path.StartsWith("Assets/Samples/", StringComparison.OrdinalIgnoreCase) &&
                                   AssetDatabase.GetMainAssetTypeAtPath(path) == typeof(BuildProfile) &&
                                   IsAndroidBuildProfile(AssetDatabase.LoadAssetAtPath<BuildProfile>(path)))
                    .OrderBy(path => path, StringComparer.Ordinal)
                    .ToArray();
            }

            /// <summary>用 Unity 原生序列化数据识别标准 Android 配置，不依赖资产名称或当前活动配置。</summary>
            private static bool IsAndroidBuildProfile(BuildProfile profile)
            {
                if (profile == null) return false;
                using var serialized = new SerializedObject(profile);
                return serialized.FindProperty("m_BuildTarget")?.intValue == (int)BuildTarget.Android &&
                       serialized.FindProperty("m_PlatformId")?.stringValue == c_AndroidPlatformId;
            }

            /// <summary>报告 Android 首装需要的配置路径，既有项目仍可使用传统构建入口。</summary>
            internal static BuildReadinessRule InspectAndroidBuildProfile(BuildTarget target, string assetRoot)
            {
                if (target != BuildTarget.Android)
                    return CreateRule("NOVA-BUILD-013", "buildProfile", BuildReadinessRuleStatus.NotApplicable,
                        "此项仅检查 Android 工程的构建配置。", target.ToString());
                var paths = FindAndroidBuildProfiles(assetRoot);
                return paths.Length == 0
                    ? CreateRule("NOVA-BUILD-013", "buildProfile", BuildReadinessRuleStatus.Warning,
                        "工程缺少 Android Build Profile。Android 新项目应在首装时补齐。", assetRoot)
                    : CreateRule("NOVA-BUILD-013", "buildProfile", BuildReadinessRuleStatus.Pass,
                        "已找到工程自己的 Android Build Profile。", string.Join("\n", paths));
            }
        }
    }
}
