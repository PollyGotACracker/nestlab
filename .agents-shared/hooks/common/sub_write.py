"""hook 입력에서 쓰기 대상 경로와 새로 들어가는 내용을 읽고, Bash 쓰기 커맨드를 판정하는 공용 함수이다.

반환:
- bash_write_reason, codex_form_reason, description_reason: 차단 사유 문자열 또는 통과 시 None
- is_write_bash, git_write, needs_prompt: bool
- command_parts: 하위 커맨드 문자열 목록
- git_calls: 실행되는 git, gh 호출 문자열 튜플
- targets: 쓰기 대상 Path 목록(쓰기가 아니면 None, 대상을 모르는 쓰기는 빈 목록)
- added_lines: (새로 들어가는 줄 목록, 쓰기 후 파일 전체 내용 또는 None)
한계: 정적 패턴 판정이라 임의 프로그램 내부의 쓰기는 판별하지 못한다. 인라인 코드의 쓰기 호출 판정은 문자열 패턴 검사라 함수 이름을 조립하는 코드는 잡지 못한다."""
from __future__ import annotations

import json
import os
import re
import shlex
from functools import lru_cache
from itertools import groupby
from pathlib import Path

# Bash 쓰기 판정은 패턴 기반이다.
# 우회한 저장소 밖 쓰기는 Codex 권한 프로필과 Claude Code 샌드박스가 2차로 차단한다.
# 따옴표 안 문자열과 heredoc 본문은 지우고 확인한다.
# 리다이렉트 대상이 &(2>&1)거나 null 장치(/dev/null, $null, NUL)면 쓰기로 보지 않는다.
SHELLS = ("Bash", "PowerShell")
RETRY = "호출을 고쳐 다시 실행하거나 필요한 승인을 요청하십시오."
QUOTED = re.compile(r"\"(?:\\.|[^\"\\])*+\"|'[^']*+'")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w[\w-]*)\1(?P<rest>[^\n]*)\n.*?\n\s*\2(?![\w-])", re.S)
WRITE_BASH = re.compile(r"(^|[;&|]\s*)(rm|rmdir|mv|cp|mkdir|touch|tee|Set-Content|Out-File|New-Item|Remove-Item)\b"
                        r"|\bfind\b[^;&|]*\s-delete\b|\bxargs\s+rm\b"
                        r"|\bsed\s+-i\b|\bperl\b[^;&|\n]*?\s(?-i:-[0-9a-z]*i)|(?<![&>])>{1,2}\s*(?!&|/dev/null\b|\$null\b|NUL\b)[^\s>]", re.I)
PATCH_FILE = re.compile(r"^[ \t]*\*\*\* (?:(?:Add|Update|Delete) File: (.+)|Move to: (.+))$", re.M)


# heredoc 본문을 지운 커맨드를 반환한다. 시작 줄에서 구분자 뒤에 이어지는 커맨드는 유지한다.
def without_heredoc(command: str) -> str:
    return HEREDOC.sub(lambda m: m["rest"], command)


# 따옴표 안과 heredoc 본문을 지운 커맨드를 반환한다.
def plain(command: str) -> str:
    return QUOTED.sub('""', without_heredoc(command))


# 따옴표 안과 heredoc 본문을 지운 커맨드에 쓰기 패턴이 있거나 파일을 바꾸는 git 호출이 있으면 True를 반환한다.
def is_write_bash(command: str) -> bool:
    return bool(WRITE_BASH.search(plain(command))) or any(
        GIT_APPLY.match(c) or GIT_DISCARD.match(c) for c in git_calls(command))


# 전용 도구(Claude의 Edit과 Write, Codex의 apply_patch)로 대신할 수 있는 내용 쓰기이다.
# 하위 커맨드 하나라도 맞으면 deny한다.
# rm, mv, cp, mkdir은 대신할 도구가 없어 이 판정이 아닌 is_write_bash가 맡는다.
SUBCOMMAND = re.compile(r"\|\||&&|\|&|[;|&\n]")
SHELL_C = re.compile(r"(?:^|[\s;&|(])(?:(?:ba|z)?sh\s+-[a-z]*c|(?:powershell|pwsh)(?:\.exe)?\s+-(?:c|command))"
                     r"\s+(\"[^\"]*\"|'[^']*')", re.I)
CONTENT_WRITE = re.compile(
    r"^(?:tee|touch|Set-Content|Add-Content|Out-File|New-Item)\b|^sed\b[^\n]*?\s-[a-zA-Z]*i"
    r"|^perl(?:\.exe)?\b[^\n]*?\s(?-i:-[0-9a-z]*i)", re.I)
# 인터프리터 옵션이다. `-X utf8`과 `-W ignore`만 값을 따로 받는다.
OPTIONS = r"(?:\s+(?:-[XW]\s+[\w=,.:]+|-[A-Za-z]+))*"
INLINE_CODE = re.compile(rf"^(?:python3?|py|node|perl|ruby)(?:\.exe)?\b{OPTIONS}\s+-(?:c|e)\b"
                         rf"|^(?:python3?|py|node)(?:\.exe)?{OPTIONS}\s+-(?=\s|<<|$)")
