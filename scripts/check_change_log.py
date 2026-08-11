#!/usr/bin/env python3
"""Enforce Obsidian change records and handoff updates for material changes."""

from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Sequence


ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "knowledge-base" / "变更日志"
HANDOFF = "knowledge-base/00-Agent接管入口.md"
REQUIRED_HEADINGS = ("## 变更内容", "## 变更原因", "## 影响文件", "## 验证结果", "## 遗留问题", "## 下一步")


def configure_console() -> None:
    """Prefer UTF-8 output without failing on redirected streams."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):
                pass
MATERIAL_PREFIXES = ("SKILL.md", "scripts/", "assets/", "references/", "agents/", "tests/", ".github/")


def git_changed(base: str) -> List[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"无法比较 {base}")
    return [line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()]


def log_files() -> Iterable[Path]:
    if not LOG_DIR.is_dir():
        return []
    return sorted(LOG_DIR.glob("*.md"))


def validate_log(path: Path) -> List[str]:
    errors: List[str] = []
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        errors.append(f"{path.relative_to(ROOT)} 缺少 YAML frontmatter")
    for heading in REQUIRED_HEADINGS:
        if heading not in text:
            errors.append(f"{path.relative_to(ROOT)} 缺少 {heading}")
    if not re.search(r"(?m)^date:\s*\d{4}-\d{2}-\d{2}\s*$", text):
        errors.append(f"{path.relative_to(ROOT)} 缺少 date: YYYY-MM-DD")
    return errors


def validate_handoff() -> List[str]:
    path = ROOT / HANDOFF
    if not path.is_file():
        return [f"缺少 {HANDOFF}"]
    text = path.read_text(encoding="utf-8")
    match = re.search(r"(?m)^updated:\s*(\d{4}-\d{2}-\d{2})\s*$", text)
    if not match:
        return [f"{HANDOFF} 缺少 updated: YYYY-MM-DD"]
    try:
        updated = dt.date.fromisoformat(match.group(1))
    except ValueError:
        return [f"{HANDOFF} 的 updated 日期无效"]
    if updated > dt.date.today():
        return [f"{HANDOFF} 的 updated 日期不能晚于今天"]
    return []


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_console()
    parser = argparse.ArgumentParser(description="检查 Obsidian 变更记录门禁")
    parser.add_argument("--base", help="Git 比较基线，例如 origin/main 或 HEAD^；省略时检查全部文档")
    args = parser.parse_args(argv)
    errors: List[str] = []
    logs = list(log_files())
    if not logs:
        errors.append("knowledge-base/变更日志 中没有记录")
    for path in logs:
        errors.extend(validate_log(path))
    errors.extend(validate_handoff())
    if args.base:
        try:
            changed = git_changed(args.base)
        except RuntimeError as exc:
            errors.append(str(exc))
            changed = []
        material = any(path == prefix or path.startswith(prefix) for path in changed for prefix in MATERIAL_PREFIXES)
        if material:
            if not any(path.startswith("knowledge-base/变更日志/") and path.endswith(".md") for path in changed):
                errors.append("检测到功能变更，但本次差异没有更新 knowledge-base/变更日志/")
            if HANDOFF not in changed:
                errors.append(f"检测到功能变更，但本次差异没有更新 {HANDOFF}")
    if errors:
        print("知识库检查失败：", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print(f"知识库检查通过：{len(logs)} 条变更记录")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
