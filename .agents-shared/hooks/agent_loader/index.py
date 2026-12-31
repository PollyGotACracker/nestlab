#!/usr/bin/env python3
"""SessionStart, UserPromptSubmit, SubagentStart: 에이전트 지침과 성향을 주입한다."""
from __future__ import annotations
import json
import re
import sys
from pathlib import Path

# 공용 모듈 폴더를 불러온다.
HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS)]

from sub_paths import AGENT_REL, ROOT
from sub_agents import discover_agents
from sub_role import main_session, resolve_role

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")


# frontmatter를 뺀 본문을 반환한다.
def strip_frontmatter(text: str) -> str:
    if not text.startswith("---"):
        return text.strip()
    parts = text.split("---", 2)
    return parts[2].lstrip().strip() if len(parts) == 3 else text.strip()


ERR_CORE_MISSING = "{root}에 원본 AGENTS.md가 없습니다."
ERR_AGENTS_MISSING = "{root}에 에이전트 원본 폴더가 없습니다."

# 에이전트 구성 원본이 있는 저장소 루트를 반환한다. 원본이 없으면 FileNotFoundError를 발생시킨다.
def find_bundle_root() -> Path:
    root = ROOT
    if not (root / "AGENTS.md").is_file():
        raise FileNotFoundError(ERR_CORE_MISSING.format(root=root))
    if not (root / AGENT_REL).is_dir():
        raise FileNotFoundError(ERR_AGENTS_MISSING.format(root=root))
    return root


# hook 입력과 실행 환경에서 에이전트 이름이나 역할을 정한다.
# 정해지지 않으면 None이다.
def resolve_agent(payload: dict, default_role: str | None) -> str | None:
    return resolve_role(payload, default_role)


ERR_ROLE_DOCS = "{role_dir}에 에이전트 문서가 없습니다."

TONE_REMINDER = "모든 응답에 Persona의 말투와 감정 표현을 적용하십시오."


# hook 이벤트 이름과 추가 맥락을 받아 hook 출력 JSON을 쓴다.
def write_context(event: str, context: str) -> None:
    json.dump({"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}},
              sys.stdout, ensure_ascii=False)


# 실행 인자에서 (에이전트 지침 포함 여부, 기본 역할)을 읽는다. argparse는 실행 비용이 커서 등록된 형식 밖의 인자에만 사용한다.
# Codex는 에이전트 지침을 hook으로만 받으므로 설정에서 `--include-role`을 전달한다.
def read_options() -> tuple[bool, str | None]:
    include = sys.argv[1:2] == ["--include-role"]
    rest = sys.argv[1 + include:]
    if not rest:
        return include, None
    if len(rest) == 2 and rest[0] == "--default-role" and rest[1] and not rest[1].startswith("-"):
        return include, rest[1]
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--include-role", action="store_true")
    parser.add_argument("--default-role")
    args = parser.parse_args()
    return args.include_role, args.default_role


# 요청한 에이전트의 문서를 읽어 hook 출력 JSON을 쓴다.
# 에이전트가 정해지지 않았거나 알 수 없으면 아무것도 출력하지 않는다.
def main() -> int:
    include_role, default_role = read_options()

    # 표준 입력에서 hook 입력을 읽고 요청된 역할을 구한다.
    payload = json.load(sys.stdin)
    event = payload.get("hook_event_name") or "SessionStart"
    requested = resolve_agent(payload, default_role)
    if not requested:
        return 0

    # 요청한 에이전트를 역할 이름으로 바꾼다. 알 수 없는 역할이면 출력하지 않는다.
    root = find_bundle_root()
    role_to_name = discover_agents(root)
    name_to_role = {name: role for role, name in role_to_name.items()}

    # 요청 이름을 역할로 바꾸고 알 수 없는 역할이면 끝낸다.
    role = name_to_role.get(requested, requested)
    if role not in role_to_name:
        return 0

    if event == "UserPromptSubmit":
        write_context(event, TONE_REMINDER)
        return 0

    # 에이전트 지침과 성향 원본이 있는지 확인한다.
    role_dir = root / AGENT_REL / role
    role_file = role_dir / "AGENTS.md"
    soul_file = role_dir / "SOUL.md"
    if not role_file.is_file() or not soul_file.is_file():
        raise FileNotFoundError(ERR_ROLE_DOCS.format(role_dir=role_dir))

    # 성향 문서, 에이전트 지침 순으로 합쳐 hook 출력으로 쓴다.
    # 성향 문서를 맨 앞에 두어 출력이 길어 잘려도 이름 선언이 남게 한다.
    sections = ["# Persona\n\n" + soul_file.read_text(encoding="utf-8").strip()]
    # Codex 서브에이전트는 사용자 입력 없이 시작하므로 성향 직후에 안내한다.
    if event == "SubagentStart" and include_role:
        sections.append(TONE_REMINDER)
    # agent_type이 있는 Claude 실행은 에이전트 지침을 시스템 프롬프트로 받으므로 제외한다.
    if include_role or not payload.get("agent_type"):
        sections.append("# Role\n\n" + strip_frontmatter(role_file.read_text(encoding="utf-8")))
    # 압축 후 현재 작업의 다음 작업만 복원한다.
    if payload.get("source") == "compact" and role in ("assistant", "director") and main_session(payload):
        from sub_task_index import selected_status, status_row
        workspace = Path(payload.get("cwd") or Path.cwd()).resolve()
        status = selected_status(workspace)
        if status and status_row(workspace, status.parent.name)[1] != "완료":
            found = re.findall(r"(?m)^- 다음 작업:[ \t]*(.+)$", status.read_text(encoding="utf-8-sig"))
            if found and found[-1].strip() not in ("", "없음", "기록 없음") and not found[-1].startswith("<"):
                sections.append("다음 작업: " + found[-1].strip())

    # 에이전트 지침을 hook 출력으로 내보낸다.
    write_context(event, "\n\n---\n\n".join(sections))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"agent_loader/index.py: {exc}", file=sys.stderr)
        raise SystemExit(1)
