---
title: Nestlab 설정 공통 설치
description: "도구별 연결 전 모든 환경에서 수행하는 nestlab 설정 공통 설치 절차이다."
type: document
created: 2026-10-10
modified: 2026-12-30
---

# 공통 설치

## 준비 사항

- Python 3.11 이상을 설치한다. `python` 커맨드가 없으면 `python3`로 실행한다.
- Windows에서는 PowerShell 또는 Git Bash를 사용한다. macOS에서는 Zsh, Linux에서는 Bash를 사용한다. 전역 Bash 설정은 Bash에서 적용한다.
- 연결할 도구를 설치한 뒤 한 번 실행한다.

## 저장소 받기

```bash
# 저장소 다운로드
git clone https://github.com/PollyGotACracker/nestlab.git nestlab
# 저장소 폴더로 이동
cd nestlab
```

## nestlab 커맨드 등록

저장소 루트에서 사용할 셸에 맞는 커맨드를 한 번 실행한다. 현재 터미널에서 다른 프로젝트로 이동해도 `nestlab`을 사용할 수 있다.

```powershell
# Windows PowerShell
$env:Path = "$PWD\tools;$env:Path"
```

```bash
# Windows Git Bash, macOS Zsh, Linux Bash
source tools/enable_nestlab.sh
```

## 프로젝트별 설치

기본 대상은 현재 폴더다. 다른 프로젝트를 지정할 때만 `--path`에 프로젝트 절대경로를 입력한다. `--path` 뒤에 값이 없으면 절대경로를 묻는다. `--global`과 `--path`는 함께 사용할 수 없다.

```bash
# 스킬 목록
nestlab skill list
# 훅 목록
nestlab hook list

# 현재 프로젝트에 전체 스킬 연결
nestlab skill link --all
# 현재 프로젝트에 전체 훅 설치
nestlab hook install --all

# 현재 프로젝트에 선택한 스킬 추가
nestlab skill link --add wiki nestlab-review
# 현재 프로젝트에 선택한 훅 추가
nestlab hook install --add agent_loader stage_recorder

# Windows 절대경로 지정
nestlab skill link --add wiki --path "C:\Projects\My Project"
# macOS 절대경로 지정
nestlab hook install --add agent_loader --path "/Users/me/Projects/My Project"

# 스킬 연결 상태 확인
nestlab skill check
# 훅 설치본 확인
nestlab hook check
# 공용 스킬 연결 해제
nestlab skill remove
# 프로젝트 훅 제거
nestlab hook remove
```

스킬은 프로젝트의 `.agents/skills`에 연결한다. 훅은 서로 참조하는 공용 코드를 `.local/share/nestlab`에 복사하고 선택한 기능만 프로젝트의 Claude Code와 Codex 설정에 등록한다. `--add`는 기존 설치 항목을 유지한다.

전역에 적용할 때만 `--global`을 추가한다. 전체 전역 설치는 아래 전역 설정 설치 항목을 참고한다.

```bash
# 전역 스킬 추가
nestlab skill link --add wiki --global
# 전역 훅 추가
nestlab hook install --add agent_loader --global
```

## 전역 설정 설치

설치하면 Bash 프롬프트와 터미널 제목, Claude Code와 Codex의 훅과 권한 설정이 변경된다. Codex에서 직접 선택한 상태표시줄은 유지되며 `approvals_reviewer` 설정은 삭제된다.

위키 저장소를 사용하는 경우에만 아래 커맨드의 `<위키 폴더>`를 실제 폴더의 절대경로로 바꿔 실행한다.

```bash
# 위키 경로 지정
nestlab wiki path "<위키 폴더>"
```

```bash
# 전역 설정 설치
nestlab hook install --all --global
# 현재 셸에 적용
source ~/.bashrc
```

공용 훅이 변경되면 터미널에서 설치 커맨드를 다시 실행한다.

### Codex 작업 상태표시줄 선택

1. Codex 입력창에 `/statusline`을 입력한다.
2. `Choose a status line provider`를 선택한다.
3. `nestlab_status`를 선택한다.

## 에이전트 연결

Claude Code와 Codex에 에이전트를 연결한다.

```bash
# 에이전트 연결
nestlab agent link
```

같은 이름의 파일이나 폴더가 있으면 그대로 두고 `충돌`로 표시한다.

## 스킬 연결

Claude Code, Codex, Cursor, OpenClaw에 공용 스킬을 연결한다.

```bash
# 스킬 연결
nestlab skill link --all --global
```

## 도구별 연결

사용할 도구의 안내에 따라 설정을 마친다.

- [Claude Code](claude-code.md)
- [Codex](codex.md)
- [Cursor](cursor.md)
- [OpenClaw](openclaw.md)
- [Hermes](hermes.md)

## 연결 확인

```bash
# 에이전트 연결 확인
nestlab agent check
# 스킬 연결 확인
nestlab skill check --global
```

## 연결 해제

연결을 해제해도 원본 파일은 유지된다.

```bash
# 에이전트 연결 해제
nestlab agent unlink
# 스킬 연결 해제
nestlab skill remove --global
```

## 전역 설정 제거

nestlab이 설치한 훅, 설정, 실행 함수와 커맨드를 제거한다.

```bash
# 전역 설정 제거
nestlab hook remove --global
```

- 설치 값과 같은 설정은 직접 입력한 값이어도 삭제한다.
- 설치 전 설정값은 자동으로 복원되지 않는다.
