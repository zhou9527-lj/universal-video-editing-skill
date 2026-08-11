from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("uve_install", ROOT / "scripts" / "install.py")
assert SPEC and SPEC.loader
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


class InstallerTests(unittest.TestCase):
    def test_all_workspace_targets_dry_run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uve-install-") as temp_value:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = installer.main(["--agent", "all", "--scope", "workspace", "--workspace", temp_value, "--dry-run"])
            self.assertEqual(result, 0)
            records = json.loads(output.getvalue())
            self.assertEqual({item["agent"] for item in records}, set(installer.AGENTS))
            self.assertFalse((Path(temp_value) / ".codex").exists())

    def test_install_refuses_existing_target_without_force(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uve-install-") as temp_value:
            root = Path(temp_value)
            destination = root / installer.SKILL_NAME
            destination.mkdir()
            with self.assertRaises(installer.InstallError):
                installer.install_one("generic", root, force=False, dry_run=False)

    def test_force_install_creates_recoverable_backup(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uve-install-") as temp_value:
            root = Path(temp_value)
            destination = root / installer.SKILL_NAME
            destination.mkdir()
            (destination / "marker.txt").write_text("old", encoding="utf-8")
            result = installer.install_one("generic", root, force=True, dry_run=False)
            self.assertTrue((destination / "SKILL.md").is_file())
            self.assertTrue(Path(result["backup"]).joinpath("marker.txt").is_file())


if __name__ == "__main__":
    unittest.main()
