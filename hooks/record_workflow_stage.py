#!/usr/bin/env python3
"""UserPromptSubmit: 사용자 메시지에 따라 작업 단계를 기록하고 현재 단계의 템플릿별 표준 입력 순서를 안내한다."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "check_tool_use"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "check_workflow_response"))

from sub_approval import NEW_TASK as NEW_TASK_ID, apply_stage, head_line, stage_completion_reason
from sub_docs import RESPONSE_TEMPLATES, project_root, review_input, strip_comments, template_text, without_guide
from sub_paths import TASK_REL
from sub_role import director_main
from sub_scope import PLACEHOLDER
from sub_task_responses import response_stage_gap
from sub_task_index import selected_status, refresh_index
from sub_session import HARNESS, read_session
from check_context_size import CONTEXT_REASON

TASK = r"\d{8}-\d{6}-[a-z0-9]+(?:-[a-z0-9]+)*"
REASON_FORMAT = ("머리줄: 사용자에게 첫 줄 머리줄 형식이 `[plan new]`, `[작업ID]`, `[plan]`, `[implement]`, `[complete]` "
                 "또는 `[키워드 작업ID]`임을 알리십시오.")
REASON_NO_DOC = "작업 {task}: 작업 문서가 없습니다. 사용자에게 해당 작업이 없음을 알리십시오."
REASON_NO_TARGET = ("작업 색인: 현재 진행 작업이 없습니다. 프로젝트 작업 요청이면 아래 미완료 작업 중 요청과 관련된 작업을 "
                    "question-task 템플릿의 선택지로 제시하고, 기존 작업으로 진행할지 신규 작업을 착수할지 질문하십시오.")
NEW_TASK = ("신규 작업: director 지침의 계획 단계 절차대로 KST 시각과 기준 커밋을 확인하고 "
            "`nestlab-task-docs --task <YYYYMMDD-HHMMSS-name> --title \"<작업명>\" --stage plan`으로 작업 문서를 생성하십시오.")
RECORDED = "작업 {task}의 작업 단계를 `{stage}`로 기록했습니다."
SELECTED = "작업 {task}를 현재 진행 작업으로 선택했습니다. 작업 단계는 `{stage}`로 유지합니다."
REASON_NOT_APPROVED = ("현재 구현안 전체의 구현 승인 기록이 없습니다. 구현 승인 요청 줄로 사용자 `승인`을 받으면 "
                       "구현 단계로 기록됩니다.")
RECORDED_APPROVAL = "작업 {task}의 구현 승인과 작업 단계 `구현`을 기록했습니다. 구현 문서 구현안대로 구현을 배정하십시오."
RECORDED_CONFIRMATION = "작업 {task}의 구현안 {count}개를 구현 문서에, 요구사항 폐기 {dropped}개를 경과 문서에 기록했습니다."
RECORDED_REQUIREMENTS = "작업 {task}의 요구사항 {count}개를 경과 문서 요구사항 목록에 기록했습니다."
REASON_PICK_CONFLICT = "작업 {task}: 승인한 구현안 {numbers}이 폐기한 요구사항에 연결돼 있어 기록하지 않았습니다. 사용자에게 다시 확인하십시오."
NOTICE_PICK_MISSING = "승인한 구현안 {numbers}은 직전 응답에 없어 기록하지 않았습니다."
RECORDED_REIMPLEMENT = "작업 {task}의 구현안 {number} 재구현 요청을 구현 문서에 기록했습니다. 해당 담당에게 재구현을 배정하십시오."
REASON_REIMPLEMENT_NUMBER = "작업 {task}: 재구현 요청의 구현안 {number}이 구현 문서 구현안 목록에 없어 기록하지 않았습니다. 사용자에게 다시 확인하십시오."
REASON_REIMPLEMENT_FAILED = "작업 {task}: 구현 문서에 재구현 요청 절이 없어 재구현 요청을 기록하지 못했습니다."
# 중단 판정 요청 후속 작업 중 재구현 선택지의 `재구현 요청 <구현안 번호>. <수정 대상>: <수정 위치>: <기대 결과>` 문장이다.
# 수정 위치에는 `: `를 쓸 수 없다.
REIMPLEMENT_OPTION = re.compile(r"^재구현 요청 (\d+)\. ([^:\n]+): (.+?): (.+)$")
# 폐기할 요구사항 번호를 공백으로 나열한 줄과, 마지막 줄에 승인할 구현안 번호를 공백으로 나열한 승인 줄이다.
DROP_LINE = re.compile(r"(?m)^[ \t]*요구사항((?:[ \t]+\d+)+)[ \t]+폐기[ \t\r]*$")
PICK_LINE = re.compile(r"^\s*((?:\d+\s+)*\d+)(?:번만\s+|\s+)승인\s*[.!~]*\s*$")
RESPOND_NOTICE = ("`nestlab-task-responses` 표준 입력은 아래 템플릿별 자리표시자 순서에 맞춘 JSON 문자열 배열입니다.")


# 현재 진행 작업의 단계에서 생성할 템플릿별 표준 입력 순서를 반환한다. 현재 진행 작업이나 생성할 템플릿이 없으면 None이다.
def respond_context(data: dict) -> str | None:
    status = selected_status(project_root(data.get("cwd")))
    forms = [name for name in RESPONSE_TEMPLATES if name != "plan-implement"
             and not name.startswith("question-") and not response_stage_gap(status, name)] if status else []
    return "\n".join([RESPOND_NOTICE, *(line for name in forms for line in input_lines(name))]) if forms else None


# 템플릿별 표준 입력 순서와 예외 형식을 반환한다.
# plan-report는 생성기와 같은 분할로 직접 제안과 조사 항목의 입력을 각각 반환한다.
def input_lines(name: str) -> list[str]:
    if name == "implement-progress":
        return ["- implement-progress: JSON 배열 대신 자유 형식 본문을 입력하십시오."]
    template = without_guide(strip_comments(template_text(name)))
    dumps = lambda value: json.dumps(value, ensure_ascii=False)
    if name == "plan-report":
        direct, researched = review_input(template)
        return [f"- plan-report 직접 제안: {dumps(direct)}", f"- plan-report 조사 항목: {dumps(researched)}"]
    lines = [f"- {name}: {dumps(PLACEHOLDER.findall(template))}"]
    if name == "plan-confirmed":
        lines.append("  구현안이 여러 개이면 구현안별 값 배열을 하나의 JSON 배열로 입력하십시오.")
    return lines


# 요구사항 기록 결과, 머리줄 단계 기록 결과와 템플릿별 표준 입력 순서를 이은 additionalContext 문장을 반환한다. 모두 없으면 None이다.
# 모두 director 메인 세션에만 적용하고, 표준 입력 순서는 사용자 메시지마다 주입한다.
def decide(data: dict) -> str | None:
    lead = director_main(data)
    # 사용자 메시지마다 작업 폴더의 경과 문서로 색인 목록을 다시 구성한다.
    root = project_root(data.get("cwd"))
    if lead and (root / TASK_REL).is_dir():
        try:
            refresh_index(root)
        except ValueError:
            pass
    # 요구사항 목록 기록은 단계 기록과 별개로 사용자 메시지마다 실행한다.
    report = record_report(data) if lead else None
    staged = (decide_stage(data) or record_approval(data) or record_completion(data) or record_confirmation(data)
              or record_reimplement(data) or unselected(data)) if lead else None
    respond = respond_context(data) if lead else None
    return "\n".join(part for part in (report, staged, respond) if part) or None


# 마지막 실제 사용자 메시지 이후 에이전트 응답에 hook이 표시한 구현 승인 요청 줄이 있고 사용자 메시지가 승인이면,
# 그 작업 경과 문서에 구현 승인과 구현 단계를 기록하고 결과 문장을 반환한다. 해당하지 않으면 None이다.
def record_approval(data: dict) -> str | None:
    from datetime import datetime, timedelta, timezone
    from sub_gate import REQUEST_LINE, approval_request, approved_status, live_numbers
    from sub_write import read
    if not stage_approval(data.get("prompt") or ""):
        return None
    # 직전 응답 중 가장 가까운 요청 줄을 찾는다.
    shown = last_response(data)
    request = REQUEST_LINE.search(shown)
    if not request:
        return None

    # 요청 뒤 작업 문서가 바뀌어 검사를 통과하지 못하면 승인을 기록하지 않는다.
    root, task = project_root(data.get("cwd")), request[1]
    reason, _ = approval_request(root, task)
    if reason:
        return f"작업 {task}: 구현 승인을 기록하지 못했습니다. {reason}"
    status = root / TASK_REL / task / "status.md"
    stamp = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S")
    status.write_text(approved_status(read(status), stamp, live_numbers(read(status.with_name("spec.md")))), encoding="utf-8")
    recorded = apply_stage(status, "구현")
    refresh_index(root, task, current=True)
    if recorded != "구현":
        return f"작업 {task}: 구현 승인을 기록했지만 구현 단계로 기록하지 못했습니다. {implement_reason(status)}"
    return RECORDED_APPROVAL.format(task=task)


# 직전 응답에 완료 승인 요청이 있고 사용자 메시지가 승인이면 현재 진행 작업의 작업 단계를 완료로 기록하고 결과 문장을 반환한다.
# 해당하지 않으면 None이다.
def record_completion(data: dict) -> str | None:
    from sub_form import body_of, form_of
    root = project_root(data.get("cwd"))
    status = selected_status(root)
    if not stage_approval(data.get("prompt") or "") or status is None:
        return None
    if form_of(body_of(last_response(data))) != "implement-complete":
        return None
    task = status.parent.name
    recorded = apply_stage(status, "완료")
    refresh_index(root, task)
    if recorded != "완료":
        return f"작업 {task}: {recorded} 단계를 유지합니다. 다음 완료 조건을 채운 뒤 완료 승인을 다시 요청하십시오. {stage_completion_reason(status)}"
    return RECORDED.format(task=task, stage=recorded)


# 줄을 나눈 번호와 잘못된 폐기 표기를 전체 승인으로 해석하지 않는다.
def invalid_selection(prompt: str) -> bool:
    for line in prompt.splitlines():
        if re.fullmatch(r"\s*\d[\d, \t]*", line):
            return True
        if re.match(r"\s*요구사항\s*\d.*폐기", line) and not DROP_LINE.fullmatch(line):
            return True
    return False


# 번호 선택과 폐기가 포함된 답은 전체 구현 또는 완료 승인으로 처리하지 않는다.
def stage_approval(prompt: str) -> bool:
    from sub_approval import approved
    return (approved(prompt) and not DROP_LINE.search(prompt) and not invalid_selection(prompt)
            and not re.search(r"\d", prompt.strip().splitlines()[-1]))


# 직전 턴의 마지막 본문을 반환한다. 구현안은 컨텍스트 기록 후 같은 확정 요청을 유지한 경우에만 복원한다.
# 대화 기록 끝에 현재 사용자 메시지가 이미 있으면 건너뛴다. 뒤에 에이전트 항목이 있는 같은 문구의 메시지는 이전 메시지이다.
def last_response(data: dict, *, confirmation: bool = False) -> str:
    prompt, replied = (data.get("prompt") or "").strip(), False
    reminder, context = False, False
    for entry in reversed(read_session(data.get("transcript_path") or "")):
        text = entry["text"].strip()
        if entry.get("broken"):
            break
        if reminder and entry.get("stop"):
            if not entry["stop"]["reason"].startswith(CONTEXT_REASON):
                break
            context = True
        if entry["role"] == "user" and text and not text.startswith(HARNESS):
            if prompt and text == prompt and not replied:
                prompt = ""
                continue
            break
        if entry["role"] == "assistant":
            replied = True
            if text:
                if reminder:
                    return text if context and text.startswith("[plan: confirmed]") else ""
                if (confirmation and not text.startswith("[") and "[plan:" not in text
                        and re.search(r"구현안[^\n]*확정을 기다", text) and "철회" not in text):
                    reminder = True
                    continue
                return text
    return ""


# 인사나 안내 뒤의 단일 계획 서식만 읽는다. 코드 예시와 여러 서식이 섞인 응답은 기록하지 않는다.
def plan_body(text: str, kind: str) -> str:
    headers = list(re.finditer(r"(?m)^\[(?:plan|common|implement|question): [^\]\n]+\][ \t\r]*$", text))
    if len(headers) != 1 or headers[0][0].strip() != f"[plan: {kind}]":
        return ""
    start = headers[0].start()
    return "" if re.search(r"(?m)^[ \t]*(?:```|~~~)", text[:start]) else text[start:]


# 직전 응답 중 가장 최근 요구사항 보고의 항목을 현재 진행 작업 경과 문서 요구사항 목록에 기록하고 결과 문장을 반환한다.
# 이름이나 목표가 바뀐 요구사항은 결과 줄을 지워 미확정으로 되돌린다. 요구사항 보고가 없거나 요구사항 줄이 없으면 None이다.
def record_report(data: dict) -> str | None:
    from sub_form import report_items
    from sub_record import record_requirements
    status = selected_status(project_root(data.get("cwd")))
    report = plan_body(last_response(data), "request")
    if not report:
        return None
    items = report_items(report)
    if status is None or not items:
        return None
    record_requirements(status, items)
    return RECORDED_REQUIREMENTS.format(task=status.parent.name, count=len(items))


# 사용자 메시지가 승인이면 직전 구현안 응답의 구현안을 구현 문서에, 연결된 요구사항 확정을 경과 문서에 기록하고 결과 문장을 반환한다.
# `요구사항 <번호> <번호> 폐기` 줄의 요구사항은 폐기로 기록하고, 그 요구사항에 연결된 구현안은 기록하지 않는다.
# 승인 없이 폐기 줄만 있으면 폐기만 기록한다. 마지막 줄이 `<번호> <번호> 승인`이면 그 번호의 구현안만 기록한다.
# 해당하지 않으면 None이다.
def record_confirmation(data: dict) -> str | None:
    from sub_approval import approved
    from sub_display import parse_confirmed, requirement_of
    from sub_docs import requirement_items
    from sub_question import refute_gap
    from sub_record import record_plan
    from sub_write import read
    prompt = data.get("prompt") or ""
    status = selected_status(project_root(data.get("cwd")))
    approval = approved(prompt)
    drops = {int(n) for group in DROP_LINE.findall(prompt) for n in group.split()}
    if not (approval or drops) or status is None:
        return None
    task = status.parent.name

    # 번호가 포함된 승인 문구를 해석하지 못하면 전체 승인으로 처리하지 않는다.
    proposals = parse_confirmed(plan_body(last_response(data, confirmation=True), "confirmed"))
    if not proposals:
        return None
    if invalid_selection(prompt):
        return "번호는 공백으로 구분해 '요구사항 1 2 폐기'와 '3 4 승인'을 각각 한 줄에 작성하십시오."
    shown = {c["number"]: c for c in proposals}
    if len(shown) != len(proposals):
        return "구현안 번호가 중복되었습니다. 번호를 수정한 뒤 다시 승인을 요청하십시오."
    pick = None
    if approval:
        line = prompt.strip().splitlines()[-1]
        pick = PICK_LINE.match(line)
        if not pick and re.search(r"\d", line):
            return "승인할 구현안 번호를 공백으로 구분해 마지막 줄에 ‘1 2 승인’ 형식으로 작성하십시오."
    picked = ({int(n) for n in pick[1].split()} if pick else set(shown)) if approval else set()
    conflict = sorted(n for n in picked & shown.keys() if requirement_of(shown[n])[0] in drops)
    if pick and conflict:
        return REASON_PICK_CONFLICT.format(task=task, numbers=", ".join(map(str, conflict)))
    missing = sorted(picked - shown.keys())
    notice = " " + NOTICE_PICK_MISSING.format(numbers=", ".join(map(str, missing))) if missing else ""
    kept = [c for n, c in shown.items() if n in picked and requirement_of(c)[0] not in drops]

    # 폐기할 요구사항 이름은 경과 문서 요구사항 목록, 없으면 직전 구현안의 요구사항 줄에서 읽는다.
    names = {n: name for n, (name, _, _) in requirement_items(read(status)).items()}
    names.update({requirement_of(c)[0]: requirement_of(c)[1] for c in shown.values() if requirement_of(c)[0] not in names})
    drops = {n for n in drops if n in names}
    if not kept and not drops:
        return notice.strip() or None
    reason = refute_gap([status])
    if reason:
        return f"작업 {task}: 구현안을 기록하지 못했습니다. {reason}"
    try:
        record_plan(status, kept, drops, names)
    except (OSError, ValueError) as error:
        return f"작업 {task}: 승인 결과를 기록하지 못했습니다. 경과 문서와 구현 문서를 확인하십시오. ({type(error).__name__})"
    return RECORDED_CONFIRMATION.format(task=task, count=len(kept), dropped=len(drops)) + notice


# 직전 중단 판정 요청의 재구현 선택지를 사용자가 번호로 고르면 현재 진행 작업 구현 문서 재구현 요청 절에 기록하고 결과 문장을 반환한다.
# 고른 후속 작업이 재구현 선택지가 아니거나 현재 진행 작업이 없으면 None이다.
def record_reimplement(data: dict) -> str | None:
    from sub_question import spec_block
    from sub_record import record_reimplement as record
    from sub_session import stop_pick
    status = selected_status(project_root(data.get("cwd")))
    option = REIMPLEMENT_OPTION.match(stop_pick(last_response(data), data.get("prompt") or "") or "")
    if status is None or not option:
        return None
    task, number = status.parent.name, option[1]
    if spec_block([status], int(number)) is None:
        return REASON_REIMPLEMENT_NUMBER.format(task=task, number=number)
    if not record(status, number, option[2].strip(), option[3].strip(), option[4].strip()):
        return REASON_REIMPLEMENT_FAILED.format(task=task)
    return RECORDED_REIMPLEMENT.format(task=task, number=number)


# 현재 진행 작업이 없을 때의 작업 선택 안내와 색인의 미완료 작업 줄 목록을 반환한다.
def no_target(root: Path) -> str:
    from sub_task_index import PENDING, ITEM, index_text, split_index
    try:
        lines = [line for line in split_index(index_text(root))[1][PENDING] if ITEM.match(line)]
    except ValueError:
        lines = []
    return "\n".join([REASON_NO_TARGET, "미완료 작업 목록:", *(lines or ["- 없음"])])


# 머리줄이 없는 메시지에서 현재 진행 작업이 없으면 작업 선택 안내를 반환한다. 현재 진행 작업이 있으면 None이다.
def unselected(data: dict) -> str | None:
    root = project_root(data.get("cwd"))
    if head_line(data.get("prompt") or "")[0] is not None or not (root / TASK_REL).is_dir() or selected_status(root):
        return None
    return no_target(root)


# 경과 문서가 구현 단계 기록 조건을 채우지 못한 첫 위반 위치와 템플릿 이름을 반환한다. 위반이 없으면 빈 문자열이다.
def implement_reason(status: Path) -> str:
    from sub_approval import implement_approved
    from sub_document import Document
    from sub_docs import constraint_reason, structure_reason
    from sub_gate import check_causes
    text = status.read_text(encoding="utf-8-sig")
    try:
        check_causes(Document(text))
    except ValueError as error:
        return str(error)
    if not implement_approved(status, text):
        return REASON_NOT_APPROVED
    return structure_reason(text, "state") or constraint_reason(text, "state") or ""


# 머리줄을 판정해 경과 문서에 작업 단계를 기록하고 결과 문장을 반환한다. 머리줄이 없으면 None이다.
def decide_stage(data: dict) -> str | None:
    stage, task = head_line(data.get("prompt") or "")
    if stage is None:
        return None
    if stage == "보류":
        return REASON_FORMAT

    if task == NEW_TASK_ID:
        return NEW_TASK

    # 대상 작업은 머리줄 작업ID, 색인의 현재 진행 작업 순으로 정한다. 머리줄에 지정한 작업은 현재 진행 작업으로 선택한다.
    root = project_root(data.get("cwd"))
    named = task is not None
    selected = selected_status(root)
    task = task or (selected.parent.name if selected else None)
    if task is None:
        return no_target(root)
    status = root / TASK_REL / task / "status.md"
    if not status.is_file():
        return REASON_NO_DOC.format(task=task)
    recorded = apply_stage(status, stage)
    refresh_index(root, task, current=True if named else None)
    if not stage:
        return SELECTED.format(task=task, stage=recorded)
    if stage == "구현" and recorded != "구현":
        return f"작업 {task}: 구현 단계로 기록하지 못했습니다. {implement_reason(status)}"
    if stage == "완료" and recorded != "완료":
        return f"작업 {task}: {recorded} 단계를 유지합니다. 다음 완료 조건을 채운 뒤 `[complete]`를 다시 요청하십시오. {stage_completion_reason(status)}"
    return RECORDED.format(task=task, stage=recorded)


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        context = decide(json.load(sys.stdin))
    except Exception:
        return 0
    if context:
        json.dump({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}},
                  sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
