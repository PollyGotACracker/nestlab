"""편집 대상과 세션의 열람 기록을 대조하여 누락된 규칙 문서를 안내한다."""
from __future__ import annotations

import re

from sub_docs import project_root
from sub_rule_paths import ROOT, RULE_DOCS
from sub_scope import rel
from sub_session import agent_transcript, read_session, session_path
from sub_worktree import origin
from sub_write import SHELLS, strings, targets


READ_CMD = re.compile(r"\b(?:Get-Content|cat|type|sed|head|less|more|rg|grep|Select-String)\b", re.I)


# 쓰기 대상이 저장소 전용 또는 공용 훅, 도구의 .py 파일이면 먼저 읽어야 하는 상세 규칙 문서 경로를 반환한다. 대상이 아니면 None이다.
def rules_for(r: str) -> str | None:
    return next((doc for prefix, doc in RULE_DOCS if r.startswith(prefix) and r.endswith(".py")), None)


# 세션 기록에 상세 규칙 문서를 읽은 호출이 있으면 True이다. Read, Grep 도구 호출이거나 읽기 커맨드가 문서 경로를 포함한 호출을 읽은 것으로 보며, 결과가 오류인 호출은 제외한다.
def rules_read(data: dict, doc: str) -> bool:
    path = agent_transcript(data) or data.get("transcript_path")
    if not path and data.get("session_id") and data.get("tool_name") == "apply_patch":
        path = session_path(data, "codex")
    entries = read_session(path or "")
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


# nestlab과 해당 worktree에서 열람하지 않은 규칙이 있으면 차단 사유를 반환한다.
REASON_NO_RULES = "{path} 수정 전에 {doc} 문서를 읽고 다시 실행하십시오."


def check(data: dict) -> str | None:
    root = project_root(data.get("cwd"))
    if root != ROOT and not ((root / ".git").is_file() and origin(root) == ROOT):
        return None
    for path in targets(data) or ():
        name = rel(path, root)
        doc = rules_for(name)
        if doc and not rules_read(data, doc):
            return REASON_NO_RULES.format(path=name, doc=doc)
    return None
