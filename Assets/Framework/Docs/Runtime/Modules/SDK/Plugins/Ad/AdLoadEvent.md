# AdLoadResult

**命名空间**：`NovaFramework.Runtime`

广告加载结果载荷，定义在源码文件 [Plugins/Ad/AdLoadEvent.cs](../../../../../../Scripts/Runtime/Modules/SDK/Plugins/Ad/AdLoadEvent.cs)。文件名沿用旧名以保持 Unity 资产路径稳定，公开类型已收口为 `AdLoadResult`。

## 当前类型

### AdLoadResult

| 字段 | 类型 | 说明 |
|---|---|---|
| `Success` | `bool` | 是否加载成功 |
| `Format` | `AdFormat` | 广告格式 |
| `PlacementId` | `string` | 广告位唯一标识 |
| `Network` | `string` | 实际投放网络名 |
| `Revenue` | `double` | 预测收入，单位 USD |
| `Currency` | `string` | 货币代码，当前固定为 `USD` |
| `ErrorCode` | `int` | 原厂错误码或聚合/渠道生成的本地错误码 |
| `ErrorMessage` | `string` | 错误描述 |
| `CustomProps` | `Dictionary<string, object>` | 渠道侧附加属性 |

## 关键语义

- 在 Nova 广告聚合中，启动预加载和业务请求复用加载结果。MAX 或 AdMob 的启动加载成功时，业务可通过具体聚合的 `Events.AdLoaded` 收到通知。播放前仍按当前格式查就绪。 [广告接口](./IAdPlugin.md#关键语义)
- `Success=true` 表示产生结果时有可用广告。使用 Nova 广告聚合包时，命中缓存会带回该创意加载时的 `PlacementId`、`Network`、`Revenue`、`Currency` 与 `CustomProps`。每次返回独立的结果和属性字典，字典内的对象值按引用传递。缓存稍后可能过期或被消费，展示前仍需查询当前 Ready。
- `Success=false` 表示本次观察的加载结果失败，调用方直接读取 `ErrorCode` 和 `ErrorMessage`。具体实现可能继续后台重试，不能把一次失败结果当成整个渠道已停止；各 ID 的失败事件与聚合请求结果也不是同一粒度。

## 关联文档

- [IAdPlugin.md](IAdPlugin.md)
- [../../Definitions/Data.md](../../Definitions/Data.md)
