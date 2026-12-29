# NESTLAB

![party_parrots](assets/party_parrots_pixel_small.png)

에이전트 기반 개발 환경 및 운영 자산 관리 저장소  
Obsidian 기반 지식저장소: [Nodebase](https://github.com/PollyGotACracker/nodebase)

- 에이전트 팀의 규칙 및 페르소나 파일
- Discord 봇 설정 및 스크립트 파일
- 도구별 에이전트 설정 및 스킬 연동 문서
- 공용 스킬 파일

## Agent

| 에이전트   | 이름         | 역할                                                          |
| ---------- | ------------ | ------------------------------------------------------------- |
| assistant  | buddy(버디)  | 기본 작업: 독립적인 웹 서치, 파일 변경 등                     |
| director   | rio(리오)    | 프로젝트 작업: 저장소 사전 조사, 판단 및 승인 조율, 전체 흐름 |
| researcher | nico(니코)   | 프로젝트 작업: 외부 조사, 비교, 계획 초안                     |
| worker     | jelly(젤리)  | 프로젝트 작업: 구현                                           |
| reviewer   | ricky(리키)  | 프로젝트 작업: 자료 및 주장 반증, 구현 및 문서 검증           |
| documenter | pepper(페퍼) | 프로젝트 작업: 기록, 지침 및 문서 작성, Archive 작업          |

각 에이전트의 역할과 persona는 .claude/agents/ 폴더를 참고한다.

### Agent 기본값 및 호출

기본 에이전트는 실행 경로에 따라 다음과 같이 설정된다.

- nestlab/: rio
- nestlab 외부 경로(nodebase 제외): buddy
- nestlab 하위 경로: buddy
- nodebase/: pepper

에이전트는 터미널에서 다음과 같이 호출할 수 있다.

```bash
# claude code
# claude agent <에이전트_이름>
claude agent rio

# worktree에서 작업 (단축 옵션 -w)
claude agent rio --worktree
# 특정 이름의 worktree에서 작업
claude agent rio -w <WORKTREE_이름>
```

```bash
# codex
# codex agent <에이전트_이름>
codex agent rio

# worktree에서 작업
codex agent rio --worktree
```

## Discord

### Agent

Discord 채널의 에이전트 봇 목록

| 에이전트   | 이름         | 역할                                          |
| ---------- | ------------ | --------------------------------------------- |
| assistant  | buddy(버디)  | 일회성 및 반복 알림 예약                      |
| director   | rio(리오)    | 대화 흐름 조정, 투표와 스레드 생성            |
| researcher | nico(니코)   | 외부 정보 조사, 최신 정보 확인                |
| worker     | jelly(젤리)  | 코드 조각, 글 초안, 정리, 계산 등 결과물 작성 |
| reviewer   | ricky(리키)  | 발언 확인, 인용 대조, 사실 검증               |
| documenter | pepper(페퍼) | 지식 저장소 조회, 기록, 삭제                  |

- [봇 권한 목록](docs/discord.md#봇-권한)

Discord 채널의 웹훅 봇 목록

| 이름       | 역할                                                    |
| ---------- | ------------------------------------------------------- |
| Hugo(휴고) | 디스코드 webhook 봇: 연결한 repository의 push 이벤트 알림 |

- [Github 웹훅 설정 방법](docs/discord-github-webhook.md)
- [추가: 긱뉴스 디스코드 봇](https://news.hada.io/discordbot)

## 사용 설정

- [저장소 전용 훅과 공용 훅](#저장소-전용-훅과-공용-훅)
- [전역 설정 설치](docs/setup.md#전역-설정-설치)
- [에이전트 연결](docs/setup.md#에이전트-연결)
- [스킬 연결](docs/setup.md#스킬-연결)
- [작업 선택과 단계 진행](docs/workflow.md)
- [터미널 테마 설치](docs/terminal-theme.md)
- [작업 상태표시줄 보기](docs/statusline.md)

### 저장소 전용 훅과 공용 훅

- `hooks/`: nestlab에서 Claude Code와 Codex가 전역 훅을 설치하거나 설치본을 직접 변경하는 요청을 차단한다.
  Codex에서는 `/hooks`에서 저장소 전용 훅을 확인하고 신뢰한다.
- `.agents-shared/hooks/`: 여러 저장소에서 사용할 공용 훅이다. [전역 설정 설치](docs/setup.md#전역-설정-설치) 시 복사본을 설치한다.
  공용 훅을 변경한 뒤에는 사용자가 터미널에서 직접 설치해야 전역에 반영된다.

기존 `shared/` 경로로 연결한 스킬은 [스킬 연결](docs/setup.md#스킬-연결) 절차로 새 원본에 다시 연결한다.

## 환경별 연결

- Claude Code: [docs/claude-code.md](docs/claude-code.md)
- Codex: [docs/codex.md](docs/codex.md)
- Cursor: [docs/cursor.md](docs/cursor.md)
- Discord: [docs/discord.md](docs/discord.md)
  - GCP 배포: [docs/discord-gcp.md](docs/discord-gcp.md)
  - GCP 운영: [docs/discord-gcp-operations.md](docs/discord-gcp-operations.md)
  - 동작 명세: [docs/discord-spec.md](docs/discord-spec.md)
  - 디버그: [docs/discord-debug.md](docs/discord-debug.md)
- OpenClaw: [docs/openclaw.md](docs/openclaw.md)
- Hermes: [docs/hermes.md](docs/hermes.md)

### 추가 사용 CLI/MCP/Skill 목록

- [GitHub CLI(gh)](https://github.com/cli/cli)
- Claude/Codex Browser MCP
- Notion MCP
- [Anthropics/skills](https://github.com/anthropics/skills)
- [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail)
- [inkeep/open-knowledge-skills](https://github.com/inkeep/open-knowledge-skills)

## 폴더 구조

```text
./
├── .agent-logs/                   # 작업 관련 로그
│   ├── incident/                  # 사건 로그
│   ├── task/index.md              # 작업 색인
│   └── task/<작업-id>/             # 작업 문서(경과, 조사, 반증, 명세)
├── .agents-shared/                # 여러 저장소에서 사용하는 공용 파일
│   ├── hooks/                     # 전역 설치 대상 훅과 테스트
│   ├── settings/                  # Claude Code와 Codex 설정 원본
│   ├── skills/<skill>/SKILL.md    # 공용 스킬 원본
│   ├── templates/workflow/        # 작업 문서와 질문, 보고, 승인 요청 템플릿 원본
│   ├── terminal/                  # 터미널 테마와 실행 스크립트
│   └── tools/                     # 공용 실행 도구
├── .claude/                       # Claude Code 설정
│   ├── agents/<role>/
│   │   ├── AGENTS.md              # 에이전트별 지침
│   │   └── SOUL.md                # 에이전트별 성향
│   └── settings.json              # 기본 에이전트와 저장소 전용 훅
├── .codex/                        # Codex 설정
│   ├── agents/<name>.toml         # 에이전트별 설정
│   └── config.toml                # 승인 설정과 저장소 전용 훅
├── .github/                       # Github 저장소 설정 및 workflow
├── assets/                        # 저장소 에셋
├── discord/                       # Discord 봇
│   ├── bot/                       # 봇 스크립트
│   ├── prompts/                   # 봇 스크립트에 주입되는 프롬프트
│   ├── tests/                     # 봇 스크립트 테스트
│   └── config.example.json        # config.json 예시
├── docs/                          # 외부 공개 문서
├── hooks/                         # nestlab 전용 훅과 테스트
├── rules/                         # 현재 저장소의 상세 규칙 및 작업 명세
├── tools/                         # 현재 저장소의 실행 스크립트 도구
├── AGENTS.global.md               # 전역 지침
├── AGENTS.md                      # 현재 저장소 지침
├── CLAUDE.md                      # AGENTS.md를 읽는 Claude Code 진입점
└── README.md                      # 저장소 정보 문서
```
