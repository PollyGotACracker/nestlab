"""출처 없이 측정이나 확인을 주장한 문장을 찾는 공용 함수이다.

호출자:
- .agents-shared/hooks/check_response_quality.py
- .agents-shared/hooks/check_tool_use/sub_question.py
입력: 검사할 전체 텍스트(message)와 코드 블록 및 인용 줄을 뺀 본문(body)
반환: unsourced_claims는 출처 없는 주장 문장 목록
한계: 출처가 주장을 실제로 뒷받침하는지는 판정하지 못한다.
"""
from __future__ import annotations

import re

PATH = re.compile(
    r"(?:[\w.@~-]+[\\/])+[\w.@-]+|\b[\w.-]+\.(?:md|py|jsonl?|ya?ml|toml|txt|csv|log|js|tsx?|html|css)\b")
URL = re.compile(r"https?://\S+")
INLINE = re.compile(r"`[^`\n]+`")
SOURCE = re.compile(PATH.pattern + "|" + URL.pattern + "|" + INLINE.pattern)
CLAIM = re.compile(r"호출됐|호출되었|확인했|측정했|동작합니다|동작해요|동작했|통과했")
NEGATION = re.compile(r"하지 않|않았|못 |못했|없")
# 조건절과 입력 대상의 설명은 작업 불가 주장 검사에서 제외한다.
INACCESSIBLE = re.compile(r"(?:볼|읽을|열|접근할|확인할|찾을|조회할|할) 수 없"
                          r"(?!을\s+때|는\s+(?:경우|문자열|입력|값|데이터))"
                          r"|불가능(?!한\s+(?:문자열|입력|값|데이터))")
QUOTED = re.compile(r"\"[^\"\n]*\"|“[^”\n]*”|'[^'\n]*'|‘[^’\n]*’")

REASON_SOURCE = "문장 '{sentences}'에 근거가 없습니다.\n출처(파일:행, 파일 경로, 링크, 커맨드 결과)를 추가하십시오."


# 문장 부호 뒤 공백이나 줄바꿈으로 본문을 나누고 빈 문장을 제거한다.
def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


# 출처 없이 측정이나 확인을 주장한 긍정형 문장과 출처 없는 불가 주장 문장 목록을 반환한다.
def unsourced_claims(message: str, body: str) -> list[str]:
    sentences = split_sentences(body)

    # 불가 주장은 응답 다른 곳의 출처로 대신할 수 없어 같은 문단(빈 줄로 나뉜 줄 묶음) 안에 출처가 있어야 한다.
    # 따옴표로 인용한 예시는 주장이 아니므로 인용 구간을 뺀 문장으로 판정한다.
    blind = [s for paragraph in re.split(r"\n\s*\n", body) if not SOURCE.search(paragraph)
             for s in split_sentences(paragraph) if INACCESSIBLE.search(QUOTED.sub("", s))]

    # 긍정형 주장의 출처 판정 단위는 응답 전체이다. 출처는 코드 블록과 인용을 뺀 본문 앞의 원문에서도 찾는다.
    if SOURCE.search(message):
        return blind
    return blind + [s for s in sentences
                    if CLAIM.search(QUOTED.sub("", s)) and not NEGATION.search(QUOTED.sub("", s))]
