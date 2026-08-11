#!/usr/bin/env python3
"""Cross-platform installer for Agent Skills-compatible clients."""

from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence


SKILL_NAME = "universal-video-editing-skill"
SOURCE_ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = ("SKILL.md", "agents", "scripts", "references", "assets", "LICENSE")
AGENTS = ("codex", "claude", "gemini", "openclaw", "generic")


def configure_console() -> None:
    """Prefer UTF-8 output without failing on redirected streams."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):
                pass


class InstallError(RuntimeError):
    pass


def user_roots() -> Dict[str, Path]:
    home = Path.home()
    codex_home = Path(os.environ.get("CODEX_HOME", str(home / ".codex"))).expanduser()
    return {
        "codex": codex_home / "skills",
        "claude": home / ".claude" / "skills",
        "gemini": home / ".gemini" / "skills",
        "openclaw": home / ".openclaw" / "skills",
        "generic": home / ".agents" / "skills",
    }


def workspace_roots(workspace: Path) -> Dict[str, Path]:
    return {
        "codex": workspace / ".codex" / "skills",
        "claude": workspace / ".claude" / "skills",
        "gemini": workspace / ".gemini" / "skills",
        "openclaw": workspace / ".agents" / "skills",
        "generic": workspace / ".agents" / "skills",
    }


def selected_agents(value: str) -> Iterable[str]:
    return AGENTS if value == "all" else (value,)


def copy_payload(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=False)
    for name in PAYLOAD:
        source = SOURCE_ROOT / name
        if not source.exists():
            if name == "LICENSE":
                continue
            raise InstallError(f"安装包缺少必要内容：{source}")
        target = destination / name
        if source.is_dir():
            shutil.copytree(
                source,
                target,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
            )
        else:
            shutil.copy2(source, target)


def install_one(agent: str, root: Path, *, force: bool, dry_run: bool) -> Dict[str, str]:
    destination = (root / SKILL_NAME).expanduser().resolve()
    result = {"agent": agent, "destination": str(destination), "status": "planned" if dry_run else "installed"}
    if dry_run:
        return result
    root.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if not force:
            raise InstallError(f"目标已存在：{destination}；升级前请使用 --force")
        timestamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = destination.with_name(f"{destination.name}.backup-{timestamp}")
        if backup.exists():
            raise InstallError(f"备份目标已存在：{backup}")
        shutil.move(str(destination), str(backup))
        result["backup"] = str(backup)
    try:
        copy_payload(destination)
    except Exception:
        backup_value = result.get("backup")
        if destination.exists():
            shutil.rmtree(destination)
        if backup_value and Path(backup_value).exists():
            shutil.move(backup_value, destination)
        raise
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="安装通用自动视频剪辑 Skill")
    parser.add_argument("--agent", choices=AGENTS + ("all",), default="all")
    parser.add_argument("--scope", choices=("user", "workspace"), default="user")
    parser.add_argument("--workspace", help="工作区安装目标；默认当前目录")
    parser.add_argument("--force", action="store_true", help="备份旧版本后升级")
    parser.add_argument("--dry-run", action="store_true", help="只显示目标，不写入")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_console()
    args = build_parser().parse_args(argv)
    if not (SOURCE_ROOT / "SKILL.md").is_file():
        print("错误：安装器必须从完整仓库中运行", file=sys.stderr)
        return 2
    workspace = Path(args.workspace or os.getcwd()).expanduser().resolve()
    roots = user_roots() if args.scope == "user" else workspace_roots(workspace)
    seen: set[Path] = set()
    results: List[Dict[str, str]] = []
    try:
        for agent in selected_agents(args.agent):
            destination = (roots[agent] / SKILL_NAME).resolve()
            if destination in seen:
                results.append({"agent": agent, "destination": str(destination), "status": "shared-target"})
                continue
            seen.add(destination)
            results.append(install_one(agent, roots[agent], force=args.force, dry_run=args.dry_run))
    except InstallError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    import json

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
