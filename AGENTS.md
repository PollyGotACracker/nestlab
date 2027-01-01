---
title: 저장소 공통 지침
description: "nestlab 저장소에서 작업할 때 준수해야 할 규칙을 정의한다."
type: instruction
created: 2026-11-17
modified: 2027-01-01
---

# 저장소 공통 지침

## Rules, Specs

제안, 계획과 작업 전에 해당 규칙과 명세를 읽고 적용할 항목을 정한다.

| **규칙명**            | **경로**                    | **적용 상황**               |
| --------------------- | --------------------------- | --------------------------- |
| 스크립트 작성 규칙    | `rules/script-rules.md`     | 스크립트와 훅 설계 및 작성  |
| Git 규칙              | `rules/git-rules.md`        | git 커밋, 푸시, PR          |
| 지침과 스킬 작성 규칙 | `rules/instrument-rules.md` | 지침과 스킬 파일 작업       |
| Hook 규칙             | `rules/hook-rules.md`       | 저장소 전용 및 공용 훅 작업 |
| Tool 규칙             | `rules/tool-rules.md`       | 저장소 전용 및 공용 툴 작업 |
| 실측 규칙             | `rules/measure-rules.md`    | 저장소 실측                 |
| Hook 명세             | `specs/hook-specs.md`       | 저장소 전용 및 공용 훅 작업 |
| Tool 명세             | `specs/tool-specs.md`       | 저장소 전용 및 공용 툴 작업 |

## 경로 규칙

아래 목록의 경로는 지정된 명칭으로 언급 및 작성한다.

| **명칭**            | **경로**                          |
| ------------------- | --------------------------------- |
| 전역 지침           | `AGENTS.global.md`                |
| Nestlab 저장소 지침 | `AGENTS.md`                       |
| 에이전트 지침       | `.claude/agents/<role>/AGENTS.md` |
| Persona 지침        | `.claude/agents/<role>/SOUL.md`   |

## 설계 규칙

- 외부 저장소에 영향을 주지 않는 nestlab 저장소 고유 지침은 이 문서에 둔다.
- 핵심 기능은 hook과 공용 모듈, 작업 절차 스킬과 템플릿, 설치와 연결 도구 및 설정, Discord 봇과 그 테스트이다.
- 기능을 제안하거나 구현하기 전에 대상 항목의 목적과 고정 구조를 확인한다.
- 제안과 계획, 구현 결과를 해당 규칙과 명세의 각 항목과 대조해 미충족 항목을 수정하고 재검사한다.
