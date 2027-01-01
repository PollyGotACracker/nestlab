# 직전 종료 코드와 Git 정보를 갱신하고 셸의 경로 및 색상 서식으로 프롬프트를 표시한다.
nestlab_precmd() {
  local code=$? branch
  PROMPT=$'\n%B%F{yellow}%/%f%b'
  if branch=$(git symbolic-ref --short -q HEAD 2>/dev/null || git rev-parse --short HEAD 2>/dev/null); then
    typeset -g NESTLAB_BRANCH=${branch//\%/%%}
    if [[ -o promptsubst ]]; then
      PROMPT+=' %F{cyan}${NESTLAB_BRANCH}%f'
    else
      PROMPT+=" %F{cyan}${NESTLAB_BRANCH}%f"
    fi
  fi
  (( code )) && PROMPT+=" %F{red}exit:$code%f"
  PROMPT+=$'\n› '
}

if [[ -o interactive ]]; then
  autoload -Uz add-zsh-hook
  add-zsh-hook precmd nestlab_precmd
fi
