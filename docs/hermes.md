---
title: Nestlab 설정 Hermes 연결
description: "공통 설치 뒤 Hermes에 nestlab 스킬을 연결하는 절차이다."
type: document
created: 2026-10-03
modified: 2026-12-28
---

# Hermes 연결

[공통 설치](setup.md)를 완료한 뒤 저장소 폴더에서 진행한다.

## 스킬

에이전트 profile을 생성하기 전에 `~/.hermes/config.yaml`에 추가한다.

```yaml
skills:
  external_dirs:
    - ~/.agents/skills
```

## 에이전트 profile

기본 profile의 `config.yaml`과 `.env`를 복사해 에이전트 profile을 생성한다.

```bash
# 에이전트 profile 생성
hermes profile create <역할> --clone
```

persona, 에이전트 지침, 전역 지침을 합쳐 에이전트 profile의 `SOUL.md`로 저장한다.

```bash
# SOUL.md 생성
cat ".agents-shared/agents/<역할>/SOUL.md" ".agents-shared/agents/<역할>/AGENTS.md" AGENTS.global.md > ~/.hermes/profiles/<역할>/SOUL.md
```

```bash
# profile 목록 확인
hermes profile list
```

- `<역할>`은 `.agents-shared/agents/` 아래 폴더 이름이다.
- 합친 세 파일 중 하나를 수정하면 두 번째 커맨드를 다시 실행한다.
- `--clone`은 기본 profile의 skill과 memory 파일도 복사한다.
  cf. [Hermes profiles](https://hermes-agent.nousresearch.com/docs/user-guide/profiles), [Hermes context files](https://hermes-agent.nousresearch.com/docs/user-guide/features/context-files)
