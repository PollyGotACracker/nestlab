# 저장소 루트에서 불러오면 현재 Bash 또는 Zsh 세션에만 커맨드를 등록한다.
NESTLAB_CLI="$PWD/tools/nestlab/index.py"

# Git Bash에서는 Windows의 python을 우선 사용한다.
nestlab() {
  case "$(uname -s)" in
    MINGW*|MSYS*) python -B "$NESTLAB_CLI" "$@" ;;
    *) python3 -B "$NESTLAB_CLI" "$@" ;;
  esac
}
