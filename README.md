# Universal Video Editing Skill

[![CI](https://github.com/zhou9527-lj/universal-video-editing-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/zhou9527-lj/universal-video-editing-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

中文主用、英文次用的跨 Agent 自动视频剪辑 Skill。Agent 负责理解叙事和选择内容，Python 与 FFmpeg 负责素材探测、计划校验、确定性渲染和成片验收。

[English quick guide](references/english-guide.md) · [完整 Skill 流程](SKILL.md) · [Agent 接管知识库](knowledge-base/00-Agent接管入口.md)

## 适用场景

- 口播与访谈：去除无意义停顿、重复口误，生成字幕。
- 长视频转短视频：挑选独立高光片段，输出 Shorts、Reels、小红书等 9:16 成片。
- Vlog 与蒙太奇：混合视频、音频、图片，控制镜头变化和音乐节奏。
- 教程与产品演示：保持操作顺序、画面可读性和讲解同步。
- 社媒版本：前三秒钩子、安全区、动态字幕和平台化导出。

支持 `auto`、`review`（默认）、`manual` 三种模式。`review` 会先生成无服务器本地审片页，确认后才渲染。

## 安装

要求 Python 3.9+、FFmpeg 和 ffprobe。字幕转录推荐安装 faster-whisper；GPU 可选。

```bash
git clone https://github.com/zhou9527-lj/universal-video-editing-skill.git
cd universal-video-editing-skill
python scripts/install.py --agent all
```

也可以只安装给一个 Agent：

```bash
python scripts/install.py --agent codex
python scripts/install.py --agent claude
python scripts/install.py --agent gemini
python scripts/install.py --agent openclaw
```

Gemini CLI 和 OpenClaw 还支持原生命令：

```bash
gemini skills install https://github.com/zhou9527-lj/universal-video-editing-skill
openclaw skills install git:zhou9527-lj/universal-video-editing-skill
```

macOS 动态字幕烧录需要带 `libass` 的构建：`brew install ffmpeg-full`。更多目录和升级规则见[安装指南](references/installation.md)。

## 快速工作流

```bash
python scripts/uve.py doctor
python scripts/uve.py init --source "/path/to/media" --preset talking-head --mode review
python scripts/uve.py inventory --project "/path/to/media/edit-output"
python scripts/uve.py analyze --project "/path/to/media/edit-output"
python scripts/uve.py transcribe --project "/path/to/media/edit-output" --provider local
python scripts/uve.py draft-plan --project "/path/to/media/edit-output"
python scripts/uve.py validate --project "/path/to/media/edit-output"
python scripts/uve.py preview --project "/path/to/media/edit-output"
python scripts/uve.py render --project "/path/to/media/edit-output"
python scripts/uve.py verify --project "/path/to/media/edit-output"
```

五种预设：`talking-head`、`long-to-short`、`vlog`、`tutorial`、`social`。

## 安全边界

- 永不修改源素材，产物隔离到 `edit-output/`。
- 默认不覆盖已有成片；覆盖必须明确确认。
- 网络、云 API 和外部素材下载必须明确确认。
- API Key 仅从环境变量读取，不写入计划、日志或仓库。
- 仅处理用户提供或已获许可的素材。

## 项目状态

`v0.1.0` 为预览版。当前智能选段由 Agent 基于转录、静音区间和缩略图完成；人脸/光标跟踪尚未进入核心渲染器，云供应商适配器未在公开 CI 中调用真实付费接口。

项目内的 `knowledge-base/` 是 Obsidian 知识库，记录架构决策、测试发布流程、每次变更和 Agent 接管状态。

## License

[MIT](LICENSE)
