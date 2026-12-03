---
id: ADR-094
title: Windows 上的 Codex 自动反馈钩子使用无窗口解释器
summary: 无窗口运行反馈脚本并保留宿主的标准输出管道
category: workflow
status: accepted
date: 2026-12-03
aliases:
  - ADR-094-codex-hooks-windows-no-console-window
keywords: [Codex, Windows, 自动反馈, 控制台闪窗, pythonw, CREATE_NO_WINDOW]
tags: [adr, nova, framework, workflow]
related:
  - "[[ADR-093-project-local-issue-attribution|ADR-093]]"
---

# ADR-094：Windows 上的 Codex 自动反馈钩子使用无窗口解释器

## 背景

Windows 项目成员在 Codex 桌面端开启自动反馈后，每隔约一两秒就会看到黑色控制台一闪而过。`PostToolUse` 随工具调用频繁触发，放大了这一现象。

框架能控制两处进程启动。原钩子命令调用控制台版 `py` 或 `python`。脚本随后可能启动 Git、PowerShell 或快照检查，授权检查还会启动 `codex.exe app-server`。这些同步子进程此前没有设置 `CREATE_NO_WINDOW`。后台发送进程已有分离启动标志。现场尚未定位实际闪窗来自哪一层。

## 决策

- Windows 自动钩子优先调用 GUI 子系统的 `pyw -3 -B`，找不到时调用 `pythonw -B`。macOS 和 Linux 沿用 `python3 -B`，Windows 终端手动审查仍可使用 `py -3 -B`。
- Windows 的只读命令、快照脚本和授权查询进程使用 `CREATE_NO_WINDOW`。后台发送进程保留 `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` 并合入该标志。
- Codex 通过 stdin 传入事件，并从 stdout 读取钩子的 JSON 回执。保留宿主提供的管道，只有缺少 stdout 或 stderr 时才把对应输出接到空设备。未采用异步启动后立即退出的 wscript/VBS 包装，这种写法无法把脚本的 stdout 回传给等待它的宿主。

## 后果

Windows 命令和反馈脚本的内容摘要都发生变化。升级时，Unity 精确识别 Nova 生成的旧 `py`/`python` 钩子配置，自动迁移为 `pyw`/`pythonw`。成员在 Codex 重新审查并信任更新后的定义。项目自定义或被手动改动的配置保留原样。命令的归属和成员的授权继续按 [[ADR-093-project-local-issue-attribution|ADR-093]] 核对。

框架控制解释器及其子进程。若 Codex 桌面端创建最外层 PowerShell 时分配了控制台，仍可能看到宿主窗口短暂闪现。该窗口的创建由宿主决定。

## 验证依据

核对 `CodexHookHandler` 生成的命令、两份 Python 脚本的所有子进程调用，以及有效 stdout 管道中的 JSON 回执。下一版包含此修复后，由 Windows 项目成员升级并直接在 Codex 开启钩子，正常执行一次工具调用，观察是否闪窗并核对执行回执。操作入口见 [Nova 问题自动反馈](../../../Docs/Onboarding/NOVA_ISSUES.md)。
