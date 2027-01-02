"""작업 로그 본문을 절과 칸 단위로 읽고 구현안 참조를 검사하는 공용 모듈이다.

입력: 작업 로그 본문 문자열
반환: Document, 칸 값 목록, 요구사항 (이름, 본문) 목록이며 미달이면 사유 문자열을 담은 ValueError를 던진다.
한계: 문서의 구조와 칸 형식만 읽고 자연어 내용은 판정하지 않는다."""

from __future__ import annotations

import re



# 조건이 거짓이면 사유를 담은 ValueError를 던진다.
def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


# 백틱으로 감싼 자리표시자에 넣을 문서 값에서 백틱을 지운다.
def bare(value) -> str:
    return str(value).replace("`", "")


# 값이 비어 있지 않고 자리표시자가 남지 않았으면 True를 반환한다.
def filled(value: str) -> bool:
    # 코드 표기와 HTML 주석, 경로 자리표시자를 뺀 본문을 만든다.
    prose = re.sub(r"`[^`\n]+`|<!--.*?-->", "", value, flags=re.S)
    prose = re.sub(r"(?<=[/\\])<[^<>\n]+>(?=[/\\])", "경로", prose)

    # 빈 값과 남은 자리표시자를 판정한다.
    return value.strip().rstrip(".") not in EMPTY and not re.search(r"<[^<>\n]+>", prose)

class Document:
    # 구조 검사에서 fenced code와 HTML 주석을 제외하고 원문은 별도로 보존한다.

    # 줄과 코드 블록, 제목을 분류해 보관하고 닫히지 않은 구간과 중복 제목은 ValueError로 차단한다.
    def __init__(self, text: str):
        # 문서 줄을 읽어 코드 블록과 주석 구간 상태를 초기화한다.
        self.raw = text.splitlines()
        self.lines = []
        self.blocks = []
        fence = None
        start = 0
        comment = False

        # 줄마다 코드 블록과 HTML 주석 안 내용을 빼고 구조 검사용 줄을 만든다.
        for index, raw in enumerate(self.raw):
            if fence:
                if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", raw):
                    self.blocks.append((start, index, "\n".join(self.raw[start + 1:index])))
                    fence = None
                self.lines.append("")
                continue
            line = ""
            rest = raw
            while rest:
                if comment:
                    _, end, rest = rest.partition("-->")
                    if not end:
                        break
                    comment = False
                else:
                    before, begin, rest = rest.partition("<!--")
                    line += before
                    if not begin:
                        break
                    comment = True
            opening = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
            if opening:
                fence, start = opening.group(1), index
                line = ""
            # 템플릿의 들여쓰기는 2칸이다. Markdown의 들여쓴 코드는 제외한다.
            self.lines.append("" if line.startswith(("    ", "\t")) else line)
        require(not fence and not comment, R_UNCLOSED)

        # 제목 위치와 수준을 추출한다.
        self.headings = []
        for index, line in enumerate(self.lines):
            match = re.match(r"^(#{1,6}) (.+?)\s*$", line)
            if match:
                self.headings.append((index, len(match[1]), match[2]))

        # 제목 문자열이 중복되면 절을 확정할 수 없으므로 차단한다.
        # 안 블록과 결과 블록의 하위 제목(주장 목록, 주장 판정, 열람 범위, 한계)은 직전 검토 또는 결과 제목 범위에서 비교한다.
        # 구현안 항목의 칸 제목(목표, 기대 결과 등)은 직전 `구현안 <번호>. <이름>` 제목 범위에서 비교한다.
        keys, review, item = [], "", ""
        for _, _, title in self.headings:
            review = title if re.match(r"조사 \d+\. .+ 결과$|\d+회차 반증 결과$", title) else review
            item = title if re.fullmatch(REQ_TITLE, title) or title.startswith("구현안 <번호>. ") else item
            if title in FIELDS and item:
                keys.append((item, title))
            else:
                keys.append((review, title) if re.match(r"안 \d+\.|(?:주장 목록|주장 판정|열람 범위|한계)$", title) else ("", title))
        require(len(keys) == len(set(keys)), R_DUP_TITLE)

    # 제목 문자열로 절의 줄 범위(시작, 끝)를 찾는다. 수준(`#` 개수)은 보지 않는다.
    def bounds(self, title: str) -> tuple[int, int]:
        # 제목이 일치하는 절을 찾는다.
        for index, level, name in self.headings:
            if name == title:
                # 하위 항목 제목은 절 안에 포함하는 절의 패턴이다.
                children = {
                    "구현안 목록": REQ_TITLE,
                    "작업 계획": r"검증 계획|잠재적 위험|진행 순서|작업 기준 자료|배정 범위|조회 대상|변경 대상|생성 대상|문서 갱신 대상",
                    "조사 계획": r"조사 \d+\. .+",
                }
                pattern = children.get(title)

                # 더 깊은 하위 제목은 절 안에 두고, 같거나 높은 수준 중 하위 패턴이 아닌 다음 제목 앞까지를 절 끝으로 삼는다.
                end = next((i for i, depth, following in self.headings if i > index and depth <= level
                            and (not pattern or not re.fullmatch(pattern, following))), len(self.lines))
                return index + 1, end
        raise ValueError(R_NO_SECTION.format(title=title))

    # 절 본문에서 코드 블록과 주석을 뺀 텍스트를 반환한다.
    def section(self, title: str) -> str:
        start, end = self.bounds(title)
        return "\n".join(self.lines[start:end])


