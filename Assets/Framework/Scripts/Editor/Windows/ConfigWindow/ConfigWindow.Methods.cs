/***************************************************************
 * (c) copyright 2026 - 2030, Solotopia
 * All Rights Reserved.
 * -------------------------------------------------------------
 * filename:  ConfigWindow.Methods.cs
 * author:    taoye
 * created:   2026/4/27
 * descrip:   Nova 全局环境配置窗口总调度及激活时环境检测刷新
 ***************************************************************/

using NovaFramework.Runtime;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace NovaFramework.Editor
{
    internal sealed partial class ConfigWindow : EditorWindow
    {
        /// <summary>
        /// Unity Editor 是否正在退出。
        /// </summary>
        private static bool s_IsEditorQuitting;

        /// <summary>
        /// 程序集是否即将重载。
        /// </summary>
        private static bool s_IsDomainReloading;

        /// <summary>
        /// 注册 Editor 退出与程序集重载通知，在系统切换期间撤下本窗口的关窗提示。
        /// </summary>
        [InitializeOnLoadMethod]
        private static void RegisterEditorQuitState()
        {
            s_IsEditorQuitting = false;
            s_IsDomainReloading = false;
            EditorApplication.wantsToQuit -= PrepareEditorQuit;
            EditorApplication.wantsToQuit += PrepareEditorQuit;
            EditorApplication.quitting -= MarkEditorQuitting;
            EditorApplication.quitting += MarkEditorQuitting;
            AssemblyReloadEvents.beforeAssemblyReload -= MarkDomainReloading;
            AssemblyReloadEvents.beforeAssemblyReload += MarkDomainReloading;
        }

        /// <summary>退出请求可能被其他窗口取消，先保留草稿并暂时撤下 Config 的未保存提示。</summary>
        private static bool PrepareEditorQuit()
        {
            MarkEditorQuitting();
            EditorApplication.delayCall += RestoreAfterCancelledQuit;
            return true;
        }

        /// <summary>若 Editor 继续运行，恢复仍在编辑的窗口的原生脏标。</summary>
        private static void RestoreAfterCancelledQuit()
        {
            s_IsEditorQuitting = false;
            SyncOpenWindowCloseStates();
        }

        /// <summary>
        /// 标记 Unity Editor 正在退出。
        /// </summary>
        private static void MarkEditorQuitting()
        {
            EditorApplication.delayCall -= RestoreAfterCancelledQuit;
            s_IsEditorQuitting = true;
            SyncOpenWindowCloseStates();
        }

        /// <summary>
        /// 标记程序集即将重载。
        /// </summary>
        private static void MarkDomainReloading()
        {
            s_IsDomainReloading = true;
            SyncOpenWindowCloseStates();
        }

        private static void SyncOpenWindowCloseStates()
        {
            foreach (var window in Resources.FindObjectsOfTypeAll<ConfigWindow>())
                window.SyncCloseState();
        }

        /// <summary>宿主切换期间保留草稿状态，仅暂停原生关窗提示。</summary>
        private static bool IsClosePromptSuspended =>
            s_IsEditorQuitting || s_IsDomainReloading || EditorApplication.isCompiling || EditorApplication.isUpdating ||
            EditorApplication.isPlaying != EditorApplication.isPlayingOrWillChangePlaymode;

        private void SyncCloseState()
        {
            bool prompt = m_IsDirty && !IsClosePromptSuspended;
            if (hasUnsavedChanges != prompt) hasUnsavedChanges = prompt;
        }

        /// <summary>
        /// 窗口启用时的初始化：从 WorkspaceActive 读取激活 Master、克隆 WorkingCopy、绑 SerializedObject、
        /// 补 Entry 格子、扫 Plugin 类型、注入 YooAsset 配置、订阅场景切换事件、安排环境检测、弹缺失引用清理对话。
        /// </summary>
        private void OnEnable()
        {
            saveChangesMessage = "配置有未保存的修改。选择「保存」将修改写入 ConfigMaster。要更新游戏运行配置，请在窗口顶栏点击「导出」。";
            InitializeResourceKeyPanel();
            EnsureEditingPlatform();
            bool reconciled = EditorUtil.Config.WorkspaceActive.ReconcileScene(EditorSceneManager.GetActiveScene().path);
            m_Master = reconciled ? EditorUtil.Config.WorkspaceActive.Get() : null;
            if (m_Master != null)
            {
                RebuildWorkingCopyAndSyncStructure();
                RefreshPluginCache();
                m_LastKnownChannel = m_Master.CurrentChannel;
                EditorUtil.Config.YooAssetInjector.Inject(m_Master);
            }
            EditorSceneManager.sceneOpened -= OnSceneOpenedRefresh;
            EditorSceneManager.sceneOpened += OnSceneOpenedRefresh;
            EditorApplication.update -= SyncCloseState;
            EditorApplication.update += SyncCloseState;
            SyncCloseState();
            QueueEnvironmentRefresh();
            PromptMissingRefsIfAny();
        }

        /// <summary>
        /// 窗口每次获得焦点都重新检测全部环境；延迟到当前交互结束，不修改配置或插件列表。
        /// </summary>
        private void OnFocus()
        {
            QueueEnvironmentRefresh();
        }

        /// <summary>
        /// 合并打开与聚焦触发的刷新请求；编译重载或退出期间不再安排新请求。
        /// </summary>
        private void QueueEnvironmentRefresh()
        {
            EditorApplication.delayCall -= RefreshEnvironmentChecks;
            if (s_IsEditorQuitting || s_IsDomainReloading) return;
            EditorApplication.delayCall += RefreshEnvironmentChecks;
        }

        /// <summary>
        /// 忽略会话缓存重新检测全部环境并重绘；编译或资源更新时延后，不读取或重建配置副本。
        /// </summary>
        private void RefreshEnvironmentChecks()
        {
            EditorApplication.delayCall -= RefreshEnvironmentChecks;
            if (this == null || s_IsEditorQuitting || s_IsDomainReloading) return;
            if (EditorApplication.isCompiling || EditorApplication.isUpdating)
            {
                QueueEnvironmentRefresh();
                return;
            }
            if (EditorApplication.isPlayingOrWillChangePlaymode) return;

            EditorUtil.Environment.RecheckAll();
            RunLubanCheck();
            RunPython3Check();
            RunHybridCLRCheck();
            Repaint();
        }

        /// <summary>窗口停用只解除订阅并清理工作副本。</summary>
        private void OnDisable()
        {
            EditorApplication.update -= SyncCloseState;
            EditorApplication.delayCall -= RefreshEnvironmentChecks;
            EditorSceneManager.sceneOpened -= OnSceneOpenedRefresh;
            DestroyWorkingCopy();
            m_IsDirty = false;
        }

        /// <summary>绘制窗口界面；Play Mode 下整体禁用并在顶部提示。</summary>
        private void OnGUI()
        {
            EnsureStyles();
            EditorUtil.Draw.DisabledGroup(EditorApplication.isPlayingOrWillChangePlaymode, DrawBody);
            if (EditorApplication.isPlayingOrWillChangePlaymode)
            {
                EditorUtil.Draw.HelpBox(MessageType.Warning, new[] { "请退出 Play Mode 后编辑。" }, false);
            }
        }

        /// <summary>
        /// 顶栏 + 左树 + 右面板 的三段式布局，最顶部绘制主标题行。
        /// </summary>
        private void DrawBody()
        {
            DrawMainTitle();
            DrawTopBar();
            EditorUtil.Draw.Layout.Horizontal(() =>
            {
                DrawLeftTree();
                DrawRightPanel();
            });
            ApplyPendingSave();
            ApplyPendingCoordSwitch();
            PollChannelChangeForRepaint();
        }

        /// <summary>
        /// 绘制窗口主标题行（居中加粗，上下各 8px 空行，底部细分隔线）。
        /// </summary>
        private void DrawMainTitle()
        {
            // 保险调用：防止域重载等边缘路径绕过 OnGUI 顶层 EnsureStyles 的情况
            EnsureStyles();
            EditorUtil.Draw.Space(8f);
            EditorUtil.Draw.Layout.Horizontal(() =>
            {
                EditorUtil.Draw.FlexibleSpace();
                EditorUtil.Draw.Label("Config 全局配置中心", m_MainTitleStyle, false);
                EditorUtil.Draw.FlexibleSpace();
            });
            EditorUtil.Draw.Space(8f);
            EditorUtil.Draw.Line();
        }

        /// <summary>
        /// 应用延迟的坐标切换：在 DrawRightPanel 绘制完成后调用，此时当前编辑的字段已在旧坐标格子下完成失焦提交，
        /// 再写入新的平台、渠道与模式；编辑平台仅保存在窗口状态中，不写入 WorkingCopy 或 ConfigMasterSO。
        /// </summary>
        private void ApplyPendingCoordSwitch()
        {
            if (!m_HasPendingCoordSwitch) return;
            m_HasPendingCoordSwitch = false;
            if (m_WorkingCopy == null) return;
            m_EditingPlatform = m_PendingPlatform;
            m_WorkingCopy.CurrentChannel = m_PendingChannel;
            m_WorkingCopy.CurrentDevelopMode = m_PendingDevelopMode;
            m_LastKnownChannel = m_PendingChannel;
            Repaint();
        }

        /// <summary>
        /// 确保窗口拥有有效的编辑平台；首次打开优先使用 Unity Active BuildTarget，未映射时回退 Android。
        /// </summary>
        private void EnsureEditingPlatform()
        {
            if (m_EditingPlatform != PlatformType.None) return;
            PlatformType activePlatform = EditorUtil.Config.ActivePlatform.Current;
            m_EditingPlatform = activePlatform != PlatformType.None ? activePlatform : PlatformType.Android;
        }

        /// <summary>
        /// 判断当前编辑平台是否与 Unity Active BuildTarget 对应平台一致。
        /// </summary>
        /// <returns>两者均有效且一致时返回 true。</returns>
        private bool IsEditingPlatformAligned()
        {
            return IsPlatformAligned(m_EditingPlatform, EditorUtil.Config.ActivePlatform.Current);
        }

        /// <summary>
        /// 比较显式编辑平台与活动构建平台，用于统一导出和 YooAsset 生效门禁。
        /// </summary>
        /// <param name="editingPlatform">ConfigWindow 当前编辑平台。</param>
        /// <param name="activePlatform">Unity Active BuildTarget 对应平台。</param>
        /// <returns>两者均有效且一致时返回 true。</returns>
        private static bool IsPlatformAligned(PlatformType editingPlatform, PlatformType activePlatform)
        {
            return editingPlatform != PlatformType.None && editingPlatform == activePlatform;
        }

        /// <summary>
        /// 轮询 CurrentChannel 变化触发 Repaint，保证 Inspector 修改也能被窗口感知。
        /// </summary>
        private void PollChannelChangeForRepaint()
        {
            ConfigMasterSO workingSrc = m_WorkingCopy != null ? m_WorkingCopy : m_Master;
            if (workingSrc != null && workingSrc.CurrentChannel != m_LastKnownChannel)
            {
                m_LastKnownChannel = workingSrc.CurrentChannel;
                Repaint();
            }
        }

        /// <summary>
        /// 刷新 SerializeReference Plugin 类型缓存及 Kit Config 类型缓存。
        /// </summary>
        private void RefreshPluginCache()
        {
            m_PluginTypeCache = EditorUtil.Config.SDKPluginScanner.ScanAll();
            m_PluginPanelActionCache = EditorUtil.Config.SDKPluginScanner.ScanPanelActions();
            m_KitTypeCache = EditorUtil.Config.KitConfigScanner.ScanAll();
        }

        /// <summary>
        /// 读取统一刷新后的 Luban 环境检测结果。
        /// </summary>
        private void RunLubanCheck()
        {
            m_LubanCheckResult = EditorUtil.Environment.LubanChecker.Check();
        }

        /// <summary>
        /// 读取统一刷新后的 Python3 环境检测结果。
        /// </summary>
        private void RunPython3Check()
        {
            m_Python3CheckResult = EditorUtil.Environment.Python3Checker.Check();
        }

        /// <summary>
        /// 读取统一刷新后的 HybridCLR 环境检测结果。
        /// </summary>
        private void RunHybridCLRCheck()
        {
            m_HybridCLRCheckResult = EditorUtil.Environment.HybridCLRChecker.Check();
        }

        /// <summary>
        /// 场景切换回调（仅响应 Single 加载模式）；切换后重新从 WorkspaceActive 读取激活 Master，
        /// 若 Master 发生变更则销毁旧 WorkingCopy、重建新 WorkingCopy。YooAsset 注入由 SceneRoute 统一完成。
        /// </summary>
        /// <param name="scene">新打开的场景。</param>
        /// <param name="mode">打开模式。</param>
        private void OnSceneOpenedRefresh(Scene scene, OpenSceneMode mode)
        {
            if (mode != OpenSceneMode.Single) return;
            if (!EditorUtil.Config.WorkspaceActive.ReconcileScene(scene.path)) return;
            ConfigMasterSO fresh = EditorUtil.Config.WorkspaceActive.Get();
            if (ReferenceEquals(fresh, m_Master)) return;
            ResolveDirtyForSceneChange();
            m_Master = fresh;
            DestroyWorkingCopy();
            if (m_Master != null)
            {
                RebuildWorkingCopyAndSyncStructure();
                RefreshPluginCache();
            }
            m_IsDirty = false;
            Repaint();
        }

        /// <summary>
        /// 基于当前 m_Master 克隆 WorkingCopy、绑定 SerializedObject；
        /// 调用前必须确保 m_Master != null。调用前应先 DestroyWorkingCopy 销毁旧副本。
        /// </summary>
        private void RebuildWorkingCopy()
        {
            m_WorkingCopy = UnityEngine.Object.Instantiate(m_Master);
            m_WorkingCopy.hideFlags = UnityEngine.HideFlags.DontSave;
            m_MasterSO = new SerializedObject(m_WorkingCopy);
            InitializeResourceKeyPanel();
            m_IsDirty = false;
        }

        /// <summary>
        /// 先从真实资产建立 WorkingCopy，再仅在副本上补齐枚举矩阵；结构变化也作为待保存修改。
        /// </summary>
        private void RebuildWorkingCopyAndSyncStructure()
        {
            RebuildWorkingCopy();
            if (m_WorkingCopy == null) return;
            string before = EditorJsonUtility.ToJson(m_WorkingCopy);
            m_WorkingCopy.ApplyPrivacyInfoDefaultOnce();
            try { ResourceKeyStore.MigrateLegacy(m_WorkingCopy); }
            catch (System.Exception exception) { m_ResourceKeyError = exception.Message; }
            EditorUtil.Config.StructureGuard.SyncEnumGrid(m_WorkingCopy);
            m_MasterSO?.Update();
            bool structureChanged = !string.Equals(
                before,
                EditorJsonUtility.ToJson(m_WorkingCopy),
                System.StringComparison.Ordinal);
            // 历史矩阵不一致也应点亮保存按钮，让统一保存入口自动整理旧维度残留。
            bool needsDimensionRepair = EditorUtil.Config.Validator
                .ValidateDimensionInvariants(m_WorkingCopy).Count > 0;
            m_IsDirty = structureChanged || needsDimensionRepair;
        }

        /// <summary>
        /// 销毁 WorkingCopy 及其绑定的 SerializedObject；安全处理 null 情况。
        /// <para>同步清空依赖 m_MasterSO 的 ReorderableList 缓存与折叠状态，</para>
        /// <para>避免下一帧 GUI 访问已 Dispose 的 SerializedProperty 抛 NullReferenceException。</para>
        /// </summary>
        private void DestroyWorkingCopy()
        {
            m_HybridCLRAotMetadataDllsList = null;
            m_HybridCLRStartupGameDllsList = null;
            m_HybridCLRRunningGameDllsList = null;
            m_AotDllFoldouts.Clear();
            m_StartupGameDllFoldouts.Clear();
            m_RunningGameDllFoldouts.Clear();

            if (m_MasterSO != null)
            {
                m_MasterSO.Dispose();
                m_MasterSO = null;
            }
            if (m_WorkingCopy != null)
            {
                UnityEngine.Object.DestroyImmediate(m_WorkingCopy);
                m_WorkingCopy = null;
            }
        }

        /// <summary>
        /// 通过共享设计态保存链提交当前编辑坐标；保存后刷新界面，不生成运行配置或密钥源码。
        /// </summary>
        /// <param name="rebuildWorkingCopy">默认重建当前窗口副本；关窗和切坐标调用可保留副本，由其后续流程处理。</param>
        /// <returns>真实资产保存完成时返回 true；保存失败保留草稿，写入已开始时明确报告边界。</returns>
        private bool CommitWorkingCopyToAsset(bool rebuildWorkingCopy = true)
        {
            if (m_Master == null || m_WorkingCopy == null) return false;
            EditorUtil.Config.DesignTimeEditing.SaveResult result;
            try
            {
                result = EditorUtil.Config.DesignTimeEditing.SaveWorkingCopy(m_Master, m_WorkingCopy, m_MasterSO,
                    new EditorUtil.Config.DimensionProjector.Coord(
                        m_EditingPlatform, m_WorkingCopy.CurrentChannel, m_WorkingCopy.CurrentDevelopMode),
                    new EditorUtil.Config.DesignTimeEditing.SaveOptions
                    {
                        SaveAllAssets = true,
                        CompleteLegacyMigration = true,
                    });
            }
            catch (EditorUtil.Config.DesignTimeEditing.DesignTimeSaveException exception)
            {
                string detail = exception.InnerException?.Message ?? exception.Message;
                if (exception.FailureStage == "resource-key-validation")
                    m_ResourceKeyError = detail;
                Debug.LogError(exception.WriteStarted
                    ? "[ConfigWindow] 配置保存未完成，真实资产写入已开始，请核对资产和草稿：" + detail
                    : "[ConfigWindow] 配置未保存：" + detail);
                if (exception.FailureStage != "resource-key-validation") ScheduleSaveFailedDialog(exception.WriteStarted);
                return false;
            }
            if (!result.Committed) return false;
            if (!string.IsNullOrEmpty(result.MigrationWarning))
                Debug.LogError("[ConfigWindow] 旧密钥文件尚未清理：" + result.MigrationWarning);
            m_ResourceKeyError = null;
            m_IsDirty = false;
            // 当前窗口是否重建由原调用参数决定；其他无草稿窗口经适配器刷新。
            if (rebuildWorkingCopy)
            {
                try
                {
                    DestroyWorkingCopy();
                    RebuildWorkingCopy();
                }
                catch (System.Exception)
                {
                    Debug.LogWarning("[ConfigWindow] 配置已保存，但工作副本刷新失败，请重新打开配置窗口。");
                }
            }
            m_IsPublishingSaveNotification = true;
            try
            {
                foreach (string warning in EditorUtil.Config.DesignTimeEditing.NotifyMasterSaved(m_Master))
                    Debug.LogWarning("[ConfigWindow] " + warning);
            }
            finally { m_IsPublishingSaveNotification = false; }
            return true;
        }

        /// <summary>
        /// 在右面板完成当前帧绘制和字段提交后，执行顶栏登记的保存请求。
        /// </summary>
        private void ApplyPendingSave()
        {
            if (!m_HasPendingSave) return;
            m_HasPendingSave = false;
            CommitWorkingCopyToAsset();
        }

        /// <summary>
        /// 延迟初始化自定义 GUIStyle。每个 style 独立判空，防止域重载后 native 对象失效但 C# 引用非 null 的情况。
        /// </summary>
        private void EnsureStyles()
        {
            // 注意：域重载后 GUIStyle 的 native 层会失效，不能用单一守卫字段统一拦截，
            // 必须每个 style 独立 null 检查，保证任意入口进来都能安全重建。
            if (m_MainTitleStyle == null)
            {
                m_MainTitleStyle = new GUIStyle(EditorStyles.boldLabel)
                {
                    fontSize = 18,
                    fontStyle = FontStyle.Bold,
                    alignment = TextAnchor.MiddleCenter,
                };
            }

            if (m_TitleStyle == null)
            {
                m_TitleStyle = new GUIStyle(EditorStyles.whiteLargeLabel)
                {
                    fontSize = 16,
                    fontStyle = FontStyle.Bold,
                };
            }

            if (m_SectionTitleStyle == null)
            {
                m_SectionTitleStyle = new GUIStyle(EditorStyles.boldLabel)
                {
                    fontSize = 12,
                    normal = { textColor = new Color(0.7f, 0.85f, 1f) }
                };
            }

            if (m_ResourceKeyCardStyle == null)
            {
                // 卡片四周保留均匀内边距；卡片字段缩短标签列，保持输入起点对齐。
                m_ResourceKeyCardStyle = new GUIStyle(EditorStyles.helpBox)
                {
                    margin = new RectOffset(0, 0, 2, 2),
                    padding = new RectOffset(c_ResourceKeyCardPadding, c_ResourceKeyCardPadding,
                        c_ResourceKeyCardPadding, c_ResourceKeyCardPadding),
                };
            }

            if (m_StatusReadyStyle == null)
            {
                m_StatusReadyStyle = new GUIStyle(EditorStyles.boldLabel)
                {
                    normal = { textColor = new Color(0.4f, 0.85f, 0.4f) },
                    fontSize = 13
                };
            }

            if (m_StatusErrorStyle == null)
            {
                m_StatusErrorStyle = new GUIStyle(EditorStyles.boldLabel)
                {
                    normal = { textColor = new Color(0.95f, 0.4f, 0.35f) },
                    fontSize = 13
                };
            }

            if (m_CodeStyle == null)
            {
                m_CodeStyle = new GUIStyle(EditorStyles.label)
                {
                    fontSize = 11,
                    wordWrap = false,
                    font = Font.CreateDynamicFontFromOSFont("Menlo", 11),
                    normal = { textColor = new Color(0.8f, 0.95f, 0.7f) }
                };
            }

            if (m_DescStyle == null)
            {
                m_DescStyle = new GUIStyle(EditorStyles.label)
                {
                    wordWrap = true,
                    normal = { textColor = new Color(0.75f, 0.75f, 0.75f) }
                };
            }
        }
    }
}
