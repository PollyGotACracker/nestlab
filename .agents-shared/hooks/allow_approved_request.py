#!/usr/bin/env python3
"""PermissionRequest: 세션별로 도구 호출의 자동 허용 여부를 판정한다."""
from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from pathlib import Path

# 같은 이름 폴더의 모듈과 공용 모듈 폴더를 불러온다.
sys.path.insert(0, str(Path(__file__).resolve().parent / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "check_tool_use"))

from sub_docs import RESPONSE_FORMS, RESPONSE_TEMPLATES, project_root
from sub_paths import CODE_ROOT, HOOK_REL, ROOT
from sub_role import main_session
from sub_session import QUESTION_TOOLS
from sub_write import SHELLS, SUBCOMMAND, bash_command, command_parts, git_calls, git_write_reason, needs_prompt, plain
from sub_task_docs import STAGES as TASK_DOCS_STAGES, TASK_ID
from sub_task_launchers import LAUNCHERS, trusted_launcher

# 승인 여부와 무관하게 허용하는 검증 커맨드 목록
ALLOW_LIST = ("python -m unittest *", "python3 -m unittest *", "py -m unittest *",
              f"python {HOOK_REL}/tests/test_*.py", f"python {HOOK_REL}/tests/test_*.py *",
              "python tools/tests/test_set_hooks.py", "python tools/check_doc_rule.py",
              "python tools/set_skills.py check", "python ../tools/check_doc_rule.py",
              "python ../tools/set_skills.py check")
# 허용 목록 대조 전에 지우는 인터프리터 옵션(바이트코드 미기록 -B, 실행 모드 -X 값)
INTERPRETER_OPTIONS = re.compile(r"^((?:python3?|py)(?:\.exe)?)(?:\s+(?:-B|-X\s+\S+))+(?=\s)")
# 단일 커맨드가 아님을 나타내는 문자(하위 커맨드 구분자, 치환, 리다이렉트)
COMPOUND = re.compile(r"[`<>\n]|\$\(")
# 승인 창 없이 질문을 전달해야 하는 도구
QUESTION = QUESTION_TOOLS + ("ExitPlanMode",)
TASK_DOCS_HOME = Path.home()
TASK_DOCS_ID = re.compile(r"\d{8}-\d{6}-[a-z0-9]+(?:-[a-z0-9]+)*")


