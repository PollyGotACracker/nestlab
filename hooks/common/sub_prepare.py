"""원본 checkout의 변경분과 작업 문서로 격리 worktree의 기준 커밋을 준비한다."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

from sub_worktree import file_path, git

# 경로만 지정한 단일 worktree 생성 커맨드
WORKTREE_ADD = re.compile(r"""git\s+worktree\s+add\s+(?:--detach\s+)?("[^"]+"|'[^']+'|[^\s'"]+)""")


# worktree 절대 경로에 대응하는 준비 커밋 식별자
def snapshot_id(path: Path) -> str:
    key = os.path.normcase(str(path.resolve())).encode("utf-8")
    return hashlib.sha256(key).hexdigest()


# 원본 index와 HEAD를 유지한 채 작업 파일을 임시 index에 반영하고 기준 커밋 해시를 반환한다.
def prepare(source: Path, target: Path) -> str:
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError("빈 worktree 경로를 지정하십시오.")
    head = git(source, "rev-parse", "HEAD")
    paths = git(source, "diff", "--no-renames", "--name-only", "-z", head).split("\0")
    paths += git(source, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    safe = []
    for name in dict.fromkeys(filter(None, paths)):
        try:
            file_path(source, name)
        except ValueError:
            continue
        safe.append(name)

    # 변경 경로만 전달해 무시 대상과 보안 파일을 새 Git 객체로 저장하지 않는다.
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(folder) / "index"), GIT_LITERAL_PATHSPECS="1")
        for role in ("AUTHOR", "COMMITTER"):
            env[f"GIT_{role}_NAME"] = "nestlab"
            env[f"GIT_{role}_EMAIL"] = "nestlab@localhost"

        # 임시 index에서 실행한 Git 커맨드의 표준 출력을 반환한다.
        def run(*args: str, data: bytes | None = None) -> str:
            result = subprocess.run(["git", "-C", str(source), *args], input=data, env=env,
                                    capture_output=True, timeout=30)
            if result.returncode:
                raise ValueError(result.stderr.decode("utf-8", "replace").strip())
            return result.stdout.decode("utf-8").strip()

        run("read-tree", head)
        if safe:
            run("add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul",
                data="\0".join(safe).encode("utf-8"))
        return run("commit-tree", run("write-tree"), "-p", head, "-m", "worktree snapshot " + snapshot_id(target))


# Codex의 단일 생성 커맨드만 준비 커밋에서 시작하도록 바꾼다.
def prepared_command(data: dict) -> str | None:
    command = data["tool_input"].get("command", "").strip()
    match = WORKTREE_ADD.fullmatch(command)
    if not match or any(char in command for char in ";&|$<>%*?(){}\r\n" + chr(96)):
        return None
    name = match[1].strip("'\"")
    if name.startswith(("-", "~")):
        return None
    cwd = Path(data["cwd"]) / (data["tool_input"].get("workdir") or "")
    source = Path(git(cwd, "rev-parse", "--show-toplevel"))
    commit = prepare(source, cwd / name)
    return f"git worktree add --detach {match[1]} {commit}"
