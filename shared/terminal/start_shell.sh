# Bash 로그인 설정과 기존 CLI 함수를 유지한다.
source /etc/profile
for profile in ~/.bash_profile ~/.bash_login ~/.profile ~/.bashrc; do
  if [[ -r $profile ]]; then
    source "$profile"
    break
  fi
done
unset profile

# 대기 중에는 폴더 이름, 에이전트 CLI 실행 중에는 CLI 이름을 탭 제목으로 보낸다.
# CLI가 자체 제목으로 덮어쓰지 않도록 두 CLI의 제목 갱신을 끈다.
# `agent <이름>`으로 시작한 인자에서 "-이름" 꼴의 제목 접미사를 반환한다.
nestlab_agent_label() { [[ $1 == agent && -n $2 ]] && printf -- '-%s' "$2"; }
nestlab_title() { printf '\e]0;%s\a' "$1"; }
for cli in codex claude; do
  if declare -F "$cli" >/dev/null; then
    eval "$(declare -f "$cli" | sed "1s/^$cli /nestlab_base_$cli /")"
  else
    eval "nestlab_base_$cli() { command $cli \"\$@\"; }"
  fi
done
codex() {
  nestlab_title "codex$(nestlab_agent_label "$@")"
  if [[ $1 == agent && -n $2 ]]; then
    nestlab_base_codex agent "$2" -c 'tui.terminal_title=[]' "${@:3}"
  else
    nestlab_base_codex -c 'tui.terminal_title=[]' "$@"
  fi
  local code=$?
  nestlab_title "${PWD##*/}"
  return $code
}
claude() {
  nestlab_title "claude$(nestlab_agent_label "$@")"
  CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1 nestlab_base_claude "$@"
  local code=$?
  nestlab_title "${PWD##*/}"
  return $code
}

# 경로와 브랜치, 실패한 직전 커맨드의 종료 코드를 입력 줄 위에 표시한다.
nestlab_prompt() {
  local status=$? branch
  nestlab_title "${PWD##*/}"
  NESTLAB_PATH=$(cygpath -w "$PWD" 2>/dev/null) || NESTLAB_PATH=$PWD
  PS1='\n\[\e[1;33m\]${NESTLAB_PATH}\[\e[0m\]'
  if branch=$(git symbolic-ref --short -q HEAD 2>/dev/null || git rev-parse --short HEAD 2>/dev/null); then
    NESTLAB_BRANCH=$branch
    PS1+=' \[\e[36m\]git:${NESTLAB_BRANCH}\[\e[0m\]'
  fi
  if (( status )); then
    PS1+=" \[\e[31m\]exit:$status\[\e[0m\]"
  fi
  PS1+='\n› '
  return "$status"
}
# 배열 PROMPT_COMMAND를 지원하지 않는 macOS 기본 bash 3.2에서도 동작하도록 첫 항목 앞에 연결한다.
PROMPT_COMMAND="nestlab_prompt${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
case "$NESTLAB_START" in
  claude) unset NESTLAB_START; claude ;;
  codex) unset NESTLAB_START; codex ;;
  *) unset NESTLAB_START ;;
esac
