# Changelog

## [Unreleased]

## [0.1.5] - 2026-12-01

### Fixed

- 修复 GoogleSigninDemo 导入说明中的失效链接。现在可从 Package Manager 的 Samples 页签导入示例，并在已安装包的 package.json 中核对示例路径。

## [0.1.4] - 2026-11-18

### Changed

- Google Sign-In 示例的配置导出明确使用 Android、Google 商店和 Debug，更新 Pipify 产物目录，并刷新广告组重试与隐私扩展配置。

## [0.1.3] - 2026-11-13

### Fixed

- GoogleSigninDemo 的八步预加载检查模块结果；Google 登录插件未启用时阻断启动，Android Player 还须确认插件就绪，其他平台保留预览。加载失败时停留启动界面；重试从零进度开始，离开流程后忽略旧任务和旧弹窗回调。

### Changed

- 随包示例在网络配置加载后等待本次启动的同一轮 GM 应用配置，再继续后续步骤；拉取失败、超时或未配置时沿用当前配置，预加载重试不会重复发起拉取。示例需 Framework 0.7.9，安装本包时最低 Framework 依赖同步提升至 0.7.9。

- 完善 Google 登录接入、示例导入和合规材料中的包内链接；消费项目按实际安装包和示例导入目录定位所需资料。

## [0.1.2] - 2026-10-29

### Fixed

- 修复新导入示例在尚未生成平台 DLL 时因必要目录缺失而无法进行 Editor 演示的问题；发布保留生成目录骨架，导入后可重复恢复缺失目录，并保留已有文件。

## [0.1.1] - 2026-10-23

### Changed

- 对齐依赖版本：com.solotopia.nova.framework 0.7.0 → 0.7.3、com.google.external-dependency-manager 1.2.186 → 1.2.190、com.solotopia.nova.framework.kit.network.gamelogin 0.1.8 → 0.1.18、com.solotopia.nova.framework.kit.network.gamebind 0.1.0 → 0.1.9。

- 兼容声明调整为 Unity 6000.4.2f1，配合 Nova Framework 的 Unity 6000.4.x 支持范围。

## [0.1.0] - 2026-10-23

### Changed

- 最低依赖对齐至Nova Framework 0.7.0，与本轮发布的框架及 SDK 接口配套。

### Fixed

- 修复 GoogleSigninDemo APK 流水线的旧输出参数，改用 OutputFolderPath。

### Breaking

- 最低支持 Unity 6000.6.7f1，与 Nova Framework 基线一致。

## [0.0.22] - 2026-10-10

### Fixed

- GoogleSigninDemo 将 YooAsset 内置与缓存目录从 yooasset 统一为 yoo，重新导出配置，保持示例资源路径一致。

## [0.0.21] - 2026-09-18

### Fixed

- WebGL 下保留配置类型所在 Runtime 程序集，避免 Config 资产中的 Google Sign-In 配置产生 Missing types 警告。

## [0.0.20] - 2026-09-04

### Changed

- GoogleSigninDemo 适配 Framework `0.6.26` 的 `IUIManager.OnOpenUIViewFail` 事件；最低 Framework 依赖同步提升至 `0.6.26`。
- Android consumer ProGuard 补充 Google Sign-In 相关类型的保留规则。

## [0.0.19] - 2026-09-02

### Changed

- 为 Google Sign-In 插件补充静态配置类型元数据，并收紧不支持平台的程序集编译边界。

## [0.0.18] - 2026-08-28

### Changed

- GoogleSigninDemo 移除 Launcher Prefab 上重复的 `TextLocalizing` 组件，统一由 Framework Launcher UI 文本渲染链处理。

## [0.0.17] - 2026-08-27

### Changed

- GoogleSigninDemo 在 Network 初始化前完成 Localization 加载与当前语言初始化。

## [0.0.16] - 2026-08-27

### Fixed

- 修复 GoogleSigninDemo 覆盖导入或包升级后路径重写遗漏的问题。

## [0.0.15] - 2026-08-20

### Changed

- GoogleSigninDemo 移除重复场景监听，改由 Framework `0.6.16` 的统一 `SceneRoute` 接管；最低 Framework 依赖同步提升至 `0.6.16`。

## [0.0.14] - 2026-08-18

### Changed

- 将 Framework 与 GameLogin 最低依赖同步至 `0.6.15`、`0.1.8`；GameBind 保持本轮未发布的 `0.1.0` 目标版本。

## [0.0.13] - 2026-08-13

### Changed

- 将 Framework、GameLogin 与 GameBind 最低依赖同步至本轮发布版本。

## [0.0.12] - 2026-08-03

### Changed

- 第三方登录提供方数据改用 `ThirdLoginProvider`；Framework、GameLogin 与 GameBind 最低依赖分别提升至 `0.6.4`、`0.1.3` 与 `0.0.9`。

## [0.0.11] - 2026-08-03

### Changed

- GoogleSigninDemo 同步 Localization 支持语言表与 JSON / Binary 数据格式能力，并将 Framework 最低依赖提升至 `0.6.3`。

## [0.0.10] - 2026-07-31

### Changed

- 将 `GoogleSignInPlugin` 初始化优先级调整为 `60`。

## [0.0.9] - 2026-07-29

### Changed

- 将 Framework、GameLogin 与 GameBind 最低依赖分别提升至 `0.6.0`、`0.1.0` 与 `0.0.6`。
- GoogleSigninDemo 同步启动应用配置网络命令、运行时配置与场景覆盖。

## [0.0.8] - 2026-07-23

### Changed

- 配置面板中的插件名称调整为“Google 登录”，让启用项与业务用途更易辨识。

## [0.0.7] - 2026-07-21

### Changed

- Google 登录成功后发布 `OpenId` 与 `ThirdLoginProvider` 数据，供 TGA 等分析插件自动同步用户属性。
- 将 Nova Framework 最低依赖版本提升至 `0.5.42`。

## [0.0.6] - 2026-07-13

### Changed

- 提升 Framework、GameLogin 与 GameBind 的依赖下界，保证独立安装时完整解析到本轮 Unity 6000.5 兼容版本。

## [0.0.5] - 2026-07-13

### Changed

- 将 Nova Framework 的最低依赖版本提升至 `0.5.37`，避免安装时解析到仍使用旧契约的框架版本。

## [0.0.4] - 2026-07-08

### Fixed

- 清理 sample asmdef 克隆残留引用：删除代码未使用的 gamesave / tga / appsflyer / ad 跨包程序集引用（从 MainDemo 模板克隆时带入，GoogleSigninDemo 实际未调用），避免消费工程未安装这些无关包时编译报 CS0234。
- 补全 sample 依赖声明：package.json dependencies 增加 com.solotopia.nova.framework.kit.network.gamelogin + com.solotopia.nova.framework.kit.network.gamebind（GoogleSigninDemo 的登录/绑定/存档演示实际使用），修复消费工程 import sample 后缺对应程序集的编译失败。

## [0.0.3] - 2026-07-08

### Changed

- 例行发布；物料配置对齐（日常主仓保留真值，发版时自动脱敏为占位后进 npm/github 公开侧）。

## [0.0.2] - 2026-06-30

### Changed

- 依赖对齐：`com.solotopia.nova.framework`→`0.5.32`，修复公网 registry 仅有 0.5.32 而旧声明 0.5.31 缺失导致安装 404 的问题。
- 规整 Runtime 程序集命名空间与文件归位。

## [0.0.1] - 2026-06-19

### Added

- Added initial Google Sign-In SDK package scaffold.
