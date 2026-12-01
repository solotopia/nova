# Changelog

## [Unreleased]

## [0.2.1] - 2026-12-01

### Fixed

- 修复 GameBindDemo 导入说明中的失效链接。现在可从 Package Manager 的 Samples 页签导入示例，并在已安装包的 package.json 中核对示例路径。

## [0.2.0] - 2026-11-13

### Fixed

- GameBindDemo 的八步预加载检查模块返回结果，不再把加载失败计作完成；加载失败时停留启动界面；重试从零进度开始，离开流程后忽略旧任务和旧弹窗回调。SDK 步骤只检查全局初始化调度，示例仍不强制安装统计 SDK。

### Changed

- 随包示例在网络配置加载后等待本次启动的同一轮 GM 应用配置，再继续后续步骤；拉取失败、超时或未配置时沿用当前配置，预加载重试不会重复发起拉取。示例需 Framework 0.7.9，安装本包时最低 Framework 依赖同步提升至 0.7.9。

- 完善账号绑定配置、错误码与登录绑定流程文档的包内链接和跨包定位说明；GameBindDemo 通过 Package Manager 导入后按实际导入目录打开场景。

## [0.1.10] - 2026-10-29

### Fixed

- 修复新导入示例在尚未生成平台 DLL 时因必要目录缺失而无法进行 Editor 演示的问题；发布保留生成目录骨架，导入后可重复恢复缺失目录，并保留已有文件。

## [0.1.9] - 2026-10-23

### Changed

- 对齐依赖版本：com.solotopia.nova.framework 0.7.0 → 0.7.3、com.solotopia.nova.framework.kit.network.gamelogin 0.1.8 → 0.1.18、com.solotopia.nova.framework.kit.network.gamesave 0.1.6 → 0.1.15。

- 兼容声明调整为 Unity 6000.4.2f1，配合 Nova Framework 的 Unity 6000.4.x 支持范围。

## [0.1.8] - 2026-10-23

### Changed

- 最低依赖对齐至Nova Framework 0.7.0，与本轮发布的框架及 SDK 接口配套。

### Fixed

- 修复 GameBindDemo APK 流水线的旧输出参数，改用 OutputFolderPath。

### Breaking

- 最低支持 Unity 6000.6.7f1，与 Nova Framework 基线一致。

## [0.1.7] - 2026-10-10

### Fixed

- GameBindDemo 将 YooAsset 内置与缓存目录从 yooasset 统一为 yoo，重新导出配置，保持示例资源路径一致。

## [0.1.6] - 2026-09-04

### Changed

- GameBindDemo 适配 Framework `0.6.26` 的 `IUIManager.OnOpenUIViewFail` 事件；最低 Framework 依赖同步提升至 `0.6.26`。

## [0.1.5] - 2026-09-02

### Changed

- GameBindDemo 移除已废弃的 BestHTTP 热更程序集引用，并同步当前 Framework 配置快照。

## [0.1.4] - 2026-08-28

### Changed

- GameBindDemo 移除 Launcher Prefab 上重复的 `TextLocalizing` 组件，统一由 Framework Launcher UI 文本渲染链处理。

## [0.1.3] - 2026-08-27

### Changed

- GameBindDemo 在 Network 初始化前完成 Localization 加载与当前语言初始化。

## [0.1.2] - 2026-08-27

### Fixed

- 修复 GameBindDemo 覆盖导入或包升级后路径重写遗漏的问题。

## [0.1.1] - 2026-08-20

### Changed

- 更新 GameBindDemo 文档并移除重复场景监听，改由 Framework `0.6.16` 的统一 `SceneRoute` 接管；最低 Framework 依赖同步提升至 `0.6.16`。

## [0.1.0] - 2026-08-18

### Changed

- 将 Framework 最低依赖提升至 `0.6.15`，并同步 Luban `10.1.0`、GameLogin `0.1.8` 与 GameSave `0.1.6` 最低依赖，保证独立安装时解析到同一依赖闭环。

## [0.0.13] - 2026-08-18

### Changed

- 将 Luban 最低依赖提升至 `10.0.7`，并同步提升 GameLogin `0.1.7` 与 GameSave `0.1.5` 最低依赖，保证独立安装时解析到同一依赖闭环。

## [0.0.12] - 2026-08-13

### Breaking

- 移除绑定请求的明文调试开关；绑定通信固定使用标准 Protobuf 与 AES 加密链路。

### Changed

- 将 Framework、GameLogin 与 GameSave 最低依赖同步至本轮发布版本。

## [0.0.11] - 2026-08-06

### Added

- 新增 `QueryBindingAsync(string openid)` 只读查询接口、`BindingQueryCmdName` 配置和 `PbNetBindingQueryReq/Resp` 协议，用于查询指定 OpenID 是否已绑定及对应 UID。
- GameBindDemo 新增绑定状态查询按钮，继续复用现有 OpenID 输入框。
- 新增 `ErrUIDAlreadyBoundOtherOpenID`(10408)，用于区分“当前 UID 已绑定其他 OpenID”与“目标 OpenID 已被占用”。

### Fixed

