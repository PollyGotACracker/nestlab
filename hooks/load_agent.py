#!/usr/bin/env python3
"""SessionStart, UserPromptSubmit, SubagentStart: 에이전트 지침과 성향을 주입한다."""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

# 공용 모듈 폴더를 불러온다.
sys.path.insert(0, str(Path(__file__).resolve().parent / "common"))

from sub_paths import AGENT_REL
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

# 스크립트 위치를 기준으로 에이전트 구성 원본을 찾는다.
def find_bundle_root() -> Path:
    root = Path(__file__).resolve().parent.parent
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
ERR_COMMON_DOC = "공통 지침 문서를 {core_file}에서 찾지 못했습니다."

TONE_REMINDER = "Persona의 Tone Guide를 적용하십시오."


# hook 이벤트 이름과 추가 맥락을 받아 hook 출력 JSON을 쓴다.
def write_context(event: str, context: str) -> None:
    json.dump({"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}},
              sys.stdout, ensure_ascii=False)


# 요청한 에이전트의 문서를 읽어 hook 출력 JSON을 쓴다.
# 에이전트가 정해지지 않았거나 알 수 없으면 아무것도 출력하지 않는다.
def main() -> int:
    # 인자와 hook 입력을 읽고 요청한 에이전트를 정한다.
    parser = argparse.ArgumentParser()
    # 에이전트 지침은 항상 넣는다. 설치된 Codex 설정이 넘기는 인자라 받기만 한다.
    parser.add_argument("--include-role", action="store_true")
    parser.add_argument("--default-role")
    args = parser.parse_args()

    # 표준 입력에서 hook 입력을 읽고 요청된 역할을 구한다.
    payload = json.load(sys.stdin)
    event = payload.get("hook_event_name") or "SessionStart"
    requested = resolve_agent(payload, args.default_role)
    if not requested:
        if payload.get("agent_type"):
            raise ValueError(f"에이전트 역할을 확인할 수 없어 persona 주입을 중단했습니다: {payload['agent_type']}")
        return 0

    # 요청한 에이전트를 역할 이름으로 바꾼다. 알 수 없는 역할이면 출력하지 않는다.
    root = find_bundle_root()
    role_to_name = discover_agents(root)
    name_to_role = {name: role for role, name in role_to_name.items()}

    # 요청 이름을 역할로 바꾸고 알 수 없는 역할이면 끝낸다.
    role = name_to_role.get(requested, requested)
    if role not in role_to_name:
        return 0

    # 사용자 메시지마다 실행할 때는 문서 대신 말투 안내 한 줄만 쓴다.
    if event == "UserPromptSubmit":
        write_context(event, TONE_REMINDER)
        return 0

    # 에이전트 지침, 성향, 공통 지침 원본이 있는지 확인한다.
    role_dir = root / AGENT_REL / role
    role_file = role_dir / "AGENTS.md"
    soul_file = role_dir / "SOUL.md"
    if not role_file.is_file() or not soul_file.is_file():
        raise FileNotFoundError(ERR_ROLE_DOCS.format(role_dir=role_dir))

    # 공통 지침 파일이 있는지 확인한다.
    core_file = root / "AGENTS.md"
    if not core_file.is_file():
        raise FileNotFoundError(ERR_COMMON_DOC.format(core_file=core_file))

    # 성향 문서, 에이전트 지침 순으로 합쳐 hook 출력으로 쓴다.
    # 성향 문서를 맨 앞에 두어 출력이 길어 잘려도 이름 선언이 남게 한다.
    sections = ["# Persona\n\n" + soul_file.read_text(encoding="utf-8").strip(),
                "# Role\n\n" + strip_frontmatter(role_file.read_text(encoding="utf-8"))]
    # 작업 색인은 director 메인 세션에만 주입한다. 다른 역할은 작업 단계를 기록하지 않는다.
    from sub_paths import TASK_INDEX_REL
    from sub_task_index import local
    workspace = Path(payload.get("cwd") or Path.cwd()).resolve()
    index = local(workspace, workspace / TASK_INDEX_REL)
    if role == "director" and main_session(payload) and index.is_file():
        sections.append("작업 시작 전 다음 색인의 현재 진행 작업을 확인하고, 다른 작업을 진행하면 "
                        f"{TASK_INDEX_REL}의 `## 현재 진행 작업` 절을 해당 작업 줄로 바꾸십시오.\n"
                        + index.read_text(encoding="utf-8-sig"))
    # 압축 뒤 첫 모델 요청 전에 현재 진행 작업의 다음 작업 줄을 재주입한다. 줄에 기록하지 않은 약속은 재주입되지 않는다.
    if payload.get("source") == "compact" and role == "director" and main_session(payload) and index.is_file():
        from sub_task_index import selected_status
        status = selected_status(workspace)
        found = re.findall(r"(?m)^- 다음 작업:.*$", status.read_text(encoding="utf-8-sig")) if status else []
        if found:
            sections.append("압축 전 기록한 현재 진행 작업의 다음 작업입니다. 첫 응답에서 이 작업을 이어 수행하십시오.\n" + found[-1])

    # 에이전트 지침을 hook 출력으로 내보낸다.
    write_context(event, "\n\n---\n\n".join(sections))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"load_agent.py: {exc}", file=sys.stderr)
        raise SystemExit(1)
