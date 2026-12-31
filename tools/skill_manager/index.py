#!/usr/bin/env python3
"""공용 스킬 원본을 지정 폴더나 전역 스킬 폴더에 연결하고 연결 상태를 확인한다."""
from __future__ import annotations

import sys
from pathlib import Path

# 공용 모듈과 스킬 관리자의 모듈을 불러온다.
TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS / "common"), str(TOOLS)]

from skill_manager.sub_check import check
from sub_install_path import install_path, manager_args
from skill_manager.sub_link import link
from skill_manager.sub_status import read_skills
from skill_manager.sub_unlink import unlink


# 커맨드라인 인자로 list, check, link, remove 중 하나를 실행한다.
# 인자가 잘못되면 사용법을 출력하고 2를 반환한다.
def main(argv=None) -> int:
    # 입출력 인코딩을 UTF-8로 맞춘다.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    commands = {"check": check, "link": link, "remove": unlink}
    names = [s.name for s in read_skills()]
    parser, args = manager_args(argv, "nestlab skill", names)
    if args.action == "list":
        print(*names, sep="\n")
        return 0
    try:
        folder = None
        if not args.user_home:
            root = install_path(parser, args.path).resolve()
            folder = root / ".agents" / "skills"
            if root == Path.home().resolve() or folder.resolve() != folder:
                parser.error("프로젝트 폴더를 지정하거나 전역에 적용하려면 --global을 사용하십시오.")
        return link(folder, args.add) if args.action == "link" else commands[args.action](folder)
    except OSError as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
