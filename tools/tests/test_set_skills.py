#!/usr/bin/env python3
"""임시 폴더에서 스킬 연결과 미설치 도구 제외를 검증한다."""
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
sys.path.insert(0, str(TOOLS / "common"))
sys.path.insert(0, str(TOOLS))
from skill_manager import sub_link, sub_status
from sub_symlink import make_link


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

    # link를 실행해 종료 코드와 출력을 보관하는 보조 함수이다.
    def link(self) -> int:
        dirs = [(".agents", self.skills, "Codex", [self.home / ".codex", self.home / ".cursor"])]
        with (mock.patch.object(sub_link, "LINK_DIRS", dirs),
              mock.patch.object(sub_status, "SOURCE", self.source),
              contextlib.redirect_stdout(io.StringIO()) as out):
            code = sub_link.link()
        self.out = out.getvalue()
        return code

    # 지정 폴더에서 선택한 스킬만 연결하고 같은 이름의 실제 폴더는 보존한다.
    def test_selected_path(self):
        other = self.source / "other"
        other.mkdir()
        (other / "SKILL.md").write_text("x", encoding="utf-8")
        target = self.tmp / "custom skills"
        with (mock.patch.object(sub_status, "SOURCE", self.source),
              mock.patch.object(sub_link, "make_link", return_value="junction") as create):
            self.assertEqual(sub_link.link(target, ["demo"]), 0)
            create.assert_called_once_with(self.source / "demo", target / "demo")
            (target / "other").mkdir()
            self.assertEqual(sub_link.link(target, ["other"]), 1)
            self.assertTrue((target / "other").is_dir())
            self.assertEqual(create.call_count, 1)

    # 실제 커맨드로 선택 추가, 전체 연결, 검사와 해제를 지정 위치에서 실행한다.
    def test_path_cli(self):
        root = self.tmp / "skill folder"
        target = root / ".agents/skills"
        command = [sys.executable, "-B", str(TOOLS / "skill_manager/index.py")]
        options = ["--path", str(root)]
        subprocess.run(command + ["link", "wiki", "--path"],
                       input=f'project\n"{root}"\n'.encode("utf-8"), check=True, capture_output=True)
        self.assertTrue((target / "wiki" / "SKILL.md").is_file())
        for name in ("nestlab-review", "wiki"):
            subprocess.run(command + ["link", name] + options, check=True, capture_output=True)
        self.assertEqual(sorted(p.name for p in target.iterdir()), ["nestlab-review", "wiki"])
        subprocess.run(command + ["unlink", "wiki"] + options, check=True, capture_output=True)
        self.assertEqual([p.name for p in target.iterdir()], ["nestlab-review"])
        for args in (["link", "--all"], ["check"], ["unlink", "--all"]):
            subprocess.run(command + args + options, check=True, capture_output=True)
        self.assertEqual(list(target.iterdir()), [])

    # 도구 설정 폴더가 없으면 건너뛰는지 확인한다.
    def test_missing_tool_homes_are_skipped(self):
        self.assertEqual(self.link(), 0)
        self.assertFalse(self.skills.exists())
        self.assertIn("건너뜀", self.out)

    # 도구 설정 폴더가 하나라도 있으면 링크를 만드는지 확인한다.
    def test_one_tool_home_gets_link(self):
        (self.home / ".cursor").mkdir()
        self.assertEqual(self.link(), 0)
        self.assertTrue((self.skills / "demo").exists())

    # 같은 저장소의 이전 원본이 사라졌을 때만 새 공용 폴더로 다시 연결한다.
    def test_moved_source(self):
        (self.home / ".codex").mkdir()
        self.skills.mkdir(parents=True)
        old = self.tmp / "shared" / "skills" / "demo"
        old.mkdir(parents=True)
        entry = self.skills / "demo"
        make_link(old, entry)
        self.assertEqual(self.link(), 1)
        self.assertEqual(entry.resolve(), old.resolve())
        old.rmdir()
        self.assertEqual(self.link(), 0)
        self.assertEqual(entry.resolve(), self.source / "demo")


if __name__ == "__main__":
    unittest.main()
