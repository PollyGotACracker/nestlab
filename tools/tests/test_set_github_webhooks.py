"""gh 실행을 대체해 set_github_webhooks의 대상 선택과 중복 방지를 검증한다."""
from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from github_webhook_registrar import index as tool

URL = "https://discord.com/api/webhooks/1/abc"


class SetGithubWebhooksTests(unittest.TestCase):
    # 제외 저장소, 비공개 저장소와 이미 연결한 저장소에는 등록하지 않는지 확인한다.
    def test_registers_only_new_targets(self) -> None:
        sent = {}

        def fake_gh(*arguments, payload=None):
            if arguments[0] == "repo":
                names = {"me/nestlab": False, "me/new": False, "me/old": False, "me/secret": True}
                return json.dumps([{"nameWithOwner": name, "isPrivate": hidden} for name, hidden in names.items()])
            if payload:
                sent[arguments[1]] = payload["config"]["url"]
                return ""
            return json.dumps([{"config": {"url": f"{URL}/github"}}] if "old" in arguments[1] else [])

        with (
            patch.object(tool, "run_gh", fake_gh), patch.object(tool.shutil, "which", lambda name: name),
            patch("builtins.input", side_effect=["wrong", URL, "", "", "y"]),
            patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO())), patch.object(sys, "stderr", io.TextIOWrapper(io.BytesIO())),
            redirect_stdout(io.TextIOWrapper(io.BytesIO())) as output,
        ):
            self.assertEqual(tool.main(), 0)
            output.flush()
            self.assertIn("  - me/new\n  - me/old", output.buffer.getvalue().decode().replace("\r\n", "\n"))
        self.assertEqual(sent, {"repos/me/new/hooks": f"{URL}/github"})


if __name__ == "__main__":
    unittest.main()
