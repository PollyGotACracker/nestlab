"""도구 호출에서 작성한 파일과 해당 작업의 경과 문서 경로를 추출한다."""
from __future__ import annotations

import json
import re
from pathlib import Path

from sub_docs import project_root, sibling
from sub_paths import TASK_REL
from sub_write import PATCH_FILE, strings

STATUS_PATH = re.compile(rf"{re.escape(TASK_REL)}/[\w.\-]+/(?:status|implement|research|refute)\.md")
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "apply_patch", "exec")
APPLY_CALL = re.compile(r"tools\.apply_patch\(")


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
