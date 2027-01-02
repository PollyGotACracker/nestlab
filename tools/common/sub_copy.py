"""스킬과 에이전트 폴더의 관리 사본을 검사하고 교체한다."""
from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

from sub_symlink import is_link, link_target, remove_link

MARKER = ".nestlab-copy"


# 상대 경로와 내용을 함께 비교하며 링크와 일반 파일 이외의 항목은 복사하지 않는다.
def digest(folder: Path) -> str:
    result = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if is_link(path) or not (path.is_dir() or path.is_file()):
            raise OSError(f"복사할 수 없는 항목: {path}")
        if path == folder / MARKER:
            continue
        result.update(path.relative_to(folder).as_posix().encode() + b"\0")
        result.update(b"D" if path.is_dir() else b"F" + hashlib.sha256(path.read_bytes()).digest())
    return result.hexdigest()


# 관리 표식과 현재 내용을 비교해 사용자 변경과 원본 변경을 구분한다.
def state(source: Path, dest: Path) -> str:
    target = link_target(dest)
    if target is not None:
        return "이전 링크" if target == source.resolve() else "충돌"
    if not dest.exists():
        return "없음"
    marker = dest / MARKER
    if not marker.is_file() or is_link(marker):
        return "충돌"
    current = digest(dest)
    if marker.read_text(encoding="utf-8") != current:
        return "충돌"
    if not source.is_dir():
        return "원본 없음"
    return "설치됨" if digest(source) == current else "갱신 필요"


# 같은 파일 시스템에서 새 사본을 준비하고 교체 실패 시 이전 항목을 복원한다.
def manage(source: Path, dest: Path, action: str) -> int:
    try:
        if any(is_link(parent) for parent in dest.parents):
            raise OSError("설치 경로의 상위 폴더가 링크입니다.")
        status = state(source, dest)
        if status == "충돌" or action == "check" or action == "install" and status == "설치됨":
            print(f"  {dest.name}: {status}")
        if status == "충돌":
            return 1
        if action == "check":
            return int(status != "설치됨")
        if action == "uninstall":
            if status == "이전 링크":
                remove_link(dest)
            elif status != "없음":
                shutil.rmtree(dest)
            print(f"  {dest.name}: {'없음' if status == '없음' else '제거 완료'}")
            return 0
        if status == "설치됨":
            return 0
        if not source.is_dir() or is_link(source) or (source / MARKER).exists():
            raise OSError(f"원본 폴더를 확인하십시오: {source}")
        expected = digest(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            new = Path(tmp) / "new"
            shutil.copytree(source, new, symlinks=True)
            if digest(new) != expected:
                raise OSError("복사 중 원본이 변경되었습니다.")
            (new / MARKER).write_text(expected, encoding="utf-8")
            old = Path(tmp) / "old"
            if status != "없음":
                dest.rename(old)
            try:
                new.rename(dest)
            except OSError:
                if status != "없음":
                    old.rename(dest)
                raise
            if status == "이전 링크":
                remove_link(old)
        print(f"  {dest.name}: 설치 완료")
        return 0
    except (OSError, UnicodeError) as error:
        print(f"  {dest.name} 처리 실패: {error}")
        return 1
