"""셸 커맨드의 와일드카드와 폴더 전체 검색이 읽는 보안 문서를 찾는다.

입력: 커맨드, 시작 작업 위치, 보안 문서 경로 패턴, PowerShell 여부, 조회 커맨드로만 이루어졌는지 여부(viewing)
반환:
- searched_secret은 (보안 문서 경로, 검색 도구 종류) 또는 None이다. 제한 시간을 넘기거나 변수 값을 알 수 없으면 경로가 `/`로 끝난다.
- visible_command는 검색에서 제외하는 이름을 공백으로 바꾼 커맨드이다.
- with_known_moves는 작업 위치 변경 커맨드의 변수를 값으로 바꾼 커맨드이다.
한계:
- 실제로 존재하는 파일만 찾는다. `.git` 폴더 안은 찾지 않고, git 무시 규칙을 따르는 rg 검색은 `node_modules` 폴더 안도 찾지 않는다.
- 스크립트가 이름을 조합하거나 커맨드 치환으로 만든 파일 이름은 찾지 못한다.
- 검색 결과를 변수에 담아 뒤에서 읽는 형식(`$x = gci -r; $x | gc`)과 재귀 옵션이 없는 목록을 파이프로 읽는 형식(`gci | gc`)은 찾지 못한다.
- `xargs -a`, Start-Process, 인터프리터 인라인 코드, 검색 도구의 설정 파일, `--exclude-from`과 폴더를 통째로 읽는
  압축, 복사 커맨드(`tar cf - .`, `cp -r`)는 해석하지 않는다.
- 다음 조건은 제외 조건으로 인정하지 않아 차단할 수 있다.
  - find의 `-path`, 괄호로 묶은 `!`, 다른 조건을 함께 지정한 `-prune`, `-o`가 든 분기의 `!`
  - PowerShell `-Exclude`의 커맨드 문자열 속 보안 파일 이름
  - RG_TYPES에 없는 rg 파일 종류"""
from __future__ import annotations

import fnmatch
import glob
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from sub_path import cd_targets, data_file, git_ignored, ignored_paths, ignored_secret, is_secret, norm
from sub_write import ARITH

SEARCH_SECONDS = 3

SHELL_NAMES = {"bash", "sh", "zsh", "dash", "powershell", "pwsh", "cmd"}
# 다른 커맨드를 인자로 받아 실행하는 커맨드와 셸 예약어이다.
WRAPPERS = SHELL_NAMES | {"sudo", "command", "builtin", "exec", "env", "time", "nohup", "timeout", "nice", "ionice", "stdbuf", "winpty",
                          "setsid", "eval", "iex", "xargs", "then", "do", "else", "elif", "if", "while", "until", "!", "&", "in"}
# 다음 인자를 값으로 받는 래퍼 옵션이다.
WRAPPER_VALUES = {"-I", "-n", "-d", "-P", "-L", "-s", "-E", "-u"}
GREP = {"grep", "egrep", "fgrep", "rgrep"}
PS_LIST = {"get-childitem", "gci"}
PS_READ = {"get-content", "gc", "select-string", "sls"}
SEARCH_TOOLS = GREP | PS_LIST | {"rg", "findstr", "find", "ls", "dir"}
# 인자에 검색 도구 이름이 있어도 실행하지 않는 커맨드이다.
QUIET = {"echo", "printf", "write-output", "write-host", "man", "help", "which", "where", "whatis", "alias", "type", "git"}
# 파일 내용을 읽지 않는 커맨드이다. 목록 밖 커맨드의 와일드카드 인자는 읽는 대상으로 본다.
NON_READERS = {"ls", "dir", "echo", "printf", "write-output", "write-host", "get-childitem", "gci", "find", "for", "foreach", "case",
               "test", "[", "[[", "stat", "du", "df", "mkdir", "touch", "chmod", "chown", "basename", "dirname", "realpath", "readlink",
               "cd", "pushd", "popd", "set-location", "sl", "push-location", "pop-location", "export", "set", "unset", "local", "read",
               "git", "test-path", "resolve-path", "join-path", "where-object", "?", "foreach-object", "%", "select-object",
               "sort-object", "measure-object", "get-item", "rmdir", "tree"}
# 목록 결과를 받는 반복 블록 안에서 파일을 읽는 것으로 보는 커맨드이다.
READERS = GREP | PS_READ | {"cat", "type", "rg", "findstr", "head", "tail", "less", "more", "sed", "awk", "cp", "copy", "copy-item",
                            "base64", "xxd", "od", "strings", "nl", "tac", "sort", "diff"}
MOVES = {"cd", "chdir", "sl", "set-location", "pushd", "push-location"}
BLOCKS = {"foreach-object", "foreach", "%", "while", "for"}

# 다음 인자를 값으로 받는 옵션이다. 한 글자 옵션은 결합 표기(`-rnA3`)에도 적용한다.
GREP_VALUES = {"-e", "-f", "-m", "-A", "-B", "-C", "-d", "-D", "-X", "--regexp", "--file", "--include", "--exclude", "--exclude-dir",
               "--exclude-from", "--max-count", "--after-context", "--before-context", "--context", "--directories", "--devices",
               "--binary-files", "--label", "--group-separator"}
# 값이 없는 긴 옵션이다. 줄여 쓴 긴 옵션을 전체 이름으로 바꿀 때 사용한다.
GREP_FLAGS = {"--basic-regexp", "--extended-regexp", "--fixed-strings", "--fixed-regexp", "--perl-regexp", "--byte-offset", "--color",
              "--colour", "--count", "--files-with-matches", "--files-without-match", "--help", "--ignore-case", "--no-ignore-case",
              "--initial-tab", "--invert-match", "--line-buffered", "--line-number", "--line-regexp", "--no-filename", "--no-messages",
              "--null", "--null-data", "--only-matching", "--quiet", "--silent", "--recursive", "--dereference-recursive", "--text",
              "--binary", "--unix-byte-offsets", "--version", "--with-filename", "--word-regexp", "--no-group-separator"}
GIT_GREP_VALUES = {"-e", "-f", "-m", "-A", "-B", "-C", "--max-depth", "--max-count", "--threads", "--after-context", "--before-context",
                   "--context"}
GIT_GREP_FLAGS = {"--untracked", "--no-index", "--index", "--cached", "--exclude-standard", "--no-exclude-standard",
                  "--recurse-submodules"}
GIT_LIST_VALUES = {"-x", "-X", "--exclude", "--exclude-from", "--exclude-per-directory", "--with-tree", "--format", "--abbrev"}
GIT_GLOBAL_VALUES = {"-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source"}
RG_VALUES = {"-e", "-f", "-g", "-t", "-T", "-m", "-A", "-B", "-C", "-j", "-d", "-r", "-M", "-E", "--regexp", "--file", "--glob", "--iglob",
             "--type", "--type-not", "--type-add", "--type-clear", "--max-count", "--after-context", "--before-context", "--context",
             "--threads", "--max-depth", "--maxdepth", "--max-filesize", "--replace", "--max-columns", "--encoding", "--sort", "--sortr",
             "--color", "--colors", "--context-separator", "--field-context-separator", "--field-match-separator", "--path-separator",
             "--engine", "--dfa-size-limit", "--regex-size-limit", "--hostname-bin", "--hyperlink-format", "--ignore-file", "--pre",
             "--pre-glob", "--generate"}
# 검색하지 않고 정보만 출력하는 rg 옵션이다.
RG_INFO = {"--type-list", "--version", "-V", "--help", "-h", "--pcre2-version", "--generate"}
# rg의 파일 종류별 이름이다.
RG_TYPES = {
    "c": ("*.[chH]", "*.[chH].in", "*.cats"), "config": ("*.cfg", "*.conf", "*.config", "*.ini"),
    "cpp": ("*.[ChH]", "*.[ChH].in", "*.[ch]pp", "*.[ch]pp.in", "*.[ch]xx", "*.[ch]xx.in", "*.cc", "*.cc.in", "*.hh", "*.hh.in", "*.inl"),
    "cs": ("*.cs",), "csharp": ("*.cs",), "css": ("*.css", "*.scss"), "csv": ("*.csv",), "docker": ("*Dockerfile*",), "go": ("*.go",),
    "html": ("*.ejs", "*.htm", "*.html"), "java": ("*.java", "*.jsp", "*.jspx", "*.properties"),
    "js": ("*.cjs", "*.js", "*.jsx", "*.mjs", "*.vue"), "json": ("*.json", "*.sarif", "composer.lock"), "kotlin": ("*.kt", "*.kts"),
    "log": ("*.log",), "lua": ("*.lua",), "php": ("*.php", "*.php[34578]", "*.pht", "*.phtml"),
    "ps": ("*.cdxml", "*.ps1", "*.ps1xml", "*.psd1", "*.psm1"), "py": ("*.py", "*.pyi"), "python": ("*.py", "*.pyi"),
    "ruby": ("*.gemspec", "*.rb", "*.rbw", ".irbrc", "Gemfile", "Rakefile", "config.ru"), "rust": ("*.rs",),
    "sh": ("*.bash", "*.bashrc", "*.csh", "*.cshrc", "*.ksh", "*.kshrc", "*.sh", "*.tcsh", "*.zsh", ".bash_login", ".bash_logout",
           ".bash_profile", ".bashrc", ".cshrc", ".kshrc", ".login", ".logout", ".profile", ".tcshrc", ".zlogin", ".zlogout", ".zprofile",
           ".zshenv", ".zshrc", "bash_login", "bash_logout", "bash_profile", "bashrc", "profile", "zlogin", "zlogout", "zprofile", "zshenv",
           "zshrc"),
    "sql": ("*.psql", "*.sql"), "svg": ("*.svg",), "swift": ("*.swift",), "toml": ("*.toml", "Cargo.lock"), "txt": ("*.txt",),
    "ts": ("*.cts", "*.mts", "*.ts", "*.tsx"), "typescript": ("*.cts", "*.mts", "*.ts", "*.tsx"), "vue": ("*.vue",),
    "xml": ("*.dtd", "*.rng", "*.sch", "*.xhtml", "*.xjb", "*.xml", "*.xml.dist", "*.xsd", "*.xsl", "*.xslt"), "yaml": ("*.yaml", "*.yml")}
