"""Markdown 문서 전체에서 전역 문장 규칙 위반과 문맥 검토 항목을 찾는다."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

# Markdown 본문과 제목
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INLINE = re.compile(r"(`+)[^`\n]*?\1|(?<=\])\([^)]*\)|https?://\S+")
TITLE = re.compile(r"^ {0,3}#{1,6}\s+")
UNDERLINE = re.compile(r"^ {0,3}(?:=+|-+)\s*$")
# 제목 안의 의문형 어미, 종결어미, 서술형 종결과 문장부호. 뒤에 한글이 이어지면 명사의 일부로 본다.
SENTENCE_TITLE = re.compile(r"[가-힣](?:인가|는가|은가|한가)(?:요|에|를|의|라는|라고|로|도)?(?![가-힣])"
                            r"|(?:니다|어요|아요|에요|예요|해요|세요|시오|까요|나요|죠|을까|할까)(?![가-힣])"
                            r"|(?:이|없|있|않|는|크|작|같|다르|하)다(?![가-힣])|[?!？！]")
LIST_MARK = re.compile(r"^\s*(?:[-*+] |\d+[.)] )")
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
# 긍정 서술 뒤에 이어 붙인 부정 서술. 조건절과 이유 설명은 제외한다.
AFFIRMATION = re.compile(r"[다요][.!]?$")
NEGATION = re.compile(r"(?:지\s*않(?:는다|습니다|아요)|(?:이|가)\s*아니(?:다|에요|예요)|(?:이|가)\s*아닙니다)[.!]?$")
CONDITION = re.compile(r"[가-힣]면[\s,]|더라도|도록|^이유:")
SUBJECT = re.compile(r"(?:^|[.!?]\s+)([가-힣A-Za-z0-9_]{2,})(?:은|는|이|가)\s+")
# 작업물의 개인 경로, 이메일과 비공개 식별자
HOME_PATH = re.compile(r"(?<![\w/\\])(?:[A-Za-z]:[/\\]Users|/(?:Users|home)|~|%USERPROFILE%|\$(?:HOME|\{HOME\}|env:USERPROFILE))[/\\][^/\\\s]+", re.I)
PRIVATE = re.compile(r"[\w.+-]+@(?!example\.(?:com|net|org)\b)[\w.-]+\.[a-zA-Z]{2,}"
                     r"|(?:session_id|세션 (?:ID|식별자))\s*[:=]\s*[\w-]{8,}", re.I)
# 복합 용어를 먼저 검사해 같은 위치의 '사례'를 중복 검출하지 않는다.
CASE_TERM = re.compile(r"(?<!\w)(?:(시험|테스트|사용|경계)\s*|사용자\s*)?사례")
CASE_NAMES = {"시험": "Test Case 또는 테스트 케이스", "테스트": "Test Case 또는 테스트 케이스",
              "경계": "Edge Case 또는 엣지 케이스", "사용": "Use Case 또는 유스케이스"}
# 문맥과 관계없이 수정할 표기
ERRORS = (
    (re.compile(r"[\u2013\u2014]"), "긴 대시를 문장부호나 접속어로 바꾸십시오."),
    (re.compile(r"축이 흔들|내용을 짚|판단을 닫|수정이 닿"), "대상과 실제 행위를 명시하고 한국어 표현으로 변경하십시오."),
    (re.compile(r"화면을 그린|화면을 그리|짝짓는다"), "실제 기술 용어를 사용하십시오."),
    (re.compile(r"하겠습니다|해야 합니다"), "작업 예고를 현재 상태나 결과로 바꾸십시오."),
    (re.compile(r"환경상 검증하지 못"), "실행 커맨드, 오류와 중단 단계를 명시하십시오."),
    (re.compile(r"보여(?:진다|졌다|집니다)|되어진다|되었다고 보여"), "중복 피동을 수정하십시오."),
    (re.compile(r"조사를 진행(?:한다|했다)|분석을 수행(?:한다|했다)|수정 작업이 이루어"), "조사하다, 분석하다, 수정하다처럼 동사로 서술하십시오."),
)
# 문맥과 근거를 대조할 표현
REVIEWS = (
    (re.compile(r"[가-힣A-Za-z]{2,}·[가-힣A-Za-z]{2,}"), "공통 성분을 생략한 나열인지 확인하십시오."),
    (re.compile(r"(?:이|가) (?:아니라|아닌) |보다는 | 대신 |(?:을|를) 넘어 "), "비교 대상과 차이를 명시할 이유가 있는지 확인하십시오."),
    (re.compile(r"(?:단정|확정|판단|확인|검토|근거)(?:이|가|는|을|를)?\s*(?:할 수 없|하지 않|필요하|부족하|해야 한)"
                r"|가능성을 배제할 수 없|(?:의미|뜻)는 아니"), "판정에 영향을 주는 사실과 자료를 명시하십시오."),
    (re.compile(r"(?:^|[.!?]\s+)(?:다만|하지만|물론|한편)(?:[,\s]|$)"), "실제 대조나 예외가 있는지 확인하십시오."),
)


# 제목의 종결 표현을 검사한다. 한글 종성 28개 중 ㄴ(4)과 ㅆ(20)은 '-ㄴ다'와 '-ㅆ다'에 해당한다.
def sentence_title(title: str) -> bool:
    return bool(SENTENCE_TITLE.search(title)) or any(
        (ord(syllable) - ord("가")) % 28 in (4, 20) for syllable in re.findall(r"([가-힣])다(?![가-힣])", title)
    )


# 코드 블록, 인용, 주석과 머리말을 건너뛰고 원문 행 번호와 본문을 반환한다.
def prose(text: str):
    lines = text.lstrip("\ufeff").splitlines()
    front = lines[:1] == ["---"] and "---" in lines[1:]
    fence = ""
    comment = False
    for number, line in enumerate(lines, 1):
        if front:
            if number > 1 and line == "---":
                front = False
            continue
        if fence:
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + r"{" + str(len(fence)) + r",}\s*", line):
                fence = ""
            continue
        if not comment and (opening := FENCE.match(line)):
            fence = opening[1]
            continue
        if comment:
            if "-->" not in line:
                continue
            line = line.partition("-->")[2]
            comment = False
        line = re.sub(r"<!--.*?-->", "", line)
        line, marker, _ = line.partition("<!--")
        comment = bool(marker)
        if line.lstrip().startswith(">"):
            continue
        heading = bool(TITLE.match(line) or (line.strip() and number < len(lines) and UNDERLINE.fullmatch(lines[number])))
        yield number, line, heading


# 파일 전체에서 (행 번호, 판정, 수정 지시)를 반환한다. 원문에 있는 민감 정보는 출력하지 않는다.
def check_sentence(text: str) -> list[tuple[int, str, str]]:
    # 오류 메시지와 인용문도 개인 경로를 검사하되 웹 주소는 제외한다.
    paths = {n for n, line in enumerate(text.splitlines(), 1)
             if HOME_PATH.search(re.sub(r"https?://\S+", "", line, flags=re.I))}
    review = "개인 경로나 식별자를 익명화했는지 확인하십시오."
    issues = [(n, "검토", review) for n in paths]
    previous = ""
    statement = ""
    length = 0
    last = 0
    for number, raw, heading in prose(text):
        if number not in paths and PRIVATE.search(raw):
            issues.append((number, "검토", review))
        line = INLINE.sub("", raw).replace("**", "")
        table = line.lstrip().startswith("|")
        if heading and sentence_title(TITLE.sub("", line)):
            issues.append((number, "오류", "문장형이나 의문형 제목을 명사구로 바꾸십시오."))
        if heading or table or not line.strip() or number != last + 1 or LIST_MARK.match(line):
            previous, statement, length = "", "", 0
        last = number
        if not line.strip():
            continue
        length += len(line)
        if length > 500 and length - len(line) <= 500:
            issues.append((number, "검토", "500자를 넘는 문단에서 내용 전환 위치를 확인하십시오."))
        for subject in SUBJECT.findall(line):
            if subject == previous:
                issues.append((number, "검토", "연속한 문장의 주어가 반복되는지 확인하십시오."))
                break
            previous = subject
        for match in CASE_TERM.finditer(line):
            if term := match[1]:
                issues.append((number, "오류", f"{CASE_NAMES[term]}로 표기하십시오."))
            elif match[0] == "사례":
                issues.append((number, "검토", "기술 용어라면 Case 또는 케이스로 표기하십시오."))
        for level, rules in (("오류", ERRORS), ("검토", REVIEWS)):
            for pattern, instruction in rules:
                if pattern.search(line):
                    issues.append((number, level, instruction))
        if heading or table:
            continue
        for sentence in SENTENCE_BREAK.split(LIST_MARK.sub("", line).strip()):
            if statement and NEGATION.search(sentence) and not CONDITION.search(sentence):
                issues.append((number, "검토", "긍정 서술 뒤에 이어 붙인 부정 서술이 필요한지 확인하십시오."))
            statement = sentence if AFFIRMATION.search(sentence) and not NEGATION.search(sentence) else ""
    return sorted(issues, key=lambda issue: issue[0])


# 지정한 파일별 검사 결과를 출력한다. 오류는 1, 파일 읽기 실패는 2를 반환한다.
def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    failed = False
    for path in parser.parse_args().files:
        try:
            issues = check_sentence(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError) as error:
            print(f"{path}: {error}", file=sys.stderr)
            return 2
        for number, level, instruction in issues:
            print(f"{path}:{number} [{level}] {instruction}")
            failed |= level == "오류"
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
