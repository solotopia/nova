# ConfigWindow

**类签名**：`internal sealed partial class ConfigWindow : EditorWindow`
**命名空间**：`NovaFramework.Editor`
**菜单路径**：`Nova/Open Config`（`[MenuItem("Nova/Open Config")]`）

设计态保存复用 [共享保存服务](../EditorUtil/EditorUtil.Config/EditorUtil.Config.DesignTimeEditing.md)。提交前失败提示未保存；真实资产写入开始后失败提示保存未完成并要求核对资产，不承诺资产没有修改，也不自动回滚或重放。

Nova 全局配置窗口，三段式布局（顶栏 + 左树 + 右面板），集中管理 ConfigMasterSO 的 Platform×Channel 矩阵编辑、SDK Plugin 配置、AppConfigs 与 Custom 参数填写、HybridCLR DLL 配置、CDN 内容部署及 Luban/Python3 环境检查。Platform、Channel 与 DevelopMode 均可在窗口内切换；编辑平台是窗口本地状态，不写入 ConfigMasterSO。编辑平台与 Unity Active BuildTarget 一致时才允许导出 ConfigRuntimeSO 并使对应 YooAsset 配置生效。

每次打开或切回 Config 窗口，都会在当前交互结束后通过统一入口重新执行全部已接入的环境检测，忽略之前的会话缓存。当前包括 Luban、Python3 和 HybridCLR；以后新增检测按[环境检测扩展约定](../EditorUtil/EditorUtil.Environment/EditorUtil.Environment.md#统一刷新与新增检测项)登记后自动参与，窗口不维护固定的重检名单。HybridCLR 安装完成后切回窗口即可更新状态，无需重启 Unity；“重新检测”按钮仍可手动使用。检测只说明对应工具环境状态，不代表 HybridCLR 已启用、产物已生成或游戏热更已验证。

聚焦刷新仅更新环境检测，不重读 ConfigMaster、不重建配置副本、不刷新插件列表，也不保存或导出配置。打开和聚焦请求合并为一次，关闭或程序集重载时取消排队刷新，编译及资源更新期间延后执行，Play Mode 中不执行。

“通用配置 → 隐私配置”负责 AES 全局密钥、独立包扩展区、iOS 隐私清单和 Info.plist 用途说明，沿用三维掩码与 WorkingCopy 保存路径。主框架通过通用 `PrivacyPanelExtensions` 接受包内 Editor 注册，在 AES 区后绘制已安装扩展；扩展数据保存在 `PrivacyConfigs.ExtensionConfigsJson`，随原链保存、深拷贝和导出。未安装包时隐藏对应扩展面板并保留数据。两个 iOS 区域继续随平台整体灰显。

安装可选包 `com.solotopia.nova.framework.memory.protection` 后，其 Editor 注册“内存数据防护”，提供检测、定期换钥和 ACTk 状态检查；开关及旧配置迁移、购买导入说明均归该包维护。详见 [PrivacyConfigs](../../Runtime/Modules/Config/PrivacyConfigs.md) 和 MemoryProtection 包文档（包 `com.solotopia.nova.framework.memory.protection`，包内 [按包定位：Nova/Docs/MemoryProtection.md](../../Runtime/Modules/SDK/INDEX.md#sdk--kit-包文档发现)）。

扩展接入点为 `NovaFramework.Editor.PrivacyPanelExtensions.Register(string extensionKey, int order, Action<SerializedProperty, Action> drawer)`；同键重复注册会替换旧回调，按 `order` 再按键排序。回调仅编辑当前坐标的 Privacy 工作副本，并可请求窗口重绘；真实资产保存与维度广播仍由 ConfigWindow 负责。`Unregister(string extensionKey)` 移除对应扩展。

---

## §2 文件表

| 文件 | 类 | 说明 |
|------|----|------|
| [Editor/Windows/ConfigWindow/ConfigWindow.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.cs) | `ConfigWindow` | public 开口：`Open`、`OpenLubanSection` 与五个 Guard 配置导航入口；Guard 可定位实际 ConfigMaster、导出坐标及应用、隐私、名字空间、SDK、Kit 面板 |
| [Editor/Windows/ConfigWindow/ConfigWindow.Visitors.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.Visitors.cs) | `ConfigWindow` | 字段：常量 + 运行时状态字段 + `LeftTreeGroup` + `LeftTreeItem` 枚举；窗口本地编辑平台 `m_EditingPlatform`；延迟切坐标守卫字段：`m_HasPendingCoordSwitch`、`m_PendingPlatform`、`m_PendingChannel`、`m_PendingDevelopMode` |
| [Editor/Windows/ConfigWindow/ConfigWindow.Methods.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.Methods.cs) | `ConfigWindow` | 总调度：`OnEnable`、`OnFocus`、`OnDisable`、`QueueEnvironmentRefresh`、`RefreshEnvironmentChecks`（通过统一入口重检全部环境）、`OnGUI`、`DrawBody`、`DrawMainTitle`、`ApplyPendingCoordSwitch`、`PollChannelChangeForRepaint`、`RefreshPluginCache`、`RunLubanCheck`、`RunPython3Check`、`RunHybridCLRCheck`、`CommitWorkingCopyToAsset`（保存后广播 `EditorUtil.Config.Events.ActiveConfigMasterSaved`）；`EnsureStyles`（GUIStyle 懒初始化） |
| [Editor/Windows/ConfigWindow/ConfigWindow.AgentEditing.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.AgentEditing.cs) | `ConfigWindow` | 注册共享保存的草稿检测和保存后刷新；检查实际窗口的 dirty、未提交属性与待执行请求，不覆盖草稿，当前保存窗口保留是否重建副本的原调用参数。 |
| [Editor/Windows/ConfigWindow/ConfigWindow.TopBar.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.TopBar.cs) | `ConfigWindow` | 顶栏：`DrawTopBar`、`OnClickSelectExportAsset`、`OnClickSave`、`RebindMaster`、`CreateMasterInteractive`、`PickMasterInteractive`、`RevealMasterInFinder`、`TryApplyPlatform` / `TryApplyChannel` / `TryApplyDevelopMode`（延迟切换坐标，见 PAT-22 升级）、`OnClickExport` / `TryExport`（先校验编辑平台与 Active BuildTarget 一致；Error 阻断；纯 Warning 要求显式确认后可继续；导出成功后清除待导出状态并追加场景 `DevelopMode` 快照回写） |
| [Editor/Windows/ConfigWindow/ConfigWindow.LeftTree.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.LeftTree.cs) | `ConfigWindow` | 左树：`DrawLeftTree`、`DrawLeftTreeItem`、`DrawSDKTreeItem`、`DrawKitGroupItems`、`DrawKitTreeItem`；SDK/Kit 勾选写 WorkingCopy（`workingSrc.EnabledSDKs/EnabledKits`）+ `m_IsDirty=true`，不直写 `m_Master`，延迟保存机制对齐；`TryChangeSelection` 清除键盘焦点（`GUI.FocusControl(null)` + `EditorGUIUtility.editingTextField=false`）后更新选中状态 |
| [Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.cs) | `ConfigWindow` | 右面板：`DrawRightPanel`、`DrawVerticalSeparator`、`DrawNamespacePanel`、`DrawAppConfigsPanel`、`DrawCustomConfigRows`、`DrawSDKPanel`、`DrawKitPanel`；应用配置面板同时编辑 `CustomConfigCmdName / CustomName` 与直接展开的本地 JSONPath key-value 行；标题+掩码内联行由 `DrawPanelTitleWithMask` 统一绘制 |
| [Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.Luban.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.Luban.cs) | `ConfigWindow` | Luban 面板：`DrawLubanSection`、`DrawLubanStatusAndButtons`、`DrawLubanWindowsExportWarning`、`DrawLubanInstallGuide`、`ResolveDotnetStatusText`、`ResolveLubanDllStatusText`、`IsDotnetReady`、`GetLubanWindowsExportWarningText` |
| [Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.Python3.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.Python3.cs) | `ConfigWindow` | Python3 面板：`DrawPython3Section`、`DrawPython3StatusAndButtons`、`ResolvePython3StatusText` |
| [Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.HybridCLR.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.HybridCLR.cs) | `ConfigWindow` | HybridCLR 面板：`DrawHybridCLRPanel`、`DrawHybridCLREntranceSection`、`DrawHybridCLRAotMetadataSection`、`DrawHybridCLRGameDllSection`；ReorderableList 辅助：`EnsureHybridCLRAotMetadataDllsList`、`EnsureHybridCLRGameDllsList`、`DrawHybridCLRDllEntryElementCore`（三字段：源位置 / 目标位置 / Asset 地址）、`OnAddHybridCLRAotMetadataDllEntry`、`OnAddHybridCLRGameDllEntry`、`OnAddHybridCLRDllEntry`；维度化接线：`ResolveHybridCLRDllListProp`（按当前坐标+HybridEditorConfigsMask 解析 Dll 列表 SerializedProperty，IsGlobal 回落顶层，mask 非全局时进入坐标即建份经 `EnsureHybridEditorConfigsOverrideIndexAtCoord` 含顶层快照，list 绑 Override 内嵌列表）、`CommitHybridCLRDllEntryField`（单字段写入经 Ensure 懒创建落 Override 份）、`OnPickFolderForRelativePathForDllEntry`（Dll 元素"选择"按钮，写回走 Commit）、`PickRelativeFolder`（弹面板+算相对路径共享逻辑）、`SyncFoldoutCapacity`（折叠状态容量同步）；两个 Dll 列表与字符串字段同等遵循平台/渠道/开发模式批量部署 |
| [Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.CDN.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.CDN.cs) | `ConfigWindow` | CDN 面板包含“部署”“白名单部署”“Cloudflare 缓存清理”三个业务区；OSS 工具包缺失时显示安装引导并仅禁用前两项部署；白名单区直接编辑设备 ID 字符串数组、配置文件云端文件位置、三个 YooAsset 版本文件本地位置和版本文件云端目录，并通过独立按钮分别上传；所有字段沿用 `CDNEditorConfigsMask + CDNEditorConfigsOverrides` 维度快照、WorkingCopy 延迟保存与 `CreateCdnConfigSnapshot` 执行快照机制。 |
| [Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.YooAsset.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.YooAsset.cs) | `ConfigWindow` | YooAsset 配置面板：字段和维度开关统一只修改 WorkingCopy；`ReInjectYooAsset` 从 WorkingCopy 解析当前坐标并刷新编辑期预览，点击保存后才整体写入 ConfigMaster 资产；导出时再把当前维度模板单向写入目标 YooAssetSettings.asset。 |
| [Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.ResourceEncryption.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.ResourceEncryption.cs) | `ConfigWindow` | 资源加解密配置：统一三维头部、已有 PackageName 的密钥与当前编号、源码导出目录；编辑 WorkingCopy 并使用顶部全局保存，导出才生成客户端源码。 |
| [Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.Privacy.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.Privacy.cs) | `ConfigWindow` | 绘制 AES 与 iOS 隐私字段，并通过通用 `PrivacyPanelExtensions` 绘制已安装独立包的扩展区；不直接依赖内存防护类型。 |
| [Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.BindGuide.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.RightPanel.BindGuide.cs) | `ConfigWindow` | 绑定引导面板（m_Master 为 null 时显示）：`DrawBindGuide`、`BrowseAndBindConfigMaster`、`CreateAndBindConfigMaster`、`BindMaster`；绑定后重建 WorkingCopy，不直接将 SerializedObject 绑到真实资产 |
| [Editor/Windows/ConfigWindow/ConfigWindow.Dialogs.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.Dialogs.cs) | `ConfigWindow` | 弹框：`HandleCloseReminder`（关窗保存/导出单次提醒）、`ConfirmDiscardDirty`、维度切换确认、校验提示与缺失引用清理；清理 SDK / Kit 失效引用也只修改 WorkingCopy，等待统一保存。 |

---

## §3 继承关系

```
UnityEditor.EditorWindow
  └── ConfigWindow (internal sealed partial)
```

---

## §4 关键字段表

常量（Visitors.cs）：

| 字段 | 类型 | 值 | 说明 |
|------|------|-----|------|
| `c_MenuPath` | `const string` | `"Nova/Open Config"` | 菜单路径 |
| `c_WindowTitle` | `const string` | `"Nova · Config"` | 窗口标题 |
| `c_WindowMinWidth` | `const float` | `1000f` | 窗口最小宽度 |
| `c_WindowMinHeight` | `const float` | `650f` | 窗口最小高度 |
| `c_TopBarHeight` | `const float` | `60f` | 顶部工具栏高度 |
| `c_LeftTreeWidth` | `const float` | `260f` | 左侧树宽度 |
| `c_InstallCmdMac` | `const string` | `"curl -sSL https://dot.net/v1/dotnet-install.sh | bash -s -- --version " + c_MaxDotnetVersion`（展开后：`"...--version 10.0.203"`） | macOS 精确锁版本安装命令（dotnet-install.sh，推荐安装建议区间上限版本，拼接 `LubanChecker.c_MaxDotnetVersion`） |
| `c_InstallCmdWin` | `const string` | `"&([scriptblock]::Create((irm https://dot.net/v1/dotnet-install.ps1))) -Version " + c_MaxDotnetVersion`（展开后：`"...-Version 10.0.203"`） | Windows 精确锁版本安装命令（dotnet-install.ps1 官方脚本，推荐安装建议区间上限版本，拼接 `LubanChecker.c_MaxDotnetVersion`） |
| `c_InstallCmdLinux` | `const string` | `"curl -sSL https://dot.net/v1/dotnet-install.sh | bash -s -- --version " + c_MaxDotnetVersion`（展开后：`"...--version 10.0.203"`） | Linux 精确锁版本安装命令（dotnet-install.sh，推荐安装建议区间上限版本，拼接 `LubanChecker.c_MaxDotnetVersion`） |
| `c_DotnetDownloadUrl` | `const string` | `"https://dotnet.microsoft.com/download/dotnet/10.0"` | .NET 官方下载页（上限版本所属主版本 .NET 10） |

运行时状态字段（Visitors.cs）：

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `m_ScrollPosition` | `Vector2` | `default` | 右侧面板滚动位置 |
| `m_LeftScrollPos` | `Vector2` | `default` | 左侧树滚动位置 |
| `m_ExportTargetAsset` | `ConfigRuntimeSO` | `null` | （已废弃字段，原用于跨会话 EditorPrefs 恢复；现导出目标改由 `m_Master.ExportTarget` 持久化，此字段不再使用） |
| `m_GroupExpandedEnvironment` | `bool` | `true` | 左侧一级组"环境检测"折叠状态 |
| `m_GroupExpandedCommon` | `bool` | `true` | 左侧一级组"通用配置"折叠状态 |
| `m_IsDirty` | `bool` | `false` | 右侧配置面板是否有未保存改动；`DrawRightPanel` 的 `EditorGUI.ChangeCheck` 置 `true`；以下 2 处重置为 `false`：`OnClickSave`、`RebindMaster`；保存成功后会广播 `EditorUtil.Config.Events.ActiveConfigMasterSaved`；**切换导出目标（ObjectField 变更回调 / `OnClickSelectExportAsset`）不清零** |
| `m_HasSavedChangesPendingExport` | `bool` | `false` | 当前窗口会话中是否存在“已保存到 ConfigMaster、尚未成功导出到 ConfigRuntime”的修改；`[SerializeField]` 使打开窗口时的程序集重载不丢状态，保存成功置 `true`，导出成功置 `false`，用于关窗提醒 |
| `m_GroupExpandedSDK` | `bool` | `true` | 左侧一级组"SDK 配置"折叠状态 |
| `m_GroupExpandedKit` | `bool` | `true` | 左侧一级组"Kit 配置"折叠状态 |
| `m_LubanCheckResult` | `EnvironmentCheckResult` | `default` | Luban 环境检查结果缓存 |
| `m_Python3CheckResult` | `Python3CheckResult` | `default` | Python3 环境检查结果缓存 |
| `m_MainTitleStyle` | `GUIStyle` | `null` | 窗口顶部居中粗体大标题样式（懒初始化） |
| `m_TitleStyle` | `GUIStyle` | `null` | 大标题样式（懒初始化） |
| `m_SectionTitleStyle` | `GUIStyle` | `null` | 小节标题样式（懒初始化） |
| `m_StatusReadyStyle` | `GUIStyle` | `null` | 就绪状态标签样式（懒初始化） |
| `m_StatusErrorStyle` | `GUIStyle` | `null` | 失败状态标签样式（懒初始化） |
| `m_CodeStyle` | `GUIStyle` | `null` | 命令行代码样式（懒初始化） |
| `m_DescStyle` | `GUIStyle` | `null` | 普通说明文字样式（懒初始化） |
| `m_Master` | `ConfigMasterSO` | `null` | 当前选中的 ConfigMasterSO |
| `m_MasterSO` | `SerializedObject` | `null` | 与 `m_WorkingCopy` 绑定的 SerializedObject |
| `m_SelectedItem` | `LeftTreeItem` | `LeftTreeItem.LubanEnv` | 左树当前选中项 |
| `m_SelectedPluginType` | `Type` | `null` | 左树选中的 SDK Plugin 类型（SDKNode 时有效） |
| `m_PluginTypeCache` | `List<EditorUtil.Config.SDKPluginScanner.PluginConfigEntry>` | `new()` | 扫描到的 Plugin 类型缓存（含类型 + 显示名） |
| `m_KitTypeCache` | `List<EditorUtil.Config.KitConfigScanner.KitConfigEntry>` | `new()` | 扫描到的 Kit Config 类型缓存（含类型 + 显示名） |
| `m_HybridCLRAotMetadataDllsList` | `ReorderableList` | `null` | HybridCLR 面板：AOT 元数据 DLL 列表控件，懒初始化 |
| `m_HybridCLRGameDllsList` | `ReorderableList` | `null` | HybridCLR 面板：业务 DLL 列表控件，懒初始化 |
| `m_IsCdnDeploying` | `bool` | `false` | OSS 批量部署是否执行中；控制部署按钮禁用与重复点击保护 |
| `m_CleanCdnRemoteBeforeDeploy` | `bool` | `false` | 资源部署前是否清理本次上传计划中的精确文件；仅窗口会话状态，不写 Config |
| `m_IsCdnWhitelistDeploying` | `bool` | `false` | 白名单配置及版本文件部署是否执行中；控制白名单部署按钮禁用与重复点击保护 |
| `m_CleanCdnWhitelistRemoteBeforeDeploy` | `bool` | `false` | 白名单部署前是否清理本次上传计划中的精确文件；仅窗口会话状态，不写 Config |
| `m_IsCdnPurging` | `bool` | `false` | Cloudflare 缓存清理是否执行中；控制清缓存按钮禁用与重复点击保护 |
| `m_LastKnownChannel` | `ChannelType` | `default` | 上次 Channel 值，用于 Repaint 轮询对比 |
| `m_HasPendingCoordSwitch` | `bool` | `false` | 延迟切换 Channel / DevelopMode 标志；TryApply 置 true，ApplyPendingCoordSwitch 消费并置 false（PAT-22 升级）|
| `m_PendingChannel` | `ChannelType` | `default` | 待应用的目标渠道（延迟切坐标） |
| `m_PendingDevelopMode` | `DevelopMode` | `default` | 待应用的目标开发模式（延迟切坐标） |

`LeftTreeGroup` 嵌套枚举（Visitors.cs）— 左侧树一级组：

| 值 | 说明 |
|----|------|
| `Environment` | 环境检测组 |
| `Common` | 通用配置组 |
| `SDK` | SDK 配置组 |
| `Kit` | Kit 配置组 |

`LeftTreeItem` 嵌套枚举（Visitors.cs）— 左侧树二级节点：

| 值 | 说明 |
|----|------|
| `LubanEnv` | Luban 环境检测面板（环境检测组下） |
| `Python3Env` | Python3 环境检测面板（环境检测组下） |
| `HybridCLREnv` | HybridCLR 环境检测面板（环境检测组下） |
| `AppConfig` | 应用配置面板（通用配置组下） |
| `PrivacyConfig` | 隐私配置面板：AES 全局密钥、已安装包的通用扩展区、iOS 隐私清单、Info.plist 用途说明；区域有标题和分隔；非 iOS 时后两组标题、输入框、HelpBox 整体灰显；携带三维配置头部 |
| `NamespaceConfig` | 名字空间配置面板（通用配置组下） |
| `HybridCLRConfig` | HybridCLR 配置面板（通用配置组下）：业务入口 Procedure 相对名 + AOT 元数据 DLL 列表 + 业务 DLL 列表 |
| `YooAssetConfig` | YooAsset 配置面板（通用配置组下）：两条资产路径，以及只存 ConfigMaster、导出时单向写入 `YooAssetSettings.asset` 的 `YooFolderName` / `PackageFilePrefix` 模板 |
| `CDNEditorConfigs` | CDN 内容分发网络部署面板（通用配置组下）：OSS 批量上传与 Cloudflare 缓存清理 |
| `SDKNode` | SDK Plugin 节点面板 |
| `KitNode` | Kit 配置节点面板 |

---

## §5 完整公开 API

```csharp
// 菜单入口：打开窗口（[MenuItem("Nova/Open Config")]）
[MenuItem("Nova/Open Config")]
public static void Open();

// Pipeline 调用入口：打开窗口并展开 Luban 面板
public static void OpenLubanSection(EnvironmentCheckResult result);

// Play Guard 配置异常导航入口：切换来源资产、编辑平台、Channel/DevelopMode 并打开对应面板
public static void OpenAppConfigSection(ConfigMasterSO master, PlatformType platform,
    ChannelType channel, DevelopMode developMode);
public static void OpenPrivacyConfigSection(ConfigMasterSO master, PlatformType platform,
    ChannelType channel, DevelopMode developMode);
public static void OpenNamespaceConfigSection(ConfigMasterSO master, PlatformType platform,
    ChannelType channel, DevelopMode developMode);
public static void OpenSDKConfigSection(ConfigMasterSO master, PlatformType platform,
    ChannelType channel, DevelopMode developMode, Type configType);
public static void OpenKitConfigSection(ConfigMasterSO master, PlatformType platform,
    ChannelType channel, DevelopMode developMode, Type configType);
```

这些导航入口使用 `platform` 参数定位启动 Guard 报告的来源坐标，但不会改写 ConfigMaster 平台。即使请求平台与 Unity 当前 Active BuildTarget 不一致，窗口仍会打开正确配置份供编辑和保存；顶栏以红色错误文字提示不一致，并阻止 ConfigRuntime 导出与所选 YooAsset 配置生效。

---

## §8 初始化时序

```
OnEnable()
  ├─ EnsureEditingPlatform() → 首次优先 Active BuildTarget，未映射时回退 Android
  ├─ WorkspaceActive.ReconcileScene(activeScene.path) → 写入或恢复完整工作区
  ├─ EditorUtil.Config.WorkspaceActive.Get() → m_Master（读取绑定并可能修复 pathHint；找不到则 null）
  ├─ m_Master != null:
  │    ├─ Instantiate(m_Master) → m_WorkingCopy；new SerializedObject(m_WorkingCopy) → m_MasterSO
  │    ├─ 在 WorkingCopy 上迁入旧资源密钥/隐私默认、SyncEnumGrid 并检查维度；发生变化则标脏，不直接保存 Master
  │    ├─ RefreshPluginCache()   扫 ISDKPluginConfig 实现类型
  │    ├─ m_LastKnownChannel = m_Master.CurrentChannel
  │    └─ YooAssetInjector.Inject(m_Master)    注入 YooAssetConfiguration
  ├─ EditorSceneManager.sceneOpened += OnSceneOpenedRefresh
  ├─ QueueEnvironmentRefresh() → 与随后的 OnFocus 合并为一次环境检测
  └─ PromptMissingRefsIfAny()   检测并弹框处理 SDK / Kit 配置里的 null 占位；确认后只清理 WorkingCopy 并标记待保存

OnFocus()
  └─ QueueEnvironmentRefresh() → delayCall → RefreshEnvironmentChecks()
       ├─ 编译/资源更新时延后；退出/程序集重载/Play Mode 中不执行
       ├─ EditorUtil.Environment.RecheckAll() → 自动发现全部 EnvironmentCheckAttribute 入口并重检
       ├─ RunLubanCheck() / RunPython3Check() / RunHybridCLRCheck() → Check()，读取本轮结果供现有面板展示
       └─ Repaint()

OnDisable()
  ├─ 取消排队的 RefreshEnvironmentChecks
  ├─ 正常关窗：HandleCloseReminder() → 按未保存 / 已保存未导出状态提醒
  ├─ Editor 退出 / 程序集重载 / 资源刷新：跳过交互与写入
  ├─ DestroyWorkingCopy()
  └─ EditorSceneManager.sceneOpened -= OnSceneOpenedRefresh

OnSceneOpenedRefresh(scene, mode)   仅响应 Single 加载模式
  ├─ WorkspaceActive.ReconcileScene(scene.path) → Sample 写入 / 业务恢复
  ├─ WorkspaceActive.Get() → fresh
  ├─ fresh == m_Master → return（无变化）
  └─ fresh != m_Master → 收敛旧 WorkingCopy 脏状态；重建新 WorkingCopy；Repaint

OpenLubanSection(result)
  ├─ GetConfigWindow() → 打开非模态浮窗，或聚焦已有配置窗口
  └─ window.m_LubanCheckResult = result
```

---

## §9 关键算法

### 布局流

```
OnGUI()
  └─ EnsureStyles()（懒初始化 GUIStyle）
     └─ DisabledScope(isPlayingOrWillChangePlaymode)
           └─ DrawBody()
                ├─ DrawMainTitle()   居中粗体大标题行
                ├─ DrawTopBar()      顶部工具栏（SO 选择 + 编辑 Platform + Channel/DevelopMode + 导出门禁）
                ├─ HorizontalScope:
                │    ├─ DrawLeftTree()   左树（三组：环境检测 / 通用配置 / SDK）
                │    └─ DrawRightPanel() 右面板（分发到具体 Panel）
                ├─ ApplyPendingCoordSwitch()   延迟切换 Platform / Channel / DevelopMode：消费 TryApply 记录的 pending，让数字字段在旧坐标格子下完成失焦提交后再换坐标（PAT-22 升级）
                └─ PollChannelChangeForRepaint()
```

### 顶栏布局（DrawTopBar）

```
第一行（SO 选择 + 保存，"helpBox" 容器）：
  Label("编辑器存档文件：", 100f) + ObjectField<ConfigMasterSO>
  + Button("创建", 64f) + Button("选择", 64f)
  + DisabledScope(!m_IsDirty) → SuccessButton("保存", 64f)   ← m_IsDirty=false 时禁用
  + Button("打开文件夹", 90f)

第二行（仅 m_Master != null 时，labelWidth=80f）：
  Label("平台类型：", 64f) + IntPopup(非 None PlatformType，120f，窗口本地编辑坐标) + Space(24f)
  Label("渠道类型：", 64f) + IntPopup(非 None ChannelType 声明名，120f) + Space(24f)
  Label("开发模式：", 64f) + EnumPopup<DevelopMode>(120f)
  FlexibleSpace →
  Label("导出文件：", 60f) + ObjectField<ConfigRuntimeSO>(200f，绑定 m_Master.ExportTarget) + Button("选择", 64f)
  DisabledScope(编辑平台 != Active BuildTarget 平台) → SuccessButton("导出", 64f)
  DisabledScope(m_Master.ExportTarget==null) → Button("打开文件夹", 90f)
```

平台下拉用于选择当前编辑的矩阵份，状态只保存在 ConfigWindow，不写入 ConfigMasterSO。首次打开优先选中 Active BuildTarget 映射的平台；未映射时回退 Android。编辑平台与 Active BuildTarget 不一致时，顶栏显示红色错误文字，配置仍可编辑和保存，但导出按钮禁用、`OnClickExport` 再次防御性阻断，YooAsset 面板也不注入所选平台配置；重新对齐后自动恢复。CDN 部署与清理使用明确的编辑平台解析配置和路径，不受该门禁限制。

`PlatformType.None` 与 `ChannelType.None` 都是内部哨兵，不在下拉框显示，也不能作为 Config 编辑、保存或导出坐标。旧资产绑定窗口时会删除 Platform None 行；Channel None 行在同平台没有 Official 行时迁移为 Official，否则删除，并将当前渠道 None 归一为 Official。
渠道下拉直接显示 `ChannelType` 的声明名，不执行 Unity 的驼峰拆词，因此显示为 `WeChat`、`TikTok`。


### 保存流（CommitWorkingCopyToAsset）

```
CommitWorkingCopyToAsset()
  ├─ ApplyModifiedProperties()（提交当前帧字段）
  ├─ DimensionProjector.NormalizeForSave(m_WorkingCopy, m_MasterSO, 当前编辑坐标)
  │    ├─ 自动清理失效坐标和模式，补齐物理矩阵
  │    ├─ 按当前掩码整理矩阵、顶层 Override 和资源加密编号
  │    └─ 维度及密钥校验；异常则原子恢复草稿，不写资产
  ├─ EditorUtility.CopySerialized(m_WorkingCopy, m_Master)
  ├─ 还原资产文件名，避免 CopySerialized 带入 (Clone) 后缀
  ├─ EditorUtility.SetDirty(m_Master)
  ├─ AssetDatabase.SaveAssets()
  ├─ m_IsDirty = false
  ├─ m_HasSavedChangesPendingExport = true
  ├─ DestroyWorkingCopy() → RebuildWorkingCopy()（关窗保存时跳过）
  └─ EditorUtil.Config.Events.NotifyActiveConfigMasterSaved(m_Master)
```

保存自动按当前勾选的维度整理配置，无需确认整理：未勾选轴采用顶部当前编辑坐标对应的内容，已勾选轴逐逻辑组保留。矩阵配置仍保留有效物理格，但同组值统一；顶层全局配置保留当前页面的顶层值并删除旧 Overrides；部分维度的 Overrides 优先保留规范记录，再选择当前被合并轴对应的旧分支并裁剪坐标。失效坐标、模式和非当前旧分支自动清除。

例如只勾选 `DevelopMode` 时，保存会分别保留顶部当前平台、渠道的 Debug 和 Release，推广到所有平台、渠道；取消全部分别配置后，保存只保留当前全局内容。SDK / Kit 包括暂未启用但仍存储的配置；当前来源缺失的稀疏组仅在同组已有内容一致时补齐，不凭空生成默认配置。资源加解密配置只整理当前加密编号的维度记录，全部旧解密密钥保留。

普通保存与关窗保存复用同一自动整理入口；保存只写 ConfigMaster，导出才生成运行配置和客户端密钥源码。真实重复坐标或无法区分的有效重复记录等结构损坏仍会停止保存，并恢复整理前的草稿；错误详情写入 Console，失败提示延迟到 GUI 绘制结束后显示。Exporter 保持只读校验，不隐式修正或保存 Master，因此外部绕过正式保存的坏数据仍无法导出。

保存事件在 WorkingCopy 写回真实资产并落盘后触发。SDKComponent Inspector 依赖该事件刷新当前 active `EnabledSDKs` 对应的 Plugin 可见列表。

### 导出附加动作

`OnClickExport()` 在 `EditorUtil.Config.Exporter.Export(...)` 成功后，还会调用：

- `EditorUtil.Config.SceneDevelopModeWriter.WriteActiveScene(m_Master.CurrentDevelopMode, m_Master.CurrentChannel)`

作用是把当前激活场景中的 `Nova + 所有 FrameworkComponent` 的 `m_DevelopMode` 序列化快照更新为这次导出选中的 `DevelopMode`，同时把 `CurrentChannel` 写入 `AssetComponent` 与 `AppComponent` 的启动期渠道快照，并将场景首个 AssetComponent 的默认资源包名同步给 App（默认包名为空时回退其包列表首项）。这些快照在 `Config.LoadAsync()` 之前可读，渠道与同次导出的 `ConfigRuntimeSO.Channel` 同源。Writer 只标记场景脏态，不保存场景；构建前仍须显式保存并检查本次启用场景。

### 右面板分发（DrawRightPanel）

```
DrawRightPanel()
  DrawVerticalSeparator()（1px 竖分割线）
  VerticalScope(EditorStyles.helpBox):
    m_Master == null → DrawBindGuide() → return（引导卡片，跳过 ChangeCheck）
    EditorGUI.BeginChangeCheck()
    switch (m_SelectedItem):
      LubanEnv        → DrawLubanSection()
      Python3Env      → DrawPython3Section()
      HybridCLREnv    → DrawHybridCLREnvSection()
      AppConfig        → DrawAppConfigsPanel()        ← m_MasterSO != null 时有效
      StartupAppConfig → DrawStartupAppConfigPanel() ← m_MasterSO != null 时有效
      NamespaceConfig → DrawNamespacePanel()    ← m_MasterSO != null 时有效
      HybridCLRConfig → DrawHybridCLRPanel()    ← m_MasterSO != null 时有效
      CDNEditorConfigs   → DrawCdnDeploymentPanel() ← m_MasterSO != null 时有效
      YooAssetConfig  → DrawRightPanelYooAsset() ← m_Master != null 时有效
      SDKNode         → DrawSDKPanel()           ← m_SelectedPluginType != null 时有效
      KitNode         → DrawKitPanel()           ← m_SelectedPluginType != null 时有效
      default         → HelpBox("请在左侧选择一项开始编辑。")
    EndChangeCheck() → true → m_IsDirty = true
```

SDK Config 可以由其 Editor 程序集通过 `SDKPluginConfigPanelActionAttribute` 声明快捷动作。窗口会在该 Config 的序列化字段上方显示按钮，并把点击转发到声明的 Unity 菜单路径；未安装或菜单不可用时只记录警告，不影响配置字段继续编辑。该入口不写入 ConfigMasterSO，也不参与 ConfigRuntimeSO 导出。

SDK 配置字段通常按序列化顺序展示；同一配置中的引力引擎字段（`m_EnableGravityEngine` 和 `m_Gravity*`）统一排在其他字段之后。此排序只影响面板绘制，不改变字段绑定、WorkingCopy 保存或导出数据。

### CDN 内容分发网络部署

- 维度化存储（ADR-055）：`ConfigMasterSO.CDNEditorConfigsMask` 为面板维度掩码，`ConfigMasterSO.CDNEditorConfigsOverrides` 为按坐标覆盖列表（两者均 `#if UNITY_EDITOR` 内，仅 Editor 期消费）；`CDNEditorConfigsOverride` 携带坐标三字段（Platform / Channel / DevelopMode，未勾选轴写 None 哨兵或维持默认值）+ 整套 `CDNEditorConfigs` 快照，切坐标即整套切换。这里的当前 Platform 来自 ConfigWindow 编辑平台，可独立于 Unity Active BuildTarget。
- 显示与写入：整套配置快照经 `DimensionalResolver.ResolveCDNEditorConfigs` 按当前坐标解析（IsGlobal 直接顶层；非全局按 mask 勾选轴匹配首个 CDNEditorConfigsOverrides 条目，命中后整份快照独立生效且空字符串/空列表有效；无命中回落顶层；恒返回深拷贝，禁共享引用）；编辑经 `CommitCdnField` 或白名单数组专用提交入口双分支写入；点击保存后随 WorkingCopy 落入 ConfigMasterSO 资产；整套字段仅在 Editor 编译，不参与 ConfigRuntimeSO 导出。
- 维度语义：CDN 与 YooAsset、矩阵类面板统一走 WorkingCopy 延迟落盘；IsGlobal 时全局一份。勾选或取消任一轴都由 DimensionProjector 对全部旧逻辑组原子投影，普通字段写入当前逻辑组对应的规范 Override。常规部署、白名单部署与清缓存均经 `CreateCdnConfigSnapshot` 取当前坐标生效份快照执行。
- OSS 配置包含 `Endpoint`、`AccessKeyID`、`AccessKeySecret` 和 `PresetOSSPath`。Region 从标准地域 Endpoint 推导，`PresetOSSPath` 必须使用 `oss://bucket-name/fixed/prefix` 格式。OSS 是 `com.solotopia.alibabacloud.oss` 提供的可选 Editor 工具：缺包时面板给出安装引导并只禁用资源部署、白名单部署，Cloudflare 缓存清理保持可用。
- “资源部署”区顶部以“版本检查-模板文件位置”只读展示 [AppDownloadRulesTemplate.json](../../../Templates/AppDownloadRulesTemplate.json) 的工程相对位置并提供“打开文件夹”，随后提供“版本检查-本地文件位置”与“版本检查-云端文件位置”：本地位置保存项目根相对文件路径，支持选择、打开所在文件夹；实时校验文件非空、位于 Unity 项目根内、实际存在、不经过 symlink/junction 且扩展名为 `.json`，不合规时输入框标红并在下方显示包含实际路径的错误提示。“新建”会让用户选择项目内目录，将模板覆盖复制为固定文件名 `AppDownloadRules.json`，并把创建结果的工程相对路径回写到当前维度。云端位置以只读 `PresetOSSPath` 为前缀，只编辑文件后缀。紧随两项之后的 HelpBox 说明它们用于应用启动时拉取的大版本更新规则文件，与热更新版本检测无关，并列出四类占位符。两项参与 CDN 维度化保存；两项都非空时，“批量部署到 CDN”会把该单文件与热更资源目录合并上传。
- “热更资源-本地目录位置”保存为 Unity 项目根相对路径。其“自动关联最新版本”开关独占上一行，文字使用与下方字段一致的标签列宽，勾选框对齐下方输入框的值列起点；开关下方 HelpBox 说明完整版本识别、`.version` 写入时间排序以及 ConfigMaster 当前维度取值规则。开关随 CDN 当前维度保存且默认开启。当前维度的 Platform 取 ConfigWindow 编辑平台；输入框只读显示自动解析结果，“选择”仍可选择包根或任一版本目录；文件命名所需 `PackageFilePrefix` 通常从当前 ConfigMaster 当前维度解析，包含 `{Time}` 时则读取构建导出后 `YooAssetSettings.asset` 中已固化的实际前缀。系统仅接受 `.version` 内容与目录名一致，对应 `.bytes`、`.hash`、`.report` 齐全，并且 report 引用的全部 bundle 文件均存在的完整版本目录，按 `.version` 文件 `LastWriteTimeUtc` 选最新。部署时只上传 `.version`、匹配版本的 `.hash/.bytes` 与 report 中 `BundleInfos` 引用的资源文件，不上传 manifest JSON、`.report`、`buildlogtep.json`、`link.xml` 或其他未引用的构建辅助文件；Bundle 文件扩展名不作假设。YooAsset 不定义 `PackageVersion` 大小关系，因此不按日期或 SemVer 解析目录名；多个候选时间完全相同时明确报歧义。找不到有效版本时输入框标红并提示检查当前目录，部署按钮也会阻止执行。关闭开关后恢复手工编辑，并实时校验目录非空、位于 Unity 项目根内、实际存在且不包含 symlink/junction；不合规时输入框标红并在下方显示包含实际路径的错误提示。`LocalDirectory` 支持 `{Platform}` / `{Channel}` / `{Package}` / `{Version}`，配置中保留模板原文。
- “热更资源-云端目录位置”中的固定前缀只读显示，可编辑输入框只负责 `RemotePathSuffix`；后缀支持同样四项占位符，部署构建 Object Key 前解析。紧随两项之后的 HelpBox 说明热更资源部署作用及占位符。`{Platform}` = ConfigWindow 当前编辑平台，`{Channel}` = `ConfigMasterSO.CurrentChannel`，`{Package}` = [Nova.prefab](../../../Prefabs/Nova.prefab) 上 AssetComponent 的默认资源包名（空时回退包列表首项），`{Version}` = `Application.version`。目标 Object Key 为“固定前缀 + 已解析后缀 + 本地相对文件路径”。部署只上传计划内文件；同 Key 由 OSS 覆盖，其他云端对象保持不变，不在上传前执行删除。
- “白名单部署”位于资源部署与 Cloudflare 缓存清理之间。设备 ID 以可增删字符串数组编辑，部署时去空、Trim、按首次出现顺序去重并生成 JSON 根数组 `VersionsCheckWhiteList.json`。三个版本文件上方有独立的“自动关联最新版本”开关，文字使用与下方字段一致的标签列宽，勾选框对齐下方输入框的值列起点；开关下方 HelpBox 说明 `.bytes` 锚点、三文件自动刷新以及 ConfigMaster 当前维度取值规则。开关随 CDN 当前维度保存；其 Platform 维度取 ConfigWindow 编辑平台。开启时以已配置 `.bytes` 路径的父目录为锚点寻找最新完整版本，根据当前 ConfigMaster 当前维度 YooAsset 配置中的 `PackageFilePrefix`、默认包名和资源版本自动生成匹配的 `.bytes/.hash/.version` 路径，不读取 `YooAssetSettings.asset` 的实际值。三项只读展示且部署前重新解析；`.bytes` 的“选择”仍可改变锚点，`.hash/.version` 的“选择”禁用。关闭后恢复三项手工编辑与选择，并分别实时校验文件非空、位于 Unity 项目根内、实际存在、不经过 symlink/junction 且扩展名匹配；每项独立标红并在其下方显示包含实际路径的错误提示。配置文件使用完整的“`PresetOSSPath + 配置文件云端文件位置`”，三个版本文件上传到“`PresetOSSPath + 版本文件云端目录位置`”，各路径均支持四类占位符。配置文件位置为空、不是 `.json` 文件、使用绝对 URL、父级路径或含查询/片段时仅跳过配置文件，不回退到版本文件目录；三个版本文件仍按版本目录独立部署。该按钮使用独立上传计划，不会改变资源部署的文件集合，同样只上传并按 Key 覆盖。
- Cloudflare 页面配置 `ZoneID`、Bearer `API Token` 与缓存 URL 列表；字段下方、执行按钮上方的 HelpBox 说明清除缓存的用途、分隔与去重规则、每批最多 100 条的顺序发送和 Token 权限。请求地址内部固定构造为 `https://api.cloudflare.com/client/v4/zones/{ZONE_ID}/purge_cache`。输入框提示多个路径使用英文逗号分隔，解析同时兼容英文逗号、英文分号和换行，按首次出现顺序去重，并按每 100 条顺序发送。API Token 需要 `Zone -> Cache Purge` 权限。
- 三个按钮分别触发资源部署、白名单部署和缓存清理，首个失败即停止。本地文件或目录不存在、越界或为空时，对话框和日志会明确显示解析后的错误路径。资源与白名单部署均不清理云端对象；上传失败时停止后续文件。Secret/Token 在界面中遮罩，错误信息进入日志或对话框前脱敏，但配置资产中的序列化值仍是明文。

### HybridCLR 面板布局（DrawHybridCLRPanel）

```
DrawHybridCLRPanel()
  DrawHybridCLREntranceSection()
    标题：Label("业务入口 Procedure（相对名）", m_SectionTitleStyle)
    说明文本：不含 namespace 的类名，如 "ProcedurePreload"
    TextField（labelWidth=100f）← 绑定 master.GameEntranceProcedureName

  DrawHybridCLRAotMetadataSection()
    标题：Label("AOT 元数据 DLL 列表", m_SectionTitleStyle)
    aotProp = ResolveHybridCLRDllListProp(curCoord, "AotMetadataDlls")  // IsGlobal 回落顶层；mask 非全局时进入坐标即建份（含顶层快照），返回 Override 内嵌列表 prop
    EnsureHybridCLRAotMetadataDllsList(workingSrc, curCoord, aotProp) → 路径变化时重建 list
    m_HybridCLRAotMetadataDllsList.DoLayoutList()
      每条目：DrawHybridCLRDllEntryElementCore（三行：源位置 / 目标位置 / Asset 地址，labelWidth=80f，elementHeight=singleLineHeight*3+10f；显示读 listProp 元素，写入经 CommitHybridCLRDllEntryField 懒创建落 Override 份）

  DrawHybridCLRGameDllSection()
    标题：Label("业务 DLL 列表", m_SectionTitleStyle)
    startupProp = ResolveHybridCLRDllListProp(curCoord, "StartupGameDlls")
    runningProp = ResolveHybridCLRDllListProp(curCoord, "RunningGameDlls")
    EnsureHybridCLRGameDllsList(workingSrc, curCoord, gameProp) → 路径变化时重建 list
    m_HybridCLRGameDllsList.DoLayoutList()
      每条目：DrawHybridCLRDllEntryElementCore（三行：源位置 / 目标位置 / Asset 地址，布局同上；写入同上经 Commit 落 Override 份）
```

### Luban 面板布局（DrawLubanSection）

```
标题行：Label("Luban 环境检测", m_SectionTitleStyle)
Space(8f)
DrawLubanStatusAndButtons():
  状态行：Space(8f) + [dotnet 图标+状态文本] + "|" 分隔 + [Luban.dll 图标+状态文本]
  按钮行（右对齐）：FlexibleSpace + Button("重新检测", 80f) + Space(2f) + Button("打开官网", 80f)
DrawLubanWindowsExportWarning():
  触发条件：Application.platform == WindowsEditor
  在状态区与安装指南之间插入 HelpBox
  文案说明：Win11 可能在 Luban 导出时提示“应用程序控制策略已阻止此文件”，根因是操作系统智能应用控制限制，并给出关闭路径：
    设置 -> 隐私和安全性 -> Windows安全中心 -> 应用和浏览器控制 -> 智能应用控制设置 -> 关闭
DrawLubanInstallGuide():
  触发条件：DotnetIssue == DotnetNotFound 或 DotnetVersionTooLow 或 DotnetVersionTooHigh（三种情况均显示）
  版本区间说明：建议区间为 [8.0.127, 10.0.203] 闭区间；过低/过高时面板继续提示异常，但导表仅输出 Warning 并继续执行
  分平台精确锁版本安装命令（对应常量 c_InstallCmdMac / c_InstallCmdWin / c_InstallCmdLinux，均拼接 LubanChecker.c_MaxDotnetVersion，当前上限 10.0.203）：
    macOS:   curl -sSL https://dot.net/v1/dotnet-install.sh | bash -s -- --version 10.0.203
    Linux:   curl -sSL https://dot.net/v1/dotnet-install.sh | bash -s -- --version 10.0.203
    Windows: &([scriptblock]::Create((irm https://dot.net/v1/dotnet-install.ps1))) -Version 10.0.203
  含安装命令代码块（明确的平台执行环境标题 + 真实命令 + 复制按钮）；Windows 标题为“Windows PowerShell 安装命令”，不再显示 winget
```

### Python3 面板布局（DrawPython3Section）

```
标题行：Label("Python3 环境检测", m_SectionTitleStyle)
Space(8f)
DrawPython3StatusAndButtons():
  状态行：Space(8f) + [图标(✓/✗)] + Label("Python3", 72f) + Label(ResolvePython3StatusText(), 200f)
          注意：状态文本仅包含就绪状态和版本号，不展示 Python3 可执行路径
  按钮行（独立行，右对齐）：FlexibleSpace + Button("重新检测", 80f)
  Space(2f)
```

### 导出流（OnClickExport / TryExport）

```
OnClickExport()
  1. 编辑平台必须与 ActivePlatform.Current 一致，否则显示错误并 return
  2. Validator.Validate(master, m_EditingPlatform, master.CurrentChannel, master.CurrentDevelopMode)
  3. HasAnyError(issues) → ShowValidationDialog → return（阻断）
  4. 仅有 Warning → ConfirmValidationWarnings（继续导出 / 取消）
  5. master.ExportTarget == null → SaveFilePanelInProject 选择新导出位置
  6. 否则 assetPath = AssetDatabase.GetAssetPath(master.ExportTarget)
  7. Exporter.Export(master, m_EditingPlatform, master.CurrentChannel, master.CurrentDevelopMode, assetPath)
  8. master.ExportTarget 原为空时用新建导出结果写回 Master 与 WorkingCopy
  9. SceneDevelopModeWriter.WriteActiveScene(...) 回写场景启动快照
  10. m_HasSavedChangesPendingExport = false
  11. 顶栏手动导出时 DisplayDialog("导出成功")；关窗联动导出不重复弹成功提示
```

### 关窗提醒流

- 有未保存修改：只弹一次，提供“取消”“仅保存”和“保存并导出”。选择“取消”不保存、不导出，下一帧恢复配置页并保留未保存草稿；选择“仅保存”后直接结束，不再出现第二次导出询问。
- 已手动保存、但本次修改尚未成功导出：询问“导出 / 暂不导出”。
- 关窗联动导出校验失败、导出失败或取消选择导出文件：下一帧恢复原 Master、编辑坐标和面板，并继续保留待导出状态。
- 已成功导出或本次没有修改：直接关闭。

> **注意**：导出目标不再通过 `EditorPrefs` GUID 存储，改由 `ConfigMasterSO.ExportTarget`（`[SerializeField]`）直接持久化到 SO 资产中；`RestoreExportTargetFromPrefs` / `SaveExportTargetToPrefs` / `OnDisable` 中的 GUID 持久化链路已删除。

---

## §10 常见误区

| 误区 | 正确理解 |
|------|---------|
| Play Mode 下编辑 | 窗口整体 DisabledScope，顶部 HelpBox 提示"请退出 Play Mode 后编辑" |
| 直接切换 Master 丢失改动 | `RebindMaster` 调 `ConfirmDiscardDirty` 弹三选一对话框（保存/取消/丢弃） |
| 导出前未填应用后台参数 | AppID / AppAesKey / AppAesIV 缺配或格式错误只给出 Warning，不阻断本地导出；AppConfigs 结构为 null、本地 Privacy 等基础错误仍以 Error 阻断，后台与实际请求另行验收 |
| 导出目标 SO 重启后丢失 | 导出目标改由 `ConfigMasterSO.ExportTarget`（`[SerializeField]`）持久化，SO 保存后跨会话自动恢复；无需 EditorPrefs |
| `m_SelectedItem` 默认值 | 默认为 `LeftTreeItem.LubanEnv`，不是 `Environment` |
| "保存"按钮灰色点不了 | `m_IsDirty == false` 时 DisabledScope 禁用按钮；在右侧面板编辑任意字段后 ChangeCheck 自动置 `true` |
| 切换导出目标后需要保存 | ObjectField 回调和选择文件都写 WorkingCopy 并置 `m_IsDirty=true`，统一保存后才持久化到 Master；不能把未保存选择当作下一次导出的真实目标。 |
| 编辑其他平台必须切换 Unity BuildTarget | 不需要。顶栏可直接切换编辑平台并保存；只有导出和 YooAsset 生效要求编辑平台与 Active BuildTarget 一致。 |
| 改完字段直接关窗口 | 关闭时会一次性询问“取消 / 仅保存 / 保存并导出”；取消不保存、不导出，选择“仅保存”不会再追问导出 |
| 手动保存后忘记导出 | 当前窗口会话记录“已保存但未导出”状态，关闭时询问是否导出；成功导出后不再提示 |

---

## §11 使用示例

```csharp
// 菜单打开（普通情况）
// Nova → Open Config

// Pipeline 中 Luban 环境检测失败时自动弹出并展开 Luban 面板
EditorUtil.Environment.LubanChecker.EnvironmentCheckResult envResult =
    EditorUtil.Environment.LubanChecker.Check();
if (!envResult.IsReady)
{
    ConfigWindow.OpenLubanSection(envResult);
    return false;
}
```

---

## §12 注意事项

| 场景 | 说明 |
|------|------|
| 扩展新 Section | 在 `LeftTreeItem` 枚举增值，`DrawLeftTree` 增菜单项，`DrawRightPanel` 增 case，新建 `ConfigWindow.RightPanel.Xxx.cs` |
| GUIStyle 懒初始化 | 所有样式在 [ConfigWindow.Methods.cs](../../../Scripts/Editor/Windows/ConfigWindow/ConfigWindow.Methods.cs) 的 `EnsureStyles` 中延迟初始化，避免序列化阶段访问 `EditorStyles`；每个样式独立 null 判断，防止域重载后 native 层失效 |
| `internal` 可见性 | 窗口不对外部包公开，仅供框架内部 Pipeline/菜单调用 |
| `DrawAppConfigsPanel` 无 Foldout | AppConfigs 子字段直接遍历展开绘制，不包裹外层"公共参数"折叠容器 |
| `DrawNamespacePanel` 标题标签 | `DrawPanelTitleWithMask` 传入标题为"命名空间配置" |

---

## §13 关联文档

- [ConfigMasterSO.md](../Config/ConfigMasterSO.md)
- [ConfigRuntimeSO.md](../../Runtime/Modules/Config/ConfigRuntimeSO.md)
- [EditorUtil.Asset.Operator.md](../EditorUtil/EditorUtil.Asset/EditorUtil.Asset.Operator.md)
- [EditorUtil.Config.StructureGuard.md](../EditorUtil/EditorUtil.Config/EditorUtil.Config.StructureGuard.md)
- [EditorUtil.Config.SDKPluginScanner.md](../EditorUtil/EditorUtil.Config/EditorUtil.Config.SDKPluginScanner.md)
- [EditorUtil.Config.KitConfigScanner.md](../EditorUtil/EditorUtil.Config/EditorUtil.Config.KitConfigScanner.md)
- [EditorUtil.Config.Validator.md](../EditorUtil/EditorUtil.Config/EditorUtil.Config.Validator.md)
- [EditorUtil.Config.Exporter.md](../EditorUtil/EditorUtil.Config/EditorUtil.Config.Exporter.md)
- [EditorUtil.Config.WorkspaceActive.md](../EditorUtil/EditorUtil.Config/EditorUtil.Config.WorkspaceActive.md)（OnEnable / OnSceneOpenedRefresh 读取激活 Master）
- [EditorUtil.Config.YooAssetInjector.md](../EditorUtil/EditorUtil.Config/EditorUtil.Config.YooAssetInjector.md)（OnEnable / OnSceneOpenedRefresh / DrawRightPanelYooAsset 注入调用）
- [EditorUtil.Config.DimensionProjector.md](../EditorUtil/EditorUtil.Config/EditorUtil.Config.DimensionProjector.md)（`DrawDimensionMaskRow` 在用户确认后触发全矩阵原子投影；普通字段变化时按未勾选轴广播同一逻辑组）
- [EditorUtil.Config.DimensionalResolver.md](../EditorUtil/EditorUtil.Config/EditorUtil.Config.DimensionalResolver.md)（`DrawYooAssetTitleWithMask` / `ReInjectYooAsset` 取数；CDN 面板经 `ResolveCDNEditorConfigs` 取当前坐标生效份）
- [EditorUtil.Environment.LubanChecker.md](../EditorUtil/EditorUtil.Environment/EditorUtil.Environment.LubanChecker.md)
- [EditorUtil.Environment.Python3.md](../EditorUtil/EditorUtil.Environment/EditorUtil.Environment.Python3.md)

## 资源加解密配置

通用配置下的“资源加解密配置”位于“YooAsset 配置”正下方、“CDN 内容分发网络部署”上方，使用统一的 12 号浅蓝加粗标题与三维开关。页面分为客户端密钥源码、资源包选择、现有密钥；标题行右侧提供紧凑的新增密钥与显示密钥按钮，新增条目保持黄色至全局保存。只管理 YooAsset 已有 PackageName 的密钥，不创建或删除 Package。

密钥、当前编号及维度掩码保存在 `ConfigMaster.ResourceEncryption`。本页编辑 `m_WorkingCopy`，数据变更同步 `SerializedObject` 并置 `m_IsDirty`；选择资源包、显示密钥等界面操作不标脏。统一使用顶部“保存”，没有本页保存、重新读取或专属未保存弹窗。旧 `ProjectSettings/NovaResourceKeys.json` 首次迁入工作副本，正式保存并核对一致后删除。密钥不导出到 ConfigRuntimeSO。

客户端密钥源码导出目录支持文本输入和右侧选择按钮，保存为 Assets 相对路径。顶部保存只写入 ConfigMaster；顶部导出时生成 `ResourceKeys.Generated.cs` 与 `link.xml`，命名空间解析 Config 的有效 Namespace，不创建 asmdef。实际归属程序集须参与客户端编译、引用 NovaFramework.Runtime，且不能属于或依赖 HybridCLR 热更程序集。建议使用独立 `ResourceKeys` 子目录；目录改变时只移除本工具跟踪的旧产物，保留手写文件与全部密钥。ConfigMaster、生成文件及相关 meta 共同纳入项目私有仓库。同一项目只允许一份实际生成的提供器，空密钥配置可预存不同路径；多个 Master 的密钥不会自动合并。Demo 的目标路径统一为各自 `Scripts/Runtime/ResourceKeys/ResourceKeys.Generated.cs`。

三维开关只区分各环境的当前加密编号，所有保留密钥共用。加维复制各旧逻辑组，减维按顶部当前轴合并剩余各组，不删除密钥；维度和编号经 DimensionProjector 入口修改。保存时自动清理失效 `ActiveKeyOverrides`，无需整理确认；全局时只保留共用的当前编号与全部密钥。编辑坐标取顶栏，构建取实际目标平台及激活 Config 已保存渠道、模式；Pipify export.config 参数不改写该坐标。官方清单接口不提供平台，按平台分维并启用 Nova 清单加密时须使用 Nova/Pipify，否则阻断。

布局沿用 CDN 面板：内容两侧 16 像素，标签列 150 像素；大区域使用 12 像素留白及公共分隔线。卡片四周 8 像素，内部标签列 142 像素、行距 2 像素，按钮统一 singleLineHeight。“新增密钥”位于“现有密钥”标题行右侧，旁边是紧凑的“显示密钥”；新增条目暂时黄色高亮，输入方式使用“手动输入”措辞。HelpBox 只说明操作和使用约束，不暴露内部环境变量或重复当前坐标。方案在 YooAsset/Pipify 中选择，详见 [资源加解密](../../Runtime/Modules/Asset/ResourceEncryption.md)。

## 草稿、帧末提交与跨窗口边界

窗口的 SerializedObject 绑定独立 WorkingCopy。保存请求在右面板结束后先执行，再应用待切坐标；保存 false 不自动阻止坐标切换，平台只改窗口编辑态，渠道/模式以后保存才落 Master。关闭/重载/退出状态各有不同提醒链；保存失败返回时副本保留不等于整个切场景链保留，已切到新场景后仍可能销毁旧草稿，关窗依赖快照重开成功。创建资产发生在部分绑定确认之前，取消切换或 Globals 失败可留下已创建资产。

共享保存先归一和资源校验，Copy 开始后的异常不能说“没有保存”，无真实资产回滚。窗口兼容选项全局 SaveAssets，可顺带保存其他 dirty 资产；Action 默认仅目标。保存通知只刷新干净匹配窗口，监听异常只告警；保存后展示重建失败也不撤销已保存事实。导出完成再写当前活动场景的模式/渠道/默认包并标脏，不自动保存场景，Writer 的异常在 Exporter catch 之外。

导航 OpenConfigSection 在 RebindMaster 取消/失败后仍可能向旧窗口副本写导航坐标；普通路径选择主要是词法工程相对判断，不核符号链接或准确资产类型。SDK/Kit 开启会补所有格实例，关闭保留数据，不安装包；SDK 菜单快捷动作直接执行菜单，不能当自动获准的 Agent 入口。灰显只限交互，初始化、自动 Ensure、帧末提交仍会运行。

CDN 按点击时当前草稿解析独立快照，三个 busy 各自独立，可同时抢全局进度条；没有取消、窗口存活保护、远端回滚或正式 Receipt。创建下载规则先写文件再提交草稿，后续失败不撤销文件。YooAsset 页面可在绘制中注入，Settings 缓存先更新再 Inject，失败后同状态可能不重试；新 Override 的默认字段边界见 DimensionProjector。HybridCLR link 的文字走当前 Override，目录选择当前却传顶层字段，选到的是目录仍须填文件名；面板不复制或编译 DLL。

资源密钥页面只编辑草稿；显示/选择不应标脏，手动新密钥输入仍明文。部分延迟删除保留旧 package/key 引用，未冻结切 Master 身份；源码目录选择只核窗口/副本存在，排队后换 Master 可能作用新副本。新密钥字节临时清零不等于字符串擦除。环境 Recheck 同步，状态/安装命令复制不证明导表、HybridCLR 生成或系统安装成功。
