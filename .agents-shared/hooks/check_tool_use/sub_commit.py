"""Git 커밋 입력에서 AI 서명과 세션 링크를 검사한다.

입력: 셸 커맨드 원문과 PowerShell 여부
반환: 차단 사유 또는 None
한계: 셸에서 직접 판별할 수 있는 Git 호출만 검사한다.
"""
from __future__ import annotations

import re
import unicodedata

from sub_write import GIT, HERE_STRING, HEREDOC, git_calls

# 커밋 입력과 부가 항목의 값
COMMIT = re.compile(GIT + r"commit(?:-tree)?(?= |$)")
AGENT = re.compile(r"(?<![a-z0-9])(?:claude(?:[\s_-]*(?:code|opus|sonnet|haiku|fable|ai|bot|assistant|agent|cli)|(?=\s*(?:[<@\[\d(.]|-(?![a-z])|$)))"
                   r"|codex|chatgpt|anthropic|openai|gemini|(?:github[\s_-]*)?copilot)(?![a-z])|클로드|코덱스|챗지피티|제미나이|코파일럿", re.I)
BOT_EMAIL = re.compile(r"\bnoreply@(?:anthropic|openai)\.com\b", re.I)
# 작성자를 지정하는 환경 변수 대입
IDENTITY = re.compile(r"GIT_(?:AUTHOR|COMMITTER)_(?:NAME|EMAIL)=(.*)", re.S)
EMAIL = re.compile(r"<?[\w.+-]+@[\w.-]+>?")
CO_AUTHOR = re.compile(r"(?:co[- _]?)?author(?:ed)?(?:[- _]?by)?\s*[:=]", re.I)
MODEL_SUFFIX = re.compile(r"(?:[\s._()+/!0-9-]|v(?=\d)|GPT|Opus|Sonnet|Haiku|Fable|Pro|Flash|Code|CLI|AI|Agent|Assistant|Bot)*", re.I)
CREDIT = re.compile(r"(?:co[- _]?author(?:ed)?(?:[- _]?by)?|[\w-]+[- ]by|author|"
                    r"(?:generated|written|created|assisted)[- ](?:with|using)|(?:ai[- ])?(?:agent|model)|ai)(?:\s*[:=]\s*|\s+)(.+)", re.I)
SESSION = re.compile(r"^(?:claude|codex|chatgpt|openai)[- _]?session(?:[- _]?(?:id|url))?\s*[:=]"
                     r"|^session(?:[- _]?(?:id|url))?\s*[:=]\s*(?:session_|[0-9a-f]{8}-)"
                     r"|(?:claude\.ai/(?:code|chat|share)|chatgpt\.com/(?:codex/(?:tasks?|cloud)|c|share))/\S+", re.I)
MESSAGE_OPTIONS = {"-m", "--message", "-F", "--file", "--trailer", "-C", "-c", "--reuse-message", "--reedit-message",
                   "-t", "--template", "--author", "--date", "--cleanup", "--fixup", "--squash", "--pathspec-from-file"}
DENY_CREDIT = "커밋 메시지에서 AI 작성자, 생성 도구 서명과 세션 정보를 제거하십시오."
DENY_INPUT = "커밋 메시지를 실행 전에 검사할 수 없습니다. -m 또는 인용한 heredoc으로 메시지 전체를 지정하십시오."


# 자동 서명 주소를 먼저 검사하고 사람의 이메일은 이름에서 제외한다.
def agent_value(value: str, signature_only: bool = False) -> bool:
    if BOT_EMAIL.search(value):
        return True
    name = EMAIL.sub("", value).strip()
    name = re.sub(r"(?<=\b[a-z])[ ._-]+(?=[a-z]\b)", "", name, flags=re.I)
    if not signature_only:
        return bool(AGENT.search(name))
    # 설명 문장과 구분하기 위해 링크 표시를 제거한 뒤 도구 이름과 모델 표기 전체를 대조한다.
    name = re.sub(r"\[([^]]+)\]\(https?://[^)]+\)", r"\1", name).strip(" *[]")
    agent = AGENT.match(name)
    return bool(agent and MODEL_SUFFIX.fullmatch(name[agent.end():]))


