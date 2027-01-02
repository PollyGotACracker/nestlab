"""PostToolUse: 작업 색인을 갱신한다."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS)]

from sub_docs import project_root
from sub_record import call_paths, call_status
from sub_role import main_session, project_session, resolve_role
from sub_runner import setup_runner
from sub_session import transcript_of, QUESTION_TOOLS, response_answers
from sub_task_index import local, refresh_index, stamp_file


# 작업 선택 질문의 답이 작업 ID이면 그 작업을 색인의 현재 진행 작업으로 기록한다. `신규 작업` 답은 기록하지 않는다.
def select_answers(root: Path, answers: list[tuple[dict, str]]) -> None:
    from sub_question import TASK_ID, TASK_SELECT, split_tag
    from sub_paths import TASK_REL
    for question, answer in answers:
        found = TASK_ID.search(answer)
        if TASK_SELECT.match(split_tag(question.get("question") or "")[0]) and found \
                and (root / TASK_REL / found[0] / "status.md").is_file():
            refresh_index(root, found[0], current=True)


# 작업 로그가 변경되거나 메인 세션에서 작업을 선택하면 색인을 갱신한다.
def record_tool(data: dict, runner: str) -> None:
    data = {**data, "transcript_path": transcript_of(data, runner)}
    if data.get("tool_name") in QUESTION_TOOLS:
        if main_session(data) and resolve_role(data, "assistant") in ("director", "assistant"):
            answers = response_answers((data.get("tool_input") or {}).get("questions"), data.get("tool_response"))
            select_answers(project_root(data.get("cwd")), answers)
        return
    if not project_session(data):
        return
    root = project_root(data.get("cwd"))
    written = [root / p for p in call_paths(data.get("tool_name") or "", data.get("tool_input")) if p]
    if status := call_status(data):
        local(root, status)
        if status in written:
            stamp_file(root, status)
        refresh_index(root, status.parent.name)


# 작업 로그 변경과 선택을 반영한다. 기록 오류는 후속 작업을 차단하지 않는다.
def main() -> int:
    runner = setup_runner()
    try:
        record_tool(json.load(sys.stdin), runner)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
