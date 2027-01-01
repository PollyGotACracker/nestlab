"""공용 스킬 원본의 연결만 해제한다."""
from __future__ import annotations

from pathlib import Path

from .sub_config import LINK_DIRS, SOURCE
from sub_symlink import link_target, remove_link
from .sub_status import entry_state, read_skills


# 공용 skill 원본을 가리키는 링크인지 확인한다.
# 원본이 없어진 링크도 포함한다.
def is_shared_link(entry: Path) -> bool:
    target = link_target(entry)
    return target is not None and target.parent == SOURCE


# 지정한 위치에서 선택한 스킬의 링크를 해제하고 이름을 생략하면 전체를 처리한다.
# 실제 폴더와 다른 원본의 링크는 보존하며, 충돌이나 실패가 있으면 1을, 없으면 0을 반환한다.
def unlink(path: Path | None = None, names: list[str] | None = None) -> int:
    # 스킬 목록을 읽고 충돌과 실패 수를 센다.
    skills = [s for s in read_skills() if not names or s.name in names]
    conflicts = 0
    failures = 0

    # 링크 폴더가 있는 곳만 처리한다.
    targets = LINK_DIRS if path is None else [("지정 위치", path, "스킬", [])]
    for label, folder, _, _ in targets:
        print(f"[{label}] {folder}")
        if not folder.is_dir():
            print("  폴더 없음")
            continue
        failed = set()

        # skill마다 상태에 맞게 링크를 지우고 충돌은 그대로 둔다.
        for skill in skills:
            dst = folder / skill.name
            state = entry_state(dst, skill)
            if state == "없음":
                print(f"  {skill.name:<20} 미연결")
            elif state.startswith("끊어진 링크") or is_shared_link(dst):
                try:
                    remove_link(dst)
                except OSError as exc:
                    failures += 1
                    failed.add(dst)
                    print(f"  {skill.name:<20} 제거 실패: {exc}")
                    continue
                print(f"  {skill.name:<20} 제거")
            else:
                conflicts += 1
                print(f"  {skill.name:<20} {state}. 그대로 둠")
        # skill 목록에 없는 이름이나 원본이 없어진 공용 스킬 링크를 지운다.
        # 위에서 제거에 실패한 링크는 다시 시도하지 않는다.
        if names:
            continue
        for entry in list(folder.iterdir()):
            if entry in failed or not is_shared_link(entry):
                continue
            try:
                remove_link(entry)
            except OSError as exc:
                failures += 1
                print(f"  {entry.name:<20} 제거 실패: {exc}")
                continue
            print(f"  {entry.name:<20} 제거 (공용 스킬 링크)")

    # 충돌과 실패 건수를 출력한다.
    print(f"\n충돌 {conflicts}건. 충돌 항목을 확인한 뒤 정리하십시오." if conflicts else "\n완료")
    if failures:
        print(f"실패 {failures}건")
    return 1 if conflicts or failures else 0