- `PbNetBindingQueryResp.head` 修正为响应公共头 `PbNetRespHeader`。

### Changed

- `coreVersion` 同步为 `1.0.0`。

## [0.0.10] - 2026-08-04

### Breaking

- 三个 Proto `open_id` 字段统一改为 `openid`，生成属性改为 `Openid`；字段号不变。

### Changed

- Bind/Resolve 接入 Framework 全局身份操作租约，并改为原子提交 UID/OpenID 身份对；QueryConflict 保持只读。
- GameBindDemo 支持显式 UID 登录，并按新 Login 身份语义归一化 UID 与强制新账号参数。
- Framework 与 GameLogin 最低依赖分别提升至 `0.6.5` 与 `0.1.4`。

## [0.0.9] - 2026-08-03

### Breaking

- `BindAsync` 的 `provider` 参数由 `int` 改为 `ThirdLoginProvider`；协议字段仍为 `int32`，调用方改用 `ThirdLoginProvider.Facebook / Google / Apple / Wechat`。

### Fixed

- 移除 GameBind 对游戏运营渠道 `PbNetChannel` 的错误复用，明确 `ThirdLoginProvider` 与 `ChannelType` / `PbNetChannel` 是两套独立契约。

### Changed

- Framework、GameLogin 与 GameSave 最低依赖分别提升至 `0.6.4`、`0.1.3` 与 `0.1.1`。

## [0.0.8] - 2026-08-03

### Changed

- GameBindDemo 同步 Localization 支持语言表与 JSON / Binary 数据格式能力，并将 Framework 最低依赖提升至 `0.6.3`。

## [0.0.7] - 2026-07-31

### Added

- `Bind` 新增只读 `OpenID` 属性，直接反映 `NetService` 的进程内 OpenID 缓存。
- 补充 `ErrAccountNotFound`(10404) 与 `ErrOpenidUIDMismatch`(10407) 绑定错误码及可读日志。

### Changed

- 绑定、冲突查询和裁决的目标 `openid` 只写入业务 Body，请求 Header 仅声明当前身份；Bind/Resolve 成功后按业务结果同步 UID/OpenID。
- 新增账号登录、三方绑定、顶号与存档编排的完整业务流程手册。
- 三个公开方法的 OpenID 参数名统一为 `openid`。

## [0.0.6] - 2026-07-29

### Changed

- 将 Framework、GameLogin 与 GameSave 最低依赖分别提升至 `0.6.0`、`0.1.0` 与 `0.1.0`。
- GameBindDemo 同步启动应用配置网络命令、运行时配置与场景覆盖。

## [0.0.5] - 2026-07-21

### Added

- 新增直接绑定、冲突查询和冲突裁决三类关键行为埋点，覆盖成功、失败与异常结果。
- 绑定成功后更新 `nova_openid`；Resolve 成功后先切换埋点用户 UID，再更新 `nova_openid`。

## [0.0.4] - 2026-07-13

### Changed

- 提升 Framework、UniTask、GameLogin 与 GameSave 的依赖下界，保证独立安装时完整解析到本轮 Unity 6000.5 兼容版本。

## [0.0.3] - 2026-07-13

### Changed

- 将 Nova Framework 的最低依赖版本提升至 `0.5.37`，避免安装时解析到仍使用旧契约的框架版本。

## [0.0.2] - 2026-07-08

### Fixed

- 清理 sample asmdef 克隆残留引用：删除代码未使用的 tga / appsflyer / ad 跨包程序集引用（从 MainDemo 模板克隆时带入，GameBindDemo 实际未调用），避免消费工程未安装这些无关包时编译报 CS0234。
- 补全 sample 依赖声明：package.json dependencies 增加 com.solotopia.nova.framework.kit.network.gamelogin + com.solotopia.nova.framework.kit.network.gamesave（GameBindDemo 的登录/绑定/存档演示实际使用），修复消费工程 import sample 后缺对应程序集的编译失败。

## [0.0.1] - 2026-07-02

### Added

- 初始版本：账号绑定业务网络 Kit，封装绑定、冲突查询、裁决三段协议。
- `Bind` Service：`BindAsync(provider, openId)` 绑定、`QueryConflictAsync(openId)` 冲突查询、`ResolveAsync(openId, choice, verifyCode)` 裁决；`SetDebugMode` 调试覆盖。
- `BindKitConfig`：`BindCmdName` / `BindConflictCmdName` / `BindResolveCmdName` 三协议指令名配置。
- `BindErrorCode`：账号绑定业务错误码常量（ErrKicked=10400 / ErrOpenidAlreadyBound=10401 / ErrBindConflict=10402 / ErrThirdPartyAuthFailed=10403 / ErrBindBusy=10406）。
- proto：`pb_net_bind.proto` 定义 `BindSummary` / `PbNetBindReq` / `PbNetBindResp` / `PbNetBindConflictReq` / `PbNetBindConflictResp` / `PbNetBindResolveReq` / `PbNetBindResolveResp`。
- 文档：`Bind.md` / `BindErrorCode.md` / `BindKitConfig.md` / `INDEX.md`。
