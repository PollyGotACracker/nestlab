#!/usr/bin/env python3
"""질문에 답하면 Discord 봇 설정 파일을 만들거나 수정한다."""
from __future__ import annotations

import getpass
import json
import os
import re
import shutil
import argparse
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "discord" / "config.json"
EXAMPLE_PATH = ROOT / "discord" / "config.example.json"
sys.path.insert(0, str(ROOT / "discord" / "bot"))

DISCORD_API = "https://discord.com/api/v10"
# 봇이 쓰는 Discord 권한의 비트 위치.
# 반응, 채널 보기, 메시지 보내기, 기록 보기, 공개 스레드, 스레드 메시지, 투표, 고정 순서이다.
PERMISSIONS = sum(1 << bit for bit in (6, 10, 11, 16, 35, 38, 49, 51))
# 애플리케이션 flags에서 Message Content Intent가 켜졌음을 나타내는 비트.
MESSAGE_CONTENT_FLAGS = (1 << 18) | (1 << 19)
DUTIES = {
    "director": "요청 배정, 투표", "researcher": "조사", "worker": "코드와 글 초안",
    "reviewer": "사실 검증", "documenter": "지식 저장소", "assistant": "알림, 생활형 요청",
}


# 질문을 표시하고 답을 받는다. 현재 값이 있으면 Enter로 유지하며, 형식이 틀리면 이유를 알리고 다시 묻는다.
# check는 틀린 이유를 반환하고, 맞으면 빈 문자열을 반환한다. show는 현재 값을 화면에 표시할지 정한다.
def ask(question: str, check: Callable[[str], str], current: str = "", optional: bool = False, show: bool = False,
        secret: bool = False) -> str:
    hint = f" [Enter: {current if show else '기존 값 유지'}]" if current else " [Enter: 건너뛰기]" if optional else ""
    while True:
        answer = (getpass.getpass if secret and sys.stdin.isatty() else input)(f"{question}{hint}\n> ").strip()
        if not answer and (current or optional):
            return current
        problem = check(answer) if answer else "값을 입력하세요."
        if not problem:
            return answer
        print(f"  ! {problem}")


# 번호로 고르는 질문의 답을 반환한다. Enter는 기본 번호이다.
def choose(question: str, options: list[str], default: int) -> int:
    for number, option in enumerate(options, 1):
        question += f"\n  {number}. {option}"
    valid = [str(number) for number in range(1, len(options) + 1)]
    answer = input(f"{question}\n번호 [Enter: {default}]\n> ").strip()
    while answer and answer not in valid:
        answer = input(f"  ! {', '.join(valid)} 중에서 입력하세요.\n> ").strip()
    return int(answer or default)


# 쉼표로 구분한 Discord ID 목록의 형식을 확인한다.
def check_ids(text: str) -> str:
    if all(re.fullmatch(r"\d{17,20}", item.strip()) for item in text.split(",")):
        return ""
    return "ID는 17~20자리 숫자입니다."


