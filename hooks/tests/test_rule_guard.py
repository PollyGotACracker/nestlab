"""저장소별 규칙 열람 검사 범위를 검증한다."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rule_guard"))
import index as entry
import sub_rules as guard


class RuleGuardTests(unittest.TestCase):
    # 훅과 도구의 각 규칙을 읽은 후에만 편집을 허용한다.
    def test_rule_path(self):
        for kind in ("hook", "tool"):
            doc = f"rules/{kind}-rules.md"
            for prefix in ("", ".agents-shared/"):
                name = f"{prefix}{kind}s/demo.py"
                data = {"cwd": str(guard.ROOT), "tool_name": "Edit", "tool_input": {"file_path": name}}
                with self.subTest(name=name), patch.object(guard, "read_session", return_value=[]) as session:
                    self.assertIn(doc, guard.check(data))
                    session.return_value = [{"calls": [("Read", {"file_path": doc})]}]
                    self.assertIsNone(guard.check(data))

    # 다른 저장소에서 같은 상대 경로를 수정할 때는 세션 기록을 조회하지 않는다.
    def test_external(self):
        data = {"cwd": str(guard.ROOT.parent), "tool_name": "Edit", "tool_input": {"file_path": "hooks/demo.py"}}
        with patch.object(guard, "read_session") as session:
            self.assertIsNone(guard.check(data))
            session.assert_not_called()

    # 기존 읽기 도구와 Codex의 직접 커맨드 및 중첩 커맨드를 구분한다.
    def test_rule_reads(self):
        doc = "rules/hook-rules.md"
        cmd = f"Get-Content -Encoding UTF8 C:/repo/{doc}"
        for name, args, expected in [
            ("Read", {"file_path": doc}, True), ("Bash", {"command": f"cat {doc}"}, True),
            ("PowerShell", {"command": cmd}, True), ("exec_command", {"cmd": cmd}, True),
            ("exec", {"input": 'await tools.exec_command({cmd:"' + cmd + '"})'}, True),
            ("exec", {"input": 'await tools.exec_command({cmd:"Write-Output ' + doc + '"})'}, False),
            ("exec_command", {"cmd": cmd + ".bak"}, False), ("apply_patch", {"input": cmd}, False),
            ("Grep", {"pattern": ".", "path": doc}, True), ("Bash", {"command": f"rg -n . {doc}"}, True),
            ("PowerShell", {"command": f"Select-String . {doc}"}, True),
        ]:
            with self.subTest(name=name, args=args), patch.object(guard, "read_session", return_value=[{"calls": [(name, args)]}]):
                self.assertEqual(guard.rules_read({}, doc), expected)

    # 결과가 오류인 읽기 호출은 읽은 것으로 보지 않는다.
    def test_rule_read_failed_call(self):
        doc = "rules/hook-rules.md"
        entries = [{"calls": [("Read", {"file_path": doc})], "ids": ["t1"]}, {"calls": [], "outcomes": {"t1": False}}]
        with patch.object(guard, "read_session", return_value=entries):
            self.assertFalse(guard.rules_read({}, doc))
        entries[1]["outcomes"] = {"t1": True}
        with patch.object(guard, "read_session", return_value=entries):
            self.assertTrue(guard.rules_read({}, doc))
