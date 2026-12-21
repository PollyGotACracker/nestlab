"""Stop: 수정한 Markdown 문서 전체를 읽고 문장과 링크를 검토하도록 한다."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "check_workflow_response"))

from check_workflow_response import stop_output
from sub_paths import LOG_DIR, TOOLS_DIR
from sub_session import transcript_of, agent_transcript, previous_stop_reason, read_session, turn
from sub_record import call_paths
from sub_write import SHELLS

sys.path.insert(0, str(TOOLS_DIR))
from check_sentence import check_sentence

# Markdown 파일 탐색에서 뺄 폴더
SKIP_DIRS = {".git", "node_modules", LOG_DIR.name}
# 문장과 링크 검사 결과의 최대 표시 건수
MAX_ITEMS = 10

# 코드 블록과 인라인 코드
FENCE = re.compile(r"^(```|~~~).*?^\1", re.S | re.M)
INLINE_CODE = re.compile(r"`[^`\n]*`")
# Markdown 링크와 제목 줄
LINK = re.compile(r"\[[^\]\n]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.M)

REASON_HEAD = "수정한 문서 전체를 읽고 예상 독자의 관점에서 내용의 흐름과 일관성을 확인하십시오: "
REASON_DIFF = "\n원본과 대조하십시오(`git diff -- <경로>`): {paths}"
REASON_LINKS = "\n끊긴 링크를 수정하십시오: {items}"
REASON_SENTENCE = "문장 검사:"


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


# 이번 턴에 수정한 문서와 마지막 수정 뒤 전체 읽기가 남은 문서를 반환한다.
def edited_docs(data: dict, runner: str) -> tuple[list[Path], list[Path]]:
    path = agent_transcript(data) or transcript_of(data, runner)
    current = turn(read_session(path))[2]
    cwd = Path(data.get("cwd") or ".")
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
                if included(p) and p.is_file():
                    found.add(p)
                    unread.add(p)
            for p in fully_read(name, args, cwd):
                unread.discard(p.resolve())
    return sorted(found), sorted(unread)


# git 커맨드를 실행하고 표준 출력을 반환한다. 실패하면 None이다.
def git(cwd: Path, *args: str) -> str | None:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    return done.stdout if done.returncode == 0 else None


# 코드 블록과 인라인 코드를 같은 줄 수의 빈 내용으로 바꾼다.
def without_code(text: str) -> str:
    text = FENCE.sub(lambda m: "\n" * m[0].count("\n"), text)
    return INLINE_CODE.sub("", text)


# 문서 제목들의 GitHub 앵커 집합을 반환한다. 같은 제목은 -1, -2를 붙인 앵커도 넣는다.
def anchors(text: str) -> set[str]:
    out, seen = set(), {}
    for title in HEADING.findall(without_code(text)):
        slug = re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")
        out.add(f"{slug}-{seen[slug]}" if slug in seen else slug)
        seen[slug] = seen.get(slug, 0) + 1
    return out


# 문서의 상대 링크 중 대상 파일이 없거나 대상 제목이 없는 (행 번호, 링크) 목록을 반환한다. only가 있으면 그 파일을 가리키는 링크만 본다.
def broken_links(path: Path, only: set[Path] | None = None) -> list[tuple[int, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    out = []
    for n, line in enumerate(without_code(text).splitlines(), 1):
        for target in LINK.findall(line):
            if "://" in target or target.startswith(("mailto:", "<")):
                continue
            file, _, anchor = target.partition("#")
            dest = (path.parent / file).resolve() if file else path.resolve()
            if LOG_DIR.name in map(os.path.normcase, dest.parts):
                continue
            if only is not None and dest not in only:
                continue
            if not dest.exists():
                out.append((n, target))
            elif anchor and dest.suffix.lower() == ".md" and anchor.lower() not in anchors(dest.read_text(encoding="utf-8", errors="replace")):
                out.append((n, target))
    return out


# 문서 전체 읽기 여부와 문장, 링크 검사 결과로 차단 사유를 반환한다.
def reason_for(paths: list[Path], cwd: Path, files: list[Path], unread: list[Path], reminded: bool = False) -> str | None:
    # 추적 여부나 diff와 관계없이 생성하거나 수정한 파일 전체를 검사한다.
    texts = {p: p.read_text(encoding="utf-8-sig", errors="replace") for p in paths}
    issues = [(level, f"{p.as_posix()}:{line} [{level}] {message}") for p, text in texts.items()
              for line, level, message in check_sentence(text)]
    if reminded and not unread:
        issues = [item for item in issues if item[0] == "오류"]
        if not issues:
            return None

    names = lambda items: ", ".join(p.as_posix() for p in items)
    top = (git(cwd, "rev-parse", "--show-toplevel") or "").strip()
    listed = (git(cwd, "ls-files", "-z", "--full-name", "--", *map(str, paths)) or "") if top else ""
    tracked = {(Path(top) / name).resolve() for name in listed.split("\0") if name}

    reason = REASON_HEAD + names(unread) if unread else ""
    compare = [p for p in unread if p in tracked]
    if compare:
        reason += REASON_DIFF.format(paths=names(compare))

    # 수정한 문서의 링크와 해당 문서를 가리키는 링크를 검사한다.
    edited = set(paths)
    links = [f"{p.as_posix()}:{n} {target}" for p in paths for n, target in broken_links(p)]
    links += [f"{f.as_posix()}:{n} {target}" for f in files if f.resolve() not in edited
              for n, target in broken_links(f, edited)]
    if links:
        reason += REASON_LINKS.format(items=", ".join(links[:MAX_ITEMS]))
    if issues:
        issues.sort(key=lambda item: item[0] != "오류")
        reason += "\n" + REASON_SENTENCE + "\n" + "\n".join(msg for _, msg in issues[:MAX_ITEMS])
        if len(issues) > MAX_ITEMS:
            reason += f"\n외 {len(issues) - MAX_ITEMS}건"
    return reason.strip() or None


# Stop 입력을 읽고 수정한 문서가 있으면 block을 출력한다. 검사 오류는 통과시킨다.
def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--runner", choices=("claude", "codex"), required=True)
    runner = parser.parse_args().runner
    try:
        data = json.load(sys.stdin)
        cwd = Path(data.get("cwd") or ".")
        paths, unread = edited_docs(data, runner)
        if not paths:
            return 0
        previous = previous_stop_reason(agent_transcript(data) or transcript_of(data, runner))
        reminded = any(label.strip() in previous for label in (REASON_HEAD, REASON_SENTENCE, REASON_LINKS.split(":")[0]))
        reason = reason_for(paths, cwd, md_files(cwd), unread, reminded)
    except Exception:
        return 0
    if reason:
        json.dump(stop_output(reason, "", runner), sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
