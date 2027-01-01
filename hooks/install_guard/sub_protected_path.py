"""입력 경로를 전역 설치 경로와 대조해 보호 대상 여부를 반환한다."""
from pathlib import Path

from sub_path import expand_home, norm
from sub_paths import BUNDLE, CLAUDE_HOME_NAME, CODEX_HOME_NAME
from sub_task_launchers import launcher_files, legacy_launchers

# 설치 도구가 관리하는 사용자 경로
HOME = Path.home()
FILES = {HOME / ".bashrc", HOME / CLAUDE_HOME_NAME / "settings.json", HOME / CODEX_HOME_NAME / "config.toml",
         HOME / CODEX_HOME_NAME / "rules/default.rules", *launcher_files(HOME), *legacy_launchers(HOME)}


# 홈 변수, 상대 경로와 링크를 실제 설치 경로와 대조한다.
def installed(token: str, cwd: Path) -> bool:
    path = Path(norm(expand_home(token), cwd))
    return any(p.is_relative_to(HOME / BUNDLE) or p in FILES for p in (path, path.resolve()))
