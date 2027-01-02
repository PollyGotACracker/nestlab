#!/usr/bin/env python3
"""독립 템플릿으로 작업 로그를 생성, 조회하고 지정한 절에 내용을 기록한다."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "common"))
from sub_paths import TASK_REL
from sub_task_docs import KINDS, check_names, create, write_section

WRITE_USAGE = """추가: nestlab task docs <종류> -t <작업 ID> -s "진행 상황" -a "<내용>" [-a "  - <하위 내용>"]
교체: nestlab task docs <종류> -t <작업 ID> -s "다음 작업" -c "<내용>"
칸 변경: nestlab task docs status -t <작업 ID> -s "작업 단계" -c 검증
번호 절: nestlab task docs implement -t <작업 ID> -s "구현안 1. <이름>/목표" -c "- <내용>"
목록 기호와 기록 시각은 자동으로 추가하고, 없는 번호 절은 템플릿으로 생성합니다.
형식 검사를 통과한 내용만 저장하며 색인과 완료 시각을 함께 갱신합니다."""

GUIDES = {
    "status": """작업 단계
- 계획: 요구사항, 작업 계획 및 범위, 작업 완료 기준을 정할 때 기록하십시오.
- 구현: 요구사항에 따라 작업을 시작 또는 재개할 때 기록하십시오.
- 검증: 이 작업의 요구사항 목록에서 확정한 항목을 모두 구현한 뒤 결과를 확인할 때 기록하십시오.
  제외하거나 폐기한 항목은 대상에서 제외합니다. 검증 결과로 인한 재구현은 검증 단계를 유지하십시오.
  요구사항 및 작업 계획의 변경이 필요하면 계획으로 돌아가십시오.
- 완료: 검증과 요청한 후속 작업을 모두 마쳤을 때 기록하십시오.

원인 분석과 프로젝트 환경
- 원인마다 하위 항목에 출처를 기록하십시오.
- 프로젝트 환경은 지침을 인용하지 말고 실제 설정 파일, 실행 결과 또는 공식 문서로 설명하십시오.

작업 경과와 검증 결과
- 두 절에는 출처를 기재하지 마십시오.
- 작업 경과 아래에 '### 진행 상황'과 '### 다음 작업'을 순서대로 작성하십시오.
- 재개 시 기존 요청과 결정 사항, 확인 시각을 보존하십시오.
- 변경된 요구사항과 결정 근거는 해당 요구사항에 기록하십시오. 사용자 확인이 필요하면 실제 답과 시각을 기록하십시오.
- 별도 승인이 필요한 조작은 승인 범위와 시각을 확인하여 기록하십시오.
- 생성 시각과 완료 시각은 훅이 기록합니다.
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
        lines.extend(["- 템플릿의 제목, 계층과 순서를 유지하십시오.",
                      "- 출처는 저장소 파일과 행 번호, 사용자 발언 시각, 웹 문서 링크 또는 실행 커맨드와 결과 요약으로 작성하십시오.",
                      "- 사용자 설정은 공식 문서를 인용하고 실제 값은 별도로 요약하십시오. 비공개 정보는 제거하십시오.",
                      "- 에이전트 로그, 로컬 전용 파일과 보안 파일은 언급하거나 참조하지 마십시오.",
                      "- 한계에 미확정, 미검증, 미확인, 미완료, 미측정, 검증 대기, 확인 필요, 추후 확인을 쓰면 저장이 거부됩니다."])
        lines.extend(["", "기록 커맨드", WRITE_USAGE])
    return "\n".join(lines) + "\n\n" + GUIDES[kind]


# 지정한 작업 로그를 조회하거나 생성 및 기록 결과를 출력한다.
def main() -> int:
    args = sys.argv[1:]
    kind = args[0] if len(args) == 2 and args[1] in ("-h", "--help") and args[0] in GUIDES else None
    if kind:
        print(writing_help(kind))
        return 0
    parser = argparse.ArgumentParser(prog="nestlab task docs", formatter_class=argparse.RawDescriptionHelpFormatter,
                                     description=f"""작업 로그를 생성, 조회하고 지정한 절에 내용을 기록합니다.
{WRITE_USAGE}

director와 assistant는 필요한 시점에 해당 문서만 생성하고 변경된 내용만 갱신합니다.
단순 구현이나 일괄 치환처럼 결과물만으로 작업을 파악할 수 있으면 기록을 생략합니다.
작업 ID: 현지 시각과 영문 kebab-case 이름(YYYYMMDD-HHMMSS-name)

status     인계할 요구사항과 결정, 현재 결과와 다음 작업
research   설계 대안과 판단 근거
refute     대안별 반증 결과
implement  담당자 간 의존 관계가 있는 작업의 담당 범위와 검증 기준""",
                                     epilog=f"작성 요령: nestlab task docs <종류> --help ({', '.join(GUIDES)})")
    parser.add_argument("-t", "--task", dest="task_id", required=True, help="작업 ID")
    parser.add_argument("-T", "--title", help="작업 제목(생성 시 필수)")
    parser.add_argument("kinds", nargs="*", metavar="KIND", help=f"문서 종류: {', '.join(KINDS)} (기본값: status)")
    parser.add_argument("-r", "--root", type=Path, help="프로젝트 경로(기본값: 현재 폴더)")
    parser.add_argument("-s", "--section", help="기록할 절 또는 머리말 칸의 이름")
    parser.add_argument("-p", "--show", action="store_true", help="지정한 작업 로그 한 개를 조회합니다.")
    content = parser.add_mutually_exclusive_group()
    content.add_argument("-a", "--add", action="append", metavar="LINE", help="절 끝에 추가할 줄(반복 지정 가능)")
    content.add_argument("-c", "--content", action="append", metavar="LINE", help="절 내용을 교체할 줄(반복 지정 가능)")
    args = parser.parse_args()
    root, kinds, values = args.root or Path.cwd(), tuple(args.kinds or ["status"]), args.add or args.content
    if args.show:
        if args.title is not None or args.section is not None or values or len(kinds) != 1:
            parser.error("조회에는 작업 ID와 문서 종류 하나만 지정하십시오.")
    elif bool(args.section) != bool(values) or bool(args.section) == bool(args.title) or (values and len(kinds) > 1):
        parser.error("생성에는 --title을, 기록에는 문서 종류 하나와 --section 및 --add 또는 --content를 지정하십시오.")
    try:
        check_names(args.task_id, kinds)
    except ValueError as error:
        parser.error(str(error))
    try:
        if args.show:
            path = root.resolve() / TASK_REL / args.task_id / f"{kinds[0]}.md"
            if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
                raise ValueError("해당 작업의 일반 문서만 조회할 수 있습니다.")
            print(path.read_text(encoding="utf-8"), end="")
        elif values:
            print(f"기록 완료: {write_section(root, args.task_id, kinds[0], args.section, values, not args.add)}")
        else:
            for path in create(root, args.task_id, args.title, kinds):
                print(path)
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
