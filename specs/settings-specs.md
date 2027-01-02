---
title: 설정 명세
description: "nestlab 훅 설치 관리자가 적용하는 셸, Claude Code와 Codex 설정의 동작을 정의한다."
type: spec
created: 2026-12-31
modified: 2027-01-01
---

# 설정 명세

## 설치 범위

모든 프로젝트에서 셸 프롬프트와 에이전트 실행 환경을 함께 변경하려면 전역 전체 설치를 선택한다. 기존 권한과 셸 설정을 유지하려면 필요한 훅만 선택해 설치한다.

- 전역 전체 설치: 현재 사용자의 셸 프로필을 갱신한다. Claude Code와 Codex는 설정 폴더가 있는 도구에만 아래 설정을 적용한다.
- 전역 선택 설치: 모든 프로젝트에서 사용할 훅만 사용자 설정에 등록한다.
- 프로젝트 설치: 선택한 훅을 현재 프로젝트에만 등록한다.

## 기존 설정에 미치는 영향

### 전역 전체 설치와 재설치

- Claude Code: 기본 에이전트와 권한 모드를 설치값으로 변경한다. 기존 권한 목록에는 누락된 규칙만 추가한다.
- Codex: 응답 방식과 승인 정책을 설치값으로 변경한다. 기존 기능 설정과 상태표시줄 선택은 유지한다. 예를 들어 `features.hooks = false`이면 설치 후에도 훅이 비활성 상태다.
- 셸: 새 세션부터 nestlab 프롬프트를 사용한다. 재설치하면 nestlab이 등록한 부분만 갱신한다.

### 전역 설치 제거

설치 과정에서 바뀐 사용자 설정은 제거 후에도 설치 전 값으로 자동 복원되지 않는다. 이전 설정으로 돌아가려면 설치 전에 기존 값을 별도로 보관한다.

- Claude Code와 Codex: 설치값과 일치하는 항목은 사용자가 직접 지정한 값도 삭제할 수 있다. 설치 후 다른 값으로 변경한 개별 설정은 유지한다.
- 셸 프로필과 Codex 커맨드 규칙: nestlab이 관리하는 부분만 제거한다.

## 커맨드 권한

### 사용자 승인 기준

