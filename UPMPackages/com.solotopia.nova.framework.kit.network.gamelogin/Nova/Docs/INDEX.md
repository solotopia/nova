# Nova Framework - Kit - Network - Login 文档索引

> 本包为 Nova 框架登录业务 Kit，在主框架包 `com.solotopia.nova.framework` 的 Network Kit 公共编排层基础上，封装登录协议的发送逻辑。
> 业务侧通过 `Nova.Network.Kit<Login>().Async(...)` 完成登录，无需关心协议细节。

---

## 业务侧公开 API

| 类型 | 说明 | 文档 |
|---|---|---|
| `Login` | 登录业务 Service（Async / DeleteAsync / Clear / UID 属性） | [Login.md](./Login.md) |
| `LoginKitConfig` | 登录 Kit 固有配置（LoginCmdName / DeleteCmdName），按 Platform×Channel×DevelopMode 配置后由当前单格 ConfigRuntimeSO 供 Login 内部自动取用 | [LoginKitConfig.md](./LoginKitConfig.md) |
| `LoginErrorCode` | 登录业务错误码（服务端段 10000~10499 + 客户端段 7000~7999 预留） | [LoginErrorCode.md](./LoginErrorCode.md) |

> 账号绑定（含冲突二选一）由独立的 `com.solotopia.nova.framework.kit.network.gamebind` 模块负责，登录与绑定职责分离。
> 安装 GameBind 后，完整跨包流程见其 [Nova/Docs/AccountLoginAndThirdPartyBindFlow.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.kit.network.gamebind` 包内 `Nova/Docs/AccountLoginAndThirdPartyBindFlow.md`）。

## 错误码

- [LoginErrorCode.md](./LoginErrorCode.md) — 登录业务段错误码（10000~10499）
- 通用网络错误码由底层公共网络层返回，本包只维护登录业务段错误码。

## Sample 演示

在 Package Manager 中选择本包，从 Samples 页签导入 `GameLoginDemo`，再打开导入目录下的同名场景。`ProcedurePlaying.OnEnter` 会打开 `DemoGameLoginView`。示例名称和包内路径见已安装包 [package.json](../../package.json) 的 `samples`。

| 类 | 演示 API | 交互元素 |
|---|---|---|
| `DemoGameLoginView` | `Nova.Network.Kit<Login>().Async(uid, openId, forceNewAccount)` / `Clear()` / `DeleteAsync()` | UID、OpenID 输入框，强制新账号开关，登录、清除本地登录态、删除账号按钮 |

示例在 `UIs.xlsx` 的 UI1 表注册页面。导出后的 `UIs.json` 中，`UIGroupName` 为 `Demo`，`AssetLocation` 为 `DemoGameLoginView`。

**范式说明：** `ProcedurePlaying` 作为收口，所有子 Demo 的演示 View 均在此直接通过 `Nova.UI.OpenUIViewAsync<DemoXXXView>()` 打开，无需在 Procedure 外额外触发。

## 相关

- [Login.md](./Login.md) — 登录业务 Service
- [LoginKitConfig.md](./LoginKitConfig.md) — 登录 Kit 配置
- [LoginErrorCode.md](./LoginErrorCode.md) — 登录业务错误码
