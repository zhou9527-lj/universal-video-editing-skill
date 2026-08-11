# 安装

## 通用安装器

在仓库根目录运行：

```bash
python scripts/install.py --agent codex
python scripts/install.py --agent claude
python scripts/install.py --agent gemini
python scripts/install.py --agent openclaw
python scripts/install.py --agent all
```

默认安装到用户级目录。先用 `--dry-run` 查看目标；已存在同名目录时拒绝覆盖，只有明确需要升级时使用 `--force`，旧版本会移动到带时间戳的备份目录。

## 默认目录

| Agent | 用户级 | 工作区级 |
|---|---|---|
| Codex | `~/.codex/skills/` | `.codex/skills/` |
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |
| Gemini CLI | `~/.gemini/skills/` | `.gemini/skills/` |
| OpenClaw | `~/.openclaw/skills/` | `.agents/skills/` |
| 通用 Agent Skills | `~/.agents/skills/` | `.agents/skills/` |

工作区安装增加 `--scope workspace --workspace /path/to/project`。

## 原生命令

Gemini CLI：

```bash
gemini skills install https://github.com/zhou9527-lj/universal-video-editing-skill
```

OpenClaw：

```bash
openclaw skills install git:zhou9527-lj/universal-video-editing-skill
```

Claude Code 可把仓库复制到 `~/.claude/skills/universal-video-editing-skill`。Codex 可使用 `skill-installer` 从 GitHub 仓库根目录安装。

## 运行依赖

- Python 3.9+
- FFmpeg 和 ffprobe
- faster-whisper（字幕和语义剪辑推荐）
- NVIDIA GPU（可选，自动启用 CUDA/NVENC）

macOS 的基础剪辑可使用普通 FFmpeg；动态字幕烧录需要包含 `libass/subtitles` filter 的完整构建，Homebrew 安装命令为 `brew install ffmpeg-full`。
