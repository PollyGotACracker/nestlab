#!/usr/bin/env python3
"""statusLine: 에이전트 이름을 표시하고 Orca에 상태 정보를 전달한다."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "show_statusline"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "common"))
from sub_usage import Usage

# Claude Code 하단 표시 색상
COLORS = {"success": "92", "warning": "93", "danger": "91", "secondary": "95", "idle": "90", "label": "36"}

# 터미널 폭에서 제외하는 칸 수. Claude Code 문서는 터미널보다 4칸 이상 좁게 출력하도록 안내한다.
WIDTH_MARGIN = 4

sys.stdin.reconfigure(encoding="utf-8-sig")
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")


# Orca에서 실행할 때 같은 상태 입력을 기존 스크립트에 전달한다.
def forward_orca(payload: str) -> None:
    # Orca 창이 아니거나 Windows가 아니거나 전달 스크립트가 없으면 건너뛴다.
    if not os.environ.get("ORCA_PANE_KEY"):
        return

    # 전달 스크립트 경로를 만들고 Windows가 아니거나 스크립트가 없으면 건너뛴다.
    hook = Path.home() / ".orca" / "agent-hooks" / "claude-statusline.cmd"
    if os.name != "nt" or not hook.is_file():
        return

    # 상태 입력을 전달 스크립트에 넘긴다. 실패는 무시한다.
    try:
        subprocess.run(
            [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(hook)],
            input=payload,
            encoding="utf-8",
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


# CLI별 하단 상태를 출력하고 Claude Code의 입력을 Orca에 전달한다.
def main() -> int:
    if sys.argv[1:] == ["--codex"]:
        from sub_provider import serve
        return serve()

    payload = sys.stdin.read()
    data = json.loads(payload)
    usage = Usage()
    usage.read(data.get("transcript_path"))
    columns = int(os.environ.get("COLUMNS") or 0)
    width = columns - WIDTH_MARGIN if columns > WIDTH_MARGIN else sys.maxsize
    lines = usage.lines(data.get("context_window") or {}, (data.get("agent") or {}).get("name"))
    print("\n".join(row for line in lines for row in render(line, width)), flush=True)
    forward_orca(payload)
    return 0


# 한 줄의 항목을 나열하고 폭을 넘을 때만 다음 줄로 넘긴다. 유형 이름은 첫 항목과 같은 줄에 둔다.
# 실행 중 항목의 점은 1초마다 공백과 번갈아 표시하고, 폭은 ANSI 색상 제어 문자를 제외한 글자 수로 계산한다.
def render(line, width):
    hidden = int(time.time()) % 2
    out, size = "", 0
    for (color, text), (_, following) in zip(line, line[1:] + [("", "")]):
        if hidden and color == "success" and text.startswith("●"):
            text = " " + text[1:]
        need = len(text) + (2 + len(following) if color == "label" else 0)
        if size and size + 2 + need > width:
            yield out
            out, size = "", 0
        if size:
            out, size = out + "  ", size + 2
        out += f"\033[{COLORS[color]}m{text}\033[0m"
        size += len(text)
    yield out


if __name__ == "__main__":
    raise SystemExit(main())
