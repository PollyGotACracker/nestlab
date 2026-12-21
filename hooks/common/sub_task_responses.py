"""작업 단계와 응답 서식을 대조하고 구현 문서에서 구현 승인 본문을 생성한다."""
import re
from pathlib import Path

from sub_paths import TASK_REL
from sub_task_docs import STAGE_LINE


# 승인 요청은 승인 전의 현재 작업 단계와 템플릿 접두어를 대조한다.
def response_stage_gap(status: Path, form: str) -> str | None:
    match = STAGE_LINE.search(status.read_text(encoding="utf-8-sig"))
    stage = match[1].strip() if match else ""
    prefix = {"계획": "plan", "구현": "implement", "완료": "complete"}.get(stage)
    if form.startswith("common-") or (prefix and form.startswith(prefix + "-")):
        return None
    return f"현재 작업 단계({stage})에서 사용할 수 없는 응답 템플릿입니다: {form}"


# 구현 승인 요청에 표시하는 구현 문서 구현안 항목의 칸이다. 제목 아래 목록 줄로 쓴다.
LIST_FIELDS = ("요구사항", "목표")


# 경과 문서 경로로 구현 승인 요청 응답 본문을 생성한다. 작업 문서 링크와 구현안 목록 절만 쓴다.
def approval_text(status: Path) -> str:
    folder = status.parent
    title = re.search(r"(?m)^# (.+)$", status.read_text(encoding="utf-8"))[1].strip()
    rel = f"{TASK_REL}/{folder.name}"
    out = ["[plan: implement]", "", "# 구현 승인 요청", "", "## 작업 문서", ""]
    out += [f"- [{title} {name}]({rel}/{file})" for name, file in
            (("경과 문서", "status.md"), ("구현 문서", "spec.md"), ("조사 문서", "research.md"), ("반증 문서", "refute.md"))
            if (folder / file).is_file()]
    return "\n".join(out + ["", *approval_items((folder / "spec.md").read_text(encoding="utf-8"))]) + "\n"


# 구현 문서 본문으로 구현 승인 요청의 `## 구현안 목록` 절 줄 목록을 생성한다. 구현안의 번호와 이름, 요구사항, 목표 원문만 쓴다.
def approval_items(spec: str) -> list[str]:
    from sub_docs import section, strip_comments
    from sub_spec import blocks, text_of
    out = ["## 구현안 목록"]

    # 구현안 항목마다 제목과 표시 칸을 원문 그대로 옮긴다.
    body = strip_comments(section(spec.replace("\r\n", "\n"), "구현안 목록"))
    for number, block in blocks(body):
        if number is None:
            continue
        out += ["", block.split("\n", 1)[0].strip()]
        listed = [f"- {name}: {value}" for name in LIST_FIELDS
                  if (value := " ".join(text_of(block, name).removeprefix("- ").split()))]
        out += ["", *listed] if listed else []
    return out
