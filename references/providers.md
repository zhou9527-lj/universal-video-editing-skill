# 可选能力与供应商

## 目录

1. 默认本地能力
2. OpenAI 兼容视觉接口
3. ElevenLabs
4. Microsoft Edge TTS
5. BGM
6. 密钥规则

## 默认本地能力

- FFmpeg/ffprobe：探测、抽帧、静音检测、裁切、规范化、拼接、混音和导出。
- faster-whisper：本地逐词转录；没有 GPU 时使用 CPU。
- Whisper CLI：faster-whisper 不可用时的回退。

基础剪辑不要求任何 API Key。没有转录器时仍可执行手动时间码和纯画面工作流。

## OpenAI 兼容视觉接口

只有用户允许上传缩略图后才运行：

```bash
set UVE_VISION_API_KEY=...
set UVE_VISION_BASE_URL=https://provider.example/v1
set UVE_VISION_MODEL=vision-model
python scripts/uve.py vision --project "/path/to/edit-output"
```

脚本只发送 `analysis/thumbnails/` 中的压缩帧，不发送完整视频。兼容接口必须支持 Chat Completions 风格的图像输入。

## ElevenLabs

可选环境变量：

- `ELEVENLABS_API_KEY`
- `ELEVENLABS_VOICE_ID`

用于云端转录或 TTS 前必须说明将上传音频或文本，并得到用户确认。端点和模型可能变化；出现 4xx 时停止并检查官方文档，不要循环重试。

## Microsoft Edge TTS

安装可选包 `edge-tts` 后，可以生成中文或英文旁白。它需要联网，不是离线能力：

```bash
python scripts/uve.py voiceover --provider edge --text-file narration.txt --output voiceover.mp3
```

## BGM

首版只负责混合用户提供或授权明确的 BGM。不得自动抓取音乐。生成式音乐供应商以后通过适配器加入，不进入核心依赖。

## 密钥规则

1. 只读取环境变量。
2. 日志只显示“已配置/未配置”，不得显示值或前后缀。
3. `.env`、凭据文件、媒体素材和输出目录必须被 Git 忽略。
4. 测试使用模拟响应，不调用付费接口。
