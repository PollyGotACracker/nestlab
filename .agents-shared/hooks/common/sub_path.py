"""경로를 판정한다.

입력: hook 입력 dict, runner 이름
반환: 
- check_paths는 deny 사유 문자열 또는 통과 시 None
- 사유 문구의 `{token}`에 경로 토큰이 들어간다.
한계: 
- 대상은 Bash와 PowerShell 커맨드의 경로 토큰, 작업 위치 변경 경로(cd류 커맨드, Codex workdir)와 커맨드 전체 문자열의 보안 파일 패턴, Read, Grep, Glob 경로, apply_patch 대상이다.
- 셸 -c 스크립트 안에서 작업 위치를 바꾼 뒤의 상대 경로는 바깥 커맨드의 작업 위치 기준으로 판정한다.
- 와일드카드와 폴더 전체 검색이 읽는 보안 문서는 sub_search가 찾는다.
- 경로를 조립해 여는 스크립트는 막지 못한다."""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from sub_call import WORKTREE_LINE, refute_mode
from sub_paths import (BUNDLE, CLAUDE_HOME_NAME, CLAUDE_SETTINGS_EXAMPLE, CODEX_HOME_NAME, GENERATED_SETTINGS, INCIDENT_DIR,
                       LOCAL_SETTINGS as LOCAL_SETTINGS_FILE, ROOT, SKILL_DIR, TASK_REL, WIKI_SKILL as WIKI_SKILL_FILE)
from sub_write import (QUOTED, REASON_CD, REDIRECT, RETRY, SHELLS, bash_command, is_write_bash, scripts, targets,
                       without_heredoc)
from sub_docs import TOKEN, project_root
from sub_role import first_prompt, main_session, resolve_role
from sub_session import agent_transcript

HOME = Path.home()
GLOBAL = (HOME / CLAUDE_HOME_NAME, HOME / CODEX_HOME_NAME)
# 설치본을 조회하는 커맨드와 조회 커맨드끼리의 파이프
READ_STAGE = (r"\s*(?:cat|head|tail|ls|wc|grep|diff|type|get-content|get-item|get-childitem|test-path|select-string)(?=\s|$)"
              r"[^;&|\x60<>\n()]*(?:2>\s*(?:/dev/null|\$null)\s*)?")
READ_BUNDLE = re.compile(rf"{READ_STAGE}(?:\|{READ_STAGE})*", re.I)
# 설치 도구가 생성한 설정 원본의 접근을 허용하는 조회 커맨드. 파일에 쓰는 옵션이 있는 커맨드는 VIEW_STAGE에 허용할 인자를 따로 지정한다.
VIEW_NAMES = (r"cat|head|tail|ls|dir|wc|stat|grep|rg|findstr|diff|cmp|jq|cut|tr|type|echo|true|cd|get-content|gc|get-item|gi|get-childitem|gci"
              r"|test-path|select-string|sls|select-object|measure-object|git (?:status|ls-files|check-ignore)")
# 변수, 치환, 블록과 파일 리다이렉트를 제외한 인자
VIEW_ARGS = (r"(?=\s|$)(?:" r"'[^'\r\n]*'" r'|"(?:[^"$\x60\\\r\n]|\\[^"$\x60\r\n])*"' r"|\\(?!['\"\r\n])" r"|[^;&|\x60<>(){}$'\"\\\r\n]"
             r"|2>(?:&1|\s*/dev/null|\s*\$null)(?=[\s;|&]|$))*")
VIEW_STAGE = (rf"\s*(?:(?:{VIEW_NAMES}){VIEW_ARGS}" r"|(?:sort|uniq)(?: +-[bcdfghinrsuv]+)* *"
              r"|sed +-n +(?:[\d,]+p|'[\d,$]+p'|\"[\d,]+p\")"
              r"(?: +(?:'[\w./~:*][^'\r\n]*'|\"[\w./~:*][^\"$\x60\\\r\n]*\"|[\w./~:*][^\s;&|\x60<>(){}$'\"]*))* *)")
