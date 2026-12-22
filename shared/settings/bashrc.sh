# >>> nestlab >>>
# nestlab 설치 도구가 관리하는 블록이다.
# claude agent <이름> [인자...]: claude --agent <이름> [인자...]로 실행한다.
# codex agent <이름> [인자...]: NESTLAB_AGENT=<이름>으로 codex [인자...]를 실행한다.
# claude는 첫 인자가 agent가 아니면 원래 커맨드에 그대로 전달한다.
# codex는 --no-daemon을 기본 부착하고 나머지 인자를 그대로 전달한다.
# 실행 중에는 claude[-이름], codex[-이름]을 터미널 제목으로 보내고, 종료하면 bash로 되돌린다.
# CLI가 자체 제목으로 덮어쓰지 않도록 두 CLI의 제목 갱신을 끈다.
nestlab_title() { printf '\e]0;%s\a' "$1"; }

# 경로와 브랜치, 실패한 직전 커맨드의 종료 코드를 입력 줄 위에 표시하고 탭 제목을 bash로 보낸다.
nestlab_prompt() {
  local status=$? branch
  nestlab_title bash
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
# 대화형 셸에만 한 번 연결한다. macOS 기본 bash 3.2는 배열 PROMPT_COMMAND를 지원하지 않아 문자열로 연결한다.
if [[ $- == *i* && $PROMPT_COMMAND != *nestlab_prompt* ]]; then
  PROMPT_COMMAND="nestlab_prompt${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
fi

claude() {
  local name=""
  if [ "$1" = "agent" ] && [ -n "$2" ]; then
    name="$2"
    shift 2
    set -- --agent "$name" "$@"
  fi
  nestlab_title "claude${name:+-$name}"
  CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1 command claude "$@"
  local code=$?
  nestlab_title bash
  return $code
}

codex() {
  local name=""
  if [ "$1" = "agent" ] && [ -n "$2" ]; then
    name="$2"
    shift 2
  fi
  local arg
  local default_args=(--no-daemon)
  for arg in "$@"; do
    if [ "$arg" = "--no-daemon" ]; then
      default_args=()
      break
    fi
  done
  default_args+=(-c 'tui.terminal_title=[]')
  nestlab_title "codex${name:+-$name}"
  if [ -n "$name" ]; then
    NESTLAB_AGENT="$name" command codex "${default_args[@]}" "$@"
  else
    command codex "${default_args[@]}" "$@"
  fi
  local code=$?
  nestlab_title bash
  return $code
}
# <<< nestlab <<<
