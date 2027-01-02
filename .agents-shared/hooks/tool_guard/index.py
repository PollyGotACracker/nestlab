#!/usr/bin/env python3
"""PreToolUse: 도구 사용 규칙을 위반한 호출을 사전에 차단한다."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS), str(Path(__file__).resolve().parent)]

from permission_handler.index import implementer_git, task_docs_command
from sub_call import is_followup, is_spawn
from sub_commit import commit_reason
from sub_docs import project_root
from sub_input import check_input, research_retry_reason, send_message_reason
from sub_role import director_main, main_session, resolve_role, project_session
from sub_runner import setup_runner
from sub_path import GitCheckError, OutsideReason, check_paths
from sub_scope import READONLY, REASON_USER_QUOTE, check_write, user_quote
from sub_question import WAITING_HEAD, check_question, waiting_messages
from sub_session import QUESTION_TOOLS, session_path
from sub_write import (RETRY, SHELLS, bash_command, bash_write_reason, codex_form_reason, description_reason,
                       git_write, is_write_bash, needs_prompt, plain, SUBCOMMAND, targets)


# 사유를 PreToolUse deny 출력 dict로 만든다.
def deny(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


REASON_FORK = 'fork_turns를 "none"으로 지정하지 않은 spawn_agent는 대화 맥락을 복제하므로 허용하지 않습니다. ' + RETRY

# Codex spawn_agent가 대화 맥락을 복제하면 차단한다(Claude `Agent(fork)` deny 대응).
def check_fork(data: dict, runner: str) -> str | None:
    if runner != "codex" or data.get("tool_name") == "Agent" or not is_spawn(data.get("tool_name")):
        return None
    if (data.get("tool_input") or {}).get("fork_turns") != "none":
        return REASON_FORK
    return None


REASON_SCRIPT = "director는 조회 커맨드와 검증된 nestlab 작업 로그 커맨드만 실행할 수 있습니다."
# 도구가 파일을 생성하거나 추가 프로그램을 실행할 수 있는 옵션은 제외한다.
READ_COMMAND = re.compile(
    r"^(?:cat|head|tail|ls|pwd|wc|rg|grep|Get-(?:Content|ChildItem|Item|Location|Date|Command|FileHash)"
    r"|Select-(?:String|Object)|Measure-Object|Sort-Object|Group-Object|Format-(?:Table|List)|Out-String"
    r"|Test-Path|Resolve-Path|Join-Path|Split-Path|git\s+(?:--no-pager\s+)?(?:status|diff|show|log|ls-files|ls-tree|rev-parse))(?=\s|$)", re.I)
UNSAFE_ARGUMENT = re.compile(
    r"(?:^|\s)(?:--(?:pre|hostname-bin|out\w*|ext-diff|textconv|exec|open-files-in-pager)(?=\s|=|$)"
    r"|-o\S*)", re.I)


# director의 셸 호출은 검증된 단독 도구 또는 조회 전용 커맨드만 허용한다.
def script_reason(command: str, cwd: str | Path | None = None) -> str | None:
    if task_docs_command(command, cwd):
        return None
    visible = plain(command)
    # 인용한 출력 옵션과 커맨드 치환도 검사한다.
    if (not visible.strip() or "$(" in command or "`" in command or re.search(r"[<>(){}]", visible)
            or UNSAFE_ARGUMENT.search(re.sub(r"""['"\\]""", "", command))):
        return REASON_SCRIPT
    if bash_write_reason(command) or is_write_bash(command) or needs_prompt(command):
        return REASON_SCRIPT
    for part in SUBCOMMAND.split(visible):
        if part.strip() and not READ_COMMAND.match(part.strip()):
            return REASON_SCRIPT
    return None


# Claude 메인 세션의 대기 사용자 메시지를 도구 결과와 함께 전달할 문장이다. 없으면 None이다.
# 주입 기록(attachment)에 원문이 남으므로 다음 호출에서는 전달된 메시지로 본다.
# Codex는 hook 입력과 app-server에 대기 입력 정보가 없어 판정하지 않는다.
def waiting_context(data: dict, runner: str) -> str | None:
    path = data.get("transcript_path") or ""
    if runner != "claude" or not path or not main_session(data):
        return None
    messages = waiting_messages(path)
    return (WAITING_HEAD + "\n\n".join(messages)) if messages else None


# 위반 사유를 반환한다. 세션 경로 밖 접근만 남으면 사용자 승인 대상인 OutsideReason을, 통과면 None을 반환한다.
def check(data: dict, runner: str) -> str | None:
    # Codex는 기록 경로가 없으면 세션 id로 찾는다.
    if runner == "codex" and not data.get("transcript_path") and data.get("session_id"):
        data = {**data, "transcript_path": session_path(data, runner)}

    # director의 SendMessage가 서브에이전트에 작업 로그를 지정하면 배정 형식을 확인한다.
    if data.get("tool_name") == "SendMessage":
        return send_message_reason(data) if director_main(data) else None

    # 작업 로그를 지정한 배정과 일반 배정 모두 세션 정보 유출을 검사한다.
    if is_spawn(data.get("tool_name")) or is_followup(data.get("tool_name")):
        if not director_main(data):
            return None
        return check_fork(data, runner) or check_input(data, runner) or research_retry_reason(data, runner)

    # 질문 도구는 재질문과 안 비교 유무를 검사한다.
    if data.get("tool_name") in QUESTION_TOOLS:
        return check_question(data) if project_session(data) else None

    shell = data.get("tool_name") in SHELLS
    command = bash_command(data) if shell else ""

    # 경로 접근은 모든 세션에 검사한다.
    role = resolve_role(data)
    beyond = check_paths(data, runner)
    if beyond and not isinstance(beyond, OutsideReason):
        return beyond
    if shell and role == "director":
        cwd = Path(data.get("cwd") or ".").resolve()
        workdir = (data.get("tool_input") or {}).get("workdir")
        base = (cwd / workdir).resolve() if workdir else cwd
        if workdir and project_root(base) != project_root(cwd):
            return REASON_SCRIPT
        if reason := script_reason(command, base):
            return reason
        # 작업 로그 커맨드로 기록할 내용에도 사용자 메시지 원문 검사를 적용한다.
        if task_docs_command(command, base) and (quote := user_quote(re.findall(r"\"[^\"]*\"|'[^']*'", command), data)):
            return REASON_USER_QUOTE.format(quote=quote)
    if shell and (reason := description_reason(data, runner)):
        return reason

    # 승인 여부와 관계없이 모든 쓰기 대상의 실제 경로를 검사한다. 읽기 전용 역할은 Git 쓰기도 검사한다.
    paths = targets(data)
    if paths is None and role in READONLY and git_write(command):
        paths = []
    if paths is not None:
        reason = check_write(data, role, paths)
        if reason:
            return reason

    # 구현 담당의 원본 checkout git 쓰기는 PermissionRequest가 실행되지 않는 권한 모드에서도 거부한다.
    verdict = implementer_git(data) if shell else None
    if isinstance(verdict, dict):
        return verdict["message"]

    # Codex hook은 승인 창을 요청할 수 없으므로 Codex 규칙이 승인 창을 표시하는 형식만 통과시킨다.
    reason = codex_form_reason(command) if runner == "codex" and prompts(data) else None
    powershell = data.get("tool_name") == "PowerShell" or (runner == "codex" and os.name == "nt")
    return reason or commit_reason(command, powershell) or beyond


# 승인 창에서 결정할 셸 호출이면 True를 반환한다. 구현 담당에게 자동 허용하는 git 커맨드는 제외한다.
def prompts(data: dict) -> bool:
    return data.get("tool_name") in SHELLS and needs_prompt(bash_command(data)) and implementer_git(data) != "allow"


REASON_ASK = "사용자 승인이 필요한 커맨드입니다."


REASON_GIT = "git이 무시하는 파일인지 확인하지 못해 접근을 차단했습니다. " + RETRY
REASON_ERROR = "쓰기 도구 검사 중 오류가 발생하여 쓰기를 차단하였습니다. " + RETRY

# stdin의 hook 입력을 검사하고 위반이면 deny, Claude의 승인 창 대상이면 ask JSON을 출력한다. 항상 0을 반환한다.
def main() -> int:
    runner = setup_runner()

    # 판정 오류로 셸의 실제 쓰기 여부를 모르면 셸 호출도 거부한다.
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    try:
        reason = check(data, runner)
        # Codex는 hook이 승인 창을 요청할 수 없으므로 세션 경로 밖 접근을 거부한다.
        ask = runner == "claude" and (isinstance(reason, OutsideReason) or not reason and prompts(data))
    except GitCheckError:
        json.dump(deny(REASON_GIT), sys.stdout, ensure_ascii=False)
        return 0
    except Exception:
        if isinstance(data, dict) and data.get("tool_name") in (*SHELLS, "Edit", "Write", "NotebookEdit", "apply_patch"):
            json.dump(deny(REASON_ERROR), sys.stdout, ensure_ascii=False)
        return 0
    if reason and not ask:
        json.dump(deny(reason), sys.stdout, ensure_ascii=False)
        return 0

    # 기존 검사를 통과한 Codex 구현 담당의 worktree 생성 커맨드만 변경한다.
    if runner == "codex" and data.get("tool_name") == "Bash" and resolve_role(data) in ("worker", "documenter"):
        from sub_prepare import prepared_command
        try:
            command = prepared_command(data)
        except Exception as error:
            json.dump(deny(f"worktree 준비 실패: {error}"), sys.stdout, ensure_ascii=False)
            return 0
        if command:
            json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                       "updatedInput": {**data["tool_input"], "command": command}}}, sys.stdout, ensure_ascii=False)
            return 0

    # 대기 메시지는 호출을 막지 않고 도구 결과 옆에 전달한다.
    try:
        context = waiting_context(data, runner)
    except Exception:
        context = None
    output = {"permissionDecision": "ask", "permissionDecisionReason": (reason or REASON_ASK).removesuffix(RETRY).strip()} if ask else {}
    if context:
        output["additionalContext"] = context
    if output:
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", **output}}, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
