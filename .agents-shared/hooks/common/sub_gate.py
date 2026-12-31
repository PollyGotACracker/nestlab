"""조사 계획과 반증 판정의 출처와 형식을 검사한다."""
from __future__ import annotations

import re

from sub_document import Document, bare, filled, require, values

R_ITEM_FORMAT = "조사 계획의 조사 항목 이름이 `조사 <번호>. <이름>` 형식이 아닙니다."
R_NO_EXCLUDE = "조사 계획에 제외 범위가 없습니다."
R_EXCLUDE_SOURCE = "조사 계획의 제외 조건에 URL 또는 `파일:행` 형식의 출처가 없습니다."
SOURCE_FORMAT = re.compile(r"https?://\S+|[^\s:]*[./\\][^\s:]*:\d+")
SOURCE_VALUE = re.compile(r"출처:\s*([^)\n]*)")
R_SOURCE_FORMAT = "조사 문서의 출처가 URL 또는 `파일:행` 형식이 아닙니다. 출처 `{value}`를 고치십시오."
R_NO_VERDICT = "반증 판정과 출처가 없습니다."
R_VERDICT_SOURCE = "반증 판정의 출처가 URL 또는 `파일:행` 형식이 아닙니다."
R_VERDICT_FORMAT = "반증 결과 `{line}`: 판정 줄 형식이 log-refute 템플릿과 다릅니다."
CLAIM_START = re.compile(r"^[\s\-*]*주장\s*\d+\s*[:：]\s*(?:지지|반증|미확인)")


# 줄의 `출처:` 값 중 URL 또는 `파일:행` 형식이 아닌 첫 값을 반환한다. 모두 형식에 맞으면 None이다.
def bad_source(line: str) -> str | None:
    # 조사 문서 템플릿의 `<`로 시작하는 자리표시자 값은 제외한다.
    return next((v.strip() for v in SOURCE_VALUE.findall(line)
                 if not v.strip().startswith("<") and not SOURCE_FORMAT.search(v)), None)


# 조사 문서의 조사 계획을 검사하고 조사 항목 이름 목록을 반환한다.
def research_items(research: Document) -> list[str]:
    # 조사 항목 제목의 형식을 확인한다.
    body = research.section("조사 계획")
    start, end = research.bounds("조사 계획")
    items = [name for i, _, name in research.headings if start <= i < end and name.startswith("조사 ")]
    require(all(re.fullmatch(r"조사 \d+\. .+", name) for name in items), R_ITEM_FORMAT)

    # 제외 범위마다 출처가 있는지 확인한다.
    excluded = values(body, "제외 범위")
    require(bool(excluded), R_NO_EXCLUDE)
    for exclusion in excluded:
        require(exclusion.rstrip(".") == "없음" or (filled(exclusion) and bool(SOURCE_VALUE.search(exclusion))
                                                    and bad_source(exclusion) is None), R_EXCLUDE_SOURCE)
    return items


# 반증 원문에 판정 줄이 있고 출처가 URL 또는 `파일:행`인지 확인한다.
def check_refutation(message: str) -> None:
    # 판정 상수를 불러온다.
    from sub_call import VERDICT

    # 판정 줄을 선별하고, `주장 <번호>:`로 시작하지만 판정 형식이 아닌 줄은 거부한다.
    lines = message.splitlines()
    for line in lines:
        require(VERDICT.match(line) or not CLAIM_START.match(line), R_VERDICT_FORMAT.format(line=bare(line.strip()[:80])))
    verdicts = [VERDICT.match(line) for line in lines]
    verdicts = [m for m in verdicts if m]
    require(bool(verdicts), R_NO_VERDICT)

    # 미확인이 아닌 판정의 출처 형식을 확인한다.
    require(all(m[2] == "미확인" or SOURCE_FORMAT.search(m[3]) for m in verdicts),
            R_VERDICT_SOURCE)
