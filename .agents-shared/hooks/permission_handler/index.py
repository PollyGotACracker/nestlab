#!/usr/bin/env python3
"""PermissionRequest: 세션별로 도구 호출의 자동 허용 여부를 판정한다."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS)]

from sub_docs import RESPONSE_TEMPLATES, project_root
from sub_paths import CODE_ROOT, NESTLAB_CLI, ROOT, TASK_INDEX_REL, TASK_REL
from sub_role import main_session
from sub_runner import setup_runner
from sub_session import QUESTION_TOOLS
from sub_write import SHELLS, bash_command, command_parts, git_calls, git_write, needs_prompt
from sub_task_docs import KINDS, TASK_ID
from sub_task_launchers import LAUNCHERS, trusted_launcher

# 두 셸과 cmd가 같은 내용으로 해석하는 인자만 나열한 단일 커맨드 형식. PowerShell은 둥근따옴표도 따옴표로 해석한다.
CONTROL = r"\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029"
TOKEN = (r"(?:(?:[\w./:+=-]|\\(?=[\w.])|(?<=\w)~)+"
         rf'|"(?:[^"`$\\“”„{CONTROL}]|\\(?!["\\]))*"'
         rf"|'(?:[^'\\‘’‚‛{CONTROL}]|\\(?!['\\]))*')")
TOKENS = re.compile(rf"{TOKEN}(?: +{TOKEN})*")
# PowerShell은 공백이 없는 인자를 따옴표 없이 cmd 실행 파일에 전달하므로 cmd가 커맨드 문자로 해석한다.
CMD_META = re.compile(r"[&|<>^]")
CMD_VARIABLE = re.compile(r"%[A-Za-z_=]")
HELP = ("-h", "--help")
# 셸에서 단일 인용 부호로 감싼 JSON 배열을 응답 생성기에 전달하는 형식
RESPONSE_PIPE = re.compile(r"(?:echo\s+|printf\s+'%s'\s+)?'(\[[^'‘’‚‛\r\n]*\])'\s*\|\s*(nestlab(?:\.cmd)?\s+task\s+responses\s+[\w-]+)")
# 승인 창 없이 질문을 전달해야 하는 도구
QUESTION = QUESTION_TOOLS + ("ExitPlanMode",)
TASK_DOCS_HOME = Path.home()


# 신뢰한 실행 파일의 단일 호출과 현재 저장소에 한정된 작업 로그 인자를 확인한다.
# 응답 생성기는 템플릿 출력과 표준 입력을 사용하는 응답 생성만 허용한다.
def task_docs_command(command: str, cwd: str | Path | None = None) -> bool:
    command = command.strip()
    if pipe := RESPONSE_PIPE.fullmatch(command):
        command = pipe[2]
    if command.startswith("& "):
        command = command[2:].lstrip()
    if not TOKENS.fullmatch(command) or CMD_VARIABLE.search(command):
        return False
    try:
        args = [token[1:-1] if token[0] in "\"'" else token for token in re.findall(TOKEN, command)]
        if any('"' in arg or CMD_META.search(arg) and " " not in arg for arg in args):
            return False
        executable = args.pop(0)
        base = Path(cwd or Path.cwd()).resolve()
        if not trusted_launcher(executable, TASK_DOCS_HOME):
            if executable not in ("python", "python3", "py", "python.exe", "python3.exe", "py.exe") \
                    and Path(executable).resolve() != Path(sys.executable).resolve():
                return False
            # 로그 폴더 밖에 Python 바이트코드 캐시를 작성하지 않는 실행만 허용한다.
            if not args or args.pop(0) != "-B":
                return False
            if args[:2] == ["-X", "utf8"]:
                del args[:2]
            script = (base / args.pop(0)).resolve() if args else None
            if not script or not script.is_relative_to(project_root(base).resolve()):
                return False
            if script != (ROOT / NESTLAB_CLI.relative_to(CODE_ROOT)).resolve():
                name = next((key for key, path in LAUNCHERS.items()
                             if (ROOT / path.relative_to(CODE_ROOT)).resolve() == script), None)
                if not name:
                    return False
                args = ["task", name, *args]
        if args[:2] == ["doc", "validate"]:
            return args[2:] in ([], ["-h"], ["--help"]) or (
                len(args) == 4 and args[2] in ("-t", "--target") and not args[3].startswith("-"))
        if args[-1:] and args[-1] in HELP and args[:-1] in ([], ["task"]):
            return True
        if len(args) < 2 or args[0] != "task" or args[1] not in LAUNCHERS:
            return False
        name, args = args[1], args[2:]
        if args and args[-1] in HELP and (len(args) == 1 or name == "docs" and len(args) == 2 and args[0].isalpha()):
            return True
        if name == "responses":
            if len(args) == 1:
                return args[0] in RESPONSE_TEMPLATES
            if not args or args[0] not in ("-p", "--print"):
                return False
            return len(args) == 2 and args[1] in RESPONSE_TEMPLATES
        options, kinds = {}, []
        content = {"-a": "--add", "--add": "--add", "-c": "--content", "--content": "--content"} if name == "docs" else {}
        while args:
            key = args.pop(0)
            if key in ("--show", "-p") and name == "docs" and "--show" not in options:
                options["--show"] = True
                continue
            if key in KINDS and name == "docs" and key not in kinds:
                kinds.append(key)
                continue
            # 기록할 내용은 여러 번 지정할 수 있다.
            if key in content and args:
                options[content[key]] = args.pop(0)
                continue
            key = {"-t": "--task", "-T": "--title", "-r": "--root", "-s": "--section"}.get(key, key)
            if key not in ("--task", "--title", "--root", "--section") or key in options or not args:
                return False
            value = args.pop(0)
            if not value.strip() or value.startswith("-"):
                return False
            options[key] = value
        task = options.get("--task", "")
        writing = "--section" in options
        showing = "--show" in options
        if showing and (writing or len(kinds) > 1):
            return False
        if not TASK_ID.fullmatch(task) or writing != bool({"--add", "--content"} & options.keys()) \
                or ("--title" in options) != (name == "docs" and not writing and not showing) or (writing and name != "docs"):
            return False

        # 경로 재지정이나 링크로 다른 저장소와 임시 폴더를 변경하는 호출을 차단한다.
        root = (base / options.get("--root", ".")).resolve()
        if root != project_root(base).resolve():
            return False
        folder = root / TASK_REL / task
        outputs = [root / TASK_INDEX_REL, *(folder / f"{kind}.md" for kind in {"status", *kinds})]
        return all(path.resolve() == path and (not path.is_file() or path.stat().st_nlink == 1)
                   for path in outputs)
    except (OSError, ValueError):
        return False


REASON_CHECK_ERROR = "훅 검사에서 오류가 발생하여 호출이 차단되었습니다. 같은 호출을 다시 시도하고 반복되면 hook 입력과 로그를 확인하십시오."


# 질문 도구는 출력 없이 둔다(None). PreToolUse 검사를 어긴 호출은 사유와 함께 deny dict, 통과한 호출은 allow이다.
# Claude의 세션 경로 밖 접근과 git 쓰기, 비가역 작업, PR 생성, 병합, 닫기는 None으로 두어 승인 창을 유지한다.
# Claude의 bypassPermissions에서는 승인 대상이 아닌 git 쓰기도 allow이다. 저장소를 바꾸는 환경 변수를 대입한 git rm, mv는 제외한다.
def decide(data: dict, runner: str) -> str | dict | None:
    name = data.get("tool_name")
    if name in QUESTION:
        return None
    from sub_path import OutsideReason
    from tool_guard.index import check
    reason = check(data, runner)
    if runner == "claude" and isinstance(reason, OutsideReason):
        return None
    if reason is not None:
        return {"behavior": "deny", "message": reason}
    command = bash_command(data) if name in SHELLS else ""
    if git_write(command):
        verdict = implementer_git(data)
        redirected = GIT_TARGET_ENV.search(command) and any(GIT_IMPLEMENT.match(call) for call in git_calls(command))
        if (verdict is None and runner == "claude" and data.get("permission_mode") == "bypassPermissions"
                and not needs_prompt(command) and not redirected):
            return "allow"
        return verdict
    if needs_prompt(command):
        return None
    return "allow"


REASON_GIT_ORIGIN = "git rm, git checkout, git mv는 linked worktree에서만 실행하십시오. 원본 checkout에서는 rm과 Edit를 사용하십시오."
REASON_GIT_C = "git -C 없이 linked worktree 안에서 실행하십시오."
# 구현 담당에게 linked worktree에서만 허용하는 git 쓰기 커맨드와 -C 지정 형식
GIT_IMPLEMENT = re.compile(r"^git\s+(?:-c\s+)?(?:rm|mv|checkout\s+--)(?=\s|$)")
GIT_IMPLEMENT_C = re.compile(r"^git\s+-C\s+\S+\s+(?:rm|mv|checkout)(?=\s|$)")


# git이 작업 대상 저장소나 index를 바꿀 수 있는 환경 변수 대입이다.
GIT_TARGET_ENV = re.compile(r"(?<![\w$])GIT_[A-Z_]+=")


# 구현 담당(worker, documenter)의 git rm, mv, checkout -- 커맨드는 원본 checkout이면 감싸거나 결합한 형태도 deny이다.
# 작업 위치가 linked worktree인 단일 커맨드는 allow이다.
# 그 밖의 세션과 git 쓰기, 저장소를 바꾸는 환경 변수를 대입한 커맨드는 None으로 두어 승인 창을 유지한다.
def implementer_git(data: dict) -> str | dict | None:
    from sub_role import resolve_role
    if main_session(data) or resolve_role(data) not in ("worker", "documenter"):
        return None
    command = bash_command(data)
    parts, calls = command_parts(command), git_calls(command)
    single = len(parts) == 1 and len(calls) == 1
    if single and GIT_IMPLEMENT_C.match(parts[0]):
        return {"behavior": "deny", "message": REASON_GIT_C}
    if not any(GIT_IMPLEMENT.match(call) for call in calls):
        return None
    # linked worktree로 이동한 뒤 실행하는 커맨드는 승인 창에서 결정한다.
    from sub_path import cd_targets
    places = [data.get("cwd"), *(target for _, target, _ in cd_targets(command, Path(data.get("cwd") or ".")) if target)]
    if not any((project_root(place) / ".git").is_file() for place in places):
        return {"behavior": "deny", "message": REASON_GIT_ORIGIN}
    return "allow" if single and GIT_IMPLEMENT.match(parts[0]) and not GIT_TARGET_ENV.search(command) else None


# stdin의 hook 입력을 판정하고 allow 또는 deny이면 JSON을 출력한다. 판정 중 예외는 검사 오류 사유의 deny이다. 항상 0을 반환한다.
def main() -> int:
    runner = setup_runner()

    # 판정 중 예외는 검사 오류 사유로 deny한다.
    try:
        verdict = decide(json.load(sys.stdin), runner)
    except Exception:
        verdict = {"behavior": "deny", "message": REASON_CHECK_ERROR}
    if verdict:
        decision = {"behavior": verdict} if isinstance(verdict, str) else verdict
        json.dump({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}},
                  sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
