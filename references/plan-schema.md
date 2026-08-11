# 剪辑计划 Schema

## 目录

1. 顶层字段
2. 输出字段
3. 片段字段
4. 字幕与 BGM
5. 最小示例

## 顶层字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `schema_version` | 字符串 | 当前为 `1.0` |
| `project_id` | 字符串 | 项目标识 |
| `preset` | 字符串 | 五类预设之一 |
| `mode` | 字符串 | `auto`、`review`、`manual` |
| `output` | 对象 | 成片参数 |
| `segments` | 数组 | 按时间顺序排列的片段 |
| `subtitles` | 对象 | 字幕模式和文件 |
| `bgm` | 对象或 null | 背景音乐设置 |

## 输出字段

- `filename`：只能是文件名，不能包含父目录跳转。
- `width`、`height`：64–7680 的整数。
- `fps`：1–120。
- `fit`：`contain` 或 `cover`。
- `video_codec`：首版固定为 `libx264`。
- `audio_codec`：首版固定为 `aac`。

## 片段字段

每个片段必须包含：

- `id`：计划内唯一。
- `source`：相对于素材根目录的路径。
- `kind`：`video`、`audio` 或 `image`。
- `start`：视频/音频入点，图片固定为 0。
- `end`：视频/音频出点；必须大于 `start`。
- `duration`：图片展示时长；视频/音频可省略。
- `speed`：0.25–4.0，默认 1。
- `fit`：可覆盖输出的 `fit`。
- `reason`：Agent 选择该片段的简短理由。

源路径必须位于项目记录的素材目录中。渲染器拒绝绝对外部路径和 `..` 路径穿越。

## 字幕与 BGM

`subtitles.mode` 可为：

- `none`：不输出字幕。
- `soft`：在 MP4 中写入 `mov_text` 字幕轨。
- `burn`：烧录字幕，兼容性最好但需要重新编码。

`subtitles.file` 使用相对于项目目录的路径，也可以设为 `auto`：渲染器会按计划中的源时间码和速度重建输出时间轴字幕；烧录模式生成逐词高亮 ASS，软字幕模式生成 SRT。`bgm.source` 使用相对于素材目录的路径，`volume` 范围 0–1。

## 最小示例

```json
{
  "schema_version": "1.0",
  "project_id": "demo",
  "preset": "long-to-short",
  "mode": "review",
  "output": {
    "filename": "final.mp4",
    "width": 1080,
    "height": 1920,
    "fps": 30,
    "fit": "cover",
    "video_codec": "libx264",
    "audio_codec": "aac"
  },
  "segments": [
    {
      "id": "s001",
      "source": "talk.mp4",
      "kind": "video",
      "start": 12.4,
      "end": 48.2,
      "speed": 1.0,
      "fit": "cover",
      "reason": "完整回答核心问题"
    }
  ],
  "subtitles": {
    "mode": "burn",
    "file": "auto",
    "style": "social"
  },
  "bgm": null
}
```
