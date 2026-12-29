"""응답 본문의 구현안(`## 구현안 <번호>. <구현안 이름>` 절)에서 칸 줄 원문을 읽는 공용 모듈이다.

호출자:
- .agents-shared/hooks/record_workflow_stage.py(승인 메시지 직전 응답의 구현안 해석)
- .agents-shared/hooks/check_workflow_response/sub_record.py(승인된 구현안의 요구사항 번호 해석)
입력: 에이전트 응답 본문 문자열
반환: 구현안 dict 목록(`number`, `name`, `fields`)과 연결된 요구사항의 (번호, 이름)
구현 내용과 기대 결과는 빈 줄과 들여쓴 코드 블록을 포함한 들여쓴 후속 줄도 읽는다. 칸 밖 코드 블록의 줄은 읽지 않는다.
"""
from __future__ import annotations

import re

HEAD = re.compile(r"^## 구현안 (\d+)\. (.+?)\s*$")
SECTION = re.compile(r"^## \S")
FIELD = re.compile(r"^- ([^:\n]+):[ \t]*(.*?)\s*$")
FENCE = re.compile(r"^\s*(?:```|~~~)")
REQUIREMENT = re.compile(r"^요구사항 (\d+)\. (.+?)\s*$")
# 구현 문서 기록에 필요한 구현안 칸이다.
CELLS = ("요구사항", "목표", "문제", "대상", "범위", "경계", "구현 내용", "기대 결과", "한계", "잠재 위험", "사후 실측", "사후 실측 사유")
# 들여쓴 후속 줄을 값에 이어 붙이는 칸이다.
MULTILINE = ("구현 내용", "기대 결과")


# 응답 본문에서 구현안의 번호, 이름과 칸별 원문을 반환한다. 칸이 빠졌거나 요구사항 줄 형식이 틀린 구현안은 뺀다.
def parse_confirmed(text: str) -> list[dict]:
    if (text or "").partition("\n")[0].rstrip() != "[plan: confirmed]":
        return []
    out, current, fence, continuation = [], None, False, None
    for line in (text or "").splitlines():
        if continuation and (fence or not line.strip() or line.startswith(("  ", "\t"))):
            current["fields"][continuation] += "\n" + line
            fence ^= bool(FENCE.match(line))
            continue
        if FENCE.match(line):
            continuation = None
            fence = not fence
            continue
        if fence:
            continue
        continuation = None
        head = HEAD.match(line)
        if head:
            current = {"number": int(head[1]), "name": head[2], "fields": {}}
            out.append(current)
        elif SECTION.match(line):
            current = None
        elif current is not None and (field := FIELD.match(line)):
            continuation = field[1] if field[1] in MULTILINE and field[1] not in current["fields"] else None
            current["fields"].setdefault(field[1], field[2])
    return [c for c in out if all(c["fields"].get(cell, "").strip() for cell in CELLS)
            and REQUIREMENT.match(c["fields"]["요구사항"])]


# 구현안의 `요구사항` 칸에서 연결된 요구사항의 (번호, 이름)을 반환한다.
def requirement_of(confirmed: dict) -> tuple[int, str]:
    m = REQUIREMENT.match(confirmed["fields"]["요구사항"])
    return int(m[1]), m[2]
