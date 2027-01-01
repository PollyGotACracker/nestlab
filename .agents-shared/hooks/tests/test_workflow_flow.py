"""작업 문서가 선택 사항인지와 압축 후 현재 작업의 복원 범위를 확인한다."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS), str(HOOKS / "common")]

import context_monitor.index as monitor
from sub_task_docs import create
from sub_task_index import selected_status
from task_tracker.index import record_tool

TASK = "20261219-120000-flow"


class WorkflowFlow(unittest.TestCase):
    # 사용자 설정과 분리한 임시 프로젝트에서 실제 로더에 입력한다.
    def load(self, root, role, source):
        data = {"cwd": str(root), "agent_type": role, "hook_event_name": "SessionStart", "source": source}
        output = subprocess.check_output([sys.executable, "-B", str(HOOKS / "agent_loader/index.py"), "--include-role"],
                                         input=json.dumps(data).encode())
        return json.loads(output)["hookSpecificOutput"]["additionalContext"]

    # 선택한 문서가 없으면 진행 중인 작업에 한해 기록을 안내하고 문서 생성은 에이전트에게 맡긴다.
    def test_simple_work(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(monitor, "context_usage", return_value=(200000, False)):
            root = Path(temp).resolve()
            for role in ("assistant", "director"):
                data = {"cwd": temp, "agent_type": role, "tool_name": "Write", "tool_input": {"file_path": "memo.md"}}
                record_tool(data, "claude")
                for runner in ("claude", "codex"):
                    self.assertEqual(monitor.check(data, runner)[0], "컨텍스트가 200,000 토큰 이상입니다. 경과 문서를 작성하십시오.")
                self.assertFalse((root / ".agent-logs").exists())

    # 기록한 작업은 압축 후 두 역할에 다음 작업만 전달한다. 완료한 작업은 복원하지 않는다.
    def test_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            status, = create(root, TASK, "색인 전용 제목")
            initial = status.read_text(encoding="utf-8")
            text = initial + "\n- 다음 작업: 선택 경로 검증\n"
            status.write_text(text, encoding="utf-8")
            for role in ("assistant", "director"):
                self.assertNotIn("선택 경로 검증", self.load(root, role, "startup"))
                context = self.load(root, role, "compact")
                self.assertIn("다음 작업: 선택 경로 검증", context)
                self.assertNotIn("색인 전용 제목", context)
            self.assertNotIn("선택 경로 검증", self.load(root, "worker", "compact"))
            status.write_text(text.replace("작업 단계: 진행 중", "작업 단계: 완료"), encoding="utf-8")
            record_tool({"cwd": temp, "agent_type": "assistant", "tool_name": "Write",
                         "tool_input": {"file_path": str(status)}}, "claude")
            self.assertIsNone(selected_status(root))
            self.assertRegex(status.read_text(encoding="utf-8"), r"완료 시각: \d{4}\.\d{2}\.\d{2}")
            self.assertNotIn("선택 경로 검증", self.load(root, "director", "compact"))


if __name__ == "__main__":
    unittest.main()
