"""입력 경로를 전역 설치 경로와 대조해 보호 대상 여부를 반환한다."""
import re
from pathlib import Path

from sub_path import expand_home, norm
from sub_paths import BUNDLE, CLAUDE_HOME_NAME, CODEX_HOME_NAME
from sub_task_launchers import launcher_files, legacy_launchers

HOME = Path.home()
# 운영체제별 셸 프로필과 편집기 설정 폴더
PROFILES = (".bashrc", ".zshrc", "Documents/WindowsPowerShell/profile.ps1", "Documents/PowerShell/profile.ps1",
            ".config/powershell/profile.ps1")
EDITOR_FOLDERS = [HOME / root / editor / "User" for root in ("AppData/Roaming", "Library/Application Support", ".config")
                  for editor in ("Code", "Cursor")]
# 설치 도구가 관리하는 사용자 경로
FILES = {*(HOME / name for name in PROFILES), HOME / CLAUDE_HOME_NAME / "settings.json", HOME / CODEX_HOME_NAME / "config.toml",
         HOME / CODEX_HOME_NAME / "rules/default.rules", *launcher_files(HOME), *legacy_launchers(HOME),
         *(folder / name for folder in EDITOR_FOLDERS for name in ("settings.json", "nestlab-terminal.json"))}


# PowerShell 프로필 경로를 나타내는 변수이다.
PROFILE_VARIABLE = re.compile(r"\$PROFILE(?:\.\w+)?", re.I)


# 홈 변수, 상대 경로와 링크를 실제 설치 경로와 대조한다.
def installed(token: str, cwd: Path) -> bool:
    if PROFILE_VARIABLE.fullmatch(token):
        return True
    path = Path(norm(expand_home(token), cwd))
    return any(p.is_relative_to(HOME / BUNDLE) or p in FILES for p in (path, path.resolve()))


# 삭제하거나 이동할 폴더에 설치 경로가 포함되는지 확인한다. 폴더 안의 모든 항목을 지정하는 `/*`도 해당 폴더로 본다.
def contains_installed(token: str, cwd: Path) -> bool:
    path = Path(norm(expand_home(re.sub(r"[/\\]\*$", "", token)), cwd))
    return any(target.is_relative_to(p) for target in (HOME / BUNDLE, *FILES) for p in (path, path.resolve()))
