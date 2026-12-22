# Bash 로그인 설정과 기존 CLI 함수를 유지한다.
source /etc/profile
for profile in ~/.bash_profile ~/.bash_login ~/.profile ~/.bashrc; do
  if [[ -r $profile ]]; then
    source "$profile"
    break
  fi
done
unset profile

# 설치된 ~/.bashrc 블록이 이전 버전이어도 저장소의 실행 함수, 탭 제목과 프롬프트를 적용한다.
source "${BASH_SOURCE[0]%/*}/../settings/bashrc.sh"

case "$NESTLAB_START" in
  claude) unset NESTLAB_START; claude ;;
  codex) unset NESTLAB_START; codex ;;
  *) unset NESTLAB_START ;;
esac
