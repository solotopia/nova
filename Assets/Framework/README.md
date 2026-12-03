# Nova Framework

> 包名：`com.solotopia.nova.framework`
> 当前版本：`0.7.24`
> Unity：仅支持 `6000.4.x`，最低 `6000.4.2f1`；更高的 Unity 次版本存在 HybridCLR 兼容问题。

Nova Framework 主包，Unity Component + Manager 架构，提供框架核心、各业务 Component 入口与默认 MainDemo Sample。

Android 构建可在 Pipify 的 `build.package` 后添加 `googleplay.upload_aab`，自动上传 Google Play；默认内部测试草稿，详见 [上传配置与 CI](Docs/Editor/EditorUtil/EditorUtil.Pipify/PipifySteps.GooglePlay.md)。

## 安装

通过 UPM Scoped Registry 以依赖形式接入（注册表地址与可用版本见发布说明 / 向维护团队索取）：

```json
"dependencies": {
  "com.solotopia.nova.framework": "0.7.24"
}
```

Agent 能力需要 **Nova Framework - MCP**（`com.solotopia.nova.framework.mcp`），会随 Framework 的依赖自动安装；NovaSpark 也会将它列为默认安装项。已有项目缺少该包时，可通过 **Nova → Open PlugPals** 找到并安装。

## 静态访问器（Nova.*）

| 访问器 | 类型 | 说明 |
|---|---|---|
| `Nova.App` | `AppComponent` | 应用生命周期 / 全局上下文 |
| `Nova.Asset` | `AssetComponent` | 资源加载（YooAsset 封装）、Prefab / Scene / Asset；可选 Bundle 与清单加解密，Sample 默认不加密 |
| `Nova.Config` | `ConfigComponent` | 全局配置读取与运行时缓存 |
| `Nova.Prefab` | `PrefabComponent` | 预制体实例化与池化 |
| `Nova.Event` | `EventComponent` | 发布-订阅事件，`Fire` / `FireNow` 两种模式 |
| `Nova.Table` | `TableComponent` | Luban 配置表加载与查询 |
| `Nova.Localization` | `LocalizationComponent` | 多语言文本与字体表 |
| `Nova.UI` | `UIComponent` | UIView 生命周期、分组、对象池、分辨率适配 |
| `Nova.Network` | `NetworkComponent` | 固定 UnityWebRequest + 系统 DNS 的 HTTP、WebSocket、AES 加密与重连 |
| `Nova.Procedure` | `ProcedureComponent` | 有限状态机驱动的流程编排 |
| `Nova.ObjectPool` | `ObjectPoolComponent` | 通用对象池 |
| `Nova.Persist` | `PersistComponent` | PlayerPrefs / FileFragment / SQLite 三种存储实现 |
| `Nova.Sound` | `SoundComponent` | 音频播放与音轨管理 |
| `Nova.Vibrate` | `VibrateComponent` | NiceVibrations 接入 |
| `Nova.Native` | `NativeComponent` | 通知权限、系统设置跳转、应用内评价与默认关闭的显式自身 APK 安装 |
| `Nova.SDK` | `SDKComponent` | 第三方 SDK 接入 |
| `Nova.Debug` | `DebugComponent` | 运行时调试悬浮窗 |

> 热更：HybridCLR 代码热更 + YooAsset 资源热更，由 `ProcedureLoadDll` / `Nova.Asset` 联合驱动，无独立 `Hotfix` 静态访问器。

## 依赖

主包 `dependencies`（见 [package.json](package.json)）：

| 包名 | 版本 |
|---|---|
| com.unity.textmeshpro | 3.0.9 |
| com.unity.nuget.newtonsoft-json | 3.2.2 |
| com.unity.inputsystem | 1.20.1 |
| com.unity.scriptablebuildpipeline | 4.0.1 |
| com.solotopia.hybridclr | 10.1.1 |
| com.solotopia.unitask | 10.0.6 |
| com.solotopia.sqlcipher4unity3d | 10.0.5 |
| com.solotopia.simplediskutils | 1.0.7 |
| com.solotopia.excelio | 1.0.6 |
| com.solotopia.nicevibrations | 10.0.6 |
| com.solotopia.luban | 10.1.0 |
| com.solotopia.yooasset | 1.2.3 |
| com.solotopia.nova.framework.mcp | 0.1.11 |

## 可选核心扩展

内存数值防护独立为 `com.solotopia.nova.framework.memory.protection`，主包无此功能的代码或强制依赖。需要 `ProtectedInt` / `ProtectedLong` 的项目请安装该包，并在业务 asmdef 显式引用 `NovaFramework.MemoryProtection.Runtime`；命名空间保持 `NovaFramework.Runtime`。用法见 [SDK / Kit 包文档发现](Docs/Runtime/Modules/SDK/INDEX.md#sdk--kit-包文档发现)，按该包名定位其包内 `Nova/Docs/INDEX.md`，示例从该包导入 `MemoryProtectionDemo`。

## Samples

包内置 `Samples~/MainDemo`，可在 Unity Package Manager 面板按需导入；导入后会检测旧版本残留，并在需要调整启动场景时先询问用户，不会静默覆盖 Build Settings。

## Nova Project Skills

项目组（消费端）AI Skill 随 `com.solotopia.nova.framework` 同版本管理。开发态与消费态都使用当前 Framework 包内的 [Agents/Skills/](Agents/Skills/)；开发仓维护真源，消费端读取已安装包。用户安装或升级 Nova 后首次打开 Unity，Editor 会自动将包内全部 Skill 投影到项目根 `.agents/skills/`，供宿主和 Agent 发现；不需要执行 `sync` 或手工复制。

`.agents/skills/` 是仅供发现的受管副本，不能反向编辑真源。若存在同名用户目录、已修改或缺失的受管副本，系统会 fail-closed：不静默覆盖或删除，并以 `partial` 报告无法完成的项，同时继续其他可安全完成的项。Agent 只根据自然语言任务匹配当前需要的 Skill；全量可发现不代表全量顺序执行，写入、构建、外部发布和 Git 操作仍遵守各自的确认门。三层位置、已安装包路径与项目 Git 忽略边界统一见 [Docs/START_HERE.md](Docs/START_HERE.md)。

## 文档

先按 [当前工程形态定位框架](Docs/START_HERE.md#先确定框架位置与文档入口)，详细 API 与架构说明位于包内 [Docs/](Docs/)：

- [START_HERE.md](Docs/START_HERE.md) — Agent 首次接入、场景/资源与验证的渐进式入口
- [Agents/INDEX.md](Agents/INDEX.md) — 项目组 Nova Project Skills 的位置、自动发现与安全边界
- [ARCHITECTURE.md](Docs/ARCHITECTURE.md) — 架构总览
- [INDEX.md](Docs/INDEX.md) — 类型索引
- [Runtime/](Docs/Runtime/) — 运行时 API 文档
- [Editor/](Docs/Editor/) — 编辑器扩展文档

## 维护

变更记录见 [CHANGELOG.md](./CHANGELOG.md)。每次发版必须在 CHANGELOG 中追加对应版本节，否则发布脚本会中断。

## 协议

MIT License，详见 [LICENSE.md](./LICENSE.md)。
