"""WorktreeCreate: 격리 worktree에 배정 시점의 미커밋 변경과 작업 문서를 전달한다."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "check_tool_use"))

from sub_prepare import prepare
from sub_worktree import git


# WorktreeCreate 입력으로 worktree를 생성하고 경로를 출력한다. 실패하면 1을 반환한다.
def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        data = json.load(sys.stdin)
        source = Path(git(Path(data["cwd"]), "rev-parse", "--show-toplevel")).resolve()
        name = data["name"]
        if not name or name in (".", "..") or Path(name).name != name or "/" in name or "\\" in name:
            raise ValueError("worktree 이름을 확인하십시오.")
        target = Path(tempfile.mkdtemp(prefix=f"nestlab-{name}-")).resolve()
        commit = prepare(source, target)
        git(source, "worktree", "add", "--detach", str(target), commit)
        print(target)
        return 0
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
