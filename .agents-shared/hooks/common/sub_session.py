"""Claude transcript와 Codex rollout 대화 기록을 읽는 공용 함수이다.

호출자: 
- .agents-shared/hooks/check_tool_use.py
- .agents-shared/hooks/check_response_quality.py
- .agents-shared/hooks/save_subagent_report.py
- .agents-shared/hooks/check_tool_use/ 모듈
입력: hook 입력 dict, 대화 기록 경로
반환:
- read_session은 항목 dict 목록, 
- session_path와 agent_transcript는 경로 문자열
- question_answers는 (질문 dict, 답 문자열) 목록, reply_pairs는 (직전 에이전트 응답, 사용자 메시지) 목록
- stop_pick은 중단 판정 요청 답장으로 고른 후속 작업 문장 또는 None
- turn은 (마지막 사용자 메시지, 직전 에이전트 텍스트, 현재 턴 항목) 튜플
- user_messages는 세션 전체 사용자 메시지 문자열 목록
- 차단 사유 문자열은 없음
한계: 읽을 수 없는 기록 줄은 건너뛰고 빈 목록을 반환할 수 있다. Codex 질문 답은 출력 JSON의 answers를 질문 id로 나누고, JSON이 아니면 출력 문자열 전체이다.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

CODEX_SESSIONS = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
INJECTED = ("# AGENTS.md instructions", "<environment_context", "<user_instructions")
QUESTION_TOOLS = ("AskUserQuestion", "request_user_input")
# hook이 거부한 도구 호출의 오류 결과 문구이다.
HOOK_PROMPT = re.compile(r"<hook_prompt\b(?=[^>]*\bhook_run_id\s*=)[^>]*>.*?</hook_prompt\s*>", re.S)
# Claude Code가 사용자 메시지 자리에 넣는 하네스 알림이다. 사용자 발화로 보지 않는다.
HARNESS = ("<task-notification>", "<agent-message","<local-command-", "<command-name>", "<command-message>",
           "Base directory for this skill", "Stop hook feedback", "PreToolUse:", "PostToolUse:", "SubagentStop hook feedback",
           "Skill /", "(Re-invocation of /", "Another Claude session sent a message", "<system-reminder>",
           "This session is being continued from a previous conversation")


# 공백을 한 칸으로 줄이고 앞뒤를 자른다.
def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# runner에 맞는 대화 기록 경로를 반환한다. Codex는 rollout 파일을 먼저 찾는다.
def session_path(data: dict, runner: str) -> str:
    if runner == "codex":
        found = next(CODEX_SESSIONS.glob(f"**/rollout-*-{data.get('session_id', '')}.jsonl"), None)
        if found:
            return str(found)
    return data.get("transcript_path", "")


# 서브에이전트 기록 경로이다. agent_transcript_path가 없으면 <세션 폴더>/subagents/agent-<agent_id>.jsonl이다.
def agent_transcript(data: dict) -> str:
    # 기록 경로가 입력에 있으면 그대로 쓴다.
    path = data.get("agent_transcript_path")
    if path:
        return path

    # 부모 기록 폴더의 subagents 폴더에서 agent id로 찾는다.
    parent, agent = data.get("transcript_path"), data.get("agent_id")
    if parent and agent:
        found = Path(parent).with_suffix("") / "subagents" / f"agent-{agent}.jsonl"
        if found.is_file():
            return str(found)
    return ""


# Claude의 Stop 차단 사유를 반환한다. 다른 이벤트이면 빈 문자열이다.
def claude_stop(row: dict) -> str:
    att = row.get("attachment")
    if row.get("type") != "attachment" or not isinstance(att, dict) or att.get("type") != "hook_blocking_error":
        return ""
    if att.get("hookEvent") == "Stop" or att.get("hookEventName") == "Stop" or str(att.get("hookName") or "").startswith("Stop"):
        error = att.get("blockingError")
        error = error.get("blockingError") if isinstance(error, dict) else error
        return error if isinstance(error, str) else ""
    return ""


# Claude transcript 한 줄을 {role, text, calls, results, ids, replies} 항목으로 바꾼다. 하네스가 넣은 항목은 None이다.
# ids는 calls와 같은 순서의 호출 id, replies는 {호출 id: {질문 문장: 답}}이다.
def _claude_entry(d: dict) -> dict | None:
    # 작업 도중 보낸 사용자 메시지는 queued_command attachment의 prompt에 남으므로 사용자 항목으로 읽는다.
    att = d.get("attachment")
    if error := claude_stop(d):
        return {"role": "harness", "text": "", "calls": [], "results": [], "ids": [], "replies": {},
                "stop": {"reason": error, "turn_id": None, "create_time": d.get("timestamp")}}
    if d.get("type") == "attachment" and isinstance(att, dict) and att.get("type") == "queued_command":
        # commandMode가 prompt인 항목만 사용자 메시지이다. task-notification 등은 하네스 항목이다.
        if (att.get("commandMode") or d.get("commandMode")) != "prompt":
            return None
        prompt = att.get("prompt")
        text = prompt if isinstance(prompt, str) else "\n".join(
            b.get("text", "") for b in prompt or [] if isinstance(b, dict) and b.get("type") == "text")
        return {"role": "user", "text": text, "calls": [], "results": [], "ids": [], "replies": {}, "outcomes": {},
                "queued": True}

    # 메시지 본문을 꺼낸다.
    msg = d.get("message") or {}
    content = msg.get("content") or []
    # isMeta와 sourceToolUseID가 붙은 user 항목은 스킬 본문처럼 하네스가 넣은 내용이다.
    # isCompactSummary가 붙은 user 항목은 맥락 압축 요약이라 사용자 메시지가 아니다.
    if d.get("type") not in ("user", "assistant") or d.get("isMeta") or d.get("sourceToolUseID") or d.get("isCompactSummary"):
        return None

    # 내용 블록에서 도구 결과 문자열을 추출한다.
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else [b for b in content if isinstance(b, dict)]
    results = []
    replies = {}
    outcomes = {}
    for b in blocks:
        if b.get("type") == "tool_result":
            outcomes[b.get("tool_use_id")] = not b.get("is_error", False)
            # 질문 도구 결과의 answers 값을 호출 id로 보관한다.
            meta = d.get("toolUseResult")
            answers = meta.get("answers") if isinstance(meta, dict) else None
            replies[b.get("tool_use_id")] = answers if isinstance(answers, dict) and not b.get("is_error") else {}
            body = b.get("content")
            results.append(body if isinstance(body, str) else
                           "\n".join(x.get("text", "") for x in body or [] if isinstance(x, dict)))

    # 텍스트, 도구 호출, 결과를 한 항목으로 묶는다.
    return {"role": d["type"], "text": "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text"),
            "calls": [(b.get("name"), b.get("input") or {}) for b in blocks if b.get("type") == "tool_use"],
            "results": [r for r in results if r.strip()],
            "ids": [b.get("id") for b in blocks if b.get("type") == "tool_use"], "replies": replies, "outcomes": outcomes,
            "phase": {"tool_use": "commentary", "end_turn": "final_answer"}.get(msg.get("stop_reason"))}


# Codex rollout 한 줄을 {role, text, calls, results, ids, replies} 항목으로 바꾼다. 대화와 관계없는 줄은 None이다.
def _codex_entry(d: dict) -> dict | None:
    # 응답 항목이 아닌 줄은 건너뛴다.
    p = d.get("payload") or {}
    if d.get("type") != "response_item":
        return None

    # 함수 호출은 도구 호출 항목으로 바꾼다.
    if p.get("type") == "function_call":
        try:
            args = json.loads(p.get("arguments") or "{}")
        except ValueError:
            args = {}
        return {"role": "assistant", "text": "", "calls": [(p.get("name"), args)], "results": [],
                "ids": [p.get("call_id")], "replies": {}}

    # 사용자 정의 도구 호출(셸 exec)은 입력 문자열을 도구 호출 항목으로 바꾼다.
    if p.get("type") == "custom_tool_call":
        return {"role": "assistant", "text": "", "calls": [(p.get("name"), {"input": p.get("input") or ""})], "results": [],
                "ids": [p.get("call_id")], "replies": {}}

    # 함수 호출 출력은 결과 항목으로 바꾼다.
    if p.get("type") in ("function_call_output", "custom_tool_call_output"):
        out = p.get("output")
        out = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False) if out else ""
        return {"role": "user", "text": "", "calls": [], "results": [out] if out.strip() else [],
                "ids": [], "replies": {p.get("call_id"): {"": out}} if out.strip() and not p.get("is_error") else {},
                "outcomes": {p.get("call_id"): not p.get("is_error", False)}}

    # 사용자와 에이전트 메시지는 텍스트 항목으로 바꾸고, 주입된 지침과 hook 알림 요소는 뺀다.
    if p.get("type") == "message" and p.get("role") in ("user", "assistant"):
        meta = p.get("internal_chat_message_metadata_passthrough") or {}
        meta = meta if isinstance(meta, dict) else {}
        items = meta.get("content_item_metadata") or []
        items = items if isinstance(items, list) else []
        texts, stop = [], None
        for index, block in enumerate(p.get("content") or []):
            if not isinstance(block, dict):
                continue
            text = block.get("text") or ""
            provenance = (items[index].get("provenance") or {}) if index < len(items) and isinstance(items[index], dict) else {}
            provenance = provenance if isinstance(provenance, dict) else {}
            if (p["role"] == "user" and block.get("type") == "input_text"
                    and provenance.get("type") == "harness" and provenance.get("hook") is True):
                for prompt in HOOK_PROMPT.finditer(text):
                    if re.search(r'''\bhook_run_id\s*=\s*["']stop:''', prompt[0].split(">", 1)[0]):
                        reason = prompt[0].split(">", 1)[1].rsplit("</hook_prompt", 1)[0].strip()
                        stop = {"reason": reason, "turn_id": meta.get("turn_id"), "create_time": meta.get("create_time")}
                text = HOOK_PROMPT.sub("\n", text).strip()
            texts.append(text)
        text = "\n".join(texts)
        if p["role"] == "user" and text.startswith(INJECTED):
            return None
        return {"role": "harness" if stop and not text.strip() else p["role"], "text": text, "calls": [], "results": [], "ids": [], "replies": {},
                "channel": p.get("channel"), "phase": p.get("phase"), "turn_id": meta.get("turn_id"), "stop": stop}
    return None


# 대화 기록 파일을 줄 순서대로 항목으로 바꿔 내보내는 반복자이다. 읽을 수 없으면 아무것도 내보내지 않는다.
# 해석할 수 없는 줄은 role이 "broken"인 빈 항목으로 내보내고 원래 내용은 복원하지 않는다. 빈 줄은 건너뛴다.
def iter_session(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                    if not isinstance(d, dict):
                        raise ValueError
                except ValueError:
                    yield {"role": "broken", "text": "", "calls": [], "results": [], "ids": [], "replies": {}, "broken": True}
                    continue
                entry = (_codex_entry if "payload" in d else _claude_entry)(d)
                if entry and (entry["text"].strip() or entry["calls"] or entry.get("results") or entry.get("outcomes") or entry.get("stop")):
                    entry["timestamp"] = recorded_time(d.get("timestamp"))
                    yield entry
    except OSError:
        return


# 대화 기록 파일을 항목 목록으로 읽는다. 읽을 수 없으면 빈 목록이다.
def read_session(path: str) -> list[dict]:
    return list(iter_session(path))


# 실제 이벤트 timestamp를 기록 시각으로 변환한다. 없거나 잘못된 값은 빈 문자열이다.
def recorded_time(value) -> str:
    try:
        stamp = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            return ""
        return stamp.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return ""


# 현재 사용자 턴의 Claude Stop 사유 또는 provenance가 검증된 Codex Stop 사유이다.
def previous_stop_reason(path: str) -> str:
    reason, active_turn = "", None
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            entry = (_codex_entry if "payload" in row else _claude_entry)(row)
            if entry and user_messages([entry]):
                reason, active_turn = "", entry.get("turn_id")
            elif (entry and entry["role"] == "assistant" and not active_turn
                  and entry.get("phase") in (None, "final_answer") and entry.get("channel") in (None, "final")):
                active_turn = entry.get("turn_id")
            if entry and entry.get("stop") and (not active_turn or entry["stop"].get("turn_id") in (None, active_turn)):
                reason = entry["stop"]["reason"]
            attachment = row.get("attachment") or {}
            if row.get("type") == "attachment" and attachment.get("type") == "hook_blocking_error":
                # Stop 이외 hook 오류는 직전 workflow block의 근거가 아니다.
                event = attachment.get("hookEvent") or attachment.get("hookEventName")
                if event == "Stop" or str(attachment.get("hookName") or "").startswith("Stop"):
                    error = attachment.get("blockingError")
                    if isinstance(error, dict):
                        error = error.get("blockingError")
                    reason = error if isinstance(error, str) else ""
    except (OSError, ValueError, TypeError):
        return ""
    return reason


# Codex request_user_input 출력 JSON의 `answers`에서 질문 id의 답 문자열을 구한다. selected 값과 other 값을 쉼표로 잇고 없으면 빈 문자열이다.
def _codex_answer(output: str, qid: str) -> str:
    try:
        payload = json.loads(output)
        if payload.get("error") or payload.get("isError"):
            return ""
        answers = payload.get("answers")
        entry = answers.get(qid) if isinstance(answers, dict) else None
    except (ValueError, AttributeError):
        return ""
    if isinstance(entry, str):
        return entry
    if not isinstance(entry, dict):
        return ""
    listed = entry.get("answers")
    if isinstance(listed, list):
        return ", ".join(str(v) for v in listed if str(v).strip())
    picked = entry.get("selected") or []
    values = [str(v) for v in (picked if isinstance(picked, list) else [picked])] + [str(entry.get("other") or "")]
    return ", ".join(v for v in values if v.strip())


# 질문 도구 호출과 같은 id의 결과에 답이 있는 (질문 dict, 답 문자열) 목록이다. 다른 도구 결과와 답 없는 결과는 답으로 보지 않는다.
# Codex 출력이 answers JSON이면 질문 id로 질문별 답을 나누고, 아니면 출력 문자열 전체를 답으로 본다.
def question_answers(entries: list[dict]) -> list[tuple[dict, str]]:
    # 호출 id별 결과 답을 집계한다.
    replies = {}
    for entry in entries:
        replies.update(entry.get("replies") or {})
    out = []

    # 질문 도구 호출마다 같은 id의 결과에서 질문별 답을 찾는다.
    for entry in entries:
        for (name, args), call_id in zip(entry["calls"], entry.get("ids") or []):
            if name not in QUESTION_TOOLS or call_id not in replies:
                continue
            for q in (args or {}).get("questions") or []:
                if not isinstance(q, dict):
                    continue
                reply = replies[call_id]
                raw = reply.get("")
                if raw is not None and q.get("id") and '"answers"' in raw:
                    answer = _codex_answer(raw, q["id"])
                else:
                    answer = reply.get(q.get("question")) or raw
                if answer and str(answer).strip():
                    out.append((q, str(answer)))
    return out


# PostToolUse 입력의 질문 목록과 tool_response로 (질문 dict, 답 문자열) 목록을 만든다.
# Claude는 {"answers": {질문 문장: 답}}, Codex는 문자열 또는 객체 JSON {"answers": {질문 id: {"answers": [...]}}}이다.
def response_answers(questions, response) -> list[tuple[dict, str]]:
    # 응답을 JSON 문자열로 맞추고 answers를 꺼낸다.
    raw = response if isinstance(response, str) else json.dumps(response or {}, ensure_ascii=False)
    try:
        payload = json.loads(raw)
        if payload.get("error") or payload.get("isError"):
            return []
        answers = payload.get("answers")
    except (ValueError, AttributeError):
        answers = None

    # 질문마다 답을 찾는다. answers가 없으면 출력 전체를 답으로 본다.
    out = []
    for q in questions if isinstance(questions, list) else []:
        if not isinstance(q, dict):
            continue
        if isinstance(answers, dict):
            answer = answers.get(q.get("question"))
            if not isinstance(answer, str) and q.get("id"):
                answer = _codex_answer(raw, q["id"])
        else:
            answer = raw
        if answer and str(answer).strip():
            out.append((q, str(answer)))
    return out


# 중단 판정 요청 응답의 머리줄, 후속 작업 선택 절 제목과 선택 항목 줄
STOP_HEAD = "[common: stop]"
STOP_OPTIONS = "### 후속 작업 선택"
STOP_OPTION = re.compile(r"(?m)^(\d+)\. (.+)$")
# 중단 판정 요청에 대한 사용자 답장. 후속 작업 번호만 쓰거나 `0. <사용자정의 계획>`을 쓴다.
STOP_PICK = re.compile(r"^\s*(?:(\d+)|0\.\s+(\S[\s\S]*?))\s*$")


# 사용자 메시지마다 (직전 에이전트 응답, 사용자 메시지) 목록이다. 하네스 알림은 사용자 메시지로 보지 않는다.
def reply_pairs(entries: list[dict]) -> list[tuple[str, str]]:
    pairs, response = [], ""
    for e in entries:
        if e["role"] == "assistant" and e["text"].strip():
            response = e["text"].strip()
        elif e["role"] == "user" and e["text"].strip() and not e["text"].lstrip().startswith(HARNESS):
            pairs.append((response, e["text"].strip()))
            response = ""
    return pairs


# 직전 응답이 중단 판정 요청이고 사용자 답장이 후속 작업 번호나 사용자정의 계획이면 고른 후속 작업 문장을 반환한다.
# 그 밖의 답장과 응답에 없는 번호는 None이다.
def stop_pick(response: str, message: str) -> str | None:
    pick = STOP_PICK.match(message)
    if not response.lstrip().startswith(STOP_HEAD) or not pick:
        return None
    if pick[2]:
        return pick[2]
    return dict(STOP_OPTION.findall(response.partition(STOP_OPTIONS)[2])).get(pick[1])


# 서브에이전트가 마지막으로 SubagentHandback에 넘긴 보고이다.
# SubagentStop의 last_assistant_message에는 이 보고가 없다.
def handback_report(path: str) -> str:
    calls = [c for e in read_session(path) for c in e["calls"] if c[0] == "SubagentHandback"]
    return str(calls[-1][1].get("message") or "").strip() if calls else ""


# (턴을 시작한 사용자 메시지, 그 직전 에이전트 텍스트, 그 뒤 현재 턴 항목)을 반환한다.
def turn(entries: list[dict]) -> tuple[str, str, list[dict]]:
    # 턴을 시작한 마지막 사용자 발화 위치를 찾는다.
    # 작업 중 받은 메시지(Claude queued 항목, Codex의 같은 turn_id 메시지)는 턴 시작으로 보지 않는다.
    said = lambda e: e["role"] == "user" and e["text"].strip() and not e["text"].lstrip().startswith(HARNESS)
    last, turn_id = -1, None
    for i, e in enumerate(entries):
        if not said(e) or e.get("queued") or (turn_id is not None and e.get("turn_id") == turn_id):
            continue
        last, turn_id = i, e.get("turn_id")

    # 그 직전 턴의 에이전트 텍스트를 결합한다.
    before = entries[:last]
    first = max((i for i, e in enumerate(before) if e["role"] == "user" and e["text"].strip()), default=-1)
    previous = "\n".join(e["text"] for e in before[first + 1:] if e["role"] == "assistant")
    return (entries[last]["text"] if last >= 0 else ""), previous, entries[last + 1:]



# 세션 기록 전체의 사용자 메시지 목록이다. 하네스 알림과 주입된 지침은 뺀다.
def user_messages(entries: list[dict]) -> list[str]:
    return [e["text"] for e in entries if e["role"] == "user" and e["text"].strip() and not e["text"].lstrip().startswith(HARNESS)]


# 대화 기록 경로를 반환한다. 입력에 없으면 session_id로 찾는다.
def transcript_of(data: dict, runner: str) -> str:
    return data.get("transcript_path") or (session_path(data, runner) if data.get("session_id") else "")


INLINE_CODE = re.compile(r"`+[^`\n]*`+|\"[^\"\n]*\"|“[^”\n]*”|'[^'\n]*'|‘[^’\n]*’")
FENCE = re.compile(r"^\s*(```|~~~)")
# hook 메시지에 표시하는 문구에서 지운 인용 자리의 표시
QUOTE_MASK = "..."


# 코드 블록을 빼고 인라인 코드와 따옴표 인용을 mask로 바꾼 본문을 반환한다. mask를 주지 않으면 인용을 지운다.
def plain(text: str, mask: str = "") -> str:
    out, fence = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            fence = not fence
        elif not fence:
            out.append(INLINE_CODE.sub(mask, line))
    return "\n".join(out)
