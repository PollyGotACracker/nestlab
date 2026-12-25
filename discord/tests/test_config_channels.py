"""config.json의 채널 형식, 최상위 키, 에이전트별 모델과 저장소 설정을 확인한다."""

from __future__ import annotations

import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


DISCORD_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DISCORD_ROOT / "bot"))
config_module = importlib.import_module("config")


# config.example.json을 바탕으로 채널 설정만 바꾼 원본 dict를 만든다.
def example_raw(**overrides) -> dict:
    raw = json.loads((DISCORD_ROOT / "config.example.json").read_text(encoding="utf-8"))
    raw["allowed_user_ids"] = ["7"]
    raw["allowed_guild_ids"] = ["8"]
    raw["request_channels"] = ["1"]
    raw["chat_channels"] = []
    raw.pop("archive_forum_id", None)
    raw.update(overrides)
    return raw


class ConfigChannelTests(unittest.TestCase):
    # 원본 설정 dict를 임시 파일로 쓰고 설정을 읽어 반환한다.
    def load(self, raw: dict):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            return config_module.Config.load(path)

    # 채널 항목 형식과 하루 횟수 기본값을 확인한다.
    def test_id_items_and_per_day_default(self) -> None:
        cfg = self.load(example_raw(chat_channels=[
            "10", 11, {"id": 12}, {"id": "13", "per_day": 2, "topic": "야구"},
        ]))
        self.assertEqual(cfg.chat_channels, {10, 11, 12, 13})
        self.assertEqual(cfg.chat_per_day, {10: 0, 11: 0, 12: 0, 13: 2})
        self.assertEqual(cfg.chat_topics, {13: "야구"})
        self.assertTrue(cfg.is_agent_channel(10))

    # 문자열이나 정수가 아닌 채널 id를 거부하는지 확인한다.
    def test_channel_ids_reject_non_string_or_integer_types(self) -> None:
        for value in (10.9, 10.0, True, False, None, [], {}):
            for item in (value, {"id": value}):
                with self.subTest(item=item), self.assertRaises(ValueError):
                    self.load(example_raw(chat_channels=[item]))

    # 중복 채널 id가 하나로 합쳐지는지 확인한다.
    def test_duplicate_ids_are_merged(self) -> None:
        cfg = self.load(example_raw(chat_channels=[
            {"id": "10", "per_day": 3}, 10, {"id": "10", "topic": "음악"},
        ]))
        self.assertEqual(cfg.chat_channels, {10})
        self.assertEqual(cfg.chat_per_day, {10: 3})
        self.assertEqual(cfg.chat_topics, {10: "음악"})

    # 채팅 채널만 있으면 요청 채널이 없는 것으로 처리하는지 확인한다.
    def test_only_chat_channels_means_no_request_channels(self) -> None:
        raw = example_raw(chat_channels=["10"])
        del raw["request_channels"]
        cfg = self.load(raw)
        self.assertEqual(cfg.request_channels, set())
        self.assertEqual(cfg.chat_channels, {10})

    # 알 수 없는 최상위 키를 거부하는지 확인한다.
    def test_unknown_top_level_keys_are_rejected(self) -> None:
        raw = example_raw(zeta=1, alpha=[])
        with self.assertRaises(ValueError) as caught:
            self.load(raw)
        self.assertEqual(
            str(caught.exception),
            "알 수 없는 설정 키: alpha, zeta",
        )

    # 요청 채널과 채팅 채널의 겹침을 거부하는지 확인한다.
    def test_overlap_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "request_channels와 chat_channels에 같은 채널이 있습니다: 1"):
            self.load(example_raw(chat_channels=["1"]))

    # 아카이브 포럼이 채팅 채널에만 있는 설정을 거부하는지 확인한다.
    def test_archive_forum_only_in_chat_is_rejected(self) -> None:
        raw = example_raw(archive_forum_id="20", chat_channels=["20"])
        with self.assertRaises(ValueError):
            self.load(raw)
        raw = example_raw(archive_forum_id="20", request_channels=["20"], chat_channels=[{"id": "20"}])
        with self.assertRaisesRegex(ValueError, "chat_channels"):
            self.load(raw)

    # 채널이 모두 비어 있는 설정을 거부하는지 확인한다.
    def test_empty_channels_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "request_channels나 chat_channels에 Discord 채널을"):
            self.load(example_raw(request_channels=[], chat_channels=[]))

    # 잘못된 채널 항목을 거부하는지 확인한다.
    def test_invalid_items_are_rejected(self) -> None:
        for item, pattern in (
            ({"per_day": 1}, "chat_channels의 항목에 id가 없습니다"),
            ({"id": "10", "per_day": -1}, "per_day는 0 이상"),
            ({"id": "10", "topic": " "}, "topic이 비어 있습니다"),
        ):
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, pattern):
                self.load(example_raw(chat_channels=[item]))

    # 에이전트의 모델과 effort가 채널 값보다 먼저 쓰이고, 없으면 채널 값을 따르는지 확인한다.
    def test_agent_model_and_effort_override_channel(self) -> None:
        raw = example_raw(request_channels=[{"id": "1", "model": "claude/claude-x", "effort": "low"}])
        for item in raw["agents"]:
            item.pop("model", None)
            item.pop("effort", None)
        raw["agents"][0].update(model="codex/gpt-x", effort="high")
        cfg = self.load(raw)
        channel = SimpleNamespace(id=1)
        self.assertEqual(cfg.chat_model_for(channel, cfg.agents[0]), ("codex/gpt-x", "high"))
        self.assertEqual(cfg.chat_model_for(channel, cfg.agents[1]), ("claude/claude-x", "low"))

    # 허용 목록에 없는 에이전트 effort를 거부하는지 확인한다.
    def test_unknown_agent_effort_is_rejected(self) -> None:
        raw = example_raw()
        raw["agents"][0]["effort"] = "ultra"
        with self.assertRaisesRegex(ValueError, "effort는"):
            self.load(raw)

    # 서비스나 이름이 없는 모델과 소유자가 없는 저장소 설정을 거부하는지 확인한다.
    def test_incomplete_model_and_repositories_are_rejected(self) -> None:
        raw = example_raw()
        for model in ("codex/", "claude-x", "gpt-x", "other/x"):
            raw["agents"][0]["model"] = model
            with self.subTest(model=model), self.assertRaisesRegex(ValueError, "형식으로 적어야"):
                self.load(raw)
        with self.assertRaisesRegex(ValueError, "repositories.owner"):
            self.load(example_raw(repositories={"owner": " "}))

    # 토큰 없는 저장소 설정과 저장소 설정 생략을 허용하는지 확인한다.
    def test_repositories_token_is_optional(self) -> None:
        self.assertEqual(self.load(example_raw(repositories={"owner": "me"})).repositories.token, "")
        raw = example_raw()
        raw.pop("repositories", None)
        self.assertIsNone(self.load(raw).repositories)


if __name__ == "__main__":
    unittest.main()
