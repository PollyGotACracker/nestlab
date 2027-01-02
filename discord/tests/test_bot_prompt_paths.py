"""Discord 프롬프트가 원본 파일에서 구성되는지 확인한다."""

from __future__ import annotations

import importlib
import sys
import tempfile
import unittest
from pathlib import Path


DISCORD_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = DISCORD_ROOT.parent
sys.path.insert(0, str(DISCORD_ROOT / "bot"))
bot = importlib.import_module("bot")
config_module = importlib.import_module("config")
prompts_module = importlib.import_module("prompts")


# .agents-shared/agents의 역할 전체로 명단을 만든다.
def roster_agents() -> list:
    return [
        bot.AgentConfig(role=role, name=name, korean_name=name, token="", tools=[])
        for role, name in bot.discover_agents(PROJECT_ROOT).items()
    ]


# 지식 저장소 없이 한 역할의 채팅 시스템 프롬프트를 만든다.
def build_prompt(agent, agents: list) -> str:
    return bot.build_request_system_prompt(
        root=PROJECT_ROOT,
        role=agent.role,
        self_name=agent.name,
        self_korean_name=agent.korean_name,
        agents=agents,
        archive_repository=None,
        tools_config=config_module.ToolsConfig(channel_history_max=1, server_channels_max=1),
        reminders_config=config_module.RemindersConfig(
            timezone_offset_hours=9,
            max_days=1,
            check_seconds=60,
            repeat_grace_minutes=1,
            late_minutes=1,
        ),
    )


class BotPromptPathTests(unittest.TestCase):
    # 요청 프롬프트와 서명이 전역 지침과 SOUL은 쓰고 에이전트 지침은 제외하는지 확인한다.
    def test_prompt_excludes_agent_instruction_files(self) -> None:
        agents = roster_agents()
        for agent in agents:
            with self.subTest(role=agent.role):
                prompt = build_prompt(agent, agents)
                self.assertNotIn("# Role", prompt)
                self.assertFalse(any(line.startswith("@AGENTS.") for line in prompt.splitlines()))
                self.assertTrue(prompt.startswith("# Global rules"))
                self.assertIn("# Persona", prompt)
                self.assertIn("# Discord chat runtime", prompt)
                names = {Path(entry[0]).name for entry in bot.prompt_source_signature(PROJECT_ROOT, agent.role)}
                self.assertIn("SOUL.md", names)
                self.assertIn("AGENTS.global.md", names)
                self.assertNotIn("AGENTS.md", names)

    # SOUL.md가 없는 역할 폴더는 기동 검사가 종료하고, AGENTS.md 없이도 통과하는지 확인한다.
    def test_check_role_files_exits_on_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            role_dir = Path(tmp) / ".agents-shared" / "agents" / "x"
            role_dir.mkdir(parents=True)
            with self.assertRaises(SystemExit):
                bot.check_role_files(Path(tmp), ["x"])
            (role_dir / "SOUL.md").write_text("x", encoding="utf-8")
            bot.check_role_files(Path(tmp), ["x"])

    # 내부 ID를 에이전트 지침 frontmatter의 name에서 찾고, 본문의 name 줄은 제외하는지 확인한다.
    def test_discover_agents_reads_frontmatter_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for role, text in (("x", "---\ntitle: x\nname: xena\n---\n\n# 제목\n"),
                               ("y", "---\ntitle: y\n---\nname: yuri\n")):
                role_dir = Path(tmp) / ".agents-shared" / "agents" / role
                role_dir.mkdir(parents=True)
                (role_dir / "AGENTS.md").write_text(text, encoding="utf-8")
            self.assertEqual(bot.discover_agents(Path(tmp)), {"x": "xena"})

    # SOUL의 영어 이름은 한국어 표시 이름으로 바뀌고 의견 머리말 줄은 빠지는지 확인한다.
    def test_soul_is_localized(self) -> None:
        agents = [
            bot.AgentConfig(role=role, name=name, korean_name=f"한글{name}", token="", tools=[])
            for role, name in bot.discover_agents(PROJECT_ROOT).items()
        ]
        director = next(agent for agent in agents if agent.role == "director")
        prompt = build_prompt(director, agents)
        persona = prompt.split("# Persona\n\n", 1)[1].split("\n\n---\n\n", 1)[0]
        self.assertIn("한글rio", persona)
        self.assertNotIn("Rio", persona)
        self.assertNotIn("에이전트 제안", persona)
        self.assertNotIn("에이전트 의견", persona)
        self.assertEqual(prompts_module.localize_soul("scenario Nico", agents), "scenario 한글nico")

    # 명단에 성향 문서의 정체성이 들어가는지 확인한다.
    def test_roster_includes_soul_identity(self) -> None:
        agents = roster_agents()
        reviewer = next(agent for agent in agents if agent.role == "reviewer")
        prompt = build_prompt(reviewer, agents)
        identity = prompts_module.read_soul_identity(PROJECT_ROOT / ".agents-shared" / "agents" / "worker" / "SOUL.md")
        for item in identity:
            with self.subTest(item=item):
                self.assertIn(item, prompt)

    # 프롬프트 서명이 명단의 성향 문서를 감시하는지 확인한다.
    def test_signature_includes_roster_personas(self) -> None:
        worker_soul = PROJECT_ROOT / ".agents-shared" / "agents" / "worker" / "SOUL.md"
        stat = worker_soul.stat()
        entry = (str(worker_soul), stat.st_mtime_ns, stat.st_size)
        self.assertNotIn(entry, bot.prompt_source_signature(PROJECT_ROOT, "reviewer"))
        signature = bot.prompt_source_signature(PROJECT_ROOT, "reviewer", ("reviewer", "worker"))
        self.assertIn(entry, signature)


if __name__ == "__main__":
    unittest.main()
