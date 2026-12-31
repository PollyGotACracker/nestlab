"""질문 도구의 출처, 작업 선택지와 대기 메시지를 검사한다."""
from __future__ import annotations

import json
import re
from pathlib import Path

from sub_claim import REASON_SOURCE, unsourced_claims
from sub_docs import project_root
from sub_path import REASON_SOURCE_PATH, source_leak
from sub_paths import TASK_REL
from sub_session import HARNESS

TASK_TAG = re.compile(r"\s*\(작업 (\d{4}-\d{6})\)\s*$")
RECOMMENDED = re.compile(r"\s*\(Recommended\)\s*$")

WAITING_HEAD = "작업 중 받은 사용자 메시지입니다. 이번 응답에 반영하고, 다시 받으면 답을 반복하지 마십시오.\n\n"
# 현재 진행 작업이 없을 때 진행할 작업을 묻는 작업 선택 질문 머리말과 선택지 라벨이다.
SELECT_FORM = "question-task"
TASK_SELECT = re.compile(r"^\[작업 선택\] \S")
TASK_ID = re.compile(r"\d{8}-\d{6}-[a-z0-9]+(?:-[a-z0-9]+)*")
NEW_TASK_LABEL = "신규 작업"
REASON_SELECT_NEW = f"작업 선택 질문 선택지에 `{NEW_TASK_LABEL}` 라벨이 없습니다. {SELECT_FORM} 템플릿을 따르십시오."
REASON_SELECT_LABEL = "작업 선택 질문 선택지 라벨 `{label}`: 작업 폴더가 있는 작업 ID나 `" + NEW_TASK_LABEL + "`만 쓸 수 있습니다. " + SELECT_FORM + " 템플릿을 따르십시오."
REASON_SELECT_DONE = "작업 선택 질문 선택지 `{label}`: 완료된 작업입니다. 미완료 작업만 선택지로 쓰십시오."


# 질문 도구 호출 입력의 질문 dict 목록이다.
def questions_of(args: dict) -> list[dict]:
    return [q for q in (args or {}).get("questions") or [] if isinstance(q, dict)]


# 질문 도구 호출 입력의 질문 문장과 선택지 설명을 이은 문자열이다.
def input_text(args: dict) -> str:
    parts = []
    for q in questions_of(args):
        parts.append(str(q.get("question") or ""))
        parts += [str(o.get("description") or "") for o in q.get("options") or [] if isinstance(o, dict)]
    return "\n".join(parts)


# 질문의 선택지 라벨 목록이다. `(Recommended)` 표기를 제거한다.
def labels_of(question: dict) -> list[str]:
    return [RECOMMENDED.sub("", str(o.get("label") or "")).strip() for o in question.get("options") or []
            if isinstance(o, dict) and str(o.get("label") or "").strip()]


# 질문 문장의 (작업 식별자를 제외한 문장, 식별자)이다. 식별자가 없으면 None이다.
def split_tag(text: str) -> tuple[str, str | None]:
    text = " ".join(str(text).split())
    m = TASK_TAG.search(text)
    return (text[:m.start()], m[1]) if m else (text, None)


# 작업 선택 질문의 선택지가 미완료 작업 ID와 `신규 작업` 라벨로만 이뤄졌는지 검사한다. 위반이면 사유, 통과면 None이다.
def task_select_gap(question: dict, data: dict) -> str | None:
    from sub_task_index import status_row
    root = project_root(data.get("cwd"))
    labels = labels_of(question)
    if NEW_TASK_LABEL not in labels:
        return REASON_SELECT_NEW
    for label in labels:
        if label == NEW_TASK_LABEL:
            continue
        if not TASK_ID.fullmatch(label) or not (root / TASK_REL / label / "status.md").is_file():
            return REASON_SELECT_LABEL.format(label=label)
        if status_row(root, label)[1] == "완료":
            return REASON_SELECT_DONE.format(label=label)
    return None

# 작업 선택 질문의 선택지를 검사한다.
def check_one(question: dict, data: dict) -> str | None:
    text = split_tag(question.get("question") or "")[0]
    return task_select_gap(question, data) if TASK_SELECT.match(text) else None


# 하네스 계속 요청 문장이다. 사용량 한도 재설정 안내 뒤에 붙는 형식도 포함한다.
SYSTEM_REQUEST = re.compile(r"^\s*(?:I hit my usage limit while you were working, but it has reset now\.\s*Please\s+)?"
                            r"continue from where you left off\.?\s*$", re.I)


# 빈 응답 뒤 하네스가 넣는 계속 요청이나 하네스 알림이면 True이다. 사용자가 입력한 메시지가 아니다.
def system_request(content: str) -> bool:
    return bool(SYSTEM_REQUEST.match(content)) or content.lstrip().startswith(HARNESS)


# 세션 기록에서 응답하지 않은 queue-operation 사용자 메시지 목록이다. 이후 dequeue, remove, popAll 기록이나
# 같은 내용의 user, attachment 항목이 있으면 전달된 메시지로 본다. 하네스의 계속 요청은 사용자 메시지로 보지 않는다.
# 읽지 못하면 빈 목록이다.
def waiting_messages(path: str) -> list[str]:
    pending: list[str] = []
    try:
        content = Path(path).read_bytes()
        # 대기 기록이 없는 세션은 해석하지 않는다.
        lines = content.decode("utf-8").splitlines() if b"queue-operation" in content else []
    except (OSError, ValueError):
        return pending
    for raw in lines:
        # 판정에 쓰는 유형의 이름이 없는 줄은 해석하지 않는다.
        if "queue-operation" not in raw and not (pending and ('"user"' in raw or '"attachment"' in raw)):
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("type") == "queue-operation":
            operation, content = entry.get("operation"), str(entry.get("content") or "")
            if operation == "enqueue" and content.strip():
                pending.append(content)
            elif operation in ("dequeue", "remove") and pending:
                pending.pop(0)
            elif operation == "popAll":
                pending.clear()
        elif pending and entry.get("type") in ("user", "attachment"):
            dumped = json.dumps(entry, ensure_ascii=False)
            pending = [c for c in pending if json.dumps(c, ensure_ascii=False)[1:-1] not in dumped]
    return [c for c in pending if not system_request(c)]


# 질문 도구 호출이 출처 없는 확인 주장이거나 질문의 형식, 라벨, 조사 결과 보고 원문 대조를 어기면 사유를 반환한다.
def check_question(data: dict) -> str | None:
    # 질문 입력에 출처 없는 확인 주장이 있으면 차단한다.
    text = input_text(data.get("tool_input") or {})
    claims = unsourced_claims(text, text)
    if claims:
        return REASON_SOURCE.format(sentences=" / ".join(claims[:3]))

    # 대기 메시지는 tool_guard/index.py가 모든 도구에 대해 먼저 판정한다.
    # Codex는 hook 입력과 app-server에 대기 입력 정보가 없어 판정하지 않으며, Tab으로 넣은 대기 입력은 차단하지 못한다.
    # 질문 문장과 선택지에 출처로 쓸 수 없는 경로나 식별자가 있으면 차단한다.
    found = source_leak(text, data, project_root(data.get("cwd")))
    if found:
        return REASON_SOURCE_PATH.format(found=found)

    # 질문마다 템플릿 검사를 한다.
    for question in questions_of(data.get("tool_input") or {}):
        reason = check_one(question, data)
        if reason:
            return reason
    return None

