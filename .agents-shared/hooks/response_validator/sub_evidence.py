"""현재 턴의 도구 호출과 결과를 대조해 테스트 성공 보고 검사와 파일 변경 여부 판정에 쓸 실행 기록을 만든다."""
import re

from sub_write import SHELLS, is_write_bash

# 완료 보고와 실행 요청
PASS = re.compile(r"(?:테스트|검증|pytest|unittest)[^.!?\n|]{0,32}(?:통과했|통과하였|통과$|성공했|성공$|PASS\b)", re.I)
REQUEST = re.compile(r"수정|변경|구현|고쳐|삭제|실행|테스트|검증")
PLAN = re.compile(r"(?:수정|변경|구현|삭제|실행|테스트|검증|확인)(?:하겠습니다|할게요|해 보겠습니다)[.!~]*$")
# 테스트 실행 커맨드와 결과
TEST = re.compile(r"(?:^|[;&|\n]\s*)(?:(?:(?:python[\d.]*|py)\s+(?:-[XW]\s+\S+\s+|-\S+\s+)*-m\s+)?(?:pytest|unittest|npm (?:run )?test|cargo test|go test|dotnet test|jest|vitest)\b"
                  # 폴더명이나 파일명에 test가 있는 스크립트의 직접 실행
                  r"""|(?:python[\d.]*|py|node)(?:\s+-[XW]\s+\S+|\s+-\S+)*\s+["']?(?=[^\s"';&|]*(?<![a-z])test)[^\s"';&|]+\.(?:py|[cm]?js)\b)""",
                  re.I)
EXIT = re.compile(r'(?:Exit code:?\s*|Process exited with code |"exit_code"\s*:\s*)(-?\d+)', re.I)
FAILED = re.compile(r"^FAILED\b|\b[1-9]\d* (?:failed|errors?)\b|FAILED \((?:failures|errors)=|Script (?:error|failed)|Failed to apply patch", re.I | re.M)
PENDING = re.compile(r"running with (?:session|cell) ID|\"session_id\"\s*:\s*\d+", re.I)
PASSED = re.compile(r"^OK(?:\s+\(.*\))?\r?$|\b[1-9]\d* passed\b|^PASS\b", re.I | re.M)
NO_TEST = "테스트 성공을 뒷받침하는 실행 결과를 찾지 못했습니다. 이번 턴에 이미 실행했으면 이 메시지를 무시하고, 실행하지 않았으면 실제 검증 상태를 보고하십시오."
FAILED_TEST = "테스트 실패 기록과 통과 보고가 일치하지 않습니다. 실패 원인을 수정하고 재검증하거나 실패 범위를 보고하십시오."


# 호출 ID가 일치하는 실행 결과와 성공 여부를 반환한다.
def completed_calls(current: list[dict]):
    calls = {}
    for entry in current:
        for key, call in zip(entry.get("ids", []), entry["calls"]):
            if key:
                calls[key] = call
        outcomes = entry.get("outcomes", {})
        for index, (key, ok) in enumerate(outcomes.items()):
            if key not in calls:
                continue
            name, args = calls[key]
            results = entry["results"]
            output = results[index] if len(results) == len(outcomes) else ""
            codes = EXIT.findall(output)
            pending = bool(PENDING.search(output)) and not codes
            success = ok and not pending and not FAILED.search(output) and all(code == "0" for code in codes)
            yield name, args, success, output, codes, pending


# 웹 도구와 저장소 조회의 실행 결과를 구분한다. 응답 본문이 없는 호출은 근거에서 제외한다.
def investigation(current: list[dict]) -> set[str]:
    found = set()
    for name, args, success, output, _, _ in completed_calls(current):
        source = args.get("input", "") if name == "exec" else ""
        web = name in ("WebSearch", "WebFetch", "web_search", "web__run") or re.search(
            r"tools\.(?:web__run|web\.run)\(", source)
        if web:
            found.add("attempt")
        if not success or not output.strip() or output.strip() in ("[]", "{}", "null"):
            continue
        if web:
            found.add("web")
        elif name in ("Read", "Grep", "Glob", "Bash", "PowerShell", "exec_command") or "tools.exec_command(" in source:
            found.add("local")
    return found


# 같은 테스트 커맨드의 재실행은 마지막 결과를 사용한다.
def evidence(current: list[dict]) -> tuple[bool, dict[tuple, bool | None]]:
    tests = {}
    edited = False
    for name, args, success, output, codes, pending in completed_calls(current):
        source = str(args.get("input", "")) if name == "exec" else ""
        if name in ("Edit", "Write", "NotebookEdit", "apply_patch") or "tools.apply_patch(" in source:
            edited |= success
        if name in (*SHELLS, "exec_command"):
            cmd = args.get("cmd") or args.get("command") or ""
            cmd = " ".join(cmd) if isinstance(cmd, list) else cmd
        elif "tools.exec_command(" in source:
            field = re.search(r"""["']?cmd["']?\s*:\s*(["'\x60])(.*?)\1""", source, re.S)
            cmd = field[2] if field else ""
        else:
            continue
        edited |= success and is_write_bash(cmd)
        if TEST.search(cmd.strip()):
            # 셸을 실행한 도구의 성공과 테스트 프로세스의 종료를 구분한다.
            finished = PASSED.search(output) or (codes or name in SHELLS) and not re.search(r"[;|&]", cmd)
            tests[(args.get("workdir"), cmd.strip())] = None if pending or (success and not finished) else success
    return edited, tests
