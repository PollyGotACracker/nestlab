"""모델 이름에 따라 Claude Agent SDK나 Codex CLI로 질의하고, 결과를 SDK 메시지 형식으로 반환한다."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid
from contextlib import AsyncExitStack, asynccontextmanager, nullcontext
from dataclasses import replace
from pathlib import Path
from typing import Any, AsyncIterator

import uvicorn
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    ToolResultBlock,
    ToolUseBlock,
)
from claude_agent_sdk import query as claude_query
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

from config import ATTACHMENT_ROOT, CLAUDE_MODEL_PREFIX, CODEX_MODEL_PREFIX, REPOSITORY_ROOT, is_codex_model, log

# Codex 프로세스에 전달하지 않는 환경 변수의 접두사.
PRIVATE_ENV_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_OAUTH_TOKEN")
CODEX_PERMISSION_PROFILE = "discord"
# Codex가 봇의 MCP 서버에 접속할 때 쓰는 토큰의 환경 변수 이름.
MCP_TOKEN_ENV = "NESTLAB_DISCORD_MCP_TOKEN"


# 모델 이름의 접두사가 codex/이면 Codex CLI로, claude/이면 접두사를 제거해 Claude Agent SDK로 질의한다.
async def query(*, prompt: str, options: ClaudeAgentOptions) -> AsyncIterator[Any]:
    source = codex_query
    if not is_codex_model(options.model):
        source = claude_query
        options = replace(options, model=options.model.removeprefix(CLAUDE_MODEL_PREFIX))
    async for message in source(prompt=prompt, options=options):
        yield message


# 봇 프로세스의 MCP 서버를 이 컴퓨터에서만 접속할 수 있는 HTTP 주소로 연다.
# 서버 이름과 접속 토큰을 받아 서버별 주소를 반환하고, 블록이 끝나면 닫는다.
@asynccontextmanager
async def serve_tools(servers: dict[str, Any], token: str) -> AsyncIterator[dict[str, str]]:
    if not servers:
        yield {}
        return
    managers = {
        f"/{name}": StreamableHTTPSessionManager(app=server["instance"], json_response=True, stateless=True)
        for name, server in servers.items()
    }
    authorization = f"Bearer {token}".encode()

    # 토큰과 서버 이름이 맞는 요청만 MCP 서버에 전달한다.
    async def application(scope: Any, receive: Any, send: Any) -> None:
        manager = managers.get(scope["path"])
        allowed = hmac.compare_digest(dict(scope["headers"]).get(b"authorization", b""), authorization)
        if manager is None or not allowed:
            await send({"type": "http.response.start", "status": 404 if allowed else 401, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await manager.handle_request(scope, receive, send)

    # 봇의 종료 신호 처리를 바꾸지 않도록 uvicorn의 신호 처리를 제외한다.
    http = uvicorn.Server(uvicorn.Config(application, lifespan="off", log_level="warning", access_log=False))
    http.capture_signals = nullcontext
    async with AsyncExitStack() as stack:
        for manager in managers.values():
            await stack.enter_async_context(manager.run())
        with socket.create_server(("127.0.0.1", 0)) as listener:
            port = listener.getsockname()[1]
            serving = asyncio.create_task(http.serve(sockets=[listener]))
            try:
                yield {name: f"http://127.0.0.1:{port}/{name}" for name in servers}
            finally:
                http.should_exit = True
                await serving


# SDK 옵션을 codex exec 인자로 바꾼다. schema_path는 출력 형식 파일이며 없으면 None이다.
# tool_urls는 봇이 연 MCP 서버의 이름별 주소이다.
def codex_arguments(options: ClaudeAgentOptions, schema_path: str | None, tool_urls: dict[str, str]) -> list[str]:
    # 읽기는 시스템 최소 경로, 저장소 복제본, 첨부 폴더만 허용하고 쓰기와 네트워크는 허용하지 않는다.
    # TOML 값은 Windows의 codex.cmd를 거쳐도 유지되도록 작은따옴표로 쓴다.
    readable = f"{{':minimal'='read',':workspace_roots'='read','{ATTACHMENT_ROOT.as_posix()}'='read'}}"
    tools = options.tools if isinstance(options.tools, list) else []
    settings = [
        f"default_permissions='{CODEX_PERMISSION_PROFILE}'",
        f"permissions.{CODEX_PERMISSION_PROFILE}.filesystem={readable}",
        "approval_policy='never'",
        "shell_environment_policy.inherit='core'",
        "project_doc_max_bytes=0",
        f"web_search='{'live' if 'WebSearch' in tools else 'disabled'}'",
    ]
    if options.effort:
        settings.append(f"model_reasoning_effort='{options.effort}'")
    # 승인할 사람이 없는 실행이므로 봇이 연결한 도구는 승인 없이 호출한다.
    for name, url in tool_urls.items():
        settings += [
            f"mcp_servers.{name}.url='{url}'",
            f"mcp_servers.{name}.bearer_token_env_var='{MCP_TOKEN_ENV}'",
            f"mcp_servers.{name}.default_tools_approval_mode='approve'",
            f"mcp_servers.{name}.required=true",
        ]
    if sys.platform == "win32":
        settings.append("windows.sandbox='elevated'")

    # 사용자의 Codex 설정, 규칙, hook, 앱이 봇의 응답에 섞이지 않게 제외한다.
    arguments = [
        "exec", "--json", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules",
        "--no-subagents", "--disable", "hooks", "--disable", "apps", "--disable", "plugins",
        "--model", options.model.removeprefix(CODEX_MODEL_PREFIX), "--cd", str(REPOSITORY_ROOT),
    ]
    if "Read" not in tools:
        arguments += ["--disable", "shell_tool"]
    for setting in settings:
        arguments += ["-c", setting]
    if schema_path is not None:
        arguments += ["--output-schema", schema_path]
    return [*arguments, "-"]


# 시스템 프롬프트, Codex의 도구 사용법, 턴 프롬프트를 Codex 입력 하나로 결합한다.
def codex_input(prompt: str, options: ClaudeAgentOptions) -> str:
    system = options.system_prompt
    if isinstance(system, dict):
        system = system.get("append", "")
    # Codex는 MCP 도구를 도구 설명에 표시하지 않으므로 이름과 호출 방법을 알린다.
    tools = options.tools if isinstance(options.tools, list) else []
    names = [name for name in tools if name.startswith("mcp__")]
    guide = ""
    if names:
        guide += (
            "\n\nDiscord 전용 도구는 exec의 tools 객체에 다음 이름으로 있다. "
            f"ALL_TOOLS에서 설명과 입력 형식을 확인하고 호출한다: {', '.join(names)}"
        )
    if "Read" in tools:
        guide += "\n\n파일은 읽기 전용 셸로 검색하고 읽는다. Windows 셸에서는 파일을 UTF-8로 읽는다."
    return f"<instructions>\n{system or ''}{guide}\n</instructions>\n\n{prompt}"


# 완료된 Codex 항목을 도구 사용과 결과 블록으로 바꾼다. 도구 항목이 아니면 빈 목록이다.
def codex_tool_blocks(item: dict[str, Any]) -> list[Any]:
    content: Any = ""
    # 웹 페이지를 연 동작은 WebFetch, 그 밖의 검색 동작은 WebSearch로 구분한다.
    if item.get("type") == "web_search":
        action = item.get("action") or {}
        name = "WebFetch" if action.get("type") == "open_page" else "WebSearch"
        tool_input, failed = action, False
    elif item.get("type") == "command_execution":
        name = "Shell"
        tool_input, failed = {"command": item.get("command", "")}, item.get("status") != "completed"
    elif item.get("type") == "mcp_tool_call":
        name = f"mcp__{item.get('server', '')}__{item.get('tool', '')}"
        tool_input = item.get("arguments") or {}
        content = (item.get("result") or {}).get("content") or []
        failed = item.get("status") != "completed"
    else:
        return []

    # 같은 ID로 사용 블록과 결과 블록을 만든다.
    item_id = str(item.get("id", ""))
    return [
        ToolUseBlock(id=item_id, name=name, input=tool_input),
        ToolResultBlock(tool_use_id=item_id, content=content, is_error=failed),
    ]


# codex exec의 JSONL 출력을 SDK 메시지 목록으로 바꾼다. 실패 이벤트가 있거나 답이 없으면 RuntimeError다.
def parse_codex_events(output: str, model: str) -> list[Any]:
    # 이벤트마다 도구 기록, 마지막 답, 사용량, 오류를 수집한다.
    messages: list[Any] = []
    answer: str | None = None
    usage: dict[str, Any] | None = None
    error = ""
    for line in output.split("\n"):
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        kind = event.get("type")
        if kind == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                answer = item.get("text", "")
            blocks = codex_tool_blocks(item)
            if blocks:
                messages.append(AssistantMessage(content=blocks, model=model))
        elif kind == "turn.completed":
            usage = event.get("usage")
        elif kind == "turn.failed":
            raise RuntimeError(f"codex 실행 실패: {(event.get('error') or {}).get('message', '')}")
        elif kind == "error":
            error = event.get("message", "")

    # 완료 이벤트와 답이 모두 있을 때만 결과로 인정한다.
    if answer is None or usage is None:
        raise RuntimeError(f"codex 응답 없음: {error}")
    messages.append(ResultMessage(
        subtype="success", duration_ms=0, duration_api_ms=0, is_error=False, num_turns=1,
        session_id="", usage=usage, result=answer,
    ))
    return messages


# codex exec를 한 번 실행하고 결과를 SDK 메시지로 전달한다.
async def codex_query(*, prompt: str, options: ClaudeAgentOptions) -> AsyncIterator[Any]:
    # 실행 파일을 찾고 읽기 허용 폴더를 준비한다.
    executable = shutil.which("codex")
    if executable is None:
        raise RuntimeError("codex 실행 파일을 찾을 수 없습니다.")
    REPOSITORY_ROOT.mkdir(exist_ok=True)
    ATTACHMENT_ROOT.mkdir(exist_ok=True)
    token = uuid.uuid4().hex
    environment = {key: value for key, value in os.environ.items() if not key.startswith(PRIVATE_ENV_PREFIXES)}
    environment[MCP_TOKEN_ENV] = token

    with tempfile.TemporaryDirectory() as directory:
        async with serve_tools(options.mcp_servers or {}, token) as tool_urls:
            # 출력 형식이 있으면 파일로 전달한다. Codex는 객체마다 additionalProperties: false를 요구한다.
            schema_path = None
            if options.output_format:
                schema_file = Path(directory) / "schema.json"
                schema = {**options.output_format["schema"], "additionalProperties": False}
                schema_file.write_text(json.dumps(schema), encoding="utf-8")
                schema_path = str(schema_file)

            # 프롬프트를 표준 입력으로 전달하고 끝까지 기다린다. 중간에 취소되면 프로세스를 종료한다.
            process = await asyncio.create_subprocess_exec(
                executable, *codex_arguments(options, schema_path, tool_urls), env=environment,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await process.communicate(codex_input(prompt, options).encode("utf-8"))
            finally:
                if process.returncode is None:
                    # Windows의 codex.cmd는 자식 프로세스까지 함께 종료해야 한다.
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
                    else:
                        process.kill()

    # 출력에서 답을 읽는다. 실패하면 표준 오류의 끝부분을 로그로 남긴다.
    try:
        messages = parse_codex_events(stdout.decode("utf-8", "replace"), options.model)
    except (RuntimeError, ValueError):
        log.warning("codex cli stderr: %s", stderr.decode("utf-8", "replace").strip()[-2000:])
        raise
    for message in messages:
        yield message
