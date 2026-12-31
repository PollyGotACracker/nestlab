#!/usr/bin/env python3
"""임시 사용자 폴더에서 터미널 설정의 설치, 확인과 제거를 검증한다."""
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
from terminal_manager import index as set_terminal


# 사용자 설정 경로를 임시 폴더로 지정하고 종료 코드를 반환한다.
def run(appdata: Path, action="install", platform="win32") -> int:
    with mock.patch.dict(os.environ, {"APPDATA": str(appdata), "XDG_CONFIG_HOME": str(appdata)}), \
            mock.patch.object(sys, "platform", platform), mock.patch.object(sys, "argv", ["x", action]), \
            mock.patch.object(Path, "home", return_value=appdata), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return set_terminal.main()


class SetTerminalTest(unittest.TestCase):
    # 재설치 후 기본 설정과 색상은 복원하고 사용자가 변경한 값은 유지한다.
    def test_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / "Code" / "User" / "settings.json"
            target.parent.mkdir(parents=True)
            original = {"terminal.integrated.cursorStyle": "block", "editor.test": "a,}",
                        "workbench.colorCustomizations": {"terminal.background": "#111111"}}
            target.write_text(json.dumps(original), encoding="utf-8")
            self.assertEqual(run(root, "check"), 1)
            self.assertEqual(run(root, "remove"), 0)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), original)
            self.assertEqual(run(root), 0)
            self.assertEqual(run(root), 0)
            self.assertEqual(run(root, "check"), 0)
            actual = json.loads(target.read_text(encoding="utf-8"))
            actual["terminal.integrated.tabs.title"] = "custom"
            actual["workbench.colorCustomizations"]["terminal.foreground"] = "#222222"
            target.write_text(json.dumps(actual), encoding="utf-8")
            self.assertEqual(run(root, "check"), 1)
            self.assertEqual(run(root, "remove"), 0)
            original["terminal.integrated.tabs.title"] = "custom"
            original["workbench.colorCustomizations"]["terminal.foreground"] = "#222222"
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), original)
            self.assertEqual(run(root, "check"), 1)

    def test_merge_keeps_user_keys(self):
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
            self.assertEqual(result["terminal.integrated.tabs.defaultIcon"], "terminal-bash")
            self.assertEqual(result["terminal.integrated.cursorStyle"], "underline")
            self.assertTrue(result["terminal.integrated.cursorBlinking"])
            self.assertFalse((Path(tmp) / "Cursor").exists())

    def test_macos_uses_application_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "Library" / "Application Support" / "Code" / "User"
            user_dir.mkdir(parents=True)
            self.assertEqual(run(Path(tmp), platform="darwin"), 0)
            result = json.loads((user_dir / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(result["workbench.colorCustomizations"]["terminal.background"], "#282421")
            self.assertFalse((Path(tmp) / "unused").exists())

    def test_theme_selection_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "Code" / "User"
            user_dir.mkdir(parents=True)
            settings = user_dir / "settings.json"
            settings.write_text(json.dumps({"workbench.colorCustomizations": {
                "[*]": {"terminal.background": "#FFF6F3"}, "[Nestlab Light Only]": {}}}))
            self.assertEqual(run(Path(tmp)), 0)
            colors = json.loads(settings.read_text(encoding="utf-8"))["workbench.colorCustomizations"]
            self.assertEqual(colors["[*]"], {"terminal.background": "#FFF6F3"})
            self.assertNotIn("[Nestlab Light Only]", colors)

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
            self.assertEqual(run(Path(tmp)), 1)
            self.assertEqual(settings.read_text(encoding="utf-8"), "{ // 주석\n}")


if __name__ == "__main__":
    unittest.main()
