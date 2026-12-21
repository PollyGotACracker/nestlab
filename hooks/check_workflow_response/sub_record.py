"""요구사항과 구현안, 재구현 요청, 작업 단계와 승인 시각을 경과 문서와 구현 문서에 기록한다.

호출자: hooks/check_workflow_response.py, hooks/record_task_state.py, hooks/record_workflow_stage.py
입력: hook 입력 dict, runner, 작업 문서 경로
반환: 기록한 문서 본문 또는 경로 목록이며 기록 대상이 없으면 변경하지 않는다.
한계: 세션 기록에 확정 답이 있을 때만 기록한다.
"""

from __future__ import annotations

import json
import re
import tempfile
from datetime import datetime
from pathlib import Path

from sub_approval import APPROVED, approval_record_times, stage_of
from sub_docs import project_root, section, sibling, titles
from sub_paths import TASK_REL
from sub_question import split_tag, tasks_of
from sub_session import transcript_of, question_answers, read_session, turn
from sub_spec import apply as apply_spec
from sub_write import PATCH_FILE, read, strings
from sub_form import splice




# 파일 본문에 edit(기존 본문 -> 새 본문)을 적용해 쓴다. 줄바꿈 형식과 인코딩은 원본을 유지하고 바뀐 내용이 없으면 쓰지 않는다.
def rewrite(path: Path, edit) -> None:
    raw = path.read_bytes().decode("utf-8")
    text = raw.replace("\r\n", "\n")
    new = edit(text)
    if new != text:
        path.write_bytes((new.replace("\n", "\r\n") if "\r\n" in raw else new).encode("utf-8"))


# 같은 위반이 반복되면 경과 문서 중단 사유 절 끝에 미해결 줄을 남긴다. 경과 문서가 하나로 정해질 때만 쓴다.
def record_unresolved(docs: list[Path], reason: str) -> None:
    # 기록할 작업 문서가 하나로 정해지지 않으면 기록하지 않는다.
    if len(docs) != 1:
        return

    # 중단 사유 절 끝에 미해결 줄을 덧붙인다. 같은 줄이 있으면 덧붙이지 않는다.
    line = f"- {UNRESOLVED}: {' '.join(reason.split())}"
    tail = lambda body: body.rstrip("\n") + "\n" + line + ("\n\n" if body.endswith("\n\n") else "\n")
    rewrite(docs[0], lambda text: splice(text, "중단 사유", lambda body: body if line in body.splitlines() else tail(body)))


# Codex exec 입력 안 `tools.apply_patch(...)` 호출의 패치 본문 목록이다. 큰따옴표, 작은따옴표, 템플릿 리터럴 인자를 읽고 디코드에 실패한 호출은 건너뛴다.
def exec_patches(source: str) -> list[str]:
    out = []
    escapes = {"n": "\n", "t": "\t", "r": "\r"}
    for m in APPLY_CALL.finditer(source):
        pos = m.end()
        while pos < len(source) and source[pos].isspace():
            pos += 1
        quote = source[pos] if pos < len(source) else ""
        if quote == '"':
            try:
                value = json.JSONDecoder().raw_decode(source, pos)[0]
            except ValueError:
                continue
            out.append(value) if isinstance(value, str) else None
        elif quote in ("'", "`"):
            chars, i = [], pos + 1
            while i < len(source) and source[i] != quote:
                if source[i] == "\\" and i + 1 < len(source):
                    i += 1
                    chars.append(escapes.get(source[i], source[i]))
                else:
                    chars.append(source[i])
                i += 1
            if i < len(source):
                out.append("".join(chars))
    return out


# 쓰기 도구 호출 한 건이 쓴 파일 경로 목록이다. 쓰기 도구가 아니면 빈 목록이다.
def call_paths(name: str, args) -> list[str]:
    if name not in WRITE_TOOLS:
        return []
    patches = ([t for s in strings(args) for t in exec_patches(s)] if name == "exec"
               else list(strings(args)) if name == "apply_patch" else None)
    return ([a or b for s in patches for a, b in PATCH_FILE.findall(s)] if patches is not None
            else [str((args or {}).get("file_path") or "")])


# 이번 도구 호출이 쓴 작업 문서와 같은 작업의 경과 문서 경로를 반환한다. 작업 문서를 쓰지 않은 호출이면 None이다.
def call_status(data: dict) -> Path | None:
    root = project_root(data.get("cwd"))
    last = None
    for p in call_paths(data.get("tool_name") or "", data.get("tool_input")):
        m = STATUS_PATH.search(p.replace("\\", "/"))
        last = m.group(0) if m else last
    path = sibling(root / last, "state") if last else None
    return path if path and path.resolve().is_relative_to(root.resolve()) and path.is_file() else None


# 이번 호출이 쓴 작업과 색인의 현재 진행 작업의 경과 문서 목록이다.
def target_statuses(data: dict) -> list[Path]:
    from sub_task_index import selected_status
    return list(dict.fromkeys(p for p in (call_status(data), selected_status(project_root(data.get("cwd")))) if p))


