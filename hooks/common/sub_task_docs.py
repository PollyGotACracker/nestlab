"""작업 문서를 생성하고 문서별 작성 단계를 판정한다."""
import re
from pathlib import Path

from sub_paths import TASK_REL

STAGES = {"plan": ("status", "research", "refute", "spec")}
DOCUMENT_STAGES = {"status": ("계획", "구현", "완료"),
                   "research": ("계획",), "refute": ("계획",), "spec": ("계획", "구현")}
TASK_ID = re.compile(r"\d{8}-\d{6}-[a-z0-9]+(?:-[a-z0-9]+)*")
STAGE_LINE = re.compile(r"(?m)^- 작업 단계:[ \t]*(.*)$")


# 문서의 작성 단계가 아니면 차단 사유를 반환한다.
def document_stage_reason(kind: str, stage: str | None) -> str | None:
    allowed = DOCUMENT_STAGES[kind]
    if stage in allowed:
        return None
    return f"작업 단계 [{stage or '미지정'}]에서는 {kind}.md를 쓸 수 없습니다. 허용 단계: {', '.join(allowed)}."


# 출력 경계를 확인하고 현재 단계에서 빠진 문서만 생성한다.
def create(root: Path, task: str, title: str, stage: str) -> list[Path]:
    from sub_docs import template_text
    if not TASK_ID.fullmatch(task):
        raise ValueError("작업 ID는 YYYYMMDD-HHMMSS-kebab-case 형식이어야 합니다.")
    if not title.strip() or "\n" in title or "\r" in title:
        raise ValueError("제목은 비어 있지 않은 한 줄이어야 합니다.")
    if stage not in STAGES:
        raise ValueError(f"단계는 {', '.join(STAGES)} 중 하나로 지정하십시오.")
    root = root.resolve()
    folder = root / TASK_REL / task
    paths = [folder / f"{kind}.md" for kind in STAGES[stage]]
    status = folder / "status.md"
    for path in [folder, status, *paths]:
        if not path.resolve().is_relative_to(root):
            raise ValueError("저장소 밖 출력 경로는 사용할 수 없습니다.")
    folder.mkdir(parents=True, exist_ok=True)
    created = []
    for path in paths:
        text = template_text(path.stem).replace("<작업-id>", task).replace("<작업명>", title.strip())
        if path.stem == "status":
            from sub_task_index import stamp_status
            text = STAGE_LINE.sub("- 작업 단계: 계획", text, count=1)
            text = stamp_status(path, text)
        elif path.stem == "research":
            text = text.replace("# 조사 문서: <조사 주제명>", f"# 조사 문서: {title.strip()}", 1)
        try:
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text + "\n")
        except FileExistsError:
            continue
        created.append(path)
    from sub_task_index import refresh_index
    refresh_index(root)
    refresh_index(root, task, current=True)
    return created