RG_TYPES["markdown"] = RG_TYPES["md"] = ("*.markdown", "*.md", "*.mdown", "*.mdwn", "*.mdx", "*.mkd", "*.mkdn")
PATTERN_OPTIONS = {"-e", "-f", "--regexp", "--file"}
# PowerShell 매개변수이다. 고유한 접두어로 줄여 쓸 수 있다.
PS_VALUES = ("path", "literalpath", "filter", "include", "exclude", "pattern", "encoding", "totalcount", "tail", "context",
             "delimiter", "readcount", "depth", "attributes")
PS_ALIASES = {"lp": "literalpath", "pspath": "literalpath"}

VARIABLE = re.compile(r"\$(?:\{(\w+)\}|env:(\w+)|(\w+))")
BRACE = re.compile(r"(?<!\[)\{([^{}]*(?:,|\.\.)[^{}]*)\}")
BRACE_RANGE = re.compile(r"(?:(-?\d+)\.\.(-?\d+)|([A-Za-z])\.\.([A-Za-z]))(?:\.\.-?(\d+))?")
RG_BRACE = re.compile(r"\{([^{}]*)\}")
MAX_RANGE = 1000
# 대괄호 안의 문자 클래스 이름과 같은 뜻의 문자 범위이다.
CHARACTER_CLASS = re.compile(r"\[:(\w+):\]")
CHARACTER_CLASSES = {"alpha": "a-zA-Z", "digit": "0-9", "alnum": "0-9a-zA-Z", "upper": "A-Z", "lower": "a-z", "xdigit": "0-9a-fA-F",
                     "word": "0-9a-zA-Z_", "space": " \t", "blank": " \t", "punct": ":-@!-/[-`{-~", "graph": "#-~!-\"", "print": "#-~ -\""}
# 확장자만 검사하는 정규식(`\.py$`, `\.(py|js)$`)이다.
EXTENSION = r"(?:\\\.|\[\.\])(?:(\w+)|\\?\((\w+(?:\\?\|\w+)*)\\?\))"
GREP_EXTENSION = re.compile(EXTENSION + r"\$")
FIND_EXTENSION = re.compile(r"\.\*" + EXTENSION)
ASSIGNMENT = re.compile(r"\$?(\w+)=(.*)", re.S)
# 절대 경로, 홈 경로나 변수의 시작이다.
PATH_START = re.compile(r"[A-Za-z]:[\\/]|[/~$]")
# 변수 값을 지우거나 새로 읽는 커맨드이다.
VARIABLE_CHANGERS = {"unset", "read", "mapfile", "readarray"}
# 검색에서 제외하는 값으로 지워도 다른 커맨드가 가려지지 않는 문자열이다.
BLANKABLE = re.compile(r"[^\s;&|<>()`$]+")
FIND_RUNS = {"-exec", "-execdir", "-ok", "-okdir"}
FIND_ACTIONS = FIND_RUNS | {"-print", "-print0", "-printf", "-fprint", "-fprint0", "-fprintf", "-ls", "-fls", "-delete"}
FIND_OR = {"-o", "-or", ","}
FIND_NOT = {"!", "\\!", "-not"}
FIND_NAME_TOKENS = {"-name", "-iname", "-prune", "-o", "-or", "(", ")", "\\(", "\\)"}
FINDSTR_OPTION = re.compile(r"(?:-|//?)(?:[a-z]+|[a-z]+:.*)", re.I | re.S)
FINDSTR_RECURSE = re.compile(r"(?:-|//?)[a-z]*s[a-z]*", re.I)
# 다른 커맨드의 와일드카드가 점 파일과 하위 폴더를 포함하게 하는 셸 옵션이다.
DOT_OPTIONS = {"dotglob", "globdots"}
RECURSIVE_OPTION = "globstar"


# 셸 커맨드의 단어이다. dataclasses는 import 비용이 커서 셸 호출마다 실행되는 이 모듈에서 사용하지 않는다.
class Word:
    def __init__(self, text: str = "", glob: str = "", wild: bool = False, quoted: bool = False,
                 start: int | None = None, end: int | None = None) -> None:
        self.text = text
        self.glob = glob  # 따옴표 안의 와일드카드 문자를 이스케이프한 표기
        self.wild = wild
        self.quoted = quoted
        self.start = start  # 원문 위치. 원문과 대응하지 않으면 None이다.
        self.end = end


class Command:
    def __init__(self, parent: Command | None = None) -> None:
        self.parent = parent
        self.words: list[Word] = []
        self.inputs: list[Word] = []  # `<`로 읽는 대상
        self.next: Command | None = None  # 파이프의 다음 커맨드
        self.raw = ""
        self.order = 0  # 커맨드 목록에서의 순서
        self.piped: dict = {}  # 이 커맨드가 앞 목록의 결과를 파일로 읽는지의 판정 기록


# 커맨드 이름으로 쓸 단어를 소문자 파일 이름으로 반환한다.
def base_name(word: str) -> str:
    return os.path.basename(word.replace("\\", "/")).lower().removesuffix(".exe")


# 셸 커맨드를 실행 순서의 단순 커맨드와 괄호 표시("open", "close") 목록으로 나눈다.
def parse(source: str, powershell: bool, offset: int | None = 0, parent: Command | None = None, depth: int = 3) -> list:
    source = ARITH.sub(lambda m: "0" * len(m[0]), source)
    events: list = []
    command, word, previous = Command(parent), None, None
    target, heredocs, stack, quote, started = "", [], [], False, None
    i, size = 0, len(source)

    # 현재 단어에 문자열을 추가한다. literal이면 와일드카드로 보지 않는다. 반환값은 없다.
    def add(text: str, literal: bool = False, quoted: bool = False) -> None:
        nonlocal word
        if word is None:
            word = Word(start=i, quoted=quoted)
        word.text += text
        if literal:
            word.glob += glob.escape(text).replace("{", "[{]")
        else:
            word.glob += text
            word.wild |= text in ("*", "?", "[")

    # 현재 단어를 커맨드의 단어나 리다이렉트 대상으로 저장한다. 입력과 반환값은 없다.
    def end_word() -> None:
        nonlocal word, target
        if word is None:
            return
        word.end = i
        word.wild |= bool(BRACE.search(word.glob))
        if offset is None:
            word.start = word.end = None
        else:
            word.start, word.end = word.start + offset, word.end + offset
        if target == "heredoc":
            heredocs.append((word.text, command))
        elif target == "input":
            command.inputs.append(word)
        elif not target:
            command.words.append(word)
        target, word = "", None

    # 현재 커맨드를 목록에 추가한다. pipe이면 다음 커맨드와 연결한다. 반환값은 없다.
    def end_command(pipe: bool = False) -> None:
        nonlocal command, previous, started, target
        end_word()
        target = ""
        if command.words or command.inputs:
            command.raw = source[started:i] if started is not None else ""
            events.append(command)
            if previous:
                previous.next = command
            previous = command if pipe else None
            command = Command(parent)
        elif not pipe and source[i:i + 1] != "\n":
            previous = None
        started = None

    # 괄호와 치환 안의 커맨드를 시작한다. 인자 위치이면 바깥 단어는 알 수 없는 값(`$`)이 된다.
    def open_group(closer: str, argument: bool) -> None:
        nonlocal command, word, parent, previous, quote, started, target
        if argument:
            add("$")
        events.append("open")
        stack.append((closer, command, word, parent, previous, quote, started, target))
        parent = command if argument else parent
        command, word, previous, quote, started, target = Command(parent), None, None, False, None, ""

    # 괄호와 치환을 끝내고 바깥 커맨드의 상태를 복원한다. 입력과 반환값은 없다.
    def close_group() -> None:
        nonlocal command, word, parent, previous, quote, started, target
        end_command()
        _, command, word, parent, previous, quote, started, target = stack.pop()
        events.append("close")

    while i < size:
        char = source[i]
        following = source[i + 1] if i + 1 < size else ""
        if started is None and not char.isspace():
            started = i

        # 따옴표 안팎에 공통인 치환, 변수와 백틱이다.
        if char == "$" and following == "(":
            open_group(")", True)
            i += 2
            continue
        if char == "$":
            if following == "{":
                close = source.find("}", i)
                close = size - 1 if close < 0 else close
                add(source[i:close + 1])
                i = close + 1
                continue
            if following and following in "?*@#!$-":
                add(char + following, literal=True)
                i += 2
                continue
            name = re.compile(r"\$[\w:]*(?:\[[^\]\s]*\])?").match(source, i)[0]
            add(name[0])
            if len(name) > 1:
                add(name[1:].partition("[")[0])
                add(name[len(name.partition("[")[0]):], literal=True)
            i += len(name)
            continue
        if char == "`" and not powershell:
            if stack and stack[-1][0] == "`":
                close_group()
            else:
                open_group("`", True)
            i += 1
            continue

        if quote:
            if char == '"':
                quote = False
            elif (char == "\\" and not powershell and following in '"\\$`') or (char == "`" and powershell and following):
                add(following, literal=True)
                i += 1
            else:
                add(char, literal=True)
            i += 1
            continue

        if char == '"':
            add("", quoted=True)
            quote = True
        elif char == "'":
            close = source.find("'", i + 1)
            close = size if close < 0 else close
            add("", quoted=True)
            add(source[i + 1:close], literal=True)
            i = close
        elif char == "\\" or (char == "`" and powershell):
            windows = powershell or any(base_name(w.text) in PS_LIST | PS_READ | {"findstr"} for w in command.words[:5])
            mid_path = word is not None and word.text[-1:] not in ("", "/")
            if following == "\n":
                i += 1
            elif following and (char == "`" or (not windows and (following in " \t'\"$;&|()<>#`\\"
                                                              or (following in "*?[]" and not mid_path)))):
                add(following, literal=True)
                i += 1
            else:
                add(char)
        elif char == "#" and word is None:
            end = source.find("\n", i)
            i = size if end < 0 else end
            continue
        elif char == "\n":
            end_command()
            # heredoc 본문은 셸이 읽을 때만 커맨드로 분석한다.
            for delimiter, owner in heredocs:
                body_start = cursor = i + 1
                while cursor < size:
                    end = source.find("\n", cursor)
                    end = size if end < 0 else end
                    if source[cursor:end].strip() == delimiter:
                        break
                    cursor = end + 1
                if depth and any(base_name(w.text) in SHELL_NAMES for w in owner.words):
                    inner = None if offset is None else offset + body_start
                    events += ["open", *parse(source[body_start:cursor], powershell, inner, parent, depth - 1), "close"]
                end = source.find("\n", cursor)
                i = size if end < 0 else end
            heredocs = []
        elif char.isspace():
            end_word()
        elif char in "<>":
            # `2>`, `*>`의 앞 숫자는 단어가 아니다.
            if word is not None and (word.text.isdigit() or word.text == "*"):
                word = None
            end_word()
            if source.startswith("<<<", i):
                target, i = "drop", i + 2
            elif source.startswith("<<", i):
                target, i = "heredoc", i + (2 if source.startswith("<<-", i) else 1)
            elif following == "(":
                open_group(")", True)
                i += 1
            elif following == "&":
                i += 1
                while i + 1 < size and (source[i + 1].isdigit() or source[i + 1] == "-"):
                    i += 1
            else:
                target = "input" if char == "<" else "drop"
                i += following == ">"
        elif char == "|":
            end_command(pipe=following != "|")
            i += following in ("|", "&")
        elif char == "&" and following == ">":
            end_word()
        elif char in ";&":
            end_command()
            i += following == char
        elif char == "(":
            argument = word is not None or bool(command.words)
            if word is not None and word.text == "@":
                word = None
            open_group(")", argument)
        elif char == ")":
            if stack and stack[-1][0] == ")":
                close_group()
            else:
                end_command()
        elif char in "{}":
            brace = re.compile(r"\{[^{}\s]*\}").match(source, i)
            if brace and brace[0] != "{}" and not BRACE.fullmatch(brace[0]) and word is None:
                brace = None
            if brace:
                for part in brace[0]:
                    add(part)
                i = brace.end()
                continue
            end_command()
        else:
            add(char)
        i += 1

    while stack:
        close_group()
    end_command()
    return nested(events, powershell, depth) if depth else events


