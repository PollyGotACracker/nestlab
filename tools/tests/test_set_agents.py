#!/usr/bin/env python3
"""임시 폴더에서만 set_agents install가 미설치 도구를 건너뛰는지 검증한다."""
from __future__ import annotations

import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_manager import index as set_agents


class SetAgentsTest(unittest.TestCase):
    # 임시 폴더와 원본 폴더를 준비한다.
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.source = self.tmp / "src"
        self.source.mkdir()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.dest = self.home / ".codex" / "agents"

    # install 모드를 실행해 종료 코드와 출력을 보관하는 보조 함수이다.
    def install(self) -> int:
        installs = [("Codex", self.source, self.dest)]
        with mock.patch.object(set_agents, "TARGETS", installs), contextlib.redirect_stdout(io.StringIO()) as out:
            code = set_agents.run("install")
        self.out = out.getvalue()
        return code

    # 도구 설정 폴더가 없으면 건너뛰는지 확인한다.
    def test_missing_tool_home_is_skipped(self):
        self.assertEqual(self.install(), 0)
        self.assertFalse((self.home / ".codex").exists())
        self.assertIn("건너뜀", self.out)

    # 도구 설정 폴더가 있으면 복사하는지 확인한다.
    def test_existing_tool_home_gets_install(self):
        (self.home / ".codex").mkdir()
        self.assertEqual(self.install(), 0)
        self.assertNotEqual(self.dest.resolve(), self.source)
        self.assertTrue((self.dest / ".nestlab-copy").is_file())
        (self.source / "agent.toml").write_text("v2")
        self.assertEqual(self.install(), 0)
        self.assertEqual((self.dest / "agent.toml").read_text(), "v2")
        (self.dest / "agent.toml").write_text("personal")
        with mock.patch.object(set_agents, "TARGETS", [("Codex", self.source, self.dest)]):
            self.assertEqual(set_agents.run("uninstall"), 1)
        self.assertEqual((self.dest / "agent.toml").read_text(), "personal")


if __name__ == "__main__":
    unittest.main()