# 인라인 코드 안의 파일 쓰기, 삭제, 프로세스 실행 호출이다.
WRITE_CALL = re.compile(
    r"\bopen\s*\(\s*[^,)]+,\s*(?:mode\s*=\s*)?['\"][rbt]*[wax+][rbt+]*['\"]|\.open\(\s*['\"][rbt]*[wax+]"
    r"|\.write_text\(|\.write_bytes\(|\bos\.(?:remove|unlink|rename|rmdir|removedirs|replace|makedirs|mkdir|system|popen)\b"
    r"|\bshutil\b|\bsubprocess\b|\bchild_process\b"
    r"|\b(?:writeFile|appendFile|writeFileSync|appendFileSync|unlink|unlinkSync|rmSync|renameSync|mkdirSync)\b"
    # hook 모듈의 결과 쓰기 함수이다. 목록 밖 함수는 판정하지 못하므로 새 쓰기 함수가 생기면 추가한다.
    r"|\b(?:write_result|insert_result|write_claims)\b")
ARITH = re.compile(r"\$\(\([^)]*\)\)")
REDIRECT = re.compile(r"(?<![<&>\d=-])\d?>{1,2}(?!&)\s*([^\s>]+)")
NULL = re.compile(r"^(?:/dev/null|\$null|NUL)$", re.I)
PREFIX = re.compile(r"^(?:(?:sudo|command|exec|env|time|nohup)\s+|[A-Za-z_]\w*=\S*\s+)+")
AMPERSAND = re.compile(r"\d*>&\d*|&>")
FD_MERGE = re.compile(r"(?<!\S)\d+>&\d+(?=\s|[;&|]|$)")

REASON_INLINE = "이 커맨드는 파일을 쓰거나 지우는 인라인 코드를 실행합니다. " + RETRY
REASON_REDIRECT = "이 커맨드는 리다이렉트로 `{target}`에 내용을 씁니다. 파일을 쓰는 대신 커맨드 출력으로 즉시 처리하십시오."
REASON_CONTENT = "이 커맨드는 `{command}`로 파일 내용을 씁니다. " + RETRY


# 전용 도구로 대신할 내용 쓰기면 사유를 반환한다. 읽기와 테스트, 쓰기 호출이 없는 인라인 코드는 None이다.
def bash_write_reason(command: str) -> str | None:
    # sh -c 안의 커맨드를 먼저 같은 규칙으로 검사한다.
    for inner in SHELL_C.findall(command):
        reason = bash_write_reason(inner[1:-1])
        if reason:
            return reason

    # 인라인 코드의 쓰기 호출은 heredoc 본문까지 포함한 원문에서 찾고, 나머지 판정은 heredoc 본문을 뺀 커맨드로 한다.
    writes = bool(WRITE_CALL.search(command))
    command = without_heredoc(command)
    quoted: list[str] = []

    # 따옴표 문자열을 보관하고 자리표시자를 반환한다.
    def hold(m):
        quoted.append(m[0][1:-1])
        return f'"\x00{len(quoted) - 1}\x00"'

    # 자리표시자로 바꾼 커맨드에서 산술 표현을 지우고 복원 함수를 만든다.
    text = ARITH.sub("", QUOTED.sub(hold, command))
    restore = lambda s: re.sub(r'"?\x00(\d+)\x00"?', lambda m: quoted[int(m[1])], s)

    # 첫 줄이 쓰기 호출이 있는 인라인 코드 실행이면 차단한다.
    if writes and INLINE_CODE.search(PREFIX.sub("", text.strip().split("\n", 1)[0])):
        return REASON_INLINE

    # 하위 커맨드마다 내용 쓰기, 인라인 코드, 리다이렉트를 검사한다.
    for part in SUBCOMMAND.split(text):
        part = PREFIX.sub("", part.strip())
        if not part:
            continue
        if CONTENT_WRITE.search(part):
            return REASON_CONTENT.format(command=part.split()[0])
        if writes and INLINE_CODE.search(part):
            return REASON_INLINE
        for target in REDIRECT.findall(part):
            target = restore(target)
            if not NULL.match(target):
                return REASON_REDIRECT.format(target=target)
    return None


# 커맨드와 그 안의 셸 -c 스크립트를 모두 내보낸다.
def scripts(command: str):
    yield command
    for inner in SHELL_C.findall(command):
        yield from scripts(inner[1:-1])


# 하위 커맨드 목록이다. 따옴표 안과 heredoc 본문은 지우고 `2>&1`의 &는 구분자로 보지 않는다.
def command_parts(command: str, preserve_quotes: bool = False) -> list[str]:
    if preserve_quotes:
        parts = []
        for source in scripts(command):
            source = without_heredoc(source)
            masked = QUOTED.sub(lambda m: " " * len(m[0]), source)
            # 따옴표 밖의 fd 병합만 제거하며 파일 쓰기 리다이렉트는 검사 입력에 남긴다.
            for merge in FD_MERGE.finditer(masked):
                source = source[:merge.start()] + " " * len(merge[0]) + source[merge.end():]
            masked = AMPERSAND.sub(lambda m: " " * len(m[0]), masked)
            start = 0
            for boundary in SUBCOMMAND.finditer(masked):
                parts.append(PREFIX.sub("", source[start:boundary.start()].strip()))
                start = boundary.end()
            parts.append(PREFIX.sub("", source[start:].strip()))
        return [part for part in parts if part]
    return [PREFIX.sub("", p.strip()) for s in scripts(command) for p in SUBCOMMAND.split(AMPERSAND.sub("", plain(s)))
            if p.strip()]


