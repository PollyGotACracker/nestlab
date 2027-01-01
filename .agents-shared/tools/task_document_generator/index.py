#!/usr/bin/env python3
"""독립 템플릿으로 작업 문서를 생성한다."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "common"))
from sub_task_docs import KINDS, create

GUIDES = {
    "status": """작업 단계
- 계획: 요구사항, 작업 계획 및 범위, 작업 완료 기준을 정할 때 기록하십시오.
- 구현: 요구사항에 따라 작업을 시작 또는 재개할 때 기록하십시오.
- 검증: 이 작업의 요구사항 목록에서 확정한 항목을 모두 구현한 뒤 결과를 확인할 때 기록하십시오.
  제외하거나 폐기한 항목은 대상에서 제외합니다. 검증 결과로 인한 재구현은 검증 단계를 유지하십시오.
  요구사항 및 작업 계획의 변경이 필요하면 계획으로 돌아가십시오.
- 완료: 검증과 요청한 후속 작업을 모두 마쳤을 때 기록하십시오.

작업 경과
- 재개 시 기존 요청과 결정 사항, 확인 시각을 보존하십시오.
- 변경된 요구사항과 결정 결과는 해당 요구사항에 기록하십시오.
- 별도 승인이 필요한 조작은 승인 범위와 시각을 확인하여 기록하십시오.
- 진행 항목마다 현지 날짜와 시각을 기록하십시오.
- 다음 작업은 재개 대상, 담당과 실행 조건을 한 줄로 작성하고 완료 시 없음으로 표시하십시오.
- 실제로 실행한 테스트의 조건과 결과를 기록하십시오.""",
    "implement": """구현안
- 구현안별로 담당 범위와 검증 기준을 작성하십시오. 사용자 확인이 필요하면 실제 답과 시각을 기록하십시오.
- 경과 문서가 있으면 재구현 원인은 원인 분석 절에 기록하십시오.
- reviewer는 구현 문서에 지정한 변경 대상 파일의 diff에서 확인 위치를 찾으십시오.""",
    "research": """조사 결과
- 내용이 없는 절에도 제목을 유지하고 없음으로 표시하십시오.
- 반환 전에 판단 기준별 충족 여부와 결론 형식을 결과와 대조하고 빈칸은 추가 조사로 채우십시오.
- 저장 훅이 조사 항목마다 반환 보고를 삽입합니다. 코드 블록 없이 작성하십시오.""",
    "refute": """반증 결과
- 저장 훅이 조사 결과에서 주장 목록을 추출하고 반증 회차별 결과를 절 끝에 추가합니다.
- 코드 블록 없이 모든 칸을 작성하고 내용이 없는 칸은 없음으로 표시하십시오.""",
    "incident": "",
    "index": """현재 진행 작업과 미완료 목록에는 작업 링크와 단계를 표시합니다.
미완료 목록은 생성 시각, 완료 목록은 완료 시각을 기준으로 최신 작업부터 표시합니다.""",
}


# 문서 종류에 해당하는 공통 작성 기준과 전용 안내를 반환한다.
def writing_help(kind: str) -> str:
    lines = ["쓰기 전 확인"]
    if kind != "index":
        lines.extend(["- 건조체로 작성하십시오.", "- 다른 칸이나 문서를 참조하지 말고 해당 칸에 내용을 직접 작성하십시오."])
    if kind in KINDS:
        lines.extend(["- 모든 제목을 유지하십시오.",
                      "- 한계에 미확정, 미검증, 미확인, 미완료, 미측정, 검증 대기, 확인 필요, 추후 확인을 쓰면 저장이 거부됩니다."])
    return "\n".join(lines) + "\n\n" + GUIDES[kind]


# CLI 입력으로 문서를 생성하고 새 파일 경로를 출력한다.
def main() -> int:
    args = sys.argv[1:]
    kind = args[0] if len(args) == 2 and args[1] in ("-h", "--help") and args[0] in GUIDES else None
    if kind:
        print(writing_help(kind))
        return 0
    parser = argparse.ArgumentParser(prog="nestlab task docs", description="작업 문서를 생성합니다.",
                                     epilog=f"작성 요령: nestlab task docs <종류> --help ({', '.join(GUIDES)})")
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