# `bash -c '...'`, `cmd /c "..."`, `eval '...'`처럼 문자열로 전달한 스크립트의 커맨드를 그 커맨드 뒤에 추가한다.
def nested(events: list, powershell: bool, depth: int) -> list:
    out = []
    for command in events:
        out.append(command)
        if not isinstance(command, Command):
            continue
        words = command.words
        for index, word in enumerate(words[:-1]):
            name, script = base_name(word.text), None
            if name in ("eval", "iex", "invoke-expression"):
                script = words[index + 1]
            elif name in SHELL_NAMES:
                script = next((words[i + 1] for i in range(index + 1, len(words) - 1)
                               if re.fullmatch(r"-[a-z]*c|-command|//?c", words[i].text.lower())), None)
            else:
                continue
            if script and any(c.isspace() for c in script.text):
                exact = script.start is not None and script.end - script.start == len(script.text) + 2
                inner = parse(script.text, powershell or name in ("powershell", "pwsh"), script.start + 1 if exact else None,
                              command.parent, depth - 1)
                out += ["open", *inner, "close"]
            break
    return out


# 래퍼, 예약어와 대입을 건너뛴 커맨드 이름의 위치를 반환한다. 없으면 단어 수이다.
def program(words: list[Word]) -> int:
    index, wrapped = 0, False
    while index < len(words):
        text = words[index].text
        name = base_name(text)
        if name in WRAPPERS:
            wrapped = True
        elif wrapped and text in WRAPPER_VALUES:
            index += 1
        elif wrapped and (text.startswith(("-", "/")) or text.replace(".", "").isdigit() or text == "{}"):
            pass
        elif not (ASSIGNMENT.fullmatch(text) or text.startswith("$") or text == "="):
            break
        index += 1
    return index


# (커맨드 이름, 인자 목록)이다. 앞 커맨드가 검색 도구를 실행할 수 있으면 뒤의 검색 도구를 커맨드로 본다.
@lru_cache(maxsize=None)
def invocation(command: Command) -> tuple[str, list[Word]]:
    words = command.words
    index = program(words)
    if index >= len(words):
        return "", []
    name = base_name(words[index].text)
    if name not in SEARCH_TOOLS | QUIET | READERS:
        index = next((i for i in range(index + 1, len(words)) if base_name(words[i].text) in SEARCH_TOOLS), index)
        name = base_name(words[index].text)
    return name, words[index + 1:]


# 인자를 (옵션과 값 목록, 위치 인자 목록)으로 나눈다. 값이 없는 옵션의 값은 None이다.
# flags가 있으면 줄여 쓴 긴 옵션을 valued와 flags 중 하나뿐인 전체 이름으로 바꾼다.
def split_options(words: list[Word], valued: set[str], flags: set[str] = frozenset()) -> tuple[list[tuple[str, Word | None]], list[Word]]:
    options, rest, queue = [], [], list(words)

    # 단어의 앞 length 글자를 뺀 값을 반환한다.
    def tail(word: Word, length: int) -> Word:
        start = None if word.start is None else word.start + length
        return Word(word.text[length:], word.glob[length:], word.wild, word.quoted, start, word.end)

    while queue:
        word = queue.pop(0)
        text = word.text
        if text == "--":
            return options, rest + queue
        if not text.startswith("-") or text == "-":
            rest.append(word)
        elif text.startswith("--"):
            typed, assigned, _ = text.partition("=")
            names = [name for name in valued | flags if name.startswith(typed)] if flags and typed not in valued | flags else []
            key = names[0] if len(names) == 1 else typed
            value = tail(word, len(typed) + 1) if assigned else queue.pop(0) if key in valued and queue else None
            options.append((key, value))
        else:
            for position in range(1, len(text)):
                key = "-" + text[position]
                if key in valued:
                    value = tail(word, position + 1) if position + 1 < len(text) else queue.pop(0) if queue else None
                    options.append((key, value))
                    break
                options.append((key, None))
    return options, rest


# PowerShell 인자를 {매개변수 이름: 값 목록}과 위치 인자 목록으로 나눈다. 쉼표 배열은 값 여러 개이다.
def ps_options(words: list[Word]) -> tuple[dict[str, list[Word]], list[list[Word]]]:
    joined: list[list[Word]] = []
    pending = False
    for word in words:
        texts, globs = word.text.split(","), word.glob.split(",")
        if len(texts) != len(globs) or BRACE.search(word.glob):
            texts, globs = [word.text], [word.glob]
        parts = [Word(t, g, word.wild, word.quoted) for t, g in zip(texts, globs) if t]
        if pending or (word.text.startswith(",") and joined):
            joined[-1] += parts
        else:
            joined.append(parts)
        pending = word.text.endswith(",")
    options: dict[str, list[Word]] = {}
    rest, name = [], None
    for group in filter(None, joined):
        first = group[0].text
        if name:
            options.setdefault(name, []).extend(group)
            name = None
        elif first.startswith("-") and not group[0].quoted:
            key, _, value = first[1:].lower().partition(":")
            full = None if "recurse".startswith(key) else PS_ALIASES.get(key) or next((v for v in PS_VALUES if v.startswith(key)), None)
            if full and key:
                if value:
                    options.setdefault(full, []).append(Word(value, value, group[0].wild))
                else:
                    name = full
            else:
                options.setdefault(key, [])
        else:
            rest.append(group)
    return options, rest


# 중괄호 범위(`1..3`, `a..c`)를 펼친 목록이다. 범위가 아니면 중괄호 문자를 유지한다.
def brace_range(body: str) -> list[str]:
    found = BRACE_RANGE.fullmatch(body)
    if not found:
        return ["[{]" + body + "}"]
    numeric = found[1] is not None
    first, last = (int(found[1]), int(found[2])) if numeric else (ord(found[3]), ord(found[4]))
    step = int(found[5] or 1) or 1
    if abs(last - first) // step > MAX_RANGE:
        raise TimeUp
    values = range(first, last + 1, step) if first <= last else range(first, last - 1, -step)
    padded = numeric and any(re.match(r"-?0\d", part) for part in (found[1], found[2]))
    width = max(len(found[1]), len(found[2])) if padded else 0
    return [str(value).zfill(width) if numeric else chr(value) for value in values]


# 중괄호 묶음을 펼친 패턴을 내보낸다. shell이 False이면 범위를 펼치지 않는 rg glob으로 해석한다.
def braces(pattern: str, shell: bool = True):
    found = (BRACE if shell else RG_BRACE).search(pattern)
    if not found:
        yield pattern
        return
    for choice in found[1].split(",") if "," in found[1] or not shell else brace_range(found[1]):
        yield from braces(pattern[:found.start()] + choice + pattern[found.end():], shell)