SHELL = r"(?:ba|z|da|k|mk|a|c|tc|fi)?sh"
PIPE_TO_SHELL = (r"\|\s*(?:(?:sudo|env|exec|command|nohup)\s+(?:-\S+\s+)*)*(?:[\w./-]*/)?"
                 rf"(?:{SHELL}|iex|Invoke-Expression|powershell|pwsh)\b")
# 문자열을 커맨드로 실행하는 호출(script), 셸로 전달하는 문자열(piped)과 그 밖의 따옴표 문자열이다.
SCRIPT_OR_QUOTED = re.compile(
    rf"(?<![\w-])(?:(?:{SHELL}|powershell|pwsh|cmd|su|runuser|script|flock)(?:\.exe)?(?:\s+[-+/\w.:]+){{0,8}}?\s+[-/]{{1,2}}\w*c\w*(?:\s+--)?"
    r"|(?:powershell|pwsh)(?:\.exe)?(?:\s+-\w+)*|env(?:\s+-\w+)*?\s+(?-i:-S)"
    rf"|{SHELL}(?:\s+-\w+)*\s*<<<|eval|iex|Invoke-Expression|watch(?:\s+-[\w.-]+(?:\s+[\d.]+)?)*|submodule\s+foreach(?:\s+--?\w+)*)"
    rf"\s*(?P<script>{QUOTED.pattern})"
    rf"|(?P<piped>{QUOTED.pattern})(?=\s*{PIPE_TO_SHELL})"
    rf"|{QUOTED.pattern}", re.I)
# 셸로 전달하는 따옴표 없는 출력과 heredoc을 읽는 셸이다.
PIPED_ECHO = re.compile(rf"(?<![\w-])(?:echo|printf|Write-Output)\s(?=[^|;&\n]{{0,500}}{PIPE_TO_SHELL})", re.I)
HEREDOC_SHELL = re.compile(rf"(?:^|[|;&(])\s*(?:(?:sudo|env)\s+)?(?:\S*/)?(?:{SHELL}|powershell|pwsh)(?:\.exe)?(?=[\s<]|$)", re.I)
# 셸이 치환 결과로 받아 실행하는 출력의 시작이다.
ECHO_SCRIPT = re.compile(rf"(?<![\w-])(?:{SHELL}(?:\s+-\w+)*|eval|iex|Invoke-Expression|source|\.)\s+[\"']?(?:\$\(|`|<\()\s*"
                         r"(?:echo|printf|Write-Output)\s+(?:-\w+\s+)*", re.I)
ECHO_OUTPUT = re.compile(rf"{QUOTED.pattern}|[^)`]{{0,500}}")
EMPTY_QUOTES = re.compile(r"(?<=\w)(?:\"\"|'')(?=\w)")
HERE_STRING = re.compile(r"@(['\"])[ \t]*\r?\n(.*?)\r?\n\1@", re.S)
# 공백 없는 중괄호 묶음(`@{0}`, `${a}`, `{}`, `{a,b}`)이다. 그 밖의 닫는 중괄호는 블록의 끝이다.
BRACE_WORD = re.compile(r"[@$]?\{[^{}\s]*\}")
PLAIN_WORD = re.compile(r"[\w./:=@+~-]+")
QUOTED_PROGRAM = re.compile(r"[/\\](git|gh)(?:\.exe)?$", re.I)
# 큰따옴표 밖과 안에서 문자열의 구조를 정하는 토큰이다.
UNQUOTED_TOKEN = re.compile(r"(?<![^\s;&|()])#[^\n]*|\\.|\$'(?:\\.|[^'\\])*'|'[^']*'|\$\(|[\"()`]", re.S)
DOUBLE_QUOTED_TOKEN = re.compile(r"\\.|\$\(|[\"`]", re.S)
# 뒤의 인자를 커맨드로 실행하는 git 하위 커맨드이다.
FOREACH = re.compile(r"(\bsubmodule\s+foreach(?:\s+--?\w+)*|\bbisect\s+run)\s")
REDIRECT_WORD = re.compile(r"(?:(?<!\S)\d)?[<>]{1,2}\s*[^\s;&|()<>]+")
# 커맨드 시작 위치의 git, gh 호출이다. 셸 예약어, 변수 대입과 다른 커맨드를 실행하는 래퍼 뒤도 시작 위치로 본다.
PROGRAM = re.compile(
    r"(?:^|[;&|\n(){`]|\s-(?:exec|ok)(?:dir)?\s|@\{\s*\w+\s*=)[ \t]*"
    r"(?:(?:if|then|do|else|elif|while|until|!|[A-Za-z_]\w*=[^\s;&|()`]*)[ \t]+|\$[\w:]+[ \t]*\+?=[ \t]*)*"
    r"(?:(?:[^\s;&|(){}`]*/)?(?:sudo|command|builtin|exec|env|time|nohup|timeout|nice|ionice|stdbuf|xargs|winpty|setsid|wsl|watch"
    r"|eval|iex|cmd|powershell|pwsh)(?:\.exe)?(?:[ \t]+[^\s;&|()`]+){0,12}?[ \t]+)?"
    r"(?:[^\s;&|(){}`]*[/\\])?(?P<name>git|gh)(?:\.exe)?(?=[\s;&|()`]|$)(?P<args>[^;&|\n()`]*)", re.I)
