---
title: 설정 명세
description: "훅 설치 관리자가 적용하는 Bash, Claude Code와 Codex 설정의 동작을 정의한다."
type: spec
created: 2026-12-31
modified: 2026-12-31
---

# 설정 명세

## 설정 적용 범위

**설정값**은 설정 원본과 Bash 실행 함수가 지정하는 값이다. **지정 근거**는 해당 값이 필요한 작업 조건이다. **구현 결과**는 설치 관리자가 기록하는 내용이나 실행 함수가 전달하는 인자다.

| **설치 방식** | **구현 결과** |
| :--- | :--- |
| 전역 전체 설치 | Bash 관리 블록과 사용 중인 Claude Code 및 Codex 설정을 갱신한다. |
| 프로젝트 설치 | 해당 프로젝트의 설정에 선택한 훅을 등록한다. |
| 전역 선택 설치 | 기존 전역 설정을 유지하면서 선택한 훅을 추가한다. |

설치와 제거 방법은 [훅 설치 관리자](tool-specs.md#훅-설치-관리자hook-manager), 훅별 실행 조건은 [Hook 명세](hook-specs.md)를 참조한다.

### 설치 경로

| **자리표시자** | **설정값** | **지정 근거** |
| :--- | :--- | :--- |
| `<NESTLAB>` | 훅 설치 폴더 | 저장소를 수정하는 동안에도 검사를 통과한 복사본을 실행한다. |
| `<PYTHON>` | 설치에 사용한 Python 실행 파일 | 셸의 검색 경로에 따라 다른 인터프리터가 선택되는 문제를 피한다. |
| `<TEMP>` | 운영체제의 임시 폴더 | Python `tempfile`이 생성하는 파일에 접근해야 한다. |

**구현 결과**: 설치 관리자는 설정을 병합하기 전에 자리표시자를 실제 경로로 변환한다. Claude Code와 Codex에서 같은 훅의 표시명은 `Nestlab 한국어 명칭(영어 명칭)`으로 통일한다.

## Bash 실행 환경

### 설정값과 지정 근거

| **옵션 또는 환경 변수** | **설정값** | **지정 근거** |
| :--- | :--- | :--- |
| Claude Code `--agent` | `NAME` | Bash에서 선택한 에이전트로 세션을 시작한다. |
| Codex `NESTLAB_AGENT` | `NAME` | 에이전트 지침 로더와 상태표시줄이 동일한 역할 이름을 참조한다. |
| Codex `--no-daemon` | 기본 전달 | 매번 별도 프로세스에서 현재 셸의 에이전트 설정을 읽도록 한다. |
| `CLAUDE_CODE_DISABLE_TERMINAL_TITLE` | `1` | Claude Code가 Bash에서 지정한 탭 제목을 변경하지 않도록 한다. |
| Codex `tui.terminal_title` | `[]` | Codex의 자체 제목 갱신을 해제해 선택한 에이전트 이름을 유지한다. |

### 구현 결과

- `claude agent NAME`은 `claude --agent NAME`으로 실행한다. 에이전트 지정이 없으면 원래 인자를 전달한다.
- `codex agent NAME`은 해당 프로세스에만 `NESTLAB_AGENT`를 지정하고 나머지 인자를 전달한다. 이미 `--no-daemon`이 있으면 추가하지 않는다.
- 실행 중 탭 제목은 `claude` 또는 `codex`이며 이름을 지정하면 하이픈 뒤에 이름을 표시한다. 종료 시 제목을 `bash`로 복원하고 CLI 종료 코드를 반환한다.
- 대화형 셸은 현재 경로, Git 브랜치 또는 커밋과 직전 커맨드의 실패 코드를 표시한다.

## Claude Code 실행 환경

### 설정값과 지정 근거

| **설정 항목** | **설정값** | **지정 근거** |
| :--- | :--- | :--- |
| `agent` | `"buddy"` | 역할을 지정하지 않은 세션에 기본 비서를 배정한다. |
| `language` | `"korean"` | 전역 지침의 응답 언어와 일치시킨다. |
| `attribution.commit`, `attribution.pr` | `""` | 커밋과 PR에 자동 작성자 서명을 추가하지 않는다. |
| `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` | `"2"` | 하위 에이전트의 추가 위임을 한 단계까지 허용한다. |
| `CLAUDE_BASH_MAINTAIN_PROJECT_WORKING_DIR` | `"1"` | 셸에서 위치를 변경한 뒤에도 프로젝트 기준 경로를 유지한다. |
| `worktree.baseRef` | `"head"` | 격리 작업의 기준을 현재 checkout의 커밋과 일치시킨다. |
| `sandbox.enabled` | `true` | 셸 실행에 샌드박스 제한을 적용한다. |
| `permissions.defaultMode` | `"bypassPermissions"` | 일반 호출의 반복 승인을 줄이고 별도 승인 대상은 훅에서 판정한다. |
| `permissions.blockReadsOutsideWorkingDirectories`, `permissions.blockWritesOutsideWorkingDirectories` | `true` | 작업 폴더 외부의 읽기와 쓰기를 제한한다. |

### 구현 결과

- 전역 전체 설치 시 이전 설치 항목을 정리하고 사용자 설정에 새 항목을 병합한다. 네이티브 Windows에서는 `sandbox.enabled = true`를 추가하지 않고 이전 설치의 동일한 설정을 제거한다.
- 추가 작업 경로에는 Claude Code와 Codex 설정 폴더, 임시 폴더를 등록한다. 유효한 위키 경로를 지정한 경우에만 해당 폴더도 등록한다.
- 도구 사용 보호는 `permissions.deny`의 `Read(...)` 패턴으로 보안 문서를 식별한다. 보안 문서 접근, 허용 범위 밖의 접근과 사용자 설정 폴더 쓰기를 제한한다.

## Codex 실행 환경

### 권한과 샌드박스

| **설정 항목** | **설정값** | **지정 근거** |
| :--- | :--- | :--- |
| `sandbox_mode` | `"workspace-write"` | 프로젝트 파일은 수정하되 작업 범위 밖의 쓰기와 기본 네트워크 접근을 제한한다. |
| `sandbox_workspace_write.writable_roots` | `["<TEMP>"]` | 저장소 밖의 임시 폴더에서도 테스트 파일을 생성하고 정리할 수 있어야 한다. |
| `approval_policy` | `"on-request"` | 기본 권한으로 실행할 수 없는 커맨드에 대해 승인을 요청할 수 있도록 한다. |
| `approvals_reviewer` | 최상위 항목 제거 | 기존 `auto_review`에 의한 자동 심사를 해제한다. |
| `features.prefer_mxc` | `true` | 지원 환경에서 MXC를 우선 사용한다. |
| `windows.sandbox` | `"elevated"` | MXC를 사용할 수 없는 Windows 환경에도 샌드박스 실행 방식을 지정한다. |

**구현 결과**

- 전역 전체 설치: 최상위 설정과 `windows.sandbox`를 원본 값으로 갱신하고 쓰기 허용 목록에 임시 폴더가 없으면 추가한다.
- 프로젝트 설치와 전역 선택 설치: 기존 권한 설정을 유지한다.
- 전역 설치 제거: 쓰기 허용 목록에서 설치 관리자가 추가한 경로만 삭제한다.

### 응답과 도구

| **설정 항목** | **설정값** | **지정 근거** |
| :--- | :--- | :--- |
| `personality` | `"none"` | Codex 기본 성격 지시와 에이전트별 페르소나의 중복을 피한다. |
| `model_verbosity` | `"high"` | 응답에 작업 근거와 검증 결과를 상세히 설명하도록 한다. |
| `developer_instructions` | 항상 한국어로 응답한다. 고유 용어와 코드는 원문을 유지한다. | 저장소 지침을 읽기 전부터 응답 언어와 표기 기준을 적용한다. |
| `features.hooks` | `true` | 등록한 이벤트에서 훅을 실행한다. |
| `features.default_mode_request_user_input` | `true` | 기본 모드에서도 사용자에게 선택지를 제시할 수 있도록 한다. |
| `tui.status_line_provider` | 서버 `nestlab_status`, 도구 `statusline` | 하단에 컨텍스트 사용률과 도구 호출 현황을 표시한다. |

**구현 결과**: 전역 전체 설치 시 `features`의 기존 값은 유지하고 누락된 키만 추가한다. 예를 들어 사용자가 `hooks = false`를 지정했다면 설치 후에도 그 값이 유지된다. 기존 `status_line_provider`가 있으면 사용자가 선택한 상태표시줄을 유지한다.

### 커맨드 권한

| **판정값** | **적용 대상** | **지정 근거** |
| :--- | :--- | :--- |
| `allow` | 조회 커맨드와 `git restore` 등 | 전역 지침에서 개별 승인 대상에서 제외한 호출의 반복 승인을 줄인다. |
| `prompt` | 지정한 Git 이력 변경, 변경 폐기, 푸시와 PR 조작 | 작업 손실이나 원격 저장소 변경 전에 사용자 의사를 확인한다. |
| `forbidden` | 현재 설정 원본에 지정한 항목 없음 | 실행 자체를 금지할 때 사용하는 판정값이다. |

**구현 결과**: 전역 전체 설치 시 Codex 규칙 파일의 nestlab 관리 블록만 교체한다. 여러 규칙이 일치하면 `forbidden`, `prompt`, `allow` 순으로 우선한다. 일치하는 규칙이 없으면 권한 프로필을 따른다.
