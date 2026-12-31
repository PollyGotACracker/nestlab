#!/usr/bin/env python3
"""VS Code와 Cursor의 터미널 설정을 설치하고 확인하거나 제거한다."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

for stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / ".vscode" / "settings.json"
EDITORS = ("Code", "Cursor")
COLORS = "workbench.colorCustomizations"
TRAILING_COMMA_RE = re.compile(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])')
# 이전 설치에서 사용자 설정에 들어가 더는 쓰지 않는 편집기 테마 이름 조건
OLD_THEME_NAMES = ("[Nestlab Light Only]",)


# 저장소의 터미널 설정 사전을 반환한다.
def load_source() -> dict:
    source = read_user(SOURCE)
    if (COLORS not in source or any(not key.startswith("terminal.") and key != COLORS for key in source)
            or any(not key.startswith(("terminal.", "terminalCursor.")) for key in source[COLORS])):
        raise ValueError("터미널 설정 원본의 키를 확인하십시오.")
    return source


# 원본 설정을 사용자 설정에 병합한다. 색상 사전은 키별로 병합해 테마 선택을 보존하고 나머지 키는 원본 값으로 바꾼다.
def merge(user: dict, source: dict) -> dict:
    merged = {**user, **source}
    user_colors = {key: value for key, value in user.get(COLORS, {}).items()
                   if key not in OLD_THEME_NAMES}
    merged[COLORS] = {**user_colors, **source[COLORS]}
    return merged


# JSONC의 후행 쉼표를 허용해 사용자 설정을 읽는다. 주석이 있으면 JSONDecodeError를 낸다.
def read_user(target: Path) -> dict:
    if not target.exists():
        return {}
    text = target.read_text(encoding="utf-8-sig")
    user = json.loads(TRAILING_COMMA_RE.sub(lambda m: "" if m[0] == "," else m[0], text))
    if not isinstance(user, dict) or not isinstance(user.get(COLORS, {}), dict):
        raise ValueError("설정과 색상 항목은 JSON 객체여야 합니다.")
    return user


# 편집기 사용자 폴더의 상위 경로를 반환한다. 운영체제별 사용자 설정 경로를 따른다.
def editor_settings_root() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"])
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


# 같은 폴더의 임시 파일에 JSON을 완전히 기록한 뒤 교체한다.
def save(path: Path, data: dict) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


# 변경한 설정만 기록한다. 키 부재와 null 값을 구분한다.
def changes(before: dict, after: dict) -> dict:
    result = {}
    for key in before.keys() | after.keys():
        if key == COLORS or before.get(key, ...) == after.get(key, ...):
            continue
        result[key] = {label: data[key] for label, data in (("old", before), ("new", after)) if key in data}
    return result


# 설치 후 사용자가 변경한 값은 보존하고 관리 이력의 기존 값만 복원한다.
def restore(current: dict, history: dict) -> dict:
    restored = current.copy()
    for key, record in history.items():
        if not isinstance(record, dict) or not record or record.keys() - {"old", "new"}:
            raise ValueError("터미널 설정 이력이 올바르지 않습니다.")
        if current.get(key, ...) != record.get("new", ...):
            continue
        if "old" in record:
            restored[key] = record["old"]
        else:
            restored.pop(key, None)
    return restored


# 편집기 설정과 이력을 대조하고 요청한 작업의 결과와 종료 코드를 반환한다.
def manage(target: Path, action: str, source: dict) -> tuple[str, int]:
    if not target.parent.is_dir():
        return "사용자 폴더 없음, 건너뜀", 0
    history = target.with_name("nestlab-terminal.json")
    if target.is_symlink() or history.is_symlink():
        raise ValueError("설정 파일의 심볼릭 링크를 보존합니다.")
    if not history.exists() and action != "install":
        return "설치 이력 없음", int(action == "check")
    user = read_user(target)
    original = user
    if history.exists():
        state = json.loads(history.read_text(encoding="utf-8"))
        if (not isinstance(state, dict) or not isinstance(state.get("had_colors"), bool)
                or not all(isinstance(state.get(k), dict) for k in ("settings", "colors"))
                or any(not key.startswith("terminal.") for key in state["settings"])
                or any(not key.startswith(("terminal.", "terminalCursor.")) and key not in OLD_THEME_NAMES
                       for key in state["colors"])):
            raise ValueError(f"설치 이력 오류: {history}")
        original = restore(user, state["settings"])
        if COLORS in user:
            colors = restore(user[COLORS], state["colors"])
            if colors or state["had_colors"]:
                original[COLORS] = colors
            else:
                del original[COLORS]
    if action == "check":
        return ("설치 완료", 0) if user == merge(user, source) else ("설정 불일치", 1)
    if action == "remove":
        if original != user:
            save(target, original)
        history.unlink()
        return "제거 완료", 0

    merged = merge(user, source)
    save(history, {"settings": changes(original, merged), "had_colors": COLORS in original,
                   "colors": changes(original.get(COLORS, {}), merged[COLORS])})
    if merged != user:
        save(target, merged)
    return "설치 완료", 0


# 설치 인자를 확인하고 편집기별 결과를 출력한다.
def main() -> int:
    parser = argparse.ArgumentParser(prog="nestlab terminal", description=__doc__)
    parser.add_argument("action", choices=("install", "check", "remove"), help="설치, 상태 확인 또는 제거")
    action = parser.parse_args().action
    result = 0
    try:
        source = load_source() if action != "remove" else {}
    except (OSError, ValueError) as error:
        print(f"{SOURCE}: {error}", file=sys.stderr)
        return 1
    for editor in EDITORS:
        target = editor_settings_root() / editor / "User" / "settings.json"
        try:
            message, code = manage(target, action, source)
        except (OSError, ValueError, KeyError) as error:
            message, code = f"처리 실패: {error}", 1
        print(f"{target}: {message}", file=sys.stderr if code else sys.stdout)
        result |= code
    return result


if __name__ == "__main__":
    sys.exit(main())
