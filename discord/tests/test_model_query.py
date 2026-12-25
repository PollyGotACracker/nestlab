"""모델 이름에 따른 실행 선택과 Codex 출력 변환을 확인한다."""

from __future__ import annotations

import importlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import aiohttp
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, create_sdk_mcp_server, tool

DISCORD_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DISCORD_ROOT / "bot"))
model_query = importlib.import_module("model_query")
prompts = importlib.import_module("prompts")


# 이벤트 dict 목록을 codex exec의 JSONL 출력으로 만든다.
def jsonl(*events: dict) -> str:
    return "\n".join(json.dumps(event) for event in events)


# 실행 서비스와 전달받은 모델 이름을 내는 가짜 질의를 만든다.
def fake_source(name: str):
    async def source(*, prompt, options):
        yield f"{name}:{options.model}"
    return source


DONE = {"type": "turn.completed", "usage": {"input_tokens": 3, "output_tokens": 1}}


class ModelQueryTests(unittest.IsolatedAsyncioTestCase):
    # 모델 이름의 접두사만으로 실행 방법이 바뀌고, Claude에는 접두사 없는 이름을 전달하는지 확인한다.
    async def test_model_prefix_selects_runner(self) -> None:
        with (
            patch.object(model_query, "claude_query", fake_source("claude")),
            patch.object(model_query, "codex_query", fake_source("codex")),
        ):
            for model, expected in (("claude/claude-x", "claude:claude-x"), ("codex/gpt-x", "codex:codex/gpt-x")):
                with self.subTest(model=model):
                    options = ClaudeAgentOptions(model=model)
                    self.assertEqual([m async for m in model_query.query(prompt="p", options=options)], [expected])

    # 도구 목록이 Codex의 웹 검색과 셸 사용 여부를 정하는지 확인한다.
    def test_tools_control_codex_capabilities(self) -> None:
        full = model_query.codex_arguments(ClaudeAgentOptions(model="codex/gpt-x", tools=["Read", "WebSearch"]), None, {})
        bare = model_query.codex_arguments(ClaudeAgentOptions(model="codex/gpt-x", tools=[]), None, {})
        self.assertEqual(full[full.index("--model") + 1], "gpt-x")
        self.assertIn("web_search='live'", full)
        self.assertNotIn("shell_tool", full)
        self.assertIn("web_search='disabled'", bare)
        self.assertIn("shell_tool", bare)

    # 봇의 도구를 토큰이 맞는 요청에만 실행하고, 블록이 끝나면 접속을 받지 않는지 확인한다.
    async def test_discord_tools_are_served_with_token(self) -> None:
        questions: list[str] = []

        @tool("poll_create", "투표를 올린다.", {"question": str})
        async def poll_create(args):
            questions.append(args["question"])
            return {"content": [{"type": "text", "text": "완료"}]}

        servers = {"director": create_sdk_mcp_server("director", tools=[poll_create])}
        call = {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "poll_create", "arguments": {"question": "점심?"}},
        }
        async with aiohttp.ClientSession(headers={"Accept": "application/json, text/event-stream"}) as session:
            async with model_query.serve_tools(servers, "right") as urls:
                statuses = []
                for token in ("wrong", "right"):
                    headers = {"Authorization": f"Bearer {token}"}
                    async with session.post(urls["director"], json=call, headers=headers) as response:
                        statuses.append(response.status)
                        body = await response.text()
            self.assertEqual(statuses, [401, 200])
            self.assertIn("완료", body)
            self.assertEqual(questions, ["점심?"])
            with self.assertRaises(aiohttp.ClientConnectionError):
                await session.post(urls["director"], json=call)

    # 연결한 도구의 이름을 Codex 입력에 포함하고, 도구가 없으면 안내하지 않는지 확인한다.
    def test_discord_tool_names_are_in_input(self) -> None:
        name = "mcp__director__poll_create"
        self.assertIn(name, model_query.codex_input("p", ClaudeAgentOptions(tools=["Read", name])))
        self.assertNotIn("Discord 전용 도구", model_query.codex_input("p", ClaudeAgentOptions(tools=["Read"])))

    # 마지막 답과 웹 및 셸 사용 기록을 SDK 메시지로 바꾸는지 확인한다.
    def test_events_become_answer_and_evidence(self) -> None:
        messages = model_query.parse_codex_events(jsonl(
            {"type": "item.completed", "item": {"id": "1", "type": "agent_message", "text": "찾아볼게요"}},
            {"type": "item.completed", "item": {
                "id": "2", "type": "web_search", "query": "q",
                "action": {"type": "open_page", "url": "https://example.com/a"},
            }},
            {"type": "item.completed", "item": {
                "id": "3", "type": "command_execution", "command": "rg login", "status": "failed",
            }},
            {"type": "item.completed", "item": {"id": "4", "type": "agent_message", "text": "답\n[[next:stop]]"}},
            DONE,
        ), "codex/gpt-x")
        self.assertIsInstance(messages[-1], ResultMessage)
        self.assertEqual(messages[-1].result, "답\n[[next:stop]]")
        self.assertEqual(messages[-1].usage, DONE["usage"])
        records: list[str] = []
        for message in messages:
            prompts.collect_tool_evidence(message, {}, records)
        self.assertEqual(records, [
            "사용 WebFetch: https://example.com/a", "확인 WebFetch: https://example.com/a",
            "사용 Shell", "실패 및 미확인 Shell",
        ])

    # 한도 초과와 중간에 끊긴 출력을 답으로 처리하지 않는지 확인한다.
    def test_failed_or_incomplete_turn_raises(self) -> None:
        answer = {"type": "item.completed", "item": {"id": "1", "type": "agent_message", "text": "부분 답"}}
        for events, pattern in (
            ((answer, {"type": "turn.failed", "error": {"message": "usage limit"}}), "usage limit"),
            ((answer,), "응답 없음"),
            ((), "응답 없음"),
        ):
            with self.subTest(events=events), self.assertRaisesRegex(RuntimeError, pattern):
                model_query.parse_codex_events(jsonl(*events), "codex/gpt-x")


if __name__ == "__main__":
    unittest.main()
