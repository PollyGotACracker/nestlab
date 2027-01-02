---
title: Nestlab 설정 공통 설치
description: "사용자 환경에 nestlab 훅, 에이전트와 스킬을 설치한다."
type: document
created: 2026-10-10
modified: 2027-01-01
---

# 공통 설치

다음 설정은 현재 사용자 계정의 모든 프로젝트에 적용된다.

## 준비 사항

Python 3.11 이상과 Git을 설치하고 사용할 AI 도구를 한 번 실행한다.

## 저장소 복제

설치 관리자가 저장소에서 원본을 읽으므로 계속 사용할 위치에서 실행한다.

```bash
# 저장소 복제
git clone https://github.com/PollyGotACracker/nestlab.git nestlab
# 저장소 폴더로 이동
cd nestlab
```

## nestlab 커맨드 등록

현재 터미널에서 사용하는 셸에 맞는 절차 하나를 실행한다. 도움말에 기능 목록이 표시되면 다음 단계로 이동한다.

### Windows PowerShell

```powershell
# 현재 세션의 커맨드 검색 경로에 도구 폴더 추가
$env:Path = "$PWD\tools;$env:Path"
# 등록 확인
nestlab --help
```

### Bash와 Zsh

```bash
# 현재 셸에 nestlab 등록
source tools/enable_nestlab.sh
# 등록 확인
nestlab --help
```

## 전역 설정 설치

### 위키 경로 지정(선택)

로컬 위키를 사용하면 훅이 위키에 접근할 수 있도록 설치 전에 저장소의 절대경로를 등록한다.

```bash
nestlab wiki path "<위키 폴더>"
```

### 훅 설치

Claude Code와 Codex에 [공용 훅](../specs/hook-specs.md#hook-목록)을 등록하고 도구 실행 권한과 셸 프롬프트를 설정한다. 훅과 실행 도구는 복사본을 사용하므로 원본을 갱신한 뒤에는 재설치한다.

기존 설정을 복원하려면 설치 전에 다음 값을 별도로 저장한다.

- Claude Code: 기존 `statusLine`을 nestlab 상태표시줄로 교체한다.
- Codex: 전역 승인 검토자 설정(`approvals_reviewer`)을 삭제한다.

```bash
# 공용 훅 전체 설치
nestlab hook install --all --global
# 설치 경로와 등록된 훅 확인
nestlab hook check --global
```

설치 후 Claude Code와 Codex 하단에서 컨텍스트 사용률과 도구 호출 현황을 확인한다. Codex에 기존 상태표시줄이 표시되면 `/statusline`을 입력하고 `Choose a status line provider`에서 `nestlab_status`를 선택한다.

## 터미널 설정(선택)

VS Code와 Cursor의 [통합 터미널 표시](terminal.md#통합-터미널-표시)를 변경하려면 사용할 편집기를 한 번 실행한 뒤 다음 커맨드를 실행한다. 두 편집기의 사용자 폴더가 모두 있으면 양쪽에 적용한다.

```bash
# 편집기 사용자 설정 변경
nestlab terminal install
# 편집기별 적용 상태 확인
nestlab terminal check
```

`설치 완료`가 표시된 편집기에서 새 통합 터미널을 연다.

## 에이전트 설치

Claude Code와 Codex가 역할별 지침을 읽도록 에이전트 폴더를 실행기별로 복사한다. `충돌`이 표시되면 해당 위치의 기존 파일이나 폴더를 확인한다.

```bash
# 에이전트 폴더 설치
nestlab agent install
# 도구별 설치 상태 확인
nestlab agent check
```

## 스킬 설치

각 도구에서 공용 작업 절차를 사용할 수 있도록 스킬별로 원본 폴더를 복사한다.

```bash
# 전체 스킬 설치
nestlab skill install --all --global
# 도구별 설치 수와 충돌 여부 확인
nestlab skill check --global
```

## 도구별 설치

새 터미널에서 `nestlab --help`를 실행한다. 커맨드를 찾지 못하면 사용자 홈의 `.local/bin`을 `PATH`에 추가한다. 사용할 도구의 안내에 따라 설정을 마친다.

- [Claude Code](claude-code.md)
- [Codex](codex.md)
- [Cursor](cursor.md)
- [OpenClaw](openclaw.md)
- [Hermes](hermes.md)

## 설치본 제거

에이전트와 스킬의 원본은 유지한다. 설치 후 수정한 사본은 충돌로 표시하고 보존한다.

```bash
# 에이전트 폴더 제거
nestlab agent uninstall
# 전체 스킬 제거
nestlab skill uninstall --all --global
```

## 전역 설정 제거

터미널 설정을 별도로 설치했다면 다음 커맨드로 설치 전 값을 복원한다. 설치 후 직접 변경한 항목은 유지한다.

```bash
nestlab terminal uninstall
```

다음 커맨드는 훅 설치본과 전역 설정을 제거한다. 직접 지정한 값도 설치값과 같으면 삭제되며, 설치 전 설정값은 자동으로 복원되지 않는다.

```bash
nestlab hook uninstall --global
```
