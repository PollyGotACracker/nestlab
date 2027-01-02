"""심볼릭 링크와 junction을 판별하고 삭제한다."""
from __future__ import annotations

import os
import sys
from pathlib import Path


# 링크(symlink 또는 junction)인지 확인한다.
def is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


# 링크가 가리키는 실제 경로를 반환한다.
# 링크가 아니면 None이다.
def link_target(path: Path) -> Path | None:
    if not is_link(path):
        return None
    return Path(os.path.realpath(path))


# 링크 자체만 지운다.
# 링크가 가리키던 대상에는 손대지 않는다.
def remove_link(path: Path) -> None:
    if sys.platform == "win32":
        os.rmdir(path)
    else:
        os.unlink(path)
