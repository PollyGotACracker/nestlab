---
title: Nestlab Discord 봇 GCP 배포 절차
description: "Discord 봇을 GCP Compute Engine VM에서 실행하도록 설치하는 절차이다."
type: document
created: 2026-10-03
modified: 2026-12-25
---

# Discord 봇 GCP 배포 절차

Discord 봇을 GCP Compute Engine VM에서 실행하도록 설치하는 절차다.

## 관련 문서

- 업데이트와 점검: [discord-gcp-operations.md](discord-gcp-operations.md)
- 로그 확인: [discord-debug.md](discord-debug.md)

## Secret Manager API

- 실행 위치: GCP 콘솔

1. 프로젝트 `discord-party-parrots`를 선택한다.
2. `Secret Manager API`를 검색한다.
3. `사용`을 누른다.

## Secret 생성

- 실행 위치: GCP 콘솔 → Secret Manager

- 이름: `DISCORD_BOT_CONFIG`
- 값: [설정 파일 생성](discord.md#설정-파일-생성) 절차로 생성한 `discord/config.json`의 전체 내용

## 서비스 계정 생성

- 실행 위치: GCP 콘솔

1. `IAM 및 관리자`
2. `서비스 계정`
3. `서비스 계정 만들기`
4. 서비스 계정 이름: `Discord Bot`
5. 서비스 계정 ID: `discord-bot`
6. 생성

서비스 계정 주소:

```text
discord-bot@discord-party-parrots.iam.gserviceaccount.com
```

## Secret 읽기 권한

### 프로젝트 IAM

- 실행 위치: GCP 콘솔 → IAM

1. `주 구성원별로 보기`
2. `액세스 권한 부여`
3. 새 주 구성원:

```text
discord-bot@discord-party-parrots.iam.gserviceaccount.com
```

4. 역할 선택:

```text
Secret Manager Secret Accessor
또는 roles/secretmanager.secretAccessor
```

### Secret 권한

- 실행 위치: GCP 콘솔 → Secret Manager → `DISCORD_BOT_CONFIG`

1. `권한`
2. 서비스 계정 추가:

```text
discord-bot@discord-party-parrots.iam.gserviceaccount.com
```

3. 역할 선택:

```text
Secret Manager Secret Accessor
또는 roles/secretmanager.secretAccessor
```

## 서비스 계정 연결

- 실행 위치: GCP 콘솔 → Compute Engine → VM 인스턴스

1. VM 중지
2. VM 이름 클릭
3. `수정`
4. 서비스 계정(디스크): `discord-bot`
5. Access scopes: `Allow full access to all Cloud APIs`
6. 저장
7. VM 시작

- Zone: `us-west1-b`

## 저장소 Clone

- 실행 위치: GCP 콘솔 → Compute Engine → VM 인스턴스 → SSH

```bash
sudo apt update
sudo apt install -y git
cd ~
git clone --filter=blob:none --sparse https://github.com/PollyGotACracker/nestlab.git
cd ~/nestlab
git sparse-checkout set .claude discord shared/rules
```

## 가상환경 생성

- 실행 위치: VM SSH

```bash
cd ~/nestlab/discord
python3 -m venv .venv
source .venv/bin/activate
```

`python3.14-venv`가 필요하다는 안내가 표시되면 설치하고 다시 실행한다.

```bash
sudo apt install -y python3.14-venv
```

## 패키지 설치

- 실행 위치: VM SSH

```bash
cd ~/nestlab/discord
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install "aiohttp==3.14.3" "claude-agent-sdk==0.2.159" "discord.py==2.7.1" google-cloud-secret-manager
```

## Claude Code 로그인

- 실행 위치: VM SSH

1. claude CLI를 설치한다.

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

2. 터미널 창을 최대 너비로 확장한 뒤 토큰을 발급한다.

```bash
~/.local/bin/claude setup-token
```

- 터미널에 출력된 URL을 PC 브라우저에서 열어 승인한다.
- 브라우저에 표시된 인증 코드를 복사해 터미널의 `Paste code here if prompted >` 프롬프트에 붙여넣는다. 인증 코드는 토큰이 아니다.
- 터미널에 `Long-lived authentication token created successfully!`가 표시되면 그 아래에 출력된 토큰을 복사한다. 이 문자열을 3단계에서 저장한다.
- 토큰이 두 줄로 나뉘어 출력되면 창 너비를 확장하여 다시 발급한다.
  줄바꿈이 섞이거나 인증 코드를 저장한 토큰은 `401 Invalid bearer token`으로 거부된다.

3. 토큰을 소유자만 읽을 수 있는 파일에 저장한다.
   아래 커맨드는 `Ctrl+D`를 누를 때까지 입력을 기다린다.

```bash
umask 077; mkdir -p ~/.config/discord-bot
cat > ~/.config/discord-bot/claude.env
```

입력창에 아래 한 줄을 입력한다. `=` 뒤에 복사한 토큰을 붙여넣고 `Enter`를 누른 뒤, 새 줄에서 `Ctrl+D`를 눌러 저장한다.
입력이 잘못된 경우 `Ctrl+C`로 중단하고 이 단계를 다시 진행한다.

```text
CLAUDE_CODE_OAUTH_TOKEN=<토큰>
```

4. 토큰이 한 줄이고 공백이 없는지 확인한다.
   `줄수`가 1이 아니거나 `길이`가 발급한 토큰보다 짧으면 2단계부터 다시 진행한다.

```bash
wc -l < ~/.config/discord-bot/claude.env
awk -F= '{print "길이=" length($2) " 앞=" substr($2,1,13)}' ~/.config/discord-bot/claude.env
```

5. AI 응답을 확인한다.

```bash
( set -a; . ~/.config/discord-bot/claude.env; set +a; ~/.local/bin/claude -p "hi" )
```

## Codex 로그인

- 실행 위치: VM SSH

`codex/` 모델을 사용할 때만 진행한다.

1. 설치한다.

```bash
sudo apt install -y bubblewrap
curl -fsSL https://chatgpt.com/codex/install.sh | sh
sudo ln -sf ~/.local/bin/codex /usr/local/bin/codex
```

2. 로그인한다. 터미널에 표시된 주소를 브라우저에서 열고 코드를 입력한다.

```bash
codex login --device-auth
```

3. 응답을 확인한다.

```bash
codex exec --skip-git-repo-check "hi"
```

`bwrap` 경고가 표시되면 [Codex 샌드박스 안내](https://developers.openai.com/codex/concepts/sandboxing)의 AppArmor 설정을 따른다.

## 수동 실행

- 실행 위치: VM SSH

```bash
cd ~/nestlab/discord
( set -a; . ~/.config/discord-bot/claude.env; set +a; exec .venv/bin/python bot/run_gcp.py )
```

Discord에서 봇이 접속했는지 확인하고 `Ctrl+C`로 종료한다.

## systemd 상시 실행

수동으로 실행한 봇을 종료한 뒤 진행한다. SSH 창을 닫아도 봇이 계속 실행된다.

- 실행 위치: VM SSH

```bash
VM_USER="$(whoami)"
REPO_ROOT="/home/$VM_USER/nestlab"

sudo tee /etc/systemd/system/discord-bot.service >/dev/null <<EOF
[Unit]
Description=Discord Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$VM_USER
WorkingDirectory=$REPO_ROOT/discord
ExecStart=$REPO_ROOT/discord/.venv/bin/python $REPO_ROOT/discord/bot/run_gcp.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1
EnvironmentFile=/home/$VM_USER/.config/discord-bot/claude.env

[Install]
WantedBy=multi-user.target
EOF
```


```bash
sudo systemctl daemon-reload
sudo systemctl enable --now discord-bot
sudo systemctl status discord-bot
```

## 다른 프로젝트 ID 사용

프로젝트 ID나 Secret 이름이 `discord-party-parrots`, `DISCORD_BOT_CONFIG`와 다르면 환경변수 `GCP_PROJECT_ID`, `CONFIG_SECRET_ID`를 지정한다. 상시 실행은 systemd 서비스의 `[Service]`에 추가한다.

```text
Environment=GCP_PROJECT_ID=<프로젝트 ID>
Environment=CONFIG_SECRET_ID=<Secret 이름>
```
