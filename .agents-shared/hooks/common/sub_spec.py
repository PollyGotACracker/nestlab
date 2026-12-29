"""구현 문서 구현안 절의 hook 관리 칸을 읽고 쓰는 공용 모듈이다.

호출자:
- .agents-shared/hooks/record_workflow_stage.py(구현안 뒤 사용자 `승인` 메시지로 구현안 원문을 사용자 확인 시각과 구현안 칸에 기록)
- .agents-shared/hooks/check_tool_use/sub_scope.py(에이전트의 hook 관리 칸 직접 수정 잠금)
- .agents-shared/hooks/common/sub_task_docs.py(구현 승인 요청 본문 생성)
입력: 구현 문서의 `구현안 목록` 절 본문 또는 구현 문서 전문
반환: 칸 값 dict 또는 칸을 바꾼 절 본문
"""
from __future__ import annotations

import re
import textwrap

from sub_docs import FENCE_LINE, template_section

TEMPLATE = "spec"
NUMBER = re.compile(r"### 구현안 (\d+)\. ")
LINKED = re.compile(r"^-?\s*요구사항 (\d+)\.")
LOCKED = ("사용자 확인 시각", "기대 결과")
# 사용자 확인 시각이 기록된 절에서 추가로 잠기는 칸이다.
CONFIRMED_LOCKED = ("요구사항", "목표", "문제", "대상과 범위", "구현 내용", "한계", "잠재 위험", "사후 실측", "사후 실측 사유")
STAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")


# 줄 목록에서 코드 블록 밖 Markdown 제목 줄의 번호 집합이다.
def heading_lines(lines: list[str]) -> set[int]:
    out, fence = set(), False
    for i, line in enumerate(lines):
        if FENCE_LINE.match(line):
            fence = not fence
        elif not fence and re.match(r"#{1,6} ", line):
            out.add(i)
    return out


# 절 본문을 (번호, 절 본문) 목록으로 나눈다. 번호가 없는 머리말과 템플릿 자리표시 절의 번호는 None이다.
def blocks(body: str) -> list[tuple[int | None, str]]:
    lines = re.split(r"(?<=\n)", body)
    cuts = [0, *sorted(i for i in heading_lines(lines) if lines[i].startswith("### ")), len(lines)]
    out = []
    for start, end in zip(cuts, cuts[1:]):
        part = "".join(lines[start:end])
        m = NUMBER.match(part)
        if part:
            out.append((int(m[1]) if m else None, part))
    return out


# 절에서 `#### name` 칸의 (줄 목록, 본문 시작, 본문 끝)이다.
# 칸이 없으면 시작과 끝이 -1이다. 본문 앞뒤 빈 줄은 범위에서 뺀다.
def span(block: str, name: str) -> tuple[list[str], int, int]:
    lines = block.split("\n")
    head = next((i for i, l in enumerate(lines) if l.rstrip() == f"#### {name}"), None)
    if head is None:
        return lines, -1, -1
    start = head + 1
    end = min((i for i in heading_lines(lines) if i >= start), default=len(lines))
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines, start, end


# 칸 본문을 줄 목록으로 바꾼 절을 반환한다. 칸이 없으면 절 그대로이다.
def set_lines(block: str, name: str, new: list[str]) -> str:
    lines, start, end = span(block, name)
    if start < 0:
        return block
    return "\n".join(lines[:start] + new + lines[end:])


# 칸 본문을 줄 끝 공백 없이 이은 문자열이다.
def text_of(block: str, name: str) -> str:
    lines, start, end = span(block, name)
    return "\n".join(l.rstrip() for l in lines[start:end]).strip() if start >= 0 else ""


# 구현 문서 템플릿의 구현안 절 자리표시 본문이다.
def template_block() -> str:
    tpl = template_section(TEMPLATE, "구현안 목록")
    return tpl[tpl.index("### "):].rstrip("\n") + "\n\n"


# 한 절에서 hook만 쓰는 칸의 값을 이은 문자열이다. 사용자 확인 시각이 기록된 절은 확정으로 잠기는 칸을 더한다.
def locked_text(block: str) -> str:
    if STAMP.fullmatch(text_of(block, "사용자 확인 시각")):
        return "\n--\n".join(text_of(block, name) for name in LOCKED + CONFIRMED_LOCKED)
    return "\n--\n".join(text_of(block, name) for name in LOCKED)


# 구현 문서 전문 또는 구현안 목록 절 본문에서 번호별 hook 관리 칸 값이다.
def cells(body: str) -> dict[int, str]:
    return {k: locked_text(t) for k, t in blocks(body) if k is not None}


# 템플릿 자리표시 절의 hook 관리 칸 값이다.
def blank_cells() -> str:
    return locked_text(template_block())


# 안 설명 앞의 목록 표식과 `안 <번호>. <이름>: ` 접두를 뗀 문자열이다.
def desc(text: str) -> str:
    return re.sub(r"^\s*(?:[-*]\s+)?(?:안 \d+\. [^:]+: )?", "", text.strip())


QUOTE_PAIRS = {"'": "'", '"': '"', "‘": "’", "“": "”"}


