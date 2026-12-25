---
title: Nestlab Discord 커밋 알림 Webhook
description: "GitHub push 발생 시 Discord 채널로 알림을 보내는 webhook 적용 방법이다."
type: document
created: 2026-10-03
modified: 2026-12-25
---

# Discord 커밋 알림 Webhook

GitHub push 발생 시 Discord 채널로 알림을 보내는 Hugo(휴고) webhook 적용 방법이다.

## Discord Webhook 생성

- 작업 위치: Discord

1. 알림을 수신할 채널에서 `채널 설정 → 연동 → 웹후크 → 새 웹후크`를 생성한다.
2. `웹후크 URL 복사`를 누른다. 끝에 `/github`를 추가하지 않는다.

```text
https://discord.com/api/webhooks/...
```

## GitHub Secret 등록

- 작업 위치: GitHub repo → Settings

```text
Settings → Secrets and variables → Actions → New repository secret
```

- 이름: `DISCORD_WEBHOOK_URL`
- 값: `Discord Webhook 생성` 절에서 복사한 URL

## Workflow 배치

휴고 안내 문구로 알림을 받을 저장소에 `.github/workflows/discord.yml`을 복사한다.

## 전체 저장소 연결

파일 복사 없이 모든 저장소에 기본 GitHub 알림을 연결한다.

1. [GitHub CLI](https://cli.github.com/)를 설치하고 로그인한다.

```bash
gh auth login
```

2. 저장소 루트에서 실행하고 질문에 값을 입력한다.

```bash
python tools/set_github_webhooks.py
```

- 새 저장소를 생성하면 다시 실행한다. 이미 연결한 저장소는 건너뛴다.
- 연결을 해제할 때는 저장소의 `Settings → Webhooks`에서 삭제한다.

## 문제 해결

- 알림 미수신
  - Workflow를 배치한 저장소: `Actions` 탭의 실행 로그 확인
  - 그 밖의 저장소: `Settings → Webhooks → Recent Deliveries` 확인
- 알림 중복 수신: Workflow를 배치한 저장소의 `Settings → Webhooks`에서 Discord 웹훅 삭제
