#!/usr/bin/env python3
"""독립 템플릿으로 작업 문서를 생성한다."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "common"))
from sub_task_docs import KINDS, create


# CLI 입력으로 문서를 생성하고 새 파일 경로를 출력한다.
def main() -> int:
    parser = argparse.ArgumentParser(prog="nestlab task docs", description="작업 문서를 생성합니다.")
    parser.add_argument("-t", "--task", dest="task_id", required=True, help="작업 ID")
    parser.add_argument("-T", "--title", required=True, help="작업 제목")
    parser.add_argument("kinds", nargs="*", metavar="KIND", help=f"문서 종류: {', '.join(KINDS)} (기본값: status)")
    parser.add_argument("-r", "--root", type=Path, help="프로젝트 경로(기본값: 현재 폴더)")
    args = parser.parse_args()
    try:
        for path in create(args.root or Path.cwd(), args.task_id, args.title, tuple(args.kinds or ["status"])):
            print(path)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
