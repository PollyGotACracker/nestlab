"""hook이 쓰는 작업 문서 경로와 문서 절을 읽는다.
작업 문서는 작업 폴더의 status, spec, research, refute 파일이며 템플릿은 작업 문서 템플릿 폴더에서 읽는다.

호출자:
- .agents-shared/hooks/check_tool_use.py와 그 하위 모듈
- .agents-shared/hooks/check_workflow_response.py
- .agents-shared/hooks/save_subagent_result.py
- .agents-shared/hooks/common/sub_document.py, .agents-shared/hooks/common/sub_gate.py
입력: 작업 ID, 작업 문서 본문, 저장소 경로
반환:
- record_leak는 사건 문서 경로나 세션 기록 정보가 든 첫 줄 또는 None
- project_root, doc, task_doc, sibling은 Path
- doc_kind는 문서 종류(state, input, research, refute) 또는 None
- task_id는 작업 ID 또는 None
- loop_count는 반증 회차 수
- titles와 missing_titles는 제목 목록
- section은 절 본문 문자열
- requirement_items는 경과 문서 요구사항 목록의 번호별 (이름, 목표, 결과)
- review_pending은 경과 문서 요구사항 목록에서 결과가 없는 항목 이름 목록
- review_done_numbers는 결과가 있는 요구사항 번호 집합
- measure_pending은 동적 테스트 절의 미완료 항목 이름 목록
- saved_report는 bool
- 차단 사유 문자열은 없음
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from sub_paths import ROOT, SKILL_DIR, TASK_REL, TEMPLATE_DIR

# 문서 종류별 작업 폴더 안 파일 이름이다.
FILE = {"state": "status", "input": "spec", "research": "research", "refute": "refute"}
TASK_ID = re.compile(
    rf"^input: {re.escape(TASK_REL)}/([\w.\-]+)/(?:status|spec|research|refute)\.md\s*$", re.M)
DOC_PATH = re.compile(rf"^{re.escape(TASK_REL)}/[\w.\-]+/(status|spec|research|refute)\.md$")
LOOP_ROW = re.compile(r"^\| *(\d+) *\|", re.M)
HEADING = re.compile(r"^(#{1,6}) (.*)$")
TOKEN = re.compile(r"\"(?:\\.|[^\"\\])*\"|'[^']*'|[^\s;&|<>()=\"']+")
# 세션 기록 경로, 기록 파일, 세션, thread, 서브에이전트 id, 사건 ID, 사건 문서 파일 경로 형식이다.
SESSION = re.compile(
    r"\.claude[\\/]+projects|\.codex[\\/]+sessions|\.jsonl\b|\brollout-\d|\bagent-[0-9a-f]{8,}\b"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"  # 세션 및 thread UUID
    r"|\b\d{8}(?:-\d{4})?-(?:[0-9a-f]{8}|unknown)\b"  # 사건 ID: 날짜, 선택 시분, 세션 접두어
    r"|(?<!\w)\.agent-logs[\\/]+incident[\\/]+[\w.\-]+\.md\b", re.I)  # 사건 문서 파일 경로


# text에서 사건 문서 파일 경로나 세션 기록 정보가 든 첫 줄이다. 없으면 None이다.
def record_leak(text: str) -> str | None:
    return next((line.strip()[:120] for line in (text or "").splitlines() if SESSION.search(line)), None)


# 도구 원본과 별개로 입력 cwd의 Git 루트 또는 cwd를 사용한다.
def project_root(cwd: str | Path | None = None) -> Path:
    # 입력 경로 또는 현재 폴더를 기준 폴더로 삼는다.
    base = Path(cwd or Path.cwd()).resolve()

    # git 최상위 폴더를 찾고, 없으면 기준 폴더를 반환한다.
    try:
        result = subprocess.run(["git", "-C", str(base), "rev-parse", "--show-toplevel"],
                                capture_output=True, text=True, encoding="utf-8", timeout=5)
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return base


# 저장소 루트, 작업 ID, 문서 종류(state, input, research, refute)로 작업 문서 경로를 반환한다.
def task_doc(root: Path, task: str, kind: str) -> Path:
    return root / TASK_REL / task / f"{FILE[kind]}.md"


# 작업 ID와 문서 종류로 작업 문서 경로를 반환한다.
def doc(task: str, kind: str, cwd: str | Path | None = None) -> Path:
    return task_doc(project_root(cwd), task, kind)


# 같은 작업의 다른 종류 문서 경로이다.
def sibling(path: Path, kind: str) -> Path:
    return path.with_name(f"{FILE[kind]}.md")


# 저장소 기준 상대 경로가 작업 문서면 종류(state, input, research, refute)이다. 아니면 None이다.
def doc_kind(rel: str) -> str | None:
    m = DOC_PATH.match(rel)
    return next(k for k, v in FILE.items() if v == m.group(1)) if m else None


# 반증 문서 본문에서 `조사 및 반증 루프` 절 안의 회차 행 수이다.
def loop_count(text: str) -> int:
    return len(LOOP_ROW.findall(section(text, "조사 및 반증 루프")))


# 문장에 적힌 작업 문서 경로에서 작업 ID를 반환한다. 없으면 None이다.
def task_id(text: str) -> str | None:
    m = TASK_ID.search(text or "")
    return m.group(1) if m else None


SAVED_LINE = "조사 결과를 {path}의 `{slot}` 칸에 저장했습니다."
SAVED_REPORT = re.compile(
    rf"^조사 결과를 ({re.escape(TASK_REL)}/[\w.\-]+/(?:research|refute)\.md)"
    r"의 `([^`\n]+)` 칸에 저장했습니다\.$")


# report가 하네스가 만든 SAVED_LINE 문장 한 줄이고 그 칸이 조사 문서에 실제로 있을 때만 True이다.
def saved_report(report: str, cwd: str | Path | None = None, refute: bool = False) -> bool:
    # 보고 문장 형식을 확인하고 조사 문서를 읽는다.
    m = SAVED_REPORT.match((report or "").strip())
    if not m:
        return False
    try:
        text = (project_root(cwd) / m.group(1)).read_text(encoding="utf-8")
    except OSError:
        return False

    # 결과 절 본문에 자리표시자가 아닌 결과 블록이 있는지 확인한다. 절은 제목 문자열로 찾고 `#` 개수는 보지 않는다.
    slot = m.group(2).strip()
    if slot != "조사 결과" and not slot.endswith("회차 반증 결과"):
        return False
    found = re.search(rf"^(#{{1,6}}) {re.escape(slot)}[ \t]*$", text, re.M)
    rest = text[found.end():] if found else ""
    nxt = re.search(rf"^#{{1,{len(found[1])}}} ", rest, re.M) if found else None
    inner = rest[:nxt.start()] if nxt else rest
    if not (re.search(r"(?m)^### (?![^\n]*<)\S", inner) if slot == "조사 결과" else inner.strip()):
        return False

    # 반증 보고는 마지막 회차 칸이어야 한다.
    if refute:
        rounds = [int(n) for n in re.findall(r"^#{1,6} (\d+)회차 반증 결과", text, re.M)]
        return bool(rounds) and slot == f"{max(rounds)}회차 반증 결과"
    return True

SKILLS = SKILL_DIR
TEMPLATES = TEMPLATE_DIR
TEMPLATE_NAMES = {"state": "log-status", "input": "log-spec", "research": "log-research", "refute": "log-refute",
                  "nestlab-log-incident": "log-incident"}
# 조사 결과의 대안과 반증 대상 주장
OPTION = re.compile(r"^#### (안 \d+\. .+?)[ \t]*$", re.M)
OPTION_CLAIM = re.compile(r"^[-*] 주장 \d+[:：][ \t]*\[조사 (\d+)\. (안 \d+\. .+?)\][ \t]+\S.*\(출처: \S.+?\)[ \t]*$", re.M)

# 응답 템플릿 이름이다. 응답 생성기의 `--print-template` 인자와 같다.
RESPONSE_TEMPLATES = ("question-task", "common-stop", "implement-complete", "plan-request",
                      "plan-design", "plan-report", "plan-confirmed",
                      "plan-implement", "common-measure", "implement-progress")
# 응답 생성기로 생성할 수 있는 템플릿 이름이다. 질문 템플릿은 질문 도구 입력이다.
RESPONSE_FORMS = tuple(name for name in RESPONSE_TEMPLATES if not name.startswith("question-"))
FENCE_LINE = re.compile(r"^\s*(`{3,}|~{3,})")


# plan-report 템플릿 원문을 (비교표 앞, 안 블록, 에이전트 의견 절)로 나눈다.
def review_parts(template: str) -> tuple[str, str, str]:
    head, middle = template.split("### 비교표")
    comparison, opinion = middle.split("### 에이전트 의견")
    return head, "#### 안 " + comparison.split("#### 안 ", 1)[1], "### 에이전트 의견" + opinion


# plan-report 생성기 표준 입력의 자리표시자 순서를 (직접 제안, 조사 항목)으로 반환한다. 조사 항목의 안 블록은 후보마다 반복한다.
def review_input(template: str) -> tuple[list, list]:
    head, option, opinion = (re.findall(r"<[^<>\n]+>", part) for part in review_parts(template))
    return head + opinion, [*head, "<비교표>", [option], *opinion]


# 코드 블록 밖 제목 문자열 목록이다. `#` 개수는 보지 않는다.
def titles(text: str) -> list[str]:
    # 코드 블록 밖의 제목 줄만 추출한다.
    out, fence = [], ""
    for line in (text or "").splitlines():
        f = FENCE_LINE.match(line)
        if f:
            mark = f.group(1)
            if not fence:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence):
                fence = ""
            continue
        m = HEADING.match(line)
        if m and not fence:
            out.append(m.group(2).strip())
    return out


# 사용자 안내 절 제목의 표시이다.
GUIDE_MARK = "안내:"


# 코드 블록 밖 제목에 `안내:`가 있는 절의 (시작, 끝) 문자 위치 목록을 반환한다. 절은 다음 같은 수준 이상의 제목 전까지이다.
def guide_spans(text: str) -> list[tuple[int, int]]:
    spans, fence, level, start, pos = [], "", 0, None, 0
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        f = FENCE_LINE.match(bare)
        if f and not fence:
            fence = f.group(1)
        elif f and f.group(1)[0] == fence[0] and len(f.group(1)) >= len(fence):
            fence = ""
        m = None if fence or f else HEADING.match(bare)
        if m and start is not None and len(m.group(1)) <= level:
            spans.append((start, pos))
            start = None
        if m and start is None and GUIDE_MARK in m.group(2):
            level, start = len(m.group(1)), pos
        pos += len(line)
    return spans + ([(start, pos)] if start is not None else [])


# 사용자 안내 절을 제거한 text를 반환한다.
def without_guide(text: str) -> str:
    out, cursor = [], 0
    for start, end in guide_spans(text):
        out.append(text[cursor:start])
        cursor = end
    return "".join(out + [text[cursor:]])


# 템플릿의 제목 깊이, 부모, 순서와 반복 허용 범위를 검사해 첫 오류를 반환한다.
def structure_reason(text: str, skill: str, label: str = "작업 문서") -> str | None:
    from sub_document import Document
    try:
        actual = Document(text)
        template = Document(template_text(skill))
    except ValueError:
        return f"{label}: {template_name(skill)} 템플릿을 따르십시오."
    # 기존 절 파서가 읽지 않는 대체 제목 표기는 허용하지 않는다.
    for index, line in enumerate(actual.lines):
        indented = re.match(r"^ {1,3}#{1,6}[ \t]", line)
        underline = re.fullmatch(r" {0,3}(?:=+|-+)\s*", line)
        previous = actual.lines[index - 1].strip() if index else ""
        if indented or underline and previous and not previous.startswith(("#", "-", "|")):
            return f"{label} {index + 1}행: {template_name(skill)} 템플릿을 따르십시오."
    rules, parents = [], []
    for _, depth, title in template.headings:
        while parents and rules[parents[-1]][0] >= depth:
            parents.pop()
        parts = re.split(r"(<[^<>]+>)", title)
        pattern = "".join((r"(?:\d+|" + re.escape(part) + ")" if part in ("<번호>", "<n>") else r".+")
                          if part.startswith("<") else re.escape(part) for part in parts)
        rules.append((depth, re.compile(pattern), parents[-1] if parents else None, "<" in title))
        parents.append(len(rules) - 1)
    stack, seen, last = [], set(), {}
    for line, depth, title in actual.headings:
        while stack and stack[-1][0] >= depth:
            stack.pop()
        parent = stack[-1][1] if stack else None
        context = stack[-1][2] if stack else -1
        matches = [i for i, (level, pattern, owner, _) in enumerate(rules)
                   if level == depth and owner == parent and pattern.fullmatch(title)]
        if not matches:
            return f"{label} {line + 1}행: {template_name(skill)} 템플릿을 따르십시오."
        index = next((i for i in matches if not rules[i][3]), matches[-1])
        if index < last.get(context, -1) or ((context, index) in seen and not rules[index][3]):
            return f"{label} {line + 1}행: {template_name(skill)} 템플릿을 따르십시오."
        seen.add((context, index))
        last[context] = index
        stack.append((depth, index, line))
    return None


# 출처 값이다. URL이나 `.` 또는 `/`가 든 파일 경로의 `파일:행`이며, 슬래시와 점이 없는 검색 패턴과 백슬래시 이스케이프는 출처가 아니다.
SOURCE_REF = re.compile(r"https?://[^\s<>`]+|(?<![\w./\\-])(?=[\w./-]*[./])[\w./-]+:\d+(?:-\d+)?(?!\w)")


# 한계와 위험의 각 항목은 없음 또는 출처가 있는 설계 제약과 외부 이슈여야 하고, 원인 분석 항목은 출처가 있어야 한다.
# `근거 출처` 표기와 한계, 위험 값의 진행 상태(미확인, 미검증 등)는 거부한다. 사후 실측 줄은 계획이므로 제외한다.
# label은 사유의 대상 이름(작업 문서, 응답)이다.
def constraint_reason(text: str, template: str | None = None, label: str = "작업 문서") -> str | None:
    from sub_document import Document
    form = template_name(template) if template else "해당"
    try:
        document = Document(text)
    except ValueError:
        return f"{label}: {form} 템플릿을 따르십시오."
    lines = document.lines
    reason = lambda index: f"{label} {index + 1}행: {form} 템플릿을 따르십시오."

    # 출처 표기는 `출처`로 통일한다.
    fence = ""
    for index, line in enumerate(lines):
        mark = FENCE_LINE.match(line)
        if mark:
            fence = "" if fence and mark[1][0] == fence[0] else (fence or mark[1])
        elif not fence and "근거 출처:" in line:
            return reason(index)

    # 원인 분석 절의 최상위 항목은 하위 `출처:` 줄에 값이 있어야 한다.
    for index, depth, title in document.headings:
        if title != "원인 분석":
            continue
        end = next((i for i, level, _ in document.headings if i > index and level <= depth), len(lines))
        starts = [i for i in range(index + 1, end) if lines[i].startswith("- ")]
        for number, start in enumerate(starts):
            item = lines[start:(starts[number + 1] if number + 1 < len(starts) else end)]
            if lines[start].strip() in ("- 없음", "- 원인: 없음") or re.search(r"<[^<>\n]+>", lines[start]):
                continue
            source = next((m[1].strip() for l in item[1:] if (m := re.match(r"^\s+- 출처:[ \t]*(.*)$", l))), "")
            if not source or re.fullmatch(r"<[^<>]*>", source):
                return reason(start)
    placeholders = placeholders_of(template)
    selected = set()
    for index, depth, title in document.headings:
        if "한계" in title or "위험" in title:
            end = next((i for i, level, _ in document.headings if i > index and level <= depth), len(lines))
            selected.update(range(index + 1, end))
    for index, line in enumerate(lines):
        match = re.match(r"^( *)(?:- )?(?:한계|위험|잠재 위험|설계 한계|확인 범위와 한계|잠재적 위험|잠재 위험과 한계|한계와 위험):[ \t]*(.*)$", line)
        if match:
            selected.add(index)
            for following in range(index + 1, len(lines)):
                if lines[following].strip() and len(lines[following]) - len(lines[following].lstrip()) <= len(match[1]):
                    break
                selected.add(following)
    for index in sorted(selected):
        line = lines[index]
        match = re.match(r"^( *)(?:- )?(\S.*)$", line)
        # 한계와 위험 절 뒤에 이어진 문단(링크, 안내 문장)은 항목이 아니므로 목록 줄과 칸 이름 줄만 판정한다.
        if not match or not re.match(r"^\s*(?:- |(?:한계|위험|잠재 위험|설계 한계|확인 범위와 한계|잠재적 위험|잠재 위험과 한계|한계와 위험):)", line):
            continue
        value = re.sub(r"^(?:한계|위험|잠재 위험|설계 한계|확인 범위와 한계|잠재적 위험|잠재 위험과 한계|한계와 위험):\s*", "", match[2]).strip()
        if not value or value.split(" (출처")[0].strip() == "없음" or line.strip() in placeholders:
            continue
        if re.match(r"출처:|위험 확인 방법:|확인 방법:|해소 판단 조건:|사후 (?:모델 호출 )?실측:", value):
            continue
        block = [value]
        for following in lines[index + 1:]:
            if following.strip() and len(following) - len(following.lstrip()) <= len(match[1]):
                break
            block.append(following)
        if re.search(PROGRESS, value):
            return reason(index)
        source = re.search(r"출처:\s*(.+)", "\n".join(block))
        if not source or not SOURCE_REF.search(source[1]):
            return reason(index)
    return None


# 결과 저장 hook만 쓰는 결과 절(`조사 결과`, `회차 결과`)의 저장된 `###` 블록 줄을 빈 줄로 바꾼 본문이다.
# 작성자가 고칠 수 없는 줄을 작성자 쓰기와 배정 게이트의 검사에서 제외한다. 결과 블록은 저장 시점에 검사한다.
# 템플릿 자리표시자 블록과 코드 블록 안의 제목 줄은 블록 경계로 보지 않는다. 줄 번호는 유지한다.
def mask_results(text: str) -> str:
    out, section, locked, fence = [], "", False, ""
    for line in (text or "").split("\n"):
        mark = FENCE_LINE.match(line)
        if mark:
            fence = "" if fence and mark[1][0] == fence[0] else (fence or mark[1])
        elif not fence and re.match(r"## (?!#)", line):
            section, locked = line[3:].strip(), False
        elif not fence and line.startswith("### "):
            locked = section in ("조사 결과", "회차 결과") and "<" not in line
        out.append("" if locked else line)
    return "\n".join(out)


# 한계와 위험 값에 쓰지 않는 진행 상태 표현이다.
PROGRESS = r"미확정|미검증|미확인|미완료|미측정|검증 대기|확인 필요|추후 확인"


# 템플릿의 자리표시자 줄 집합이다. 템플릿 이름이 없으면 빈 집합이다.
def placeholders_of(template: str | None) -> set[str]:
    return {line.strip() for line in template_text(template).splitlines() if "<" in line} if template else set()


# 독립 템플릿의 제목 중 자리표시가 없는 제목을 반환한다.
def template_titles(skill: str) -> list[str]:
    return [t for t in titles(template_text(skill)) if "<" not in t]


# 문서 종류, 스킬 이름이나 템플릿 이름이 가리키는 템플릿 파일 이름(확장자 제외)을 반환한다.
def template_name(skill: str) -> str:
    name = TEMPLATE_NAMES.get(skill, skill)
    return f"log-{name}" if f"log-{name}" in TEMPLATE_NAMES.values() else name


# 독립 원본의 파일 전체 내용을 반환한다. 알 수 없는 템플릿은 오류로 보고한다.
# 작업 문서 종류 이름(status, spec, research, refute, incident)은 `log-` 템플릿으로 연결한다.
def template_text(skill: str) -> str:
    name = template_name(skill)
    if name not in (*TEMPLATE_NAMES.values(), *RESPONSE_TEMPLATES):
        raise ValueError(f"알 수 없는 템플릿: {skill}")
    return (TEMPLATES / f"{name}.md").read_text(encoding="utf-8").rstrip("\n")


# 독립 템플릿의 지정 절 본문을 반환한다.
def template_section(skill: str, title: str) -> str:
    return section(template_text(skill), title)


# 템플릿 필수 제목 중 new에 없는 것이다.
def missing_titles(new: str, skill: str) -> list[str]:
    have = set(titles(new))
    return [t for t in template_titles(skill) if t not in have]


# title로 시작하는 제목 절의 본문을 같은 수준 이상의 다음 제목 전까지 반환한다. 코드 블록 안의 줄은 제목이 아니다. 없으면 빈 문자열이다.
def section(text: str, title: str) -> str:
    # 제목 줄부터 같은 수준 이상의 다음 제목 전까지 줄을 추출한다.
    out: list[str] = []
    level = None
    fence = ""
    for line in text.splitlines():
        # 코드 블록 안의 줄은 제목으로 보지 않는다.
        f = FENCE_LINE.match(line)
        if f and not fence:
            fence = f.group(1)
        elif f and f.group(1)[0] == fence[0] and len(f.group(1)) >= len(fence):
            fence = ""
        m = None if fence or f else HEADING.match(line)
        if m and level is not None and len(m.group(1)) <= level:
            break
        if m and level is None and m.group(2).startswith(title):
            level = len(m.group(1))
            continue
        if level is not None:
            out.append(line)
    return "\n".join(out)


CODE_OR_OPEN = re.compile(r"(`+).+?(?<!`)\1(?!`)|<!--")


# 코드 블록과 인라인 코드 밖의 HTML 주석을 지운 본문이다. 주석만 있던 줄은 지우고, 닫히지 않은 주석이 있으면 원문을 반환한다.
def strip_comments(text: str) -> str:
    out: list[str] = []
    fence = ""
    comment = False
    dropped = False
    for raw in text.splitlines(keepends=True):
        body = raw.rstrip("\r\n")
        eol = raw[len(body):]

        # 코드 블록 안의 줄은 그대로 둔다.
        if fence:
            out.append(raw)
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", body):
                fence = ""
            dropped = False
            continue

        # 인라인 코드를 건너뛰며 주석 구간을 뺀 줄을 만든다.
        line, i, had = "", 0, comment
        while i < len(body):
            if comment:
                end = body.find("-->", i)
                if end < 0:
                    break
                i, comment = end + 3, False
                continue
            m = CODE_OR_OPEN.search(body, i)
            if not m:
                line += body[i:]
                break
            if m.group(0) == "<!--":
                line += body[i:m.start()]
                comment, had = True, True
            else:
                line += body[i:m.end()]
            i = m.end()

        # 주석만 있던 줄은 지우고, 그 때문에 빈 줄이 겹치면 하나만 남긴다.
        if had:
            line = line.rstrip()
            if not line:
                dropped = True
                continue
        elif not line.strip() and dropped and (not out or not out[-1].strip()):
            continue
        dropped = False
        opening = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if opening:
            fence = opening.group(1)
        out.append(line + eol if had else raw)
    return text if comment else "".join(out)


# 템플릿 자리표시자와 Markdown 제목 줄이다.
TEMPLATE_PLACEHOLDER = re.compile(r"<[^<>\n]+>")
HEADING_LINE = re.compile(r"#{1,6}\s")


# 제목 줄로 나눈 절 중 주석 밖에 자리표시자가 남지 않은 절에서만 HTML 주석을 지운 본문이다.
# 아직 채우지 않은 절의 작성 안내 주석은 남긴다. 코드 블록 안의 제목 줄은 절을 나누지 않는다.
def strip_filled_comments(text: str) -> str:
    parts, start, offset, fence = [], 0, 0, ""
    for line in text.splitlines(keepends=True):
        opening = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if fence:
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", line.rstrip("\r\n")):
                fence = ""
        elif opening:
            fence = opening[1]
        elif HEADING_LINE.match(line) and offset:
            parts.append(text[start:offset])
            start = offset
        offset += len(line)
    parts.append(text[start:])
    return "".join(part if TEMPLATE_PLACEHOLDER.search(strip_comments(part)) else strip_comments(part) for part in parts)


# 작업 폴더 아래 작업 문서나 사건 폴더 아래 사건 문서면 자리표시자를 모두 채운 절의 HTML 주석을 지워 파일에 다시 쓴다.
# 문서가 아니거나 읽지 못하면 건너뛴다.
def strip_task_comments(path: Path) -> None:
    task_doc_path = path.parent.parent.name == "task" and path.parent.parent.parent.name == Path(TASK_REL).parts[0]
    incident_doc_path = path.parent.name == "incident" and path.parent.parent.name == Path(TASK_REL).parts[0]
    if path.suffix != ".md" or not (task_doc_path or incident_doc_path):
        return
    try:
        old = path.read_bytes().decode("utf-8")
        new = strip_filled_comments(old)
        if new != old:
            path.write_bytes(new.encode("utf-8"))
    except (OSError, UnicodeDecodeError):
        pass


# 경과 문서 요구사항 목록 항목의 첫 줄, 목표 줄과 hook이 쓰는 결과 줄이다.
REQUIREMENT_HEAD = re.compile(r"^- 요구사항 (\d+)\. (.+?)\s*$")
GOAL_LINE = re.compile(r"(?m)^\s+목표:\s*(.+?)\s*$")
RESULT_LINE = re.compile(r"(?m)^\s+결과:\s*(확정|폐기) \(사용자 확인 시각: \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\)\s*$")


# 경과 문서 요구사항 목록 절의 (항목 첫 줄, 항목 본문) 목록이다. 템플릿 자리표시 항목은 뺀다.
def requirement_blocks(text: str) -> list[tuple[str, str]]:
    body = strip_comments(section(text, "요구사항 목록"))
    out = []
    for item in re.split(r"(?m)^(?=- )", body):
        first = item.splitlines()[0] if item.strip() else ""
        if first.startswith("- ") and not re.search(r"<[^<>\n]+>", first):
            out.append((first, item))
    return out


# 경과 문서 요구사항 목록의 번호별 (이름, 목표, 결과)이다. 결과가 없으면 빈 문자열이다.
def requirement_items(text: str) -> dict[int, tuple[str, str, str]]:
    out = {}
    for first, item in requirement_blocks(text):
        if m := REQUIREMENT_HEAD.match(first):
            goal, result = GOAL_LINE.search(item), RESULT_LINE.search(item)
            out[int(m[1])] = (m[2], goal[1] if goal else "", result[1] if result else "")
    return out


# 경과 문서 요구사항 목록의 (항목 첫 줄, 결과 줄 유무) 목록이다.
def review_entries(text: str) -> list[tuple[str, bool]]:
    return [(first, bool(RESULT_LINE.search(item))) for first, item in requirement_blocks(text)]


# 경과 문서 요구사항 목록에서 결과가 없는 항목 이름 목록이다.
def review_pending(text: str) -> list[str]:
    return [m[1] if (m := re.match(r"- (요구사항 \d+\.[^:\n]*)", line)) else line[2:42] for line, done in review_entries(text) if not done]


# 경과 문서 요구사항 목록에서 결과가 있는 요구사항 번호 집합이다.
def review_done_numbers(text: str) -> set[str]:
    return {m[1] for line, done in review_entries(text) if done and (m := re.match(r"- 요구사항 (\d+)\.", line))}


# 경과 문서 구현 승인 범위의 연결 대상에 적힌 구현안 번호 집합이다. 번호가 없으면 None이다.
def approval_targets(text: str) -> set[str] | None:
    link = re.search(r"(?m)^\s*-\s*연결 대상:\s*(.+)$", section(text, "구현 승인 범위"))
    numbers = {n for group in re.findall(r"구현안\s*((?:\d+\s*[,~와과및-]?\s*)+)", link[1]) for n in re.findall(r"\d+", group)} if link else set()
    return numbers or None


# 경과 문서 동적 테스트 절에서 상태가 `완료`가 아닌 항목 이름 목록을 반환한다. times는 포함할 시점(사전, 사후)이며 `사후`가 아닌 시점은 사전으로 본다.
# targets가 있으면 `- 구현안:` 칸의 번호가 targets와 겹치지 않는 항목은 승인 대상과 무관하므로 뺀다.
def measure_pending(text: str, times: tuple[str, ...] = ("사전",), targets: set[str] | None = None) -> list[str]:
    # 항목은 0칸 들여쓴 `- ` 줄이고, 본문은 다음 항목 줄 전까지이다.
    body = section(text, "동적 테스트")
    starts = list(re.finditer(r"(?m)^- (.+)$", body))
    out = []
    for i, m in enumerate(starts):
        if m[1].strip() == "없음" or re.fullmatch(r"<[^<>]*>", m[1].strip()):  # 없음과 템플릿 자리표시 항목은 테스트 항목이 아니다.
            continue
        item = body[m.end():(starts[i + 1].start() if i + 1 < len(starts) else len(body))]
        when = re.search(r"^\s*- 시점:\s*(.+?)\s*$", item, re.M)
        state = re.search(r"^\s*- 상태:\s*(.+?)\s*$", item, re.M)
        linked = re.search(r"^\s*- 구현안:\s*(.+?)\s*$", item, re.M)
        if targets and linked and re.findall(r"\d+", linked[1]) and not targets & set(re.findall(r"\d+", linked[1])):
            continue
        kind = "사후" if when and when[1] == "사후" else "사전"
        if kind in times and not (state and state[1] == "완료"):
            out.append(m[1].strip())
    return out
