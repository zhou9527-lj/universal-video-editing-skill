#!/usr/bin/env python3
"""Deterministic media pipeline for universal-video-editing-skill."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import html
import importlib.util
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


SKILL_ROOT = Path(__file__).resolve().parents[1]
PRESET_DIR = SKILL_ROOT / "assets" / "presets"
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
PRESETS = {"talking-head", "long-to-short", "vlog", "tutorial", "social"}
MODES = {"auto", "review", "manual"}


class UVEError(RuntimeError):
    """Expected user-facing error."""


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def slug(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", value).strip("-").lower()
    return cleaned or "project"


def media_id(relative_path: str) -> str:
    digest = hashlib.sha1(relative_path.encode("utf-8")).hexdigest()[:10]
    return f"m-{digest}"


def json_read(path: Path) -> Dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
    except FileNotFoundError as exc:
        raise UVEError(f"缺少文件：{path}") from exc
    except json.JSONDecodeError as exc:
        raise UVEError(f"JSON 格式错误：{path}: {exc}") from exc
    if not isinstance(value, dict):
        raise UVEError(f"JSON 顶层必须是对象：{path}")
    return value


def json_write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary.replace(path)


def text_write(path: Path, value: str, encoding: str = "utf-8") -> None:
    """Write text with stable newlines on every supported Python version."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding=encoding, newline="\n") as handle:
        handle.write(value)