# 일반 설명은 허용하고 AI 서명 값이나 세션 정보가 있는 줄을 판정한다. 작성자 항목 외에는 값 전체가 AI 이름일 때만 서명으로 본다.
def attribution(message: str, trailer: bool = False) -> bool:
    text = unicodedata.normalize("NFKC", message)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = re.sub(r"([:=])[ \t]*\r?\n[ \t]+", r"\1 ", text)
    for line in text.splitlines():
        line = line.strip().lstrip(" -*+>🤖[]")
        if SESSION.search(line):
            return True
        credit = CREDIT.match(line)
        if credit and agent_value(credit[1], not CO_AUTHOR.match(line)):
            return True
        if trailer and agent_value(re.split("[:=]", line, maxsplit=1)[-1], signature_only=True):
            return True
    return False


# 셸에서 실행할 Git 호출에 커밋 생성이 포함되면 True이다.
def is_commit(command: str) -> bool:
    return any(COMMIT.match(call) for call in git_calls(command))


# Git이 실행할 커밋의 메시지와 trailer를 검사하고, 값을 미리 정할 수 없으면 실행을 차단한다.
def commit_reason(command: str, powershell: bool) -> str | None:
    if not command or not is_commit(command):
        return None

    from sub_search import Command, base_name, git_command, parse, program, split_options

    # 셸이 메시지를 치환하지 않는 형식만 정적 문자열로 해석한다.
    source = HERE_STRING.sub(lambda m: m[1] + m[2].replace(m[1], "_") + m[1], command)
    if powershell:
        source = source.replace("`n", "\n").replace("`r", "\r")
    source = re.sub(r'"\$\(cat\s*' + HEREDOC.pattern + r'\s*\)"',
                    lambda m: "'" + m[0].partition("\n")[2].rsplit("\n", 2)[0].replace("'", "_") + "'" if m[1] else '"$"',
                    source, flags=re.S)
    found = False
    for call in parse(source, powershell):
        if not isinstance(call, Command):
            continue
        pos = program(call.words)
        if pos >= len(call.words) or base_name(call.words[pos].text) != "git":
            continue
        name, args, _ = git_command(call.words[pos + 1:])
        if name not in ("commit", "commit-tree"):
            continue
        found = True
        if any(agent_value(m[1]) for word in call.words[:pos] if (m := IDENTITY.fullmatch(word.text))):
            return DENY_CREDIT
        options, rest = split_options(args, MESSAGE_OPTIONS, {"--edit", "--dry-run", "--help", "--amend"})
        if len(args) == 1 and args[0].text in ("--help", "-h", "--dry-run"):
            continue
        # 변수가 Git 옵션으로 확장되면 메시지나 편집기 옵션이 추가될 수 있다.
        if any(word.text.startswith(("$", "@")) and not word.quoted for word in rest):
            return DENY_INPUT
        supplied = False
        for key, value in options:
            if key in ("-e", "--edit", "-C", "-c", "--reuse-message", "--reedit-message", "-t", "--template"):
                return DENY_INPUT
            if key == "--author" and value and agent_value(value.text):
                return DENY_CREDIT
            if not value or key not in ("-F", "--file", "-m", "--message", "--trailer"):
                continue
            text = value.text
            if key in ("-F", "--file"):
                body = HEREDOC.search(source, value.end or 0)
                if text != "-" or not body or not body[1] or source[value.end:body.start()].strip() or body["rest"].strip():
                    return DENY_INPUT
                text = body[0].partition("\n")[2].rpartition("\n")[0]
            elif "$" in text or "`" in text:
                raw = source[value.start:value.end]
                if not (raw.startswith("'") and raw.endswith("'") and raw.count("'") == 2):
                    return DENY_INPUT
            if attribution(text, key == "--trailer"):
                return DENY_CREDIT
            supplied |= key != "--trailer"
        if not supplied:
            return DENY_INPUT
    return None if found else DENY_INPUT
