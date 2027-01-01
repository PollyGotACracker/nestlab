"""편집 직전 현재 요청의 사전 보고와 파일 유형별 스킬 호출 결과를 검사한다."""
from pathlib import Path

from response_validator.sub_evidence import completed_calls
from status_bar.sub_usage import APPLIED_KINDS, targets
from sub_session import agent_transcript, read_session, turn

DOCUMENTS = {".md", ".mdx", ".rst", ".doc", ".docx", ".ppt", ".pptx"}
SCRIPTS = {".py", ".js", ".cjs", ".mjs", ".ts", ".sh", ".bash", ".zsh", ".ps1", ".cmd", ".bat"}


# 세션에 기록된 편집 준비 항목 중 누락된 항목만 안내한다.
REPORT = "편집 대상, 목적, 도구와 변경 내용을 중간 메시지로 알리십시오."
SKILLS = "편집 전에 다음 스킬을 호출하십시오: "


def preparation_reason(data: dict, paths: list[Path]) -> str | None:
    extensions = {path.suffix.lower() for path in paths}
    required = {skill for types, skill in ((DOCUMENTS, "nestlab-implement-doc"), (SCRIPTS, "nestlab-implement-script"))
                if extensions & types}
    if not required:
        return None
    entries = read_session(agent_transcript(data) or data.get("transcript_path") or "")
    request, _, current = turn(entries)
    if not request:
        return None

    # 서브에이전트의 작업 보고는 메인 세션에서 처리한다.
    reasons = []
    if not data.get("agent_id") and not any(
        e["role"] == "assistant" and e["text"].strip() and
        (e.get("phase") == "commentary" or e.get("channel") == "commentary") for e in current
    ):
        reasons.append(REPORT)
    for name, args, success, _, _, _ in completed_calls(current):
        if success and name:
            for kind, skill in targets({"input": args}, name):
                if kind in APPLIED_KINDS:
                    required.discard(skill)
    if required:
        reasons.append(SKILLS + ", ".join(sorted(required)))
    return "\n".join(reasons) or None