# 안 설명을 `다.`로 끝나는 문장 단위로 나눈 목록이다. 따옴표 안과 문장 안의 번호 뒤 마침표는 나누지 않으며, 닫히지 않은 따옴표 뒤는 나누지 않는다.
def sentences(text: str) -> list[str]:
    body, parts, start, closer = desc(text), [], 0, ""
    for i, ch in enumerate(body):
        if closer:
            closer = "" if ch == closer else closer
        elif ch in QUOTE_PAIRS:
            closer = QUOTE_PAIRS[ch]
        elif ch == "." and body[max(i - 1, 0)] == "다" and body[i + 1:i + 2].isspace():
            parts.append(body[start:i + 1])
            start = i + 1
    parts.append(body[start:])
    return [p.strip() for p in parts if p.strip()]


# 값 한 줄을 목록 줄로 바꾼다. 이미 목록 표식이 있으면 그대로 둔다.
def bullet(value: str) -> str:
    value = value.strip()
    return value if value.startswith("- ") else f"- {value}"


# 구현안 목록 절 본문에서 `요구사항` 칸이 요구사항 requirement인 구현안 번호 목록이다.
def linked_numbers(body: str, requirement: int) -> list[int]:
    out = []
    for k, block in blocks(body):
        cell = LINKED.match(text_of(block, "요구사항"))
        if k is not None and cell and int(cell[1]) == requirement:
            out.append(k)
    return out


# 여러 줄 칸 값을 목록 줄로 바꾼다. 값 전체가 들여쓴 후속 줄이면 공통 들여쓰기를 없앤다.
# 들여쓴 표와 목록은 첫 줄 아래의 원래 줄 구조를 유지하고, 한 줄 값은 문장마다 목록 줄로 나눈다.
def multiline(value: str) -> list[str]:
    value = textwrap.dedent(value.strip("\n")).strip()
    return [bullet(value)] if "\n" in value else [f"- {s}" for s in sentences(value)]


# 구현안 목록 절 본문에 ops를 순서대로 적용한 본문을 반환한다. names는 새 절 제목에 쓸 번호별 이름이다.
# ops:
# - ("confirm", 번호, 이름, 칸 dict, 확인 시각): 구현안의 요구사항, 목표, 문제, 대상과 범위, 구현 내용, 기대 결과, 한계, 잠재 위험, 사후 실측 칸과 사용자 확인 시각을 쓴다.
# - ("drop", 번호, 사유): 해당 번호 절을 삭제한다. 절이 없으면 새 절을 만들지 않는다. 사유는 쓰지 않는다.
def apply(body: str, ops: list[tuple], names: dict[int, str]) -> str:
    parts = blocks(body)

    # 번호의 절 위치를 반환한다. 없으면 템플릿 자리표시 절을 지우고 번호 순서 위치에 템플릿으로 새 절을 만든다.
    def find(n: int) -> int:
        nonlocal parts
        for i, (k, _) in enumerate(parts):
            if k == n:
                return i
        parts = [(k, t) for k, t in parts if not (k is None and re.match(r"### 구현안 <", t))]
        at = next((i for i, (k, _) in enumerate(parts) if k is not None and k > n), len(parts))
        heading = re.sub(r"(?m)^### .*$", lambda _: title(n, names.get(n, "구현안")), template_block(), count=1)
        parts.insert(at, (n, heading))
        return at

    title = lambda n, name: f"### 구현안 {n}. {name}"
    rename = lambda block, n, name: re.sub(r"(?m)^### .*$", lambda _: title(n, name), block, count=1)

    for op in ops:
        n = op[1]
        if op[0] == "confirm":
            # 같은 구현안이 이미 기록돼 있으면 확인 시각을 유지하고 다시 쓰지 않는다.
            _, _, name, cell, stamp = op
            i = find(n)
            block = rename(parts[i][1], n, name)
            cells_ = {"요구사항": [cell["요구사항"].strip()], "목표": [bullet(cell["목표"])], "문제": [cell["문제"].strip()],
                      "대상과 범위": [f"- {key}: {cell[key]}" for key in ("대상", "범위", "경계")],
                      "구현 내용": multiline(cell["구현 내용"]), "기대 결과": multiline(cell["기대 결과"]),
                      "한계": [bullet(cell["한계"])], "잠재 위험": [bullet(cell["잠재 위험"])],
                      "사후 실측": [bullet(cell["사후 실측"])], "사후 실측 사유": [bullet(cell["사후 실측 사유"])]}
            same = all(text_of(block, c) == "\n".join(v) for c, v in cells_.items()) and STAMP.fullmatch(text_of(block, "사용자 확인 시각"))
            for key, lines in cells_.items():
                block = set_lines(block, key, lines)
            parts[i] = (n, block if same else set_lines(block, "사용자 확인 시각", [stamp]))
        else:
            # 폐기 답은 해당 번호 절을 지우고, 절이 없는 번호는 건너뛴다.
            parts = [(k, t) for k, t in parts if k != n]

    # 새 절이 들어간 자리에서 절 사이 빈 줄을 맞추고 이어 붙인다.
    texts = [t if k is None or t.endswith("\n\n") else t.rstrip("\n") + "\n\n" for k, t in parts[:-1]]
    return "".join(texts + [parts[-1][1]] if parts else [])