# 한 줄 값과 칸 아래 들여쓴 목록 값을 모두 읽고 반복 칸도 보존한다. 값 안의 콜론은 칸 경계로 보지 않는다.
# 구현안 항목의 `#### <칸 이름>` 제목 칸은 다음 제목 전까지의 줄을 값 하나로 읽는다.
def values(body: str, name: str) -> list[str]:
    found = []
    lines = body.splitlines()
    names = re.escape(name)
    for index, line in enumerate(lines):
        if re.fullmatch(r"#{1,6} (?:" + names + r")\s*", line):
            parts = []
            for following in lines[index + 1:]:
                if re.match(r"#{1,6} ", following):
                    break
                parts.append(following.strip().removeprefix("- ").strip())
            found.append(" ".join(p for p in parts if p))
            continue
        # 칸 이름 줄이면 들여쓰기 깊이와 한 줄 값을 읽는다.
        match = re.match(r"^(\s*)(?:- )?(?:" + names + r"):[ \t]*(.*?)\s*$", line)
        if not match:
            continue
        parts = [match[2]]

        # 칸보다 깊게 들여쓴 줄을 값으로 추출한다.
        for following in lines[index + 1:]:
            if following.strip() and len(following) - len(following.lstrip()) <= len(match[1]):
                break
            parts.append(following.strip().removeprefix("- ").strip())
        found.append(" ".join(p for p in parts if p))
    return found

# 구현 문서의 구현안 (제목, 본문) 목록을 반환한다.
def requirements(plan: Document) -> list[tuple[str, str]]:
    # 구현안 목록 절 안의 `<번호>. <이름>` 제목을 추출한다.
    start, end = plan.bounds("구현안 목록")
    items = [(name, plan.section(name)) for i, _, name in plan.headings
             if start <= i < end and re.fullmatch(REQ_TITLE, name)]

    # 구현안이 있는지, 제목 형식이 맞는지 확인한다.
    require(bool(items), R_NO_REQ)
    require(all(re.fullmatch(REQ_TITLE, name) for name, _ in items), R_REQ_NAME)
    return items


# 구현안 제목에서 번호를 읽는다.
def number_of(name: str) -> str:
    return re.search(r"\d+", name)[0]


# 항목 한 줄에 `(구현안 <번호>)` 표기가 있고 모든 번호가 numbers에 있으면 True이다.
def has_ref(item: str, numbers: set[str]) -> bool:
    refs = [n for group in REQ_REF.findall(item) for n in re.findall(r"(?<![\w.])\d+(?![\w.]*\.)", group)]
    return bool(refs) and all(n in numbers for n in refs)


# 절의 최상위 목록 항목마다 구현안 번호 표기를 요구한다. `없음`, `기록 없음`과 템플릿 예시 항목은 제외한다.
def check_refs(body: str, numbers: set[str], title: str) -> None:
    for line in body.splitlines():
        item = line[2:].strip() if line.startswith("- ") else ""
        if item and item.rstrip(".") not in ("없음", "기록 없음") and not re.search(r"\(구현안 <번호>\)", item):
            require(has_ref(item, numbers), R_REQ_REF.format(title=title, item=bare(item[:40])))
EMPTY = {"", "기록 없음", "없음", "미확인", "승인 대기"}


R_UNCLOSED = "닫히지 않은 코드 블록 또는 HTML 주석이 있습니다."
R_DUP_TITLE = "제목이 중복돼 문서 절을 확정할 수 없습니다."
R_NO_SECTION = "필수 절 `{title}`을 문서에서 찾지 못했습니다."


REQ_TITLE = r"구현안 \d+\. .+"
# 구현안 항목의 칸 제목이다.
FIELDS = ("사용자 확인 시각", "요구사항", "목표", "문제", "대상과 범위", "구현 내용", "기대 결과", "한계", "잠재 위험",
          "사후 실측", "사후 실측 사유", "검증", "Test Case")
R_NO_REQ = "구현안 목록에 항목이 없습니다."
R_REQ_NAME = "구현안 제목이 `구현안 <번호>. <이름>` 형식이 아닙니다."


# 번호 뒤에 `19의 결과 저장 검사`처럼 범위 설명이 붙은 표기도 번호만 읽는다.
REQ_REF = re.compile(r"\(구현안 (\d+[^()]*)\)")
R_REQ_REF = "`{title}`의 항목 `{item}`에 구현안 목록에 있는 번호의 `(구현안 <번호>)` 표기가 없습니다."