# 토큰으로 Discord 애플리케이션 정보를 읽는다. 토큰이 틀리면 None을 반환한다.
def read_application(token: str) -> dict[str, Any] | None:
    request = urllib.request.Request(
        f"{DISCORD_API}/applications/@me",
        headers={"Authorization": f"Bot {token}", "User-Agent": "DiscordBot (nestlab, 1.0)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 401:
            return None
        raise


# 토큰을 Discord에서 확인해 틀린 이유를 반환한다. 연결 오류는 토큰 오류로 처리하지 않는다.
def check_token(token: str) -> str:
    if not re.fullmatch(r"[\w.-]+", token, re.ASCII):
        return "토큰 형식이 올바르지 않습니다."
    try:
        return "" if read_application(token) else "Discord가 거부한 토큰입니다."
    except OSError:
        print("  Discord에 연결하지 못해 토큰 확인을 건너뜁니다.")
        return ""


# 채널 항목의 ID를 문자열로 반환한다. 항목은 ID이거나 id를 가진 객체이다.
def channel_id(item: Any) -> str:
    return str(item["id"] if isinstance(item, dict) else item)


# ID 목록을 입력받는다. 이미 등록된 채널의 모델이나 횟수 설정은 유지하고, used에 있는 ID는 다시 묻는다.
def ask_ids(question: str, current: list[Any], optional: bool = False, used: set[str] = frozenset()) -> list[Any]:
    def check(text: str) -> str:
        repeated = used & {item.strip() for item in text.split(",")}
        return check_ids(text) or (f"{', '.join(repeated)}: 이미 입력한 채널입니다." if repeated else "")

    # 같은 채널을 여러 항목으로 등록한 설정은 한 항목으로 합친다.
    known: dict[str, Any] = {}
    for item in current:
        key = channel_id(item)
        both = isinstance(item, dict) and isinstance(known.get(key), dict)
        known[key] = {**known[key], **item} if both else item if isinstance(item, dict) or key not in known else known[key]
    text = ask(question, check, ", ".join(known), optional)
    return [known.get(item.strip(), item.strip()) for item in text.split(",") if item.strip()]


# 캐릭터마다 토큰과 AI 서비스를 묻는다. 토큰이 없는 캐릭터는 제외한다.
def ask_agents(current: list[dict[str, Any]], example: list[dict[str, Any]]) -> list[dict[str, Any]]:
    existing = {agent["role"]: agent for agent in current}
    codex = next(sample for sample in example if sample.get("model", "").startswith("codex/"))
    agents = []
    for sample in example:
        role = sample["role"]
        agent = existing.get(role, {**sample, "token": ""})
        print(f"\n[{sample['korean_name']}] {DUTIES[role]}")
        agent["token"] = ask("봇 토큰 (agents.token)", check_token, agent["token"], optional=True, secret=True)
        if not agent["token"]:
            continue
        uses_codex = agent.get("model", "").startswith("codex/")
        if choose("AI 서비스 (agents.model)", ["Claude", "Codex"], 2 if uses_codex else 1) == 1:
            if uses_codex:
                agent.pop("model")
                agent.pop("effort", None)
        elif not uses_codex:
            agent.update(model=codex["model"], effort=codex["effort"])
        agents.append(agent)
    return agents


# 지식 저장소 작업용 포럼 채널과 GitHub 저장소를 묻는다. 건너뛰면 설정을 바꾸지 않는다.
def ask_archive(config: dict[str, Any]) -> None:
    current = str(config.get("archive_forum_id") or "")
    used = {channel_id(item) for item in config["request_channels"] + config["chat_channels"]} - {current}
    forum = ask_ids("지식 저장소 작업용 포럼 채널 ID (archive_forum_id)", [current] if current else [], optional=True, used=used)
    if not forum:
        return
    saved = config.get("archive_repository", {})
    owner = saved.get("owner") or config.get("repositories", {}).get("owner") or ask("지식 저장소의 GitHub 소유자 (archive_repository.owner)", check_github_owner)
    repo = ask("지식 저장소 이름 (archive_repository.repo)", lambda text: "" if re.fullmatch(r"[\w.-]+", text) else "저장소 이름만 입력하세요.", saved.get("repo", ""), show=True)
    print("토큰 발급: https://github.com/settings/personal-access-tokens/new")
    token = ask("지식 저장소 토큰 (archive_repository.token): Contents, Issues, Pull requests: Read and write", check_github_token, saved.get("token", ""), optional=True, secret=True)
    if not token:
        print("  지식 저장소 설정을 건너뜁니다. 토큰을 준비한 뒤 다시 실행하세요.")
        return
    saved_forum = [item for item in config["request_channels"] if channel_id(item) == forum[0]]
    others = [item for item in config["request_channels"] if channel_id(item) not in (current, forum[0])]
    config["request_channels"] = (saved_forum or forum) + others
    config.update(archive_forum_id=forum[0], archive_repository={"owner": owner, "repo": repo, "token": token})


# GitHub 소유자 이름의 형식을 확인한다.
def check_github_owner(text: str) -> str:
    return "" if re.fullmatch(r"[\w-]+", text, re.ASCII) else "GitHub 사용자 이름을 입력하세요."


# GitHub 토큰의 형식을 확인한다.
def check_github_token(text: str) -> str:
    return "" if re.fullmatch(r"\w+", text, re.ASCII) else "토큰 형식이 올바르지 않습니다."


# 서비스 이름이 없는 이전 형식의 모델에 claude/를 추가한다.
def add_model_service(config: dict[str, Any]) -> None:
    channels = [item for item in config["request_channels"] if isinstance(item, dict)]
    for section in (config["chat"], config.get("summary", {}), *config["agents"], *channels):
        for key in ("model", "router_model"):
            if key in section and "/" not in section[key]:
                section[key] = f"claude/{section[key]}"


# 질문을 차례로 진행해 새 설정을 반환한다. current는 기존 설정이며 없으면 None이다.
def build_config(current: dict[str, Any] | None, example: dict[str, Any]) -> dict[str, Any]:
    config = json.loads(json.dumps(current or example))
    if current is None:
        for key in ("archive_forum_id", "archive_repository", "repositories"):
            config.pop(key, None)
        for key in ("allowed_user_ids", "allowed_guild_ids", "request_channels", "chat_channels", "agents"):
            config[key] = []
    add_model_service(config)

    # 서버, 사용자와 채널을 묻는다.
    print("\n== 1/4 Discord ID ==")
    print("사용자 설정 → 개발자 → 개발자 모드를 활성화한 후, 대상을 우클릭하여 ID를 복사합니다. 복수 입력 시 쉼표로 구분합니다.\n")
    config["allowed_user_ids"] = ask_ids("사용자 ID (allowed_user_ids)", config.get("allowed_user_ids", []))
    config["allowed_guild_ids"] = ask_ids("서버 ID (allowed_guild_ids)", config.get("allowed_guild_ids", []))
    archive_id = str(config.get("archive_forum_id") or "")
    archive = [item for item in config.get("request_channels", []) if channel_id(item) == archive_id]
    requests = [item for item in config.get("request_channels", []) if channel_id(item) != archive_id]

    # 요청 채널과 채팅 채널을 묻는다. 둘 중 하나는 있어야 한다.
    requests = ask_ids("요청 채널 ID (request_channels): 사용자 메시지에만 응답", requests, optional=True, used={archive_id})
    config["request_channels"] = archive + requests
    used = {channel_id(item) for item in config["request_channels"]}
    known_chats = {channel_id(item) for item in config.get("chat_channels", [])}
    config["chat_channels"] = ask_ids("채팅 채널 ID (chat_channels): 사용자 메시지 응답 및 에이전트 간 자율 채팅", [item for item in config.get("chat_channels", []) if channel_id(item) not in used], optional=bool(requests), used=used)
    for index, item in enumerate(config["chat_channels"]):
        if not isinstance(item, dict) and item not in known_chats:
            count = ask(f"채널 {item}의 일일 자율 채팅 횟수 (per_day)", lambda text: "" if text.isdecimal() else "숫자를 입력하세요.")
            config["chat_channels"][index] = {"id": item, "per_day": int(count)}

    # 캐릭터별 봇을 묻는다.
    print("\n== 2/4 봇 토큰 ==")
    print("토큰 발급: https://discord.com/developers/applications")
    had_codex = any(agent.get("model", "").startswith("codex/") for agent in config["agents"])
    config["agents"] = ask_agents(config["agents"], example["agents"])
    while not config["agents"]:
        print("\n봇 토큰을 하나 이상 입력하세요.")
        config["agents"] = ask_agents([], example["agents"])
    uses_codex = any(agent.get("model", "").startswith("codex/") for agent in config["agents"])
    if not uses_codex and (current is None or had_codex):
        # 새 설정이거나 이번에 Codex를 모두 해제하면 화자 선택과 요약도 Claude로 실행한다.
        if config["chat"].get("router_model", "").startswith("codex/"):
            config["chat"]["router_model"] = config["chat"]["model"]
        if config.get("summary", {}).get("model", "").startswith("codex/"):
            config["summary"].pop("model")
    elif uses_codex and shutil.which("codex") is None:
        print("\n  ! Codex가 설치되어 있지 않습니다. 봇 실행 전에 설치 및 로그인이 필요합니다.")

    # 읽을 GitHub 저장소와 지식 저장소를 묻는다.
    print("\n== 3/4 GitHub ==")
    saved = config.get("repositories", {})
    owner = ask("조회할 저장소의 GitHub 소유자 (repositories.owner)", check_github_owner, saved.get("owner", ""), optional=True, show=True)
    if owner:
        print("토큰 발급: https://github.com/settings/personal-access-tokens/new")
        token = ask("비공개 저장소 조회용 토큰 (repositories.token): All repositories, Contents: Read-only", check_github_token, saved.get("token", ""), optional=True, secret=True)
        config["repositories"] = {"owner": owner, **({"token": token} if token else {})}
    if any(agent["role"] == "documenter" for agent in config["agents"]):
        ask_archive(config)
    return config


# 봇마다 서버 초대 링크와 꺼져 있는 Message Content Intent를 안내한다.
def print_invites(config: dict[str, Any]) -> None:
    print("\n다음 링크에서 봇을 서버에 추가하세요.")
    for agent in config["agents"]:
        try:
            application = read_application(agent["token"])
        except OSError:
            application = None
        if application is None:
            print(f"\n[{agent['korean_name']}] 링크를 만들지 못했습니다. 토큰과 인터넷 연결을 확인하세요.")
            continue
        print(f"\n[{agent['korean_name']}]\nhttps://discord.com/oauth2/authorize?client_id={application['id']}&scope=bot&permissions={PERMISSIONS}")
        if not application.get("flags", 0) & MESSAGE_CONTENT_FLAGS:
            print("  ! Message Content Intent를 활성화하세요.")
            print(f"    https://discord.com/developers/applications/{application['id']}/bot")


# 봇이 읽을 수 있는 설정인지 확인한 뒤 저장한다. 문제가 있으면 기존 파일을 유지하고 ValueError를 일으킨다.
def save_config(config: dict[str, Any], path: Path) -> None:
    from config import Config

    draft = path.with_name("config.json.tmp")
    try:
        draft.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        draft.chmod(0o600)
        Config.load(draft)
        os.replace(draft, path)
    finally:
        draft.unlink(missing_ok=True)


# 설정을 묻고 저장한다. 저장하면 0, 중단하거나 설정에 문제가 있으면 1을 반환한다.
def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        current = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else None
        from config import Config  # noqa: F401  답을 받기 전에 저장에 필요한 패키지를 확인한다.
        print("Discord 봇 설정을 시작합니다. Ctrl+C를 누르면 저장하지 않고 종료합니다.")
        print("준비물: Discord ID, 봇 토큰, GitHub 토큰(저장소 조회와 지식 저장소를 사용할 때)")
        config = build_config(current, json.loads(EXAMPLE_PATH.read_text(encoding="utf-8")))
        print("\n== 4/4 저장 ==")
        print(f"캐릭터: {', '.join(agent['korean_name'] for agent in config['agents'])}")
        if choose("설정을 저장하시겠습니까?", ["저장", "취소"], 1) == 2:
            print("저장하지 않았습니다.")
            return 1
        save_config(config, CONFIG_PATH)
    except (KeyboardInterrupt, EOFError):
        print("\n저장하지 않았습니다.")
        return 1
    except (OSError, ValueError, KeyError, TypeError, ImportError, SystemExit) as error:
        print(f"\n저장하지 못했습니다: {error}", file=sys.stderr)
        return 1
    print(f"저장했습니다: {CONFIG_PATH}")
    print_invites(config)
    print("\n봇 실행: python discord/bot/bot.py")
    return 0


if __name__ == "__main__":
    argparse.ArgumentParser(prog="nestlab discord config", description=__doc__).parse_args()
    raise SystemExit(main())
