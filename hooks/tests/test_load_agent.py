"""load_agent의 이벤트별 출력을 확인한다."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "load_agent.py"


class LoadAgentTest(unittest.TestCase):
    # hook 이벤트 이름을 넣어 실행하고 추가 맥락을 반환한다.
    def context(self, event: str) -> str:
        payload = json.dumps({"hook_event_name": event, "agent_type": "buddy"})
        result = subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True,
                                encoding="utf-8", check=True)
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_user_prompt_gets_only_tone_reminder(self) -> None:
        self.assertEqual(self.context("UserPromptSubmit"), "Persona의 Tone Guide를 적용하십시오.")

    def test_session_start_gets_persona_document(self) -> None:
        self.assertTrue(self.context("SessionStart").startswith("# Persona"))


if __name__ == "__main__":
    unittest.main()