def configure_console() -> None:
    """Prefer UTF-8 output without failing on redirected streams."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):
                pass


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def run_command(
    command: Sequence[str],
    *,
    check: bool = True,
    capture: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [str(part) for part in command],
        check=False,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode != 0:
        details = (result.stderr or result.stdout or "未知错误").strip()
        raise UVEError(f"命令执行失败（{result.returncode}）：{' '.join(command[:4])}\n{details[-3000:]}")
    return result


def is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def load_project(project_dir: Path) -> Tuple[Path, Dict[str, Any]]:
    project = project_dir.expanduser().resolve()
    data = json_read(project / "project.json")
    source = Path(str(data.get("source_dir", ""))).expanduser().resolve()
    if not source.is_dir():
        raise UVEError(f"素材目录不存在：{source}")
    return project, data


def safe_source_path(source_root: Path, relative: str) -> Path:
    candidate_value = Path(relative)
    if candidate_value.is_absolute() or ".." in candidate_value.parts:
        raise UVEError(f"拒绝素材路径穿越：{relative}")
    candidate = (source_root / candidate_value).resolve()
    if not is_within(candidate, source_root):
        raise UVEError(f"素材必须位于素材目录中：{relative}")
    if not candidate.is_file():
        raise UVEError(f"素材文件不存在：{relative}")
    return candidate


def safe_project_path(project: Path, relative: str, must_exist: bool = True) -> Path:
    candidate_value = Path(relative)
    if candidate_value.is_absolute() or ".." in candidate_value.parts:
        raise UVEError(f"拒绝项目路径穿越：{relative}")
    candidate = (project / candidate_value).resolve()
    if not is_within(candidate, project):
        raise UVEError(f"文件必须位于项目目录中：{relative}")
    if must_exist and not candidate.is_file():
        raise UVEError(f"项目文件不存在：{relative}")
    return candidate


def plan_path(project: Path, value: Optional[str]) -> Path:
    if value is None:
        return project / "plans" / "edit-plan.json"
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = project / candidate
    candidate = candidate.resolve()
    if not is_within(candidate, project):
        raise UVEError("剪辑计划必须位于项目目录中")
    return candidate


def classify(path: Path) -> Optional[str]:
    extension = path.suffix.lower()
    if extension in VIDEO_EXTENSIONS:
        return "video"
    if extension in AUDIO_EXTENSIONS:
        return "audio"
    if extension in IMAGE_EXTENSIONS:
        return "image"
    return None


def ffprobe(path: Path) -> Dict[str, Any]:
    if not command_exists("ffprobe"):
        raise UVEError("未找到 ffprobe，请先安装 FFmpeg")
    result = run_command(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ]
    )
    try:
        return json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise UVEError(f"ffprobe 返回了无效 JSON：{path}") from exc


def numeric(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def probe_summary(path: Path, kind: str) -> Dict[str, Any]:
    raw = ffprobe(path)
    streams = raw.get("streams", [])
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
    duration = numeric(raw.get("format", {}).get("duration"), 0.0)
    if duration <= 0:
        for stream in streams:
            duration = max(duration, numeric(stream.get("duration"), 0.0))
    if kind == "image":
        duration = 0.0
    return {
        "duration": round(duration, 3),
        "width": int(numeric((video or {}).get("width"), 0)),
        "height": int(numeric((video or {}).get("height"), 0)),
        "video_codec": (video or {}).get("codec_name"),
        "audio_codec": (audio or {}).get("codec_name"),
        "has_video": video is not None,
        "has_audio": audio is not None,
        "format": raw.get("format", {}).get("format_name"),
    }


def load_preset(name: str) -> Dict[str, Any]:
    if name not in PRESETS:
        raise UVEError(f"未知预设：{name}")
    return json_read(PRESET_DIR / f"{name}.json")


def cmd_doctor(_: argparse.Namespace) -> int:
    ffmpeg_ok = command_exists("ffmpeg")
    ffprobe_ok = command_exists("ffprobe")
    encoders = ""
    filters = ""
    if ffmpeg_ok:
        encoders = run_command(["ffmpeg", "-hide_banner", "-encoders"], check=False).stdout or ""
        filters = run_command(["ffmpeg", "-hide_banner", "-filters"], check=False).stdout or ""
    result = {
        "python": {
            "version": ".".join(str(part) for part in sys.version_info[:3]),
            "supported": sys.version_info >= (3, 9),
        },
        "ffmpeg": ffmpeg_ok,
        "ffprobe": ffprobe_ok,
        "libass_subtitles_filter": " subtitles " in filters,
        "nvenc": "h264_nvenc" in encoders,
        "faster_whisper": importlib.util.find_spec("faster_whisper") is not None,
        "whisper_cli": command_exists("whisper"),
        "edge_tts": command_exists("edge-tts") or importlib.util.find_spec("edge_tts") is not None,
        "vision_api_configured": bool(os.getenv("UVE_VISION_API_KEY")),
        "elevenlabs_configured": bool(os.getenv("ELEVENLABS_API_KEY")),
    }
    result["core_ready"] = bool(result["python"]["supported"] and ffmpeg_ok and ffprobe_ok)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["core_ready"] else 1


def cmd_init(args: argparse.Namespace) -> int:
    source = Path(args.source).expanduser().resolve()
    if not source.is_dir():
        raise UVEError(f"素材目录不存在：{source}")
    preset = load_preset(args.preset)
    output = Path(args.output).expanduser().resolve() if args.output else source / "edit-output"
    project_file = output / "project.json"
    if project_file.exists():
        if not args.resume:
            raise UVEError(f"项目已存在：{output}；继续使用请添加 --resume")
        print(str(output))
        return 0
    if output.exists() and any(output.iterdir()):
        raise UVEError(f"输出目录非空，拒绝接管：{output}")
    for child in ("analysis", "plans", "preview", "renders", "verify", "work", "logs"):
        (output / child).mkdir(parents=True, exist_ok=True)
    project_id = f"{slug(source.name)}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    project = {
        "schema_version": "1.0",
        "project_id": project_id,
        "source_dir": str(source),
        "project_dir": str(output.resolve()),
        "preset": args.preset,
        "mode": args.mode,
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "status": "initialized",
        "preset_config": preset,
    }
    json_write(project_file, project)
    text_write(
        output / "project.md",
        "# 剪辑项目\n\n"
        f"- 项目：`{project_id}`\n"
        f"- 预设：`{args.preset}`\n"
        f"- 模式：`{args.mode}`\n"
        "- 当前状态：已初始化\n\n"
        "## 决策记录\n\n- 待填写。\n",
    )
    print(str(output))
    return 0


def scan_media(source: Path, project: Path) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for path in sorted(source.rglob("*"), key=lambda value: str(value).lower()):
        if not path.is_file() or is_within(path, project):
            continue
        kind = classify(path)
        if kind is None:
            continue
        relative = path.relative_to(source).as_posix()
        item: Dict[str, Any] = {
            "id": media_id(relative),
            "source": relative,
            "kind": kind,
            "size_bytes": path.stat().st_size,
            "status": "ok",
        }
        try:
            item.update(probe_summary(path, kind))
        except UVEError as exc:
            item["status"] = "error"
            item["error"] = str(exc)
        items.append(item)
    return items


def cmd_inventory(args: argparse.Namespace) -> int:
    project, data = load_project(Path(args.project))
    source = Path(data["source_dir"])
    items = scan_media(source, project)
    inventory = {
        "schema_version": "1.0",
        "generated_at": utc_now(),
        "source_dir": str(source),
        "items": items,
        "counts": {
            "total": len(items),
            "video": sum(item["kind"] == "video" for item in items),
            "audio": sum(item["kind"] == "audio" for item in items),
            "image": sum(item["kind"] == "image" for item in items),
            "error": sum(item["status"] != "ok" for item in items),
        },
    }
    json_write(project / "analysis" / "inventory.json", inventory)
    print(json.dumps(inventory["counts"], ensure_ascii=False))
    return 0 if items else 2


SILENCE_START = re.compile(r"silence_start:\s*([0-9.]+)")
SILENCE_END = re.compile(r"silence_end:\s*([0-9.]+).*?silence_duration:\s*([0-9.]+)")


def detect_silence(path: Path, threshold: float, minimum: float) -> List[Dict[str, float]]:
    result = run_command(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(path),
            "-af",
            f"silencedetect=noise={threshold}dB:d={minimum}",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )
    text = (result.stderr or "") + "\n" + (result.stdout or "")
    starts = [numeric(match.group(1)) for match in SILENCE_START.finditer(text)]
    ends = [(numeric(match.group(1)), numeric(match.group(2))) for match in SILENCE_END.finditer(text)]
    intervals: List[Dict[str, float]] = []
    for index, (end, duration) in enumerate(ends):
        start = starts[index] if index < len(starts) else max(0.0, end - duration)
        intervals.append({"start": round(start, 3), "end": round(end, 3), "duration": round(duration, 3)})
    return intervals


def extract_thumbnail(path: Path, output: Path, duration: float) -> None:
    timestamp = max(0.0, min(duration * 0.5, max(0.0, duration - 0.05))) if duration else 0.0
    output.parent.mkdir(parents=True, exist_ok=True)
    run_command(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{timestamp:.3f}",
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-vf",
            "scale=480:-2",
            str(output),
        ]
    )


def cmd_analyze(args: argparse.Namespace) -> int:
    project, data = load_project(Path(args.project))
    source = Path(data["source_dir"])
    inventory_path = project / "analysis" / "inventory.json"
    if not inventory_path.exists():
        cmd_inventory(argparse.Namespace(project=str(project)))
    inventory = json_read(inventory_path)
    silence: Dict[str, Any] = {"generated_at": utc_now(), "threshold_db": args.threshold, "items": {}}
    thumbnail_dir = project / "analysis" / "thumbnails"
    for item in inventory.get("items", []):
        if item.get("status") != "ok":
            continue
        path = safe_source_path(source, str(item["source"]))
        if item.get("kind") in {"video", "image"}:
            extract_thumbnail(path, thumbnail_dir / f"{item['id']}.jpg", numeric(item.get("duration")))
        if item.get("has_audio"):
            silence["items"][item["id"]] = {
                "source": item["source"],
                "intervals": detect_silence(path, args.threshold, args.minimum),
            }
    json_write(project / "analysis" / "silence.json", silence)
    print(json.dumps({"analyzed": len(inventory.get("items", [])), "thumbnail_dir": str(thumbnail_dir)}, ensure_ascii=False))
    return 0


def srt_time(seconds: float) -> str:
    milliseconds = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def write_srt(path: Path, segments: Iterable[Dict[str, Any]]) -> None:
    lines: List[str] = []
    for index, segment in enumerate(segments, start=1):
        start = numeric(segment.get("start"))
        end = max(start + 0.05, numeric(segment.get("end"), start + 0.05))
        text = str(segment.get("text", "")).strip()
        if not text:
            continue
        lines.extend([str(index), f"{srt_time(start)} --> {srt_time(end)}", text, ""])
    text_write(path, "\n".join(lines))


def ass_time(seconds: float) -> str:
    centiseconds = max(0, int(round(seconds * 100)))
    hours, remainder = divmod(centiseconds, 360_000)
    minutes, remainder = divmod(remainder, 6_000)
    whole_seconds, centis = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{whole_seconds:02d}.{centis:02d}"


def ass_escape(value: str) -> str:
    return value.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def write_ass(path: Path, segments: Iterable[Dict[str, Any]], width: int, height: int, style: str = "social") -> None:
    sizes = {"social": 72, "bold": 82, "clean": 58}
    font_size = sizes.get(style, sizes["social"])
    margin_v = max(36, int(height * 0.08))
    outline = 5 if style in {"social", "bold"} else 3
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Sans,{font_size},&H00FFFFFF,&H0000D7FF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},1,2,70,70,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: List[str] = []
    highlight = r"{\c&H0000D7FF&\b1}"
    reset = r"{\rCaption}"
    for segment in segments:
        segment_start = numeric(segment.get("start"))
        segment_end = max(segment_start + 0.05, numeric(segment.get("end"), segment_start + 0.05))
        words = [word for word in segment.get("words", []) if str(word.get("text", ""))]
        usable_words = [word for word in words if numeric(word.get("end")) > numeric(word.get("start"))]
        if usable_words:
            for index, word in enumerate(usable_words):
                start = max(segment_start, numeric(word.get("start")))
                next_start = numeric(usable_words[index + 1].get("start")) if index + 1 < len(usable_words) else segment_end
                end = min(segment_end, max(numeric(word.get("end")), next_start, start + 0.05))
                phrase_parts: List[str] = []
                for word_index, phrase_word in enumerate(usable_words):
                    value = ass_escape(str(phrase_word.get("text", "")))
                    phrase_parts.append(f"{highlight}{value}{reset}" if word_index == index else value)
                text_value = "".join(phrase_parts).strip()
                if text_value:
                    events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Caption,,0,0,0,,{text_value}")
        else:
            text_value = ass_escape(str(segment.get("text", "")).strip())
            if text_value:
                events.append(f"Dialogue: 0,{ass_time(segment_start)},{ass_time(segment_end)},Caption,,0,0,0,,{{\\fad(80,80)}}{text_value}")
    text_write(path, header + "\n".join(events) + "\n", encoding="utf-8-sig")


def transcribe_faster_whisper(path: Path, model_name: str, language: Optional[str], device: str) -> Dict[str, Any]:
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as exc:
        raise UVEError("未安装 faster-whisper") from exc
    actual_device = device
    compute_type = "int8" if device == "cpu" else "default"
    model = WhisperModel(model_name, device=actual_device, compute_type=compute_type)
    raw_segments, info = model.transcribe(str(path), language=language, word_timestamps=True, vad_filter=True)
    segments: List[Dict[str, Any]] = []
    for segment in raw_segments:
        words = [
            {"start": round(numeric(word.start), 3), "end": round(numeric(word.end), 3), "text": word.word}
            for word in (segment.words or [])
        ]
        segments.append(
            {
                "start": round(numeric(segment.start), 3),
                "end": round(numeric(segment.end), 3),
                "text": segment.text.strip(),
                "words": words,
            }
        )
    return {"provider": "faster-whisper", "language": getattr(info, "language", language), "segments": segments}


def transcribe_whisper_cli(path: Path, model_name: str, language: Optional[str]) -> Dict[str, Any]:
    if not command_exists("whisper"):
        raise UVEError("未找到 Whisper CLI")
    with tempfile.TemporaryDirectory(prefix="uve-whisper-") as temp_value:
        command = [
            "whisper",
            str(path),
            "--model",
            model_name,
            "--output_format",
            "json",
            "--output_dir",
            temp_value,
            "--word_timestamps",
            "True",
        ]
        if language:
            command.extend(["--language", language])
        run_command(command)
        result_path = Path(temp_value) / f"{path.stem}.json"
        result = json_read(result_path)
    segments = [
        {
            "start": round(numeric(item.get("start")), 3),
            "end": round(numeric(item.get("end")), 3),
            "text": str(item.get("text", "")).strip(),
            "words": item.get("words", []),
        }
        for item in result.get("segments", [])
    ]
    return {"provider": "whisper-cli", "language": result.get("language", language), "segments": segments}


def multipart_body(fields: Dict[str, str], file_field: str, path: Path) -> Tuple[bytes, str]:
    boundary = f"uve-{hashlib.sha256(os.urandom(16)).hexdigest()}"
    chunks: List[bytes] = []
    for key, value in fields.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode(),
                value.encode("utf-8"),
                b"\r\n",
            ]
        )
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    chunks.extend(
        [
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{file_field}"; filename="{path.name}"\r\n'.encode("utf-8"),
            f"Content-Type: {mime}\r\n\r\n".encode(),
            path.read_bytes(),
            b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
    )
    return b"".join(chunks), boundary


def transcribe_elevenlabs(path: Path, language: Optional[str]) -> Dict[str, Any]:
    key = os.getenv("ELEVENLABS_API_KEY")
    if not key:
        raise UVEError("未配置 ELEVENLABS_API_KEY")
    fields = {"model_id": "scribe_v1", "tag_audio_events": "true", "diarize": "true"}
    if language:
        fields["language_code"] = language
    body, boundary = multipart_body(fields, "file", path)
    request = urllib.request.Request(
        "https://api.elevenlabs.io/v1/speech-to-text",
        data=body,
        headers={"xi-api-key": key, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise UVEError(f"ElevenLabs 转录失败：HTTP {exc.code}") from exc
    words = payload.get("words", [])
    segments: List[Dict[str, Any]] = []
    current: List[Dict[str, Any]] = []
    for word in words:
        if word.get("type") not in {"word", "spacing", None}:
            continue
        current.append({"start": numeric(word.get("start")), "end": numeric(word.get("end")), "text": word.get("text", "")})
        if str(word.get("text", "")).rstrip().endswith(("。", "！", "？", ".", "!", "?")):
            text = "".join(str(item["text"]) for item in current).strip()
            segments.append({"start": current[0]["start"], "end": current[-1]["end"], "text": text, "words": current})
            current = []
    if current:
        segments.append(
            {
                "start": current[0]["start"],
                "end": current[-1]["end"],
                "text": "".join(str(item["text"]) for item in current).strip(),
                "words": current,
            }
        )
    return {"provider": "elevenlabs", "language": payload.get("language_code", language), "segments": segments}


def cmd_transcribe(args: argparse.Namespace) -> int:
    project, data = load_project(Path(args.project))
    source = Path(data["source_dir"])
    inventory = json_read(project / "analysis" / "inventory.json")
    transcript_dir = project / "analysis" / "transcripts"
    index: Dict[str, Any] = {"generated_at": utc_now(), "provider": args.provider, "items": []}
    for item in inventory.get("items", []):
        if item.get("status") != "ok" or not item.get("has_audio"):
            continue
        source_path = safe_source_path(source, str(item["source"]))
        if args.provider == "elevenlabs":
            if not args.confirm_upload:
                raise UVEError("使用云端转录必须传入 --confirm-upload")
            transcript = transcribe_elevenlabs(source_path, args.language)
        elif importlib.util.find_spec("faster_whisper") is not None:
            transcript = transcribe_faster_whisper(source_path, args.model, args.language, args.device)
        else:
            transcript = transcribe_whisper_cli(source_path, args.model, args.language)
        transcript.update({"source": item["source"], "media_id": item["id"], "generated_at": utc_now()})
        json_path = transcript_dir / f"{item['id']}.json"
        srt_path = transcript_dir / f"{item['id']}.srt"
        ass_path = transcript_dir / f"{item['id']}.ass"
        json_write(json_path, transcript)
        write_srt(srt_path, transcript["segments"])
        write_ass(ass_path, transcript["segments"], 1080, 1920, "social")
        index["items"].append(
            {
                "media_id": item["id"],
                "source": item["source"],
                "json": json_path.relative_to(project).as_posix(),
                "srt": srt_path.relative_to(project).as_posix(),
                "ass": ass_path.relative_to(project).as_posix(),
                "segments": len(transcript["segments"]),
            }
        )
    json_write(transcript_dir / "index.json", index)
    print(json.dumps({"transcribed": len(index["items"]), "provider": args.provider}, ensure_ascii=False))
    return 0


def cmd_vision(args: argparse.Namespace) -> int:
    if not args.confirm_upload:
        raise UVEError("上传缩略图前必须传入 --confirm-upload")
    key = os.getenv("UVE_VISION_API_KEY")
    base_url = os.getenv("UVE_VISION_BASE_URL", "").rstrip("/")
    model = os.getenv("UVE_VISION_MODEL", "")
    if not key or not base_url or not model:
        raise UVEError("需要配置 UVE_VISION_API_KEY、UVE_VISION_BASE_URL 和 UVE_VISION_MODEL")
    project, _ = load_project(Path(args.project))
    thumbnails = sorted((project / "analysis" / "thumbnails").glob("*.jpg"))[: args.limit]
    results: List[Dict[str, Any]] = []
    for path in thumbnails:
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        payload = {
            "model": model,
            "temperature": 0.1,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "用简洁 JSON 描述画面主体、景别、动作、画面质量、可能用途和风险。不要推断敏感属性。",
                        },
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}},
                    ],
                }
            ],
        }
        request = urllib.request.Request(
            f"{base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                response_data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise UVEError(f"视觉接口失败：HTTP {exc.code}") from exc
        content = response_data.get("choices", [{}])[0].get("message", {}).get("content", "")
        results.append({"media_id": path.stem, "thumbnail": path.name, "analysis": content})
    output = {"generated_at": utc_now(), "model": model, "items": results}
    json_write(project / "analysis" / "vision.json", output)
    print(json.dumps({"analyzed": len(results), "model": model}, ensure_ascii=False))
    return 0


def cmd_voiceover(args: argparse.Namespace) -> int:
    if not args.confirm_network:
        raise UVEError("联网 TTS 必须传入 --confirm-network")
    text_value = args.text
    if args.text_file:
        text_value = Path(args.text_file).expanduser().read_text(encoding="utf-8")
    if not text_value or not text_value.strip():
        raise UVEError("旁白文本为空")
    output = Path(args.output).expanduser().resolve()
    if output.exists() and not args.overwrite:
        raise UVEError(f"输出已存在：{output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.provider == "edge":
        executable = shutil.which("edge-tts")
        command = [executable, "--text", text_value, "--voice", args.voice, "--write-media", str(output)] if executable else [sys.executable, "-m", "edge_tts", "--text", text_value, "--voice", args.voice, "--write-media", str(output)]
        run_command(command)
    else:
        key = os.getenv("ELEVENLABS_API_KEY")
        voice_id = args.voice_id or os.getenv("ELEVENLABS_VOICE_ID")
        if not key or not voice_id:
            raise UVEError("ElevenLabs TTS 需要 ELEVENLABS_API_KEY 和 voice id")
        payload = json.dumps({"text": text_value, "model_id": "eleven_multilingual_v2"}).encode("utf-8")
        request = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
            data=payload,
            headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                output.write_bytes(response.read())
        except urllib.error.HTTPError as exc:
            raise UVEError(f"ElevenLabs TTS 失败：HTTP {exc.code}") from exc
    print(str(output))
    return 0


def draft_segments(items: List[Dict[str, Any]], preset: Dict[str, Any]) -> List[Dict[str, Any]]:
    good = [item for item in items if item.get("status") == "ok"]
    target = numeric(preset.get("target_duration"), 60.0)
    segments: List[Dict[str, Any]] = []
    elapsed = 0.0
    if preset["name"] == "vlog":
        candidates = [item for item in good if item.get("kind") in {"video", "image"}]
    else:
        videos = [item for item in good if item.get("kind") == "video"]
        candidates = videos[:1] if videos else good[:1]
    for index, item in enumerate(candidates, start=1):
        remaining = max(0.0, target - elapsed)
        if remaining <= 0:
            break
        kind = item["kind"]
        segment: Dict[str, Any] = {
            "id": f"s{index:03d}",
            "source": item["source"],
            "kind": kind,
            "speed": 1.0,
            "fit": preset["output"]["fit"],
            "reason": "草案片段，需由 Agent 根据分析结果复核",
        }
        if kind == "image":
            duration = min(3.0, remaining)
            segment.update({"start": 0.0, "end": 0.0, "duration": duration})
        else:
            available = numeric(item.get("duration"), remaining)
            duration = min(available, remaining, 5.0 if preset["name"] == "vlog" else target)
            segment.update({"start": 0.0, "end": round(duration, 3)})
        elapsed += duration
        segments.append(segment)
    return segments


def cmd_draft_plan(args: argparse.Namespace) -> int:
    project, data = load_project(Path(args.project))
    inventory = json_read(project / "analysis" / "inventory.json")
    preset = load_preset(data["preset"])
    output_path = plan_path(project, args.plan)
    if output_path.exists() and not args.overwrite:
        raise UVEError(f"计划已存在：{output_path}")
    segments = draft_segments(inventory.get("items", []), preset)
    if not segments:
        raise UVEError("没有可用于建立计划的素材")
    subtitle_file = None
    transcript_index_path = project / "analysis" / "transcripts" / "index.json"
    if transcript_index_path.exists():
        transcript_index = json_read(transcript_index_path)
        first_source = segments[0]["source"]
        transcript_item = next((item for item in transcript_index.get("items", []) if item.get("source") == first_source), None)
        subtitle_file = "auto" if transcript_item else None
    subtitle_mode = preset.get("subtitle_mode", "none") if subtitle_file else "none"
    plan = {
        "schema_version": "1.0",
        "project_id": data["project_id"],
        "preset": data["preset"],
        "mode": data["mode"],
        "created_at": utc_now(),
        "output": {
            "filename": "final.mp4",
            "width": preset["output"]["width"],
            "height": preset["output"]["height"],
            "fps": preset["output"]["fps"],
            "fit": preset["output"]["fit"],
            "video_codec": "libx264",
            "audio_codec": "aac",
        },
        "segments": segments,
        "subtitles": {"mode": subtitle_mode, "file": subtitle_file, "style": "social"},
        "bgm": None,
        "assumptions": ["这是机械草案；渲染前必须由 Agent 根据转录、静音和缩略图复核。"],
    }
    json_write(output_path, plan)
    print(str(output_path))
    return 0


def validate_plan_data(plan: Dict[str, Any], project: Path, project_data: Dict[str, Any]) -> Dict[str, List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    source_root = Path(project_data["source_dir"])
    if plan.get("schema_version") != "1.0":
        errors.append("schema_version 必须为 1.0")
    if plan.get("preset") not in PRESETS:
        errors.append("preset 无效")
    if plan.get("mode") not in MODES:
        errors.append("mode 无效")
    output = plan.get("output")
    if not isinstance(output, dict):
        errors.append("output 必须是对象")
        output = {}
    filename = str(output.get("filename", ""))
    if not filename or Path(filename).name != filename or Path(filename).suffix.lower() != ".mp4":
        errors.append("output.filename 必须是无路径的 .mp4 文件名")
    for key, lower, upper in (("width", 64, 7680), ("height", 64, 7680), ("fps", 1, 120)):
        value = numeric(output.get(key), -1)
        if not lower <= value <= upper:
            errors.append(f"output.{key} 超出范围")
    if output.get("fit") not in {"contain", "cover"}:
        errors.append("output.fit 必须为 contain 或 cover")
    if output.get("video_codec") != "libx264" or output.get("audio_codec") != "aac":
        errors.append("首版只支持 libx264 + aac")
    segments = plan.get("segments")
    if not isinstance(segments, list) or not segments:
        errors.append("segments 必须是非空数组")
        segments = []
    seen: set[str] = set()
    for index, segment in enumerate(segments):
        prefix = f"segments[{index}]"
        if not isinstance(segment, dict):
            errors.append(f"{prefix} 必须是对象")
            continue
        segment_id = str(segment.get("id", ""))
        if not segment_id or segment_id in seen:
            errors.append(f"{prefix}.id 缺失或重复")
        seen.add(segment_id)
        kind = segment.get("kind")
        if kind not in {"video", "audio", "image"}:
            errors.append(f"{prefix}.kind 无效")
        try:
            source_path = safe_source_path(source_root, str(segment.get("source", "")))
            actual_kind = classify(source_path)
            if actual_kind != kind:
                errors.append(f"{prefix}.kind 与文件类型不一致")
            if kind in {"video", "audio"}:
                start = numeric(segment.get("start"), -1)
                end = numeric(segment.get("end"), -1)
                if start < 0 or end <= start:
                    errors.append(f"{prefix} 时间范围无效")
                else:
                    duration = probe_summary(source_path, str(kind)).get("duration", 0)
                    if duration and end > numeric(duration) + 0.1:
                        errors.append(f"{prefix}.end 超过素材时长")
            elif kind == "image" and numeric(segment.get("duration"), -1) <= 0:
                errors.append(f"{prefix}.duration 必须大于 0")
        except UVEError as exc:
            errors.append(f"{prefix}.source：{exc}")
        speed = numeric(segment.get("speed", 1.0), -1)
        if not 0.25 <= speed <= 4.0:
            errors.append(f"{prefix}.speed 必须在 0.25–4.0")
        if segment.get("fit", output.get("fit")) not in {"contain", "cover"}:
            errors.append(f"{prefix}.fit 无效")
        if not str(segment.get("reason", "")).strip():
            warnings.append(f"{prefix}.reason 为空")
    subtitles = plan.get("subtitles") or {"mode": "none"}
    if not isinstance(subtitles, dict) or subtitles.get("mode") not in {"none", "soft", "burn"}:
        errors.append("subtitles.mode 无效")
    elif subtitles.get("mode") != "none":
        if subtitles.get("file") == "auto":
            if not (project / "analysis" / "transcripts" / "index.json").is_file():
                errors.append("subtitles.file=auto 需要已有转录索引")
        else:
            try:
                safe_project_path(project, str(subtitles.get("file", "")))
            except UVEError as exc:
                errors.append(f"subtitles.file：{exc}")
    bgm = plan.get("bgm")
    if bgm is not None:
        if not isinstance(bgm, dict):
            errors.append("bgm 必须是对象或 null")
        else:
            try:
                safe_source_path(source_root, str(bgm.get("source", "")))
            except UVEError as exc:
                errors.append(f"bgm.source：{exc}")
            if not 0 <= numeric(bgm.get("volume"), -1) <= 1:
                errors.append("bgm.volume 必须在 0–1")
    if plan.get("mode") == "review":
        warnings.append("review 模式需要用户确认审片页后才能渲染")
    return {"errors": errors, "warnings": warnings}


def cmd_validate(args: argparse.Namespace) -> int:
    project, data = load_project(Path(args.project))
    path = plan_path(project, args.plan)
    plan = json_read(path)
    report = validate_plan_data(plan, project, data)
    report.update({"plan": str(path), "validated_at": utc_now()})
    json_write(project / "logs" / "validation.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["errors"] else 0


def preview_document(project: Path, plan: Dict[str, Any], inventory: Dict[str, Any]) -> str:
    inventory_by_source = {item["source"]: item for item in inventory.get("items", [])}
    rows: List[str] = []
    for index, segment in enumerate(plan.get("segments", [])):
        item = inventory_by_source.get(segment.get("source"), {})
        thumbnail = f"../analysis/thumbnails/{item.get('id')}.jpg" if item.get("id") else ""
        image = f'<img src="{html.escape(thumbnail)}" alt="thumbnail">' if thumbnail else ""
        rows.append(
            "<tr>"
            f"<td>{index + 1}</td><td>{image}</td>"
            f"<td>{html.escape(str(segment.get('source', '')))}</td>"
            f'<td><input data-index="{index}" data-key="start" type="number" step="0.01" value="{numeric(segment.get("start"))}"></td>'
            f'<td><input data-index="{index}" data-key="end" type="number" step="0.01" value="{numeric(segment.get("end"))}"></td>'
            f'<td><input data-index="{index}" data-key="reason" value="{html.escape(str(segment.get("reason", "")))}"></td>'
            "</tr>"
        )
    embedded = json.dumps(plan, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>通用自动视频剪辑 · 审片</title>
<style>
:root{{--bg:#101318;--panel:#181d24;--text:#eef2f7;--muted:#9ca9b8;--accent:#35c4a0;--line:#2a333f}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,sans-serif}}
main{{max-width:1200px;margin:auto;padding:28px}}h1{{margin:0 0 8px}}p{{color:var(--muted)}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px;margin:18px 0;overflow:auto}}
table{{width:100%;border-collapse:collapse;min-width:900px}}th,td{{border-bottom:1px solid var(--line);padding:10px;text-align:left}}
img{{width:150px;max-height:90px;object-fit:cover;border-radius:8px}}input{{width:100%;min-width:90px;background:#0e1116;color:var(--text);border:1px solid var(--line);border-radius:7px;padding:8px}}
button{{background:var(--accent);color:#06251d;border:0;border-radius:9px;padding:10px 16px;font-weight:700;cursor:pointer}}
code{{color:#81e6cc}}
</style></head><body><main>
<h1>剪辑方案审片</h1><p>项目 <code>{html.escape(str(plan.get('project_id', '')))}</code> · 预设 <code>{html.escape(str(plan.get('preset', '')))}</code> · 模式 <code>{html.escape(str(plan.get('mode', '')))}</code></p>
<div class="card"><strong>输出</strong>：{numeric(plan.get('output', {}).get('width')):.0f}×{numeric(plan.get('output', {}).get('height')):.0f}，{numeric(plan.get('output', {}).get('fps')):.0f} fps，文件 {html.escape(str(plan.get('output', {}).get('filename', '')))}</div>
<div class="card"><table><thead><tr><th>#</th><th>画面</th><th>素材</th><th>入点</th><th>出点</th><th>选择理由</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<button id="download">下载修改后的 edit-plan.json</button>
<p>下载后用该文件替换项目中的 <code>plans/edit-plan.json</code>，再次运行 validate。此页面不会直接写入磁盘。</p>
<script>const plan={embedded};document.querySelectorAll('input').forEach(el=>el.addEventListener('input',()=>{{const i=Number(el.dataset.index),k=el.dataset.key;plan.segments[i][k]=(k==='reason'?el.value:Number(el.value));}}));document.getElementById('download').onclick=()=>{{const blob=new Blob([JSON.stringify(plan,null,2)+'\\n'],{{type:'application/json'}});const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='edit-plan.json';a.click();URL.revokeObjectURL(a.href);}};</script>
</main></body></html>"""


