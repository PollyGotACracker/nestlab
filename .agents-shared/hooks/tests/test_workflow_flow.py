"""작업 로그가 선택 사항인지와 압축 후 현재 작업의 복원 범위를 확인한다."""
import json
import re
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
    # 두 실행기의 작업 중 기록 요청과 압축 직전 출력, 기록 후 안내 해제를 확인한다.
    def test_handoff(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            status, = create(root, TASK, "작업")
            log = root / "usage.jsonl"
            data = dict(cwd=temp, agent_type="assistant", transcript_path=str(log), trigger="auto")
            initial = status.read_text(encoding="utf-8")
            for runner in ("claude", "codex"):
                status.write_text(initial, encoding="utf-8")
                row = (dict(type="assistant", message=dict(usage=dict(input_tokens=200000))) if runner == "claude"
                       else dict(type="event_msg", payload=dict(type="token_count",
                                 info=dict(last_token_usage=dict(total_tokens=200000)))))
                log.write_text(json.dumps(dict(row, timestamp="2026-01-01T00:00:00Z")), encoding="utf-8")
                post = dict(data, hook_event_name="PostToolUse")
                pre = dict(data, hook_event_name="PreCompact")
                self.assertIn("작업 로그에", monitor.handoff(post, runner)["hookSpecificOutput"]["additionalContext"])
                self.assertEqual(monitor.handoff(dict(post, agent_id="child"), runner), {})
                sent = ({"type": "attachment", "attachment": {"type": "hook_additional_context", "content": [monitor.REQUEST]}} if runner == "claude" else
                        {"type": "response_item", "payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": monitor.REQUEST}]}})
                crossed = log.read_text(encoding="utf-8")
                log.write_text(crossed + "\n" + json.dumps(sent), encoding="utf-8")
                self.assertEqual(monitor.handoff(post, runner), {})
                log.write_text(crossed, encoding="utf-8")
                self.assertIn("다음 작업", str(monitor.handoff(pre, runner)))
                self.assertIn("작업 로그에", monitor.check(data, runner)[0])
                status.write_text(re.sub(r"(### 다음 작업\s+)<[^>]+>", r"\1설치 검증", initial), encoding="utf-8")
                self.assertEqual(monitor.handoff(post, runner), {})
                self.assertEqual(monitor.handoff(pre, runner), {})
                self.assertEqual(monitor.check(data, runner), (None, monitor.USER_NOTICE if runner == "claude" else monitor.NOTICE))
                boundary = {"subtype": "compact_boundary"} if runner == "claude" else {"type": "compacted"}
                with log.open("a", encoding="utf-8") as stream:
                    stream.write("\n" + json.dumps(boundary) + "\n")
                    stream.write(json.dumps(dict(row, timestamp="2099-01-01T00:00:00Z")))
                self.assertIn("작업 로그에", monitor.check(data, runner)[0])

    # 사용자 설정과 분리한 임시 프로젝트에서 실제 로더에 입력한다.
    def load(self, root, role, source, runner="codex"):
        data = {"cwd": str(root), "agent_type": role, "hook_event_name": "SessionStart", "source": source}
        options = ["--include-role"] if runner == "codex" else []
        output = subprocess.check_output([sys.executable, "-B", str(HOOKS / "agent_loader/index.py"), *options],
                                         input=json.dumps(data).encode())
        return json.loads(output)["hookSpecificOutput"]["additionalContext"]

    # 경과 문서가 없어도 메인 세션에는 작업 로그 기록과 compact 실행을 안내하고, 서브에이전트에는 안내하지 않는다.
    def test_simple_work(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(monitor, "context_usage", return_value=(200000, float("inf"), "")):
            root = Path(temp).resolve()
            for role in ("assistant", "director"):
                data = {"cwd": temp, "agent_type": role, "tool_name": "Write", "tool_input": {"file_path": "memo.md"}}
                record_tool(data, "claude")
                for runner in ("claude", "codex"):
                    self.assertEqual(monitor.check(data, runner), (monitor.CONTEXT_REASON, monitor.NOTICE))
                    self.assertEqual(monitor.check(dict(data, agent_id="child"), runner), (None, None))
                    post = monitor.handoff(dict(data, hook_event_name="PostToolUse"), runner)
                    self.assertEqual(post["hookSpecificOutput"]["additionalContext"], monitor.REQUEST)
                    compact = monitor.handoff(dict(data, hook_event_name="PreCompact"), runner)
                    self.assertEqual(bool(compact), runner == "claude")
                self.assertFalse((root / ".agent-logs").exists())

    # 두 실행기에서 압축 직후에만 이번 세션의 작업 로그 검토를 안내한다.
    def test_compact_review(self):
        with tempfile.TemporaryDirectory() as temp:
            for runner in ("codex", "claude"):
                for role in ("assistant", "director"):
                    context = self.load(temp, role, "compact", runner)
                    self.assertIn("이번 세션의 작업 로그", context)
                    self.assertIn("지시 충돌과 누락", context)
                    self.assertNotIn("이번 세션의 작업 로그", self.load(temp, role, "startup", runner))
                self.assertIn("이번 세션의 작업 로그", self.load(temp, "worker", "compact", runner))

    # 압축 직후 선택된 미완료 작업의 다음 작업을 안내한다.
    def test_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            status, = create(root, TASK, "색인 전용 제목")
            initial = status.read_text(encoding="utf-8")
            text = re.sub(r"(### 다음 작업\s+)<[^>]+>", r"\1선택 경로 검증", initial)
            status.write_text(text, encoding="utf-8")
            for role in ("assistant", "director"):
                self.assertNotIn("선택 경로 검증", self.load(root, role, "startup"))
                context = self.load(root, role, "compact")
                self.assertIn("지시 충돌과 누락", context)
                self.assertIn("다음 작업: 선택 경로 검증", context)
                self.assertNotIn("색인 전용 제목", context)
            self.assertIn("선택 경로 검증", self.load(root, "worker", "compact"))
            status.write_text(text.replace("작업 단계: 계획", "작업 단계: 완료"), encoding="utf-8")
            record_tool({"cwd": temp, "agent_type": "assistant", "tool_name": "Write",
                         "tool_input": {"file_path": str(status)}}, "claude")
            self.assertIsNone(selected_status(root))
            self.assertRegex(status.read_text(encoding="utf-8"), r"완료 시각: \d{4}\.\d{2}\.\d{2}")
            self.assertNotIn("선택 경로 검증", self.load(root, "director", "compact"))


if __name__ == "__main__":
    unittest.main()