# glob을 토큰 목록으로 나눈다. 와일드카드는 문자열, 문자 하나는 (부정 여부, 문자 범위 목록)이다.
# pathname이면 `**`는 경로 구간 전체일 때만 여러 폴더와 맞는다.
@lru_cache(maxsize=1024)
def glob_tokens(pattern: str, pathname: bool) -> list:
    pattern = CHARACTER_CLASS.sub(lambda m: CHARACTER_CLASSES.get(m[1], m[0]), pattern)
    tokens, i, size = [], 0, len(pattern)
    while i < size:
        char = pattern[i]
        if char == "*":
            end = i
            while end < size and pattern[end] == "*":
                end += 1
            folders = pathname and end - i == 2 and pattern[i - 1:i] in ("", "/") and pattern[end:end + 1] in ("", "/")
            tokens.append(("**/" if end < size else "**") if folders else "*")
            i = end + (folders and end < size)
            continue
        if char == "[":
            j = i + 1
            negated = pattern[j:j + 1] in ("!", "^") and j < size
            j += negated
            first, ranges = j, []
            while j < size and (pattern[j] != "]" or j == first):
                j += pattern[j] == "\\" and j + 1 < size
                ranged = pattern[j + 1:j + 2] == "-" and pattern[j + 2:j + 3] not in ("", "]")
                ranges.append((pattern[j], pattern[j + 2] if ranged else pattern[j]))
                j += 3 if ranged else 1
            if j < size:
                tokens.append((negated, tuple(ranges)))
                i = j + 1
                continue
        i += char == "\\" and i + 1 < size
        tokens.append((True, ()) if char == "?" else (False, ((pattern[i], pattern[i]),)))
        i += 1
    return tokens


# 문자열 전체가 glob과 맞으면 True이다. pathname이면 `*`, `?`와 대괄호는 `/`와 맞지 않는다.
# 도달할 수 있는 위치 집합만 갱신하므로 와일드카드가 많아도 처리 시간이 입력 길이에 비례한다.
def glob_matches(text: str, pattern: str, ignore_case: bool = False, pathname: bool = False) -> bool:
    if ignore_case:
        text, pattern = text.lower(), pattern.lower()
    size, reached = len(text), {0}
    for token in glob_tokens(pattern, pathname):
        if token == "**/":
            reached |= {i + 1 for i in range(min(reached), size) if text[i] == "/"}
        elif token == "**" or (token == "*" and not pathname):
            reached = set(range(min(reached), size + 1))
        elif token == "*":
            grown = set()
            for position in reached:
                while position not in grown:
                    grown.add(position)
                    if position < size and text[position] != "/":
                        position += 1
            reached = grown
        else:
            negated, ranges = token
            reached = {i + 1 for i in reached if i < size and any(low <= text[i] <= high for low, high in ranges) != negated
                       and (text[i] != "/" or not pathname or ranges == (("/", "/"),))}
        if not reached:
            return False
    return size in reached


# 읽을 이름으로 지정한 glob 중 하나와 맞으면 True이다. 대소문자를 구분하지 않고, 값을 모르는 변수는 맞는 것으로 본다.
def included(name: str, patterns) -> bool:
    return any("$" in pattern or glob_matches(name, pattern, True) for pattern in patterns)


# 옵션 값의 glob 목록이다. 따옴표 밖 중괄호는 셸이 펼친다.
def option_globs(value: Word) -> list[str]:
    return list(braces(value.text)) if value.wild else [value.text]


class Scope:
    def __init__(self, tool: str, roots: list[Word], reads: Callable[[str], bool] = lambda rel: True,
                 prunes: Callable[[str], bool] = lambda name: False, accepts: Callable[[str], bool] = lambda path: True,
                 glob: Callable[[str, str], bool | None] = lambda path, rel: None, honors_ignore: bool = False,
                 folder: str = ".", listing: list[list[str]] | None = None) -> None:
        self.tool = tool
        self.roots = roots
        self.reads = reads  # 루트 기준 상대 경로의 파일을 읽으면 True
        self.prunes = prunes  # 이름이 맞는 폴더에 들어가지 않으면 True
        self.accepts = accepts  # 직접 지정한 파일을 읽으면 True
        self.glob = glob  # (작업 위치 기준 경로, 루트 기준 경로)의 glob 판정이다. 맞는 glob이 없으면 None이다.
        self.honors_ignore = honors_ignore
        self.extensions: set[str] | None = None  # 파이프의 grep이 남기는 확장자
        self.folder = folder  # 작업 위치를 바꾸는 `git -C` 경로
        self.listing = listing  # 읽는 파일 목록을 출력하는 git 인자 목록


# grep -r의 (검색 범위, 파일 인자, 파일 인자 조건)이다. 재귀가 아니면 범위는 None이다.
def grep_scope(args: list[Word], recursive: bool = False) -> tuple[Scope | None, list[Word], Callable[[str], bool]]:
    options, rest = split_options(args, GREP_VALUES, GREP_FLAGS)
    keys = {key for key, _ in options}
    files = rest if PATTERN_OPTIONS & keys else rest[1:]
    recursive = recursive or bool(keys & {"-r", "-R", "--recursive", "--dereference-recursive"}) or any(
        key in ("-d", "--directories") and value and value.text == "recurse" for key, value in options)
    rules = [(key == "--include", pattern) for key, value in options if key in ("--include", "--exclude") and value
             for pattern in option_globs(value)]
    folders = [pattern.rstrip("/") for key, value in options if key == "--exclude-dir" and value for pattern in option_globs(value)]

    # 이름과 맞는 마지막 옵션이 `--include`이면 True, `--exclude`이면 False, 맞는 옵션이 없으면 default를 반환한다.
    def selected(name: str, default: bool) -> bool:
        return next((include for include, pattern in reversed(rules)
                     if (included(name, [pattern]) if include else glob_matches(name, pattern))), default)

    # 직접 지정한 파일 경로를 받아 제외 옵션과 맞지 않으면 True를 반환한다.
    def accepts(path: str) -> bool:
        return selected(os.path.basename(path), True)

    if not recursive:
        return None, files, accepts
    unmatched = not rules or not rules[0][0]
    return Scope("grep", files or [Word(".", ".")], lambda rel: selected(rel.split("/")[-1], unmatched),
                 lambda name: any(glob_matches(name, pattern) for pattern in folders), accepts), [], accepts


# git 경로 지정이 제외 표기(`:!`, `:^`, `:(exclude)`)이면 제외할 경로를 반환한다. 아니면 None이다.
def excluded_pathspec(text: str) -> str | None:
    found = re.match(r":(?:[!^]|\(exclude\))", text)
    return text[found.end():] if found else None


# git 하위 커맨드의 (이름, 인자, `-C` 경로)이다.
def git_command(args: list[Word]) -> tuple[str, list[Word], str]:
    folder, i = ".", 0
    while i < len(args) and args[i].text.startswith("-"):
        if args[i].text == "-C" and i + 1 < len(args):
            folder = os.path.join(folder, args[i + 1].text)
        i += 2 if args[i].text in GIT_GLOBAL_VALUES | {"-C"} else 1
    return (args[i].text, args[i + 1:], folder) if i < len(args) else ("", [], folder)


# `git grep`과 `git ls-files`가 읽거나 출력하는 범위이다. base는 작업 위치이며, 그 밖의 하위 커맨드이면 None이다.
def git_scope(args: list[Word], base: str) -> Scope | None:
    name, args, folder = git_command(args)
    if name not in ("grep", "ls-files"):
        return None
    cut = next((i for i, w in enumerate(args) if w.text == "--"), len(args))
    values, flags = (GIT_GREP_VALUES, GIT_GREP_FLAGS) if name == "grep" else (GIT_LIST_VALUES, {"--others", "--exclude-standard"})
    options, rest = split_options(args[:cut], values, flags)
    keys = {key for key, _ in options}
    if name == "grep" and not PATTERN_OPTIONS & keys:
        rest = rest[1:]
    paths = [w.text for w in args[cut + 1:]]

    # `--` 앞의 인자는 존재하는 경로나 경로 패턴이 아니면 커밋으로 본다. 값을 모르는 변수가 든 경로는 전체 경로로 넓힌다.
    positional = [w.text for w in rest]
    revisions = [] if name == "ls-files" else [
        text for text in positional if cut < len(args) or not (
            text.startswith(":") or any(c in text for c in "*?[$") or os.path.exists(os.path.join(base, folder, text)))]
    paths += [text for text in positional if text not in revisions]
    paths = [] if any("$" in path for path in paths) else paths
    if name == "grep" and "--no-index" in keys:
        return no_index_scope(paths, folder)

    untracked = bool(keys & {"--untracked", "-o", "--others"})
    ignored = ("--no-exclude-standard" in keys if name == "grep"
               else "--exclude-standard" not in keys or bool(keys & {"-i", "--ignored"}))
    listed = ["ls-files", "-z", "-c", *(["-o"] if untracked else []), *(["--exclude-standard"] if untracked and not ignored else [])]
    listing = [["ls-tree", "-r", "-z", "--name-only", revision] for revision in revisions] or [[*listed, "--", *paths]]
    return Scope("git", [], folder=folder, listing=listing)


