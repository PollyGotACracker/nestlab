---
title: Nestlab Discord Bot 설치
description: "Discord Bot의 준비 항목, 설정 파일 작성, 실행 방법을 설명한다."
type: document
created: 2026-10-03
modified: 2026-12-30
---

# Discord Bot 설치

## 준비 사항

- Claude 유료 구독 계정
- ChatGPT 유료 구독 계정 (선택, Codex를 사용할 때)

## 프로그램 설치

1. [Git](https://git-scm.com/downloads)과 [Python 3.14](https://www.python.org/downloads/)를 설치한다.
2. 터미널을 열고 Claude Code를 설치한다. Windows는 Git과 함께 설치되는 Git Bash를 터미널로 사용한다.

```bash
# macOS, Linux
curl -fsSL https://claude.ai/install.sh | bash
# Windows
winget install -e --id Anthropic.ClaudeCode
```

3. Codex를 사용할 때만 Codex를 설치한다.

```bash
# macOS, Linux
curl -fsSL https://chatgpt.com/codex/install.sh | sh
# Windows
winget install -e --id OpenAI.Codex
```

4. 터미널을 새로 열어 로그인한다. 브라우저가 열리면 승인한다.

```bash
claude auth login
# Codex를 사용할 때만 실행
codex login
```

## 저장소 다운로드

이후 커맨드는 모두 같은 터미널에서 실행한다.

```bash
cd ~
git clone https://github.com/PollyGotACracker/nestlab.git
cd nestlab
python3 -m venv .venv || python -m venv .venv
source .venv/*/activate
python -m pip install "aiohttp==3.14.3" "claude-agent-sdk==0.2.159" "discord.py==2.7.1"
```

## Discord 서버와 채널

1. Discord 왼쪽 서버 목록의 `+`를 눌러 서버를 생성한다.
2. 채널 목록의 `+`를 눌러 필요한 채널을 생성한다. 요청 채널과 채팅 채널 중 하나는 필수이다.

| 채널           | 용도                       | 유형   |
| -------------- | -------------------------- | ------ |
| 요청 채널      | 사용자 메시지에만 응답     | 텍스트 |
| 채팅 채널      | 응답 및 자율 채팅          | 텍스트 |
| 지식 저장소    | 지식 저장소 작업           | 포럼   |

기존 서버와 채널을 사용할 수 있다.

## Discord Bot 생성

[캐릭터별 역할](discord-spec.md#에이전트)을 확인하고 사용할 캐릭터마다 Bot을 하나씩 생성한다. 최소 한 개가 필요하다.

1. [Discord Developer Portal](https://discord.com/developers/applications)에서 `신규 애플리케이션`을 누르고 캐릭터 이름을 입력한다.
2. 왼쪽 메뉴의 `봇`에서 프로필 이미지를 설정한다.
3. 같은 화면에서 `Message Content Intent`를 활성화하고 저장한다.
4. 같은 화면에서 토큰을 발급하여 보관한다. 토큰은 외부에 공개하지 않는다.

## 설정 파일 생성

저장소 루트에서 설정 도구를 실행한다.

```bash
nestlab discord config
```

질문에 값을 입력한 뒤, 표시되는 링크를 열어 봇을 서버에 추가한다.

## 실행

설정을 마친 뒤 같은 터미널에서 Bot을 실행한다.

```bash
python discord/bot/bot.py
```

`connected`가 표시되면 생성한 채널에 메시지를 보낸다. `Ctrl+C`를 누르거나 컴퓨터를 종료하면 봇이 종료된다.

재실행 시 다음 커맨드를 사용한다. VM에 봇이 있으면 [로컬 실행](discord-gcp-operations.md#로컬-실행)을 따른다.

```bash
cd ~/nestlab
source .venv/*/activate
python discord/bot/bot.py
```

## 설정 변경

`nestlab discord config`를 다시 실행한다. 기존 값을 유지하려면 `Enter`를 누른다. 봇을 재시작하면 적용된다.

그 밖의 값은 `discord/config.json`에서 수정한다.

- [모델과 AI 서비스](#모델과-effort)
- [GitHub 저장소 읽기](#저장소-읽기-연결)
- [채널 추가와 자율 채팅](#에이전트-채널)
- [지식 저장소](#지식-저장소-연결)
- [전체 설정 항목](#전체-설정-항목)

## 문제 해결

### 지식 원본 로딩

- 원본 누락 오류가 발생하면 반환된 commit SHA와 파일 경로를 기준으로 원격 파일의 존재를 확인한다.
- [원본 연결](#원본-연결)에 필요한 `AGENTS.md`와 `schema/` 파일이 대상 브랜치에 있는지 확인한다.
- 검색 결과의 누락 및 잘림 표시가 있으면 다음 페이지나 개별 파일 조회로 필요한 범위를 확인한다.

### Bot이 오프라인으로 표시됨

다음 항목을 확인한다.

- Bot token이 올바른가
- Bot이 대상 서버에 추가되었는가
- Bot 실행 중 인증 오류가 발생했는가
- Discord 연결 오류가 출력되었는가
- `python discord/bot/bot.py` 프로세스가 실행 중인가

Bot 하나라도 접속에 실패하면 모든 Bot이 함께 종료된다.

### `DisallowedIntents` 오류가 발생함

다음 항목을 확인한다.

- 해당 Bot의 `Message Content Intent`를 활성화했는가
- 설정 변경 후 Bot 프로세스를 재시작했는가

### 에이전트 채널 무응답

다음 항목을 확인한다.

- 채널 ID가 `request_channels`나 `chat_channels`에 등록되었는가
- 스레드나 포럼 게시글이라면 부모 채널이 등록되었는가
- Guild ID와 사용자 ID가 허용 목록에 있는가
- Bot이 해당 채널을 볼 수 있는가
- Bot이 해당 채널에 메시지를 보낼 수 있는가
- 모든 Bot 연결이 완료되었는가

다른 Bot과 웹훅이 보낸 메시지에는 응답하지 않는다.

### `chat.failure_notice` 안내가 표시됨

채팅 처리 중 오류가 발생한 상태이다. 원인 확인 커맨드는 [채팅 오류 원인](discord-debug.md#채팅-오류-원인)을 따른다.

### Codex 에이전트만 응답하지 못함

터미널 로그에서 `codex 실행 실패` 뒤의 문장을 확인한다.

- `usage limit`: Codex 사용량 한도를 초과했다. 로그에 표시된 시각까지 기다리거나, `model`에서 `codex/` 모델을 `claude/` 모델로 바꾸고 재시작한다.
- 로그인 오류: `codex login`으로 다시 로그인한다.

### 저장소를 읽지 못함

- `repository list failed`: `owner`와 `token`이 올바른지, 토큰이 만료되었는지 확인한다.
- `repository sync failed`: 토큰의 Repository access에 그 저장소가 포함되었는지 확인한다.
- 로그에 오류가 없으면 대화에 기재한 저장소 이름이 GitHub의 이름과 같은지 확인한다.

### 대화가 도중에 종료됨

턴별 다음 화자와 종료 원인은 [다음 화자 확인](discord-debug.md#다음-화자-확인)을 따른다.

### 투표, 스레드, 고정이 실패함

- [봇 권한](#봇-권한)의 권한을 부여했는가
- 투표라면 discord.py가 2.4 이상인가
- 스레드 안에서는 스레드를 생성할 수 없다

### 설정 파일을 읽지 못함

다음 항목을 확인한다.

- `discord/config.json`이 존재하는가
- 마지막 항목 뒤에 불필요한 쉼표가 있는가
- 마지막 `}` 뒤에 남은 내용이 있는가
- 키를 큰따옴표로 감쌌는가
- ID와 token을 요구된 문자열 형식으로 입력했는가

JSON 문법 확인 커맨드는 [설정 JSON 문법](discord-debug.md#설정-json-문법)을 따른다.

### 일부 Bot만 실행됨

다음 항목을 확인한다.

- 설정한 Bot token을 모두 입력했는가
- 같은 token을 여러 에이전트에 중복 입력하지 않았는가
- 오류가 발생한 Bot의 Application 설정이 올바른가
- 오류가 발생한 Bot도 서버에 추가했는가

## 모델과 effort

아래에서 먼저 지정된 값을 적용한다. 스레드와 게시글은 부모 채널의 값을 따른다.

1. `agents` 항목의 `model`, `effort`
2. `request_channels` 항목의 `model`, `effort`
3. `chat.model`, `chat.effort`

`archive_forum_id` 포럼의 기본 모델은 `claude/claude-opus-5-5`다.

```json
"request_channels": [
  "<REPLY_ONLY_CHANNEL_ID>",
  { "id": "<EXAMPLE_REPLY_ONLY_CHANNEL_ID>", "model": "<MODEL>", "effort": "<EFFORT>" }
]
```

### AI 서비스 선택

모든 캐릭터에 Claude 또는 Codex를 지정할 수 있다. `model`에 `claude/claude-sonnet-5-5` 또는 `codex/gpt-6.3-astra`처럼 `서비스/모델` 형식으로 입력하고 Bot을 재시작한다.

## 저장소 읽기 연결

```json
"repositories": {
  "owner": "<GITHUB_OWNER>",
  "token": "<GITHUB_PAT_WITH_CONTENTS_READ>"
}
```

- 공개 저장소만 읽을 때는 `token`을 제외한다.
- 비공개 저장소는 fine-grained PAT를 `All repositories`, `Contents: Read-only`로 발급한다. 저장소 내용이 채널에 표시된다.
- GitHub에 푸시한 내용만 읽는다.

질문에 저장소 이름을 포함한다. 기본 브랜치가 아니면 브랜치 이름도 포함한다.

```text
니코, nestlab에서 알림은 어디에 저장해?
리키, nestlab feat/12 브랜치에서 방금 답이 맞는지 확인해줘.
```

## 지식 저장소 연결

`archive_repository`와 `archive_forum_id`를 설정하면 페퍼(`documenter`)가 전용 포럼에서 GitHub 저장소 작업을 처리한다.

```json
{
  "request_channels": ["<ARCHIVE_FORUM_ID>"],
  "archive_forum_id": "<ARCHIVE_FORUM_ID>",
  "archive_repository": {
    "owner": "<GITHUB_OWNER>",
    "repo": "<GITHUB_REPO_NAME>",
    "token": "<GITHUB_PAT_WITH_CONTENTS_ISSUES_PULL_REQUESTS_WRITE>"
  }
}
```

Bot이 접근할 수 있는 포럼의 ID를 `archive_forum_id`와 `request_channels`에 모두 등록한다. `chat_channels`에는 등록할 수 없다. 전용 포럼을 사용하려면 `archive_repository`와 `documenter`가 모두 필요하다.

### 토큰 권한

지식 저장소 하나에만 접근하는 fine-grained PAT를 권장한다.

| 권한          | 수준           | 사용하는 기능                                 |
| ------------- | -------------- | --------------------------------------------- |
| Contents      | Read and write | 파일 조회, 브랜치 조회와 생성, 변경 세트 커밋 |
| Issues        | Read and write | Issue 생성                                    |
| Pull requests | Read and write | 열린 PR 조회, PR 생성                         |

- 발급 위치는 GitHub Settings → Developer settings → Personal access tokens → Fine-grained tokens이다.
- Repository access는 Only select repositories로 지식 저장소 하나만 선택한다.
- `.github/workflows/` 안의 파일은 Workflows 권한이 추가로 필요하다. 이 권한은 주지 않으므로 워크플로 파일은 기록할 수 없다.
- classic PAT를 사용하면 `repo` 범위가 필요하다. 이 범위는 계정의 모든 저장소에 적용되므로 fine-grained PAT를 권장한다.

### 원본 연결

“이 자료를 위키에 정리해줘”, “위키에서 찾아줘”, “위키 점검해줘”처럼 요청할 수 있다. `archive_repository`에 지정한 원격 저장소의 대상 브랜치에 `AGENTS.md`와 해당 `schema/` 파일이 있어야 한다. 로컬이나 VM에서만 수정한 내용은 반영되지 않는다.

### 변경 승인

일반 채널에서 지식 저장소 작업을 요청하면 페퍼가 전용 포럼에 게시글을 생성하고 최초 요청과 첨부를 복사한다. 조회와 점검은 이 게시글에서 진행한다. 저장소를 변경할 때는 요청자만 같은 게시글에서 단계마다 `승인` 또는 `취소`를 입력할 수 있다. 취소는 현재 대기 중인 작업에만 적용된다.

1. Issue 제목, 본문, 라벨을 확인하고 승인하면 Issue와 `<타입>/<이슈번호>` 작업 브랜치를 생성한다.
2. 생성, 수정, 삭제할 파일 전체와 실제 내용, 커밋 메시지를 확인하고 승인하면 변경 사항을 커밋 하나로 적용한다.
3. PR이 필요하면 제목과 본문을 확인하고 별도로 승인한다.
4. PR 병합과 브랜치 삭제는 사용자가 GitHub에서 처리한다.

- 오류로 GitHub의 처리 결과가 불분명하면 자동으로 재시도하지 않는다.
- 저장소 Settings → General → Pull Requests에서 Automatically delete head branches를 활성화하면 병합한 작업 브랜치가 자동으로 삭제된다.

## 에이전트 채널

에이전트 채널로 사용할 Discord 채널 ID를 두 목록 중 하나에 등록한다.

- `request_channels`: Bot이 사용자 메시지에만 응답한다.
- `chat_channels`: 사용자 메시지에 응답하고 하루 `per_day`회 [자율 채팅](discord-spec.md#자율-채팅)을 시작한다.
- 같은 채널을 두 목록에 함께 등록하면 Bot이 시작하지 않는다.
- `request_channels`의 항목은 채널 ID이거나 `id`, `model`, `effort`를 가진 객체다.
  - `model`과 `effort`는 선택이다.
  - 지정하면 해당 채널에서 `chat.model`, `chat.effort` 대신 사용한다.
- `chat_channels`의 항목은 채널 ID이거나 `id`, `per_day`, `topic`을 가진 객체다.
  - `id`: 채널 ID, 필수.
  - `per_day`: 하루 자율 채팅 횟수. 0 이상의 정수이며 생략하거나 0을 지정하면 자율 채팅을 하지 않는다.
  - `topic`: 자율 채팅 주제. 선택 항목이며 지정할 때는 빈 문자열을 사용할 수 없다.
  - 같은 ID를 여러 번 등록하면 기재된 값을 합친다.

```json
{
  "request_channels": ["<REPLY_ONLY_CHANNEL_ID>"],
  "chat_channels": [
    "<CHAT_CHANNEL_ID>",
    { "id": "<AUTONOMOUS_CHAT_CHANNEL_ID>", "per_day": 2 },
    {
      "id": "<TOPIC_CHAT_CHANNEL_ID>",
      "per_day": 2,
      "topic": "<CHAT_TOPIC>"
    }
  ]
}
```

텍스트 채널과 포럼을 등록할 수 있다. 스레드와 포럼 게시글은 부모 채널의 설정을 따르므로 따로 등록하지 않는다.

- [첫 화자 선택과 대화 종료](discord-spec.md#대화-흐름)
- [답장, 첨부, 링크 처리](discord-spec.md#입력-처리)
- [대화 기록 보관과 요약](discord-spec.md#대화-기록과-세션)
- [사용량과 비용 확인](discord-debug.md#사용량과-요약)

### 기억 전체 삭제

- 허용 사용자가 에이전트 채널에 `기억 전체 삭제`를 입력하면 Bot 하나가 확인 메시지를 보낸다.
- 같은 사용자가 5분 안에 `확인`을 입력하면 그 채널의 대화 기록, 요약문, `chat_state` 파일, 이미지 설명을 삭제한다.
- `취소`를 입력하거나 5분이 지나면 취소된다. 다른 사용자의 `확인`은 무시한다.
- 커맨드와 확인 메시지는 대화 기록에 저장하지 않는다.
- 서버 장기기억과 캐릭터 기억은 삭제하지 않는다.

### 장기기억

- 장기기억은 서버 단위다. 같은 서버의 모든 채널과 모든 캐릭터가 같은 기억을 사용한다.
- 기억은 `discord/bot/memory.sqlite3`에 저장되어 재시작 후에도 유지된다.
- 저장 대상은 다음과 같다.
  - 지식 저장소 포럼에서 허용된 사용자와 캐릭터가 작성한 메시지. 첨부는 파일명만 저장한다.
  - 사용자가 기억해 달라고 요청한 내용
  - 캐릭터별 기억과 사용자가 해당 캐릭터에게 지정한 설정
- 포럼에서 수정한 메시지는 기억에도 반영한다. 봇을 시작할 때 보관된 게시글까지 동기화한다.
- 지식 저장소를 연결했다면 캐릭터에게 기억을 보여 달라고 요청할 때 아직 반영하지 않은 변경이 있는 경우 업로드 승인을 요청한다. 채널마다 한 건만 대기하며, 같은 요청자의 저장소 작업이 승인 대기 중이면 새로 요청하지 않는다.
  - 기억을 요청한 사용자가 정확히 `승인`이라고 보내면 `.agents-shared/agents/<role>/MEMORY.md`를 새 브랜치에 커밋하고 PR을 생성한다. `master` 병합은 사용자가 수행한다.
  - `취소`라고 보내면 대기를 삭제한다. 다른 메시지와 다른 사용자의 `승인`은 무시한다.
  - 이미 업로드한 기억의 원본 메시지를 삭제하면 다음 `승인` 때 `MEMORY.md`에 삭제를 반영한다.
  - 같은 포럼 게시글에 동일한 요청자의 저장소 작업과 기억 업로드가 모두 대기 중이면 `승인`은 두 작업 모두 실행하지 않고 `취소`는 두 작업을 모두 취소한다.
  - `archive_repository`의 token을 사용한다.

### 기억 확인 방법

- 캐릭터에게 기억을 보여 달라고 요청하면 해당 캐릭터의 기억만 ID, 종류, 원문과 함께 표시한다.
- 서버 장기기억은 검색할 낱말을 지정해 찾는다.
- 저장 파일을 직접 조회하면 종류와 개수를 한 번에 볼 수 있다.
  - 기억 내용에는 사용자의 개인 대화에서 저장된 내용이 있을 수 있다.
  - 내용 없는 조회를 기본으로 하고, 내용은 기억 ID 하나씩 조회한다.
  - 읽기 전용(`mode=ro`)으로 열어 저장 파일을 바꾸지 않는다.
  - `<프로젝트 경로>`는 저장소 루트이고 경로 구분자는 `/`를 사용한다.

내용 없는 조회는 다음과 같다.

```bash
python -c "import sqlite3;c=sqlite3.connect('file:<프로젝트 경로>/discord/bot/memory.sqlite3?mode=ro',uri=True);[print(r) for r in c.execute('SELECT id,kind,agent,uploaded,length(content) FROM memories ORDER BY id')]"
```

출력 한 줄이 기억 하나이고 열 순서는 `id`, `kind`, `agent`, `uploaded`, 내용 글자 수이다. `id`는 캐릭터가 표시하는 기억 ID와 같다. `uploaded`가 `1`이면 저장소에 반영된 기억이다.

```text
(2, 'explicit', None, 0, 11)
(3, 'persona_event', 'buddy', 0, 18)
```

기억 ID 하나의 내용은 같은 커맨드에서 조회문만 바꾼다.

```bash
python -c "import sqlite3;c=sqlite3.connect('file:<프로젝트 경로>/discord/bot/memory.sqlite3?mode=ro',uri=True);[print(r[0]) for r in c.execute('SELECT content FROM memories WHERE id=<기억 ID>')]"
```

### 기억 삭제 방법

- 원본 메시지를 삭제하면 해당 기억도 삭제된다. 기억 요청은 요청 메시지와 대상 메시지 중 하나만 삭제해도 된다.
- 스레드를 삭제하면 해당 스레드의 기억도 삭제된다.
- Bot이 중지된 동안 삭제한 메시지는 시작할 때 원본을 확인해 반영한다. 지식 저장소 포럼의 기억은 동기화에 성공했을 때만 원본이 없는 항목을 삭제한다.
- [기억 전체 삭제](#기억-전체-삭제)는 서버 장기기억과 캐릭터 기억을 삭제하지 않는다.

## 설정 파일 보호

`discord/config.json`이 Git에 포함되지 않도록 `.gitignore`를 확인한다.

```gitignore
discord/config.json
```

다음 커맨드로 추적 여부를 확인할 수 있다.

```bash
git status --short discord/config.json
```

`discord/config.json`이 이미 Git에 추가된 경우 token을 먼저 재발급하고 저장소 기록을 별도로 점검한다.

## 전체 설정 항목

`discord/config.json`의 최상위 키는 아래 항목만 허용한다. 다른 키가 있거나 필수 키가 누락되면 Bot이 시작하지 않는다. 작성 형식은 `discord/config.example.json`을 참고한다.

| 키 | 필수 여부 | 용도 |
| --- | --- | --- |
| `allowed_user_ids` | 권장 | Bot을 사용할 수 있고 알림에서 멘션되는 사용자 ID 목록 |
| `allowed_guild_ids` | 권장 | Bot이 동작할 서버 ID 목록 |
| `request_channels`, `chat_channels` | 둘 중 하나 이상 | [에이전트 채널](#에이전트-채널) |
| `chat` | 필수 | 모델과 대화 설정 |
| `attachments` | 필수 | 첨부 파일 처리 |
| `links` | 필수 | 링크 미리보기 |
| `reminders` | 필수 | 알림 설정 |
| `tools` | 필수 | 메시지와 채널 조회 한도 |
| `summary` | 선택 | 이전 대화 요약 |
| `memory` | 선택 | 장기기억 검색과 사용 한도 |
| `archive_forum_id` | 선택 | 지식 저장소 전용 포럼 ID |
| `archive_repository` | 선택 | [지식 저장소 연결](#지식-저장소-연결) |
| `repositories` | 선택 | [저장소 읽기 연결](#저장소-읽기-연결) |
| `agents` | 필수 | 캐릭터별 `role`, `name`, `korean_name`, `token`, `tools`와 선택 항목 `model`, `effort` |

`allowed_user_ids`나 `allowed_guild_ids`를 비워 두면 해당 제한이 적용되지 않으므로 두 목록을 모두 지정한다.

다음 표에서 `chat.sdk_max_turns`와 `chat.router_model`만 생략할 수 있다. `chat.sdk_max_turns`는 Claude에만 적용하며 지정할 때는 1 이상의 정수를 입력한다.

| 키                                | 의미                                                                                                         |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| `chat.model`                      | 채팅 발언과 이미지 설명에 사용하는 모델                                                                      |
| `chat.router_model`               | 첫 화자를 선택하고 이전 발언의 요지를 정리하는 모델. 기본값은 `claude/claude-haiku-5-5` |
| `chat.effort`                     | 채팅 발언의 effort. `low`, `medium`, `high`, `xhigh`, `max` 중 하나                                          |
| `chat.sdk_max_turns`              | 캐릭터의 발언 한 번에 사용할 수 있는 도구 호출 턴 수. 생략 시 SDK 턴 상한 없음                               |
| `chat.history_hours`              | 요약이 계속 실패할 때 대화 기록을 삭제하는 상한 시간, 첨부 파일 보관 시간                                    |
| `chat.history_max_lines`          | 원문으로 보내는 기록 최대 줄 수. 초과한 줄은 요약 대상                                                       |
| `chat.line_max_chars`             | 기록 한 줄의 최대 글자 수                                                                                    |
| `chat.failure_notice`             | 채팅 처리에 실패했을 때 채널에 보내는 안내                                                                   |
| `chat.scheduler_interval_seconds` | 자율 채팅 시각을 확인하는 주기                                                                               |
| `chat.turn_delay_seconds`         | 캐릭터 발언 사이에 기다리는 초. 0이면 기다리지 않음                                                          |
| `chat.max_turns`                  | 한 대화의 최대 발언 수. 1이면 첫 화자가 발언 순서를 전달할 때 응답 없이 대화가 종료되므로 2 이상으로 지정한다. |
| `attachments.text_max_kb`         | 받는 텍스트 문서의 최대 크기(KB)                                                                             |
| `attachments.text_preview_chars`  | 대화 기록에 포함하는 문서 앞부분 글자 수                                                                     |
| `attachments.image_captions_max`  | 보관하는 이미지 설명 개수                                                                                    |
| `links.preview_retries`           | 링크 미리보기가 비었을 때 다시 가져오는 횟수                                                                 |
| `links.preview_retry_seconds`     | 다시 가져오기 전에 기다리는 초                                                                               |
| `links.description_max_chars`     | 기록에 포함하는 링크 설명 최대 글자 수                                                                       |
| `reminders.timezone_offset_hours` | 알림 시각의 UTC 오프셋. 9이면 한국 시간                                                                      |
| `reminders.max_days`              | 한 번짜리 알림을 예약할 수 있는 최대 일수                                                                    |
| `reminders.check_seconds`         | 알림 시각을 확인하는 주기                                                                                    |
| `reminders.repeat_grace_minutes`  | 봇이 중지되어 있던 동안 지난 반복 알림을 보내 주는 유예 시간(분)                                             |
| `reminders.late_minutes`          | 한 번짜리 알림을 늦은 알림으로 표시하는 기준(분)                                                             |
| `tools.channel_history_max`       | 한 번에 조회하는 최대 메시지 수 |
| `tools.server_channels_max`       | 한 번에 조회하는 최대 채널 수 |

`summary`와 `memory`는 선택 절이다. 절이나 키를 생략하면 아래 기본값을 사용하고, 지정한 숫자는 1 이상, 문자열은 비어 있지 않아야 한다.

| 키                        | 기본값                    | 의미                                                     |
| ------------------------- | ------------------------- | -------------------------------------------------------- |
| `summary.raw_hours`       | 2                         | 원문으로 보내는 최근 대화 시간. 더 오래된 줄은 요약 대상 |
| `summary.model`           | `claude/claude-haiku-4-5` | 이전 대화 요약에 사용하는 모델                           |
| `summary.max_chars`       | 2000                      | 채널 요약문 최대 글자 수                                 |
| `summary.batch_min_lines` | 30                        | 요약을 실행하는 최소 대상 줄 수                          |
| `summary.batch_max_lines` | 150                       | 요약 1회에 포함하는 최대 줄 수                           |
| `summary.batch_max_chars` | 20000                     | 요약 1회에 포함하는 최대 글자 수                         |
| `summary.flush_minutes`   | 60                        | 대상 줄이 적어도 요약을 실행하는 대기 시간(분)           |
| `summary.max_attempts`    | 3                         | 요약 실패 시 시도 횟수. 모두 실패하면 대상 줄을 폐기함   |

| 키                                 | 기본값 | 의미                                           |
| ---------------------------------- | ------ | ---------------------------------------------- |
| `memory.prompt_max_items`          | 5      | 발언에 참고하는 장기기억 최대 개수 |
| `memory.prompt_max_chars`          | 1500   | 발언에 참고하는 장기기억 최대 글자 수 |
| `memory.search_max_results`        | 10     | 장기기억 검색 결과 최대 개수 |
| `memory.persona_setting_max_chars` | 1000   | 발언에 참고하는 캐릭터 설정 최대 글자 수 |

위 표에서 `chat.turn_delay_seconds`는 0 이상, `reminders.timezone_offset_hours`는 -12에서 14 사이, 나머지 숫자는 1 이상이어야 한다. 문자열 값은 비워 둘 수 없다.

[캐릭터별 역할](discord-spec.md#에이전트)에 맞게 `role`을 지정한다. `name`은 `.agents-shared/agents/<role>/AGENTS.md` 상단의 `name`과 일치해야 한다. `korean_name`은 채팅에서 사용하는 표시 이름이다.

`agents[].tools`에는 기본 도구를 지정한다. 역할 전용 도구는 자동으로 추가된다.

## 봇 권한

서버에 추가하는 링크에 아래 권한이 포함된다.

| 권한                     | 권한 플래그                | 사용하는 기능                                          |
| ------------------------ | -------------------------- | ------------------------------------------------------ |
| 채널 보기                | `VIEW_CHANNEL`             | 모든 기능                                              |
| 메시지 보내기            | `SEND_MESSAGES`            | 모든 발언                                              |
| 메시지 기록 보기         | `READ_MESSAGE_HISTORY`     | 리액션 대상 조회, 채널 기록 조회, 링크 미리보기 재조회 |
| 반응 추가하기            | `ADD_REACTIONS`            | 캐릭터의 이모지 리액션                                 |
| 스레드에서 메시지 보내기 | `SEND_MESSAGES_IN_THREADS` | 포럼 게시글과 스레드 안의 발언                         |
| 공개 스레드 만들기       | `CREATE_PUBLIC_THREADS`    | director의 스레드 만들기                               |
| 메시지 고정              | `PIN_MESSAGES`             | director의 메시지 고정                                 |
| 투표 보내기              | `SEND_POLLS`               | director의 투표 올리기                                 |
