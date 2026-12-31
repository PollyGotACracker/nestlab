---
title: Nestlab Discord 봇 디버그
description: "Discord 봇의 동작과 오류 원인을 확인하는 커맨드 목록이다."
type: document
created: 2026-10-03
modified: 2026-12-30
---

# Discord 봇 디버그

- VM에서 실행한 봇: 아래 커맨드를 VM SSH에서 실행한다.
- 로컬에서 실행한 봇: 실행한 터미널에서 로그를 확인한다.

## 실시간 로그

서비스의 로그를 실시간으로 확인한다.

```bash
journalctl -u discord-bot -f
```

`Ctrl+C`를 누르면 종료된다. 키워드 의미는 [로그 키워드](#로그-키워드)를 참고한다.

## 동작 키워드 로그

최근 10분 로그에서 턴 진행, `Read` 거부, 리액션 줄만 확인한다.

```bash
journalctl -u discord-bot --since "10 min ago" --no-pager | grep -E "chat turn|chat end|chat lock|chat pending change|read blocked|reaction"
```

- 키워드 의미는 [로그 키워드](#로그-키워드)를 참고한다.
- 턴 줄의 해석은 [다음 화자 확인](#다음-화자-확인)을 참고한다.

## 다음 화자 확인

최근 1시간 대화에서 턴마다 선택한 다음 화자와 대화가 종료된 이유를 확인한다.

```bash
journalctl -u discord-bot --since "1 hour ago" --no-pager | grep -E "chat turn|chat end|chat lock|chat pending change|chat response control invalid"
```

턴마다 아래 형식의 줄이 남는다.

```text
chat turn conversation=... channel=... turn=3/<chat.max_turns> speaker=ricky next=stop
```

값의 의미는 [다음 화자 로그 항목](#다음-화자-로그-항목)을 참고한다.

## 사용량과 요약

채팅과 요약 호출의 토큰 사용량, 비용, 요약 오류를 확인한다.

```bash
journalctl -u discord-bot --since "1 hour ago" --no-pager | grep -E "token usage|summary"
```

`token usage kind=chat`은 발언 호출, `kind=summary`는 채널 요약 호출이다. `usage`와 `total_cost_usd`는 SDK가 반환한 값이다.

## 채팅 오류 원인

채널에 `chat.failure_notice` 안내가 게시되었을 때 오류 원인을 찾는다.

```bash
journalctl -u discord-bot --since "1 hour ago" --no-pager | grep -A 20 "chat handling failed"
```

- `chat handling failed` 줄 뒤에 예외 traceback이 이어진다.
- traceback의 마지막 줄이 예외 종류와 메시지이다.
- traceback이 20줄보다 길면 `-A` 값을 늘린다.

## 최근 오류 로그

최근 3일 로그에서 오류, 예외와 첨부, 이미지 관련 줄을 확인한다.

```bash
journalctl -u discord-bot --since "-3 days" | grep -iE "error|exception|attachment|image"
```

## 서비스 이름 찾기

위 커맨드의 서비스 이름 `discord-bot`이 맞지 않을 때 실제 이름을 찾는다.

```bash
systemctl list-units --type=service | grep -i discord
```

- `<이름>.service` 형식의 값이 서비스 이름이다.
- 위 커맨드의 `-u` 값을 이 이름으로 바꾼다.

## 설정 JSON 문법

- 실행 위치: 로컬 프로젝트 루트

`discord/config.json`의 JSON 문법을 확인한다.

```bash
python -c "import json; json.load(open('discord/config.json', encoding='utf-8')); print('ok')"
```

`ok`가 표시되면 정상이다. 잘못되었으면 줄과 열 위치가 표시된다.

## 로그 키워드

위 커맨드 출력에 표시되는 주요 키워드의 의미다.

| 키워드                                       | 의미                                                |
| -------------------------------------------- | --------------------------------------------------- |
| `connected id=`                              | Bot 하나가 Discord에 접속함                         |
| `[run_gcp]`                                  | 런처 단계 오류. 주로 Secret JSON 문법 오류          |
| `chat turn`                                  | 대화 ID, 턴마다 발언한 캐릭터와 선택한 다음 화자    |
| `chat end reason=`                           | 대화가 종료된 원인                                  |
| `chat lock`                                  | 같은 채널에서 대화가 대기하거나 시작 또는 취소됨    |
| `chat pending change`                        | 대기 중인 사용자 메시지가 추가되거나 해제된 사유    |
| `token usage`                                | SDK 호출의 사용량과 비용                            |
| `chat turn discarded reason=pending_discard` | 사용자의 새 메시지 때문에 생성 중이던 응답을 폐기함 |
| `read blocked`                               | 첨부와 저장소 폴더 밖의 파일 읽기를 거부함          |
| `codex cli stderr:`                          | Codex 실행 실패의 원인                              |
| `reaction`                                   | 리액션을 건너뛰었거나 실패함                        |

## 다음 화자 로그 항목

- `conversation`: 대화 시작부터 종료까지 같은 대화의 로그를 식별하는 ID
- `turn`: 현재 턴과 턴 한도
  - 턴 한도는 `chat.max_turns`이고 리액션 턴은 1이다.
  - 현재 턴이 턴 한도에 도달하면 `next`와 관계없이 대화가 종료된다.
- `speaker`: 이번 턴에 발언한 캐릭터의 ID
- `next=<ID>`: 다음 화자로 선택한 캐릭터의 ID
- `next=stop`: 다음 화자가 없거나 새 사용자 메시지로 대화가 중단됐다. 같은 시각에 `chat turn discarded reason=pending_discard`가 있으면 새 메시지 때문에 응답을 보내지 않은 경우다.
- `next=None`: 응답 형식 오류다. 같은 시각의 `chat response control invalid` 줄 끝에서 원인을 확인한다.
- `chat turn empty`: 본문과 리액션이 모두 없다. 같은 턴의 `next`에서 대화가 이어졌는지 확인한다.

`chat end reason=`의 값으로 종료 시점을 구분한다.

- `pending_before_turn`: 다음 발언 전 새 사용자 메시지가 대기 중이다.
- `pending_after_turn`: 발언 후 새 사용자 메시지가 대기 중이다.
- `pending_discard`: 응답 생성 중 새 사용자 메시지가 와서 생성 응답을 폐기했다.
- `model_stop`: 모델이 종료를 선택했다.
- `invalid_control`: 응답 형식 오류로 다음 화자를 정하지 못했다.
- `invalid_next`: 자기 자신이나 없는 ID를 다음 화자로 선택했다.
- `turn_limit`: 대화의 발언 한도에 도달했다.
- `missing_client`: 다음 화자의 Bot 클라이언트가 없다.

[사용자 판단 대기](discord-spec.md#사용자-판단-대기) 중에는 `chat turn`과 `chat end` 로그가 남지 않을 수 있다. 해당 채널에 사용자가 새 메시지를 보냈을 때 대화가 재개되는지 확인한다.
