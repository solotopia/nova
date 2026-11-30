# Nova Framework - MCP Adapter

> 包名：`com.solotopia.nova.framework.mcp`
>
> 当前版本：`0.1.11`
>
> 当前默认 Provider：`com.coplaydev.unity-mcp@10.3.0`

Nova Framework 的必需 Editor 配套包，将默认 Unity MCP Provider 的 `nova_project_action` Tool 连接到受控 `EditorUtil.AgentActions`。本包只负责中立契约、传输准入与结果裁剪，不复制 Config、HybridCLR、YooAsset、Build 或 UPM 的领域实现。

## 职责边界

- 显式列出并开放 Registry 中全部 Nova Project Action；两者不一致时整体 fail-closed。
- 不提供任意 C#、CLR 类型名、方法名或反射执行入口。
- Nova Framework 通过 [package.json](package.json) 显性依赖本包；中立契约程序集不依赖具体 Provider，默认 Unity MCP Adapter 放在独立程序集。
- Action 的当前 Schema、证据与副作用以运行中的 Registry `describe` 为准；README 不充当第二份静态 Action Catalog。

## 安装与自动衔接

Framework `0.7.21` 依赖 MCP `0.1.11`，用于读取 Coplay 的桥接状态。请从 `Nova → Open PlugPals → 外网仓库` 升级 Framework，由 UPM 解析匹配的 MCP 包。

界面控件查询与绑定自 Framework `0.7.9` 和 MCP `0.1.9` 的配套版本开始提供。混装不兼容的版本会使 Project Action 网关不可用。

消费项目只安装或升级 `com.solotopia.nova.framework`；UPM 应沿 Framework 的显性依赖自动解析本包，再解析：

- `com.coplaydev.unity-mcp@10.3.0`
- `com.solotopia.unitask@10.0.6`
- `com.unity.nuget.newtonsoft-json@3.2.2`

`com.coplaydev.unity-mcp@10.3.0` 由 OpenUPM 提供。NovaSpark 会先在消费工程 `Packages/manifest.json` 的 OpenUPM scoped registry 中补齐精确 scope `com.coplaydev.unity-mcp`，再写入 Framework；本包的 semver 依赖随后由 UPM 自动解析，不需要把 Unity MCP 作为项目顶层 Git 依赖。绕过 NovaSpark 直接安装 Framework 时，工程必须已经配置可解析该包的 registry。Nova 开发工程可另外安装其他 Provider 做开发验证；它不会改变对外 UPM 包当前默认适配 Unity MCP 的事实。

`nova_project_action` 声明 `AutoRegister=true`。Framework 的自动安装调度会调用本包的服务与绑定入口：自动安装并验证缺失的 uv 运行时，复用已经连接当前 Editor 的 Coplay 服务；没有本机服务时按已有 loopback 地址启动后台服务，再验证 Editor 连接与 Nova `describe`。不会停止已有端口上的服务、切换端口或修改远程认证。