조회할 때마다 승인을 요청하는 불편을 줄이고 작업 손실을 예방하기 위해 [도구별 커맨드 목록](#도구별-커맨드-목록)에서 허용과 승인 요청을 구분한다. [훅](hook-specs.md)은 허용 목록에 있는 작업도 실행 대상과 역할별 쓰기 범위에 따라 제한한다.

- 파일 복원: 역할별 쓰기 범위 안에서 대상 경로가 명확한 `git restore`는 별도 승인 없이 허용한다. 경로가 불분명하면 승인을 요청한다.
- 브랜치 삭제: 병합된 브랜치의 `git branch -d`는 훅의 승인 대상에서 제외한다. 강제 삭제는 승인을 요청한다.
- 원격 변경: `git push`, `gh pr`의 PR 생성과 병합, 닫기 및 `gh api`의 변경 요청에는 사용자 승인이 필요하다.
- GitHub API: 기본 조회와 명시적인 `GET`, `HEAD` 요청은 허용한다. 필드나 본문을 전달할 때 조회 메서드를 생략하면 승인을 요청한다.
  Codex에서는 승인 규칙이 메서드를 식별하도록 `gh api` 바로 뒤에 `--method` 또는 `-X`와 변경 메서드를 지정한다.
- 원본 보호: 구현 담당자가 원본 checkout에서 실행하는 `git rm`, `git mv`, `git checkout --`는 차단한다.

### 도구별 적용 방식

| **판정**  | **Claude Code** | **Codex**   |
| --------- | --------------- | ----------- |
| 허용      | `allow`         | `allow`     |
| 승인 요청 | `ask`           | `prompt`    |
| 실행 금지 | `deny`          | `forbidden` |

- Claude Code: 일반 작업의 승인 요청을 줄이기 위해 `permissions.defaultMode`를 `bypassPermissions`로 변경한다. 별도 승인이 필요한 작업은 훅에서 판정한다.
- Codex: 기본 권한으로 실행할 수 없는 작업에 승인을 요청하도록 `approval_policy`를 `on-request`로 변경한다. 기존 자동 심사를 해제하기 위해 최상위 `approvals_reviewer`를 제거한다.

### 파일 접근 범위

- Claude Code: `permissions.blockReadsOutsideWorkingDirectories`와 `permissions.blockWritesOutsideWorkingDirectories`를 `true`로 지정해 작업 폴더 밖의 읽기와 쓰기를 제한한다. 두 도구의 설정 폴더와 운영체제의 임시 폴더를 작업 경로에 추가한다. 위키 폴더는 유효한 경로를 등록한 경우에만 추가한다.
- Claude Code의 도구 사용 보호 훅은 `permissions.deny`의 `Read(...)` 패턴으로 보안 문서를 식별한다. 보안 문서 접근과 사용자 설정 폴더 쓰기를 제한한다.
- Codex: `sandbox_mode`를 `workspace-write`로 변경해 프로젝트 밖의 쓰기와 기본 네트워크 접근을 제한한다. 테스트 파일을 생성할 수 있도록 `sandbox_workspace_write.writable_roots`에 운영체제의 임시 폴더를 추가한다. 제거 시 설치 관리자가 추가한 경로만 삭제한다.

### 운영체제별 샌드박스

- Claude Code: 셸 실행을 격리하기 위해 `sandbox.enabled`를 `true`로 지정한다. 네이티브 Windows에서는 이 항목을 생략하고 이전 설치의 `true` 값을 제거한다.
- Codex: 지원 환경에서 MXC를 우선 사용하도록 `features.prefer_mxc`가 없을 때만 `true`로 지정한다. Windows에서 MXC를 사용할 수 없을 때 적용할 `windows.sandbox`는 `elevated`로 설정한다.

## 에이전트와 응답

### Claude Code 세션

- 기본 에이전트: 역할을 지정하지 않은 세션은 비서가 담당하도록 `agent`를 `buddy`로 변경한다.
- 응답 언어: 전역 지침과 일치하도록 `language`를 `korean`으로 설정한다.
- 작성자 표시: 커밋과 PR의 자동 서명을 해제하도록 `attribution.commit`과 `attribution.pr`을 빈 문자열로 설정한다.
- 작업 위임: 하위 에이전트가 한 단계 더 위임할 수 있도록 `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`를 `"2"`로 지정한다.
- 작업 위치: 셸에서 폴더를 이동해도 프로젝트 기준 경로를 유지하도록 `CLAUDE_BASH_MAINTAIN_PROJECT_WORKING_DIR`을 `"1"`로 지정한다.
- 격리 작업: 현재 커밋을 기준으로 작업을 시작하도록 `worktree.baseRef`를 `head`로 설정한다.

### Codex 세션

- 말투: 에이전트별 페르소나와 중복되지 않도록 `personality`를 `none`으로 설정한다.
- 응답 분량: 작업 근거와 검증 결과를 상세히 설명하도록 `model_verbosity`를 `high`로 설정한다.
- 응답 언어: 저장소 지침을 읽기 전부터 한국어로 응답하도록 `developer_instructions`에 다음 문구를 지정한다.

```text
항상 한국어로 응답한다. 고유 용어와 코드는 원문을 유지한다.
```

다음 설정은 사용자가 값을 지정하지 않은 경우에만 추가한다.

- 훅 실행: 등록한 이벤트에서 훅을 실행하도록 `features.hooks`를 `true`로 설정한다.
- 선택지 표시: 기본 모드에서 선택지로 답할 수 있도록 `features.default_mode_request_user_input`을 `true`로 설정한다.
- 상태표시줄: 컨텍스트 사용률과 도구 호출 현황을 표시하도록 `tui.status_line_provider`에 `nestlab_status` 서버의 `statusline` 도구를 지정한다.

## 터미널 표시와 실행

### 셸 프롬프트

Bash, Zsh와 PowerShell에서 커맨드를 입력하기 전에 작업 위치와 직전 실행 결과를 확인할 수 있다.

- 첫째 줄: 현재 경로를 표시한다. Git 저장소에서는 브랜치명을 추가하고, HEAD가 분리된 경우 짧은 커밋 해시로 대체한다. 직전 커맨드가 실패하면 끝에 종료 코드를 표시한다.
- 둘째 줄: 입력 기호 `›`를 표시한다.

### Bash 에이전트 선택

- Claude Code: `claude agent NAME`을 `claude --agent NAME`으로 실행한다. 에이전트를 지정하지 않으면 원래 인자를 전달한다.
- Codex: `codex agent NAME`으로 실행하면 지침 로더와 상태표시줄이 같은 역할을 사용하도록 해당 프로세스의 `NESTLAB_AGENT`에 `NAME`을 지정한다. 나머지 인자는 그대로 전달한다.

Codex는 별도 프로세스에서 현재 셸의 에이전트 설정을 읽는다. 이를 위해 Bash 실행 함수는 실행 인자에 `--no-daemon`이 없을 때만 이 옵션을 추가한다.

### Bash 탭 제목

실행 중인 도구와 역할을 구분할 수 있도록 탭에 `claude` 또는 `codex`를 표시한다. 에이전트를 지정하면 하이픈 뒤에 이름을 추가한다. 종료 시 제목을 `bash`로 복원하고 CLI 종료 코드를 반환한다.

Bash가 지정한 제목을 유지하도록 각 CLI의 자동 제목 갱신을 해제한다.

- Claude Code: `CLAUDE_CODE_DISABLE_TERMINAL_TITLE`을 `1`로 지정한다.
- Codex: `tui.terminal_title`을 `[]`로 지정한다.

## 도구별 커맨드 목록

### Claude Code

[Claude Code 설정 원본](../.agents-shared/settings/claude/settings.example.json)의 `permissions`를 사용자 설정에 병합한다. `Bash`는 도구 전체를 가리키고, `Bash(...)`는 괄호 안의 커맨드 패턴을 지정한다. `deny`에는 Bash 규칙이 없다.

#### Claude Code 허용 (`allow`)

- 브랜치와 저장소 조회
  - `Bash(git branch)`
  - `Bash(git branch --show-current)`
  - `Bash(git branch --list *)`
  - `Bash(git status *)`
  - `Bash(git diff *)`
  - `Bash(git log *)`
  - `Bash(git show *)`
  - `Bash(git rev-parse *)`
  - `Bash(git blame *)`
  - `Bash(git ls-files *)`
  - `Bash(git grep *)`
  - `Bash(git describe *)`
- 셸 조회와 폴더 생성
  - `Bash(stat *)`
  - `Bash(date *)`
  - `Bash(wc *)`
  - `Bash(ls *)`
  - `Bash(mkdir *)`
- Bash 도구 전체
  - `Bash`
- 테스트와 문서 및 스킬 검사
  - `Bash(python -m unittest *)`
  - `Bash(python3 -m unittest *)`
  - `Bash(py -m unittest *)`
  - `Bash(python .agents-shared/hooks/tests/test_*.py)`
  - `Bash(python -B tools/tests/test_set_hooks.py)`
  - `Bash(python tools/document_validator/index.py)`
  - `Bash(python tools/skill_manager/index.py check)`
  - `Bash(python ../tools/document_validator/index.py)`
  - `Bash(python ../tools/skill_manager/index.py check)`
- Git 이력과 참조 조회
  - `Bash(git shortlog *)`
  - `Bash(git cat-file *)`
  - `Bash(git ls-tree *)`
  - `Bash(git rev-list *)`
  - `Bash(git merge-base *)`
  - `Bash(git show-ref *)`
  - `Bash(git for-each-ref *)`
  - `Bash(git name-rev *)`
  - `Bash(git reflog *)`
- 임시 저장 목록과 내용 조회
  - `Bash(git stash list *)`
  - `Bash(git stash show *)`
- 원격 저장소와 설정 조회
  - `Bash(git remote -v)`
  - `Bash(git remote show *)`
  - `Bash(git config --get *)`
  - `Bash(git config --list *)`

#### 승인 요청 (`ask`)

- 설정과 이력 변경
  - `Bash(git -c *)`
  - `Bash(git rebase *)`
  - `Bash(git revert *)`
  - `Bash(git cherry-pick *)`
  - `Bash(git commit --amend *)`
- 변경 폐기
  - `Bash(git reset --hard *)`
  - `Bash(git clean *)`
- 체크아웃
  - `Bash(git checkout -f *)`
  - `Bash(git checkout --force *)`
  - `Bash(git checkout -- *)`
  - `Bash(git checkout * -- *)`
  - `Bash(git checkout .)`
- 브랜치 전환
  - `Bash(git switch -f *)`
  - `Bash(git switch --force *)`
  - `Bash(git switch --discard-changes *)`
- 파일과 작업 트리 강제 삭제
  - `Bash(git rm -f *)`
  - `Bash(git rm --force *)`
  - `Bash(git worktree remove -f *)`
  - `Bash(git worktree remove --force *)`
- 복구 자료 정리
  - `Bash(git stash drop *)`
  - `Bash(git stash clear *)`
  - `Bash(git reflog expire *)`
  - `Bash(git reflog delete *)`
  - `Bash(git prune *)`
  - `Bash(git gc --prune*)`
- 이력 재작성
  - `Bash(git filter-branch *)`
  - `Bash(git filter-repo *)`
- 원격 반영
  - `Bash(git push)`
  - `Bash(git push *)`
- 브랜치 강제 삭제
  - `Bash(git branch -D *)`
  - `Bash(git branch --delete --force *)`
  - `Bash(git branch --force --delete *)`
  - `Bash(git branch --delete -f *)`
  - `Bash(git branch -d --force *)`
  - `Bash(git branch -d -f *)`
  - `Bash(git branch -f -d *)`
  - `Bash(git branch -df *)`
  - `Bash(git branch -fd *)`
- PR 생성, 병합과 닫기
  - `Bash(gh pr create *)`
  - `Bash(gh pr new *)`
  - `Bash(gh pr merge*)`
  - `Bash(gh pr close*)`

### Codex

[Codex 규칙 원본](../.agents-shared/settings/codex/rules/default.rules)으로 사용자 규칙 파일의 nestlab 관리 블록만 교체한다. 커맨드와 인자를 앞에서부터 순서대로 대조한다.

여러 규칙이 일치하면 `forbidden`(실행 금지), `prompt`(승인 요청), `allow`(허용) 순으로 적용한다. 기본 규칙에는 `forbidden` 항목이 없다. 일치하는 규칙이 없으면 권한 프로필을 따른다.

#### Codex 허용 (`allow`)

- Git 조회
  - `git status`
  - `git diff`
  - `git log`
  - `git show`
  - `git ls-files`
  - `git ls-tree`
- 파일 복원
  - `git restore`
- 셸 조회 및 검색
  - `rg`
  - `cat`
  - `ls`
  - `grep`
  - `head`
  - `tail`
  - `find`
  - `wc`
  - `date`
  - `sed -n`
- PowerShell 조회 및 출력
  - `Get-Content`
  - `Get-ChildItem`
  - `Get-Item`
  - `Select-String`
  - `Select-Object`
  - `Group-Object`
  - `Sort-Object`
  - `Measure-Object`
  - `Format-Table`
  - `Format-List`
  - `Out-String`
- 파일 이동, 복사와 폴더 생성
  - `mv`
  - `cp`
  - `mkdir`

#### Codex 승인 요청 (`prompt`)

- 설정과 이력 변경
  - `git -c`
  - `git rebase`
  - `git revert`
  - `git cherry-pick`
  - `git commit --amend`
- 변경 폐기
  - `git reset --hard`
  - `git clean`
- 체크아웃
  - `git checkout -f`
  - `git checkout --force`
  - `git checkout --`
  - `git checkout .`
- 브랜치 전환
  - `git switch -f`
  - `git switch --force`
  - `git switch --discard-changes`
- 파일과 작업 트리 강제 삭제
  - `git rm -f`
  - `git rm --force`
  - `git worktree remove -f`
  - `git worktree remove --force`
- 복구 자료 정리
  - `git stash drop`
  - `git stash clear`
  - `git reflog expire`
  - `git reflog delete`
  - `git prune`
  - `git gc --prune`
  - `git gc --prune=now`
- 이력 재작성
  - `git filter-branch`
  - `git filter-repo`
- 원격 반영
  - `git push`
- 브랜치 강제 삭제
  - `git branch -D`
  - `git branch --delete --force`
  - `git branch --force --delete`
  - `git branch --delete -f`
  - `git branch -d --force`
  - `git branch -d -f`
  - `git branch -f -d`
  - `git branch -df`
  - `git branch -fd`
- PR 생성, 병합과 닫기
  - `gh pr create`
  - `gh pr new`
  - `gh pr merge`
  - `gh pr close`
  - `gh api` 다음에 `-X` 또는 `--method`로 `POST`, `PUT`, `PATCH`, `DELETE` 중 하나를 지정한 커맨드
