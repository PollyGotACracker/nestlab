"""nestlab 실행 파일을 생성하고 설치 경로와 내용을 대조한다."""
import shlex
import shutil
import sys
from pathlib import Path

from sub_paths import CODE_ROOT, CREATE_TASK_DOCS, CREATE_TASK_RESPONSES, NESTLAB_CLI, SELECT_CURRENT_TASK

# 작업 하위 커맨드와 실행 스크립트
LAUNCHERS = {"docs": CREATE_TASK_DOCS, "responses": CREATE_TASK_RESPONSES, "select": SELECT_CURRENT_TASK}
MARKER = "nestlab task docs launcher"
# 실행 파일 경로와 인자를 담은 커맨드 줄을 전달하는 환경 변수
COMMAND_LINE = "NESTLAB_COMMAND_LINE"


# 사용자 홈에서 이전 버전의 작업 실행 파일 경로를 반환한다.
def legacy_launchers(home: Path) -> tuple[Path, ...]:
    return tuple(home / ".local" / "bin" / f"nestlab-task-{name}{suffix}"
                 for name in LAUNCHERS for suffix in ("", ".cmd"))


# 사용자 홈과 코드 루트를 기준으로 셸별 실행 파일 경로와 내용을 반환한다.
# cmd는 따옴표 없는 `&` 뒤를 별도 커맨드로 실행하고 줄바꿈 뒤를 버린다. 다른 프로그램이 실행 파일을 직접 호출하면
# 실행 파일 경로로 시작하는 커맨드 줄 전체를 Python에 전달하고 cmd를 종료한다.
def launcher_files(home: Path, code: Path = CODE_ROOT) -> dict[Path, str]:
    folder, python = home / ".local" / "bin", str(Path(sys.executable).resolve())
    script = (code / NESTLAB_CLI.relative_to(CODE_ROOT)).resolve()
    return {
        folder / "nestlab": (f'#!/bin/sh\n# {MARKER}\nexec {shlex.quote(Path(python).as_posix())} -B -X utf8 '
                             f'{shlex.quote(script.as_posix())} "$@"\n'),
        folder / "nestlab.cmd": "\r\n".join((
            "@echo off", "@chcp 65001>nul", f"rem {MARKER}", "setlocal enabledelayedexpansion",
            f'set "{COMMAND_LINE}=!cmdcmdline:*cmd.exe /c =!"', f"""set "CALLED=!{COMMAND_LINE}:"=!\"""",
            'set "DIRECT=%~f0!CALLED:*%~f0=!"', f'if /i not "!DIRECT!"=="!CALLED!" set "{COMMAND_LINE}="',
            "setlocal disabledelayedexpansion",
            f'"{python.replace("%", "%%")}" -B -X utf8 "{str(script).replace("%", "%%")}" %*',
            f"if defined {COMMAND_LINE} exit %errorlevel%", "exit /b %errorlevel%", "")),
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
