"""규칙 열람 검사에 사용하는 저장소 경로를 정의한다."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / ".agents-shared" / "hooks"
RULE_DOCS = ((("hooks/", ".agents-shared/hooks/"), "rules/hook-rules.md"), (("tools/", ".agents-shared/tools/"), "rules/tool-rules.md"))
