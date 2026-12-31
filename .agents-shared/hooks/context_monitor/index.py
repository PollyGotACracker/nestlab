"""Stop: 컨텍스트 압축을 안내하고 현재 작업이 있으면 기록을 요청한다."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS)]

from sub_docs import project_root
from sub_paths import TASK_REL
from sub_role import main_session, resolve_role
from sub_runner import setup_runner
from sub_session import claude_stop, session_path
from sub_task_index import selected_status, status_row

LIMIT = 200_000
CONTEXT_LIMIT = f"컨텍스트가 {LIMIT:,} 토큰 이상입니다."
CONTEXT_REASON = f"{CONTEXT_LIMIT} 대화에만 있는 작업 정보를"


# 마지막 사용량과 현재 초과 구간의 Claude 작업 기록 지시 여부를 반환한다. 손상된 줄은 건너뛴다.
def context_usage(path: str, runner: str) -> tuple[int, bool]:
    total, notified = 0, False
    # 사용량이나 Stop 차단 사유가 없는 줄은 해석하지 않는다.
    marks = ('"usage"', "hook_blocking_error") if runner == "claude" else ("token_count",)
    try:
        with open(path, encoding="utf-8", errors="replace") as stream:
            for line in stream:
                if not any(mark in line for mark in marks):
                    continue
                try:
                    row = json.loads(line)
                    if runner == "claude" and row.get("type") == "assistant":
                        usage = (row.get("message") or {}).get("usage")
                        if isinstance(usage, dict) and usage:
                            total = sum(usage.get(key, 0) or 0 for key in (
                                "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
                            if total < LIMIT:
                                notified = False
                    elif runner == "claude" and claude_stop(row).startswith(CONTEXT_REASON):
                        notified = True
                    elif runner == "codex" and row.get("type") == "event_msg":
                        payload = row.get("payload") or {}
                        if payload.get("type") == "token_count":
                            usage = (payload.get("info") or {}).get("last_token_usage")
                            if isinstance(usage, dict):
                                total = usage.get("total_tokens", 0) or 0
                except (ValueError, TypeError, AttributeError):
                    continue
    except OSError:
        return 0, False
    return total, notified


# 에이전트에 전달하는 안내 지시와 사용자에게 직접 표시하는 알림이다.
NOTICE = f"{CONTEXT_LIMIT} 사용자에게 compact 실행을 안내하십시오."
USER_NOTICE = f"{CONTEXT_LIMIT} compact를 실행하십시오."


# 메인 세션이 기준에 도달했으면 stop_hook_active가 아닌 Stop마다 (에이전트 차단 사유 또는 None, compact 문구 또는 None)을 반환한다.
def check(data: dict, runner: str = "claude") -> tuple[str | None, str | None]:
    path = session_path(data, runner)
    data = {**data, "transcript_path": path}
    if data.get("stop_hook_active") or not main_session(data):
        return None, None
    total, notified = context_usage(path, runner)
    if total < LIMIT:
        return None, None
    notice = USER_NOTICE if runner == "claude" else NOTICE
    if resolve_role(data, "assistant") not in ("assistant", "director"):
        return None, notice
    root = project_root(data.get("cwd"))
    status = selected_status(root)
    if not status or status_row(root, status.parent.name)[1] == "완료":
        return None, notice
    if notified:
        return None, NOTICE
    return f"{CONTEXT_REASON} {TASK_REL}/{status.parent.name}/status.md에 기록하십시오.", NOTICE


# Stop 입력을 검사하고 결과를 JSON으로 출력한다. Claude는 알림을 systemMessage로, Codex는 차단 사유에 담는다. 검사 오류는 통과한다.
def main() -> int:
    runner = setup_runner()
    try:
        reason, notice = check(json.load(sys.stdin), runner)
    except Exception:
        return 0
    if runner == "codex" and notice:
        reason = f"{reason}\n{notice.removeprefix(CONTEXT_LIMIT + ' ')}" if reason else notice
        notice = None
    out = {}
    if reason:
        out.update(decision="block", reason=reason)
    if notice:
        out["systemMessage"] = notice
    if out:
        json.dump(out, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
