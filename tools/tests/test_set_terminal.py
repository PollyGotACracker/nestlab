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
            self.assertEqual(run(root, "uninstall"), 0)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), original)
            self.assertEqual(run(root), 0)
            self.assertEqual(run(root), 0)
            self.assertEqual(run(root, "check"), 0)
            actual = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(actual["workbench.colorCustomizations"]["terminal.background"], "#111111")
            actual["terminal.integrated.tabs.title"] = "custom"
            actual["workbench.colorCustomizations"]["terminal.foreground"] = "#222222"
            target.write_text(json.dumps(actual), encoding="utf-8")
            self.assertEqual(run(root, "check"), 1)
            self.assertEqual(run(root, "uninstall"), 0)
            original["terminal.integrated.tabs.title"] = "custom"
            original["workbench.colorCustomizations"]["terminal.foreground"] = "#222222"
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), original)
            self.assertEqual(run(root, "check"), 1)

    # 설치할 때 기존 편집기 설정과 테마 색상을 보존하는지 확인한다.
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
            self.assertEqual(result["workbench.colorCustomizations"], {"editor.background": "#000000"})
            self.assertEqual(result["terminal.integrated.tabs.defaultIcon"], "terminal-bash")
            self.assertEqual(result["terminal.integrated.cursorStyle"], "underline")
            self.assertTrue(result["terminal.integrated.cursorBlinking"])
            self.assertFalse((Path(tmp) / "Cursor").exists())

    # 이전 설치 값은 복원하고 설치 후 직접 바꾼 테두리는 보존한다.
    def test_upgrade_colors(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "Code" / "User" / "settings.json"
            target.parent.mkdir(parents=True)
            set_terminal.save(target, {set_terminal.COLORS: {
                "terminal.background": "#101010", "terminal.border": "#123456", "terminal.ansiRed": "#AA0000",
                "[Nestlab Light Only]": {"terminal.background": "#FFFFFF"}}})
            set_terminal.save(target.with_name("nestlab-terminal.json"), {
                "settings": {}, "had_colors": True, "colors": {
                    "[Nestlab Light Only]": {"new": {"terminal.background": "#FFFFFF"}},
                    "terminal.background": {"new": "#101010"}, "terminal.border": {"new": "#999999"},
                    "terminal.ansiRed": {"old": "#A00000", "new": "#AA0000"}}})
            self.assertEqual(run(Path(tmp), "check"), 1)
            self.assertEqual(run(Path(tmp)), 0)
            self.assertEqual(run(Path(tmp), "check"), 0)
            colors = set_terminal.read_user(target)[set_terminal.COLORS]
            self.assertEqual(colors["terminal.ansiRed"], "#A00000")
            self.assertEqual(colors["terminal.border"], "#123456")
            self.assertEqual(run(Path(tmp), "uninstall"), 0)
            self.assertEqual(set_terminal.read_user(target), {set_terminal.COLORS: {"terminal.border": "#123456", "terminal.ansiRed": "#A00000"}})

    # macOS 사용자 설정 경로에서 설치와 확인이 같은 파일을 대상으로 하는지 검사한다.
    def test_macos_uses_application_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "Library" / "Application Support" / "Code" / "User"
            user_dir.mkdir(parents=True)
            self.assertEqual(run(Path(tmp), platform="darwin"), 0)
            self.assertTrue((user_dir / "settings.json").is_file())
            self.assertEqual(run(Path(tmp), "check", platform="darwin"), 0)

    # 후행 쉼표가 있는 설정을 읽고 기존 배열 값을 보존하는지 확인한다.
    def test_trailing_comma_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "Cursor" / "User"
            user_dir.mkdir(parents=True)
            settings = user_dir / "settings.json"
            settings.write_text('{"a": [1,\n],\n}', encoding="utf-8")
            self.assertEqual(run(Path(tmp)), 0)
            result = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(result["a"], [1])

    # 파싱에 실패하면 원본 파일을 유지하는지 확인한다.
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
