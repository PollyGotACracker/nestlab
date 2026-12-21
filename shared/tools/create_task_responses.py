#!/usr/bin/env python3
"""현재 진행 작업의 응답 템플릿과 표준 입력으로 템플릿 검사를 통과한 최종 응답을 생성하거나 응답 템플릿을 출력한다."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS), str(HOOKS / "check_workflow_response"), str(HOOKS / "check_tool_use")]
from sub_call import VERDICT
from sub_docs import OPTION, OPTION_CLAIM, RESPONSE_FORMS, RESPONSE_TEMPLATES, guide_spans, requirement_items, review_parts, section, sibling, strip_comments, template_text
from sub_form import FORM_HEADINGS, body_of, design_source_gaps, form_gap, source_gaps
from sub_task_responses import approval_text, response_stage_gap
from sub_paths import TASK_REL
from sub_task_index import selected_status
from sub_write import read


PLACEHOLDER = re.compile(r"<[^<>\n]+>")
# 목록 항목과 표 행의 첫 줄이다.
ITEM_LINE = re.compile(r"( *)(?:-|\d+\.|\|)\s")
# 빈 문자열을 입력하면 줄째 생략할 수 있는 템플릿 줄의 표시이다. 출력에서는 지운다.
OPTIONAL = " (생략 가능)"
# 생성기가 경과 문서 요구사항 목록 값으로 채우는 템플릿 자리이다. 표준 입력 순서에는 포함하지 않는다.
REQUIREMENT_NAME = "{요구사항 이름}"
REQUIREMENT_GOAL = "{요구사항 목표}"
REQUIREMENT_REF = re.compile(rf"요구사항 (\d+)\. {re.escape(REQUIREMENT_NAME)}")


# 템플릿의 자리표시자 순서대로 입력 값을 한 번씩만 적용한다. 사용자 안내 절의 자리표시자는 값을 적용하지 않고 원문으로 둔다.
# 목록 항목이나 표 행의 첫 자리표시자 자리에 배열 목록을 넣으면 그 항목을 배열마다 반복하고, 번호 목록은 번호를 다시 매긴다.
# `(생략 가능)` 표시 줄의 자리표시자에 빈 문자열을 넣으면 그 줄을 지운다. 입력이 맞지 않으면 ValueError이다.
def fill_response(template: str, values: list) -> str:
    guides = guide_spans(template)
    marks = [m for m in PLACEHOLDER.finditer(template) if not any(start <= m.start() < end for start, end in guides)]
    error = ValueError(f"템플릿 순서대로 비어 있지 않은 문자열 {len(marks)}개를 입력하십시오. "
                       "목록 줄과 표 행은 첫 자리표시자 자리에 그 줄 자리표시자의 배열 목록을 넣어 반복할 수 있습니다.")
    plain = lambda start, end: template[start:end].replace(OPTIONAL, "")
    out, cursor, index = [], 0, 0
    for value in values:
        if index >= len(marks):
            raise error
        mark = marks[index]
        line_start = template.rfind("\n", 0, mark.start()) + 1
        line_end = template.find("\n", mark.end()) % (len(template) + 1)

        # 배열 목록은 자리표시자가 처음 나오는 목록 항목이나 표 행을 반복한다.
        if isinstance(value, list):
            item = ITEM_LINE.match(template, line_start)
            if not item or not value or any(m.start() < mark.start() for m in marks if line_start <= m.start() < line_end):
                raise error
            end = line_end
            while end < len(template):
                following = template.find("\n", end + 1) % (len(template) + 1)
                line = template[end + 1:following]
                if not line.strip() or len(line) - len(line.lstrip(" ")) <= len(item[1]):
                    break
                end = following
            block = template[line_start:end]
            rows = [fill_response(block, row) if isinstance(row, list) else None for row in value]
            if None in rows:
                raise error
            rows = [re.sub(r"^( *)\d+\.", lambda m: f"{m[1]}{n}.", row, count=1) for n, row in enumerate(rows, 1)]
            out += [plain(cursor, line_start), "\n".join(rows)]
            cursor, index = end, index + sum(1 for m in marks if line_start <= m.start() < end)
            continue

        # 문자열은 자리표시자를 바꾸고, 생략 가능 줄의 빈 문자열은 줄을 지운다.
        if not isinstance(value, str):
            raise error
        if not value.strip():
            if OPTIONAL not in template[line_start:line_end]:
                raise error
            out.append(plain(cursor, line_start))
            cursor = min(line_end + 1, len(template))
            index += sum(1 for m in marks if line_start <= m.start() < line_end)
            continue
        out += [plain(cursor, mark.start()), value]
        cursor, index = mark.end(), index + 1
    if index != len(marks):
        raise error
    return "".join(out + [plain(cursor, len(template))])


# 응답의 요구사항 이름과 목표 자리를 경과 문서 요구사항 목록의 같은 번호 값으로 채운다.
# 목표 자리는 그 앞의 가장 가까운 요구사항 번호 값으로 채운다. 기록되지 않은 번호이면 ValueError이다.
def fill_requirements(text: str, status: Path) -> str:
    recorded = requirement_items(read(status))
    out, goal = [], None
    for line in text.split("\n"):
        if ref := REQUIREMENT_REF.search(line):
            number = int(ref[1])
            if number not in recorded:
                raise ValueError(f"경과 문서 요구사항 목록에 요구사항 {number}이 없습니다. plan-request로 먼저 보고하십시오.")
            name, goal, _ = recorded[number]
            line = line.replace(REQUIREMENT_NAME, name)
        if REQUIREMENT_GOAL in line:
            if goal is None:
                raise ValueError("목표 자리 앞에 요구사항 번호가 없습니다.")
            line = line.replace(REQUIREMENT_GOAL, goal)
        out.append(line)
    return "\n".join(out)


# 조사 계획의 항목명과 일치하면 후보마다 조사 결과와 반증 판정을 대조한다.
def review_gap(status: Path, title: str, shown: list[str]) -> str | None:
    research = read(sibling(status, "research"))
    item = re.search(rf"(?m)^### 조사 (\d+)\. {re.escape(title.strip())}[ \t]*$",
                     section(research, "조사 계획"))
    if not item:
        return "조사 계획의 항목명과 비교할 후보를 대조하십시오." if shown else None
    if not shown:
        return "조사한 항목은 비교표와 검토 후보가 필요합니다."
    result = section(research, f"조사 {item[1]}. {title.strip()} 결과")
    options = set(OPTION.findall(result))
    if len(set(shown)) != len(shown) or not set(shown) <= options:
        return "조사 결과의 안 번호와 이름을 유지하십시오."
    refute = read(sibling(status, "refute"))
    claims = section(refute, "주장 목록")
    verdicts = {m[1]: m[2] for line in section(refute, "회차 결과").splitlines() if (m := VERDICT.match(line))}
    checked = set()
    for match in OPTION_CLAIM.finditer(section(result, "주장 목록")):
        if match[1] != item[1]:
            continue
        fact = match[0].split("[", 1)[1]
        saved = re.search(rf"(?m)^- 주장 (\d+)[:：][ \t]*\[{re.escape(fact)}$", claims)
        if not saved or saved[1] not in verdicts:
            return "조사 결과 전체의 주장 판정이 필요합니다."
        if match[2] in shown and verdicts[saved[1]] != "지지":
            return "검토 후보의 반증 또는 미확인 주장을 먼저 해소하십시오."
        checked.add(match[2])
    if options != checked:
        return "모든 대안에 대한 주장과 반증 결과가 필요합니다."
    return None


# 생성한 응답 본문의 요구사항 자리를 채우고 템플릿 검사를 적용해 통과한 본문만 반환한다. 검사에 통과하지 못하면 ValueError이다.
# 제목이 정해진 템플릿만 검사하고, 구현 승인 요청과 구현 진행 본문은 그대로 반환한다.
def response_text(root: Path, form: str, content: str) -> str:
    text = fill_requirements(filled_response(root, form, content), selected_status(root))
    if form in FORM_HEADINGS:
        body = body_of(text)
        gaps = form_gap(body, form, text) + source_gaps(body, form, root) + design_source_gaps(text, root)
        if gaps:
            raise ValueError(f"{form} 템플릿 검사를 통과하지 못해 응답을 생성하지 않았습니다. 보완 대상: {'; '.join(gaps[:5])}")
    return text


# 선택한 작업의 템플릿과 표준 입력으로 최종 응답 본문을 생성한다.
def filled_response(root: Path, form: str, content: str) -> str:
    status = selected_status(root)
    if not status:
        raise ValueError("현재 진행 작업을 선택하십시오.")
    if reason := response_stage_gap(status, form):
        raise ValueError(reason)
    if form == "plan-implement":
        return approval_text(status)
    template = strip_comments(template_text(form)).strip()
    if form == "implement-progress":
        if not content.strip():
            raise ValueError("진행 본문을 입력하십시오.")
        return template + "\n\n" + content.rstrip("\r\n")
    values = json.loads(content)
    if not isinstance(values, list):
        raise ValueError("템플릿 값은 JSON 배열로 입력하십시오.")
    if form == "plan-request" and len(values) > 3:
        head, item = template.rsplit("\n\n", 1)
        return head + "\n\n" + "\n".join(fill_response(item, values[i:i + 3]) for i in range(0, len(values), 3))
    # 구현안별 값 배열의 목록이면 확정 방법 절은 한 번만 두고 구현안 절을 배열마다 반복한다.
    if form == "plan-confirmed" and values and all(isinstance(value, list) for value in values):
        item_start = re.search(r"(?m)^## [^\n]*<", template).start()
        head, item = template[:item_start], template[item_start:]
        return head + "\n\n".join(fill_response(item, value) for value in values)
    if form != "plan-report":
        text = fill_response(template, values)
        if form == "plan-design" and not values[0].isdecimal():
            raise ValueError("설계 논의의 요구사항 번호를 숫자로 입력하십시오.")
        return text
    if len(values) < 2 or not isinstance(values[0], str) or not isinstance(values[1], str) or not values[1].isdecimal():
        raise ValueError("조사 항목 이름과 요구사항 번호를 입력하십시오.")
    head, option, opinion = review_parts(template)
    if len(values) == 5:
        if reason := review_gap(status, values[0], []):
            raise ValueError(reason)
        return fill_response(head + opinion, values)

    # 비교표와 각 안의 입력 배열을 받아 원본의 안 블록을 반복한다.
    if len(values) < 7 or not isinstance(values[5], list) or not 1 <= len(values[5]) <= 3:
        raise ValueError("검토 입력: 항목 이름, 요구사항 번호, 조사 질문, 조사 결과 요약, 비교표, 후보별 배열 1~3개, 의견")
    if not all(isinstance(row, list) and len(row) >= 2 for row in values[5]):
        raise ValueError("각 후보의 입력 값을 배열로 작성하십시오.")
    shown = [f"안 {row[0]}. {row[1]}" for row in values[5]]
    if reason := review_gap(status, values[0], shown):
        raise ValueError(reason)
    if len(shown) == 1:
        if len(values) != 9:
            raise ValueError("추가 조사 근거와 단일 후보 사유를 의견 뒤에 입력하십시오.")
        opinion += "\n- 추가 조사 근거: <근거>\n- 단일 후보 사유: <사유>"
    prefix = fill_response(head + "### 비교표\n\n<비교표>\n\n### 후보별 설명\n\n", values[:5])
    options = "".join(fill_response(option, row) for row in values[5])
    return prefix + options + fill_response(opinion, values[6:])


# 템플릿 이름과 표준 입력으로 응답을 출력하거나 응답 템플릿을 출력한다. 출력하지 못하면 사유를 출력하고 종료 코드 2를 반환한다.
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("template", nargs="?", choices=RESPONSE_FORMS)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--print-template", choices=RESPONSE_TEMPLATES)
    parser.add_argument("--task", dest="task_id")
    args = parser.parse_args()
    root = args.root or Path.cwd()
    if args.print_template:
        if args.template:
            parser.error("템플릿 출력에는 생성할 템플릿 이름을 함께 사용할 수 없습니다.")
        if not args.task_id:
            print(template_text(args.print_template))
            return 0
        # 작업 ID가 있으면 구현 승인 요청 본문을 작업 문서 원문으로 채워 출력한다.
        if args.print_template != "plan-implement":
            parser.error("작업 문서로 채우는 템플릿은 plan-implement뿐입니다.")
        try:
            print(approval_text(root / TASK_REL / args.task_id / "status.md"))
        except (OSError, TypeError, ValueError) as error:
            parser.error(f"작업 문서를 읽을 수 없습니다: {error}")
        return 0
    if not args.template or args.task_id:
        parser.error("응답 생성에는 템플릿 이름만 지정하고 표준 입력으로 값을 전달하십시오.")
    try:
        content = "" if args.template == "plan-implement" else sys.stdin.read()
        print(response_text(root, args.template, content))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