# 목록에 없는 커맨드(first) 뒤의 git, gh 호출이다. 인자를 실행하지 않는 커맨드의 호출은 제외한다.
WRAPPED_PROGRAM = re.compile(
    r"(?:^|[;&|\n(){`])[ \t]*(?P<first>[^\s;&|(){}`]+)(?:[ \t]+(?!(?:git|gh)(?:\.exe)?\s)[^\s;&|(){}`]+)*"
    r"[ \t]+(?P<name>git|gh)(?:\.exe)?(?=\s)(?P<args>[^;&|\n()`]*)", re.I)
NOT_WRAPPERS = {"git", "gh", "echo", "printf", "write-output", "write-host", "grep", "egrep", "fgrep", "rg", "findstr", "select-string",
                "sls", "sed", "awk", "man", "help", "which", "where", "type", "cat", "ls", "bash", "sh", "zsh", "dash", "python", "python3",
                "py", "node", "head", "tail", "wc", "find", "get-content", "gc"}
# 값을 다음 인자로 받는 git 전역 옵션과 gh 저장소 옵션이다.
GIT_VALUE_OPTIONS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix", "--attr-source")
GH_REPO = re.compile(r"\s(?:-R|--repo)(?:\s+|=)\S+")


# 주석을 지우고 가장 바깥 치환(`$( )`, 백틱)을 한 단어로 바꾼 문자열과 치환 안의 커맨드 목록을 반환한다.
# 닫히지 않은 치환은 원문으로 남긴다.
def split_substitutions(source: str) -> tuple[str, list[str]]:
    kept, inner, last, pos, depth = [], [], 0, 0, 0
    frames = [["", False, 0]]  # 여는 토큰, 큰따옴표 안 여부, 여는 위치
    while match := (DOUBLE_QUOTED_TOKEN if frames[-1][1] else UNQUOTED_TOKEN).search(source, pos):
        token, frame, pos = match[0], frames[-1], match.end()
        if token == '"':
            frame[1] = not frame[1]
        elif token in ("(", "$(") or (token == "`" and frame[0] != "`"):
            frames.append([token, False, match.start()])
            depth += token != "("
        elif token == "`" or (token == ")" and frame[0] in ("(", "$(")):
            frames.pop()
            depth -= frame[0] != "("
            if frame[0] != "(" and not depth:
                inner.append(source[frame[2] + len(frame[0]):match.start()])
                kept += [source[last:frame[2]], "x"]
                last = pos
        elif not depth and not frame[1] and (token[0] == "#" or token[:2] == "$'" or token[1:] in ("'", '"', " ", "\t")):
            # 주석은 지우고, `$'…'`는 작은따옴표 문자열로, 이스케이프된 따옴표와 공백은 일반 문자로 바꾼다.
            ansi = "'" + token[2:-1].replace("\\'", "_").replace("\\n", "\n") + "'"
            kept += [source[last:match.start()], "" if token[0] == "#" else ansi if token[0] == "$" else "_"]
            last = pos
    return "".join(kept) + source[last:], inner


# 실행되는 커맨드 문자열을 치환과 셸 스크립트 안까지 펼쳐 반환한다. 실행되지 않는 따옴표 문자열은 한 단어로 바꾼다.
# 그 단어에서 변수는 `x`, 브랜치 이름에 쓸 수 없는 문자는 `*`로 표시한다.
def executed_texts(source: str, depth: int = 5) -> list[str]:
    if not depth:
        return [source]
    text, inner = split_substitutions(source)

    # 따옴표 문자열을 한 단어로 바꾸고 실행되는 스크립트는 따로 검사할 목록에 추가한다.
    def unquoted(match: re.Match) -> str:
        script = match["script"] or match["piped"]
        content = (script or match[0])[1:-1]
        if PLAIN_WORD.fullmatch(content):
            return content
        program = QUOTED_PROGRAM.search(content)
        if program:
            return program[1]
        if script:
            inner.append(content.replace('\\"', '"'))
            return "x"
        return re.sub(r"[^\w./:=@+~-]", "*", content.replace("$", "x")) or "x"

    text = PIPED_ECHO.sub(" ; ", FOREACH.sub(r"\1 ; ", SCRIPT_OR_QUOTED.sub(unquoted, text)))
    text = BRACE_WORD.sub("x", text).replace("}", " ; ")
    text = REDIRECT_WORD.sub(" ", AMPERSAND.sub(lambda m: ">" if m[0] == "&>" else " ", text))
    return [text, *(t for s in inner for t in executed_texts(s, depth - 1))]


# 승인 대상 긴 옵션과 git이 그 옵션으로 해석하는 가장 짧은 접두어이다.
LONG_OPTIONS = {
    "reset": {"--hard": "--ha"},
    "commit": {"--amend": "--am"},
    "checkout": {"--force": "--f"},
    "switch": {"--force": "--f", "--discard-changes": "--dis"},
    "rm": {"--force": "--f"},
    "worktree": {"--force": "--f"},
    "branch": {"--delete": "--d", "--force": "--forc"},
    "gc": {"--prune": "--pr"},
}


