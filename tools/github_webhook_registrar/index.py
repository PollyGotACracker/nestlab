#!/usr/bin/env python3
"""질문에 답하면 GitHub 저장소마다 Discord push 알림을 등록한다."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import argparse
import sys

WEBHOOK_PATTERN = re.compile(r"https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+")
# 저장소의 Workflow로 알림을 보내 등록에서 제외하는 저장소.
DEFAULT_EXCLUDED = "nestlab"


# gh를 실행해 출력을 반환한다. payload는 표준 입력으로 전달하며 실패하면 RuntimeError를 일으킨다.
def run_gh(*arguments: str, payload: dict | None = None) -> str:
    result = subprocess.run(
        ["gh", *arguments], input=json.dumps(payload) if payload else "",
        capture_output=True, text=True, encoding="utf-8",
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    return result.stdout


# 저장소 하나에 알림을 등록하고 결과를 반환한다. Discord 웹훅이 이미 있으면 등록하지 않는다.
def add_webhook(repository: str, url: str) -> str:
    try:
        hooks = json.loads(run_gh("api", f"repos/{repository}/hooks"))
        if any(WEBHOOK_PATTERN.match(hook["config"].get("url", "")) for hook in hooks):
            return "이미 있음"
        run_gh("api", f"repos/{repository}/hooks", "--input", "-", payload={
            "name": "web", "events": ["push"], "config": {"url": f"{url}/github", "content_type": "json"},
        })
        return "연결"
    except RuntimeError as error:
        return f"실패 ({error})"


# 웹훅 URL과 대상 저장소를 묻고 등록한다. 실패한 저장소가 있거나 중단하면 1을 반환한다.
def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    if shutil.which("gh") is None:
        print("GitHub CLI가 없습니다. https://cli.github.com 에서 설치하고 gh auth login을 실행하세요.", file=sys.stderr)
        return 1
    try:
        repositories = json.loads(run_gh("repo", "list", "--limit", "500", "--json", "nameWithOwner,isPrivate"))

        # 알림을 보낼 Discord 주소를 묻는다.
        print("Discord 채널 설정 → 연동 → 웹훅 → 새 웹훅 → 웹훅 URL 복사")
        url = input("웹훅 URL\n> ").strip().rstrip("/").removesuffix("/github")
        while not WEBHOOK_PATTERN.fullmatch(url):
            url = input("  ! https://discord.com/api/webhooks/ 로 시작하는 주소를 입력하세요.\n> ").strip().rstrip("/").removesuffix("/github")

        # 제외할 저장소를 묻고 대상을 정한다.
        names = {item["nameWithOwner"].split("/")[1] for item in repositories}
        excluded = input(f"\n제외할 저장소 이름 (여러 개는 쉼표로 구분) [Enter: {DEFAULT_EXCLUDED}]\n> ").strip() or DEFAULT_EXCLUDED
        skipped = {name.strip() for name in excluded.split(",")}
        for name in sorted(skipped - names - {DEFAULT_EXCLUDED}):
            print(f"  ! {name} 저장소가 없습니다.")
        private = input("\n비공개 저장소를 포함하시겠습니까? 커밋 제목이 채널에 표시됩니다. (y/n) [Enter: n]\n> ").strip().lower() == "y"
        targets = [
            item["nameWithOwner"] for item in repositories
            if item["nameWithOwner"].split("/")[1] not in skipped and (private or not item["isPrivate"])
        ]
        for target in targets:
            print(f"  - {target}")
        if input(f"\n저장소 {len(targets)}개에 연결하시겠습니까? (y/n)\n> ").strip().lower() != "y":
            print("연결하지 않았습니다.")
            return 1
    except (KeyboardInterrupt, EOFError):
        print("\n연결하지 않았습니다.")
        return 1
    except RuntimeError as error:
        print(f"GitHub에서 저장소를 읽지 못했습니다. gh auth login을 실행하세요.\n{error}", file=sys.stderr)
        return 1

    # 저장소마다 등록하고 결과를 표시한다.
    failed = 0
    for done, repository in enumerate(targets):
        try:
            result = add_webhook(repository, url)
        except KeyboardInterrupt:
            print(f"\n중단했습니다. 처리: {done}개, 남음: {len(targets) - done}개")
            return 1
        failed += result.startswith("실패")
        print(f"{result}: {repository}", flush=True)
    print(f"\n완료: {len(targets) - failed}개, 실패: {failed}개")
    return 1 if failed else 0


if __name__ == "__main__":
    argparse.ArgumentParser(prog="nestlab github webhook", description=__doc__).parse_args()
    raise SystemExit(main())
