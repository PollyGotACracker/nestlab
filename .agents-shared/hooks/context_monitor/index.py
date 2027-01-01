"""작업 도중 인계 기록을 요청하고 압축 직전에 다음 작업의 누락을 검사한다."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS)]

from sub_docs import project_root
from sub_role import main_session, resolve_role
from sub_runner import setup_runner
from sub_session import claude_stop, transcript_of
from sub_task_index import next_work, selected_status, status_row

LIMIT = 200_000
CONTEXT_LIMIT = f"컨텍스트가 {LIMIT:,} 토큰 이상입니다."
CONTEXT_REASON = f"{CONTEXT_LIMIT} 경과 문서를"


# 마지막 사용량과 현재 초과 구간의 기록 또는 안내 여부를 반환한다.
def context_usage(path: str, runner: str, recorded: float = 0) -> tuple[int, bool]:
    total, notified = 0, False
    marks = ('"usage"', "hook_blocking_error", "compact_boundary") if runner == "claude" else ("token_count", '"compacted"')
    try:
        with open(path, encoding="utf-8", errors="replace") as stream:
            for line in stream:
                if not any(mark in line for mark in marks):
                    continue
                try:
                    row = json.loads(line)
                    previous = total
                    if row.get("type") == "compacted" or row.get("subtype") == "compact_boundary":
                        total, notified = 0, False
                    elif runner == "claude" and row.get("type") == "assistant":
                        usage = (row.get("message") or {}).get("usage")
                        if isinstance(usage, dict) and usage:
                            total = sum(usage.get(key, 0) or 0 for key in (
                                "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
                    elif runner == "claude" and claude_stop(row).startswith(CONTEXT_REASON):
                        notified = True
                    elif runner == "codex" and row.get("type") == "event_msg":
                        payload = row.get("payload") or {}
                        if payload.get("type") == "token_count":
                            usage = (payload.get("info") or {}).get("last_token_usage")
                            if isinstance(usage, dict):
                                total = usage.get("total_tokens", 0) or 0
                    if total < LIMIT:
                        notified = False
                    elif previous < LIMIT and recorded and row.get("timestamp"):
                        notified = recorded >= datetime.fromisoformat(row["timestamp"]).timestamp()
                except (ValueError, TypeError, AttributeError):
                    continue
    except OSError:
        return 0, False
    return total, notified


# 에이전트에 전달하는 안내 지시와 사용자에게 직접 표시하는 알림이다.
NOTICE = f"{CONTEXT_LIMIT} 사용자에게 compact 실행을 안내하십시오."
USER_NOTICE = f"{CONTEXT_LIMIT} compact를 실행하십시오."


# 다음 작업을 기록한 경과 문서의 수정 시각을 반환한다.
def saved_at(status: Path | None) -> float:
    return status.stat().st_mtime if status and next_work(status) else 0


# 메인 세션에서 기준에 도달한 뒤 기록을 마칠 때까지 차단 사유와 안내 문구를 반환한다.
def check(data: dict, runner: str = "claude") -> tuple[str | None, str | None]:
    if data.get("stop_hook_active") or not main_session(data):
        return None, None
    path = transcript_of(data, runner)
    data = {**data, "transcript_path": path}
    root = project_root(data.get("cwd"))
    status = selected_status(root)
    total, notified = context_usage(path, runner, saved_at(status))
    if total < LIMIT or notified:
        return None, None
    notice = USER_NOTICE if runner == "claude" else NOTICE
    if resolve_role(data, "assistant") not in ("assistant", "director"):
        return None, notice
    if status and status_row(root, status.parent.name)[1] == "완료":
        return None, notice
    action = "갱신하십시오." if status else "작성하십시오."
    return f"{CONTEXT_REASON} {action}", NOTICE


# 작업 중에는 에이전트에게 기록을 요청한다. 압축 직전에는 실행기별 출력 형식을 적용한다.
def handoff(data: dict, runner: str) -> dict | str:
    if not main_session(data) or resolve_role(data, "assistant") not in ("assistant", "director"):
        return {}
    root = project_root(data.get("cwd"))
    status = selected_status(root)
    if status and status_row(root, status.parent.name)[1] == "완료":
        return {}
    saved = saved_at(status)
    event = data["hook_event_name"]
    path = transcript_of(data, runner)
    total, recorded = context_usage(path, runner, saved)
    if event == "PreCompact":
        if saved and (total < LIMIT or recorded):
            return {}
        if runner == "claude":
            return "압축 요약에 결정 사항, 현재 결과와 다음 작업을 기록하십시오."
        return {"systemMessage": "압축 전 경과 문서의 다음 작업을 확인하지 못했습니다."}
    if total < LIMIT or recorded:
        return {}
    action = "갱신" if status else "작성"
    message = f"경과 문서를 {action}하고 결정 사항, 현재 결과와 다음 작업을 기록하십시오."
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": message}}


# Claude의 압축 요약 지시는 일반 텍스트로, 나머지 이벤트 결과는 JSON으로 출력한다.
def main() -> int:
    runner = setup_runner()
    try:
        data = json.load(sys.stdin)
        if data.get("hook_event_name") in ("PostToolUse", "PreCompact"):
            output = handoff(data, runner)
            if output:
                print(output if isinstance(output, str) else json.dumps(output, ensure_ascii=False))
            return 0
        reason, notice = check(data, runner)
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