VIEW = re.compile(rf"{VIEW_STAGE}(?:(?:&&|\|\||[;|]|\r?\n){VIEW_STAGE})*", re.I)
# rg가 다른 프로그램을 실행하는 옵션과 PowerShell의 `--%`, PowerShell이 따옴표로 해석하는 문자
VIEW_ESCAPE = re.compile(r"--(?:pre(?!tty)|hostname-bin|%)|[\u2018-\u201f]")
SETTINGS = HOME / CLAUDE_HOME_NAME / "settings.json"
LOCAL_SETTINGS = LOCAL_SETTINGS_FILE
WIKI_SKILL = WIKI_SKILL_FILE
SKILLS = SKILL_DIR
INCIDENT = INCIDENT_DIR
READ_RULE = re.compile(r"^Read\((.+)\)$")
SPLIT = re.compile(r"[\s;&|<>()=]+")
GIT_BASH = re.compile(r"^/([a-zA-Z])/")
DRIVE = re.compile(r"^[a-zA-Z]:")
ESCAPE = re.compile(r"\\[ntr0abfv\\]")
REGEX_ESCAPE = re.compile(r"\\[.^$*+?()\[\]{}|]")
OPTION_ARG = re.compile(r"/{1,2}[A-Za-z?]{1,2}:?|//[A-Za-z]{3,}:?")
PATTERN_CMDS = {"grep", "rg", "sed", "awk"}
SHELL_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{"}
HOME_RULE = "~/"
# 홈 폴더와 그 아래 설정 폴더를 가리키는 환경 변수. PATH처럼 콜론으로 이은 경로 목록은 제외한다.
HOME_VAR = re.compile(r"(?:\$\{?(?:env:)?|%)(home|userprofile|appdata|localappdata)[}%]?(?=(?:[/\\][^:]*)?$)", re.I)
HOME_TAILS = {"appdata": "/AppData/Roaming", "localappdata": "/AppData/Local"}
PRINTERS = {"echo", "printf", "write-output", "write-host"}


# 사용자 설정 deny 목록에서 Read 규칙의 경로 패턴을 읽는다. `!`로 시작하는 예외 패턴도 포함한다.
# 사용자 설정이 유효하지 않으면 설정 원본을 읽고, 둘 다 유효하지 않으면 None을 반환한다.
def secret_patterns() -> list[str] | None:
    for settings in (SETTINGS, CLAUDE_SETTINGS_EXAMPLE):
        try:
            deny = json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not isinstance(deny, list) or not all(isinstance(rule, str) for rule in deny):
            continue
        return [m.group(1) for rule in deny if (m := READ_RULE.match(rule))]
    return None


# git이 무시하는 설정 및 데이터 파일은 어느 저장소에서든 보안 문서로 본다.
# 의존 패키지와 빌드 결과 폴더, 설치 도구가 생성한 설정 원본의 조회는 제외한다.
IGNORED_SECRET_SUFFIXES = (".json", ".jsonl", ".toml", ".yaml", ".yml", ".ini", ".conf", ".txt", ".csv", ".sqlite", ".sqlite3", ".db",
                           ".bak")
GENERATED_DIRS = {"node_modules", ".venv", "venv", "dist", "build", "__pycache__", ".next"}


# 절대 경로가 설치 도구가 생성한 설정 원본이면 True이다. 상대 경로와 링크를 거쳐 다른 파일을 가리키는 경로는 False이다.
def generated_setting(path: str) -> bool:
    given = norm(path, Path("."))
    return given in map(folded, GENERATED_SETTINGS) and norm(os.path.realpath(path), Path(".")) == given


# 파일을 바꾸거나 다른 프로그램을 실행하지 않는 조회 커맨드로만 이루어진 커맨드이면 True이다.
def views_only(command: str) -> bool:
    return bool(VIEW.fullmatch(command.strip(" \t\r\n;"))) and not VIEW_ESCAPE.search(re.sub(r"['\"\\]", "", command))


# git에 무시 여부를 물을 대상(설정 및 데이터 형식이며 의존 패키지와 빌드 결과 폴더 밖)이면 True이다.
# 파일을 바꾸지 않는 조회(viewing)이면 설치 도구가 생성한 설정 원본은 False이다.
def data_file(path: str, viewing: bool = False) -> bool:
    real = Path(path)
    return (real.suffix.lower() in IGNORED_SECRET_SUFFIXES and not GENERATED_DIRS & set(real.parts)
            and not (viewing and generated_setting(path)))


# git 실행 실패로 무시 여부를 확인하지 못한 상태이다. 접근을 허용하지 않도록 호출한 검사까지 전달한다.
class GitCheckError(Exception):
    pass


# path가 그 파일이 속한 저장소에서 무시되는 설정 및 데이터 파일이면 True이다. 파일이 없거나 저장소 밖이면 False이다.
def ignored_secret(path: str, viewing: bool = False) -> bool:
    real = Path(os.path.realpath(path))  # git에는 디스크의 대소문자 표기를 전달한다.
    return data_file(str(real), viewing) and real.is_file() and git_ignored(real)


# 파일이나 폴더가 속한 저장소에서 무시되면 True, 저장소 밖이면 False이다. git을 실행하지 못하면 GitCheckError를 발생시킨다.
def git_ignored(real: Path) -> bool:
    try:
        done = subprocess.run(["git", "-C", str(real.parent), "check-ignore", "-q", "--", real.name],
                              capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as error:
        raise GitCheckError from error
    return done.returncode == 0


# 설정은 매 호출에 읽고 누락 및 오류에는 외부 접근을 허용하지 않는다.
def archive_root() -> Path | None:
    # 설정 파일을 읽지 못하면 보관 폴더 없음으로 처리한다.
    try:
        # 설정 파일의 경로를 읽어 절대 경로 폴더인지 확인한다.
        value = LOCAL_SETTINGS.read_text(encoding="utf-8-sig").strip()
        if not value:
            return None
        root = Path(value)
        if not root.is_absolute() or not root.is_dir():
            return None

        # 드라이브 루트 전체는 허용하지 않는다.
        root = root.resolve()
        return root if root != Path(root.anchor) else None
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return None


# 경로를 cwd 기준 절대 경로로 만들고 슬래시 표기 및 대소문자를 통일한다.
def norm(path: str, cwd: Path) -> str:
    if path == "~" or path.startswith(("~/", "~\\")):
        path = str(HOME) + path[1:]
    if os.name == "nt":
        path = GIT_BASH.sub(lambda m: m.group(1).upper() + ":/", path)
    return os.path.normcase(os.path.normpath(os.path.join(cwd, path))).replace("\\", "/")


# 토큰 앞의 홈 환경 변수를 `~` 표기로 바꾼다. 커맨드에서 다시 대입한 변수(assigned, 소문자)는 그대로 둔다.
def expand_home(token: str, assigned: set[str] = frozenset()) -> str:
    found = HOME_VAR.match(token)
    if not found or found[1].lower() in assigned:
        return token
    return "~" + HOME_TAILS.get(found[1].lower(), "") + token[found.end():]


# 비교 기준 폴더의 슬래시 표기와 대소문자를 통일한다.
@lru_cache(maxsize=1024)
def folded(base: Path) -> str:
    return os.path.normcase(os.path.normpath(base)).replace("\\", "/")


# 정규화한 경로가 base 폴더 자신이거나 그 안이면 True이다.
def inside(path: str, base: Path) -> bool:
    base_s = folded(base)
    return path == base_s or path.startswith(base_s + "/")


# Windows 짧은 경로 이름(e.g. ADMINI~1)과 긴 이름을 같은 경로로 보도록 realpath로 풀어 비교한다.
def in_temp(path: str) -> bool:
    import tempfile  # import 비용이 커서 임시 폴더 여부를 판정할 때만 불러온다.
    return inside(norm(os.path.realpath(path), Path(".")), Path(os.path.realpath(tempfile.gettempdir())))


# 어느 저장소 세션이든 nestlab 사건 로그 폴더는 읽기 및 쓰기를 허용한다. 링크 탈출은 realpath로 대조한다.
def in_incident(path: str) -> bool:
    path = norm(path, Path("."))
    return inside(path, INCIDENT) and inside(norm(os.path.realpath(path), Path(".")), INCIDENT.resolve())


# 정규화한 경로가 보안 문서 패턴 하나와 맞으면 True이다.
def matches_pattern(path: str, pattern: str) -> bool:
    # 패턴을 정규화하고 홈 기준 또는 절대 패턴은 전체 경로로 비교한다.
    pattern = os.path.normcase(pattern).replace("\\", "/")
    pattern = pattern.removeprefix("//") if pattern.startswith("//**") else pattern
    if pattern.startswith(("~", "/")):
        return fnmatch.fnmatchcase(path, norm(pattern[1:] if pattern.startswith("//") else pattern, HOME))

    # 상대 패턴은 경로의 어느 하위 구간과도 비교한다.
    parts, pattern = path.split("/"), pattern.removeprefix("**/")
    return any(fnmatch.fnmatchcase("/".join(parts[i:]), pattern) for i in range(len(parts)))


# 경로가 보안 문서 패턴과 맞고 `!` 예외 패턴과 맞지 않으면 True이다.
# 경로 한정 패턴은 gitignore와 같이 상위 폴더가 맞으면 그 안의 파일도 보안 문서이다. 파일 이름 패턴은 파일 이름에만 적용한다.
# 폴더 전체를 막는 패턴(`/**`로 끝남)이나 상위 폴더로 막힌 파일은 예외 패턴으로 열지 않는다.
def is_secret(path: str, patterns: list[str]) -> bool:
    rules = [p for p in patterns if not p.startswith("!")]
    parts = path.split("/")
    folders = ["/".join(parts[:end]) for end in range(2, len(parts))]
    if any(matches_pattern(folder, rule) for folder in folders for rule in rules if "/" in rule):
        return True
    denied = [p for p in rules if matches_pattern(path, p)]
    if not denied:
        return False
    if any(p.rstrip("/").endswith("/**") for p in denied):
        return True
    return not any(matches_pattern(path, p[1:]) for p in patterns if p.startswith("!"))


# 커맨드 전체 문자열(따옴표 안, 인라인 코드, heredoc 본문 포함)에서 보안 문서 파일 이름 패턴을 찾는다. 없으면 None이다.
# 경로 한정 규칙은 인라인 코드의 경로까지 정규화해 비교하고, 홈 기준 규칙은 `$HOME` 같은 변수나 문자열 조합으로
# 만든 경로도 찾도록 홈 아래 경로 문자열(e.g. `.codex/auth.json`)을 커맨드 전체에서 찾는다.
def secret_text(text: str, patterns: list[str], cwd: Path) -> str | None:
    text = os.path.normcase(text).replace("\\", "/")
    allowed = [os.path.normcase(p[1:]).replace("\\", "/").removeprefix("//**/").removeprefix("**/")
               for p in patterns if p.startswith("!")]
    scoped = []
    for pattern in patterns:
        if pattern.startswith("!"):
            continue
        tail = os.path.normcase(pattern).replace("\\", "/").rstrip("/").removeprefix("//**/").removeprefix("**/")
        folder = tail.endswith("/**")
        name = tail.removesuffix("/**")
        if "/" in name:
            scoped.append(pattern)
            continue
        if not name.strip("*"):
            continue
        body = re.escape(name).replace(r"\*", r"[\w.-]*")
        for found in re.finditer(r"(?<!\w)" + body + ("/" if folder else r"(?![\w./-])"), text):
            if folder or not any(fnmatch.fnmatchcase(found.group(), exempt) for exempt in allowed):
                return found.group()

    for rule in scoped:
        if not rule.startswith(HOME_RULE):
            continue
        home_tail = os.path.normcase(rule.removeprefix(HOME_RULE)).replace("\\", "/")
        body = re.escape(home_tail).replace(r"\*", r"[\w.-]*")
        for found in re.finditer(r"(?<![\w.-])" + body + r"(?![\w.-])", text):
            if is_secret(norm(HOME_RULE + found.group(), HOME), patterns):
                return found.group()

    if scoped:
        for token in re.findall(r"""["']([^"'\r\n]+)["']""", text) + PATH_TOKEN.findall(text):
            path = norm(token, cwd)
            if any(matches_pattern(path, rule) for rule in scoped) and is_secret(path, patterns):
                return token
    return None


# PowerShell 단일 인용 here-string(`@'` 줄 끝 개행 뒤 본문, 줄 첫머리 `'@`)이다. 변수를 평가하는 `@"` 형식과 닫히지 않은 문자열은 해당하지 않는다.
HERE_STRING = re.compile(r"@'[ \t]*\r?\n.*?\r?\n'@", re.S)


# heredoc과 PowerShell 단일 인용 here-string 본문을 지운 커맨드를 반환한다.
def without_bodies(command: str) -> str:
    return without_heredoc(HERE_STRING.sub("", command))


GIT_VALUE = r"""(?:"[^"]*"|'[^']*'|\\.|[^\s"'\\])+"""
GIT_DIR = re.compile(r"(?:^|[;&|(\n])[ \t]*git[ \t]+(?:(?:(?:-c|--git-dir|--work-tree|--namespace)[ \t]+" + GIT_VALUE
                     + r"|--[\w-]+(?:=" + GIT_VALUE + r")?|-[pP])[ \t]+)*?-C[ \t]+(\"[^\"]*\"|'[^']*'|\S+)")


# 링크를 푼 정규화 경로가 작업 위치로 허용하는 저장소, 배정된 worktree, 지식 저장소와 OS 임시 폴더 안이면 True이다.
def work_place(real: str, project: Path, worktree: str | None, wiki: Path | None) -> bool:
    return bool(inside(real, project) or (worktree and inside(real, Path(worktree))) or (wiki and inside(real, wiki)) or in_temp(real))


# git -C가 가리키는 폴더가 작업 위치로 허용하는 폴더 밖이면 그 경로 토큰을 반환한다. 없으면 None이다. 셸 -c 스크립트 안도 검사한다.
def git_dir_outside(command: str, cwd: Path, project: Path, worktree: str | None = None) -> str | None:
    wiki = archive_root()
    for target in GIT_DIR.findall("\n".join(scripts(without_bodies(command)))):
        target = target.strip("\"'")
        if not work_place(norm(os.path.realpath(norm(target, cwd)), cwd), project, worktree, wiki):
            return target
    return None


# 작업 위치 변경 커맨드와 그 인자이다. 셸 예약어(`then`, `do`, `{` 등) 뒤의 cd도 포함한다.
CD_CMD = re.compile(
    r"(?:^|[;&|(\n])[^\S\n]*(?:(?:" + "|".join(map(re.escape, SHELL_KEYWORDS)) + r")[^\S\n]+)*"
    r"(?:(?:builtin|command)\s+)?(?:cd|pushd|chdir|Set-Location|sl|Push-Location)(?=[\s;&|)]|$)([^;&|)\n]*)", re.I)
# 실행 전에는 값을 알 수 없는 경로 표기(셸 변수, 환경 변수, 커맨드 치환)이다.
UNKNOWN_PATH = re.compile(r"[$%`]")


# 작업 위치 변경 커맨드마다 (이동 경로 표기, 링크를 푼 정규화 경로, 그 커맨드의 끝 위치)를 반환한다.
# 인자가 없으면 홈으로 이동하는 것으로 보고, `-`와 값을 알 수 없는 경로는 정규화 경로를 None으로 둔다.
# nested가 False이면 셸 -c 스크립트 안의 이동은 빼고, 끝 위치는 heredoc 본문을 지운 커맨드 기준이다.
def cd_targets(command: str, cwd: Path, nested: bool = True) -> list[tuple[str, str | None, int]]:
    out = []
    for source in scripts(without_bodies(command)):
        # 따옴표 안의 구분자를 커맨드 경계로 보지 않도록 같은 길이의 공백으로 가린 문자열에서 위치를 찾는다.
        masked = QUOTED.sub(lambda m: " " * len(m[0]), source)
        for match in CD_CMD.finditer(masked):
            args = [t.strip("\"'") for t in TOKEN.findall(source[match.start(1):match.end(1)])]
            dirs = [a for a in args if a == "-" or not (a.startswith("-") or OPTION_ARG.fullmatch(a))]
            target = dirs[0] if dirs else "~"
            known = target != "-" and not UNKNOWN_PATH.search(target)
            out.append((target, norm(os.path.realpath(norm(target, cwd)), cwd) if known else None, match.end()))
        if not nested:
            break
    return out


# `'a\nb'`처럼 이스케이프 시퀀스뿐인 문자열이다. 드라이브, UNC, 상위, 홈 표기와 슬래시 경로는 해당하지 않는다.
def is_escape_text(token: str) -> bool:
    if "/" in token or DRIVE.match(token) or HOME_VAR.match(token) or token.startswith(("..", "~", "\\\\")):
        return False
    return "\\" in token and "\\" not in ESCAPE.sub("", token)


# `"\.active"`처럼 정규식 이스케이프(`\.`, `\(`, `\[` 등)가 든 따옴표 문자열이다. 드라이브, UNC, 상위, 홈 표기는 해당하지 않는다.
def is_regex_text(token: str) -> bool:
    if DRIVE.match(token) or HOME_VAR.match(token) or token.startswith(("..", "~", "\\\\")):
        return False
    return bool(REGEX_ESCAPE.search(token))


# (토큰, 경로 표기 여부, heredoc 본문을 지운 커맨드 안의 토큰 시작 위치)이다.
def command_paths(command: str) -> list[tuple[str, bool, int]]:
    # heredoc과 단일 인용 here-string 본문을 빼고 경로 후보 목록을 시작한다.
    command = without_bodies(command)
    out = []
    prev_end, pattern_pending, first, printing = 0, False, True, False
    for match in TOKEN.finditer(command):
        # 구분자 뒤 첫 토큰은 커맨드 이름이다. 검색 커맨드(grep 등)의 첫 비옵션 인자(패턴, 스크립트)는 경로에서 뺀다.
        token = match.group()
        bare = token.strip("\"'")
        if re.search(r"[;&|\n(]", command[prev_end:match.start()]):
            first = True
        prev_end = match.end()
        if first and bare in SHELL_KEYWORDS:  # 셸 예약어 다음 토큰이 커맨드 이름이다.
            pass
        elif first:
            first = False
            pattern_pending = os.path.basename(bare).lower() in PATTERN_CMDS
            printing = bare.lower() in PRINTERS
        elif pattern_pending and not bare.startswith("-"):
            pattern_pending = False
            continue

        # 따옴표를 벗기고 문장, 패턴, 이스케이프 문자열은 경로에서 뺀다.
        quoted = token[0] in "\"'"
        escaped_quote = quoted and '\\"' in token  # 큰따옴표 안 이스케이프 따옴표(JSON 인자 등)는 경로가 아니다.
        token = token.strip("\"'")
        if escaped_quote:
            continue
        if quoted and SPLIT.search(token):  # 따옴표 안 문장 및 패턴은 경로가 아니다.
            continue
        if quoted and (is_escape_text(token) or is_regex_text(token)):
            continue
        # 따옴표 없는 이스케이프 문자열, 슬래시 없는 정규식 문자열, 셸 이스케이프(`\\$`, `\\"`, `\\'`)도 경로가 아니다.
        if not quoted and (token.startswith(("\\$", '\\"', "\\'")) or is_escape_text(token)
                           or ("/" not in token and is_regex_text(token))):
            continue

        # 옵션, URL, null 장치와 짧은 슬래시 옵션 인자를 뺀다.
        if not token or token.startswith("-") or "://" in token or token == "/dev/null":
            continue
        # `cmd //c`, `findstr /s`처럼 슬래시로 시작하는 짧은 옵션 인자와 단독 구분자는 경로가 아니다.
        if OPTION_ARG.fullmatch(token) or token in ("/", "\\"):
            continue
        # 홈 변수의 값만 출력하는 커맨드는 폴더에 접근하지 않는다.
        looks = "/" in token or "\\" in token or token.startswith(("~", "..")) or bool(HOME_VAR.match(token) and not printing)
        out.append((token, looks, match.start()))
    return out


CHANGE_ALL = {"rm", "rmdir", "mv", "mkdir", "touch", "tee", "set-content", "add-content", "clear-content", "out-file", "new-item",
              "remove-item"}
# sed와 perl의 파일 직접 수정 옵션(e.g. `-Ei`, `-pi`)
IN_PLACE = {"sed": re.compile(r"-[A-Za-z]*i|--in-place"), "perl": re.compile(r"-[0-9a-z]*i")}
SEGMENT = re.compile(r"[;&|\n]+")


# 커맨드 안에서 내용이 바뀌는 경로 토큰 집합이다. 리다이렉트 대상, rm 및 mv 등과 파일을 직접 수정하는 sed, perl의 모든 인자, cp의 마지막 인자이다.
def changed_tokens(command: str, *, redirects_only: bool = False) -> set[str]:
    out = set()
    # 따옴표 문자열은 자리표시자로 바꿔 안의 `>`와 구분자를 리다이렉트와 하위 커맨드로 보지 않고, 결과에서 복원한다.
    held: list[str] = []

    def hold(m):
        held.append(m[0])
        return f'"\x00{len(held) - 1}\x00"'
    command = QUOTED.sub(hold, without_bodies(command))
    for part in SEGMENT.split(command):
        out.update(t.strip("\"'") for t in REDIRECT.findall(part))
        if redirects_only:
            continue
        words = [t.strip("\"'") for t in TOKEN.findall(part)]
        args = [w for w in words[1:] if not w.startswith("-") and not REDIRECT.match(w)]
        cmd = words[0].lower() if words else ""
        if cmd in CHANGE_ALL or (cmd in IN_PLACE and any(IN_PLACE[cmd].match(w) for w in words[1:])):
            out.update(args)
        elif cmd == "cp" and args:
            out.add(args[-1])
    return {re.sub(r"\x00(\d+)\x00", lambda m: held[int(m[1])].strip("\"'"), t) for t in out}


# 설치된 스킬과 원본의 경계를 개별 스킬 폴더로 유지한다.
def skill_paths() -> list[tuple[Path, Path]]:
    out = []
    bases = [SKILLS, HOME / ".agents" / "skills", HOME / CLAUDE_HOME_NAME / "skills", HOME / CODEX_HOME_NAME / "skills"]
    for config in GLOBAL:
        cache = config / "plugins" / "cache"
        if cache.is_dir():
            bases.extend(cache.glob("*/*/*/skills"))
    for base in bases:
        if base.is_dir():
            target = base.resolve()
            out.append((base, target))
            # 링크인 항목만 실제 경로를 조회한다. is_junction이 없는 Python 3.11 이하는 모든 항목을 조회한다.
            with os.scandir(base) as entries:
                for entry in entries:
                    child = base / entry.name
                    if entry.is_symlink() or getattr(entry, "is_junction", lambda: True)():
                        if child.is_dir():
                            out.append((child, child.resolve()))
                    elif entry.is_dir():
                        out.append((child, target / entry.name))
    return out


REASON_SECRET = "{token}은 보안 문서이므로 읽거나 쓸 수 없습니다."
REASON_SEARCH = "이 커맨드는 보안 문서 {token}까지 읽습니다. {guide} " + RETRY
SEARCH_GUIDES = {"grep": "`--include='*.py'`처럼 읽을 파일을 지정하거나 `--exclude`, `--exclude-dir`로 보안 문서를 제외하십시오.",
                 "rg": "`-g '*.py'`처럼 읽을 파일을 지정하거나 `-g '!이름'`으로 보안 문서를 제외하십시오.",
                 "git": "`-- '*.py'`처럼 읽을 파일을 지정하거나 `-- ':!이름'`으로 보안 문서를 제외하십시오.",
                 "ps": "`-Include '*.py'`처럼 읽을 파일을 지정하십시오.",
                 "other": "보안 문서가 없는 경로나 파일 이름을 지정하십시오."}
REASON_SEARCH_WIDE = ("{token}의 검색이 보안 문서를 읽는지 확인할 수 없습니다. 검색할 하위 폴더의 경로를 변수 없이 지정하십시오. " + RETRY)
REASON_POLICY = "보안 규칙을 읽을 수 없습니다. 사용자 설정과 설정 원본의 permissions.deny를 확인하십시오."
REASON_SKILL_LINK = "{token}은 스킬 밖을 가리키는 링크입니다. " + RETRY
REASON_SKILL_WRITE = "{token}은 외부 스킬이므로 읽기만 할 수 있습니다. " + RETRY
REASON_WIKI_LINK = "{token}은 지식 저장소 밖을 가리키는 링크입니다. " + RETRY
REASON_OUTSIDE = "{token}은 세션 경로 밖입니다. " + RETRY
REASON_GENERATED = ("{token}은 설치 도구가 생성하는 설정 원본이므로 `cat`, `rg` 등 조회 커맨드로만 읽을 수 있습니다. "
                    "값을 바꾸려면 같은 폴더의 예시 파일을 수정하십시오.")
REASON_GLOBAL_WRITE = "{token}은 ~/.claude 또는 ~/.codex 안이므로 쓸 수 없습니다. " + RETRY
REASON_SUB_OUTSIDE = "{token}은 서브에이전트가 접근할 수 없는 경로입니다. " + RETRY
REASON_SUB_DOC = "{token} 대신 입력 문서 {doc} 또는 그 작업 폴더 밖 경로를 지정하십시오. " + RETRY
REASON_REFUTE_BASH = "반증 reviewer는 Bash를 사용할 수 없습니다. " + RETRY
INPUT_DOC = re.compile(rf"^input: ({re.escape(TASK_REL)}/[\w.\-]+/[\w.\-]+\.md)\s*$", re.M)


# 서브에이전트의 입력 문서 경로(저장소 상대)와 반증 reviewer 여부이다. 배정 요청에 문서 줄이 없으면 (None, 반증 여부)이다.
def doc_access(data: dict, role: str | None) -> tuple[str | None, bool]:
    # 반증 reviewer는 첫 요청의 task 값으로 가린다.
    prompt = first_prompt(agent_transcript(data) or data.get("transcript_path"))
    found = INPUT_DOC.search(prompt)
    return (found.group(1) if found else None), role == "reviewer" and refute_mode(prompt)


# 서브에이전트 배정 요청의 `worktree:` 경로가 project의 linked worktree이면 그 정규화 경로를 반환한다. 아니면 None이다.
def assigned_worktree(data: dict, project: Path, cwd: Path) -> str | None:
    from sub_worktree import origin
    found = WORKTREE_LINE.search(first_prompt(agent_transcript(data) or data.get("transcript_path")))
    if not found:
        return None
    path = Path(found[1].strip("\"'"))
    try:
        if path.is_absolute() and origin(path) == project.resolve():
            return norm(os.path.realpath(path), cwd)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


# project가 linked worktree이면 원본 checkout의 입력 문서 정규화 경로를 반환한다. 아니면 None이다.
def source_doc(project: Path, doc: str, cwd: Path) -> str | None:
    from sub_worktree import origin
    try:
        return norm(os.path.realpath(origin(project) / doc), cwd)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


# 사용자가 승인하면 접근할 수 있는 세션 경로 밖의 사유이다. 그 밖의 사유는 승인 여부와 관계없이 deny이다.
class OutsideReason(str):
    pass


# 작업 위치 변경(cd류 커맨드, Codex workdir)의 이동 경로를 판정한다. 값을 알 수 없는 경로, 보안 폴더, 전역 설정 및 설치본 폴더와
# 입력 문서를 지정한 서브에이전트의 허용 폴더 밖 이동은 deny 사유를, 그 밖의 세션 경로 밖 이동은 OutsideReason을 반환한다.
def move_reason(command: str, data: dict, cwd: Path, project: Path, patterns: list[str], allowed: str | None,
                worktree: str | None = None) -> str | None:
    moves = [(token, real) for token, real, _ in cd_targets(command, cwd)]
    workdir = (data.get("tool_input") or {}).get("workdir")
    if workdir:
        moves.append((str(workdir), norm(os.path.realpath(norm(str(workdir), cwd)), cwd)))
    log = norm(str((project / allowed).parent), cwd) if allowed else None
    wiki, beyond = archive_root(), None
    for token, real in moves:
        if real is None:
            return REASON_CD.format(token=token)
        if is_secret(real + "/", patterns):
            return REASON_SECRET.format(token=token)
        if not work_place(real, project, worktree, wiki):
            if allowed or any(inside(real, base) for base in (*GLOBAL, HOME / BUNDLE)):
                return REASON_CD.format(token=token)
            beyond = beyond or OutsideReason(REASON_OUTSIDE.format(token=token))
        elif log and real != norm(str(cwd), cwd) and (inside(log, Path(real)) or inside(real, Path(log))):
            return REASON_SUB_DOC.format(token=token, doc=allowed)
    return beyond


# 도구 입력의 경로가 보안 문서이면 deny 사유를, 세션 경로 밖이면 OutsideReason을 반환한다. 통과면 None이다.
# 세션 경로 밖이어도 나머지 경로를 모두 검사하여 deny 사유를 우선한다.
def check_paths(data: dict, runner: str) -> str | None:
    beyond = None
    # Codex는 Windows에서 PowerShell 커맨드도 `Bash`로 전달하므로 Claude의 PowerShell 판정을 함께 적용한다.
    if runner == "codex" and os.name == "nt" and data.get("tool_name") == "Bash":
        beyond = check_paths({**data, "tool_name": "PowerShell"}, "claude")
        if beyond and not isinstance(beyond, OutsideReason):
            return beyond
    # 판정에 쓰는 기준 경로와 설정을 읽는다.
    name = data.get("tool_name")
    if name not in (*SHELLS, "apply_patch", "Edit", "Write", "NotebookEdit", "Read", "Grep", "Glob"):
        return None
    patterns = secret_patterns()
    if patterns is None:
        return REASON_POLICY
    cwd = Path(data.get("cwd") or os.getcwd())
    project = project_root(cwd)
    skills = skill_paths()
    sub = not main_session(data)
    role = resolve_role(data) if sub else None
    allowed, refute = doc_access(data, role) if sub else (None, False)
    if sub and refute and data.get("tool_name") in SHELLS:
        return REASON_REFUTE_BASH
    worktree = assigned_worktree(data, project, cwd) if sub else None

    # 도구별로 검사할 경로 항목과 쓰기 여부를 구한다.
    if name in SHELLS:
        from sub_search import assigned_names, ignored_argument, searched_secret, visible_command, with_known_moves
        command = with_known_moves(bash_command(data), name == "PowerShell")

        # 커맨드 전체 문자열에 보안 문서 패턴이 있으면 승인 여부와 관계없이 차단한다.
        # 검색에서 제외하는 이름은 읽는 대상이 아니므로 지우고 판정한다.
        visible = visible_command(command, name == "PowerShell")
        hit = secret_text(visible, patterns, cwd)
        if hit:
            return REASON_SECRET.format(token=hit)
        viewing = views_only(command)

        # 인자로 지정한 이름 목록 밖의 git 무시 파일을 확인한다. heredoc 본문의 따옴표 문자열도 대상이다.
        def ignored(viewing: bool) -> str | None:
            workdir = (data.get("tool_input") or {}).get("workdir")
            found = ignored_argument(visible, norm(str(workdir), cwd) if workdir else str(cwd), name == "PowerShell", viewing)
            if found or "<<" not in visible:
                return found
            bodies = re.findall(r"'([^'\r\n]+)'", visible) + re.findall(r'"([^"\r\n]+)"', visible)
            # 앞선 `cd`로 옮긴 위치도 기준으로 삼는다.
            bases = [str(cwd), *(norm(d.strip("'\""), cwd) for d in re.findall(r"\bcd\s+('[^']*'|\"[^\"]*\"|[^\s;&|]+)", visible))]
            return next((t for t in bodies if data_file(t) and any(ignored_secret(norm(t, b), viewing) for b in bases)), None)

        hit = ignored(viewing)
        if hit:
            # 조회로 판정하면 통과하는 호출은 설정 원본의 조회 방법을 안내한다.
            return (REASON_SECRET if viewing or ignored(True) else REASON_GENERATED).format(token=hit)
        moved = move_reason(command, data, cwd, project, patterns, allowed, worktree)
        if moved and not isinstance(moved, OutsideReason):
            return moved
        beyond = beyond or moved

        # git -C가 저장소 밖을 가리키면 사용자 승인을 요구한다.
        outside = git_dir_outside(command, cwd, project, worktree)
        if outside:
            beyond = beyond or OutsideReason(REASON_OUTSIDE.format(token=outside))
        write = is_write_bash(command)
        changed = changed_tokens(command)
        # 상대 경로는 토큰 앞의 마지막 최상위 작업 위치 변경, Codex workdir, 세션 작업 위치 순으로 기준을 정한다.
        # 분기(`||`)와 popd는 커맨드 순서대로 이동한 것으로 본다. 오판정이 생기면 분기별 위치 추적으로 바꾼다.
        workdir = (data.get("tool_input") or {}).get("workdir")
        start = norm(os.path.realpath(norm(str(workdir), cwd)), cwd) if workdir else str(cwd)
        moves = [(end, real) for _, real, end in cd_targets(visible, cwd, nested=False) if real]
        items = []
        assigned = assigned_names(command, name == "PowerShell")
        for t, looks, at in command_paths(visible):
            base = next((real for end, real in reversed(moves) if end <= at), start)
            items.append((norm(expand_home(t, assigned), Path(base)), t, looks))
    elif name in ("apply_patch", "Edit", "Write", "NotebookEdit"):
        write = True
        items = [(norm(str(p), cwd), str(p), True) for p in targets(data) or []]
    else:
        tin = data.get("tool_input") or {}
        write = False
        p = tin.get("file_path") or tin.get("path") or "."
        items = [(norm(str(p), cwd), str(p), True)]

    # 항목마다 보안 문서, 스킬, 지식 저장소, 저장소와 허용 폴더 순으로 판정한다.
    wiki = archive_root()
    for path, token, looks in dict.fromkeys(items):
        real = norm(os.path.realpath(path), cwd)
        changes = token in changed if name in SHELLS else write
        if is_secret(path, patterns) or is_secret(real, patterns):
            return REASON_SECRET.format(token=token)
        if changes and generated_setting(real):
            return REASON_GENERATED.format(token=token)
        # 셸 커맨드의 git 무시 파일은 인자 검사와 검색 검사가 판정한다.
        if name not in SHELLS and ignored_secret(path, viewing=not write):
            return REASON_SECRET.format(token=token)
        # 설치된 스킬은 역할과 관계없이 해당 스킬 폴더 안을 읽는다.
        skill = next(((base, target) for base, target in reversed(skills)
                      if inside(path, base) or inside(path, target)), None)
        if skill:
            if not inside(real, skill[1]):
                return REASON_SKILL_LINK.format(token=token)
            if write and not inside(real, project):
                return REASON_SKILL_WRITE.format(token=token)
            continue
        # 설정 파일과 hook을 실행하는 Python 인터프리터는 쓰기가 아닌 커맨드에서 경로 위치와 관계없이 허용한다.
        if not write and not changes and any(
                real == norm(os.path.realpath(p), cwd)
                for p in (HOME / CODEX_HOME_NAME / "config.toml", SETTINGS, LOCAL_SETTINGS, WIKI_SKILL, Path(sys.executable))):
            continue
        # 사건 로그 폴더는 어느 저장소 세션이든 읽고 쓸 수 있다. 지식 저장소는 설정의 보관 폴더 안에서 읽고 쓸 수 있고 링크 탈출은 막는다.
        if in_incident(path):
            continue
        if wiki and inside(real, wiki):
            continue
        if wiki and inside(path, wiki):
            return REASON_WIKI_LINK.format(token=token)
        # 서브에이전트는 저장소, 사건 로그 폴더와 OS 임시 폴더 안의 경로만 승인 없이 허용한다.
        if sub and looks:
            if in_temp(real):
                continue
            if not inside(real, project):
                # worktree 서브에이전트는 원본 checkout의 입력 문서 하나만 읽을 수 있다.
                if name == "Read" and allowed is not None and real == source_doc(project, allowed, cwd):
                    continue
                # 입력 문서를 지정한 배정과 전역 설정 및 설치본은 승인 대상에서 제외한다.
                if allowed is not None or any(inside(p, base) for p in (path, real) for base in (*GLOBAL, HOME / BUNDLE)):
                    return REASON_SUB_OUTSIDE.format(token=token)
                beyond = beyond or OutsideReason(REASON_OUTSIDE.format(token=token))
                continue
            # 입력 문서가 속한 작업 폴더에서는 입력 문서만 읽을 수 있고, Read, Grep, Glob은 그 작업 폴더를 포함하는 폴더도 대상으로 삼을 수 없다.
            if allowed is not None:
                log = norm(str((project / allowed).parent), cwd)
                tool = name in ("Read", "Grep", "Glob")
                folder = tool and inside(log, Path(real))
                # 셸 커맨드의 경로 토큰은 검색 패턴일 수 있으므로 실제 파일인 작업 폴더 아래 항목만 입력 문서와 대조한다.
                other = inside(real, Path(log)) and real != norm(str(project / allowed), cwd) and (tool or Path(real).is_file())
                if folder or other:
                    return REASON_SUB_DOC.format(token=token, doc=allowed)
            continue
        if not looks or inside(real, project):
            continue
        if in_temp(real):
            continue
        # nestlab의 설치본 조회만 허용한다. 외부를 가리키는 링크와 변경 커맨드는 제외한다.
        if (not write and inside(path, HOME / BUNDLE) and inside(real, HOME / BUNDLE)
                and (name not in SHELLS or READ_BUNDLE.fullmatch(command))):
            from sub_worktree import origin
            if project == ROOT or ((project / ".git").is_file() and origin(project) == ROOT):
                continue
        if any(inside(path, g) for g in GLOBAL):  # 읽기는 허용하고 쓰기는 승인 턴에도 차단한다.
            if changes:
                return REASON_GLOBAL_WRITE.format(token=token)
            continue
        # 설치본은 조회만 허용하므로 그 밖의 호출을 승인 대상에서 제외한다.
        if inside(path, HOME / BUNDLE) or inside(real, HOME / BUNDLE):
            return REASON_OUTSIDE.format(token=token)
        beyond = beyond or OutsideReason(REASON_OUTSIDE.format(token=token))

    # 와일드카드와 폴더 전체 검색이 실제로 읽는 보안 문서를 확인한다. Grep의 glob은 무시 파일도 읽으므로 같은 rg 검색으로 판정한다.
    glob_filter = str((data.get("tool_input") or {}).get("glob") or "") if name == "Grep" else ""
    found = searched_secret(command, start, patterns, name == "PowerShell", viewing) if name in SHELLS else None
    wanted = [g for g in re.split(r"[\s,]+(?![^{]*\})", glob_filter) if g]
    # 포함 glob이 있거나 무시된 폴더를 직접 지정한 Grep은 무시 파일을 읽는다.
    ignored_root = name == "Grep" and os.path.isdir(items[0][0]) and git_ignored(Path(os.path.realpath(items[0][0])))
    if ignored_root or any(not g.startswith("!") for g in wanted):
        from sub_search import searched_secret as searched_glob
        globs = " ".join(f"--glob={shlex.quote(g)}" for g in wanted)
        found = searched_glob(f"rg --hidden {globs} -- x {shlex.quote(items[0][0])}", str(cwd), patterns, viewing=True)
    if found:
        path, tool = found
        if name in SHELLS and not viewing and not path.endswith("/") and not searched_secret(command, start, patterns, name == "PowerShell", True):
            return REASON_GENERATED.format(token=path)
        return (REASON_SEARCH_WIDE if path.endswith("/") else REASON_SEARCH).format(token=path, guide=SEARCH_GUIDES[tool])
    return beyond


REASON_SOURCE_PATH = "출처로 쓸 수 없는 경로나 식별자가 있습니다: `{found}`. 저장소 안 추적 파일의 `파일:행`이나 URL만 쓰십시오."
PATH_TOKEN = re.compile(r"[\w.\-~:\\/]+")
LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?$")
TASK_DOC_NAME = re.compile(r"^(?:status|research|refute|implement)\.md$")
URL_TEXT = re.compile(r"https?://\S+")


# git이 무시하는 저장소 상대 경로 집합이다. git을 실행하지 못하면 빈 집합이다. tracked이면 무시 규칙과 맞는 추적 파일도 포함한다.
# rule_file은 git 무시 규칙에 더할 규칙 파일이며, 경로는 저장소 루트 기준으로 해석한다.
def ignored_paths(root: Path, rels: list[str], tracked: bool = False, rule_file: Path | None = None) -> set[str]:
    if not rels:
        return set()
    try:
        config = ["-c", f"core.excludesFile={rule_file.as_posix()}"] if rule_file else []
        done = subprocess.run(["git", "-C", str(root), *config, "check-ignore", "-z", "--stdin", *(["--no-index"] if tracked else [])],
                              input="".join(f"{rel}\0" for rel in rels),
                              capture_output=True, text=True, encoding="utf-8", timeout=5)
    except (OSError, subprocess.SubprocessError) as error:
        raise GitCheckError from error
    return set(done.stdout.split("\0"))


# text에 출처로 쓸 수 없는 정보가 있으면 첫 항목을 반환한다. 없으면 None이다.
# 대상은 세션 기록, 사건 로그, hook 입력의 세션 id 전체와 앞 8자, 작업 로그 행 인용, git 무시 파일, 보안 파일, 저장소 밖 경로이며 URL은 제외한다.
def source_leak(text: str, data: dict, root: Path) -> str | None:
    from sub_docs import record_leak
    leak = record_leak(text)
    if leak:
        return leak

    # 세션 id(Codex는 thread id) 앞 8자가 있으면 찾는다.
    sid = str(data.get("session_id") or "")
    if len(sid) >= 8 and re.search(r"(?<![0-9A-Za-z])" + re.escape(sid[:8]), text):
        return sid[:8]

    # 경로 후보를 모아 항목별로 판정한다. 상대 경로 후보는 확장자가 있어야 파일로 본다.
    patterns, base, inner = secret_patterns(), Path(root), []
    for token in PATH_TOKEN.findall(URL_TEXT.sub(" ", text)):
        token = token.rstrip(".,:")
        line = LINE_SUFFIX.search(token)
        ref = LINE_SUFFIX.sub("", token)
        absolute = bool(DRIVE.match(ref)) or ref.startswith(("~", "/", "\\"))
        bare = "/" not in ref and "\\" not in ref
        if not ref or (bare and not (line and TASK_DOC_NAME.match(ref))):
            continue
        # 영문자나 숫자가 없는 기호 토큰(문장 속 단독 슬래시)은 경로 후보가 아니다.
        if not re.search(r"[A-Za-z0-9]", ref):
            continue
        # 표 칸의 `\|`와 정규식 이스케이프는 경로가 아니다.
        if re.fullmatch(r"\\+", ref) or re.match(r"\\[^\\\w]", ref) or is_regex_text(ref):
            continue
        if not absolute and not bare and not re.search(r"\.\w{1,6}$", ref):
            continue
        path = norm(ref, base)
        if patterns is None or is_secret(path, patterns) or not inside(path, base):
            return token
        rel_path = os.path.relpath(path, norm(str(base), base)).replace("\\", "/")
        if line and (rel_path.startswith(TASK_REL + "/") or bare):
            return token
        inner.append((rel_path, token))
    # 출처 표기 검사는 파일에 접근하지 않으므로 git을 실행하지 못하면 무시 파일 대조만 건너뛴다.
    try:
        ignored = ignored_paths(base, [r for r, _ in inner])
    except GitCheckError:
        ignored = set()
    return next((t for r, t in inner if r in ignored), None)
