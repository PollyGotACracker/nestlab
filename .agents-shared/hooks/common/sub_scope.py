"""에이전트별 쓰기 범위와 작업 문서 쓰기를 검사한다.

입력: hook 입력 dict, 역할 이름, 쓰기 대상 경로 목록
반환: check_write, check_doc은 deny 사유 문자열 또는 통과 시 None
한계:
- Bash로 실행한 스크립트가 직접 여는 파일은 판정하지 못한다."""
from __future__ import annotations

import re
from pathlib import Path

from sub_docs import doc_kind, missing_titles, project_root, record_leak, section, strip_comments, template_name, template_text
from sub_paths import HOOK_REL, INCIDENT_REL, LOG_DIR, TASK_INDEX_REL, TASK_REL, TOOL_REL
from sub_path import REASON_SOURCE_PATH, source_leak
from sub_session import agent_transcript, read_session, user_messages
from sub_judgment import check_raw, check_stop, stop_confirmed
from sub_write import RETRY, SHELLS, added_lines, read, strings
from sub_document import Document, bare
from sub_gate import R_SOURCE_FORMAT, bad_source

READONLY = {"researcher"}
LOG = LOG_DIR.name + "/"
UNRESOLVED = "중단 판정 미해결"
TEMPLATE_OF = {"state": "status", "input": "implement", "research": "research", "refute": "refute"}


# 저장소 루트 기준 상대 경로를 반환한다. 루트 밖이면 빈 문자열이다.
def rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return ""


REASON_UNRESOLVED = "`중단 판정 미해결` 줄은 사용자가 후속 작업을 선택한 뒤에만 바꿀 수 있습니다. " + RETRY


# 작업 계획 항목의 `(구현안 <번호>)` 표기가 구현안 목록과 일치하는지 확인한다.
# 입력은 쓰기 뒤와 앞의 구현 문서이고, 위반이면 사유를, 아니면 None을 반환한다.
def plan_ref_reason(new: str | None, old: str) -> str | None:
    from sub_document import check_refs, number_of, requirements
    if new is None or section(new, "작업 계획") == section(old or "", "작업 계획"):
        return None

    # 구현안이 아직 없는 작성 초기 문서는 검사하지 않는다.
    try:
        plan = Document(new)
        numbers = {number_of(name) for name, _ in requirements(plan)}
    except ValueError:
        return None

    # 자리표시자가 남은 줄은 작성 중인 템플릿 줄로 보고 건너뛴다.
    names = {name for _, _, name in plan.headings}
    try:
        for key in ("배정 범위", "변경 대상", "생성 대상", "문서 갱신 대상"):
            if key in names:
                body = "\n".join(line for line in plan.section(key).splitlines() if "<" not in line)
                check_refs(body, numbers, key)
    except ValueError as error:
        return str(error)
    return None


REASON_BASIS_CODE = "`판정 기준` 칸에서 구현 위치나 코드 식별자(`{value}`)를 빼고 요구사항 번호와 확인할 동작만 쓰십시오."
# 파일:행, 밑줄이 든 이름, 괄호 호출과 백틱 코드이다. 이름은 ASCII 영문, 숫자, 밑줄만 보고 한글 단어는 제외한다.
BASIS_CODE = re.compile(r"[A-Za-z0-9_./\\-]+\.[A-Za-z0-9_]+:\d+|[A-Za-z0-9]+_[A-Za-z0-9_]+|[A-Za-z0-9_]+\(|`[^`]+`")


# 구현 문서 재검증 요청 절에 새로 추가한 `판정 기준` 줄에 구현 위치나 코드 식별자가 있으면 해당 부분을, 아니면 None을 반환한다.
# 파일 전체 내용을 구할 수 없는 쓰기는 판정하지 않는다.
def basis_code(new: str | None, old: str) -> str | None:
    if new is None:
        return None
    known = set(section(old, "재검증 요청").splitlines())
    for line in section(new, "재검증 요청").splitlines():
        m = re.match(r"\s*- 판정 기준:(.*)", line)
        if m and line not in known and (hit := BASIS_CODE.search(m[1])):
            return hit[0]
    return None


REASON_USER_QUOTE = "작업 문서에 사용자 메시지 원문({quote}…)이 들어 있습니다. 요약해서 쓰십시오."
QUOTE_MIN = 20
TASK_ID_TEXT = re.compile(r"(?<![\w-])\d{8}-\d{6}-[a-z0-9]+(?:-[a-z0-9]+)*(?![a-z0-9-])")
REASON_OTHER_TASK = "작업 문서에 다른 작업 ID({task})를 쓸 수 없습니다. 이 작업의 내용으로 요약해 쓰십시오."


