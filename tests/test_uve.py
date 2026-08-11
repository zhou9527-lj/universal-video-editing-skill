from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("uve", ROOT / "scripts" / "uve.py")
assert SPEC and SPEC.loader
uve = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(uve)


def call(*arguments: str) -> int:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return uve.main(list(arguments))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="uve-test-")
        self.root = Path(self.temp.name)
        self.media = self.root / "中文 素材"
        self.media.mkdir()
        self.project = self.root / "项目 输出"
        self.make_clip(self.media / "片段 1.mp4", "red", 440)
        self.make_clip(self.media / "片段 2.mp4", "blue", 660)

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def make_clip(path: Path, color: str, frequency: int) -> None:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s=320x240:r=24:d=0.8",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={frequency}:sample_rate=48000:duration=0.8",
                "-shortest",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(path),
            ],
            check=True,
        )

    def initialize(self, mode: str = "auto") -> None:
        self.assertEqual(
            call("init", "--source", str(self.media), "--output", str(self.project), "--preset", "vlog", "--mode", mode),
            0,
        )
        self.assertEqual(call("inventory", "--project", str(self.project)), 0)
        self.assertEqual(call("analyze", "--project", str(self.project)), 0)
        self.assertEqual(call("draft-plan", "--project", str(self.project)), 0)

    def shrink_plan(self) -> Path:
        path = self.project / "plans" / "edit-plan.json"
        plan = json.loads(path.read_text(encoding="utf-8"))
        plan["output"].update({"width": 320, "height": 240, "fps": 24, "fit": "contain"})
        path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path

    def add_fake_transcript(self) -> None:
        inventory = json.loads((self.project / "analysis" / "inventory.json").read_text(encoding="utf-8"))
        first = inventory["items"][0]
        transcript_dir = self.project / "analysis" / "transcripts"
        transcript_dir.mkdir(parents=True, exist_ok=True)
        transcript = {
            "provider": "test",
            "source": first["source"],
            "media_id": first["id"],
            "segments": [
                {
                    "start": 0.05,
                    "end": 0.70,
                    "text": "你好 世界",
                    "words": [
                        {"start": 0.05, "end": 0.30, "text": "你好"},
                        {"start": 0.35, "end": 0.70, "text": " 世界"},
                    ],
                }
            ],
        }
        transcript_path = transcript_dir / f"{first['id']}.json"
        transcript_path.write_text(json.dumps(transcript, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        index = {
            "provider": "test",
            "items": [
                {
                    "media_id": first["id"],
                    "source": first["source"],
                    "json": transcript_path.relative_to(self.project).as_posix(),
                    "srt": f"analysis/transcripts/{first['id']}.srt",
                    "segments": 1,
                }
            ],
        }
        (transcript_dir / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def test_end_to_end_mixed_pipeline(self) -> None:
        self.initialize()
        self.shrink_plan()
        self.assertEqual(call("validate", "--project", str(self.project)), 0)
        self.assertEqual(call("preview", "--project", str(self.project)), 0)
        self.assertIn("剪辑方案审片", (self.project / "preview" / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(call("render", "--project", str(self.project)), 0)
        final = self.project / "renders" / "final.mp4"
        self.assertTrue(final.is_file())
        self.assertGreater(final.stat().st_size, 1000)
        self.assertEqual(call("verify", "--project", str(self.project)), 0)
        report = json.loads((self.project / "verify" / "report.json").read_text(encoding="utf-8"))
        self.assertIn(report["status"], {"ok", "warning"})
        self.assertEqual(report["summary"]["width"], 320)
        self.assertEqual(report["summary"]["height"], 240)

    def test_review_mode_requires_confirmation(self) -> None:
        self.initialize(mode="review")
        self.shrink_plan()
        self.assertEqual(call("render", "--project", str(self.project)), 2)

    def test_path_traversal_is_rejected(self) -> None:
        self.initialize()
        path = self.shrink_plan()
        plan = json.loads(path.read_text(encoding="utf-8"))
        plan["segments"][0]["source"] = "../outside.mp4"
        report = uve.validate_plan_data(plan, self.project, json.loads((self.project / "project.json").read_text(encoding="utf-8")))
        self.assertTrue(report["errors"])
        self.assertTrue(any("路径" in error or "不存在" in error for error in report["errors"]))

    def test_auto_timeline_dynamic_ass_burn(self) -> None:
        self.initialize()
        path = self.shrink_plan()
        self.add_fake_transcript()
        plan = json.loads(path.read_text(encoding="utf-8"))
        plan["subtitles"] = {"mode": "burn", "file": "auto", "style": "social"}
        path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.assertEqual(call("validate", "--project", str(self.project)), 0)
        self.assertEqual(call("render", "--project", str(self.project)), 0)
        ass = self.project / "work" / "render" / "timeline.ass"
        self.assertTrue(ass.is_file())
        ass_text = ass.read_text(encoding="utf-8-sig")
        self.assertIn("你好", ass_text)
        self.assertIn(r"{\c&H0000D7FF&\b1}", ass_text)

    def test_source_files_are_not_modified(self) -> None:
        before = {path.name: (path.stat().st_size, path.stat().st_mtime_ns) for path in self.media.iterdir()}
        self.initialize()
        after = {path.name: (path.stat().st_size, path.stat().st_mtime_ns) for path in self.media.iterdir() if path.is_file()}
        self.assertEqual(before, after)


class ValidationTests(unittest.TestCase):
    def test_srt_time(self) -> None:
        self.assertEqual(uve.srt_time(3661.234), "01:01:01,234")

    def test_ass_time(self) -> None:
        self.assertEqual(uve.ass_time(3661.23), "1:01:01.23")

    def test_atempo_chain_stays_in_ffmpeg_range(self) -> None:
        self.assertEqual(uve.atempo_chain(4.0), "atempo=2.000000,atempo=2.000000")
        self.assertEqual(uve.atempo_chain(0.25), "atempo=0.500000,atempo=0.500000")

    def test_all_presets_load(self) -> None:
        for name in uve.PRESETS:
            self.assertEqual(uve.load_preset(name)["name"], name)


if __name__ == "__main__":
    unittest.main()