# 줄여 쓴 긴 옵션을 전체 이름으로 바꾼다. 커밋 메시지 값은 옵션으로 보지 않도록 `x`로 바꾼다.
def full_options(words: list[str]) -> list[str]:
    options, out, value = LONG_OPTIONS.get(words[0] if words else "", {}), [], False
    for word in words:
        if value:
            out.append("x")
            value = False
            continue
        value = words[0] == "commit" and bool(re.fullmatch(r"-[a-ln-z]*m|--message", word))
        name, assigned, rest = word.partition("=")
        full = next((full for full, least in options.items() if name.startswith(least) and full.startswith(name)), name)
        out.append(full + assigned + rest)
    return out


# git, gh 호출에서 전역 옵션을 제거한 문자열을 반환한다.
def normalized_call(match: re.Match) -> str:
    name, args, config = match["name"].lower(), match["args"], False
    words = (GH_REPO.sub("", args) if name == "gh" else args).split()
    while name == "git" and words and words[0].startswith("-"):
        option = words.pop(0)
        config |= option == "-c" or option.startswith("--config-env")
        if option in GIT_VALUE_OPTIONS and words:
            words.pop(0)
    return " ".join([name, *(["-c"] if config else []), *(full_options(words) if name == "git" else words)])


# 커맨드에서 실행되는 git, gh 호출을 전역 옵션을 뺀 `git <하위 커맨드> <인자>` 문자열로 반환한다. 설정 변경 옵션이 있으면 `git -c`로 시작한다.
# 한계: 변수에 담은 커맨드, Start-Process 인자, 스크립트 파일과 인터프리터 인라인 코드 안의 호출, `trap '…' EXIT`, `ssh host '…'`,
# `echo '…' | tee /dev/null | bash`처럼 다른 커맨드를 거쳐 전달하는 문자열은 찾지 못한다.
@lru_cache(maxsize=256)
def git_calls(command: str) -> tuple[str, ...]:
    # heredoc 본문은 지우되 셸이 읽는 본문은 실행되는 커맨드로 검사하고, PowerShell here-string은 한 줄 문자열로 바꾼다.
    command = HERE_STRING.sub(lambda m: m[1] + m[2].replace(m[1], "_") + m[1], command)
    bodies = []
    for m in HEREDOC.finditer(command):
        body = m[0].partition("\n")[2].rpartition("\n")[0]
        if HEREDOC_SHELL.search(command[command.rfind("\n", 0, m.start()) + 1:command.find("\n", m.start())]):
            bodies.append(body)
        elif not m[1]:
            # 구분자에 따옴표가 없으면 본문의 치환이 실행된다. 본문의 따옴표와 `#`은 일반 문자이다.
            bodies += split_substitutions(re.sub(r"['\"#]", "_", body))[1]

    # 백틱은 Bash에서 치환이고 PowerShell에서 이스케이프이므로 두 해석을 모두 검사한다.
    source = re.sub(r"\\\r?\n", "", without_heredoc(command))
    source = EMPTY_QUOTES.sub("", "\n".join(line for line in source.split("\n") if line.strip()))
    bodies += [ECHO_OUTPUT.match(source, m.end())[0].strip("\"'") for m in ECHO_SCRIPT.finditer(source)]
    escaped = re.sub(r"`.", "_", re.sub(r"`[ \t]*\r?\n", " ", source))
    # PowerShell에서 `\`는 이스케이프가 아니므로 따옴표 앞의 `\`를 경로 문자로 바꾼 해석도 검사한다.
    windows = re.sub(r"\\(?=[\"'])", "/", source)
    texts = [text for s in dict.fromkeys((source, escaped, windows, *bodies)) for text in executed_texts(s)]

    calls = [normalized_call(m) for text in texts for m in PROGRAM.finditer(text)]
    calls += [normalized_call(m) for text in texts for m in WRAPPED_PROGRAM.finditer(text)
              if re.split(r"[/\\]", m["first"].lower().removesuffix(".exe"))[-1] not in NOT_WRAPPERS]
    return tuple(dict.fromkeys(calls))


GIT = r"^git(?: -c)? "
# 파일을 복원하는 checkout이다. 경로는 `--` 뒤의 인자, 두 개 이상의 인자, `.`, `/`로 끝나는 폴더, 확장자가 있는 이름과
# 브랜치 이름에 쓸 수 없는 문자가 있는 이름으로 판정한다.
# 한계: 확장자가 없는 이름 하나는 브랜치와 구분할 수 없어 브랜치 전환으로 본다.
CHECKOUT_PATH = (r"checkout(?! (?:.* )?(?:-[a-zA-Z]*[bBtd][a-zA-Z]*|--orphan|--track|--detach)(?= |$))"
                 r"(?:(?: \S+)* --(?= )|(?: \S+)* --pathspec-from-file(?:=\S*)?|(?: -\S+)*(?: [^-\s]\S*){2,}"
                 r"|(?: -\S+)* (?:\.{1,2}|\.{1,2}[/\\]\S*|:\S+|\S*[/\\]|\S*\*\S*|\S*\.(?=\w*[A-Za-z])\w+))")
