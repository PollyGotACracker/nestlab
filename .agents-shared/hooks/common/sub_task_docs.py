"""작업 ID와 제목으로 요청한 문서만 생성하고 새 파일 경로를 반환한다."""
import re
from pathlib import Path

from sub_paths import TASK_REL
from sub_task_index import TASK, local, refresh_index, stamp_status

KINDS = ("status", "research", "refute", "implement")
TASK_ID = re.compile(TASK)


# 출력 경로를 먼저 검사하고 기존 문서를 유지한다. 경과 문서가 있으면 현재 작업으로 선택한다.
def create(root: Path, task: str, title: str, kinds: tuple[str, ...] = ("status",)) -> list[Path]:
    from sub_docs import template_text
    if not TASK_ID.fullmatch(task):
        raise ValueError("작업 ID는 YYYYMMDD-HHMMSS-kebab-case 형식이어야 합니다.")
    if not title.strip() or "\n" in title or "\r" in title:
        raise ValueError("제목은 비어 있지 않은 한 줄이어야 합니다.")
    if not kinds or any(kind not in KINDS for kind in kinds):
        raise ValueError(f"문서 종류는 {', '.join(KINDS)} 중에서 지정하십시오.")
    root = root.resolve()
    folder = local(root, root / TASK_REL / task)
    paths = [local(root, folder / f"{kind}.md") for kind in dict.fromkeys(kinds)]
    status = local(root, folder / "status.md")
    folder.mkdir(parents=True, exist_ok=True)
    created = []
    for path in paths:
        text = template_text(path.stem).replace("<작업-id>", task).replace("<작업명>", title.strip())
        if path.stem == "status":
            text = re.sub(r"(?m)^- 작업 단계:.*$", "- 작업 단계: 진행 중", text, count=1)
            text = stamp_status(path, text)
        elif path.stem == "research":
            text = text.replace("# 조사 문서: <조사 주제명>", f"# 조사 문서: {title.strip()}", 1)
        try:
            with path.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        except FileExistsError:
            continue
        created.append(path)
    if status.is_file():
        refresh_index(root, task, current=True)
    return created
