"""hook의 표준 입출력을 UTF-8로 설정하고 실행 인자에서 runner를 읽는다.

입력: 프로세스 실행 인자
반환: `claude` 또는 `codex`
한계: 등록된 형식 밖의 인자는 argparse가 판정하며, 잘못된 인자는 오류를 출력하고 종료 코드 2로 끝난다."""
from __future__ import annotations

import sys

RUNNERS = ("claude", "codex")


# 표준 스트림을 설정하고 실행 인자에서 runner를 반환한다. 그 밖의 형식은 argparse로 검사한다.
def setup_runner() -> str:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    if len(sys.argv) == 3 and sys.argv[1] == "--runner" and sys.argv[2] in RUNNERS:
        return sys.argv[2]
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--runner", choices=RUNNERS, required=True)
    return parser.parse_args().runner
