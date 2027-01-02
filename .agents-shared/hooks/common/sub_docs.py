"""hook이 쓰는 작업 로그 경로와 문서 절을 읽는다.
작업 로그는 작업 폴더의 status, implement, research, refute 파일이며 템플릿은 작업 로그 템플릿 폴더에서 읽는다.

입력: 작업 ID, 작업 로그 본문, 저장소 경로
반환:
- record_leak는 사건 로그 경로나 세션 기록 정보가 든 첫 줄 또는 None
- project_root, doc, task_doc, sibling은 Path
- doc_kind는 문서 종류(state, input, research, refute) 또는 None
- task_id는 작업 ID 또는 None
- loop_count는 반증 회차 수
- titles와 missing_titles는 제목 목록
- section은 절 본문 문자열
- saved_report는 bool
- 차단 사유 문자열은 없음"""
from __future__ import annotations

import re
import subprocess
from functools import lru_cache
from pathlib import Path

from sub_paths import TASK_REL, TEMPLATE_DIR

# 문서 종류별 작업 폴더 안 파일 이름이다.
FILE = {"state": "status", "input": "implement", "research": "research", "refute": "refute"}
TASK_ID = re.compile(
    rf"^input: {re.escape(TASK_REL)}/([\w.\-]+)/(?:status|implement|research|refute)\.md\s*$", re.M)
DOC_PATH = re.compile(rf"^{re.escape(TASK_REL)}/[\w.\-]+/(status|implement|research|refute)\.md$")
LOOP_ROW = re.compile(r"^\| *(\d+) *\|", re.M)
HEADING = re.compile(r"^(#{1,6}) (.*)$")
TOKEN = re.compile(r"\"(?:\\.|[^\"\\])*\"|'[^']*'|[^\s;&|<>()=\"']+")
# 세션 기록 경로, 기록 파일, 세션, thread, 서브에이전트 id, 사건 ID, 사건 로그 파일 경로 형식이다.
SESSION = re.compile(
    r"\.claude[\\/]+projects|\.codex[\\/]+sessions|\.jsonl\b|\brollout-\d|\bagent-[0-9a-f]{8,}\b"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"  # 세션 및 thread UUID
    r"|\b\d{8}(?:-\d{4})?-(?:[0-9a-f]{8}|unknown)\b"  # 사건 ID: 날짜, 선택 시분, 세션 접두어
    r"|(?<!\w)\.agent-logs[\\/]+incident[\\/]+[\w.\-]+\.md\b", re.I)  # 사건 로그 파일 경로


# text에서 사건 로그 파일 경로나 세션 기록 정보가 든 첫 줄이다. 없으면 None이다.
def record_leak(text: str) -> str | None:
    return next((line.strip()[:120] for line in (text or "").splitlines() if SESSION.search(line)), None)