def cmd_preview(args: argparse.Namespace) -> int:
    project, _ = load_project(Path(args.project))
    plan = json_read(plan_path(project, args.plan))
    inventory = json_read(project / "analysis" / "inventory.json")
    output = project / "preview" / "index.html"
    text_write(output, preview_document(project, plan, inventory))
    print(str(output))
    return 0


def video_filter(width: int, height: int, fps: int, fit: str) -> str:
    if fit == "cover":
        resize = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    else:
        resize = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black"
    return f"{resize},setsar=1,fps={fps}"


def atempo_chain(speed: float) -> str:
    values: List[float] = []
    remaining = speed
    while remaining > 2.0:
        values.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        values.append(0.5)
        remaining /= 0.5
    values.append(remaining)
    return ",".join(f"atempo={value:.6f}" for value in values)


def normalize_segment(
    segment: Dict[str, Any],
    source_root: Path,
    output: Path,
    width: int,
    height: int,
    fps: int,
    default_fit: str,
) -> float:
    source = safe_source_path(source_root, str(segment["source"]))
    kind = str(segment["kind"])
    speed = numeric(segment.get("speed"), 1.0)
    fit = str(segment.get("fit", default_fit))
    vf = video_filter(width, height, fps, fit)
    output.parent.mkdir(parents=True, exist_ok=True)
    common = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-shortest"]
    if kind == "image":
        duration = numeric(segment["duration"])
        command = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-loop", "1", "-t", f"{duration:.3f}", "-i", str(source),
            "-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-filter_complex", f"[0:v]{vf}[v];[1:a]anull[a]", "-map", "[v]", "-map", "[a]",
        ] + common + [str(output)]
        run_command(command)
        return duration
    start = numeric(segment["start"])
    end = numeric(segment["end"])
    input_duration = end - start
    output_duration = input_duration / speed
    summary = probe_summary(source, kind)
    if kind == "video":
        command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{input_duration:.3f}", "-i", str(source)]
        if summary.get("has_audio"):
            filter_graph = f"[0:v]{vf},setpts=(PTS-STARTPTS)/{speed:.6f}[v];[0:a]{atempo_chain(speed)}[a]"
        else:
            command.extend(["-f", "lavfi", "-t", f"{output_duration:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
            filter_graph = f"[0:v]{vf},setpts=(PTS-STARTPTS)/{speed:.6f}[v];[1:a]anull[a]"
        command.extend(["-filter_complex", filter_graph, "-map", "[v]", "-map", "[a]"])
    else:
        command = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-t", f"{output_duration:.3f}", "-i", f"color=c=black:s={width}x{height}:r={fps}",
            "-ss", f"{start:.3f}", "-t", f"{input_duration:.3f}", "-i", str(source),
            "-filter_complex", f"[0:v]setsar=1[v];[1:a]{atempo_chain(speed)}[a]", "-map", "[v]", "-map", "[a]",
        ]
    run_command(command + common + [str(output)])
    return output_duration


def concat_quote(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "'\\''")


def subtitle_filter_path(path: Path) -> str:
    value = path.resolve().as_posix().replace("\\", "/")
    value = value.replace(":", "\\:").replace("'", "\\'")
    return value


def timeline_transcript(project: Path, plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    index_path = project / "analysis" / "transcripts" / "index.json"
    index = json_read(index_path)
    by_source = {str(item.get("source")): item for item in index.get("items", [])}
    output_segments: List[Dict[str, Any]] = []
    output_cursor = 0.0
    for edit_segment in plan.get("segments", []):
        kind = edit_segment.get("kind")
        speed = numeric(edit_segment.get("speed"), 1.0)
        if kind == "image":
            output_cursor += numeric(edit_segment.get("duration"))
            continue
        source_start = numeric(edit_segment.get("start"))
        source_end = numeric(edit_segment.get("end"))
        output_duration = (source_end - source_start) / speed
        transcript_item = by_source.get(str(edit_segment.get("source")))
        if transcript_item:
            transcript_path = safe_project_path(project, str(transcript_item.get("json", "")))
            transcript = json_read(transcript_path)
            for source_segment in transcript.get("segments", []):
                raw_start = numeric(source_segment.get("start"))
                raw_end = numeric(source_segment.get("end"))
                if raw_end <= source_start or raw_start >= source_end:
                    continue
                selected_words: List[Dict[str, Any]] = []
                for word in source_segment.get("words", []):
                    word_start = numeric(word.get("start"))
                    word_end = numeric(word.get("end"))
                    if word_end <= source_start or word_start >= source_end:
                        continue
                    selected_words.append(
                        {
                            "start": round(output_cursor + (max(word_start, source_start) - source_start) / speed, 3),
                            "end": round(output_cursor + (min(word_end, source_end) - source_start) / speed, 3),
                            "text": str(word.get("text", "")),
                        }
                    )
                adjusted_start = output_cursor + (max(raw_start, source_start) - source_start) / speed
                adjusted_end = output_cursor + (min(raw_end, source_end) - source_start) / speed
                text_value = "".join(str(word.get("text", "")) for word in selected_words).strip()
                if not text_value:
                    text_value = str(source_segment.get("text", "")).strip()
                if text_value and adjusted_end > adjusted_start:
                    output_segments.append(
                        {
                            "start": round(adjusted_start, 3),
                            "end": round(adjusted_end, 3),
                            "text": text_value,
                            "words": selected_words,
                        }
                    )
        output_cursor += output_duration
    return output_segments


def resolve_subtitle(project: Path, plan: Dict[str, Any], work: Path, mode: str, style: str) -> Path:
    subtitles = plan.get("subtitles") or {}
    configured = str(subtitles.get("file", ""))
    if configured != "auto":
        return safe_project_path(project, configured)
    segments = timeline_transcript(project, plan)
    if not segments:
        raise UVEError("无法从计划片段生成输出时间轴字幕")
    if mode == "soft":
        output = work / "timeline.srt"
        write_srt(output, segments)
    else:
        output = work / "timeline.ass"
        write_ass(output, segments, int(plan["output"]["width"]), int(plan["output"]["height"]), style)
    return output


def render_plan(project: Path, project_data: Dict[str, Any], plan: Dict[str, Any], overwrite: bool) -> Path:
    report = validate_plan_data(plan, project, project_data)
    if report["errors"]:
        raise UVEError("剪辑计划校验失败：\n- " + "\n- ".join(report["errors"]))
    source_root = Path(project_data["source_dir"])
    output_config = plan["output"]
    width = int(output_config["width"])
    height = int(output_config["height"])
    fps = int(output_config["fps"])
    final = (project / "renders" / output_config["filename"]).resolve()
    if not is_within(final, project / "renders"):
        raise UVEError("输出路径越界")
    if final.exists() and not overwrite:
        raise UVEError(f"成片已存在：{final}；确认覆盖后使用 --overwrite")
    work = project / "work" / "render"
    work.mkdir(parents=True, exist_ok=True)
    normalized: List[Path] = []
    durations: List[float] = []
    for index, segment in enumerate(plan["segments"], start=1):
        output = work / f"segment-{index:04d}.mp4"
        durations.append(normalize_segment(segment, source_root, output, width, height, fps, output_config["fit"]))
        normalized.append(output)
    concat_file = work / "concat.txt"
    text_write(concat_file, "".join(f"file '{concat_quote(path)}'\n" for path in normalized))
    current = work / "rough.mp4"
    run_command(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_file), "-c", "copy", str(current)])
    bgm = plan.get("bgm")
    if bgm:
        music = safe_source_path(source_root, str(bgm["source"]))
        mixed = work / "mixed.mp4"
        volume = numeric(bgm.get("volume"), 0.15)
        graph = f"[1:a]volume={volume:.3f}[bg];[bg][0:a]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=500[duck];[0:a][duck]amix=inputs=2:duration=first:normalize=0[a]"
        run_command([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(current), "-stream_loop", "-1", "-i", str(music),
            "-filter_complex", graph, "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-shortest", str(mixed),
        ])
        current = mixed
    subtitles = plan.get("subtitles") or {"mode": "none"}
    subtitle_mode = subtitles.get("mode", "none")
    final.parent.mkdir(parents=True, exist_ok=True)
    if subtitle_mode == "soft":
        subtitle = resolve_subtitle(project, plan, work, "soft", str(subtitles.get("style", "clean")))
        run_command([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(current), "-i", str(subtitle),
            "-map", "0:v:0", "-map", "0:a:0", "-map", "1:0", "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text", str(final),
        ])
    elif subtitle_mode == "burn":
        subtitle = resolve_subtitle(project, plan, work, "burn", str(subtitles.get("style", "social")))
        style = "FontName=Arial,FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H00101010,BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=42"
        filter_value = f"subtitles='{subtitle_filter_path(subtitle)}':force_style='{style}'"
        run_command([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(current), "-vf", filter_value,
            "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "copy", str(final),
        ])
    else:
        if final.exists():
            final.unlink()
        shutil.copy2(current, final)
    json_write(
        project / "logs" / "render.json",
        {
            "rendered_at": utc_now(),
            "output": str(final),
            "segments": len(normalized),
            "planned_duration": round(sum(durations), 3),
            "status": "completed",
        },
    )
    return final