# `git grep --no-index`의 검색 범위이다. 경로 패턴의 `*`는 폴더 경계도 넘는다.
def no_index_scope(paths: list[str], folder: str) -> Scope:
    excluded = [text for path in paths if (text := excluded_pathspec(path)) is not None]
    wanted = [path for path in paths if excluded_pathspec(path) is None]
    patterns = any(path.startswith(":") or any(c in path for c in "*?[") for path in wanted)

    # 작업 위치 기준 경로가 경로 지정과 맞으면 True를 반환한다.
    def covers(path: str, spec: str) -> bool:
        spec = os.path.normpath(spec).replace("\\", "/")
        return spec == "." or path == spec or path.startswith(spec + "/") or glob_matches(path, spec)

    # 제외한 경로와 지정하지 않은 경로에 False를 반환한다. 해석하지 않는 경로 표기는 맞는 것으로 본다.
    def judged(path: str, rel: str) -> bool:
        return not any(covers(path, spec) for spec in excluded) and (
            not patterns or any(spec.startswith(":") or covers(path.lower(), spec.lower()) for spec in wanted))
    roots = [Word(path, path) for path in wanted] if wanted and not patterns else [Word(".", ".")]
    return Scope("git", roots, glob=judged, folder=folder)


# git이 출력한 파일 경로 중 보안 문서를 하나 반환한다. 없으면 None이다. git이 실패하면 읽는 파일도 없다.
def listed_secret(scope: Scope, folder: str, patterns: list[str], candidate: re.Pattern) -> str | None:
    for arguments in scope.listing:
        done = subprocess.run(["git", "-C", folder, *arguments], capture_output=True, encoding="utf-8", errors="replace",
                              timeout=SEARCH_SECONDS, stdin=subprocess.DEVNULL)
        data = []
        for path in filter(None, done.stdout.split("\0")):
            full = norm(path, Path(folder))
            if (any(candidate.match(part) for part in full.split("/")) and keeps(scope, path) and is_secret(full, patterns)
                    and (arguments[0] == "ls-tree" or os.path.exists(full))):
                return path
            if arguments[0] != "ls-tree" and "-o" in arguments and keeps(scope, path) and data_file(full):
                data.append(path)
        # 미추적 목록에 섞인 git 무시 데이터 파일도 읽는 대상이다.
        ignored = ignored_paths(Path(folder), data) - {""} if data else set()
        if ignored:
            return sorted(ignored)[0]
    return None


# 파이프의 grep이 확장자를 제한하지 않거나 경로의 확장자를 남기면 True이다.
def keeps(scope: Scope, path: str) -> bool:
    return scope.extensions is None or path.rsplit(".", 1)[-1].lower() in scope.extensions


# rg glob 하나가 작업 위치 기준 경로 구간과 맞으면 True이다. 제외 glob은 검색 위치(start) 아래의 상위 폴더가 맞아도 True이다.
def rg_matches(parts: list[str], start: int, pattern: str, exclude: bool, ignore_case: bool) -> bool:
    folder_only = pattern.endswith("/")
    pattern = pattern.rstrip("/")
    anchored = "/" in pattern
    ends = range(start + 1, len(parts) + (0 if folder_only else 1)) if exclude else [len(parts)]
    return any(glob_matches("/".join(parts[:end]) if anchored else parts[end - 1], pattern.removeprefix("/"), ignore_case, True)
               for end in ends)


# rg의 검색 범위이다. `--files`는 목록을 출력할 때만 쓰므로 listing이 True이면 범위에 포함한다.
def rg_scope(args: list[Word], listing: bool) -> Scope | None:
    options, rest = split_options(args, RG_VALUES)
    keys = [key for key, _ in options]
    files_only = "--files" in keys
    if (files_only and not listing) or RG_INFO & set(keys):
        return None
    # 한 글자 옵션의 값은 `-g=값`으로도 쓴다.
    values = [(key, value.text.removeprefix("=") if len(key) == 2 else value.text) for key, value in options if value]
    level = keys.count("-u") + keys.count("--unrestricted")
    hidden = level > 1 or "--hidden" in keys or "-." in keys
    no_ignore = level > 0 or any(key.startswith("--no-ignore") and key not in ("--no-ignore-messages", "--no-ignore-files") for key in keys)
    globs = [(g, key == "--iglob" or "--glob-case-insensitive" in keys) for key, value in values if key in ("-g", "--glob", "--iglob")
             for g in braces(value, shell=False)]
    positive = any(not g.startswith("!") for g, _ in globs)

    # `--type-add`와 `--type-clear`로 바꾼 종류는 이름을 모르는 종류로 본다.
    changed = {value.partition(":")[0] for key, value in values if key in ("--type-add", "--type-clear")}
    kinds = [(key in ("-t", "--type"), None if value in changed else RG_TYPES.get(value)) for key, value in values
             if key in ("-t", "--type", "-T", "--type-not")]

    # 파일 이름의 종류를 선택하면 True, 제외하거나 선택하지 않으면 False, 종류 옵션이 없으면 None을 반환한다.
    def typed(name: str) -> bool | None:
        for select, names in reversed(kinds):
            if select if names is None else any(glob_matches(name, g, select) for g in names):
                return select
        return False if any(select for select, _ in kinds) else None

    # 루트 기준 경로를 받아 파일 종류와 숨김 조건에 따라 읽으면 True를 반환한다. 선택한 종류의 숨김 파일도 읽는다.
    def reads(rel: str) -> bool:
        kind = typed(rel.split("/")[-1])
        return kind is not False and (bool(kind) or hidden or not any(part.startswith(".") for part in rel.split("/")))

    # 작업 위치 기준 경로와 맞는 마지막 glob으로 판정한다. 포함 glob이 있으면 맞지 않는 파일은 False이다.
    def judged(path: str, rel: str) -> bool | None:
        parts, verdict = path.split("/"), None
        for pattern, ignore_case in globs:
            exclude = pattern.startswith("!")
            if rg_matches(parts, len(parts) - len(rel.split("/")), pattern.removeprefix("!"), exclude, ignore_case or not exclude):
                verdict = not exclude
        return False if verdict is None and positive else verdict
    roots = rest if PATTERN_OPTIONS & set(keys) or files_only else rest[1:]
    return Scope("rg", roots or [Word(".", ".")], reads, glob=judged, honors_ignore=not no_ignore and not positive)


# 작업 위치 기준 경로 중 rg가 무시 규칙으로 제외하는 경로 집합이다. rg는 추적 여부와 관계없이 규칙을 적용한다.
# `.ignore`와 `.rgignore`에 재포함(`!`) 규칙이 있으면 git 무시 규칙보다 우선하므로 제외하는 경로가 없는 것으로 본다.
def rg_ignored(folder: str, paths: list[str]) -> set[str]:
    parents = {parent for path in paths for parent in Path(os.path.normpath(os.path.join(folder, path))).parents}
    files = [parent / name for parent in parents for name in (".ignore", ".rgignore") if (parent / name).is_file()]
    if any(line.startswith("!") for file in files for line in file.read_text(encoding="utf-8", errors="replace").splitlines()):
        return set()
    ignored = ignored_paths(Path(folder), paths, tracked=True)
    for file in files:
        # 하위 폴더의 규칙 파일은 저장소 루트 기준으로 해석할 수 없어 적용하지 않는다.
        if (file.parent / ".git").exists():
            ignored |= ignored_paths(Path(folder), paths, tracked=True, rule_file=file)
    return ignored


# findstr의 검색 범위 목록과 파일 인자이다. `/s`는 파일 표기의 폴더 아래에서 파일 이름이 맞는 파일을 읽는다.
# findstr은 옵션을 `-`로도 받고, 따옴표와 관계없이 와일드카드를 직접 펼친다.
def findstr_scopes(args: list[Word]) -> tuple[list[Scope], list[Word]]:
    flags = [w.text for w in args if FINDSTR_OPTION.fullmatch(w.text)]
    rest = [Word(w.text, w.text.replace("[", "[[]"), any(c in w.text for c in "*?")) for w in args if not FINDSTR_OPTION.fullmatch(w.text)]
    if not any(re.match(r"(?:-|//?)[cgf]:", flag, re.I) for flag in flags):
        rest = rest[1:]
    if not any(FINDSTR_RECURSE.fullmatch(flag) for flag in flags):
        return [], rest
    scopes = []
    for spec in rest or [Word("*", "*")]:
        folder, _, name = spec.text.replace("\\", "/").rpartition("/")
        name = "*" if name == "*.*" else name
        scopes.append(Scope("other", [Word(folder or ".", folder or ".", any(c in folder for c in "*?"))],
                            lambda rel, name=name: included(rel.split("/")[-1], [name])))
    return scopes, []


# find 식을 괄호 밖의 `-o`와 쉼표로 나눈다.
def find_branches(words: list[Word]) -> list[list[Word]]:
    branches, depth = [[]], 0
    for word in words:
        depth += (word.text in ("(", "\\(")) - (word.text in (")", "\\)"))
        if word.text in FIND_OR and depth <= 0:
            branches.append([])
        else:
            branches[-1].append(word)
    return branches


# find 분기에서 (읽을 이름 glob 목록, 제외할 이름 단어 목록)을 반환한다.
# 이름으로 제한하지 않는 선택지(`-o`)나 부정한 괄호가 있으면 읽을 이름은 None이다.
def find_names(branch: list[Word]) -> tuple[list[str] | None, list[tuple[Word, bool]]]:
    texts = [w.text for w in branch]
    names, excluded, limited = [], [], False
    grouped = any(t in FIND_OR for t in texts)
    unclear = any(t in FIND_NOT and following in ("(", "\\(", *FIND_NOT) for t, following in zip(texts, texts[1:]))
    for index, text in enumerate(texts):
        if text in FIND_OR:
            unclear |= not limited
            limited = False
        value = branch[index + 1] if index + 1 < len(branch) else None
        if text not in ("-name", "-iname", "-regex", "-iregex") or not value:
            continue
        if index and texts[index - 1] in FIND_NOT:
            if text in ("-name", "-iname"):
                excluded.append((value, text == "-iname"))
        elif text in ("-name", "-iname"):
            names.append(value.text)
            limited = True
        elif found := FIND_EXTENSION.fullmatch(value.text):
            names += [f"*.{extension}" for extension in re.split(r"\\?\|", found[1] or found[2])]
            limited = True
    return (None if unclear or not limited else names), ([] if grouped or unclear else excluded)


