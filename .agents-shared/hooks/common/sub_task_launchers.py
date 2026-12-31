"""nestlab 실행 파일을 생성하고 설치 경로와 내용을 대조한다."""
import shlex
import shutil
import sys
from pathlib import Path

from sub_paths import CODE_ROOT, CREATE_TASK_DOCS, CREATE_TASK_RESPONSES, NESTLAB_CLI, SELECT_CURRENT_TASK

# 작업 하위 커맨드와 실행 스크립트
LAUNCHERS = {"docs": CREATE_TASK_DOCS, "responses": CREATE_TASK_RESPONSES, "select": SELECT_CURRENT_TASK}
MARKER = "nestlab task docs launcher"


# 사용자 홈에서 이전 버전의 작업 실행 파일 경로를 반환한다.
def legacy_launchers(home: Path) -> tuple[Path, ...]:
    return tuple(home / ".local" / "bin" / f"nestlab-task-{name}{suffix}"
                 for name in LAUNCHERS for suffix in ("", ".cmd"))


# 사용자 홈과 코드 루트를 기준으로 셸별 실행 파일 경로와 내용을 반환한다.
def launcher_files(home: Path, code: Path = CODE_ROOT) -> dict[Path, str]:
    folder, python = home / ".local" / "bin", str(Path(sys.executable).resolve())
    script = (code / NESTLAB_CLI.relative_to(CODE_ROOT)).resolve()
    return {
        folder / "nestlab": (f'#!/bin/sh\n# {MARKER}\nexec {shlex.quote(Path(python).as_posix())} -B -X utf8 '
                             f'{shlex.quote(script.as_posix())} "$@"\n'),
        folder / "nestlab.cmd": (f'@echo off\r\n@chcp 65001>nul\r\nrem {MARKER}\r\n"{python.replace("%", "%%")}" '
                                 f'-B -X utf8 "{str(script).replace("%", "%%")}" %*\r\n'),
    }


# 커맨드가 설치된 원본 실행 파일과 정확히 같은 내용으로 해석되는지 확인한다.
def trusted_launcher(command: str, home: Path, code: Path = CODE_ROOT) -> bool:
    if command not in ("nestlab", "nestlab.cmd"):
        return False
    found = shutil.which(command)
    if not found:
        return False
    resolved = Path(found).resolve()
    try:
        return any(resolved == path.resolve() and path.read_bytes() == body.encode("utf-8")
                   for path, body in launcher_files(home, code).items())
    except OSError:
        return False
