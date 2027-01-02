#!/usr/bin/env python3
"""공용 스킬 원본을 지정 폴더나 전역 스킬 폴더에 복사하고 설치 상태를 확인한다."""
from __future__ import annotations

import sys
from pathlib import Path

# 공용 모듈과 스킬 관리자의 모듈을 불러온다.
TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS / "common"), str(TOOLS)]

from skill_manager.sub_check import check
from sub_install_path import install_path, manager_args
from skill_manager.sub_config import INSTALL_DIRS, SOURCE
from skill_manager.sub_status import read_skills, stale_entries
from sub_copy import manage


# 선택한 스킬을 설치하거나 제거하고 전체 작업일 때만 사라진 원본의 사본을 정리한다.
def update(action: str, path: Path | None = None, names: list[str] | None = None) -> int:
    skills = [s for s in read_skills() if not names or s.name in names]
    problems = 0
    for label, folder, _, homes in INSTALL_DIRS if path is None else [("지정 위치", path, "스킬", [])]:
        print(f"[{label}] {folder}")
        if homes and not any(h.is_dir() for h in homes):
            print("  건너뜀: 사용하는 도구 설정 폴더 없음")
            continue
        for skill in skills:
            problems += manage(skill, folder / skill.name, action)
        if not names:
            for entry in stale_entries(folder):
                problems += manage(SOURCE / entry.name, entry, "uninstall")
    return int(bool(problems))


# 커맨드라인 인자로 list, check, install, uninstall 중 하나를 실행한다.
# 인자가 잘못되면 사용법을 출력하고 2를 반환한다.
def main(argv=None) -> int:
    # 입출력 인코딩을 UTF-8로 맞춘다.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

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
        return check(folder) if args.action == "check" else update(args.action, folder, args.selected)
    except OSError as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
