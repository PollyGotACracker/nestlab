#!/bin/sh
# macOS와 Linux에서 전용 편집기 프로필로 전체 창 터미널을 연다.
set -eu
editor=${1:-code}
case "$editor" in
  code|cursor) ;;
  *) echo "usage: sh open_terminal.sh [code|cursor]" >&2; exit 2 ;;
esac
root=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
profile="${XDG_CACHE_HOME:-$HOME/.cache}/nestlab-terminal-$editor"
mkdir -p "$profile/User"
if [ ! -e "$profile/User/settings.json" ]; then
  cp "$root/editor_profile.json" "$profile/User/settings.json"
fi
exec "$editor" --new-window --user-data-dir="$profile" --extensions-dir="$profile/extensions" --extensionDevelopmentPath="$root"
