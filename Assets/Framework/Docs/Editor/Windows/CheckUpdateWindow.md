# CheckUpdateWindow

勾选「今日不再提示这些版本」并关闭窗口后，列表里的版本当天不会再次自动弹出。第二天如果这些包仍有可用更新，Unity 会在可以显示窗口时再次提醒，编辑器连续开着也会检查。可随时通过 `Nova → Open Check Update` 手动查看全部可用更新。

自动提示由[更新检查工具](../EditorUtil/EditorUtil.CheckUpdate/EditorUtil.CheckUpdate.md)排队。Unity 在后台查到新版本时先保留结果。切回 Unity 后，提示居中浮在主窗口上方，窗口开着也可以继续操作编辑器。编译、导入、当前工具链安装及重要声明人工确认期间仍会等待。真正显示前重新读取当前版本和当天的跳过记录，已有更新窗口时等待其关闭。

**类签名**：`public sealed partial class CheckUpdateWindow : EditorWindow`
**命名空间**：`NovaFramework.Editor`
**菜单入口**：`Nova/Open Check Update`

Nova 包版本更新提示窗口以表格形式展示外网仓库与内部云仓库中已安装包的可用更新。

启动检查、跨日检查和活跃期间发现的新版本都通过这个窗口提示。「今日不再提示这些版本」在关闭窗口时保存，次日仍可升级时会重新提醒。

---

## §2 文件表

| 文件 | 类 | 说明 |
|------|----|------|
| [CheckUpdateWindow.cs](../../../Scripts/Editor/Windows/CheckUpdateWindow/CheckUpdateWindow.cs) | `partial CheckUpdateWindow` | 生命周期：`OnEnable`、`OnDisable`、`OnGUI`、`OnDestroy` |
| [CheckUpdateWindow.Visitors.cs](../../../Scripts/Editor/Windows/CheckUpdateWindow/CheckUpdateWindow.Visitors.cs) | `partial CheckUpdateWindow` | 常量、颜色常量、单例及全部实例字段 |
| [CheckUpdateWindow.Methods.cs](../../../Scripts/Editor/Windows/CheckUpdateWindow/CheckUpdateWindow.Methods.cs) | `partial CheckUpdateWindow` | 公有入口 `Open()`、`Open(items)`、`Open(externalItems, internalItems)`；私有方法：`StartCheckAsync`、`EnsureStyles`、`DrawHeader`、`DrawTableHeader`、`DrawRow`、`DrawFooter`、`DrawHorizontalLine` |
| [CheckUpdateWindow.Definitions.cs](../../../Scripts/Editor/Windows/CheckUpdateWindow/CheckUpdateWindow.Definitions.cs) | `partial CheckUpdateWindow` | 嵌套类型定义（当前为空） |

---

## §3 继承关系

```
UnityEditor.EditorWindow
  └── CheckUpdateWindow (public sealed partial)
```

---

## §4 关键字段表

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `c_WindowTitle` | `const string` | `"Nova · CheckUpdate"` | 窗口标题 |
| `c_MinWidth` | `const float` | `760f` | 窗口最小宽度 |
| `c_MinHeight` | `const float` | `320f` | 窗口最小高度 |
| `c_RowSpacing` | `const float` | `4f` | 行间距（singleLineHeight + c_RowSpacing = 行高） |
| `c_UpgradeVersionHueCyclesPerSecond` | `const float` | `0.65f` | 可升级版本号彩虹色的每秒色相循环次数，与 PlugPals 保持一致 |
| `c_ColPackageWidth` | `const float` | `240f` | Package 列宽 |
| `c_ColVersionWidth` | `const float` | `110f` | Current / Latest 列宽（共用） |
| `s_RowEvenColor` | `static readonly Color` | `new Color(0.22f, 0.22f, 0.22f, 0.4f)` | 斑马纹偶数行背景色（浅灰） |
| `s_InternalPackageNameColor` | `static readonly Color` | `new Color(1f, 0.82f, 0.62f)` | 内部云仓库包名色（浅橙色） |
| `s_Instance` | `static CheckUpdateWindow` | `null` | 窗口单例引用 |
| `m_Items` | `List<EditorUtil.CheckUpdate.UpdateInfo>` | `null` | 当前展示的更新列表 |
| `m_ExternalItems` | `List<EditorUtil.CheckUpdate.UpdateInfo>` | `null` | 外网仓库更新列表 |
| `m_InternalItems` | `List<EditorUtil.CheckUpdate.UpdateInfo>` | `null` | 内部云仓库更新列表 |
| `m_IsChecking` | `bool` | `false` | 是否正在异步拉取中 |
| `m_Scroll` | `Vector2` | `default` | 滚动位置 |
| `m_SkipDay` | `DateTime` | `default` | 勾选「今日不再提示这些版本」时的本地日期 |
| `m_HeaderStyle` | `GUIStyle` | `null` | 标题样式（懒初始化，`EnsureStyles` 标志） |
| `m_EmptyStyle` | `GUIStyle` | `null` | 空态提示文本样式（居中灰色） |

---

## §5 完整公开 API

