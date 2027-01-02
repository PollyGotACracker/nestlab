#!/usr/bin/env python3
"""임시 폴더에서 스킬 설치와 미설치 도구 제외를 검증한다."""
from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from skill_manager import index as manager, sub_status


class SkillManagerTest(unittest.TestCase):
    # 임시 폴더와 skill 원본을 준비한다.
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.source = (self.tmp / ".agents-shared" / "skills").resolve()
        (self.source / "demo").mkdir(parents=True)
        (self.source / "demo" / "SKILL.md").write_text("x", encoding="utf-8")
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.skills = self.home / ".agents" / "skills"

    # install을 실행해 종료 코드와 출력을 보관하는 보조 함수이다.
    def install(self) -> int:
        dirs = [(".agents", self.skills, "Codex", [self.home / ".codex", self.home / ".cursor"])]
        with (mock.patch.object(manager, "INSTALL_DIRS", dirs),
              mock.patch.object(sub_status, "SOURCE", self.source),
              contextlib.redirect_stdout(io.StringIO()) as out):
            code = manager.update("install")
        self.out = out.getvalue()
        return code

    # 지정 폴더에서 선택한 스킬만 설치하고 같은 이름의 실제 폴더는 보존한다.
    def test_selected_path(self):
        other = self.source / "other"
        other.mkdir()
        (other / "SKILL.md").write_text("x", encoding="utf-8")
        target = self.tmp / "custom skills"
        with mock.patch.object(sub_status, "SOURCE", self.source):
            self.assertEqual(manager.update("install", target, ["demo"]), 0)
            self.assertEqual((target / "demo/SKILL.md").read_text(), "x")
            (target / "other").mkdir()
            self.assertEqual(manager.update("install", target, ["other"]), 1)
            self.assertTrue((target / "other").is_dir())

    # 실제 커맨드로 선택 추가, 전체 설치, 검사와 해제를 지정 위치에서 실행한다.
    def test_path_cli(self):
        root = self.tmp / "skill folder"
        target = root / ".agents/skills"
        command = [sys.executable, "-B", str(TOOLS / "skill_manager/index.py")]
        options = ["--path", str(root)]
        subprocess.run(command + ["install", "wiki", "--path"],
                       input=f'project\n"{root}"\n'.encode("utf-8"), check=True, capture_output=True)
        self.assertTrue((target / "wiki" / "SKILL.md").is_file())
        for name in ("nestlab-review-doc", "nestlab-review-script", "wiki"):
            subprocess.run(command + ["install", name] + options, check=True, capture_output=True)
        self.assertEqual(sorted(p.name for p in target.iterdir()), ["nestlab-review-doc", "nestlab-review-script", "wiki"])
        subprocess.run(command + ["uninstall", "wiki"] + options, check=True, capture_output=True)
        self.assertEqual(sorted(p.name for p in target.iterdir()), ["nestlab-review-doc", "nestlab-review-script"])
        for args in (["install", "--all"], ["check"], ["uninstall", "--all"]):
            subprocess.run(command + args + options, check=True, capture_output=True)
        self.assertEqual(list(target.iterdir()), [])

    # 도구 설정 폴더가 없으면 건너뛰는지 확인한다.
    def test_missing_tool_homes_are_skipped(self):
        self.assertEqual(self.install(), 0, self.out)
        self.assertFalse(self.skills.exists())
        self.assertIn("건너뜀", self.out)

    # 도구 설정 폴더가 하나라도 있으면 복사하는지 확인한다.
    def test_one_tool_home_gets_install(self):
        (self.home / ".cursor").mkdir()
        self.assertEqual(self.install(), 0, self.out)
        self.assertTrue((self.skills / "demo").exists())

    # 공용 원본을 가리키는 링크만 사본으로 교체하고 다른 폴더의 링크는 보존한다.
    def test_linked_skill(self):
        (self.home / ".codex").mkdir()
        self.skills.mkdir(parents=True)
        other = self.tmp / "other"
        other.mkdir()
        entry = self.skills / "demo"
        for target, code, expected in ((other, 1, other.resolve()),
                                       (self.source / "demo", 0, self.skills.resolve() / "demo")):
            with self.subTest(target=target.name):
                if sys.platform == "win32":
                    import _winapi
                    _winapi.CreateJunction(str(target), str(entry))
                else:
                    entry.symlink_to(target, target_is_directory=True)
                self.assertEqual(self.install(), code, self.out)
                self.assertEqual(entry.resolve(), expected)
                if code:
                    entry.unlink()
        self.assertEqual((entry / "SKILL.md").read_text(), "x")


if __name__ == "__main__":
    unittest.main()
