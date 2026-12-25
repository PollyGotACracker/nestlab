---
title: Nestlab 설정 Codex 연결
description: "공통 설치 뒤 Codex에 nestlab 지침, 스킬, hook을 연결하는 절차이다."
type: document
created: 2026-10-03
modified: 2026-12-25
---

# Codex 연결

[공통 설치](setup.md)를 완료한 뒤 저장소 폴더에서 진행한다.

## 전역 지침 연결

```bash
# 전역 지침 symlink를 생성한다
MSYS=winsymlinks:nativestrict ln -s "$(pwd -W 2>/dev/null || pwd)/AGENTS.global.md" ~/.codex/AGENTS.md
```

- `File exists`가 표시되면 기존 `~/.codex/AGENTS.md`를 확인해 삭제한 뒤 다시 실행한다.
- Windows에서 `Operation not permitted`가 표시되면 개발자 모드를 활성화하고 터미널을 새로 연다.
- 설치 뒤와 hook이 변경된 후에는 Codex에서 `/hooks`를 열어 nestlab hook을 신뢰한다.
