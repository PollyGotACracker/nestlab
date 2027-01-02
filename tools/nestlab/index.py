"""선택한 nestlab 기능의 진입점을 실행한다."""
import argparse
import os
import runpy
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
SHARED = TOOLS.parent / ".agents-shared" / "tools"
# 커맨드별 폴더명과 도움말
COMMANDS = {
    "doc validate": ("document_validator", "문서 검증기"),
    "hook": ("hook_manager", "훅 설치 관리자"),
    "skill": ("skill_manager", "스킬 설치 관리자"),
    "agent": ("agent_manager", "에이전트 설치 관리자"),
    "terminal": ("terminal_manager", "터미널 설정 관리자"),
    "wiki path": ("wiki_path_manager", "위키 경로 관리자"),
    "discord config": ("discord_configurator", "Discord 설정 관리자"),
    "github webhook": ("github_webhook_registrar", "GitHub 웹훅 등록기"),
    "task worktree": ("task_worktree_manager", "작업 Worktree 관리자"),
    "task docs": ("task_log_manager", "작업 로그 관리자"),
    "task select": ("task_selector", "작업 선택기"),
    "task responses": ("task_response_generator", "작업 응답 생성기"),
}


# 커맨드 인자를 반환한다. 실행 파일이 커맨드 줄을 전달하면 cmd가 나누거나 버린 내용까지 복원한다.
def command_args() -> list[str]:
    line = os.environ.pop("NESTLAB_COMMAND_LINE", "")
    if not line:
        return sys.argv[1:]
    # cmd는 전체 커맨드를 따옴표로 한 번 더 감싼다.
    line = line[1:-1] if line.startswith('""') else line
    import ctypes
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.restype, count = ctypes.POINTER(ctypes.c_wchar_p), ctypes.c_int()
    return split(line, ctypes.byref(count))[1:count.value]


# 기능 이름을 먼저 구분하고 나머지 인자는 각 도구에 그대로 전달한다.
def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = command_args()
    groups = {name.split()[0] for name in COMMANDS if " " in name}
    group = args[0] if args and args[0] in groups else ""
    if group:
        args = args[1:]
    parser = argparse.ArgumentParser(
        prog=f"nestlab {group}".strip(), usage="%(prog)s <기능> [옵션]",
        formatter_class=argparse.RawTextHelpFormatter,
        description="\n".join(f"nestlab {name:18} {label}" for name, (_, label) in COMMANDS.items()
                              if not group or name.startswith(group + " ")),
        epilog="기능별 도움말: nestlab <기능> -h")
    if not args or args[0] in ("-h", "--help"):
        parser.print_help()
        return 0
    command = f"{group} {args.pop(0)}".strip()
    if command == "validate":
        command = "doc validate"
    if command not in COMMANDS:
        parser.error(f"등록되지 않은 기능입니다: {command}")
    folder, _ = COMMANDS[command]

    # 설치본은 작업 도구와 검증기를 자체 실행하며 설정 변경에는 원본 저장소를 사용한다.
    source = TOOLS.parent / "repo-root"
    tools = TOOLS
    if source.is_file() and not command.startswith("task ") and command != "doc validate":
        tools = Path(source.read_text(encoding="utf-8").strip()) / "tools"
        if not (tools / folder / "index.py").is_file():
            parser.error("원본 저장소에서 도구를 찾을 수 없습니다.")
    base = SHARED if command.startswith("task ") else tools
    entry = base / folder / "index.py"
    sys.path[0] = str(entry.parent)
    sys.argv = [str(entry), *args]
    runpy.run_path(str(entry), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
