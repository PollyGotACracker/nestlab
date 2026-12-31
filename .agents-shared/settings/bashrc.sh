# >>> nestlab >>>
nestlab_title() { printf '\e]0;%s\a' "$1"; }

# 경로와 브랜치, 실패한 직전 커맨드의 종료 코드를 입력 줄 위에 표시하고 탭 제목을 bash로 보낸다.
nestlab_prompt() {
  local status=$? branch key
  nestlab_title bash
  # 외부 커맨드인 cygpath는 폴더, PATH, 로캘이나 표시 경로가 바뀌었거나 직전 변환에 실패했을 때만 실행한다.
  key=$PWD:${PATH-}:${LC_ALL-}:${LC_CTYPE-}:${LANG-}
  if [ "$key:${NESTLAB_PATH-}" != "${NESTLAB_PATH_KEY-}" ]; then
    if NESTLAB_PATH=$(cygpath -w "$PWD" 2>/dev/null); then
      NESTLAB_PATH_KEY=$key:$NESTLAB_PATH
    else
      NESTLAB_PATH=$PWD NESTLAB_PATH_KEY=
    fi
  fi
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
