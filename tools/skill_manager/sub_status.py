"""공용 스킬 목록을 읽고 각 스킬의 정리할 항목을 찾는다."""
from __future__ import annotations

from pathlib import Path

from .sub_config import SOURCE
from sub_copy import MARKER
from sub_symlink import is_link, link_target


# 공용 skill 원본에서 SKILL.md가 있는 폴더를 skill로 읽는다.
def read_skills() -> list[Path]:
    if not SOURCE.is_dir():
        raise SystemExit(f"{SOURCE}가 없습니다.")
    return sorted(p for p in SOURCE.iterdir() if (p / "SKILL.md").is_file())


# 원본이 사라진 관리 사본과 이전 링크를 찾는다.
def stale_entries(folder: Path) -> list[Path]:
    if not folder.is_dir() or is_link(folder):
        return []
    result = []
    for entry in folder.iterdir():
        if (SOURCE / entry.name).exists():
            continue
        if link_target(entry) == SOURCE / entry.name or (not is_link(entry) and (entry / MARKER).is_file()):
            result.append(entry)
    return result
