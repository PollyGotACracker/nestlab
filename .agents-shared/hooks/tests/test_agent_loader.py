"""agent_loader의 이벤트별 출력을 확인한다."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "agent_loader/index.py"


class LoadAgentTest(unittest.TestCase):
    # hook 이벤트 이름, 실행 인자와 에이전트 이름을 넣어 실행하고 추가 맥락을 반환한다.
    def context(self, event: str, *args: str, agent: str | None = "buddy") -> str:
        payload = json.dumps({"hook_event_name": event, **({"agent_type": agent} if agent else {})})
        result = subprocess.run([sys.executable, str(HOOK), *args], input=payload, capture_output=True,
                                encoding="utf-8", check=True)
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    # Codex 서브에이전트에는 사용자 요청 대신 시작 시점에 말투 안내를 한 번 전달한다.
    def test_tone_reminder(self) -> None:
        reminder = "모든 응답에 Persona의 말투와 감정 표현을 적용하십시오."
        self.assertEqual(self.context("UserPromptSubmit"), reminder)
        self.assertEqual(self.context("UserPromptSubmit", "--include-role", "--default-role", "buddy",
                                      agent=None), reminder)
        self.assertEqual(self.context("UserPromptSubmit", "--include-role", agent="rio"), reminder)
        context = self.context("SubagentStart", "--include-role", agent="rio")
        self.assertLess(context.index(reminder), context.index("# Role\n"))
        self.assertEqual(context.count(reminder), 1)
        self.assertNotIn(reminder, self.context("SubagentStart", agent="rio"))

    def test_session_start_gets_persona_document(self) -> None:
        self.assertTrue(self.context("SessionStart").startswith("# Persona"))

    # 시스템 프롬프트로 지침을 받는 실행에는 성향만, Codex와 에이전트를 지정하지 않은 실행에는 지침까지 출력한다.
    def test_role_document_only_when_not_in_system_prompt(self) -> None:
        for event in ("SessionStart", "SubagentStart"):
            for agent in ("buddy", "rio"):
                with self.subTest(event=event, agent=agent):
                    self.assertNotIn("# Role\n", self.context(event, agent=agent))
                    self.assertIn("# Role\n", self.context(event, "--include-role", agent=agent))
        self.assertIn("# Role\n", self.context("SessionStart", "--default-role", "buddy", agent=None))

    # 저장소에 정의되지 않은 에이전트에는 출력 없이 정상 종료한다.
    def test_unknown_agent_gets_no_output(self) -> None:
        for event in ("SubagentStart", "SessionStart", "UserPromptSubmit"):
            with self.subTest(event=event):
                payload = json.dumps({"hook_event_name": event, "agent_type": "Explore"})
                result = subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True, encoding="utf-8")
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    # 저장소에 정의되지 않은 에이전트의 메인 세션에도 압축 직후 작업 로그 대조를 안내하고, 서브에이전트에는 안내하지 않는다.
    def test_unknown_agent_gets_compact_review(self) -> None:
        for extra, expected in (({}, True), ({"agent_id": "a1"}, False)):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as folder:
                payload = json.dumps({"hook_event_name": "SessionStart", "source": "compact", "agent_type": "Explore",
                                      "cwd": folder, **extra})
                result = subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True, encoding="utf-8")
                self.assertEqual("이번 세션의 작업 로그" in result.stdout, expected)
                self.assertNotIn("# Persona", result.stdout)


if __name__ == "__main__":
    unittest.main()
