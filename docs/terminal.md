---
title: Nestlab 터미널 설정
description: "VS Code와 Cursor의 통합 터미널 표시 설정과 nestlab 전체 화면 터미널 실행 방법을 설명한다."
type: document
created: 2026-12-22
modified: 2027-01-01
---

# 터미널 설정

## 통합 터미널 표시

[터미널 설정](setup.md#터미널-설정선택)을 적용하면 VS Code와 Cursor의 통합 터미널 표시가 다음과 같이 바뀐다.

- 탭: 셸이 보낸 제목을 표시하고 기본 아이콘으로 Bash 아이콘을 사용한다.
- 커서: 입력 위치에 깜박이는 밑줄을 표시한다.
- 실행 상태: 커맨드 왼쪽의 상태 표시를 숨긴다.

## 전체 화면 터미널

nestlab 전용 창에서 Bash, Claude Code, Codex 세션을 탭으로 관리한다. 전용 창은 별도 프로필을 사용하므로 통합 터미널 설정과 독립적으로 실행할 수 있다.

nestlab 상태표시줄은 실행 중인 도구와 이번 요청에 적용한 스킬 및 문서를 표시한다. 오류가 발생한 항목은 빨간색으로 표시한다. `Ctrl+Alt+U`를 누르면 현재 탭의 비활성 도구 목록을 펼치거나 접는다.

사용할 편집기의 `code` 또는 `cursor` 커맨드를 `PATH`에 등록한 뒤 저장소 루트에서 아래 커맨드 중 하나를 실행한다.

전체 화면 디자인 참고: [Retroma](https://github.com/emarpiee/Retroma) (emarpiee, MIT 라이선스)

### Windows

Git Bash가 필요하다. PowerShell에서 실행한다.

```powershell
# VS Code
.\.agents-shared\terminal\open_terminal.cmd
# Cursor
.\.agents-shared\terminal\open_terminal.cmd cursor
```

### macOS와 Linux

Bash를 사용할 수 있는 환경에서 실행한다.

```bash
# VS Code
sh .agents-shared/terminal/open_terminal.sh
# Cursor
sh .agents-shared/terminal/open_terminal.sh cursor
```

### 세션 관리

- 세션 시작: 왼쪽 목록에서 실행할 도구를 선택한다. Claude Code와 Codex는 해당 CLI가 필요하다.
- Bash 탭 추가: 상단의 `＋`를 선택한다.
- 세션 종료: 활성 탭에서 `×`를 선택한 뒤 `종료`를 선택한다.
