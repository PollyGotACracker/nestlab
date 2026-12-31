"""폴더 링크를 통한 설정 파일 접근과 director의 로그 폴더 외부 쓰기를 검사한다."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_tool_guard import ToolGuardCase, sub_path, tool_hook


class ToolGuardLinksTest(ToolGuardCase):
    # Windows에서는 junction, 그 밖의 운영체제에서는 디렉터리 심볼릭 링크를 생성한다.
    def link_folder(self, real, link):
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(real), str(link))
        else:
            link.symlink_to(real, target_is_directory=True)

    # 로그 폴더에서 같은 저장소의 다른 폴더로 연결된 파일은 director가 수정할 수 없다.
    def test_director_log_link(self):
        link = self.root / ".agent-logs/incident"
        self.link_folder(self.root / "hooks", link)
        for runner in ("claude", "codex"):
            with self.subTest(runner=runner):
                data = {"tool_name": "Write", "agent_type": "rio", "cwd": str(self.root),
                        "tool_input": {"file_path": str(link / "check.md"), "content": "확인"}}
                self.assertIn(".agent-logs/", tool_hook.check(data, runner) or "")

    # 설정 원본과 경로가 같아도 실제 대상이 다른 설정이면 조회를 차단한다.
    def test_generated_settings_link(self):
        (self.root / ".gitignore").write_text("*.toml\n", encoding="utf-8")
        real, link = self.root / "real", self.root / "link"
        real.mkdir()
        (real / "main.toml").write_text("x", encoding="utf-8")
        self.link_folder(real, link)
        with patch.object(sub_path, "GENERATED_SETTINGS", (link / "main.toml",)):
            for command in ("grep -r x link", "rg -uuu x link", "cat link/main.toml"):
                with self.subTest(command=command):
                    self.assertIn("보안 문서", self.bash(command) or "")


if __name__ == "__main__":
    unittest.main()