# find의 (이름 제외 값 단어, -exec 대상, 범위)이다. 이름 조건만으로 `-prune`하고 다른 분기에 실행 동작이 있으면 그 이름은 제외 조건이다.
# 모든 실행 분기에 공통인 `!` 이름도 제외 조건이며, 폴더 이름에는 적용하지 않는다.
def find_parts(command: Command) -> tuple[list[Word], list[str], Scope]:
    _, args = invocation(command)
    while args and (args[0].text in ("-H", "-L", "-P", "-D") or args[0].text.startswith("-O")):
        args = args[2 if args[0].text == "-D" else 1:]
    count = next((i for i, w in enumerate(args) if w.text.startswith(("-", "!", "(", "\\"))), len(args))
    roots, tests = args[:count], args[count:]
    depths = [int(value.text) for w, value in zip(tests, tests[1:]) if w.text == "-maxdepth" and value.text.isdigit()]
    include, pruned, negated = [], [], []
    branches = find_branches(tests)
    # 실행 동작이 없으면 `-prune`한 경로도 출력한다.
    acts = any(w.text in FIND_ACTIONS for w in tests)
    for branch in branches:
        texts = [w.text for w in branch]
        if "-prune" in texts and acts and not FIND_ACTIONS & set(texts) and all(
                t in FIND_NAME_TOKENS or (i and texts[i - 1] in ("-name", "-iname")) for i, t in enumerate(texts)):
            pruned += [(branch[i + 1], t == "-iname") for i, t in enumerate(texts[:-1]) if t in ("-name", "-iname")]
            continue
        names, excluded = find_names(branch)
        include.append(None if "-prune" in texts else names)
        negated.append(excluded)
    common = set.intersection(*({(w.text, ignore) for w, ignore in group} for group in negated)) if negated else set()
    targets = [base_name(value.text) for w, value in zip(tests, tests[1:]) if w.text in FIND_RUNS]

    # 이름이 `-prune` 조건과 맞으면 True를 반환한다.
    def prunes(name: str) -> bool:
        return any(glob_matches(name, w.text, ignore) for w, ignore in pruned)

    # 루트 기준 경로를 받아 깊이와 이름 조건에 맞으면 True를 반환한다.
    def reads(rel: str) -> bool:
        name = rel.split("/")[-1]
        return ((not depths or rel.count("/") < max(depths)) and any(names is None or included(name, names) for names in include)
                and not prunes(name) and not any(glob_matches(name, text, ignore) for text, ignore in common))
    excluded = [w for w, _ in pruned] + [w for group in negated for w, ignore in group if (w.text, ignore) in common]
    return excluded, targets, Scope("other", roots or [Word(".", ".")], reads, prunes)


# 파이프에서 파일 이름을 거르는 grep이 남기는 확장자 집합이다. 확장자 조건이 없거나 이름을 바꾸는 커맨드가 있으면 None이다.
def piped_extensions(command: Command) -> set[str] | None:
    kept, step = None, command.next
    while step and not any(base_name(w.text) == "xargs" for w in step.words) and (
            not step.words or base_name(step.words[0].text) not in BLOCKS):
        name, args = invocation(step)
        if name in ("grep", "egrep"):
            options, rest = split_options(args, GREP_VALUES, GREP_FLAGS)
            keys = {key for key, _ in options}
            if len(rest) != 1 or not keys <= {"-E", "-P", "-i", "-v", "-a"}:
                return None
            found = GREP_EXTENSION.fullmatch(rest[0].text)
            if found and "-v" not in keys:
                extensions = set(re.split(r"\\?\|", (found[1] or found[2]).lower()))
                kept = extensions if kept is None else kept & extensions
        elif name not in ("sort", "uniq", "head", "tail"):
            return None
        step = step.next
    return kept


# 목록을 출력하는 커맨드의 결과를 파일 이름으로 받아 읽는 커맨드가 있으면 True이다. last_reader는 파일을 읽는 마지막 커맨드의 순서이다.
def consumed(command: Command, last_reader: int, ps_lister: bool, powershell: bool) -> bool:
    outer = command.parent
    if outer:
        name = invocation(outer)[0]
        if last_reader > command.order if name in BLOCKS else bool(name) and name not in NON_READERS:
            return True

    # 파이프 뒤의 커맨드를 차례로 확인하고, 지나간 커맨드에도 같은 판정을 기록한다.
    step, passed, reads = command.next, [], False
    while step:
        if ps_lister in step.piped:
            reads = step.piped[ps_lister]
            break
        passed.append(step)
        name = invocation(step)[0]
        if any(base_name(w.text) == "xargs" for w in step.words):
            reads = bool(name) and name not in NON_READERS
            break
        if base_name(step.words[0].text if step.words else "") in BLOCKS:
            reads = last_reader > step.order
            break
        if (name in PS_READ and (ps_lister or powershell or name != "gc")) or (powershell and name in ("cat", "type")):
            reads = True
            break
        step = step.next
    for step in passed:
        step.piped[ps_lister] = reads
    return reads


# 목록 커맨드(gci, ls, dir)의 재귀 범위 목록이다. 재귀가 아니면 빈 목록이다.
def list_scopes(args: list[Word], powershell_style: bool) -> list[Scope]:
    if not powershell_style:
        options, rest = split_options(args, set())
        recursive = any(key in ("-R", "--recursive") for key, _ in options)
        return [Scope("other", rest or [Word(".", ".")])] if recursive else []
    options, rest = ps_options(args)
    if "depth" not in options and not any(key and ("recurse".startswith(key) or key == "s") for key in options):
        return []
    paths = options.get("path", []) + options.get("literalpath", []) or (rest[0] if rest else [])
    filters = [w.text for w in options.get("filter", [])] + [w.text for group in rest[1:] for w in group]
    conditions = [[w.text for w in options.get("include", [])], ["*" if text == "*.*" else text for text in filters]]
    exclude = [w.text for w in options.get("exclude", [])]

    # 루트 기준 경로를 받아 이름 조건을 모두 충족하면 True를 반환한다. leaf는 경로 끝에 지정한 이름 패턴이다.
    def reads(rel: str, leaf: str = "*") -> bool:
        name = rel.split("/")[-1]
        return (all(not names or included(name, names) for names in conditions) and included(name, [leaf])
                and not any(glob_matches(name, pattern, True) for pattern in exclude))
    scopes = [Scope("ps", paths or [Word(".", ".")], reads)]
    # 재귀 목록은 경로 끝의 와일드카드를 하위 폴더의 이름에도 적용한다.
    for word in paths:
        folder, _, leaf = word.text.replace("\\", "/").rpartition("/")
        if any(c in leaf for c in "*?["):
            root = Word(folder or ".", folder or ".", any(c in folder for c in "*?["))
            scopes.append(Scope("ps", [root], lambda rel, leaf=leaf: reads(rel, leaf)))
    return scopes


# base를 작업 위치, last_reader를 파일을 읽는 마지막 커맨드의 순서로 두고 커맨드 하나가 읽는 (폴더 범위 목록, 파일 인자 목록, 파일 인자 조건, 숨김 파일 포함 여부, 도구 종류)이다.
def read_targets(command: Command, last_reader: int, powershell: bool, base: str):
    name, args = invocation(command)
    scopes, files, accept, hidden, tool, listed = [], [], None, powershell, "other", False
    if name in GREP:
        scope, files, accept = grep_scope(args, name == "rgrep")
        scopes, tool = [scope] if scope else [], "grep"
    elif name == "git":
        scope = git_scope(args, base)
        listed = git_command(args)[0] == "ls-files"
        if scope and (not listed or consumed(command, last_reader, False, powershell)):
            scopes = [scope]
    elif name == "rg":
        listed = any(w.text == "--files" for w in args)
        scope = rg_scope(args, listed and consumed(command, last_reader, False, powershell))
        scopes, tool = [scope] if scope else [], "rg"
    elif name == "findstr":
        scopes, files = findstr_scopes(args)
        hidden = True
    elif name == "find":
        _, targets, scope = find_parts(command)
        runs = any(t not in NON_READERS for t in targets)
        listed = not runs
        if runs or consumed(command, last_reader, False, powershell):
            scopes = [scope]
    elif name in PS_LIST or name in ("ls", "dir", "echo", "printf", "write-output"):
        ps_lister = name in PS_LIST
        if consumed(command, last_reader, ps_lister, powershell):
            if name in PS_LIST | {"ls", "dir"}:
                hidden = ps_lister or powershell or bool(command.next and invocation(command.next)[0] in PS_READ)
                scopes, tool = list_scopes(args, hidden), "ps" if hidden else "other"
            else:
                files = [w for w in args if not w.text.startswith("-")]
    elif name in PS_READ:
        options, rest = ps_options(args)
        if name in ("select-string", "sls") and "pattern" not in options:
            rest = rest[1:]
        files = [w for group in rest for w in group] + options.get("path", []) + options.get("literalpath", [])
        include = [w.text for w in options.get("include", [])]
        exclude = [w.text for w in options.get("exclude", [])]
        accept = lambda path: (not include or included(os.path.basename(path), include)) \
            and not any(glob_matches(os.path.basename(path), pattern, True) for pattern in exclude)
        hidden, tool = True, "ps"
    elif name and name not in NON_READERS:
        files = [w for w in args if not w.text.startswith("-")]
        hidden = powershell or name == "type"
    if listed:
        for scope in scopes:
            scope.extensions = piped_extensions(command)
    files = files + command.inputs
    return scopes, files, accept, hidden, tool


# PowerShell 대입값이 절대 경로나 변수로 시작하고 치환 결과를 포함하지 않으면 True를 반환한다.
def path_value(text: str) -> bool:
    return bool(PATH_START.match(text)) and "$" not in VARIABLE.sub("", text)


