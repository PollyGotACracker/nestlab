"""대화에 나온 저장소와 브랜치 선택, 복제본 갱신, 파일 읽기 제한을 확인한다."""

from __future__ import annotations

import importlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

DISCORD_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DISCORD_ROOT / "bot"))
repositories = importlib.import_module("repositories")
attachments = importlib.import_module("attachments")
config = importlib.import_module("config")


# 임시 저장소에서 git을 실행한다.
def git(directory: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-C", str(directory), "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments],
        check=True, capture_output=True,
    )


# 파일을 쓰고 커밋한다.
def commit(directory: Path, text: str) -> None:
    (directory / "a.txt").write_text(text, encoding="utf-8")
    git(directory, "add", "-A")
    git(directory, "commit", "-m", text)


class FindRepositoriesTests(unittest.TestCase):
    # 가장 최근에 언급한 저장소를 고르고 이름의 일부만 겹치면 제외하는지 확인한다.
    def test_latest_mention_wins(self) -> None:
        names = ["blog", "nestlab", "nestlab-docs"]
        for entries, expected in (
            (["blog 봐줘", "nestlab의 봇 코드 봐줘"], ["nestlab"]),
            (["nestlab 봐줘", "로그인은 어디 있어?"], ["nestlab"]),
            (["nestlab-docs 봐줘"], ["nestlab-docs"]),
            (["blog랑 nestlab 비교해줘."], ["blog", "nestlab"]),
            (["myblog 얘기야", "blog2도 있어"], []),
        ):
            with self.subTest(entries=entries):
                self.assertEqual(repositories.find_repositories(entries, names)[0], expected)


class RepositoryStoreTests(unittest.IsolatedAsyncioTestCase):
    # 원격 역할을 할 로컬 저장소와 복제 폴더를 만든다.
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.remote = Path(temporary.name) / "remote"
        self.remote.mkdir()
        git(self.remote, "init", "-b", "master")
        commit(self.remote, "first")
        git(self.remote, "branch", "feat/12")
        self.store = repositories.RepositoryStore(
            config.RepositoriesConfig(owner="owner"), Path(temporary.name) / "clones",
        )
        self.store.list_names = AsyncMock(return_value=["app"])
        self.store.remote_url = lambda name: self.remote.as_uri()

    # 저장소 언급이 있을 때만 복제하고, 원격의 새 커밋을 다시 받는지 확인한다.
    async def test_clone_and_update(self) -> None:
        self.assertNotIn("경로: ", await self.store.render_prompt(["안녕"]))
        self.assertFalse(self.store.root.exists())

        prompt = await self.store.render_prompt(["app 봐줘"])
        copy = self.store.root / "app@master"
        self.assertIn(f"app (브랜치 master, 커밋 {self.store.synced[copy][1]}) 경로: {copy.as_posix()}", prompt)
        self.assertEqual((copy / "a.txt").read_text(encoding="utf-8"), "first")

        commit(self.remote, "second")
        with patch.object(repositories, "SYNC_TTL_SECONDS", 0):
            await self.store.render_prompt(["app 봐줘"])
        self.assertEqual((copy / "a.txt").read_text(encoding="utf-8"), "second")

    # 대화에 나온 브랜치를 읽는지 확인한다.
    async def test_mentioned_branch_is_used(self) -> None:
        commit(self.remote, "master only")
        await self.store.render_prompt(["app 봐줘", "feat/12 브랜치로 봐줘"])
        self.assertEqual((self.store.root / "app@feat__12" / "a.txt").read_text(encoding="utf-8"), "first")

    # 복제 실패가 대화를 중단하지 않고 안내로 남는지 확인한다.
    async def test_sync_failure_is_reported(self) -> None:
        self.store.remote_url = lambda name: (self.remote.parent / "missing").as_uri()
        self.assertIn("- app: 저장소를 불러오지 못했다.", await self.store.render_prompt(["app 봐줘"]))

    # 토큰이 커맨드 인자에 들어가지 않는지 확인한다.
    async def test_token_is_not_in_arguments(self) -> None:
        self.store.config = config.RepositoriesConfig(owner="owner", token="SECRET")
        process = AsyncMock(returncode=0)
        process.communicate.return_value = (b"", b"")
        with patch.object(repositories.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as run:
            await self.store.git("fetch")
        self.assertEqual(run.call_args.args, ("git", "fetch"))
        self.assertIn("Authorization: Basic", str(run.call_args.kwargs["env"]))


class ReadLimitTests(unittest.IsolatedAsyncioTestCase):
    # 저장소와 첨부 폴더만 읽고, 설정 파일과 폴더 밖 검색은 거부하는지 확인한다.
    async def test_only_allowed_folders_are_readable(self) -> None:
        hook = attachments.read_hooks("jelly")["PreToolUse"][0].hooks[0]
        repository = str(config.REPOSITORY_ROOT / "app@master")
        for tool, tool_input, allowed in (
            ("Read", {"file_path": f"{repository}/a.py"}, True),
            ("Read", {"file_path": str(config.ATTACHMENT_ROOT / "1_a.txt")}, True),
            ("Grep", {"pattern": "a..b:", "path": repository}, True),
            ("Glob", {"pattern": "**/*.py", "path": repository}, True),
            ("Read", {"file_path": str(config.AGENT_ROOT / "config.json")}, False),
            ("Read", {"file_path": f"{repository}/../../config.json"}, False),
            ("Grep", {"pattern": "token"}, False),
            ("Grep", {"pattern": "token", "path": str(config.AGENT_ROOT)}, False),
            ("Glob", {"pattern": "../../*.json", "path": repository}, False),
            ("Glob", {"pattern": "C:/Users/*", "path": repository}, False),
        ):
            with self.subTest(tool=tool, tool_input=tool_input):
                result = await hook({"tool_name": tool, "tool_input": tool_input}, None, None)
                self.assertEqual(result == {}, allowed)


if __name__ == "__main__":
    unittest.main()
