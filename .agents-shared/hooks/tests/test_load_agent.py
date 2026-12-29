"""load_agent의 이벤트별 출력을 확인한다."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "load_agent.py"


class LoadAgentTest(unittest.TestCase):
    # hook 이벤트 이름, 실행 인자와 에이전트 이름을 넣어 실행하고 추가 맥락을 반환한다.
    def context(self, event: str, *args: str, agent: str | None = "buddy") -> str:
        payload = json.dumps({"hook_event_name": event, **({"agent_type": agent} if agent else {})})
        result = subprocess.run([sys.executable, str(HOOK), *args], input=payload, capture_output=True,
                                encoding="utf-8", check=True)
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_user_prompt_gets_only_tone_reminder(self) -> None:
        self.assertEqual(self.context("UserPromptSubmit"), "Persona의 Tone Guide를 적용하십시오.")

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


if __name__ == "__main__":
    unittest.main()