# 원본 작업 문서 생성기나 응답 생성기의 허용 인자 단일 호출이면 True이다. 문서 출력 경로는 현재 프로젝트나 OS 임시 경로이다.
# 응답 생성기는 템플릿 출력과 표준 입력을 사용하는 응답 생성만 허용한다.
def task_docs_command(command: str, cwd: str | Path | None = None) -> bool:
    command = command.strip()
    if command.startswith("& "):
        command = command[2:].lstrip()
    if SUBCOMMAND.search(plain(command)) or COMPOUND.search(command) or "$" in command or "%" in command:
        return False
    try:
        tokens = shlex.split(command, posix=False)
        for token in tokens:
            quoted = len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'"
            if not quoted and any(mark in token for mark in "*?[]{}"):
                return False
        args = [token[1:-1] if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'" else token
                for token in tokens]
        if not args:
            return False
        executable = args.pop(0)
        base = Path(cwd or Path.cwd()).resolve()
        name = executable.removesuffix(".cmd")
        if not trusted_launcher(executable, TASK_DOCS_HOME):
            if executable not in ("python", "python3", "py", "python.exe", "python3.exe", "py.exe") \
                    and Path(executable).resolve() != Path(sys.executable).resolve():
                return False
            if args and args[0] == "-B":
                args.pop(0)
            if args[:2] == ["-X", "utf8"]:
                del args[:2]
            script = (base / args.pop(0)).resolve() if args else None
            name = next((key for key, path in LAUNCHERS.items() if (ROOT / path.relative_to(CODE_ROOT)).resolve() == script), None)
            if not name or not script.is_relative_to(project_root(base).resolve()):
                return False
        if args in (["--help"], ["-h"]):
            return True
        if name == "nestlab-task-responses":
            if len(args) == 1:
                return args[0] in RESPONSE_FORMS
            if len(args) == 2 and args[0] == "--print-template":
                return args[1] in RESPONSE_TEMPLATES
            # 구현 승인 템플릿은 작업 문서 원문으로 채워 출력할 수 있다. 읽기만 하는 출력이다.
            return len(args) == 4 and args[:3] == ["--print-template", "plan-implement", "--task"] \
                and bool(TASK_ID.fullmatch(args[3]))
        # 기존 작업을 색인의 현재 진행 작업으로 지정한다. 작업 단계는 바꾸지 않는다.
        if name == "nestlab-task-select":
            return len(args) == 2 and args[0] == "--task" and bool(TASK_DOCS_ID.fullmatch(args[1]))
        if len(args) not in (6, 8):
            return False
        options = {}
        for key, value in zip(args[::2], args[1::2]):
            if key not in ("--task", "--title", "--stage", "--root") or key in options:
                return False
            options[key] = value
        task, title, stage = (options.get(key, "") for key in ("--task", "--title", "--stage"))
        if not TASK_DOCS_ID.fullmatch(task) or not title.strip() or stage not in TASK_DOCS_STAGES:
            return False
        root_value = options.get("--root", "")
        if root_value.startswith("~") or any(mark in root_value for mark in "*?[]"):
            return False
        project = project_root(base).resolve()
        root = (base / options.get("--root", ".")).resolve()
        folder = root / ".agent-logs" / "task" / task
        from sub_path import in_temp
        temporary = in_temp(str(root))
        return (root == project or temporary) and all(
            path.resolve().is_relative_to(root) for path in [folder, *(folder / f"{kind}.md" for kind in TASK_DOCS_STAGES[stage])])
    except (OSError, ValueError):
        return False


# 글롭 패턴(`*`만 와일드카드)을 전체 일치 정규식으로 바꾼다.
def glob_re(pattern: str) -> re.Pattern:
    return re.compile(".*".join(re.escape(p) for p in pattern.split("*")), re.S)


# 커맨드가 허용 목록과 일치하면 True이다. 하위 커맨드가 여럿인 커맨드는 일치로 보지 않는다.
def in_allow_list(command: str, cwd: str | Path | None = None) -> bool:
    command = command.strip()
    if task_docs_command(command, cwd):
        return True
    if SUBCOMMAND.search(command) or COMPOUND.search(command):
        return False
    command = INTERPRETER_OPTIONS.sub(r"\1", command)
    return any(glob_re(a).fullmatch(command) for a in ALLOW_LIST)


REASON_CHECK_ERROR = "훅 검사에서 오류가 발생하여 호출이 차단되었습니다. 같은 호출을 다시 시도하고 반복되면 hook 입력과 로그를 확인하십시오."


# 질문 도구는 출력 없이 둔다(None). PreToolUse 검사를 어긴 호출은 사유와 함께 deny dict, 통과한 호출은 allow이다.
# git 쓰기, 비가역 작업과 PR 생성, 병합, 닫기는 통과해도 None으로 두어 승인 창을 유지한다.
# Claude의 bypassPermissions에서는 승인 대상이 아닌 git 쓰기도 allow이다. 저장소를 바꾸는 환경 변수를 대입한 git rm, mv는 제외한다.
def decide(data: dict, runner: str) -> str | dict | None:
    name = data.get("tool_name")
    if name in QUESTION:
        return None
    from check_tool_use import check
    reason = check(data, runner)
    if reason is not None:
        return {"behavior": "deny", "message": reason}
    command = bash_command(data) if name in SHELLS else ""
    if git_write_reason(command):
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
    # 입출력 인코딩을 UTF-8로 맞추고 인자를 읽는다.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--runner", choices=("claude", "codex"), required=True)
    runner = parser.parse_args().runner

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