# 작업 폴더의 변경을 폐기하는 git 커맨드이다.
GIT_DISCARD = re.compile(GIT + rf"(?:restore|{CHECKOUT_PATH}|reset\b.* --hard)(?= |$)")
GIT_APPLY = re.compile(GIT + r"apply(?= |$)")
# 권한 요청 처리기와 읽기 전용 역할 검사가 쓰기로 판정하는 git 하위 커맨드이다. 도움말 조회는 제외한다.
GIT_WRITE = re.compile(
    r"(?!git [\w-]+ (?:--help|-h)$)" + GIT + r"(?:commit|add|push|rm|mv|checkout|switch|stash(?!\s+(?:list|show)\b)|tag(?!\s*$|\s+(?:-l|--list)\b)|pull|fetch|apply|merge|am"
    r"|rebase|revert|cherry-pick|clean|prune|filter-branch|filter-repo|init|clone|submodule|worktree(?!\s+(?:list|--help)\b)|gc|reset|update-index|read-tree|checkout-index|sparse-checkout|update-ref"
    r"|symbolic-ref|replace|notes|config\s+--(?:add|unset|unset-all|replace-all|rename-section|remove-section|edit)"
    r"|branch\s+(?:-[dDmMcC]|--(?:delete|move|copy|force|set-upstream-to|unset-upstream))"
    r"|remote\s+(?:add|remove|rename|set-url))(?=\s|$)")


# git 쓰기 하위 커맨드가 있으면 True를 반환한다.
def git_write(command: str) -> bool:
    return any(GIT_WRITE.match(c) for c in git_calls(command))


# 사용자가 승인 창에서 결정하는 커맨드이다. 설정 원본의 ask, prompt 규칙과 대응하며 `git restore`와 도움말 조회는 제외한다.
FORCE = r"(?:--force|-[a-zA-Z]*f[a-zA-Z]*)(?= |$)"
# 브랜치 강제 삭제(`-D`, 삭제와 강제 옵션 조합)이다.
BRANCH_DELETE = (r"branch\b(?=.* (?:-[a-zA-Z]*D[a-zA-Z]*(?= |$)|(?:-[a-zA-Z]*d[a-zA-Z]*|--delete)(?= |$)))"
                 r"(?=.* (?:-[a-zA-Z]*[Df][a-zA-Z]*|--force)(?= |$))")
PROMPT = re.compile(
    r"(?!(?:git [\w-]+|gh pr \w+) (?:--help|-h)$)(?!git restore(?= |$))(?:^git -c(?= |$)|" + GIT_DISCARD.pattern + "|" + GIT
    + r"(?:(?:push|rebase|revert|cherry-pick|clean|prune|filter-branch|filter-repo|reflog (?:expire|delete)|stash (?:drop|clear))(?= |$)"
    r"|commit\b.* --amend(?= |$)|(?:checkout|switch|rm|worktree remove)\b.* " + FORCE + r"|switch\b.* --discard-changes(?= |$)"
    r"|gc\b.* --prune|" + BRANCH_DELETE + r")|^gh pr (?:create|new|merge|close)(?= |$))")
REASON_CD = "{token}은 저장소 밖이거나 정할 수 없는 작업 위치입니다. 저장소나 임시 폴더 안 경로를 지정하십시오. " + RETRY


# 대상 폴더를 변수나 치환으로 지정한 git 옵션과 환경 변수이다.
UNKNOWN_GIT_DIR = re.compile(r"(?:(?<!\S)-C[ \t]*|--(?:git-dir|work-tree)[= \t]+|\bGIT_(?:DIR|WORK_TREE)=)[^\s;&|]*[$%`]")

# 뒤따르는 커맨드에 파일 이름을 전달하는 프로그램, 값을 받는 git restore 옵션과 그 밖의 긴 옵션이다.
FILE_SUPPLIERS = {"xargs", "find", "parallel", "fd"}
RESTORE_VALUES = {"-s", "--source", "--conflict", "--pathspec-from-file"}
RESTORE_FLAGS = {"--staged", "--worktree", "--patch", "--quiet", "--progress", "--ours", "--theirs", "--merge", "--overlay",
                 "--ignore-unmerged", "--ignore-skip-worktree-bits", "--recurse-submodules", "--pathspec-file-nul"}


# 복원할 파일을 변수, 치환, 파일 목록이나 다른 프로그램의 출력으로 지정한 git restore가 있으면 True를 반환한다.
def unknown_restore(command: str) -> bool:
    # sub_search가 이 모듈을 불러오므로 함수 안에서 불러온다.
    from sub_search import Command, base_name, git_command, parse, program, split_options
    found = False
    for call in (c for powershell in (False, True) for c in parse(command, powershell) if isinstance(c, Command)):
        start = program(call.words)
        name = base_name(call.words[start].text) if start < len(call.words) else ""
        for index, word in enumerate(call.words):
            if base_name(word.text) != "git" or index > start and name in NOT_WRAPPERS - FILE_SUPPLIERS:
                continue
            action, args, _ = git_command(call.words[index + 1:])
            if action != "restore":
                continue
            found = True
            if FILE_SUPPLIERS.intersection(base_name(w.text) for w in call.words[:index]):
                return True
            options, files = split_options(args, RESTORE_VALUES, RESTORE_FLAGS)
            if any(key == "--pathspec-from-file" or "$" in key for key, _ in options):
                return True
            # 작은따옴표 안의 `$`는 파일 이름에 포함된 문자이다.
            if any(re.search(r"[$%]|^@", w.text) and f"'{w.text}'" not in call.raw for w in files):
                return True
    return not found and bool(re.search(r"[$`]", command))