Codex 已有精确匹配的项目或用户级 MCP 绑定时直接复用；缺少时只向当前项目 `.codex/config.toml` 写入项目专属受管项，保留其他内容，不覆盖用户全局 `unityMCP`、其他项目、凭据或其他 Agent 软件的配置。`CODEX_HOME` 用于定位用户级配置。项目明确不受信任、已有配置损坏、权限或网络失败时返回准确阻碍，由框架有界重试，不转嫁为项目组手工补装。项目配置的宿主信任规则见 [Codex 配置说明](https://learn.chatgpt.com/docs/config-file/config-basic)。

本地部署 `success` 必须同时满足实际 Provider 连接核验、Nova 网关 `describe` 和精确绑定配置；新写或复用配置、HTTP 或既有 stdio 都使用同一标准。它不证明当前聊天已经刷新工具列表，宿主需自动加载新配置后才能使用，当前聊天的 `tools/list` 证据须另行现场核对；stdio 服务由宿主读取配置后自动启动。本包不执行 AI 任务或消耗模型额度。完整 API、状态和失败边界见 [包内文档](./Nova/Docs/INDEX.md#自动服务与当前项目绑定)。

## 调用协议

调用协议固定为：

1. `describe` 获取当前开放 ID 与 Registry Request Schema；
2. `plan` 传 `action_id + request`；
3. `execute` 必须传 `action_id + plan_id`，确认型 Action 再传 `confirmation_token=plan_id`；
4. `verify` 的参数名为 `receipt`，值优先使用 Core 返回的 `recovery_token`。

ready Plan 会在项目 `Library/Nova/AgentActions/Operations/` 写最小恢复元数据；domain reload 后只允许 Verify，不恢复或重放 Execute。`Destructive`、`ExternalWrite`、`Credential` 与 `Delivery` Action 同样开放，但必须保留强类型 Schema、一次性确认、锁、Receipt、结果脱敏和 Verify，不能借开放策略绕过执行协议。

当前 Registry 的 41 个 Action 已全部进入显式白名单，包含配置批量编辑、UI 导出、已有普通界面的控件查询/精确绑定与可选字段生成、UPM 卸载、EDM4U、HybridCLR Generate、Bundle、Player、异步 Pipify Batch、PSD2UGUI 可选插件操作与 IAP 商品目录一次提交。控件工具只在显式请求时执行，字段生成编译重载后须另计划绑定；用途与包内发现位置见 [控件绑定入口](Nova/Docs/INDEX.md#可选界面控件绑定)。实际列表与 Schema 仍以运行中的 `describe` 为准。`nova.project.iap.upload-product-catalog` 仍走原四阶段网关、精确外部授权与一次性计划；HTTP 2xx 当前最高只为 `partial`，不证明后台目录应用、支付或发货，失败和重载不自动重发。

长计划可在同一 `operation=plan` 内用 `plan_mode=start/status/forget` 登记、读取或释放传输记录；调用方保留同一 `request_id` 取回结果，不自动重跑。同步 `plan` 与原一次性执行协议保持兼容；完整状态与失效边界见下方包内文档。 较慢的只读核验可同样使用 `operation=verify` 的 `verify_mode=start/status/forget` 与独立 `request_id`，取回同一次核验的完整脱敏响应；省略模式保持同步 Verify，原 partial 不因收件完成升级。

若服务端仍缓存旧 Tool Schema，单独新建客户端会话未必刷新。Unity custom-tools 已核实新参数时，可通过现有 `execute_custom_tool(tool_name="nova_project_action", parameters=请求对象)` 转交同一网关；当前 Provider 无该入口时，保留阻碍并按正式方式刷新服务，不修改服务器配置。

完整协议、开放边界与排障入口见 [Nova/Docs/INDEX.md](./Nova/Docs/INDEX.md)。

## 目录结构

- [Nova/Editor/](Nova/Editor/)：Provider 中立的契约、Registry 与受控 Gateway。
- [Nova/UnityMcp/Editor/](Nova/UnityMcp/Editor/)：当前默认 Unity MCP Provider 的薄 Tool Adapter。
- [Nova/Docs/](Nova/Docs/)：安装后可直接查阅的包内文档入口。
- [Core/](Core/)：第三方源码槽位；当前通过 UPM 依赖使用 Unity MCP，不复制其源码，因此为空。

## 维护

- 修改公开 Tool envelope、Action 暴露范围或恢复语义时，必须同步包内文档和测试。
- 默认 Unity MCP 依赖变化时，同步更新 `dependencies`、安装说明与 CHANGELOG；`coreVersion` 表示 Nova MCP 自身的内核契约基线，不跟随第三方 Provider 版本。
- 变更记录见 [CHANGELOG.md](./CHANGELOG.md)，许可见 [LICENSE.md](./LICENSE.md)。

## 跨包文档定位

本页链接相对于当前文件；独立包之间不假定相邻安装。先用 `UnityEditor.PackageManager.PackageInfo.GetAllRegisteredPackages()` 按下表精确包名查找，以该包的 `resolvedPath` 为根读取文档入口，再按包内相对链接进入目标。无 Editor 通道时使用当前有效 manifest 或解析工具给出的实际包位置。

| 包名 | 包内文档入口 | 本文引用的包内位置 |
|---|---|---|
| `com.solotopia.nova.framework` | `Docs/INDEX.md` | `Docs/Onboarding/AI_SKILLS_ACTIONS_MCP.md`、`Docs/Editor/EditorUtil/EditorUtil.UIBindings.md` |
