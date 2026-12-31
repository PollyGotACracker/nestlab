#!/usr/bin/env python3
"""지침의 참조와 금지 패턴 및 Markdown 문장의 규칙 위반을 검사한다."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from document_validator import sub_config as config
from document_validator.sub_config import ROOT, SKIP_DIRS
from document_validator.sub_paths import build_name_index
from document_validator.sub_rules import check_file, instruction_target
from document_validator.sub_sentence import HOME_PATH, PRIVATE, check_sentence

HOOKS = Path(__file__).resolve().parents[2] / ".agents-shared" / "hooks" / "common"
# 지침 위반 유형별 수정 방법
FIXES = {
    config.KIND_PATH: "실제 경로로 수정하십시오.",
    config.KIND_SECTION: "절 제목과 일치하도록 수정하십시오.",
    config.KIND_CROSS: "다른 지침의 절 참조를 제거하십시오.",
    config.KIND_RULE_ID: "규칙 식별자를 제거하십시오.",
    config.KIND_NEGATIVE: "긍정형으로 수정하십시오.",
    config.KIND_AGENT: "에이전트 이름을 제거하십시오.",
    config.KIND_RECORD: "작업 기록 식별자를 제거하십시오.",
}


# 경로나 절 참조에 포함된 개인 정보를 가린다.
def safe_detail(detail: str) -> str:
    return "..." if HOME_PATH.search(detail) or PRIVATE.search(detail) else detail


# PreToolUse hook 입력(Edit, Write, apply_patch)의 쓰기 뒤 파일 내용 중 검사 대상만 검사한다.
# 쓰기 전 내용에 없던 위반이 있으면 deny JSON을 출력하고, 쓰기 뒤 내용을 계산하지 못하면 판정을 건너뛴다. 오류는 통과한다.
def hook_main() -> int:
    # 쓰기 대상 중 저장소 안의 검사 대상만 골라 쓰기 뒤 내용을 검사한다.
    try:
        sys.path.insert(0, str(HOOKS))
        from sub_write import added_lines, targets as write_targets
        data = json.load(sys.stdin)
        cwd = Path(data.get("cwd") or ROOT).resolve()
        root = ROOT if cwd.is_relative_to(ROOT) else cwd
        paths = []
        for path in write_targets(data) or []:
            resolved = path.resolve()
            if resolved.is_relative_to(root):
                rel = resolved.relative_to(root).as_posix()
                if instruction_target(rel):
                    paths.append((path, rel))
        if not paths:
            return 0
        # Python 파일의 검사는 이름 색인을 사용하지 않는다.
        names = build_name_index(root) if any(not rel.endswith(".py") for _, rel in paths) else set()
        found = []
        for path, rel in paths:
            new = added_lines(data, path)[1]
            if new is None:
                continue
            before = {(kind, detail) for _, _, kind, detail in check_file(rel, names, {}, root=root)} if path.is_file() else set()
            found += [v for v in check_file(rel, names, {}, new, root) if (v[2], v[3]) not in before]
    except Exception:
        return 0

    # 위반이 있으면 deny JSON으로 알린다.
    if found:
        lines = [f"{r}:{n}: [{k}] {safe_detail(d)}" for r, n, k, d in found[:20]]
        reason = "\n".join(["지침 위반을 수정한 뒤 다시 작성하십시오.", *lines])
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                          "permissionDecisionReason": reason}}, sys.stdout, ensure_ascii=False)
    return 0


# 폴더 안의 검사 대상 파일을 찾는다. 링크로 연결한 다른 프로젝트는 순회하지 않는다.
def files(target: Path):
    if target.is_file():
        yield target
        return
    for folder, dirs, names in os.walk(target, onerror=raise_error):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
        for name in sorted(names):
            path = Path(folder) / name
            if path.suffix.lower() in {".md", ".py"} and not path.is_symlink() and path.is_file():
                yield path


# 탐색 실패를 파일 읽기 오류로 전달한다.
def raise_error(error: OSError):
    raise error


# 검사 범위와 유형을 선택하고 위반 건수에 따라 종료 코드를 반환한다.
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nestlab doc validate", allow_abbrev=False,
                                     description="지침과 Markdown 문장을 검사합니다. 유형을 생략하면 두 검사를 실행합니다.")
    parser.add_argument("-i", "--inst", dest="instruction", action="store_true", help="지침 검사")
    parser.add_argument("--instruction", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("-s", "--sentence", action="store_true", help="문장 검사")
    parser.add_argument("-t", "--target", type=Path, default=Path.cwd(), help="검사할 파일 또는 폴더(기본값: 현재 폴더)")
    args = parser.parse_args(argv)
    target = args.target.resolve()
    if not target.is_file() and not target.is_dir():
        parser.error(f"검사할 파일 또는 폴더가 없습니다: {target}")

    # 폴더의 일부만 검사해도 저장소 기준 경로를 유지한다.
    base = target.parent if target.is_file() else target
    root = next((p for p in (base, *base.parents) if (p / ".git").exists()), base)
    names = None
    headings = {}
    checked = errors = 0
    try:
        for path in files(target):
            rel = path.relative_to(root).as_posix()
            markdown = path.suffix.lower() == ".md"
            sentence = markdown and (args.sentence or not args.instruction)
            instruction = (args.instruction or not args.sentence) and (
                instruction_target(rel) or (path == target and (markdown and args.instruction or path.suffix == ".py")))
            if not sentence and not instruction:
                continue
            source = path.read_text(encoding="utf-8-sig")
            checked += 1
            if instruction:
                if markdown and names is None:
                    names = build_name_index(root)
                for _, line, kind, detail in check_file(rel, names or set(), headings, source, root):
                    print(f"{rel}:{line}: [{kind}] {safe_detail(detail)} {FIXES[kind]}")
                    errors += 1
            if sentence:
                for line, level, message in check_sentence(source):
                    print(f"{rel}:{line}: [{level}] {message}")
                    errors += level == "오류"
    except (OSError, UnicodeError) as error:
        print(f"파일 읽기 실패: {error}", file=sys.stderr)
        return 2
    if target.is_file() and not checked:
        parser.error("선택한 검사 유형에 맞는 파일을 지정하십시오.")
    print(f"검사 파일: {checked}, 위반 합계: {errors}")
    return int(bool(errors))


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(hook_main() if sys.argv[1:] == ["--hook"] else main())
