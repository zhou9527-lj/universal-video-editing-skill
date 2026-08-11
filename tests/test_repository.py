from __future__ import annotations

import ast
import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class RepositoryTests(unittest.TestCase):
    def test_python_scripts_parse_as_python_39(self) -> None:
        for path in sorted((ROOT / "scripts").glob("*.py")) + sorted((ROOT / "tests").glob("*.py")):
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path), feature_version=(3, 9))

    def test_skill_frontmatter_contains_only_portable_fields(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: universal-video-editing-skill\ndescription:"))
        frontmatter = text.split("---", 2)[1]
        keys = [line.split(":", 1)[0].strip() for line in frontmatter.splitlines() if ":" in line]
        self.assertEqual(keys, ["name", "description"])

    def test_agent_handoff_links_exist(self) -> None:
        handoff = ROOT / "knowledge-base" / "00-Agent接管入口.md"
        self.assertTrue(handoff.is_file())
        for relative in ("01-产品目标.md", "02-系统架构.md", "03-开发规范.md", "04-测试与发布.md"):
            self.assertTrue((handoff.parent / relative).is_file())

    def test_change_log_gate_accepts_repository(self) -> None:
        spec = importlib.util.spec_from_file_location("change_gate", ROOT / "scripts" / "check_change_log.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.main([]), 0)


if __name__ == "__main__":
    unittest.main()
