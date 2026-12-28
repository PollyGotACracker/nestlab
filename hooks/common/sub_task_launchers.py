"""작업 커맨드별 실행 파일 내용을 생성하고 설치 경로와 내용을 대조한다."""
import shlex
import shutil
import sys
from pathlib import Path

from sub_paths import CODE_ROOT, CREATE_TASK_DOCS, CREATE_TASK_RESPONSES, SELECT_CURRENT_TASK

# 설치할 고정 커맨드 이름과 실행 스크립트
LAUNCHERS = {"nestlab-task-docs": CREATE_TASK_DOCS, "nestlab-task-responses": CREATE_TASK_RESPONSES,
             "nestlab-task-select": SELECT_CURRENT_TASK}
MARKER = "nestlab task docs launcher"


# 두 셸에서 같은 커맨드 이름을 쓰도록 설치할 실행 파일 내용을 반환한다. code는 실행할 스크립트가 있는 코드 루트이다.
def launcher_files(home: Path, code: Path = CODE_ROOT) -> dict[Path, str]:
    folder, python = home / ".local" / "bin", str(Path(sys.executable).resolve())
    files = {}
    for name, target in LAUNCHERS.items():
        script = str((code / target.relative_to(CODE_ROOT)).resolve())
        files[folder / name] = (f'#!/bin/sh\n# {MARKER}\nexec {shlex.quote(Path(python).as_posix())} -B -X utf8 '
                                f'{shlex.quote(Path(script).as_posix())} "$@"\n')
        files[folder / f"{name}.cmd"] = (f'@echo off\r\n@chcp 65001>nul\r\nrem {MARKER}\r\n"{python.replace("%", "%%")}" '
                                         f'-B -X utf8 "{script.replace("%", "%%")}" %*\r\n')
    return files


# 커맨드가 설치된 원본 실행 파일과 정확히 같은 내용으로 해석되는지 확인한다.
def trusted_launcher(command: str, home: Path, code: Path = CODE_ROOT) -> bool:
    if command.removesuffix(".cmd") not in LAUNCHERS:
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
