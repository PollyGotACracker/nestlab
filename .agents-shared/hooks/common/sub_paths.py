"""하네스 코드가 쓰는 저장소 경로 상수를 한 곳에 정의한다.

입력: 없음
반환: 코드 루트와 저장소 루트 기준 폴더 및 파일 Path와 상대 경로 문자열 상수
한계: 폴더 구조가 바뀌면 이 파일만 수정한다. 사용자 홈의 Claude와 Codex 설정 폴더 이름도 여기에 둔다."""
from pathlib import Path

# 실행 중인 코드의 루트이다. 저장소에서 실행하면 저장소 루트이고, 설치본에서 실행하면 설치 폴더이다.
CODE_ROOT = Path(__file__).resolve().parents[3]
SHARED_NAME = ".agents-shared"
# 설치본에만 있는 파일이며 원본 저장소의 절대 경로를 저장한다.
REPO_FILE = CODE_ROOT / "repo-root"
ROOT = Path(REPO_FILE.read_text(encoding="utf-8").strip()) if REPO_FILE.is_file() else CODE_ROOT

# 코드와 함께 설치하는 폴더와 파일이다.
TEMPLATE_DIR = CODE_ROOT / SHARED_NAME / "templates" / "workflow"
INDEX_TEMPLATE = TEMPLATE_DIR / "log-index.md"
TOOLS_DIR = CODE_ROOT / "tools"
NESTLAB_CLI = TOOLS_DIR / "nestlab" / "index.py"
SHARED_TOOLS_DIR = CODE_ROOT / SHARED_NAME / "tools"
CLAUDE_SETTINGS_EXAMPLE = CODE_ROOT / SHARED_NAME / "settings" / "claude" / "settings.example.json"
CODEX_RULES = CODE_ROOT / SHARED_NAME / "settings" / "codex" / "rules" / "default.rules"
CREATE_TASK_DOCS = SHARED_TOOLS_DIR / "task_document_generator" / "index.py"
CREATE_TASK_RESPONSES = SHARED_TOOLS_DIR / "task_response_generator" / "index.py"
SELECT_CURRENT_TASK = SHARED_TOOLS_DIR / "task_selector" / "index.py"

# 저장소 안 폴더와 파일이다.
SHARED_DIR = ROOT / SHARED_NAME
SKILL_DIR = SHARED_DIR / "skills"
SETTINGS_DIR = SHARED_DIR / "settings"
AGENT_DIR = ROOT / ".claude" / "agents"
LOG_DIR = ROOT / ".agent-logs"
INCIDENT_DIR = LOG_DIR / "incident"
LOCAL_SETTINGS = SETTINGS_DIR / "wiki-root"
# 훅 설치 관리자가 예시 파일에서 생성하는 설정 원본이다.
GENERATED_SETTINGS = (SETTINGS_DIR / "claude" / "settings.json", SETTINGS_DIR / "codex" / "config.toml")
WIKI_SKILL = SKILL_DIR / "wiki" / "SKILL.md"
MANAGE_WORKTREE = SHARED_DIR / "tools" / "task_worktree_manager" / "index.py"

# 저장소 루트 기준 상대 경로 문자열이다. 정규식과 안내 문구, glob에 쓴다.
HOOK_REL = f"{SHARED_NAME}/hooks"
TOOL_REL = f"{SHARED_NAME}/tools"
RULE_DOCS = ((("hooks/", HOOK_REL + "/"), "rules/hook-rules.md"), (("tools/", TOOL_REL + "/"), "rules/tool-rules.md"))
TASK_REL = ".agent-logs/task"
TASK_INDEX_REL = TASK_REL + "/index.md"
INCIDENT_REL = ".agent-logs/incident"
SKILL_REL = f"{SHARED_NAME}/skills"
SKILL_GLOB = f"{SKILL_REL}/*/SKILL.md"
TEMPLATE_GLOB = f"{SHARED_NAME}/templates/workflow/*.md"
AGENT_REL = ".claude/agents"

# 사용자 홈의 Claude Code, Codex 설정 폴더 이름이다.
CLAUDE_HOME_NAME = ".claude"
CODEX_HOME_NAME = ".codex"
BUNDLE = Path(".local") / "share" / "nestlab"
