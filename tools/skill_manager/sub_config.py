"""스킬 원본, 설치 및 중복 확인 폴더와 Hermes 설정 경로를 정의한다."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from sub_repo_paths import paths

SOURCE = paths.SKILL_DIR.resolve()
HOME = Path.home()

# 사본을 설치하는 폴더. (표시 이름, skill 폴더, 사용하는 도구, 설치 판정용 도구 설정 폴더)
INSTALL_DIRS = [
    ("Claude Code", HOME / paths.CLAUDE_HOME_NAME / "skills", "Claude Code", [HOME / paths.CLAUDE_HOME_NAME]),
    (".agents", HOME / ".agents" / "skills", "Codex, Cursor, OpenClaw",
     [HOME / ".codex", HOME / ".cursor", HOME / ".openclaw", HOME / ".hermes"]),
]
# 설치하지 않고 중복만 확인하는 폴더.
DUPLICATE_DIRS = [
    (".codex", HOME / ".codex" / "skills"),
    (".cursor", HOME / ".cursor" / "skills"),
]
HERMES_CONFIG = HOME / ".hermes" / "config.yaml"
HERMES_LINE = "skills:\n  external_dirs:\n    - ~/.agents/skills"
