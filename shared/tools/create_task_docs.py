#!/usr/bin/env python3
"""독립 템플릿으로 작업 문서를 생성한다."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "common"))
from sub_task_docs import STAGES, create


# CLI 입력으로 문서를 생성하고 새 파일 경로를 출력한다.
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", dest="task_id")
    parser.add_argument("--title")
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--root", type=Path)
    args = parser.parse_args()
    if not args.task_id or not args.title or not args.stage:
        parser.error("문서 생성에는 --task, --title, --stage가 필요합니다.")
    try:
        for path in create(args.root or Path.cwd(), args.task_id, args.title, args.stage):
            print(path)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
