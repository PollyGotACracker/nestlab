"""Stop: 수정한 Markdown 문서 전체를 읽고 지침과 스킬의 규칙을 대조하도록 한다."""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS)]

from sub_path import in_temp
from sub_paths import LOG_DIR, TOOLS_DIR
from sub_runner import setup_runner
from sub_session import transcript_of, agent_transcript, previous_stop_reason, read_session, turn
from sub_record import call_paths
from sub_write import SHELLS

sys.path.insert(0, str(TOOLS_DIR))
from document_validator.sub_links import broken_links
from document_validator.sub_sentence import check_sentence

# Markdown 파일 탐색에서 뺄 폴더
SKIP_DIRS = {".git", "node_modules", LOG_DIR.name}

REASON = "수정한 문서 전체를 읽고 원본, 적용된 지침과 스킬의 규칙을 하나씩 대조하여 충돌을 수정하십시오."


# 셸 호출의 커맨드 입력 키. Claude는 command, Codex는 cmd이다.
COMMAND_KEYS = ("command", "cmd")
# 문서 전체를 출력하는 읽기 커맨드 시작
FULL_READ = re.compile(r"^(?:cat|type|Get-Content|gc)\b", re.I)
# 출력 필터와 리다이렉션이 있으면 전체 문서 표시 여부를 알 수 없다.
PARTIAL = re.compile(r"[|>]|-(?:TotalCount|Head|Tail|First|Last)\b", re.I)
# Codex exec 내부 호출별 커맨드와 작업 폴더 문자열
CODEX_EXEC = re.compile(r"tools\.exec_command\(\s*\{(.*?)\}\s*\)", re.S)
EXEC_FIELD = re.compile(r"""(?:^|,)\s*["']?(cmd|workdir)["']?\s*:\s*(["'`])((?:\\.|(?!\2).)*)\2""", re.S)


# 셸 호출별 커맨드와 실제 작업 폴더를 반환한다.
def shell_commands(name: str, args: dict, cwd: Path) -> list[tuple[str, Path]]:
    if name == "exec":
        commands = []
        for call in CODEX_EXEC.findall(str(args.get("input") or "")):
            fields = {key: re.sub(r"""\\([\\"'`])""", r"\1", value)
                      for key, _, value in EXEC_FIELD.findall(call)}
            if "cmd" in fields and ("workdir" in fields or not re.search(r"\bworkdir\b", call)):
                commands.extend(shell_commands("exec_command", fields, cwd))
        return commands
    if name not in SHELLS and name != "exec_command":
        return []
    value = next((args[k] for k in COMMAND_KEYS if k in args), "")
    command = " ".join(value) if isinstance(value, list) else str(value or "")
    return [(command, cwd / (args.get("workdir") or "."))]


# 호출이 문서 전체를 읽은 파일 경로 목록을 반환한다. Read는 offset, limit, pages가 없을 때만 전체 읽기이다.
def fully_read(name: str, args: dict, cwd: Path) -> list[Path]:
    if name == "Read":
        whole = not args.get("offset") and not args.get("limit") and not args.get("pages")
        return [cwd / args["file_path"]] if whole and args.get("file_path") else []

    # `;`, `&&`, `||`, 줄바꿈으로 나눈 각 커맨드에서 범위 제한 없는 읽기의 경로 인자를 모은다.
    out = []
    for command, directory in shell_commands(name, args, cwd):
        for part in re.split(r"&&|\|\||[;\n]", command):
            part = part.strip()
            if not FULL_READ.match(part) or PARTIAL.search(part):
                continue
            try:
                lexer = shlex.shlex(part, posix=False)
                lexer.whitespace_split = True
                lexer.commenters = ""
                if re.match(r"^(?:Get-Content|gc)\b", part, re.I):
                    lexer.whitespace += ","
                tokens = list(lexer)[1:]
            except ValueError:
                continue
            out += [directory / token.strip("\"'") for token in tokens if not token.startswith("-")]
    return out


# 검사 대상 폴더의 Markdown 문서인지 판정한다.
def included(path: Path) -> bool:
    return path.suffix.lower() == ".md" and not SKIP_DIRS.intersection(map(os.path.normcase, path.parts))


# 저장소의 Markdown 파일 경로 목록을 반환한다.
def md_files(root: Path) -> list[Path]:
    files = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [name for name in dirs if os.path.normcase(name) not in SKIP_DIRS]
        for name in names:
            if name.lower().endswith(".md"):
                path = Path(folder) / name
                if included(path.resolve()) and path.is_file():
                    files.append(path)
    return files


# 이번 턴에 수정한 문서와 마지막 수정 뒤 전체 읽기가 남은 문서를 반환한다. 작업 폴더 밖의 임시 문서는 제외한다.
def edited_docs(cwd: Path, session: list[dict]) -> tuple[list[Path], list[Path]]:
    root = cwd.resolve()
    current = turn(session)[2]
    outcomes = {i: ok for e in current for i, ok in e.get("outcomes", {}).items()}
    found, unread = set(), set()

    # 현재 턴에서 성공한 쓰기와 전체 읽기를 호출 순서대로 대조한다.
    for entry in current:
        for (name, args), ident in zip(entry["calls"], entry.get("ids") or []):
            if not outcomes.get(ident):
                continue
            args = args if isinstance(args, dict) else {}
            for target in call_paths(name, args):
                p = (cwd / target).resolve()
                if included(p) and p.is_file() and (p.is_relative_to(root) or not in_temp(str(p))):
                    found.add(p)
                    unread.add(p)
            for p in fully_read(name, args, cwd):
                unread.discard(p.resolve())
    return sorted(found), sorted(unread)


# 마지막 수정 뒤 읽지 않은 문서, 문장 오류나 끊긴 링크가 있으면 True를 반환한다.
# 이미 안내한 턴에서는 읽지 않은 문서와 문장 오류만 다시 확인한다.
def needs_review(paths: list[Path], files: list[Path], unread: list[Path], reminded: bool = False) -> bool:
    if unread:
        return True
    has_error = any(level == "오류" for p in paths
                    for _, level, _ in check_sentence(p.read_text(encoding="utf-8-sig", errors="replace")))
    if has_error or reminded:
        return has_error

    # 수정한 문서의 링크와 해당 문서를 가리키는 링크를 검사한다.
    edited = set(paths)
    return (any(map(broken_links, paths))
            or any(broken_links(f, edited) for f in files if f.resolve() not in edited))


# Stop 입력을 읽고 수정한 문서가 있으면 block을 출력한다. 검사 오류는 통과시킨다.
def main() -> int:
    runner = setup_runner()
    try:
        data = json.load(sys.stdin)
        cwd = Path(data.get("cwd") or ".")
        session = read_session(agent_transcript(data) or transcript_of(data, runner))
        paths, unread = edited_docs(cwd, session)
        if not paths:
            return 0
        review = needs_review(paths, md_files(cwd), unread, REASON in previous_stop_reason(session))
    except Exception:
        return 0
    if review:
        json.dump({"decision": "block", "reason": f"{REASON}\n직전 응답을 반복하지 말고 누락된 내용만 보완하십시오."},
                  sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
