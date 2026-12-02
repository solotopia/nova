# Nova Framework - SDK - AppsFlyer 文档索引

> 本包为 Nova 框架 AppsFlyer 归因埋点插件，提供事件追踪服务。
> 实现 `IAttributionPlugin`，业务侧通过统一归因接口发送事件、获取归因数据，无需直接依赖 AppsFlyer SDK。

---

## 业务侧公开 API

| 类型 | 说明 | 文档 |
|---|---|---|
| `AppsFlyerPlugin` | AppsFlyer SDK 插件，实现 `IAttributionPlugin`；配置由 SDKManager 按 `ConfigType` 自动注入 | [AppsFlyerPlugin.md](./AppsFlyerPlugin.md) |

## 相关

- 外部依赖管理包：`com.google.external-dependency-manager@1.2.186`
- [AppsFlyerPlugin.md](./AppsFlyerPlugin.md) — AppsFlyer 归因埋点插件

## SDK 初始化与账号规则

在 ConfigMaster 启用 AppsFlyer 后，插件会等待 `ITrackPlugin` 提供数数设备 ID 和访客 ID。业务侧可用 `Nova.SDK.WaitForPluginAsync<AppsFlyerPlugin>()` 等待插件就绪并检查 `Ready`。

游戏后端登录成功或切换账号时调用 `Nova.SDK.Login(uid, userProperties)`，登出调用 `Nova.SDK.EndLoginSession()`。框架在插件就绪后交付登录账号，AppsFlyer 在启动时就已提交附加数据。核对 Customer User ID 或 `ta_account_id` 时，见[启动时的归因标识](./AppsFlyerPlugin.md#启动时的归因标识)。