# 경과 문서 요구사항 목록 항목 본문이다. 결과가 있으면 결과 줄도 쓴다.
def requirement_block(number: int, name: str, goal: str, result: str = "", stamp: str = "") -> str:
    lines = [f"- 요구사항 {number}. {name}", f"  목표: {goal or '기록 없음'}"]
    return "\n".join(lines + ([f"  결과: {result} (사용자 확인 시각: {stamp})"] if result else []))


# 보고 원문은 이름이나 목표가 바뀐 항목을 기존 위치에서 결과 줄 없는 원문으로 교체하고, 같은 원문이면 기존 결과 줄을 유지한다.
# 새 번호는 보고 순서대로 목록 끝에 추가한다. 승인과 폐기는 기존 요구사항에 결과 줄만 기록한다.
def put_requirements(body: str, updates: dict[int, tuple[str, str, str]], stamp: str,
                     report: dict[int, str] | None = None) -> str:
    from sub_docs import REQUIREMENT_HEAD, requirement_items
    starts = list(re.finditer(r"(?m)^- (.+)$", body))
    items, others = {}, []
    for i, m in enumerate(starts):
        block = body[m.start():(starts[i + 1].start() if i + 1 < len(starts) else len(body))].strip("\n")
        head = REQUIREMENT_HEAD.match(m.group(0))
        if head:
            items[int(head[1])] = block
        elif not re.search(r"<[^<>\n]+>", m.group(1)):
            others.append(block)
    known = requirement_items("## 요구사항 목록\n" + body)
    for n, block in (report or {}).items():
        if n not in items or items[n].split("\n  결과:", 1)[0] != block:
            items[n] = block
    for number, (name, goal, result) in updates.items():
        old_name, old_goal, old_result = known.get(number, ("", "", ""))
        if old_result == result:
            continue
        if old_goal:
            original = items[number].split("\n  결과:", 1)[0]
            items[number] = f"{original}\n  결과: {result} (사용자 확인 시각: {stamp})"
        else:
            items[number] = requirement_block(number, old_name or name, goal, result, stamp)
    head = body[:starts[0].start()] if starts else body.rstrip("\n") + "\n\n"
    return head + "\n".join(others + list(items.values())) + ("\n\n" if body.endswith("\n\n") else "\n")


# 경과 문서의 단일 단계를 반환하며 완료 검사에 실패하면 구현을 반환한다.
def work_stage(path: Path, text: str) -> str:
    from sub_approval import stage_of, stage_completion_reason
    stage = stage_of(text) or "계획"
    return "구현" if stage == "완료" and stage_completion_reason(path, text) else stage


# 이번 턴 질문 도구 답이 가리키는 작업과 도구 호출이 쓴 작업의 경과 문서 작업 단계를 정규화한다. answers가 있으면 그 답을 쓴다.
# 질문 문장 끝 작업 식별자의 경과 문서를 대상으로 하고, 식별자가 없으면 색인의 현재 진행 작업을 대상으로 한다.
def record_answers(data: dict, runner: str, answers: list | None = None) -> None:
    # 이번 턴 질문 답을 읽고 식별자 꼬리를 뗀 질문과 대상 경과 문서로 묶는다.
    entries = read_session(transcript_of(data, runner))
    if answers is None:
        answers = question_answers(turn(entries)[2])
    groups: dict[Path, list] = {}
    for q, answer in answers:
        text, tag = split_tag(q.get("question") or "")
        target = (tasks_of(data, tag) or [None])[0]
        if target is not None:
            groups.setdefault(target, []).append(({**q, "question": text}, answer))
    if not answers and (path := call_status(data)) is not None:
        groups.setdefault(path, [])
    for path in groups:
        rewrite(path, lambda text: staged(path, text))


# 현재 세션의 작업 문서에 실제 사용자 기록 시각을 반영하며 같은 입력의 재처리는 파일을 바꾸지 않는다.
def record_times(data: dict) -> str:
    notices = []
    for path in sorted(target_statuses(data)):
        rewrite(path, lambda text: approval_record_times(data, text))
        probe = read(path).replace("기록 없음", "<자동 시각>")
        missing = ["사용자 승인 시각"] if re.search(r"(?m)^\s*- 사용자 승인 시각: 기록 없음\s*$",
                                                 approval_record_times(data, probe)) else []
        if missing:
            notices.append(f"{path.as_posix()}: {', '.join(missing)}은 대응 사용자 이벤트의 timestamp를 확인할 수 없어 기록 없음으로 남겼습니다.")
    return "\n".join(notices)


# 재구현 요청 절 본문에 항목 하나를 추가한다. 템플릿 자리표시 항목과 `없음` 항목은 지우고 같은 항목은 다시 추가하지 않는다.
def put_reimplement(body: str, item: str) -> str:
    starts = list(re.finditer(r"(?m)^- (.+)$", body))
    items = [body[m.start():(starts[i + 1].start() if i + 1 < len(starts) else len(body))].strip("\n")
             for i, m in enumerate(starts) if not re.search(r"<[^<>\n]+>", m.group(1)) and m.group(1).strip() != "없음"]
    # 근거 시각이 달라도 수정 대상, 구현안 번호와 기대 결과가 같으면 같은 항목이다.
    key = lambda text: re.sub(r" \(근거: 사용자 [^)]*\)", "", text)
    if key(item) not in map(key, items):
        items.append(item)
    head = body[:starts[0].start()] if starts else body.rstrip("\n") + "\n\n"
    return head + "\n".join(items) + ("\n\n" if body.endswith("\n\n") else "\n")


