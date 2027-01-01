---
title: Nestlab 터미널 테마 설치
description: "VS Code와 Cursor에 nestlab 테마를 적용하는 절차이다."
type: document
created: 2026-12-22
modified: 2026-12-30
---

# 터미널 테마 설치

nestlab 저장소를 VS Code 또는 Cursor로 열면 터미널에 nestlab 프롬프트와 색상이 적용된다.

## 준비 사항

- Bash (macOS: 기본 bash, Windows: Git Bash)
- Node.js
- Python 3.11 이상

## 저장소 터미널

1. [전역 설정 설치](setup.md#전역-설정-설치)를 진행한다.
2. 저장소를 VS Code 또는 Cursor로 연다.
3. 하단 터미널을 새로 연다.

- 적용되는 항목은 [터미널 표시 항목](#터미널-표시-항목)을 참고한다.
- macOS에서 `claude`, `codex`를 찾지 못하면 `~/.zprofile`의 PATH 설정을 `~/.bash_profile`에도 추가한다.

## 터미널 테마 선택

1. 명령 팔레트(macOS `Cmd+Shift+P`, Windows `Ctrl+Shift+P`)에서 `Tasks: Run Task`를 실행한다.
2. `Nestlab: 터미널 테마 선택`을 선택한다.
3. 아래 테마 종류 중 하나를 선택한다.

| **테마 종류** | **터미널 색상**                             |
| :-----------: | :------------------------------------------ |
|     다크      | 다크 팔레트                                 |
|    라이트     | 라이트 팔레트                               |
|     자동      | 편집기 테마 이름에 `Light`가 있으면 라이트  |

```text
# Claude Code 배경 맞추기: 라이트
/config theme=light-ansi
# Claude Code 배경 맞추기: 다크
/config theme=dark-ansi
```

## 전체 창 터미널 (Windows)

`open_terminal.cmd`는 Windows에서만 실행된다. `code` 또는 `cursor` 커맨드가 PATH에 있어야 한다.

```bash
# VS Code 전체 창 터미널 실행
.agents-shared/terminal/open_terminal.cmd
# Cursor 전체 창 터미널 실행
.agents-shared/terminal/open_terminal.cmd cursor
```

화면 디자인 참고: [Retroma](https://github.com/emarpiee/Retroma) (emarpiee, MIT 라이선스)

## 다른 프로젝트 적용

저장소의 터미널 설정을 VS Code와 Cursor 사용자 설정에 병합한다. [전역 설정 설치](setup.md#전역-설정-설치)를 완료한 뒤 nestlab 저장소 폴더에서 실행한다.

```bash
# 터미널 설정 병합
nestlab terminal install
# 설치 상태 확인
nestlab terminal check
```

터미널 설정을 제거할 때만 다음 커맨드를 실행한다. 설치 후 직접 수정한 값은 유지한다.

```bash
nestlab terminal remove
```

| **운영체제** | **설치 위치**                                             |
| :----------: | :-------------------------------------------------------- |
|    macOS     | `~/Library/Application Support/Code/User/settings.json`   |
|    macOS     | `~/Library/Application Support/Cursor/User/settings.json` |
|   Windows    | `%APPDATA%\Code\User\settings.json`                       |
|   Windows    | `%APPDATA%\Cursor\User\settings.json`                     |

- 터미널 설정과 터미널 색상은 저장소 값으로 바뀌고, 사용자 설정의 다른 항목은 유지된다.
- 편집기 사용자 폴더가 없으면 해당 편집기를 건너뛴다.
- 사용자 설정 파일에 주석이 있으면 삭제한 뒤 실행한다.

## 터미널 표시 항목

| **항목**  | **적용 내용**                                         |
| :-------- | :---------------------------------------------------- |
| 프롬프트  | 현재 폴더 경로, git 브랜치, 실패한 커맨드의 종료 코드 |
| 색상      | 터미널 배경, 글자, 커서, 선택 영역과 ANSI 색상        |
| 탭 아이콘 | 정육면체 모양의 Bash 아이콘                           |
| 커서 모양 | 깜박이는 밑줄                                         |
| 상태 원   | 커맨드 왼쪽의 실행 상태 원 숨김                       |

프롬프트는 정보 줄과 입력 줄(`›`) 두 줄로 표시된다.

```text
<저장소 폴더>\hooks master exit:1
›
```

- Git 저장소에서는 경로 뒤에 공백 한 칸을 두고 브랜치명을 표시한다. HEAD가 분리된 상태에서는 짧은 커밋 해시를 표시한다.
- `exit:<코드>`는 직전 커맨드가 실패했을 때 그 종료 코드를 표시한다.

터미널 탭 제목은 대기 중에는 `bash`, `claude` 또는 `codex` 실행 중에는 CLI 이름을 표시한다. `claude agent <이름>`, `codex agent <이름>`처럼 에이전트를 지정해 실행하면 `claude-<이름>`, `codex-<이름>`으로 표시한다.