# 정규화한 gh api 호출에서 조회로 식별할 수 없는 요청은 승인을 요구한다.
def api_prompt(call: str) -> bool:
    if not call.startswith("gh api "):
        return False
    args = call.split()[2:]
    read_method = payload = False
    words = iter(args)
    for word in words:
        option, _, value = word.partition("=")
        if option == "--method" or word.startswith("-X"):
            method = word[2:].lstrip("=") if word.startswith("-X") else value
            if read_method or (method or next(words, "")) not in ("GET", "HEAD"):
                return True
            read_method = True
        elif option in ("--field", "--raw-field", "--input") or word.startswith(("-f", "-F")):
            payload = True
        elif option in ("-H", "--header", "--hostname", "-p", "--preview", "--cache", "-t", "--template", "-q", "--jq"):
            if "=" not in word and next(words, "-").startswith("-"):
                return True
        elif word.startswith(("$", "%", "`")) or re.match(r"^-[isv]+[fFX]", word):
            return True
    return payload and not read_method


# 승인 창에서 결정할 호출이 있으면 True를 반환한다. 대상 폴더나 복원할 파일을 알 수 없는 git restore도 포함한다.
def needs_prompt(command: str) -> bool:
    calls = git_calls(command)
    return any(PROMPT.match(c) or api_prompt(c) for c in calls) or (
        any(re.match(r"git restore(?= |$)", c) for c in calls)
        and (bool(UNKNOWN_GIT_DIR.search(command)) or unknown_restore(command)))


# Codex가 그대로 읽는 따옴표 문자열과, 그 밖의 위치에 있으면 커맨드를 나누지 않는 셸 문법이다.
CODEX_LITERAL = re.compile(r"'[^']*'|\"[^\"$`\\]*\"")
CODEX_UNSPLIT = re.compile(r"[$`<>*?(){}\[\]~^#\\\"'\n]|(?<!\S)=|(?<!&)&(?!&)")
CODEX_PROMPT_RULE = re.compile(r'^prefix_rule\(pattern=(\[.*\]), decision="prompt"', re.M)
REASON_CODEX_FORM = ("이 형식은 승인 창을 표시할 수 없습니다. 변수, 리다이렉트, 주석과 전역 옵션을 제거하고 "
                     "`git <하위 커맨드> <강제 옵션> <나머지 인자>`, `gh pr <하위 커맨드> <인자>`, "
                     "`gh api --method <HTTP 메서드> <엔드포인트>` 순서의 단독 커맨드로 실행하십시오. "
                     "특수 문자가 있는 인자는 `'HEAD~1'`처럼 작은따옴표로 감싸고, 파일 복원은 `git restore <옵션> <경로>`로 실행하십시오. "
                     "작업 위치는 workdir로 지정하십시오.")


# 승인 창에서 결정할 호출이 있는 커맨드가 Codex 규칙의 prompt 접두어와 맞지 않는 형식이면 사유를 반환한다. 아니면 None이다.
def codex_form_reason(command: str) -> str | None:
    # tools에도 같은 이름의 모듈이 있어 hook에서만 호출하는 이 함수 안에서 불러온다.
    from sub_paths import CODEX_RULES
    if CODEX_UNSPLIT.search(CODEX_LITERAL.sub("x", command.strip())) or any(
            m["script"] or m["piped"] for m in SCRIPT_OR_QUOTED.finditer(command)):
        return REASON_CODEX_FORM
    rules = [json.loads(rule) for rule in CODEX_PROMPT_RULE.findall(CODEX_RULES.read_text(encoding="utf-8"))]
    # 따옴표를 푼 단어로 하위 커맨드를 나눠 규칙과 대조한다.
    lexer = shlex.shlex(command.strip(), posix=True, punctuation_chars=";|&")
    lexer.whitespace_split, lexer.commenters = True, ""
    for separator, group in groupby(lexer, lambda word: word in (";", "|", "&&", "||")):
        words = list(group)
        if not separator and needs_prompt(shlex.join(words)) and not any(
                len(words) >= len(rule) and all(word in ([item] if isinstance(item, str) else item) for word, item in zip(words, rule))
                for rule in rules):
            return REASON_CODEX_FORM
    return None


REASON_DESC_EMPTY = "Bash 설명(description)이 비었습니다. " + RETRY
REASON_DESC_COPY = "Bash 설명(description)이 커맨드를 그대로 옮겼습니다. " + RETRY

# Claude Bash 설명 칸이 비었거나 커맨드를 그대로 옮겼으면 사유를 반환한다.
def description_reason(data: dict, runner: str) -> str | None:
    # Claude Bash 호출만 검사한다.
    if runner != "claude" or data.get("tool_name") != "Bash":
        return None

    # 설명과 커맨드의 공백을 정리한다.
    tin = data.get("tool_input") or {}
    desc = re.sub(r"\s+", " ", str(tin.get("description") or "")).strip()
    command = re.sub(r"\s+", " ", bash_command(data)).strip()

    # 빈 설명과 커맨드 복사를 차단한다.
    if not desc:
        return REASON_DESC_EMPTY
    if desc == command or (len(command) > 12 and command in desc):
        return REASON_DESC_COPY
    return None


# 중첩된 dict와 list 안의 문자열을 모두 내보낸다.
def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


# 파일이면 내용을, 아니면 빈 문자열을 반환한다.
def read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


