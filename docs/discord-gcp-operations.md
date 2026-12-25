---
title: Nestlab Discord 봇 GCP 운영
description: "GCP VM에 설치한 Discord 봇의 업데이트, 점검과 로컬 실행 절차이다."
type: document
created: 2026-10-03
modified: 2026-12-25
---

# Discord 봇 GCP 운영

[discord-gcp.md](discord-gcp.md)로 설치한 봇의 업데이트, 점검과 로컬 실행 절차다.
로그 확인은 [discord-debug.md](discord-debug.md)를 따른다.

## 로컬 실행

### 최초 준비

1. GCP 콘솔 → Secret Manager → `DISCORD_BOT_CONFIG` → `보안 비밀 값 보기`의 내용을 `discord/config.json`으로 저장한다.
2. 로컬 터미널의 저장소 루트에서 실행한다.

```bash
python3 -m venv .venv || python -m venv .venv
source .venv/*/activate
python -m pip install "aiohttp==3.14.3" "claude-agent-sdk==0.2.159" "discord.py==2.7.1"
python tools/set_discord_config.py
```

변경할 값만 입력하고, 기존 값을 유지하려면 `Enter`를 누른다.

### 시작

1. VM SSH에서 봇을 중지한다. 중지하지 않으면 응답이 중복된다.

```bash
sudo systemctl stop discord-bot
```

2. 로컬 터미널의 저장소 루트에서 실행한다. `connected`가 표시되면 완료된 상태이다.

```bash
source .venv/*/activate
python discord/bot/bot.py
```

### 종료

1. 로컬 터미널에서 `Ctrl+C`를 누른다.
2. VM SSH에서 봇을 다시 시작한다.

```bash
sudo systemctl start discord-bot
```

## 저장소 갱신

- 실행 위치: VM SSH

```bash
cd ~/nestlab
git pull
sudo systemctl restart discord-bot
sudo journalctl -u discord-bot -n 50 --no-pager
```

`shared/rules`가 없으면 `git pull` 전에 `git sparse-checkout add shared/rules`를 한 번 실행한다.

### Claude Agent SDK 버전 업데이트

```shell
cd ~/nestlab/discord
source .venv/bin/activate
python -m pip install --upgrade claude-agent-sdk
```

### Cloud Shell 업로드

- 실행 위치: Cloud Shell UI

`⋮` → `Upload`에서 파일이나 폴더를 선택한다. 홈 폴더(`~/`)에 저장된다.

### VM 덮어쓰기

- 실행 위치: Cloud Shell 터미널

```bash
# 파일
gcloud compute scp ~/<파일명> <VM_NAME>:nestlab/<상대경로> --zone=us-west1-b --project=discord-party-parrots
```

폴더는 실행 데이터와 설정 파일을 먼저 삭제하고 보낸다. 남아 있으면 VM의 운영 데이터를 덮어쓴다.

```bash
# 폴더
gcloud compute scp --recurse ~/<폴더명> <VM_NAME>:nestlab/<상위 폴더 상대경로>/ --zone=us-west1-b --project=discord-party-parrots
```

`No such file or directory`가 표시되면 파일 위치를 찾는다.

```bash
find ~ -name <파일명>
```

### 재시작

- 실행 위치: VM SSH

```bash
sudo systemctl restart discord-bot
sudo systemctl status discord-bot
```

- 재시작 필요: Python 코드, 설정
- 재시작 불필요: `AGENTS.global.md`, `SOUL.md`, `MEMORY.md`, `discord/prompts/`의 문서

### 지식 원본 갱신

원격 위키 저장소의 대상 브랜치에 변경을 반영한다. 재시작은 필요 없다.

## 설정 변경

1. 로컬에서 수정한 `config.json`을 Cloud Shell에 업로드한다.
2. Cloud Shell에서 문법을 검사하고 등록한 뒤 파일을 삭제한다.

- 실행 위치: Cloud Shell 터미널

```bash
python3 -c "import json; json.load(open('config.json', encoding='utf-8')); print('ok')" \
  && gcloud secrets versions add DISCORD_BOT_CONFIG --data-file=config.json --project=discord-party-parrots \
  && rm config.json
```

3. 봇을 재시작한다.

- 실행 위치: VM SSH

```bash
sudo systemctl restart discord-bot
sudo systemctl status discord-bot
```

문법 오류가 표시되면 수정한 뒤 1단계부터 다시 진행한다.

| 오류                                                | 원인                                              |
| --------------------------------------------------- | ------------------------------------------------- |
| `Expecting property name enclosed in double quotes` | 마지막 항목 뒤의 쉼표, 큰따옴표가 누락된 키, 주석 |
| `Extra data`                                        | 마지막 `}` 뒤에 남은 내용                         |

## Claude 인증 만료

토큰은 발급일부터 1년간 유효하다.

### 증상

서비스는 `active`인데 응답이 없고 로그에 아래 줄이 표시된다.

```text
claude cli stderr: Failed to authenticate: OAuth session expired and could not be refreshed
claude_agent_sdk._errors.ProcessError: Command failed with exit code 1
```

### 토큰 재발급

- 실행 위치: VM SSH (봇 서비스 사용자, 새 SSH 창)