# 추가 줄을 공백 정규화해 세션 사용자 메시지와 QUOTE_MIN자 이상 연속 일치하는 첫 부분을 반환한다. 없으면 None이다.
# 사용자 메시지가 이전 응답 본문을 인용한 부분은 사용자가 입력한 문장이 아니므로 제외한다.
def user_quote(lines: list[str], data: dict) -> str | None:
    entries = read_session(data.get("transcript_path") or "")
    said = " ".join(" ".join(user_messages(entries)).split())
    shown = " ".join(" ".join(e["text"] for e in entries if e["role"] == "assistant").split())
    for line in lines:
        if re.match(r"\s*- (?:작업 ID|근거 출처|출처):", line):
            continue
        # 작업 ID는 사용자 원문 인용으로 보지 않는다.
        line = " ".join(TASK_ID_TEXT.sub(" ", line).split())
        for i in range(len(line) - QUOTE_MIN + 1):
            piece = line[i:i + QUOTE_MIN]
            if piece in said and piece.strip() not in shown:
                return piece
    return None


REASON_MISSING_TITLES = "{name}: 빠진 절 `{titles}`. {template} 템플릿을 따르십시오."

# 작업 문서 한 개 쓰기 검사이다.
def check_doc(data: dict, path: Path, r: str) -> str | None:
    # 작업 문서가 아니면 검사하지 않는다.
    kind = doc_kind(r)
    if kind is None:
        return None
    added, new = added_lines(data, path)
    old = read(path)

    # 문서 종류별 검사를 한다.
    transcript = data.get("transcript_path") or ""
    if kind == "input":
        reason = plan_ref_reason(new, old)
        if not reason and (code := basis_code(new, old)):
            reason = REASON_BASIS_CODE.format(value=code)
        if reason:
            return reason
    if kind == "refute":
        return check_raw(new, old)
    if kind == "research":
        # 새로 들어가는 줄의 출처가 URL 또는 파일:행 형식인지 확인한다.
        bad = next((b for b in map(bad_source, added) if b is not None), None)
        if bad is not None:
            return R_SOURCE_FORMAT.format(value=bare(bad[:40]))
        return check_raw(new, old)
    if kind == "state":
        # 이전 본문의 중단 판정 미해결 줄이 새 본문에 그대로 있어야 한다. 중단 판정 요청에 사용자 선택 답장이 있으면 줄을 지울 수 있다.
        if new is not None and any(UNRESOLVED in l and l not in section(new, "중단 사유").splitlines()
                                   for l in section(old, "중단 사유").splitlines()) and not stop_confirmed(transcript):
            return REASON_UNRESOLVED
        return check_stop(new, old, transcript)
    return None


READ_CMD = re.compile(r"\b(?:Get-Content|cat|type|sed|head|less|more|rg|grep|Select-String)\b", re.I)
RULE_DOCS = ((("hooks/", HOOK_REL + "/"), "rules/hook-rules.md"), (("tools/", TOOL_REL + "/"), "rules/tool-rules.md"))


# 쓰기 대상이 저장소 전용 또는 공용 훅, 도구의 .py 파일이면 먼저 읽어야 하는 상세 규칙 문서 경로를 반환한다. 대상이 아니면 None이다.
def rules_for(r: str) -> str | None:
    return next((doc for prefix, doc in RULE_DOCS if r.startswith(prefix) and r.endswith(".py")), None)


# 세션 기록에 상세 규칙 문서를 읽은 호출이 있으면 True이다. Read, Grep 도구 호출이거나 읽기 커맨드가 문서 경로를 포함한 호출을 읽은 것으로 보며, 결과가 오류인 호출은 제외한다.
def rules_read(data: dict, doc: str) -> bool:
    entries = read_session(agent_transcript(data) or data.get("transcript_path") or "")
    failed = {i for e in entries for i, ok in (e.get("outcomes") or {}).items() if not ok}
    for e in entries:
        ids = e.get("ids") or []
        for n, (name, args) in enumerate(e["calls"]):
            if n < len(ids) and ids[n] in failed:
                continue
            text = "\n".join(strings(args)).replace("\\", "/")
            if doc not in text:
                continue
            if name in ("Read", "Grep") or (name in SHELLS and READ_CMD.search(text)):
                return True
            # Codex는 직접 실행한 커맨드와 exec 안의 exec_command 호출을 다르게 기록한다.
            if name == "exec_command":
                commands = [args.get("cmd", "")]
            elif name == "exec":
                commands = [m[2] for m in re.finditer(
                    r"""tools\.exec_command\(\s*\{\s*["']?cmd["']?\s*:\s*(["'`])(.*?)\1""",
                    args.get("input", ""), re.S)]
            else:
                continue
            pattern = READ_CMD.pattern + r"""[^;|\n]*?(?:^|[\s/'"])(?:\./)?""" + re.escape(doc) + r"""(?=$|[\s,'"])"""
            if any(re.match(pattern, part.strip().replace("\\", "/"), re.I)
                   for cmd in commands for part in re.split(r"[;\n|]", cmd)):
                return True
    return False