# Git Bash가 OS 임시 폴더로 연결하는 경로이다.
GIT_BASH_TEMP = re.compile(r"(?<![^\s\"'=;&|(<>,])/tmp(?=[/\s\"';&|)<>,]|$)")


# 셸 입력의 커맨드를 한 문자열로 반환한다. Windows의 Bash 커맨드는 `/tmp`를 OS 임시 폴더 경로로 바꾼다.
def bash_command(data: dict) -> str:
    cmd = (data.get("tool_input") or {}).get("command")
    cmd = " ".join(cmd) if isinstance(cmd, list) else cmd or ""
    if os.name == "nt" and data.get("tool_name") == "Bash" and GIT_BASH_TEMP.search(cmd):
        import tempfile
        cmd = GIT_BASH_TEMP.sub(lambda _: Path(tempfile.gettempdir()).as_posix(), cmd)
    return cmd


# 쓰기 대상 경로를 반환한다. 쓰기가 아니면 None, 대상을 모르는 쓰기면 빈 목록이다.
def targets(data: dict) -> list[Path] | None:
    # 도구 이름과 기준 폴더를 읽는다.
    name, tin = data.get("tool_name"), data.get("tool_input") or {}
    cwd = Path(data.get("cwd") or ".")

    # 도구별로 쓰기 대상 경로를 구한다.
    if name in ("Edit", "Write", "NotebookEdit"):
        return [cwd / (tin.get("file_path") or tin.get("notebook_path") or "")]
    if name == "apply_patch":
        return [cwd / (a or b).strip() for s in strings(tin) for a, b in PATCH_FILE.findall(s)]
    if name in SHELLS:
        return [] if is_write_bash(bash_command(data)) else None
    return None


# (새로 들어가는 줄, 쓰기 후 파일 전체 내용 또는 None)이다.
def added_lines(data: dict, path: Path) -> tuple[list[str], str | None]:
    # 기존 내용과 도구 입력을 읽는다.
    tin = data.get("tool_input") or {}
    old = read(path)
    name = data.get("tool_name")

    # 도구별로 쓰기 후 파일 전체 내용을 구한다.
    if name == "Write":
        new = tin.get("content", "")
    elif name == "Edit":
        new = old.replace(tin.get("old_string", ""), tin.get("new_string", ""), -1 if tin.get("replace_all") else 1)
    else:
        # apply_patch는 path와 같은 파일 구간의 + 줄만 본다. 파일 머리줄 앞의 + 줄은 모든 path의 줄로 본다.
        # 쓰기 후 파일 전체 내용은 patched_text로 계산하고, 패치 구간을 찾지 못하면 None이다.
        cwd = Path(data.get("cwd") or ".")
        plus, mine = [], None
        for s in strings(tin):
            for line in s.splitlines():
                head = PATCH_FILE.match(line)
                if head:
                    target = cwd / (head[1] or head[2]).strip()
                    # Move to 줄은 앞선 Update 구간에 속한다.
                    mine = (path == target) if head[1] else bool(mine) or path == target
                elif line.startswith("+") and not line.startswith("+++") and mine is not False:
                    plus.append(line[1:])
        return plus, patched_text(data, path)

    # 기존에 없던 줄만 골라 반환한다.
    old_lines = set(old.splitlines())
    return [l for l in new.splitlines() if l.strip() and l not in old_lines], new


# apply_patch를 path의 기존 본문에 적용한 쓰기 후 파일 전체 내용이다. 패치가 path를 건드리지 않거나 적용할 수 없으면 None이다.
def patched_text(data: dict, path: Path) -> str | None:
    # path의 파일 구간 줄만 추출하고, 구간 종류(Add, Update, Delete)를 기억한다.
    cwd = Path(data.get("cwd") or ".")
    old = read(path)
    kind, mine, hunk = None, False, []
    for s in strings(data.get("tool_input") or {}):
        for line in s.splitlines():
            head = PATCH_FILE.match(line)
            if head and head[1]:
                mine = path == cwd / head[1].strip()
                if mine:
                    kind = line.split()[1]
            elif head:
                mine = mine or path == cwd / head[2].strip()
            elif line.startswith("*** "):
                mine = mine and line.startswith("*** End of File")
            elif mine:
                hunk.append(line)
    if kind is None:
        return None
    if kind == "Delete":
        return ""
    if kind == "Add":
        return "".join(l[1:] + "\n" for l in hunk if l.startswith("+"))

    # Update는 @@ 단위로 기존 줄에서 (문맥 + 삭제) 줄을 찾아 (문맥 + 추가) 줄로 바꾼다.
    lines = old.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    hunks, cur = [], []
    for l in hunk:
        if l.startswith("@@"):
            hunks.append(cur)
            cur = []
        else:
            cur.append(l)
    hunks.append(cur)
    at = 0
    for h in filter(None, hunks):
        before = [l[1:] if l else "" for l in h if not l.startswith("+")]
        after = [l[1:] if l else "" for l in h if not l.startswith("-")]
        if not before:
            lines[len(lines):] = after
            at = len(lines)
            continue
        i = next((i for i in range(at, len(lines) - len(before) + 1) if lines[i:i + len(before)] == before), None)
        if i is None:
            return None
        lines[i:i + len(before)] = after
        at = i + len(after)
    return "\n".join(lines) + "\n"