# 커맨드에서 대입한 변수와 for 반복 변수의 값 목록을 이름별로 반환한다. 식으로 대입한 값은 None이다.
def variables(commands: list[Command]) -> dict[str, list]:
    values: dict[str, list] = {}
    for command in commands:
        words = command.words
        while words and words[0].text in ("do", "then", "else", "!"):
            words = words[1:]
        if not words:
            continue
        first = words[0].text
        if first == "for" and len(words) > 2 and words[2].text == "in":
            values.setdefault(words[1].text, []).extend(w.text for w in words[3:])
        elif first.startswith("$") and len(words) > 1 and words[1].text == "=":
            known = len(words) == 3 and (words[2].quoted and "$" not in words[2].text or path_value(words[2].text))
            values.setdefault(first[1:], []).append(words[2].text if known else None)
        else:
            for word in words:
                found = ASSIGNMENT.fullmatch(word.text)
                if found:
                    # `$d=...`는 PowerShell 식이므로 따옴표 안에 와일드카드가 있는 값과 경로 값만 안다.
                    known = not word.text.startswith("$") or (len(words) == 1 and (word.glob != word.text or path_value(found[2])))
                    values.setdefault(found[1], []).append(found[2] if known else None)
                elif word.text not in ("export", "declare", "local", "readonly", "set"):
                    break
    return values


# 변수를 값으로 바꾼 경로 표기를 내보낸다. 값을 알 수 없는 변수는 그대로 남긴다.
def resolved(token: str, values: dict[str, list], depth: int = 3):
    found = VARIABLE.search(token)
    name = found and (found[1] or found[2] or found[3])
    options = []
    if name and name != "_":
        options = values.get(name) or ([os.environ[name]] if name in os.environ else [])
    if not options or None in options or not depth:
        yield token
        return
    for value in options:
        yield from resolved(token[:found.start()] + value + token[found.end():], values, depth - 1)


# 대입한 값이 뒤의 커맨드에서 유효하지 않은 변수 이름을 반환한다.
# 커맨드 앞에 붙여 그 커맨드에만 적용한 대입과 값을 지우거나 새로 읽는 커맨드의 인자이다.
def changed_names(commands: list[Command]) -> set[str]:
    names = set()
    for command in commands:
        words = command.words
        index = program(words)
        if index < len(words):
            names |= {found[1] for word in words[:index] if (found := ASSIGNMENT.fullmatch(word.text))}
            if base_name(words[index].text) in VARIABLE_CHANGERS:
                names |= {word.text for word in words[index + 1:]}
    return names


# 커맨드 안에서 다시 대입한 변수 이름을 소문자로 반환한다. 커맨드 하나에만 적용한 대입은 제외한다.
def assigned_names(command: str, powershell: bool = False) -> set[str]:
    commands = [item for item in parse(command, powershell) if isinstance(item, Command)]
    return {name.lower().removeprefix("env:") for name in variables(commands).keys() - changed_names(commands)}


# 임시 폴더 안에 새 경로를 생성하는 mktemp 치환을 임시 폴더 아래 경로로 바꾼다. 템플릿은 임시 폴더 바로 아래 경로만 해당한다.
def with_temp_paths(command: str) -> str:
    if "mktemp" not in command:
        return command
    import tempfile
    temp = tempfile.gettempdir().replace("\\", "/")
    args = r"(?:\s+(?:-[dqu]+|(?:/tmp|" + re.escape(temp) + r")/[\w.-]+))*\s*"
    return re.sub(rf"\$\(\s*mktemp{args}\)|`mktemp{args}`", lambda _: temp + "/mktemp", command)


# 작업 위치 변경 커맨드의 변수를 앞에서 대입한 값이나 환경 변수 값으로 바꾼 커맨드를 반환한다.
# 값이 하나로 정해지지 않는 변수와 이동할 때마다 바뀌는 `$PWD`, `$OLDPWD`는 그대로 둔다.
def with_known_moves(command: str, powershell: bool = False) -> str:
    command = with_temp_paths(command)
    before, spans = [], {}
    for item in parse(command, powershell):
        if not isinstance(item, Command):
            continue
        index = program(item.words)
        if index < len(item.words) and base_name(item.words[index].text) in MOVES:
            for word in item.words[index + 1:]:
                if word.start is None or not VARIABLE.search(word.text):
                    continue
                unknown = dict.fromkeys({"PWD", "OLDPWD", *changed_names(before)}, [None])
                paths = list(resolved(word.text, {**variables(before), **unknown}))
                if len(paths) == 1 and not re.search(r"[$%`\"\n]", paths[0]):
                    path = paths[0].replace("\\", "/")
                    spans[word.start, word.end] = path if re.fullmatch(r"[\w./:~-]+", path) else f'"{path}"'
        before.append(item)

    # 앞 위치가 바뀌지 않도록 뒤에서부터 바꾼다.
    for (start, end), path in sorted(spans.items(), reverse=True):
        command = command[:start] + path + command[end:]
    return command


# 패턴과 맞는 경로를 내보낸다. 기준 폴더와 폴더 이름의 대괄호는 글자 그대로인 경우도 포함한다.
# recursive이면 `**`가 하위 폴더 전체와 맞는다.
def expand(token: str, base: str, hidden: bool, recursive: bool = False):
    root = norm(".", Path(base))
    for pattern in braces(token):
        # 셸의 부정 대괄호와 문자 클래스를 glob 모듈의 표기로 바꾼다.
        pattern = CHARACTER_CLASS.sub(lambda m: CHARACTER_CLASSES.get(m[1], m[0]), pattern).replace("[^", "[!")
        path = norm(pattern, Path(base))
        if os.path.exists(path):
            yield path
        if not any(c in pattern for c in "*?["):
            continue
        # 상대 패턴의 기준 폴더 부분은 패턴으로 해석하지 않는다.
        if path.startswith(root + "/"):
            path = glob.escape(root) + path[len(root):]
        for variant in dict.fromkeys((path, re.sub(r"\[(\w+)\]", r"[[]\1]", path))):
            yield from glob.iglob(variant, include_hidden=hidden, recursive=recursive)


class TimeUp(Exception):
    pass


# 폴더 안이나 파일 자체의 보안 문서를 (절대 경로, 폴더 기준 상대 경로)로 내보낸다. 검색 범위가 제외하는 폴더에는 들어가지 않는다.
def secrets_in(folder: str, scope: Scope, patterns: list[str], candidate: re.Pattern, viewing: bool, check):
    skipped = {".git", "node_modules"} if scope.honors_ignore else {".git"}
    if os.path.isfile(folder):
        if is_secret(norm(folder, Path(".")), patterns) or ignored_secret(folder, viewing):
            yield folder, ""
        return
    secret_folder = is_secret(folder + "/", patterns)
    data = {}  # 이름 목록 밖의 데이터 파일은 저장소별로 모아 git 무시 여부를 한 번에 판정한다.
    repos = [folder]
    # git 무시 규칙을 따르는 검색은 시작 폴더가 무시 대상일 때만 무시 파일을 읽는다.
    reads_ignored = not scope.honors_ignore or git_ignored(Path(os.path.realpath(folder)))
    for current, folders, files in os.walk(folder):
        check()
        if ".git" in folders or ".git" in files:
            repos.append(current)
        folders[:] = [name for name in folders if name not in skipped and not scope.prunes(name)]
        inside_secret = secret_folder or any(candidate.match(part) for part in norm(current, Path(".")).split("/"))
        for name in files:
            if inside_secret or candidate.match(os.path.normcase(name)):
                check()
                path = os.path.join(current, name)
                if is_secret(norm(path, Path(".")), patterns):
                    yield path, os.path.relpath(path, folder).replace("\\", "/")
                    continue
            if reads_ignored and data_file(os.path.join(current, name), viewing):
                path = os.path.join(current, name)
                repo = next(r for r in reversed(repos) if path.startswith(os.path.join(r, "")))
                data.setdefault(repo, []).append(os.path.relpath(path, repo).replace("\\", "/"))
    for repo, names in data.items():
        check()
        for rel in ignored_paths(Path(repo), names) - {""}:
            path = os.path.join(repo, rel)
            yield path, os.path.relpath(path, folder).replace("\\", "/")


# 기준 폴더에서 본 상대 경로이다. 드라이브가 달라 만들 수 없으면 경로를 그대로 반환한다.
def shown(path: str, base: str) -> str:
    try:
        path = os.path.relpath(path, base)
    except ValueError:
        pass
    return path.replace("\\", "/")


# 첫 인자가 검색어나 스크립트인 커맨드이다.
TEXT_FIRST = {"grep", "egrep", "fgrep", "rg", "findstr", "select-string", "sls", "sed", "awk"}


