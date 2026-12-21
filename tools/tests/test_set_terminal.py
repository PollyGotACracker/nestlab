#!/usr/bin/env python3
"""임시 APPDATA에서만 set_terminal install을 검증한다.

실행: python -B tools/tests/test_set_terminal.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import set_terminal


def run(appdata: Path) -> int:
    with mock.patch.dict(os.environ, {"APPDATA": str(appdata)}), mock.patch.object(sys, "argv", ["x", "install"]), \
            contextlib.redirect_stdout(io.StringIO()):
        return set_terminal.main()


class SetTerminalTest(unittest.TestCase):
    def test_merge_keeps_user_keys_and_skips_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "Code" / "User"
            user_dir.mkdir(parents=True)
            settings = user_dir / "settings.json"
            settings.write_text(json.dumps({"editor.formatOnSave": True,
                                            "workbench.colorCustomizations": {"editor.background": "#000000"}}))
            self.assertEqual(run(Path(tmp)), 0)
            result = json.loads(settings.read_text(encoding="utf-8"))
            self.assertTrue(result["editor.formatOnSave"])
            self.assertEqual(result["workbench.colorCustomizations"]["editor.background"], "#000000")
            self.assertEqual(result["workbench.colorCustomizations"]["terminal.background"], "#282421")
            self.assertNotIn("terminal.integrated.profiles.windows", result)
            self.assertNotIn("terminal.integrated.defaultProfile.windows", result)
            self.assertFalse((Path(tmp) / "Cursor").exists())

    def test_macos_uses_application_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "Library" / "Application Support" / "Code" / "User"
            user_dir.mkdir(parents=True)
            with mock.patch.object(set_terminal.sys, "platform", "darwin"), \
                    mock.patch.object(set_terminal.Path, "home", return_value=Path(tmp)):
                self.assertEqual(run(Path(tmp) / "unused"), 0)
            result = json.loads((user_dir / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(result["workbench.colorCustomizations"]["terminal.background"], "#282421")
            self.assertNotIn("terminal.integrated.profiles.osx", result)
            self.assertNotIn("terminal.integrated.defaultProfile.osx", result)
            self.assertFalse((Path(tmp) / "unused").exists())

    def test_previous_light_palette_is_replaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "Code" / "User"
            user_dir.mkdir(parents=True)
            settings = user_dir / "settings.json"
            settings.write_text(json.dumps({"workbench.colorCustomizations": {
                "[*]": {"terminal.background": "#FFF6F3"}, "[Monokai]": {"editor.background": "#111111"}}}))
            with mock.patch.object(set_terminal, "load_source", return_value={
                    "workbench.colorCustomizations": {"[*Light*]": {"terminal.background": "#FFF6F3"}}}):
                self.assertEqual(run(Path(tmp)), 0)
            colors = json.loads(settings.read_text(encoding="utf-8"))["workbench.colorCustomizations"]
            self.assertEqual(sorted(colors), ["[*Light*]", "[Monokai]"])

    def test_trailing_comma_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "Cursor" / "User"
            user_dir.mkdir(parents=True)
            settings = user_dir / "settings.json"
            settings.write_text('{"a": [1,\n],\n}', encoding="utf-8")
            self.assertEqual(run(Path(tmp)), 0)
            result = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(result["a"], [1])
            self.assertEqual(result["workbench.colorCustomizations"]["terminal.background"], "#282421")

    def test_invalid_json_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "Code" / "User"
            user_dir.mkdir(parents=True)
            settings = user_dir / "settings.json"
            settings.write_text("{ // 주석\n}", encoding="utf-8")
            with self.assertRaises(SystemExit):
                run(Path(tmp))
            self.assertEqual(settings.read_text(encoding="utf-8"), "{ // 주석\n}")


if __name__ == "__main__":
    unittest.main()
