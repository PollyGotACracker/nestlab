"""입력과 Discord 응답을 대체해 set_discord_config의 새 설정 생성과 기존 설정 수정을 검증한다."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from discord_configurator import index as tool

EXAMPLE = json.loads(tool.EXAMPLE_PATH.read_text(encoding="utf-8"))
USER, GUILD, ROOM, TALK = ("1" * 18, "2" * 18, "3" * 18, "4" * 18)


class SetDiscordConfigTests(unittest.TestCase):
    # 답 목록으로 질문을 진행하고 저장한 설정과 화면 출력을 반환한다.
    def build(self, current, answers):
        output = io.StringIO()
        reply = Mock(side_effect=answers)
        with (
            patch("builtins.input", reply), patch.object(tool.getpass, "getpass", reply), redirect_stdout(output),
            patch.object(tool, "read_application", lambda token: None if token == "bad" else {"id": "9", "flags": 0}),
            tempfile.TemporaryDirectory() as folder,
        ):
            path = Path(folder) / "config.json"
            tool.save_config(tool.build_config(current, EXAMPLE), path)
            return json.loads(path.read_text(encoding="utf-8")), output.getvalue()

    # 틀린 ID와 토큰은 다시 묻고, Claude만 고르면 모든 모델이 Claude가 되는지 확인한다.
    def test_new_config_retries_wrong_values(self) -> None:
        config, output = self.build(None, [
            "내이름", USER, GUILD, ROOM, "",
            "", "bad", "tok", "1", "", "", "", "", "",
        ])
        self.assertEqual([agent["name"] for agent in config["agents"]], ["nico"])
        self.assertEqual(config["request_channels"], [ROOM])
        self.assertNotIn("codex/", json.dumps(config))
        self.assertNotIn("repositories", config)
        self.assertIn("17~20자리", output)
        self.assertIn("거부한 토큰", output)

    # Codex 선택, 자율 채팅 횟수와 저장소 설정이 저장되는지 확인한다.
    def test_new_config_with_codex_and_repositories(self) -> None:
        config, _ = self.build(None, [USER, GUILD, ROOM, TALK, "2", "", "tok", "2", "", "", "", "", "me", ""])
        self.assertTrue(config["agents"][0]["model"].startswith("codex/"))
        self.assertEqual(config["chat_channels"], [{"id": TALK, "per_day": 2}])
        self.assertEqual(config["repositories"], {"owner": "me"})

    # 모든 에이전트에 AI 서비스를 묻는지 확인한다.
    def test_every_agent_can_use_codex(self) -> None:
        config, _ = self.build(None, [USER, GUILD, ROOM, "", *["tok", "2"] * 6, "", ""])
        self.assertEqual(len(config["agents"]), 6)
        self.assertTrue(all(agent["model"].startswith("codex/") for agent in config["agents"]))

    # 페퍼가 있으면 포럼과 위키 저장소를 묻고, 이미 입력한 채널은 다시 묻고 소유자는 앞의 값을 쓰는지 확인한다.
    def test_archive_forum(self) -> None:
        config, output = self.build(None, [
            USER, GUILD, ROOM, ROOM, "", "", "", "", "", "tok", "", "", "me", "", TALK, "me/wiki", "wiki", "ghtoken",
        ])
        self.assertEqual(config["request_channels"], [TALK, ROOM])
        self.assertEqual(config["archive_forum_id"], TALK)
        self.assertEqual(config["archive_repository"], {"owner": "me", "repo": "wiki", "token": "ghtoken"})
        self.assertIn("이미 입력한 채널", output)

    # 지식 저장소 토큰을 건너뛰면 지식 저장소 없이 나머지 설정을 저장하는지 확인한다.
    def test_archive_token_can_be_skipped(self) -> None:
        config, output = self.build(None, [
            USER, GUILD, ROOM, "", "", "", "", "", "tok", "", "", "me", "", TALK, "wiki", "",
        ])
        self.assertEqual(config["request_channels"], [ROOM])
        self.assertNotIn("archive_forum_id", config)
        self.assertNotIn("archive_repository", config)
        self.assertIn("건너뜁니다", output)

    # 기존 설정에서 Enter만 누르면 값을 유지하고 이전 모델 형식만 바꾸는지 확인한다.
    def test_existing_config_is_kept(self) -> None:
        current = json.loads(json.dumps(EXAMPLE))
        current.update(
            allowed_user_ids=[USER], allowed_guild_ids=[GUILD], chat_channels=[],
            request_channels=[TALK, {"id": ROOM, "model": "claude-x"}], archive_forum_id=TALK,
        )
        current["chat"]["model"] = "claude-y"
        config, _ = self.build(current, [""] * 30)
        self.assertEqual(config["request_channels"], [TALK, {"id": ROOM, "model": "claude/claude-x"}])
        self.assertEqual(config["chat"]["model"], "claude/claude-y")
        self.assertEqual(config["agents"], EXAMPLE["agents"])
        self.assertEqual(config["archive_repository"], EXAMPLE["archive_repository"])

    # 같은 채팅 채널의 항목은 합치고, Claude 전용 설정의 모델 값은 Enter로 유지하는지 확인한다.
    def test_split_channel_entries_and_models_are_kept(self) -> None:
        current = json.loads(json.dumps(EXAMPLE))
        current.update(allowed_user_ids=[USER], allowed_guild_ids=[GUILD], request_channels=[ROOM],
                       chat_channels=[{"id": TALK, "per_day": 3}, {"id": TALK, "topic": "news"}])
        for agent in current["agents"]:
            agent.pop("model", None)
        current["chat"]["router_model"] = "codex/router"
        for key in ("archive_forum_id", "archive_repository"):
            current.pop(key, None)
        config, _ = self.build(current, [""] * 30)
        self.assertEqual(config["chat_channels"], [{"id": TALK, "per_day": 3, "topic": "news"}])
        self.assertEqual(config["chat"]["router_model"], "codex/router")

    # 요청 채널로 옮긴 기존 채팅 채널은 채팅 채널에서 제외하는지 확인한다.
    def test_chat_channel_moved_to_requests(self) -> None:
        current = json.loads(json.dumps(EXAMPLE))
        current.update(allowed_user_ids=[USER], allowed_guild_ids=[GUILD], request_channels=[ROOM],
                       chat_channels=[{"id": TALK, "per_day": 1}])
        for key in ("archive_forum_id", "archive_repository"):
            current.pop(key, None)
        config, _ = self.build(current, ["", "", TALK] + [""] * 30)
        self.assertEqual(config["request_channels"], [TALK])
        self.assertEqual(config["chat_channels"], [])

    # 봇이 읽지 못하는 설정은 저장하지 않고 기존 파일을 유지하는지 확인한다.
    def test_invalid_config_keeps_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text("old", encoding="utf-8")
            with self.assertRaises((ValueError, SystemExit)):
                tool.save_config({**EXAMPLE, "chat_channels": [], "request_channels": []}, path)
            self.assertEqual([item.read_text(encoding="utf-8") for item in Path(folder).iterdir()], ["old"])


if __name__ == "__main__":
    unittest.main()
