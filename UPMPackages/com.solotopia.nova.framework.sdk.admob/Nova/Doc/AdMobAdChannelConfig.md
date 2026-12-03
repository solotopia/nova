# AdMobAdChannelConfig

## 1. 简介

`AdMobAdChannelConfig` 是 AdMob 渠道配置对象，实现 `IAdChannelConfig`，位于 `NovaFramework.SDK.AdMobAdPlugin.Runtime` 命名空间。在 `AdPluginConfig.ChannelConfigs.Items` 中以 `[SerializeReference]` 方式存储。

## 2. 配置字段

以下名称是业务侧的只读属性；实际编辑通过 ConfigWindow 保存对应的私有序列化字段。

渠道项展开后的标签宽度由通用列表绘制器根据同层最长名称统一分配；窄窗口仍可能截断，可拉宽窗口查看。该排版不修改字段或导出值，说明见[共享配置面板](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/AdPluginConfig.md#4-关键字段表`）。

| 属性 | 类型 / 默认值 | 说明 |
|---|---|---|
| `Enabled` | `bool` / `true` | 是否启用该渠道配置；关闭后聚合层不创建该渠道实例 |
| `AppIdAndroid` | `string` / 未设置 | Android 平台 App ID，格式 `ca-app-pub-XXXXXXXXXXXXXXXX~XXXXXXXXXX` |
| `AppIdIOS` | `string` / 未设置 | iOS 平台 App ID，格式同上 |
| `TagForUnderAgeOfConsent` | `bool` / `false` | 旧配置的兼容字段。当前渠道不发起 Google UMP 流程，此值暂不生效 |
| `RVPlacementGroups` | `IReadOnlyList<string>` / 空列表 | 激励视频广告组原始表达式 |
| `InterPlacementGroups` | `IReadOnlyList<string>` / 空列表 | 插屏广告组原始表达式 |
| `BannerPlacementIds` | `IReadOnlyList<string>` / 空列表 | Banner 真实广告 ID 列表；每项只填写一个 ID，不支持广告组表达式 |
| `AppOpenPlacementGroups` | `IReadOnlyList<string>` / 空列表 | 开屏广告组原始表达式 |

App ID 含 `~`，构建时按平台写入 Google Settings。广告位 ID 含 `/`，填入与后台格式相同的列表，例如将插屏 ID 填在 `InterPlacementGroups`。修改 ConfigMaster 后，保存并正式导出目标平台、渠道和开发模式的 ConfigRuntime。[Settings 写入与位置](./AdMobAdPlugin.md#4-构建配置写入)

## 3. 契约行为

- `Channel` 固定返回 `AdChannelType.AdMob`。
- `PluginType` 固定返回 `typeof(AdMobAdPlugin)`，由聚合层反射创建实例。
- 全屏源列表为空或 `null` 表示对应广告格式未配置；只有实际注册且加载成功的广告位才可能就绪。

三种全屏列表每项一组，英文 `,` 与 `|` 是同义组内分隔符，可以混用。例如列表 `["A1,A2,A3", "B1|B2"]` 表示两组；Inspector 的两个项分别填写 `A1,A2,A3` 与 `B1|B2`，不把引号、方括号或整个 JSON 数组填入某一项。示例 ID 仅用于说明结构，需替换成后台真实广告位 ID。

共享 `AdGroupConfigParser` 会 Trim 并过滤空表达式及空 ID。相同格式内，组内或跨组重复 ID 都是错误；分号、中文分隔符与 JSON 结构也是错误，不自动去重或猜测语法。解析结果保留诊断，消费者必须先检查 `IsValid` 才能注册当前格式。

旧 `RVPlacementIds`、`InterPlacementIds`、`AppOpenPlacementIds` 属性保留，每次通过共享解析器返回按组及组内顺序展开的真实 ID 深只读快照；当前格式任一表达式无效时返回空列表。`*PlacementGroups` 返回原始表达式的不可写视图，不缓存解析结果；配置后续编辑可以改变后续读取，运行计划须另行物化独立快照。`BannerPlacementIds` 保留原来的单 ID 列表接口。

序列化字段分别使用 `FormerlySerializedAs("m_RVPlacementIds")`、`FormerlySerializedAs("m_InterPlacementIds")` 与 `FormerlySerializedAs("m_AppOpenPlacementIds")`。旧单 ID 列表自然成为多个单 ID 组，不需要增加选择模式或改写成 JSON。

父包通过 `RegisterAdGroups` 保留完整组拓扑时，调度固定为组间并行、组内串行，没有广告组选择模式。单 ID 失败推进本组后项；只有整组本轮全部失败才推进统一 `AdPluginConfig.ChannelConfigs.GroupRetryIntervalsSeconds` 间隔下标，各组独立计数。本组任意 ID 加载成功后归零；间隔到末项后循环回首项，默认 `2、4、8、16、32、2……` 秒。空序列或任何非有限正数使整个序列回退默认值。本类没有独立的重试间隔字段。

当前 AdMob 初始化读取兼容 `RVPlacementIds`、`InterPlacementIds`、`AppOpenPlacementIds` 快照，再调用 `RegisterAdUnits`；每个展开后的真实 ID 注册为独立单 ID 组。因此请求时各 ID 可以并行加载，各自失败后循环使用上述共享间隔，成功后各自归零；原表达式的组内顺序只保留在展开快照中，不形成组内串行 waterfall。例如 `A1,A2` 当前会成为两个独立单 ID 组，不能理解为 A1 失败后才加载 A2。某格式表达式无效时，兼容快照为空，该格式不会注册广告位。

AdMob 成功初始化后只预加载已注册的全屏格式。预加载沿用这些单 ID 组，多个广告位可以并行请求。Banner 列表用于页面按需加载。 [运行时行为](./AdMobAdPlugin.md#3-运行时行为)

## 4. 当前限制

`AdMobAdPlugin` 已实现原厂 SDK 初始化与四格式加载/展示/真实 Ready 查询，暂不主动执行 UMP 流程；其运行前提是 Android / iOS Player、有效目标 App ID、已安装匹配官方 SDK。`TagForUnderAgeOfConsent` 为兼容保留字段，当前暂不生效；本渠道不主动执行 UMP 流程，也不声明已取得用户授权。本包 [package.json](../../package.json) 强制依赖官方 `com.google.ads.mobile` `11.7.0`，由 UPM 自动安装，Runtime / Editor 不再使用 SDK 存在宏。配置可序列化、扫描和解析，不代表这些平台条件或设备广告链已通过验证。

本包的构建处理器从当前已导出的 ConfigRuntime 读取启用配置。Android 使用独立 AdMob 的 `AppIdAndroid`。iOS 只启用独立 AdMob 时使用 `AppIdIOS`，只启用 MAX 时可使用 MAX 已填写的 `AdMobAppIdIOS`。两者都启用且都填写了 iOS ID 时，两处必须相同。iOS 导出的 `Info.plist` 使用最终选定值。[构建配置、校验与 Settings 位置](./AdMobAdPlugin.md#4-构建配置写入)

插屏和激励的加载价由移动端在收到本次广告时读取，此配置没有手填价格字段。缺价、Banner 和开屏的加载价都填 0，展示收益取原厂回调。[价格单位和日志](./AdMobAdPlugin.md#插屏和激励的加载价格)

业务通过聚合接口 `RequestAsync` 请求广告。验证本配置时，可以指定 `AdChannelType.AdMob` 请求、查询就绪和展示，确保日志来自对应渠道。配置由本轮聚合创建的渠道实例消费，SDKManager 完整释放后，下一轮初始化会创建新实例。[定向播放示例](./AdMobAdPlugin.md#5-使用示例)

## 5. 关联

- 渠道插件：[AdMobAdPlugin.md](./AdMobAdPlugin.md)
- 共享广告聚合配置：[AdPluginConfig.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/AdPluginConfig.md`）
- 公共组解析与运行契约：[AdChannelPluginBase.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.ad` 包内 `Nova/Doc/AdChannelPluginBase.md`）
- MAX 构建注入：[MaxAdPluginBuildProcessor.md](../../README.md#跨包文档定位)（`com.solotopia.nova.framework.sdk.max` 包内 `Nova/Doc/MaxAdPluginBuildProcessor.md`）
