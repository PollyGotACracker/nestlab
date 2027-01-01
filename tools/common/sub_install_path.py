"""훅과 스킬 관리자의 커맨드 인자를 검사하고 적용 대상과 경로를 결정한다."""
import os
import sys
from argparse import ArgumentParser
from pathlib import Path
from typing import Literal


# 경로 옵션을 생략하면 현재 폴더를 반환한다. 값 없이 옵션만 지정하면 절대경로를 입력받는다.
def install_path(parser: ArgumentParser, value: str | Literal[True] | None) -> Path:
    if value is None:
        return Path.cwd()
    example = r"C:\Projects\My Project" if os.name == "nt" else "/Users/me/Projects/My Project"
    while True:
        try:
            raw = input(f"프로젝트 절대경로 (예: {example}): ") if value is True else value
        except EOFError:
            parser.error("경로 입력이 중단되었습니다.")
        raw = raw.strip()
        if len(raw) >= 2 and raw[0] in "\"'" and raw[-1] == raw[0]:
            raw = raw[1:-1]
        path = Path(raw)
        if path.is_absolute() and path != Path(path.anchor):
            return path
        message = f"드라이브나 파일 시스템 루트 이외의 절대경로를 입력하십시오. 예: {example}"
        if value is not True:
            parser.error(message)
        print(message)


# 현재 폴더가 기본값이며 전역 설치와 지정 폴더 설치는 동시에 선택할 수 없다.
def add_location(parser: ArgumentParser) -> None:
    location = parser.add_mutually_exclusive_group()
    location.add_argument("-p", "--path", nargs="?", const=True, help="프로젝트 절대경로(기본: 현재 폴더)")
    location.add_argument("-g", "--global", dest="user_home", action="store_true", help="사용자 전역에 적용")


# 관리자 이름과 선택 가능한 이름 목록을 기준으로 인자를 검사하고 파서와 해석한 인자를 반환한다.
def manager_args(argv, prog: str, names: list[str]):
    hook = prog == "nestlab hook"
    action, label = ("install", "훅 설치") if hook else ("link", "스킬 연결")
    parser = ArgumentParser(prog=prog, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="선택할 수 있는 이름 목록")

    # 훅 제거는 설치 범위 전체에 적용하고 스킬 연결 해제는 이름별 선택도 허용한다.
    operations = {action: label}
    if hook:
        add_location(actions.add_parser("uninstall", allow_abbrev=False, help="선택한 범위의 훅 설치본 전체 제거"))
    else:
        operations["unlink"] = "스킬 연결 해제"
    selectors = {}
    for mode, description in operations.items():
        setup = actions.add_parser(mode, allow_abbrev=False, help=description)
        setup.add_argument("selected", nargs="*", metavar="NAME", help="선택할 이름")
        setup.add_argument("-a", "--all", action="store_true", help="전체 선택")
        add_location(setup)
        selectors[mode] = setup
    add_location(actions.add_parser("check", allow_abbrev=False, help="상태 확인"))
    parser.set_defaults(selected=None)

    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        args = ["--help"]
    elif args[0] in ("-l", "--list"):
        args[0] = "list"
    elif args[0].startswith("-") and args[0] not in ("-h", "--help"):
        args.insert(0, action)
    parsed = parser.parse_args(args)

    # 전체 선택과 개별 이름 지정 중 한 방식만 허용한다.
    if parsed.action in selectors:
        setup = selectors[parsed.action]
        if parsed.all == bool(parsed.selected):
            setup.error("이름을 지정하거나 --all을 선택하십시오.")
        for name in parsed.selected:
            if name not in names:
                setup.error(f"목록에 없는 이름: {name}")
    return parser, parsed