# 사용자가 고른 재구현 요청을 path와 같은 작업 폴더 구현 문서 재구현 요청 절에 사용자 근거 항목으로 기록한다.
# 항목은 수정 대상, 수정 위치, 구현안 번호, 사용자 확인 시각과 기대 결과로 이뤄진다. 재구현 요청 절이 없으면 기록하지 않고 False를 반환한다.
def record_reimplement(path: Path, number: str, target: str, position: str, expected: str) -> bool:
    spec = path.with_name("spec.md")
    if "재구현 요청" not in titles(read(spec)):
        return False
    item = (f"- {target}: {position} (구현안 {number}) (근거: 사용자 {datetime.now():%Y-%m-%d %H:%M:%S})\n"
            f"  - 기대 결과: {expected}")
    rewrite(spec, lambda text: splice(text, "재구현 요청", lambda body: put_reimplement(body, item)))
    return True


# 경과 문서의 작업 단계 줄을 현재 단계로 갱신한다.
def staged(path: Path, text: str) -> str:
    from sub_approval import normalize_stage
    return normalize_stage(text, work_stage(path, text))


# 경과 문서에 요구사항 보고의 목록 원문을 기록한다.
def record_requirements(path: Path, items: dict[int, str]) -> None:
    rewrite(path, lambda text: splice(text, "요구사항 목록", lambda body: put_requirements(body, {}, "", items)))


# 같은 폴더의 임시 파일로 원본을 교체해 쓰기 실패 시 기존 내용을 보존한다.
def replace_document(path: Path, content: bytes) -> None:
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


# 승인된 구현안(sub_display.parse_confirmed 항목)을 구현 문서 구현안 목록에, 연결된 요구사항의 확정을 경과 문서 요구사항 목록에 기록한다.
# drops의 요구사항은 경과 문서에 폐기를 기록하고, `요구사항` 칸이 그 요구사항인 구현 문서 구현안 절을 지운다.
# names는 폐기할 요구사항 번호별 이름이다. 구현안 목록이 바뀌면 구현 승인을 승인 대기로 되돌린다.
def record_plan(path: Path, kept: list[dict], drops: set[int], names: dict[int, str]) -> None:
    from sub_display import requirement_of
    from sub_spec import linked_numbers
    now = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
    spec = path.with_name("spec.md")
    ops, plan_titles, updates = [], {}, {}
    for c in kept:
        number, name = requirement_of(c)
        updates[number] = (name, c["fields"]["목표"], "확정")
        plan_titles[c["number"]] = c["name"]
        ops.append(("confirm", c["number"], c["name"], c["fields"], now))
    for number in drops:
        updates[number] = (names.get(number, ""), "", "폐기")

    # 두 문서의 기록 위치를 확인한 뒤 변경 내용을 계산한다.
    original = spec.read_bytes()
    status = path.read_bytes()
    before = original.decode("utf-8").replace("\r\n", "\n")
    state = status.decode("utf-8").replace("\r\n", "\n")
    if "구현안 목록" not in titles(before) or "요구사항 목록" not in titles(state):
        raise ValueError("승인 기록 절 누락")
    body = section(before, "구현안 목록")
    ops = [("drop", k, "") for n in drops for k in linked_numbers(body, n)] + ops
    after = splice(before, "구현안 목록", lambda b: apply_spec(b, ops, plan_titles)) if ops else before
    spec_changed = after != before

    def edit(text: str) -> str:
        if spec_changed:
            text = splice(text, "구현 승인 범위", lambda body: re.sub(
                r"(?m)^(\s*-\s*사용자 승인 상태:\s*)승인\s*$", r"\1승인 대기", body))
        text = splice(text, "요구사항 목록", lambda body: put_requirements(body, updates, now))
        return staged(path, text)

    updated = edit(state)
    if spec_changed:
        replace_document(spec, (after.replace("\n", "\r\n") if b"\r\n" in original else after).encode())
    try:
        if updated != state:
            replace_document(path, (updated.replace("\n", "\r\n") if b"\r\n" in status else updated).encode())
    except OSError:
        if spec_changed:
            replace_document(spec, original)
        raise


UNRESOLVED = "중단 판정 미해결"


STATUS_PATH = re.compile(rf"{re.escape(TASK_REL)}/[\w.\-]+/(?:status|spec|research|refute)\.md")
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "apply_patch", "exec")
APPLY_CALL = re.compile(r"tools\.apply_patch\(")


REQUEST_APPROVED = lambda text: any(APPROVED.match(l) for l in section(text, "구현 승인 범위").splitlines())
