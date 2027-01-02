#!/usr/bin/env python3
"""기존 작업을 작업 색인의 현재 진행 작업으로 지정한다."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "common"))
from sub_paths import TASK_REL
from sub_task_docs import check_names
from sub_task_index import refresh_index, status_row


# 미완료 작업을 선택한 뒤 작업 색인 경로를 출력한다.
def main() -> int:
    parser = argparse.ArgumentParser(prog="nestlab task select", description="현재 진행 작업을 지정합니다.")
    parser.add_argument("-t", "--task", dest="task_id", required=True, help="작업 ID")
    parser.add_argument("-r", "--root", type=Path, help="프로젝트 경로(기본값: 현재 폴더)")
    args = parser.parse_args()
    root = args.root or Path.cwd()
    try:
        check_names(args.task_id, ("status",))
    except ValueError as error:
        parser.error(str(error))
    try:
        if not (root / TASK_REL / args.task_id / "status.md").is_file():
            raise ValueError(f"경과 문서가 없는 작업입니다: {args.task_id}")
        if status_row(root, args.task_id)[1] == "완료":
            raise ValueError(f"이미 완료한 작업입니다: {args.task_id}")
        print(refresh_index(root, args.task_id, current=True))
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
