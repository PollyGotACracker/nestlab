---
title: Nestlab 설정 OpenClaw 연결
description: "공통 설치 뒤 OpenClaw에 nestlab 스킬을 연결하는 절차이다."
type: document
created: 2026-10-03
modified: 2026-12-28
---

# OpenClaw 연결

[공통 설치](setup.md)를 완료한 뒤 저장소 폴더에서 진행한다.

## 에이전트 등록

`~/.openclaw/workspace-<역할>`을 workspace로 지정해 에이전트를 등록한다.

```bash
# 에이전트 등록
openclaw agents add <역할> --workspace "$(cygpath -m ~/.openclaw/workspace-<역할> 2>/dev/null || echo ~/.openclaw/workspace-<역할>)"
```

전역 지침과 에이전트 지침을 합친 `AGENTS.md`와 persona 파일 `SOUL.md`를 에이전트 workspace에 저장한다.

```bash
# workspace 폴더 생성
mkdir -p ~/.openclaw/workspace-<역할>
# AGENTS.md 생성
cat AGENTS.global.md ".agents-shared/agents/<역할>/AGENTS.md" > ~/.openclaw/workspace-<역할>/AGENTS.md
# SOUL.md 복사
cp ".agents-shared/agents/<역할>/SOUL.md" ~/.openclaw/workspace-<역할>/SOUL.md
```

```bash
# 등록한 에이전트 확인
openclaw agents list --bindings
```

- `<역할>`은 `.agents-shared/agents/` 아래 폴더 이름이다.
- `AGENTS.global.md`, 에이전트 `AGENTS.md`, `SOUL.md`를 수정하면 두 번째 코드 블록을 다시 실행한다.
  cf. [OpenClaw multi-agent](https://docs.openclaw.ai/concepts/multi-agent), [OpenClaw agent workspace](https://docs.openclaw.ai/concepts/agent-workspace)

## 전역 지침 연결

```bash
# 전역 지침 symlink 생성
MSYS=winsymlinks:nativestrict ln -s "$(pwd -W 2>/dev/null || pwd)/AGENTS.global.md" ~/.openclaw/workspace/AGENTS.md
```

- 이 연결은 기본 에이전트(`main`)에 적용된다.
  그 밖의 에이전트는 [에이전트 등록](#에이전트-등록)의 합친 `AGENTS.md`로 전역 지침을 읽는다.
- `File exists`가 표시되면 기존 `~/.openclaw/workspace/AGENTS.md`를 확인해 삭제한 뒤 다시 실행한다.
- Windows에서 `Operation not permitted`가 표시되면 개발자 모드를 활성화하고 터미널을 새로 연다.
- sandbox 모드를 사용하면 `ln -s` 대신 `cp`로 복사본을 생성한다.
