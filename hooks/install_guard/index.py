#!/usr/bin/env python3
"""PreToolUse: nestlab에서 공용 훅의 전역 설치와 설치본 직접 변경을 차단한다."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / ".agents-shared" / "hooks"
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS), str(Path(__file__).resolve().parent)]

from sub_docs import project_root
from sub_protected_path import installed
from sub_shell import shell_install
from sub_worktree import origin
from sub_write import SHELLS, bash_command, targets


# 현재 저장소 폴더 안과 같은 Git 원본을 사용하는 worktree에서만 전역 설치 여부를 판정한다.
def blocked(data: dict) -> bool:
    cwd = Path(data.get("cwd") or ".").resolve()
    # git 실행에 실패해도 저장소 폴더 안의 호출은 검사한다.
    if not cwd.is_relative_to(ROOT):
        project = project_root(cwd)
        if not ((project / ".git").is_file() and origin(project) == ROOT):
            return False
    if data.get("tool_name") in SHELLS:
        base = cwd / ((data.get("tool_input") or {}).get("workdir") or ".")
        return shell_install(bash_command(data), base, os.name == "nt" or data["tool_name"] == "PowerShell")
    return any(installed(str(path.relative_to(cwd) if path.is_relative_to(cwd) else path), cwd)
               for path in targets(data) or [])


# 도구 호출을 거부할 때만 PreToolUse 결과를 출력한다.
DENY = "nestlab의 전역 훅 설치와 설치본 변경은 사용자 터미널에서 직접 실행하십시오."
CHECK_ERROR = "전역 설치 여부를 검사하지 못했습니다. 훅 입력과 설치 경로를 확인하십시오."


def main() -> None:
    try:
        if not blocked(json.load(sys.stdin)):
            return
        reason = DENY
    except Exception:
        reason = CHECK_ERROR
    json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                     "permissionDecisionReason": reason}}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
