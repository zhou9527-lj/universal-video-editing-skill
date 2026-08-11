---
title: Agent 接管入口
version: 0.1.0
status: released
updated: 2026-08-11
tags:
  - handoff
  - agent
---

# Agent 接管入口

任何接管开发的 Agent 必须先读本页，再读 [[01-产品目标]]、[[02-系统架构]]、[[03-开发规范]] 和最新一条 [[变更日志/2026-08-11-v0.1.0发布|v0.1.0 发布]]。

## 当前状态

- 版本：`v0.1.0` 公开预览版，已发布。
- Skill：中文主用、英文次用，根入口为 `SKILL.md`。
- 核心：`scripts/uve.py`，标准库实现，FFmpeg/ffprobe 为系统依赖。
- 安装：`scripts/install.py`，覆盖 Codex、Claude Code、Gemini CLI、OpenClaw 和通用 Agent Skills。
- 知识门禁：`scripts/check_change_log.py` 与 GitHub Actions。
- 仓库：`https://github.com/zhou9527-lj/universal-video-editing-skill`，MIT，GitHub Release `v0.1.0` 已发布。
- 本机：已安装到 Codex 用户级目录 `C:\Users\Administrator\.codex\skills\universal-video-editing-skill`。

## 已实现能力

- 五种场景预设、三种执行模式。
- 视频、音频、图片素材清单与安全路径校验。
- FFmpeg 缩略图、静音检测、规范化、拼接、BGM ducking、字幕和验收。
- 本地 faster-whisper/Whisper CLI；可选 ElevenLabs、Edge TTS 和 OpenAI 兼容视觉接口。
- 无服务器 HTML 审片页，可下载修改后的剪辑计划。
- 源素材只读、输出隔离、覆盖确认、密钥不落盘。

## 后续重点

- 用真实中文长口播验证“去停顿、选三条高光、9:16 动态字幕”首要验收场景。
- 收集问题后再规划 `v0.2.0`，不要在没有使用证据时扩张功能。

## 已知问题

- `v0.1.0` 的智能选段由 Agent 读取转录和缩略图后修改计划，不内置独立推荐模型。
- 人脸与光标跟踪尚未进入核心渲染器；竖屏首版使用 `cover` 或 `contain`。
- 动态字幕已经按输出时间轴重建，但首版只提供 `social`、`bold`、`clean` 三种基础样式。
- 云供应商接口不在 CI 中真实调用，只做无密钥路径和结构测试。
- 字幕烧录依赖 FFmpeg 的 `subtitles/libass` filter。
- macOS 使用 Homebrew 时，动态字幕烧录需要 `ffmpeg-full`；普通 `ffmpeg` 只支持不依赖 `libass` 的基础流程。

## 接管步骤

1. 运行 `git status --short --branch`，保留用户已有修改。
2. 阅读最新变更记录的“遗留问题”和“下一步”。
3. 运行 `python scripts/uve.py doctor`。
4. 运行 `python -m unittest discover -s tests -v`。
5. 修改前建立或更新当日变更记录；完成后更新本页状态和 `updated`。
6. 运行 `python scripts/check_change_log.py` 和 Skill Creator `quick_validate.py`。

## 关键入口

- Skill 流程：`SKILL.md`
- 执行器：`scripts/uve.py`
- 安装器：`scripts/install.py`
- 计划协议：`references/plan-schema.md`
- 测试：`tests/`
- 发布规范：[[04-测试与发布]]
- 架构决策：[[决策记录/ADR-001-混合执行型架构]]
- 参考与许可证：[[05-参考与许可证]]
