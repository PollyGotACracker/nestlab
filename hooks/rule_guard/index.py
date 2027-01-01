#!/usr/bin/env python3
"""PreToolUse: nestlab의 훅과 도구를 수정하기 전에 규칙 열람 여부를 검사한다."""
import json
import sys

from sub_rule_paths import HOOKS

sys.path[:0] = [str(HOOKS / "common"), str(HOOKS)]

from sub_rules import check


# 편집 요청이 규칙 열람 조건을 위반하면 차단 사유를 출력한다.
def main() -> None:
    reason = check(json.load(sys.stdin))
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason,
        }}, ensure_ascii=False))


if __name__ == "__main__":
    main()
