#!/usr/bin/env python3
"""PreToolUse: 도구 사용 규칙을 위반한 호출을 사전에 차단한다."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

# 같은 이름 폴더의 모듈과 공용 모듈 폴더를 불러온다.
sys.path.insert(0, str(Path(__file__).resolve().parent / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "check_tool_use"))

from allow_approved_request import implementer_git, in_allow_list, task_docs_command
from sub_approval import WRITE_STAGES, approved, check_agent_call, sync_stage, user_message
from sub_call import is_followup, is_spawn
from sub_commit import commit_reason, is_commit
from sub_docs import project_root, section
from sub_input import check_input, research_retry_reason, send_message_reason
from sub_role import director_main, main_session, resolve_role, project_session
from sub_path import GitCheckError, check_paths
from sub_scope import check_write
from sub_question import WAITING_HEAD, check_question, waiting_messages
from sub_session import QUESTION_TOOLS, read_session, session_path, turn, user_messages
from sub_write import (APPROVAL_RETRY, RETRY, SHELLS, bash_command, bash_write_reason, codex_form_reason, command_parts,
                       description_reason, git_write_reason, interpreter_kind, is_write_bash, needs_prompt, targets)
from sub_gate import call_reason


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


REASON_MAIN_BASH = "이 커맨드는 파일을 변경합니다. " + RETRY

# 메인 세션의 쓰기 Bash 커맨드이면 사유를 반환한다. 승인 창에서 결정하는 git 변경 폐기 커맨드와 그 밖의 커맨드는 None이다.
def main_write_reason(command: str) -> str | None:
    return bash_write_reason(command) or (REASON_MAIN_BASH if is_write_bash(command, discard=False) else None)


# director 메인 세션의 쓰기 Bash 커맨드이면 모든 단계에서 사유를 반환한다. 허용 목록과 작업 문서 생성기, 전달 도구 커맨드는 통과한다.
def director_write_reason(command: str, cwd: str | Path | None = None) -> str | None:
    from sub_worktree import transfer_command
    if in_allow_list(command, cwd) or transfer_command(command, project_root(cwd)):
        return None
    return main_write_reason(command)


REASON_SCRIPT = "승인 전에는 허용 목록 밖 python, node 스크립트를 실행할 수 없습니다. " + APPROVAL_RETRY


# 직전 사전 테스트 요청의 방법에 명시한 단독 스크립트 커맨드만 현재 승인 턴에 한 번 허용한다.
def approved_measure(data: dict, command: str) -> bool:
    if not re.fullmatch(r"(?:python3?|py|node)(?:\.exe)? [\w./ -]+", command) or interpreter_kind(command) != "script":
        return False
    entries = read_session(data.get("transcript_path") or "")
    user, _, after = turn(entries)
    if not re.fullmatch(r"(?:사전 동적 테스트 )?승인[.!~]*", user.strip()) or user_messages(after):
        return False
    # 도구 호출이 이미 대화 기록에 있으면 현재 호출 ID만 제외한다.
    for entry in after:
        if entry.get("broken"):
            return False
        for call_id, (name, args) in zip(entry["ids"], entry["calls"]):
            if call_id and call_id == data.get("tool_use_id"):
                continue
            if name in SHELLS and bash_command({"tool_input": args}) == command:
                return False
    before = entries[:len(entries) - len(after) - 1]
    last = next((e for e in reversed(before) if e["text"].strip() or e.get("broken")), None)
    if not last or last["role"] != "assistant":
        return False
    shown = last["text"].strip().replace("\r\n", "\n")
    if not shown.startswith("[common: measure]\n") or "<!--" in shown or "```" in shown:
        return False
    for item in re.split(r"(?m)^- ", section(shown, "동적 테스트 항목"))[1:]:
        if re.search(r"(?m)^  - 시점: 사전$", item):
            method = re.search(r"(?m)^  - 방법: (.+)$", item)
            if method and f"`{command}`" in method[1]:
                return True
    return False


# 하위 커맨드 중 허용 목록 밖 python, node 스크립트(파일, 모듈) 실행이 있으면 사유를 반환한다. 아니면 None이다.
def script_reason(command: str, cwd: str | Path | None = None) -> str | None:
    if in_allow_list(command, cwd):
        return None
    for part in command_parts(command, preserve_quotes=True):
        if re.match(r"^nestlab-task-(?:docs|responses|select)(?:\.cmd)?(?=\s|$)", part):
            if task_docs_command(part, cwd):
                continue
            return REASON_SCRIPT
        # 원래 따옴표와 인자로 단독 호출과 같은 생성기 검사를 적용한다.
        if task_docs_command(part, cwd):
            continue
        if interpreter_kind(part) == "script" and not in_allow_list(part, cwd):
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


# 위반 사유를 반환한다. 통과면 None이다.
def check(data: dict, runner: str) -> str | None:
    # Codex는 기록 경로가 없으면 세션 id로 찾는다.
    if runner == "codex" and not data.get("transcript_path") and data.get("session_id"):
        data = {**data, "transcript_path": session_path(data, runner)}

    # director의 SendMessage는 서브에이전트 수신자에게 배정 형식 외의 입력을 보낼 수 없다.
    if data.get("tool_name") == "SendMessage":
        return send_message_reason(data) if director_main(data) else None

    # 서브에이전트 호출은 승인, fork, 입력 형식, 단계 선행 조건 순으로 검사한다.
    if is_spawn(data.get("tool_name")) or is_followup(data.get("tool_name")):
        if not director_main(data):
            return None
        if is_followup(data.get("tool_name")):
            return check_agent_call(data) or check_input(data, runner) or call_reason(data)
        reason = check_agent_call(data)
        return (reason or check_fork(data, runner) or check_input(data, runner) or research_retry_reason(data, runner)
                or call_reason(data))

    # 질문 도구는 재질문과 안 비교 유무를 검사한다.
    if data.get("tool_name") in QUESTION_TOOLS:
        return check_question(data) if project_session(data) else None

    shell = data.get("tool_name") in SHELLS
    command = bash_command(data) if shell else ""

    # 경로 접근은 모든 세션에 검사한다.
    role = resolve_role(data)
    reason = check_paths(data, runner)
    if reason:
        return reason

    # director 메인의 승인 전 쓰기와 공통 description을 검사한다.
    if shell:
        stage = sync_stage(data, runner) if director_main(data) else None
        turn_approved = stage in WRITE_STAGES if stage else approved(user_message(data, runner))
        write = director_write_reason(command, data.get("cwd")) if director_main(data) else None
        before = git_write_reason(command, discard=False) or script_reason(command, data.get("cwd")) if director_main(data) and not turn_approved else None
        if before == REASON_SCRIPT and stage == "계획" and approved_measure(data, command):
            before = None
        reason = write or before or description_reason(data, runner)
        if reason:
            return reason

    # 쓰기 도구는 역할별 쓰기 범위를 검사한다. director 메인의 git 변경 폐기는 승인 창에서 결정하므로 제외한다.
    paths = targets(data)
    discard_only = shell and director_main(data) and not is_write_bash(command, discard=False)
    if paths is not None and not discard_only:
        reason = check_write(data, role, paths, runner)
        if reason:
            return reason

    # 구현 담당의 원본 checkout git 쓰기는 PermissionRequest가 실행되지 않는 권한 모드에서도 거부한다.
    verdict = implementer_git(data) if shell else None
    if isinstance(verdict, dict):
        return verdict["message"]

    # Codex hook은 승인 창을 요청할 수 없으므로 Codex 규칙이 승인 창을 표시하는 형식만 통과시킨다.
    reason = codex_form_reason(command) if runner == "codex" and prompts(data) else None
    powershell = data.get("tool_name") == "PowerShell" or (runner == "codex" and os.name == "nt")
    return reason or commit_reason(command, powershell)


# 승인 창에서 결정할 셸 호출이면 True를 반환한다. 구현 담당에게 자동 허용하는 git 커맨드는 제외한다.
def prompts(data: dict) -> bool:
    return data.get("tool_name") in SHELLS and needs_prompt(bash_command(data)) and implementer_git(data) != "allow"


REASON_ASK = "사용자 승인이 필요한 커맨드입니다."


REASON_GIT = "git이 무시하는 파일인지 확인하지 못해 접근을 차단했습니다. " + RETRY
REASON_ERROR = "쓰기 도구 검사 중 오류가 발생하여 쓰기를 차단하였습니다. " + RETRY

# 쓰기 도구이거나 쓰기로 판정된 Bash 호출이면 True를 반환한다.
def is_write_call(data) -> bool:
    if not isinstance(data, dict):
        return False
    name = data.get("tool_name")
    if name in SHELLS:
        command = bash_command(data)
        return is_write_bash(command) or is_commit(command)
    return name in ("Edit", "Write", "NotebookEdit", "apply_patch")


# stdin의 hook 입력을 검사하고 위반이면 deny, Claude의 승인 창 대상이면 ask JSON을 출력한다. 항상 0을 반환한다.
def main() -> int:
    # 입출력 인코딩을 UTF-8로 맞추고 인자를 읽는다.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--runner", choices=("claude", "codex"), required=True)
    runner = parser.parse_args().runner

    # 입력을 읽지 못하면 통과한다. git 무시 여부를 확인하지 못한 호출은 deny하고, 그 밖의 검사 오류는 쓰기 호출만 deny한다.
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    try:
        reason = check(data, runner)
        ask = runner == "claude" and not reason and prompts(data)
    except GitCheckError:
        json.dump(deny(REASON_GIT), sys.stdout, ensure_ascii=False)
        return 0
    except Exception:
        if is_write_call(data):
            json.dump(deny(REASON_ERROR), sys.stdout, ensure_ascii=False)
        return 0
    if reason:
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
    output = {"permissionDecision": "ask", "permissionDecisionReason": REASON_ASK} if ask else {}
    if context:
        output["additionalContext"] = context
    if output:
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", **output}}, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