# 커맨드 인자(인라인 코드 안의 따옴표 문자열 포함)가 가리키는 git 무시 데이터 파일 표기를 반환한다. 없으면 None이다.
# 상대 경로는 앞선 작업 위치 변경을 반영하고, 검색어와 커밋 메시지는 경로로 보지 않는다.
def ignored_argument(command: str, start: str, powershell: bool, viewing: bool = False) -> str | None:
    # 문자열 안의 현재 위치 식은 `$PWD`로 바꿔 해석한다.
    command = re.sub(r"\$\(\s*(?:\$PWD(?:\.Path)?|Get-Location|gl|pwd)\s*\)", "$PWD", command, flags=re.IGNORECASE)
    events = parse(command, powershell)
    base, groups, pushed, previous = start, [], [], start
    for event in events:
        if event == "open":
            groups.append(base)
            continue
        if event == "close":
            base = groups.pop()
            continue
        # `$PWD`와 `~+`는 그 시점의 작업 위치이다.
        here = str(base).replace("\\", "/")
        before = str(previous).replace("\\", "/")
        words = [re.sub(r"\$\{?OLDPWD\}?|^~-", lambda _: before, word.text) for word in event.words]
        words = [re.sub(r"\$\{?PWD\}?|^~\+", lambda _: here, text, flags=re.IGNORECASE if powershell else 0) for text in words]
        index = program(event.words)
        name = base_name(event.words[index].text) if index < len(event.words) else ""
        if name in ("popd", "pop-location"):
            base = pushed.pop() if pushed else base
            continue
        if name in MOVES:
            moves = cd_targets(event.raw, Path(base), nested=False)
            if name in ("pushd", "push-location"):
                pushed.append(base)
            previous, base = base, (moves[-1][1] if moves else None) or base
            continue
        texts = words[index + 1:]
        # 화면에 출력하는 문자열, 커밋 메시지와 이력 검색어는 파일 경로가 아니다.
        if name in ("echo", "printf", "write-output", "write-host") or (name == "git" and {"commit", "log", "tag"} & set(texts[:3])):
            continue
        if name in TEXT_FIRST or (name == "git" and "grep" in texts):
            # 값을 받는 옵션과 그 값을 건너뛴 첫 인자, `-Pattern` 값이 검색어이다.
            valued = {"-a", "-b", "-c", "-m", "-t", "-g", "-e", "--type", "--glob", "-path"}
            skip = next((i for i, text in enumerate(texts) if not text.startswith("-") and text != "grep"
                         and not (i and texts[i - 1].lower() in valued)), None)
            lowered = [text.lower() for text in texts]
            if "-pattern" in lowered:
                skip = lowered.index("-pattern") + 1
            texts = [text for i, text in enumerate(texts) if i != skip]
        # 괄호 안의 값은 커맨드 이름 자리나 대입문으로 보이는 앞 단어에 온다.
        for token in [*words[:index + 1], *texts]:
            quoted = [t for q in "'\"`" for t in re.findall(f"{q}([^{q}\r\n]+){q}", token)]
            for text in (token, token.partition("=")[2], *quoted):
                if data_file(text) and any(ignored_secret(norm(text, Path(at)), viewing) for at in {str(base), str(start)}):
                    return text
    return None


# 커맨드 목록을 실행 순서로 따라가며 읽는 보안 문서를 (경로, 도구 종류)로 반환한다. 없으면 None이다.
def find_secret(events: list, start: str, patterns: list[str], powershell: bool, viewing: bool, check):
    commands = [e for e in events if isinstance(e, Command)]
    for order, command in enumerate(commands):
        command.order = order
    last_reader = max((c.order for c in commands if invocation(c)[0] in READERS), default=-1)
    values = variables(commands)
    # 규칙의 마지막 이름과 맞는 파일과 폴더만 전체 경로 판정 대상으로 선별한다.
    tails = {p.rstrip("/").removesuffix("/**").split("/")[-1] for p in patterns if not p.startswith("!")}
    candidate = re.compile("|".join(fnmatch.translate(os.path.normcase(t)) for t in tails if t.strip("*")) or r"(?!)")
    shell_options = {w.text for c in commands for w in c.words}
    dotted, recursive = bool(DOT_OPTIONS & shell_options), RECURSIVE_OPTION in shell_options
    base, groups, pushed = start, [], []
    for command in events:
        if command == "open":
            groups.append(base)
            continue
        if command == "close":
            base = groups.pop()
            continue

        # 앞선 작업 위치 변경을 뒤 커맨드의 기준 경로에 반영한다.
        index = program(command.words)
        name = base_name(command.words[index].text) if index < len(command.words) else ""
        if name in ("popd", "pop-location"):
            base = pushed.pop() if pushed else base
            continue
        moves = cd_targets(command.raw, Path(base), nested=False) if name in MOVES else []
        if moves:
            if name in ("pushd", "push-location"):
                pushed.append(base)
            base = moves[-1][1] or base
            continue

        scopes, files, accept, hidden, tool = read_targets(command, last_reader, powershell, base)
        dots = hidden or dotted

        # 와일드카드로 지정한 파일을 확인한다.
        for word in files:
            for token in resolved(word.glob, values):
                wild = word.wild or (token != word.glob and any(c in token for c in "*?[{"))
                if wild:
                    check()
                if VARIABLE.search(token):
                    if wild:
                        return token + "/", tool
                    continue
                data = {}  # git 무시 여부는 폴더마다 한 번에 판정한다.
                for path in expand(token.replace("*.*", "*") if hidden else token, base, dots, recursive):
                    if wild:
                        check()
                    full = norm(path, Path(base))
                    if accept and not accept(full):
                        continue
                    if any(candidate.match(part) for part in full.split("/")) and is_secret(full, patterns):
                        return path, tool
                    real = os.path.realpath(os.path.join(base, path))
                    if data_file(real, viewing) and os.path.isfile(real):
                        data.setdefault(os.path.dirname(real), {})[os.path.basename(real)] = path
                for parent, names in data.items():
                    if wild:
                        check()
                    for hit in ignored_paths(Path(parent), list(names)) - {""}:
                        return names[hit], tool

        # 검색 위치마다 읽는 보안 문서를 확인한다. git 무시 여부는 검색마다 한 번에 판정한다.
        for scope in scopes:
            if "$" in scope.folder:
                return scope.folder + "/", scope.tool
            folder, found = norm(scope.folder, Path(base)), []
            if scope.listing:
                if any("$" in argument for arguments in scope.listing for argument in arguments):
                    return folder + "/", scope.tool
                path = listed_secret(scope, folder, patterns, candidate)
                if path:
                    return path, scope.tool
            for word in scope.roots:
                for token in resolved(word.glob if word.wild else word.text, values):
                    check()
                    if "$" in token:
                        return token + "/", scope.tool
                    for root in expand(token, folder, dots, recursive):
                        check()
                        for path, rel in secrets_in(root, scope, patterns, candidate, viewing, check):
                            path = shown(path, folder)
                            verdict = scope.glob(path, rel) if rel else scope.accepts(path)
                            if verdict is False or not keeps(scope, path) or not (verdict or scope.reads(rel)):
                                continue
                            if not scope.honors_ignore:
                                return path, scope.tool
                            found.append((path, rel, shown(root, folder)))
            if found:
                # rg는 직접 지정한 파일과 무시된 폴더를 직접 지정한 검색의 파일을 읽는다.
                ignored = rg_ignored(folder, list(dict.fromkeys(p for path, rel, root in found if rel for p in (path, root))))
                # 저장소 루트(`.`)는 git이 무시 대상으로 답할 수 있어 저장소 밖 기준으로 다시 확인한다.
                whole = "." in ignored and git_ignored(Path(os.path.realpath(folder)))
                path = next((path for path, rel, root in found
                             if not rel or (root in ignored and (root != "." or whole)) or path not in ignored), None)
                if path:
                    return path, scope.tool
    return None


# 커맨드의 와일드카드나 폴더 전체 검색이 읽는 보안 문서를 (경로, 도구 종류)로 반환한다. 없으면 None이다.
# 분석과 파일 탐색 전체에 제한 시간 하나를 적용하고, 넘기거나 검사 오류가 나면 시작 위치를 `/`로 끝나는 표기로 반환한다.
def searched_secret(command: str, start: str, patterns: list[str], powershell: bool = False, viewing: bool = False):
    deadline, result = time.monotonic() + SEARCH_SECONDS, []
    wide = (start.rstrip("/\\") + "/", "other")

    # 제한 시간을 넘기면 TimeUp을 발생시킨다. 입력과 반환값은 없다.
    def check() -> None:
        if time.monotonic() > deadline:
            raise TimeUp

    # 판정 결과를 result에 추가한다. 제한 시간 초과와 검사 오류는 확인할 수 없는 검색으로 처리한다. 입력과 반환값은 없다.
    def work() -> None:
        try:
            result.append(find_secret(parse(command, powershell), start, patterns, powershell, viewing, check))
        except Exception:
            result.append(wide)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(max(SEARCH_SECONDS, 0) + 0.2)
    return result[0] if result else wide


# 검색에서 제외하는 이름(grep, rg의 제외 옵션, git grep의 제외 경로와 find의 제외 이름)을 공백으로 바꾼 커맨드를 반환한다.
# 그 이름의 파일은 읽지 않으므로 커맨드 문자열의 보안 파일 판정에서 뺀다. 단어 하나를 벗어나는 문자열은 지우지 않는다.
def visible_command(command: str, powershell: bool = False) -> str:
    spans = []
    for item in parse(command, powershell):
        if not isinstance(item, Command):
            continue
        name, args = invocation(item)
        # 커맨드 위치의 검색 도구만 제외 옵션으로 해석한다. 다른 커맨드의 인자는 그대로 읽을 수 있다.
        index = program(item.words)
        if index >= len(item.words) or base_name(item.words[index].text) != name:
            continue
        values: list[Word] = []
        if name in GREP:
            values = [v for k, v in split_options(args, GREP_VALUES, GREP_FLAGS)[0] if k in ("--exclude", "--exclude-dir") and v]
        elif name == "rg":
            values = [v for k, v in split_options(args, RG_VALUES)[0]
                      if k in ("-g", "--glob", "--iglob") and v and v.text.startswith(("!", "=!"))]
        elif name == "git":
            values = [w for w in args if git_command(args)[0] == "grep" and excluded_pathspec(w.text) is not None]
        elif name == "find":
            values = find_parts(item)[0]
        spans += [(v.start, v.end) for v in values if v.start is not None and BLANKABLE.fullmatch(command[v.start:v.end])]
    for start, end in spans:
        command = command[:start] + " " * (end - start) + command[end:]
    return command
