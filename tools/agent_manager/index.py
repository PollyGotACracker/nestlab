#!/usr/bin/env python3
"""프로젝트의 에이전트 원본 폴더를 사용자 전역 경로에 복사한다."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 저장소 모듈 import 오류 메시지도 UTF-8로 나오도록 먼저 설정한다.
for stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

# 공용 모듈 폴더를 불러온다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from sub_repo_paths import paths
from sub_copy import manage

TARGETS = [
    ("Claude Code", paths.AGENT_DIR, Path.home() / paths.CLAUDE_HOME_NAME / "agents"),
    ("Codex", paths.CODEX_AGENT_DIR, Path.home() / paths.CODEX_HOME_NAME / "agents"),
]


# 설정 폴더가 있는 실행기별로 에이전트 설치 상태를 처리한다.
def run(mode: str) -> int:
    problems = 0
    for label, source, destination in TARGETS:
        print(f"[{label}] {destination}")
        if not destination.parent.is_dir():
            print("  건너뜀: 설정 폴더 없음")
            continue
        problems += manage(source, destination, mode)
    return int(bool(problems))


# 커맨드라인 인자를 확인해 run을 실행하고 종료 코드를 반환한다.
def main() -> int:
    parser = argparse.ArgumentParser(prog="nestlab agent", description=__doc__)
    parser.add_argument("action", choices=("check", "install", "uninstall"), help="설치 확인, 설치 또는 제거")
    return run(parser.parse_args().action)


if __name__ == "__main__":
    raise SystemExit(main())
