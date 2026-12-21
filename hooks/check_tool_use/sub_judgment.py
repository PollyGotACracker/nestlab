"""조사 문서 원문 보존과 요구사항 목록 진행 상태를 검사한다.

호출자: hooks/check_tool_use/sub_scope.py
입력: 문서의 변경 전후 내용, 경과 문서 경로와 세션 기록 경로
반환:
- check_raw, check_stage는 deny 사유 문자열 또는 통과 시 None
- stop_confirmed는 중단 판정 요청에 대한 사용자 선택 답장 여부
- early_items는 구현 문서 쓰기 전에 결과가 없는 요구사항 이름 목록
"""
from __future__ import annotations

import re
from pathlib import Path

from sub_docs import review_pending, section, titles
from sub_session import read_session, reply_pairs, stop_pick
from sub_write import read


# 결과 절(`조사 결과`, `회차 결과`) 안에서 템플릿 자리표시자가 아닌 `###` 결과 블록 목록이다. 결과 절이 없으면 빈 목록이다.
def result_blocks(text: str, title: str) -> list[str]:
    if title not in titles(text):
        return []
    return [block.strip() for block in re.findall(r"(?ms)^### (?![^\n]*<).*?(?=^### |\Z)", section(text, title))]


REASON_RAW = "조사 문서의 조사 결과 절은 결과 저장 hook만 씁니다."
REASON_ROUND = "반증 문서의 회차 결과 절은 결과 저장 hook만 씁니다."


# 조사 문서와 반증 문서 쓰기에서 결과 저장 hook이 쓴 결과 블록 변경을 차단한다. 템플릿 자리표시자 블록은 비교하지 않는다.
def check_raw(new: str | None, old: str) -> str | None:
    if new is None:
        return None
    for title, reason in (("조사 결과", REASON_RAW), ("회차 결과", REASON_ROUND)):
        if result_blocks(new, title) != result_blocks(old, title):
            return reason
    return None

# 세션 기록에 중단 판정 요청 응답에 대한 사용자의 후속 작업 선택 답장이 있으면 True이다.
def stop_confirmed(transcript: str) -> bool:
    return any(stop_pick(response, message) for response, message in reply_pairs(read_session(transcript or "")))


REASON_STOP_TYPE = ("중단 유형 칸을 쓸 수 없습니다. common-stop 중단 판정 요청에 사용자가 후속 작업 번호나 "
                    "`0. <사용자정의 계획>`으로 답장한 기록이 세션에 없습니다.")
STOP_TYPE = re.compile(r"^\s*- 중단 유형:[ \t]*(.*?)\s*$", re.M)


# 칸 값이 자리표시가 아닌 실제 값이면 True이다.
def stop_filled(value: str) -> bool:
    return bool(value) and not value.startswith("<")


# 상태 문서의 중단 유형 칸 변경이 중단 판정 요청의 사용자 선택 답장을 갖췄는지 검사한다.
def check_stage(new: str | None, old: str, transcript: str) -> str | None:
    if new is None:
        return None

    # 중단 유형 칸이 새로 쓰이거나 바뀌면 사용자 선택 답장을 요구한다.
    kinds = lambda text: [v for v in STOP_TYPE.findall(text) if stop_filled(v)]
    if kinds(new) != kinds(old) and kinds(new):
        if not stop_confirmed(transcript):
            return REASON_STOP_TYPE
    return None


# 구현 문서 쓰기 전에 경과 문서 요구사항 목록에서 결과가 없는 항목 이름 목록이다.
def early_items(status: Path) -> list[str]:
    return review_pending(read(status))
