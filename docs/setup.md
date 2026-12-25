---
title: Nestlab 설정 공통 설치
description: "도구별 연결 전 모든 환경에서 수행하는 nestlab 설정 공통 설치 절차이다."
type: document
created: 2026-10-10
modified: 2026-12-25
---

# 공통 설치

공통 설치를 완료한 뒤 [도구별 연결](#도구별-연결)을 진행한다.

## 준비 사항

- Python 3.11 이상. `python` 커맨드가 없으면 `python3`로 실행한다.
- Bash. Windows는 Git Bash를 사용한다.
- 연결할 도구. 설치한 뒤 한 번 실행한다.

## 저장소 받기

```bash
# 저장소를 nestlab 폴더에 다운로드한다. 이후 커맨드는 이 폴더에서 실행한다
git clone https://github.com/PollyGotACracker/nestlab.git nestlab
cd nestlab
```

## 전역 설정 설치

```bash
# 위키를 사용하면 shared/settings/wiki-root에 위키 저장소의 절대경로 한 줄을 저장한 뒤 설치한다
# bashrc 실행 함수, Claude Code 설정과 hook, Codex 설정과 hook, Codex 커맨드 규칙을 설치한다
python tools/set_hooks.py install
# 실행 함수를 현재 셸에 적용한다
source ~/.bashrc
```

설치되는 파일은 [전역 설정 설치 내용](#전역-설정-설치-내용)을 참고한다.

### Codex 작업 상태표시줄 선택

1. Codex 입력창에 `/statusline`을 입력한다.
2. `Choose a status line provider`를 선택한다.
3. `nestlab_status`를 선택한다.

## 에이전트 연결

```bash
# ~/.claude/agents, ~/.codex/agents에 저장소 에이전트 폴더를 연결한다
python tools/set_agents.py link
```

- 같은 경로에 다른 파일이나 폴더가 있으면 변경하지 않고 `충돌`로 표시한다.
- Windows에서 symlink 권한이 없으면 junction을 생성한다.

## 스킬 연결

```bash
# ~/.claude/skills, ~/.agents/skills에 공용 스킬을 연결한다
python tools/set_skills.py link
```

- `~/.agents/skills`는 Codex, Cursor, OpenClaw가 공통으로 읽는다.

## 도구별 연결

- 전역 지침 연결과 도구 고유 설정은 각 문서를 따른다.
  - [Claude Code](claude-code.md)
  - [Codex](codex.md)
  - [Cursor](cursor.md)
  - [OpenClaw](openclaw.md)
  - [Hermes](hermes.md)

## 연결 확인

```bash
# 에이전트 연결 상태를 출력한다
python tools/set_agents.py check
# 스킬 연결, 중복, Hermes 설정 상태를 출력한다
python tools/set_skills.py check
```

## 연결 해제

```bash
# 이 저장소를 가리키는 링크만 삭제한다
python tools/set_agents.py unlink
python tools/set_skills.py unlink
```

## 전역 설정 설치 내용

| **설치 위치**                  | **설치 내용**                                                   |
| ------------------------------ | --------------------------------------------------------------- |
| `~/.bashrc`                    | `claude agent`, `codex agent` 실행 함수, 터미널 프롬프트와 제목 |
| `~/.claude/settings.json`      | 기본 에이전트, 권한, hook, 작업 상태표시줄                      |
| `~/.codex/config.toml`         | 샌드박스와 승인 정책, hook, hooks 기능 활성화, 작업 상태표시줄  |
| `~/.codex/rules/default.rules` | 커맨드 허용 규칙(읽기 커맨드 포함)                              |
| `~/.local/bin/`                | 에이전트용 커맨드(작업 지정, 작업 문서 및 응답 템플릿 생성)     |

- `~/.local/bin/`을 PATH에 포함하고 설치 출력의 커맨드 해석 결과를 확인한다.
- 같은 저장소 폴더에서 다시 실행하면 결과가 같다.
- 설치 원본에 없는 키와 목록 항목은 그대로 두고, 원본과 같은 키는 원본 값으로 덮어쓴다.
  `~/.codex/config.toml`의 `approvals_reviewer` 줄은 삭제한다.
- 다른 폴더에 새로 clone해 설치하면 이전 폴더의 hook 항목이 `~/.claude/settings.json`에 남는다.