# base의 git 최상위 폴더이다. 저장소가 아니면 예외를 내므로 찾은 결과만 보관하고, 같은 프로세스의 git 실행을 폴더마다 한 번으로 줄인다.
@lru_cache(maxsize=None)
def git_root(base: Path) -> Path:
    result = subprocess.run(["git", "-C", str(base), "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True, encoding="utf-8", timeout=5, check=True)
    return Path(result.stdout.strip() or base).resolve()


# 도구 원본과 별개로 입력 cwd의 Git 루트 또는 cwd를 사용한다.
def project_root(cwd: str | Path | None = None) -> Path:
    # 입력 경로 또는 현재 폴더를 기준 폴더로 삼는다.
    base = Path(cwd or Path.cwd()).resolve()

    # git 최상위 폴더를 찾고, 없으면 기준 폴더를 반환한다.
    try:
        return git_root(base)
    except (OSError, subprocess.SubprocessError):
        return base


# 저장소 루트, 작업 ID, 문서 종류(state, input, research, refute)로 작업 로그 경로를 반환한다.
def task_doc(root: Path, task: str, kind: str) -> Path:
    return root / TASK_REL / task / f"{FILE[kind]}.md"


# 작업 ID와 문서 종류로 작업 로그 경로를 반환한다.
def doc(task: str, kind: str, cwd: str | Path | None = None) -> Path:
    return task_doc(project_root(cwd), task, kind)


# 같은 작업의 다른 종류 문서 경로이다.
def sibling(path: Path, kind: str) -> Path:
    return path.with_name(f"{FILE[kind]}.md")


# 저장소 기준 상대 경로가 작업 로그면 종류(state, input, research, refute)이다. 아니면 None이다.
def doc_kind(rel: str) -> str | None:
    m = DOC_PATH.match(rel)
    return next(k for k, v in FILE.items() if v == m.group(1)) if m else None


# 반증 문서 본문에서 `조사 및 반증 루프` 절 안의 회차 행 수이다.
def loop_count(text: str) -> int:
    return len(LOOP_ROW.findall(section(text, "조사 및 반증 루프")))


# 문장에 적힌 작업 로그 경로에서 작업 ID를 반환한다. 없으면 None이다.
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

TEMPLATES = TEMPLATE_DIR
TEMPLATE_NAMES = {"state": "log-status", "input": "log-implement", "research": "log-research", "refute": "log-refute",
                  "nestlab-log-incident": "log-incident"}
# 조사 결과의 대안과 반증 대상 주장
OPTION = re.compile(r"^#### (안 \d+\. .+?)[ \t]*$", re.M)
OPTION_CLAIM = re.compile(r"^[-*] 주장 \d+[:：][ \t]*\[조사 (\d+)\. (안 \d+\. .+?)\][ \t]+\S.*\(출처: \S.+?\)[ \t]*$", re.M)

# 작업 로그 외의 응답 및 질문 템플릿
RESPONSE_TEMPLATES = tuple(sorted(p.stem for p in TEMPLATES.glob("*.md")
                                  if not p.stem.startswith("log-") and not p.is_symlink()))
FENCE_LINE = re.compile(r"^\s*(`{3,}|~{3,})")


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


# 작업 로그에는 문서별 작성 도움말을, 응답에는 해당 템플릿을 안내한다.
def template_guide(name: str) -> str:
    if name in TEMPLATE_NAMES.values():
        return f"`nestlab task docs {name.removeprefix('log-')} --help`를 확인하십시오."
    return f"{name} 템플릿을 따르십시오."


# 템플릿의 제목 깊이, 부모, 순서와 반복 허용 범위를 검사해 첫 오류를 반환한다.
def structure_reason(text: str, skill: str, label: str = "작업 로그") -> str | None:
    from sub_document import Document
    guide = template_guide(template_name(skill))
    try:
        actual = Document(text)
        template = Document(template_text(skill))
    except ValueError:
        return f"{label}: 형식 오류. {guide}"
    # 기존 절 파서가 읽지 않는 대체 제목 표기는 허용하지 않는다.
    for index, line in enumerate(actual.lines):
        indented = re.match(r"^ {1,3}#{1,6}[ \t]", line)
        underline = re.fullmatch(r" {0,3}(?:=+|-+)\s*", line)
        previous = actual.lines[index - 1].strip() if index else ""
        if indented or underline and previous and not previous.startswith(("#", "-", "|")):
            return f"{label} {index + 1}행: 제목 형식 오류. {guide}"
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
            return f"{label} {line + 1}행: 제목 또는 계층 오류. {guide}"
        index = next((i for i in matches if not rules[i][3]), matches[-1])
        if index < last.get(context, -1) or ((context, index) in seen and not rules[index][3]):
            return f"{label} {line + 1}행: 절 중복 또는 순서 오류. {guide}"
        seen.add((context, index))
        last[context] = index
        stack.append((depth, index, line))
    return None


# 출처 값이다. URL이나 `.` 또는 `/`가 든 파일 경로의 `파일:행`이며, 슬래시와 점이 없는 검색 패턴과 백슬래시 이스케이프는 출처가 아니다.
SOURCE_REF = re.compile(r"https?://[^\s<>`]+|(?<![\w./\\-])(?=[\w./-]*[./])[\w./-]+:\d+(?:-\d+)?(?!\w)")


# 한계와 위험의 각 항목은 없음 또는 출처가 있는 설계 제약과 외부 이슈여야 하고, 원인 분석 항목은 출처가 있어야 한다.
# `근거 출처` 표기와 한계, 위험 값의 진행 상태(미확인, 미검증 등)는 거부한다. 사후 실측 줄은 계획이므로 제외한다.
# label은 사유의 대상 이름(작업 로그, 응답)이다.
def constraint_reason(text: str, template: str | None = None, label: str = "작업 로그") -> str | None:
    from sub_document import Document
    guide = template_guide(template_name(template) if template else "해당")
    try:
        document = Document(text)
    except ValueError:
        return f"{label}: 형식 오류. {guide}"
    lines = document.lines
    reason = lambda index, issue: f"{label} {index + 1}행: {issue}. {guide}"

    # 출처 표기는 `출처`로 통일한다.
    fence = ""
    for index, line in enumerate(lines):
        mark = FENCE_LINE.match(line)
        if mark:
            fence = "" if fence and mark[1][0] == fence[0] else (fence or mark[1])
        elif not fence and "근거 출처:" in line:
            return reason(index, "출처 표기 오류")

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
                return reason(start, "원인 분석 출처 누락")
    placeholders = placeholders_of(template)
    selected = set()
    for index, depth, title in document.headings:
        if "한계" in title or "위험" in title:
            end = next((i for i, level, _ in document.headings if i > index and level <= depth), len(lines))
            selected.update(range(index + 1, end))
    # 경과 문서의 검증 결과에는 출처 대신 실제 관측값을 기록한다.
    results = set()
    if template and template_name(template) == "log-status":
        for index, depth, title in document.headings:
            if depth == 2 and title == "검증 결과":
                end = next((i for i, level, _ in document.headings if i > index and level <= depth), len(lines))
                results.update(range(index + 1, end))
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
            return reason(index, "한계 또는 위험에 진행 상태 기재")
        if index in results:
            continue
        source = re.search(r"출처:\s*(.+)", "\n".join(block))
        if not source or not SOURCE_REF.search(source[1]):
            return reason(index, "출처 누락 또는 형식 오류")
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
# 작업 로그 종류 이름(status, implement, research, refute, incident)은 `log-` 템플릿으로 연결한다.
def template_text(skill: str) -> str:
    name = template_name(skill)
    if name not in (*TEMPLATE_NAMES.values(), *RESPONSE_TEMPLATES):
        raise ValueError(f"알 수 없는 템플릿: {skill}")
    return (TEMPLATES / f"{name}.md").read_text(encoding="utf-8").rstrip("\n")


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
