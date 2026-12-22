---
title: Nestlab 터미널 테마 설치
description: "VS Code와 Cursor에 nestlab 테마를 적용하는 절차이다."
type: document
created: 2026-12-22
modified: 2026-12-22
---

# 터미널 테마 설치

nestlab 저장소를 VS Code 또는 Cursor로 열면 터미널에 nestlab 프롬프트와 색상이 적용된다(Windows, MacOS).
다른 프로젝트에는 [다른 프로젝트 적용](#다른-프로젝트-적용) 절차로 같은 항목을 적용한다.

## 준비 사항

- Bash
  Windows는 Git for Windows의 Git Bash, macOS는 기본 설치된 bash로 하단 터미널을 실행한다.
  macOS에서 `claude`, `codex` 실행 경로를 `~/.zprofile`에만 추가했다면 `~/.bash_profile`에도 추가한다.
- Node.js
  [터미널 테마 선택](#터미널-테마-선택) 작업이 사용한다.
- Python 3.11 이상
  [다른 프로젝트 적용](#다른-프로젝트-적용) 커맨드가 사용한다.

## 저장소 터미널

[전역 설정 설치](setup.md#전역-설정-설치)를 마친 뒤 저장소를 열고 하단 터미널에서 Git Bash(macOS는 bash)를 열면 아래 항목이 적용된다.

| **항목**  | **적용 내용**                                         |
| :-------- | :---------------------------------------------------- |
| 프롬프트  | 현재 폴더 경로, git 브랜치, 실패한 커맨드의 종료 코드 |
| 색상      | 터미널 배경, 글자, 커서, 선택 영역과 ANSI 색상        |
| 탭 아이콘 | 정육면체 모양의 Bash 아이콘(`terminal-bash`)          |
| 커서 모양 | 깜박이는 밑줄                                         |
| 상태 원   | 커맨드 왼쪽의 실행 상태 원 숨김                       |

터미널 탭 목록과 사이드바의 위치는 바꾸지 않는다.

프롬프트는 정보 줄과 입력 줄(`›`) 두 줄로 표시된다.

```text
<저장소 폴더>\hooks git:master exit:1
›
```

- 경로는 Windows에서 탐색기와 같은 `C:\...` 형식, macOS에서 `/Users/...` 형식으로 표시한다.
- `git:<브랜치>`는 git 저장소 안에서만 표시한다.
- `exit:<코드>`는 직전 커맨드가 실패했을 때 그 종료 코드를 표시한다. 성공하면 표시하지 않는다.

터미널 탭 제목은 대기 중에는 `bash`, `claude` 또는 `codex` 실행 중에는 CLI 이름을 표시한다.
`claude agent <이름>`, `codex agent <이름>`처럼 에이전트를 지정해 실행하면 `claude-<이름>`, `codex-<이름>`으로 표시한다.

프롬프트와 탭 제목은 새로 연 터미널부터 적용된다. 저장소를 열기 전부터 열려 있던 터미널은 닫고 새로 연다.

## 터미널 테마 선택

하단 터미널과 전체 창 터미널 색상은 다크와 라이트 두 가지 팔레트가 있다.

1. 명령 팔레트(Windows `Ctrl+Shift+P`, macOS `Cmd+Shift+P`)에서 `Tasks: Run Task`를 실행한다.
2. `Nestlab: 터미널 테마 선택`을 고른다.
3. 아래 테마 종류 중 하나를 고른다.

| **테마 종류** | **적용 팔레트**                    |
| :-----------: | :--------------------------------- |
|     다크      | 모든 편집기 테마에서 다크 팔레트   |
|    라이트     | 모든 편집기 테마에서 라이트 팔레트 |
|     자동      | 팔레트 자동 선택                   |

고른 테마 종류는 저장소의 `.vscode/settings.json`에 저장된다.

하단 터미널과 전체 창 터미널에서 실행한 Claude Code는 입력한 메시지와 diff의 배경을 Claude Code 자체 테마 색으로 그린다.
Claude Code 테마의 밝기가 터미널 팔레트와 다르면 메시지와 diff 배경이 터미널 배경과 반대 밝기로 표시된다.
e.g. 라이트 팔레트에서 Claude Code가 다크 테마이면 메시지 줄이 검은 막대로 표시된다.
Claude Code 입력창에서 아래 커맨드를 실행하면 터미널 팔레트 색만 사용한다.

```text
# 라이트 팔레트를 사용할 때
/config theme=light-ansi
# 다크 팔레트를 사용할 때
/config theme=dark-ansi
```

cf. [Claude Code settings](https://code.claude.com/docs/en/settings-reference)

## 전체 창 터미널

전체 창 터미널은 세션 목록과 탭이 있는 전용 창에서 Git Bash, Claude Code, Codex 세션을 연다.
Windows에서만 사용할 수 있고, `code` 또는 `cursor` 커맨드가 PATH에 있어야 한다.

```bash
# VS Code 새 창으로 전체 창 터미널을 연다
shared/terminal/open_terminal.cmd
# Cursor 새 창으로 연다
shared/terminal/open_terminal.cmd cursor
```

- 화면 틀과 터미널 색상은 [터미널 테마 선택](#터미널-테마-선택)에서 고른 테마 종류를 따른다.
- 창이 열려 있는 동안 테마 종류를 바꾸면 약 1초 뒤 열려 있는 모든 탭에 반영된다.
- 자동은 전체 창의 편집기 테마 이름에 `Light`가 포함되면 라이트 팔레트를 적용한다.

화면 디자인은 [Retroma](https://github.com/emarpiee/Retroma)의 레트로 입체 버튼 스타일을 참고했다.
Retroma는 emarpiee가 MIT 라이선스로 공개한 Obsidian 테마이다.

## 다른 프로젝트 적용

[전역 설정 설치](setup.md#전역-설정-설치)를 마친 뒤 nestlab 저장소 폴더에서 실행한다.
전역 설정 설치는 프롬프트와 탭 제목을 설치하므로, 저장소를 갱신한 뒤에도 다시 실행한다.

```bash
# 저장소의 터미널 설정을 VS Code와 Cursor 사용자 설정에 병합한다
# macOS에서 python 커맨드가 없으면 python3로 실행한다
python tools/set_terminal.py install
```

| **운영체제** | **설치 위치**                                             |
| :----------: | :-------------------------------------------------------- |
|   Windows    | `%APPDATA%\Code\User\settings.json`                       |
|   Windows    | `%APPDATA%\Cursor\User\settings.json`                     |
|    macOS     | `~/Library/Application Support/Code/User/settings.json`   |
|    macOS     | `~/Library/Application Support/Cursor/User/settings.json` |

- 사용자 설정의 다른 키와 기존 색상 항목은 그대로 둔다.
- 편집기 사용자 폴더가 없으면 해당 편집기를 건너뛴다.
- 사용자 설정 파일에 주석이 있으면 파일을 바꾸지 않고 종료한다. 주석을 지운 뒤 다시 실행한다.
- 다시 설치하면 이전에 설치한 라이트 팔레트를 지우고 현재 테마 종류로 바꾼다.
