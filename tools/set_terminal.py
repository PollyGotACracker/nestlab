#!/usr/bin/env python3
"""저장소의 IDE 터미널 색상을 VS Code와 Cursor 사용자 설정에 병합한다."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

for stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".vscode" / "settings.json"
EDITORS = ("Code", "Cursor")
EXCLUDED_KEYS = (
    "terminal.integrated.profiles.windows", "terminal.integrated.defaultProfile.windows",
    "terminal.integrated.profiles.osx", "terminal.integrated.defaultProfile.osx",
    "terminal.integrated.tabs.location", "terminal.integrated.tabs.hideCondition",
    "terminal.integrated.cursorStyle", "terminal.integrated.cursorBlinking",
    "terminal.integrated.lineHeight", "terminal.integrated.minimumContrastRatio")
TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")
# 이전 설치에서 사용자 설정에 들어간 라이트 팔레트의 편집기 테마 이름 조건
LIGHT_THEME_NAMES = ("[*]", "[*Light*]", "[Nestlab Light Only]")


# 원본 설정의 ${workspaceFolder}를 저장소 절대 경로로 바꾼 사전을 반환한다. 프로필, 탭 위치, 커서, 줄 높이, 대비율은 제외한다.
def load_source() -> dict:
    text = SOURCE.read_text(encoding="utf-8").replace("${workspaceFolder}", ROOT.as_posix())
    source = json.loads(text)
    return {key: value for key, value in source.items() if key not in EXCLUDED_KEYS}


# 원본 설정을 사용자 설정에 병합한다. 색상 사전은 이전 라이트 팔레트를 지운 뒤 키별로 병합하고 나머지 키는 원본 값으로 바꾼다.
def merge(user: dict, source: dict) -> dict:
    merged = {**user, **source}
    user_colors = {key: value for key, value in user.get("workbench.colorCustomizations", {}).items()
                   if key not in LIGHT_THEME_NAMES}
    merged["workbench.colorCustomizations"] = {**user_colors, **source["workbench.colorCustomizations"]}
    return merged


# JSONC의 후행 쉼표를 허용해 사용자 설정을 읽는다. 주석이 있으면 JSONDecodeError를 낸다.
def read_user(target: Path) -> dict:
    if not target.exists():
        return {}
    return json.loads(TRAILING_COMMA_RE.sub(r"\1", target.read_text(encoding="utf-8")))


# 편집기 사용자 폴더의 상위 경로를 반환한다. macOS는 Application Support, Windows는 APPDATA이다.
def editor_settings_root() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ["APPDATA"])


# 편집기별 사용자 설정 파일에 병합하고 결과 줄을 반환한다. 파싱에 실패한 파일은 변경하지 않는다.
def install_editor(editor: str, source: dict) -> str:
    user_dir = editor_settings_root() / editor / "User"
    if not user_dir.is_dir():
        return f"{editor}: 사용자 폴더 없음, 건너뜀"
    target = user_dir / "settings.json"
    try:
        user = read_user(target)
    except json.JSONDecodeError as error:
        raise SystemExit(f"{editor}: {target} 파싱 실패({error}). 주석을 제거한 뒤 다시 실행한다.")
    target.write_text(json.dumps(merge(user, source), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return f"{editor}: 병합 완료"


def main() -> int:
    if sys.argv[1:] != ["install"]:
        print("사용법: python tools/set_terminal.py install", file=sys.stderr)
        return 2
    source = load_source()
    for editor in EDITORS:
        print(install_editor(editor, source))
    return 0


if __name__ == "__main__":
    sys.exit(main())
