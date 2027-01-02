#!/usr/bin/env python3
"""공용 응답을 생성하거나 응답 템플릿을 출력한다."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS)]
from sub_docs import structure_reason, RESPONSE_TEMPLATES, guide_spans, template_text
from sub_form import SOURCE_TAIL, body_of, form_gap, source_gap, source_gaps


PLACEHOLDER = re.compile(r"<[^<>\n]+>")
# 목록 항목과 표 행의 첫 줄이다.
ITEM_LINE = re.compile(r"( *)(?:-|\d+\.|\|)\s")
# 빈 문자열을 입력하면 줄째 생략할 수 있는 템플릿 줄의 표시이다. 출력에서는 지운다.
OPTIONAL = " (생략 가능)"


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


# 공용 템플릿에 JSON 배열의 값을 채우고 제목, 항목과 출처를 검사한다.
def response_text(root: Path, form: str, content: str) -> str:
    if form not in RESPONSE_TEMPLATES:
        raise ValueError(f"응답을 생성할 수 없는 템플릿입니다: {form}")
    values = json.loads(content)
    if not isinstance(values, list):
        raise ValueError("템플릿 값은 JSON 배열로 입력하십시오.")
    text = fill_response(template_text(form).strip(), values)
    body = body_of(text)
    gaps = source_gaps(body, form, root)
    if form in ("common-stop", "common-measure"):
        gaps.extend(form_gap(body, form, text))
    elif reason := structure_reason(text, form, "응답"):
        gaps.append(reason)
    # 한계 항목은 고정 라벨이 없어 출처를 별도로 확인한다.
    if form == "common-measure":
        for line in body.splitlines():
            if match := SOURCE_TAIL.search(line):
                if reason := source_gap(match[1], root):
                    gaps.append(reason)
    if gaps:
        raise ValueError(f"{form} 템플릿 검사를 통과하지 못해 응답을 생성하지 않았습니다. 보완 대상: {'; '.join(gaps[:5])}")
    return text


# 템플릿 이름과 표준 입력으로 응답을 출력하거나 응답 템플릿을 출력한다. 출력하지 못하면 사유를 출력하고 종료 코드 2를 반환한다.
def main() -> int:
    parser = argparse.ArgumentParser(prog="nestlab task responses", description="템플릿을 조회하거나 작업 응답을 생성합니다.")
    parser.add_argument("template", nargs="?", choices=RESPONSE_TEMPLATES, help="응답을 생성할 템플릿 이름")
    parser.add_argument("-r", "--root", type=Path, help="프로젝트 경로(기본값: 현재 폴더)")
    parser.add_argument("-p", "--print", dest="print_template", choices=RESPONSE_TEMPLATES, help="템플릿 원문 조회")
    args = parser.parse_args()
    if bool(args.print_template) == bool(args.template):
        parser.error("생성할 템플릿 이름 또는 --print로 조회할 이름 중 하나만 지정하십시오.")
    try:
        if args.print_template:
            print(template_text(args.print_template))
        else:
            print(response_text(args.root or Path.cwd(), args.template, sys.stdin.read()))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