1. [Claude Code 로그인](discord-gcp.md#claude-code-로그인)의 2~5단계를 진행한다.
2. 봇을 재시작한다.

```bash
sudo systemctl restart discord-bot
sudo systemctl status discord-bot
```

### 서비스 설정 보완

서비스에 `EnvironmentFile`이 없을 때 진행한다.

- 실행 위치: VM SSH (봇 서비스 사용자)

1. 토큰 파일이 있는지 확인한다. `있음`이 표시되지 않으면 [discord-gcp.md](discord-gcp.md#claude-code-로그인)의 2~3단계로 파일을 먼저 생성한다.

```bash
test -s ~/.config/discord-bot/claude.env && echo 있음 || echo 없음
```

2. 서비스 설정을 추가한다.

```bash
sudo mkdir -p /etc/systemd/system/discord-bot.service.d
sudo tee /etc/systemd/system/discord-bot.service.d/claude-token.conf >/dev/null <<EOF
[Service]
EnvironmentFile=$HOME/.config/discord-bot/claude.env
EOF
```

3. 서비스 설정의 경로와 파일 경로가 같은지 확인한다.

```bash
sudo systemctl cat discord-bot | grep EnvironmentFile
ls -l ~/.config/discord-bot/claude.env
```

4. 설정을 적용하고 재시작한다.

```bash
sudo systemctl daemon-reload
sudo systemctl restart discord-bot
```

### 기동 실패

재시작할 때 `failed because of unavailable resources or another system error`가 표시되면 토큰 파일을 읽지 못한 상태이다.

- 실행 위치: VM SSH

1. 원인 줄을 확인한다. `Failed to load environment files`가 표시된다.

```bash
sudo journalctl -xeu discord-bot -n 20 --no-pager
```

2. 서비스가 가리키는 경로와 파일을 비교한다. 파일이 없거나 경로의 사용자 이름이 다르면 `discord-gcp.md`의 3단계로 파일을 생성하거나 서비스 설정의 경로를 수정한다.

```bash
sudo systemctl cat discord-bot | grep EnvironmentFile
ls -l ~/.config/discord-bot/claude.env
```

3. 수정 후 재시작한다.

```bash
sudo systemctl daemon-reload
sudo systemctl restart discord-bot
```

### 401 Invalid bearer token

토큰이 잘렸거나, 토큰 대신 인증 코드를 저장했거나, 다른 인증 변수가 남아 있는 경우다.

- 실행 위치: VM SSH

1. 토큰이 한 줄인지 확인한다. 값은 출력하지 않는다. [discord-gcp.md](discord-gcp.md#claude-code-로그인)의 4단계를 따른다.
2. 다른 인증 변수가 있는지 확인한다. `0`이 아니면 그 변수가 토큰보다 우선 적용된다.

```bash
env | grep -c '^ANTHROPIC'
sudo systemctl show discord-bot -p Environment | grep -c ANTHROPIC
```

3. 문제가 있으면 [discord-gcp.md](discord-gcp.md#claude-code-로그인)의 2단계부터 토큰을 다시 발급한다.

### 만료 전 점검

토큰 파일의 저장일부터 11개월 안에 재발급한다.

```bash
stat -c %y ~/.config/discord-bot/claude.env
```

## 계정과 Secret 점검

### VM 서비스 계정

- 실행 위치: VM SSH

```bash
curl -H "Metadata-Flavor: Google" \
  http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/email
# discord-bot@discord-party-parrots.iam.gserviceaccount.com
```

### 서비스 계정 권한

- 실행 위치: VM SSH

```bash
curl -H "Metadata-Flavor: Google" \
  http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/scopes
# https://www.googleapis.com/auth/cloud-platform
```

### gcloud 실행 계정

- 실행 위치: VM SSH

```bash
gcloud auth list
```

`ACTIVE` 표시가 `discord-bot@discord-party-parrots.iam.gserviceaccount.com`에 있어야 한다.
다른 계정이 활성화되어 있으면 `gcloud config set account <ACCOUNT>`로 바꾼다.

### Secret과 버전

- 실행 위치: Cloud Shell 터미널

```bash
gcloud secrets describe DISCORD_BOT_CONFIG --project=discord-party-parrots
gcloud secrets versions list DISCORD_BOT_CONFIG --project=discord-party-parrots
```

## 권한 문제 확인

1. Cloud Shell에서 프로젝트 번호를 확인한다.

```bash
gcloud projects describe discord-party-parrots --format="value(projectNumber)"
```

2. GCP 콘솔 검색창에서 `Policy Troubleshooter`를 검색해 이동한다.
3. `수동(Manual)`을 선택한다.
4. `주체(Principal)`에 서비스 계정을 입력한다.

```text
discord-bot@discord-party-parrots.iam.gserviceaccount.com
```

5. `리소스(Resource)`에 Secret 버전 경로를 입력한다.

```text
//secretmanager.googleapis.com/projects/<PROJECT_NUMBER>/secrets/DISCORD_BOT_CONFIG/versions/<SECRET_VERSION_NUMBER>
```

6. `권한(Permission)`에 아래 값을 입력한다.

```text
secretmanager.versions.access
```

7. `액세스 확인(Check access)`을 누른다. 결과 화면에 `GRANTED` 또는 `DENIED`와 이유가 표시된다.

## 구성 예시

```text
프로젝트 루트: nestlab/
가상환경:      nestlab/discord/.venv
봇 코드:       nestlab/ 아래 로컬 저장소와 같은 상대경로
규칙 원본:     nestlab/AGENTS.global.md, nestlab/.claude/agents/<role>/SOUL.md
Secret:        DISCORD_BOT_CONFIG
Zone:          us-west1-b
서비스:        discord-bot
```
