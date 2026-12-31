"""검사 대상 파일을 찾고 경로, 절 참조와 문구를 검사한다."""
from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path

from .sub_config import (
    AGENT_NAME,
    FENCE,
    KIND_AGENT,
    INLINE_CODE,
    KIND_CROSS,
    KIND_NEGATIVE,
    KIND_PATH,
    KIND_RECORD,
    KIND_RULE_ID,
    KIND_SECTION,
    NEGATIVE,
    RECORD_ID,
    RULE_ID,
    RULE_ID_SCOPE,
    SECTION_REF,
    ROOT,
    SOURCE_DIRS,
)
from .sub_paths import as_repo_path, path_exists
from .sub_sections import read_headings, section_targets


# 문장을 담는 AST 필드 이름
STATEMENT_FIELDS = ("body", "handlers", "orelse", "finalbody", "cases")


# Python 소스에서 작업 기록 식별자를 검사할 (행, 주석 또는 docstring 줄) 목록을 반환한다.
# 문자열 리터럴은 docstring만 포함하고, 소스를 해석하지 못하면 해석한 부분까지만 반환한다.
def comment_lines(source: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []

    # 주석은 소스 원문과 같으므로 소스에 식별자가 있을 때만 토큰으로 나눈다. NUL이나 CR이 있는 소스는 해석 오류를 알리도록 항상 나눈다.
    scanned = RECORD_ID.search(source) or "\0" in source or "\r" in source
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline) if scanned else ():
            if tok.type == tokenize.COMMENT:
                found.append((tok.start[0], tok.string))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass

    # docstring이 있는 정의는 문장 위치에만 있으므로 식 노드는 순회하지 않는다.
    try:
        nodes = [ast.parse(source)]
        for node in nodes:
            nodes += [child for field in STATEMENT_FIELDS for child in getattr(node, field, ())]
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    for offset, line in enumerate(first.value.value.splitlines()):
                        found.append((first.lineno + offset, line))
    except SyntaxError:
        pass
    return found


# 파일 하나를 검사해 위반 목록을 반환한다.
def check_file(
    rel: str,
    names: set[str],
    heading_cache: dict[Path, set[str]],
    text: str | None = None,
    root: Path = ROOT,
) -> list[tuple[str, int, str, str]]:
    # 파일 종류별 검사 조건을 정한다. text가 있으면 파일 대신 그 내용을 검사한다.
    path = root / rel
    violations: list[tuple[str, int, str, str]] = []

    # Python 파일은 주석과 docstring의 작업 기록 식별자만 검사한다.
    if rel.endswith(".py"):
        source = path.read_text(encoding="utf-8-sig") if text is None else text
        for lineno, line in sorted(comment_lines(source)):
            for match in RECORD_ID.finditer(line):
                violations.append((rel, lineno, KIND_RECORD, match.group(0)))
        return violations

    in_fence = False
    check_rule_id = rel.startswith(RULE_ID_SCOPE)
    check_agent = path.name == "SKILL.md"
    example_indent = -1  # 문제 표현을 인용한 목록의 들여쓰기이며, 없으면 -1이다.
    # 줄마다 코드 블록 밖에서 경로와 절 참조를 검사한다.
    for lineno, line in enumerate((path.read_text(encoding="utf-8-sig") if text is None else text).splitlines(), 1):
        if FENCE.match(line):
            in_fence = not in_fence
        elif not in_fence:
            # 코드 표기 경로가 실제로 있는지 확인한다.
            for match in INLINE_CODE.finditer(line):
                candidate = as_repo_path(match.group(1), names)
                if candidate and not path_exists(candidate, path.parent, names, root):
                    violations.append((rel, lineno, KIND_PATH, match.group(1)))

            # 절 참조가 가리키는 제목이 있는지 확인한다.
            for match in SECTION_REF.finditer(line):
                targets = section_targets(line, match.start(), path, root)
                if targets is None:
                    violations.append((rel, lineno, KIND_CROSS, match.group(0)))
                    continue
                if not targets:
                    continue
                for title in INLINE_CODE.findall(match.group(0)):
                    title = title.strip()
                    if any(title in read_headings(t, heading_cache, root) for t in targets):
                        continue
                    shown = ", ".join(t.relative_to(root).as_posix() for t in targets)
                    violations.append((rel, lineno, KIND_SECTION, f"{title} -> {shown}"))

        # Rule ID와 부정형 표현은 코드 블록 안에서도 검사한다.
        if check_rule_id:
            for match in RULE_ID.finditer(line):
                violations.append((rel, lineno, KIND_RULE_ID, match.group(0)))

        # 스킬 본문의 에이전트명은 코드 블록 안에서도 위반으로 판정한다.
        if check_agent:
            for match in AGENT_NAME.finditer(line):
                violations.append((rel, lineno, KIND_AGENT, match.group(0)))

        # 문제 표현을 인용한 예시와 그 아래 들여쓴 줄은 부정 표현 검사에서 제외한다.
        indent = len(line) - len(line.lstrip())
        if re.match(r"\s*(?:[-*]\s+)?(?:수정|문제) 대상 예시:", line):
            example_indent = indent
            continue
        if example_indent >= 0:
            if line.strip() and indent > example_indent:
                continue
            example_indent = -1

        # 부정 표현을 위반으로 판정한다.
        for match in NEGATIVE.finditer(line):
            violations.append((rel, lineno, KIND_NEGATIVE, match.group(0)))

    # 위반 목록을 반환한다.
    return violations


# 문서의 이름과 프로젝트 내 위치로 지침 검사 대상 여부를 반환한다.
def instruction_target(rel: str) -> bool:
    path = Path(rel)
    if path.suffix == ".py":
        return rel.startswith(SOURCE_DIRS)
    return path.suffix.lower() == ".md" and (
        path.name in {"AGENTS.md", "AGENTS.global.md", "SKILL.md", "SOUL.md", "CLAUDE.md"}
        or "agents" in path.parts or rel.startswith(("rules/", RULE_ID_SCOPE))
    )
