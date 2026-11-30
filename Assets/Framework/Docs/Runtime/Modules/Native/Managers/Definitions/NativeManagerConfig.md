# NativeManagerConfig

**类签名**：`[Serializable] public sealed class NativeManagerConfig`  
**命名空间**：`NovaFramework.Runtime`

`NativeManagerConfig` 是 `NativeComponent` 序列化并传入 `INativeManager.Initialize(...)` 的初始化配置容器。

`EnableAndroidAppInstall` 默认 `false`。开启后允许业务显式调用自身 APK 安装，并在实际启用的 Build Scene 中存在已开启的 NativeComponent 时声明 `REQUEST_INSTALL_PACKAGES`；默认不声明该权限，不打开系统来源设置或安装界面。该字段不配置通知、Push Token、AppID 或 Secret。

安装仅支持 Android API 28 及以上。运行时总门与 Inspector、构建读取同一字段；旧 Prefab 未保存该字段时保持关闭，不自动修改项目现有配置。业务仍需系统来源许可与用户安装确认，不能通过开关获得静默安装。

## 地区与外部应用查询

| 字段 | 默认值 | 什么时候配置 |
|---|---|---|
| `EnableAndroidVpnQuery` | `false` | 查询 Android 当前应用可见的网络中有无 VPN 时开启。 |
| `AndroidQueryPackages` | 空 | 可选，每项填写一个需要向 Android 声明可见性的包名。构建写入 Manifest 的 `<queries>`。留空时仍可在运行时查询任意合法包名，结果受系统可见性限制。 |
| `IOSQuerySchemes` | 空 | 每项填写一个要查询的 URL scheme，如 `partnerapp`。业务调用时传完整 URL，如 `partnerapp://open`。 |

`CanQueryAndroidPackage(packageName)` 检查包名格式。要知道游戏能否看到这个包，调用 `Nova.Native.QueryPackageAvailability(packageName)`。查询只针对传入的单个包，构建无需 `QUERY_ALL_PACKAGES`。

Nova 出包会合并 Build Settings 中已启用场景里启用的 Native 组件配置。保存后重新出包；如果自定义 BuildPipeline 另传场景列表，请让两份场景列表一致，再核对最终清单。读取系统地区、语言、时区，以及 Android 的 SIM／蜂窝字段，无需开启以上配置。接口与状态见 [读取手机地区、时区和外部应用](../../NativeComponent.md#读取手机地区时区和外部应用)。

## 当前边界

- 通知权限请求选项由 `RequestNotificationPermissionAsync(...)` 的调用参数提供，不写入该配置。
- APNs / FCM Token 与对应服务配置不属于 Native 模块，不能作为此配置的替代入口。
- 新增字段属于序列化与 Inspector 契约，必须同步检查旧 [Nova.prefab](../../../../../../Prefabs/Nova.prefab)、Inspector 绑定和文档。

## 关联文档

- [NativeComponent.md](../../NativeComponent.md)
- [INativeManager.md](../Interfaces/INativeManager.md)
- [NativeComponentInspector.md](../../../../../Editor/Inspectors/NativeComponentInspector/NativeComponentInspector.md)