def cmd_render(args: argparse.Namespace) -> int:
    project, data = load_project(Path(args.project))
    path = plan_path(project, args.plan)
    plan = json_read(path)
    if plan.get("mode") == "review" and not args.confirm_review:
        raise UVEError("review 模式渲染前必须获得用户确认，并传入 --confirm-review")
    output = render_plan(project, data, plan, args.overwrite)
    print(str(output))
    return 0


def detect_black_frames(path: Path) -> List[Dict[str, float]]:
    result = run_command(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vf", "blackdetect=d=0.2:pix_th=0.10", "-an", "-f", "null", "-"],
        check=False,
    )
    text = (result.stderr or "") + "\n" + (result.stdout or "")
    matches = re.finditer(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)\s+black_duration:([0-9.]+)", text)
    return [
        {"start": numeric(match.group(1)), "end": numeric(match.group(2)), "duration": numeric(match.group(3))}
        for match in matches
    ]


def cmd_verify(args: argparse.Namespace) -> int:
    project, _ = load_project(Path(args.project))
    plan = json_read(plan_path(project, args.plan))
    output = project / "renders" / plan["output"]["filename"]
    if not output.is_file():
        raise UVEError(f"成片不存在：{output}")
    summary = probe_summary(output, "video")
    errors: List[str] = []
    warnings: List[str] = []
    if not summary["has_video"]:
        errors.append("成片缺少视频流")
    if not summary["has_audio"]:
        errors.append("成片缺少音频流")
    if summary["width"] != int(plan["output"]["width"]) or summary["height"] != int(plan["output"]["height"]):
        errors.append("成片分辨率与计划不一致")
    if summary["duration"] <= 0:
        errors.append("成片时长无效")
    black = detect_black_frames(output)
    if black:
        warnings.append(f"检测到 {len(black)} 个持续 0.2 秒以上的黑场，请人工复核")
    frames_dir = project / "verify" / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    duration = numeric(summary["duration"])
    for name, timestamp in (("first", 0.05), ("middle", duration * 0.5), ("last", max(0.0, duration - 0.1))):
        run_command([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{timestamp:.3f}", "-i", str(output),
            "-frames:v", "1", "-vf", "scale=640:-2", str(frames_dir / f"{name}.jpg"),
        ])
    status = "error" if errors else ("warning" if warnings else "ok")
    report = {
        "verified_at": utc_now(),
        "status": status,
        "output": str(output),
        "summary": summary,
        "black_frames": black,
        "errors": errors,
        "warnings": warnings,
        "review_frames": [str((frames_dir / f"{name}.jpg").relative_to(project)) for name in ("first", "middle", "last")],
    }
    json_write(project / "verify" / "report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="通用自动视频剪辑的确定性执行器")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser("doctor", help="检查核心与可选依赖")
    doctor.set_defaults(func=cmd_doctor)

    init = subparsers.add_parser("init", help="创建只写输出目录的剪辑项目")
    init.add_argument("--source", required=True)
    init.add_argument("--output")
    init.add_argument("--preset", choices=sorted(PRESETS), default="talking-head")
    init.add_argument("--mode", choices=sorted(MODES), default="review")
    init.add_argument("--resume", action="store_true")
    init.set_defaults(func=cmd_init)

    inventory = subparsers.add_parser("inventory", help="扫描并探测素材")
    inventory.add_argument("--project", required=True)
    inventory.set_defaults(func=cmd_inventory)

    analyze = subparsers.add_parser("analyze", help="抽取缩略图并检测静音")
    analyze.add_argument("--project", required=True)
    analyze.add_argument("--threshold", type=float, default=-35.0)
    analyze.add_argument("--minimum", type=float, default=0.5)
    analyze.set_defaults(func=cmd_analyze)

    transcribe = subparsers.add_parser("transcribe", help="本地或云端转录")
    transcribe.add_argument("--project", required=True)
    transcribe.add_argument("--provider", choices=("local", "elevenlabs"), default="local")
    transcribe.add_argument("--model", default="small")
    transcribe.add_argument("--language")
    transcribe.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    transcribe.add_argument("--confirm-upload", action="store_true")
    transcribe.set_defaults(func=cmd_transcribe)

    vision = subparsers.add_parser("vision", help="使用 OpenAI 兼容接口分析缩略图")
    vision.add_argument("--project", required=True)
    vision.add_argument("--limit", type=int, default=24)
    vision.add_argument("--confirm-upload", action="store_true")
    vision.set_defaults(func=cmd_vision)

    voiceover = subparsers.add_parser("voiceover", help="生成可选联网旁白")
    voiceover.add_argument("--provider", choices=("edge", "elevenlabs"), default="edge")
    voiceover.add_argument("--text")
    voiceover.add_argument("--text-file")
    voiceover.add_argument("--output", required=True)
    voiceover.add_argument("--voice", default="zh-CN-XiaoxiaoNeural")
    voiceover.add_argument("--voice-id")
    voiceover.add_argument("--confirm-network", action="store_true")
    voiceover.add_argument("--overwrite", action="store_true")
    voiceover.set_defaults(func=cmd_voiceover)

    draft = subparsers.add_parser("draft-plan", help="按预设创建机械草案")
    draft.add_argument("--project", required=True)
    draft.add_argument("--plan")
    draft.add_argument("--overwrite", action="store_true")
    draft.set_defaults(func=cmd_draft_plan)

    validate = subparsers.add_parser("validate", help="校验剪辑计划")
    validate.add_argument("--project", required=True)
    validate.add_argument("--plan")
    validate.set_defaults(func=cmd_validate)

    preview = subparsers.add_parser("preview", help="生成无服务器静态审片页")
    preview.add_argument("--project", required=True)
    preview.add_argument("--plan")
    preview.set_defaults(func=cmd_preview)

    render = subparsers.add_parser("render", help="规范化、拼接、混音和输出")
    render.add_argument("--project", required=True)
    render.add_argument("--plan")
    render.add_argument("--confirm-review", action="store_true")
    render.add_argument("--overwrite", action="store_true")
    render.set_defaults(func=cmd_render)

    verify = subparsers.add_parser("verify", help="检查成片并抽取复核帧")
    verify.add_argument("--project", required=True)
    verify.add_argument("--plan")
    verify.set_defaults(func=cmd_verify)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except UVEError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
