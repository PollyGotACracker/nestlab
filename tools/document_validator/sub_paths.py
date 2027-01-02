"""백틱 토큰을 저장소 경로로 해석하고 존재 여부를 확인한다."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .sub_config import (
    FILE_EXT,
    LINE_SUFFIX,
    PATH_CHARS,
    REPO_EXTS,
    SKIP_DIRS,
)


# SKIP_DIRS를 뺀 저장소의 파일 및 폴더 이름을 소문자로 변환해 기록한다.
def build_name_index(root: Path) -> set[str]:
    names: set[str] = set()
    folders = [str(root)]
    while folders:
        # 권한이 없는 폴더는 건너뛴다. 심볼릭 링크인 폴더는 이름만 기록하고 안을 읽지 않는다.
        try:
            entries = [entry for entry in os.scandir(folders.pop()) if entry.name not in SKIP_DIRS]
        except OSError:
            continue
        names.update(entry.name.lower() for entry in entries)
        folders += [entry.path for entry in entries if entry.is_dir(follow_symlinks=False)]
    return names


# 중괄호 선택지(`{a,b}`)를 모든 조합의 패턴으로 펼친다.
def expand_braces(pattern: str) -> list[str]:
    # 중괄호가 없으면 그대로 반환한다.
    match = re.search(r"\{([^{}]*)\}", pattern)
    if not match:
        return [pattern]

    # 선택지마다 앞뒤를 이어 다시 펼친다.
    head, tail = pattern[: match.start()], pattern[match.end() :]
    results: list[str] = []
    for option in match.group(1).split(","):
        results.extend(expand_braces(head + option + tail))
    return results


# 구간에 비어 있지 않은 이름과 REPO_EXTS 확장자가 있는지 확인한다.
def has_repo_ext(segment: str) -> bool:
    match = FILE_EXT.search(segment)
    return bool(match) and match.start() > 0 and match.group(1).lower() in REPO_EXTS


# 정규화한 경로 후보를 반환한다.
# 토큰이 경로가 아니면 None이다.
# 슬래시 없는 이름은 저장소 파일 확장자가 있어야 한다.
# 슬래시 경로는 끝 슬래시, 저장소 파일 확장자, 저장소에 있는 첫 구간 중 하나가 있어야 한다.
def as_repo_path(token: str, names: set[str]) -> str | None:
    # 행 번호를 떼고 경로가 아닌 토큰을 걸러낸다.
    token = LINE_SUFFIX.sub("", token.strip())
    if not token or "<" in token or ">" in token or "$" in token:
        return None
    if token.startswith("~/") or "://" in token or not PATH_CHARS.match(token):
        return None

    # 슬래시 없는 이름은 저장소 파일 확장자로 판정한다.
    if "/" not in token:
        return token if has_repo_ext(token) else None
    if not re.search(r"[A-Za-z]", token):
        return None

    # 슬래시 경로는 끝 슬래시, 확장자, 상대 표기, 저장소의 첫 구간 중 하나로 판정한다.
    first = token.split("/", 1)[0]
    last = token.rstrip("/").rsplit("/", 1)[-1]
    if (
        token.endswith("/")
        or any(has_repo_ext(option) for option in expand_braces(last))
        or first in (".", "..")
        or first.lower() in names
    ):
        return token
    return None


# 생성 파일, 외부 저장소와 실행 환경의 경로는 로컬 파일만으로 존재 여부를 판정하지 않는다.
def runtime_reference(candidate: str, line: str, names: set[str]) -> bool:
    path = Path(candidate)
    if "/" not in candidate and f"log-{candidate}" in names:
        return True
    if re.fullmatch(r"(?:claude|codex)/[\w.-]+", candidate) and not has_repo_ext(path.name):
        return True
    if path.name in {"config.json", "config.yaml", "settings.json", "nestlab-terminal.json",
                      "reminders.json", "MEMORY.md"}:
        return True
    return candidate.endswith("/") and (path.name.startswith(".") or "브랜치" in line or "외부 저장소" in line)


# 패턴 하나가 저장소 루트나 문서 폴더 기준으로 있는지 확인한다.
def single_path_exists(pattern: str, base_dir: Path, names: set[str], root: Path) -> bool:
    pattern = pattern.rstrip("/") or pattern
    is_glob = any(c in pattern for c in "*?")
    if "/" not in pattern and not is_glob:
        # 슬래시 없는 파일 이름은 문서 옆이나 저장소 전체에서 찾는다.
        return (base_dir / pattern).exists() or pattern.lower() in names
    for base in (root, base_dir):
        if is_glob and not Path(pattern).anchor and any(base.glob(pattern)):
            return True
        if not is_glob and (base / pattern).exists():
            return True
    return False


# 경로 후보가 있는지 확인한다.
# 중괄호 선택지는 모두 있어야 하고 glob은 하나 이상 일치해야 한다.
def path_exists(candidate: str, base_dir: Path, names: set[str], root: Path) -> bool:
    return all(
        single_path_exists(pattern, base_dir, names, root)
        for pattern in expand_braces(candidate)
    )