```csharp
/// <summary>
/// 手动打开：窗口自行触发一次 CheckAsync，展示拉取中状态。
/// </summary>
public static void Open()

/// <summary>
/// 带参数打开：直接展示传入的更新列表。
/// </summary>
/// <param name="items">待展示的更新列表。</param>
public static void Open(List<EditorUtil.CheckUpdate.UpdateInfo> items)

public static void Open(
    List<EditorUtil.CheckUpdate.UpdateInfo> externalItems,
    List<EditorUtil.CheckUpdate.UpdateInfo> internalItems)
```

---

## §6 生命周期状态机

```
[窗口未打开]
      │  Open() — 手动打开
      ▼
[m_IsChecking = true，展示 "Checking for updates..."]
      │  StartCheckAsync()：await EditorUtil.CheckUpdate.CheckRegistriesAsync()
      ├─ 成功 → m_ExternalItems / m_InternalItems -> MergeItems -> m_Items，m_IsChecking = false → [展示列表]
      └─ 失败 → m_Items = 空列表，m_IsChecking = false → [展示"无更新"空态]

[窗口未打开]
      │  Open(items) — 已有结果直接打开
      ▼
[m_Items = items，m_IsChecking = false → 直接展示列表]

[OnEnable]
      └─ m_SkipDay = default

[OnDisable]
      └─ 已勾选且有更新 → EditorUtil.CheckUpdate.MarkSkip(externalItems, internalItems, m_SkipDay)

[OnDestroy]
      └─ s_Instance = null
```

状态转换超过 3 条，触发此章节。

---

## §7 线程模型

- `StartCheckAsync` 为 `async void`，在主线程 async 上下文中执行，`await` 后回到主线程。
- `await` 完成后通过 `s_Instance` 空检查防止窗口已关闭时的写操作；写完调用 `Repaint()` 触发重绘。
- `OnGUI` 及全部字段操作均在 Unity 主线程。

---

## §8 初始化时序

```
Open() — 手动入口
  ├─ GetWindow<CheckUpdateWindow>(utility: true, ...)
  ├─ 若 m_IsChecking == true → 直接 Focus 返回
  ├─ m_Items = null，m_IsChecking = true，Repaint()
  └─ StartCheckAsync()

Open(items) — 已有结果的入口
  ├─ GetWindow<CheckUpdateWindow>(utility: true, ...)
  ├─ m_ExternalItems / m_InternalItems 赋值
  ├─ MergeItems(...) → m_Items
  └─ m_SkipDay = default，Repaint()
```

---

## §11 使用示例

### 手动打开（菜单或代码）

```csharp
// 通过 Unity 菜单 Nova/Open Check Update 触发
// 或在编辑器代码中直接调用
CheckUpdateWindow.Open();
```

---

## §12 注意事项

| 场景 | 说明 |
|------|------|
| 今日跳过生效时机 | 勾选后在关闭或域重载触发 `OnDisable` 时保存当天的选择。跨日后关闭时，前一天的勾选已过期 |
| 重复打开防抖 | `Open()` 检查 `m_IsChecking`，若正在拉取则仅 Focus 不重新发起请求 |
| Latest 列颜色含义 | 仅当前版本确实低于远端版本时，版本号以缓慢、平滑的彩虹色循环提示升级；其他条目保持普通文本色 |
| 包名排序规则 | 外网与内部云仓库条目合并后统一按**包名**字母升序展示，不按仓库分组顺序绘制 |
| 内部云仓库条目 | 包名显示为浅橙色；点击"日志"时按内部云仓库地址拉取 CHANGELOG |
| `ScrollView` 直接使用 `EditorGUILayout` | `EditorUtil.Draw` 尚未封装 `BeginScrollView`，此处直接使用，不视为违规 |
| GUIStyle 懒初始化 | `EnsureStyles()` 以 `m_HeaderStyle != null` 为已初始化标志，在 `OnGUI` 首帧调用，避免 `OnEnable` 时 `EditorStyles` 未就绪 |

---

## §13 关联文档

- [EditorUtil.CheckUpdate.md](../EditorUtil/EditorUtil.CheckUpdate/EditorUtil.CheckUpdate.md) — 版本检查工具（数据来源、跳过配置持久化）
- [ConfigWindow.md](ConfigWindow.md) — 同目录其他 EditorWindow 参考
- [PlugPalsWindow.md](PlugPalsWindow.md) — UPM 包管理窗口（同类窗口参考）
- [EditorUtil.Draw.md](../EditorUtil/EditorUtil.Draw/EditorUtil.Draw.md) — GUI 绘制工具集
- [Editor.md](../Editor.md) — Editor 层级总览

## 异步与关闭边界

检查仅在 await 后核 singleton 非空，不绑定原窗口实例或请求身份；关闭再打开、或直接 Open(items) 后，旧检查仍可能覆盖新列表。Open(items) 不取消旧请求。日志按钮点击时重读当前 registry 配置，并按条目引用是否属于内部列表选来源，未知引用默认外网；展示期间换仓会让旧条目查询新 URL。所有查询使用 None token，无窗口关闭取消。

「今日不再提示这些版本」通过 `OnDisable` 一次保存两个来源，点击打开 PlugPals 使窗口关闭时也会提交当天的选择。失败被下层转为空时会显示无更新，不能据此验收网络或版本检查。窄窗列宽、滚动区及部分颜色/缩进恢复没有完整异常保护，属于显示边界，不改变安装状态。
