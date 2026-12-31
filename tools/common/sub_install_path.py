"""스킬과 훅 설치 도구에서 입력한 절대경로를 검사한다."""
import os
import sys
from argparse import ArgumentParser
from pathlib import Path
from typing import Literal


# --path 값이 없으면 입력을 요청하고, 직접 지정한 값이 잘못되면 사용법을 출력한다.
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


# 설치와 연결에만 선택 옵션을 제공하고 기존 옵션 단독 호출도 해석한다.
def manager_args(argv, prog: str, names: list[str]):
    hook = prog == "nestlab hook"
    action, label = ("install", "훅 설치") if hook else ("link", "스킬 연결")
    parser = ArgumentParser(prog=prog, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="선택할 수 있는 이름 목록")
    setup = actions.add_parser(action, allow_abbrev=False, help=label)
    choice = setup.add_mutually_exclusive_group()
    choice.add_argument("-a", "--all", action="store_true", help="전체 선택(기본값)")
    choice.add_argument("-A", "--add", nargs="+", action="extend", choices=names, metavar="NAME",
                        help="지정한 이름만 추가")
    add_location(setup)
    add_location(actions.add_parser("check", allow_abbrev=False, help="상태 확인"))
    add_location(actions.add_parser("remove", allow_abbrev=False, help="훅 제거" if hook else "스킬 연결 해제"))
    parser.set_defaults(add=None)

    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        args = ["--help"]
    elif args[0] in ("-l", "--list"):
        args[0] = "list"
    elif args[0] == ("uninstall" if hook else "unlink"):
        args[0] = "remove"
    elif args[0].startswith("-") and args[0] not in ("-h", "--help"):
        args.insert(0, action)
    return parser, parser.parse_args(args)