REASON_READONLY = "{role}은 읽기 전용입니다. " + RETRY
REASON_OUTSIDE_LOG = "director는 .agent-logs/ 내부에만 쓸 수 있습니다."
REASON_LOG_PATH = ".agent-logs/에는 task/<작업-id>/의 status.md, research.md, refute.md, implement.md와 incident/<사건-id>.md만 쓸 수 있습니다: {path}"
REASON_NO_RULES = "{path}를 쓰기 전에 {doc}를 읽고 다시 실행하십시오."


REASON_RECORD = "작업 문서에 사건 문서 경로와 세션 기록 정보를 쓸 수 없습니다. " + RETRY
REASON_STAMP = "{name}의 `생성 시각`, `완료 시각` 줄은 hook만 기록합니다. log-status 템플릿을 따르십시오."

# 에이전트별 쓰기 범위를 검사한다. 위반이면 deny 사유를, 통과면 None을 반환한다.
def check_write(data: dict, role: str | None, paths: list[Path]) -> str | None:
    # 읽기 전용 에이전트는 모든 쓰기를 차단한다.
    if role in READONLY:
        return REASON_READONLY.format(role=role)
    root = project_root(data.get("cwd"))

    # 실제 대상과 요청 경로가 모두 로그 폴더 안에 있어야 한다. 하드 링크를 통한 다른 파일 수정도 차단한다.
    guarded = role == "director"
    if guarded:
        logs = root / LOG_DIR.name
        if not paths or any(not path.absolute().is_relative_to(logs) or not rel(path, root).startswith(LOG)
                            or (path.is_file() and path.stat().st_nlink > 1) for path in paths):
            return REASON_OUTSIDE_LOG

    # 대상마다 기록 정보와 작업 문서 규칙을 검사한다.
    for path in paths:
        r = rel(path, root)
        kind = doc_kind(r)

        # 저장소 전용 및 공용 훅과 도구의 .py 파일은 상세 규칙 문서를 읽은 뒤에만 쓸 수 있다.
        doc = rules_for(r)
        if doc and not rules_read(data, doc):
            return REASON_NO_RULES.format(path=r, doc=doc)
        if kind:
            from sub_docs import structure_reason, constraint_reason, mask_results
            new = added_lines(data, path)[1]
            if new is not None:
                # 생성 시각과 완료 시각은 hook이 기록한다. 새 문서는 템플릿의 초기값만 쓸 수 있다.
                if kind == "state":
                    stamps = lambda text: re.findall(r"(?m)^- (?:생성|완료) 시각:.*$", text)
                    initial = stamps(strip_comments(template_text(TEMPLATE_OF[kind])))
                    if stamps(new) != stamps(read(path)) and (path.is_file() or stamps(new) not in ([], initial)):
                        return REASON_STAMP.format(name=path.name)
                # 템플릿의 모든 제목을 요구한다.
                # 결과 저장 hook만 쓰는 결과 블록은 작성자가 고칠 수 없으므로 출처와 값 검사에서 제외한다.
                reason = (structure_reason(new, TEMPLATE_OF[kind], path.name)
                          or constraint_reason(mask_results(new), TEMPLATE_OF[kind], path.name))
                lost = [] if reason else missing_titles(new, TEMPLATE_OF[kind])
                if lost:
                    reason = REASON_MISSING_TITLES.format(name=path.name, titles=", ".join(lost[:3]), template=template_name(TEMPLATE_OF[kind]))
                if reason:
                    return reason

        # 작업 색인은 현재 진행 작업 절의 작업 선택만 쓸 수 있고, 다른 절은 hook이 갱신한다.
        if r == TASK_INDEX_REL:
            from sub_task_index import index_edit_reason
            reason = index_edit_reason(root, read(path) if path.is_file() else None, added_lines(data, path)[1])
            if reason:
                return reason
            continue

        # .agent-logs/ 아래에는 작업 문서 네 종류와 사건 문서만 쓸 수 있다.
        if r.startswith(LOG) and not kind and not re.fullmatch(INCIDENT_REL + r"/[\w.\-]+\.md", r):
            return REASON_LOG_PATH.format(path=r)

        # 작업 문서에는 다른 작업 ID를 새로 쓸 수 없다.
        if r.startswith(TASK_REL + "/") and kind:
            own = r.split("/")[2]
            other = next((t for line in added_lines(data, path)[0] for t in TASK_ID_TEXT.findall(line) if t != own), None)
            if other:
                return REASON_OTHER_TASK.format(task=other)

            # 모든 역할의 작업 문서에 출처로 쓸 수 없는 경로와 식별자를 추가할 수 없다.
            found = source_leak("\n".join(added_lines(data, path)[0]), data, root)
            if found:
                return REASON_SOURCE_PATH.format(found=found)
        if guarded and r.startswith(LOG) and not r.startswith(INCIDENT_REL + "/"):
            lines = added_lines(data, path)[0]
            if record_leak("\n".join(lines)):
                return REASON_RECORD
            if doc_kind(r):
                quote = user_quote(lines, data)
                if quote:
                    return REASON_USER_QUOTE.format(quote=quote)
        reason = check_doc(data, path, r) if guarded else None
        if reason:
            return reason
    return None
