"""세션의 도구 호출과 결과를 집계하고 하단 표시 항목을 반환한다."""
from collections import Counter
import json
import math
import os
import re
from pathlib import Path

# 스킬 원본 읽기 경로
SKILL_PATH = re.compile(r"(?i)/([\w.-]+)/SKILL\.md\b")

# 둘째 줄에 항목 이름을 표시하는 유형과 표시 순서
LIST_KINDS = ("Skill", "MCP", "Plugin", "Doc")


# 명시된 호출 대상과 스킬 원본 경로에서 유형별 이름을 반환한다.
def targets(item, name):
    namespace = item.get("namespace")
    if isinstance(namespace, str) and namespace.startswith("mcp__"):
        name = f"{namespace}__{name}"
    args = item.get("arguments", item.get("input", {}))
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"cmd": args}
    if not isinstance(args, dict):
        args = {}
    if name == "Skill" or name == "skill":
        skill = args.get("skill") or args.get("name") or name
        if isinstance(skill, str):
            if ":" in skill:
                plugin, skill = skill.split(":", 1)
                yield "Plugin", plugin
            yield "Skill", skill
            return
    if name in ("Agent", "Task") or name.endswith("spawn_agent"):
        yield "Subagent", args.get("subagent_type") or args.get("agent_type") or args.get("name") or "default"
        return
    if name.startswith("mcp__"):
        server, _, tool = name[5:].partition("__")
        if server.startswith("plugin_"):
            yield "Plugin", server[7:].split("_", 1)[0]
        yield "MCP", f"{server}.{tool}" if tool else server
        return
    if name in ("Plugin", "plugin"):
        yield "Plugin", args.get("plugin") or args.get("name") or name
        return
    if name in ("Read", "exec_command", "exec", "Bash", "PowerShell", "shell_command"):
        command = args.get("file_path") or args.get("cmd") or args.get("command") or args.get("input")
        if isinstance(command, str):
            for line in command.replace("\\", "/").splitlines():
                if name == "Read" or re.search(r"(?i)\b(?:Get-Content|cat|type|read_text)\b", line):
                    for skill in dict.fromkeys(SKILL_PATH.findall(line)):
                        yield "Doc", skill
    yield "Built-in", name


# 터미널 제어 문자와 줄바꿈을 제외한 이름을 반환한다.
def label(value):
    return "".join(c for c in value if c.isprintable()).strip()


# 스킬 적용으로 보는 호출 유형. 결과가 바로 돌아오므로 호출한 요청이 끝날 때까지 실행 중으로 표시한다.
APPLIED_KINDS = {"Skill", "Doc"}


# 실행기가 기록한 오류 플래그와 종료 코드를 판별한다.
def failed(item):
    output = item.get("output")
    if isinstance(output, str):
        if re.search(r"(?m)^Process exited with code -?[1-9]\d*\s*$", output):
            return True
        if output.startswith("{"):
            try:
                output = json.loads(output)
            except ValueError:
                output = None
    result = output if isinstance(output, dict) else {}
    meta = result.get("metadata")
    return bool(item.get("is_error") or item.get("error") or item.get("status") in ("failed", "error")
                or item.get("exit_code") or item.get("exitCode") or result.get("isError")
                or (isinstance(meta, dict) and meta.get("exit_code")))


# 세션별로 호출 식별자, 결과 대기 상태와 이번 요청의 호출을 보관한다.
class Usage:
    def __init__(self):
        self.offset = 0
        self.calls = {}
        self.pending = set()
        self.errors = set()
        self.turn = set()
        self.finished = False
        self.tokens = self.window = 0

    # 추가된 기록만 읽는다. 작성 중인 마지막 줄은 다음 조회에서 다시 읽는다.
    def read(self, path):
        if not path:
            return
        try:
            with Path(path).open("rb") as stream:
                if stream.seek(0, 2) < self.offset:
                    self.offset = 0
                    self.calls.clear()
                    self.pending.clear()
                    self.errors.clear()
                    self.turn.clear()
                    self.finished = False
                    self.tokens = self.window = 0
                stream.seek(self.offset)
                for line in stream:
                    if line.endswith(b"\n"):
                        self.offset = stream.tell()
                    if not any(tag in line for tag in (b"tool_", b"_call", b"token_count", b"task_",
                                                       b"item_completed", b'"user"', b"end_turn")):
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(row, dict):
                        continue
                    if row.get("type") == "event_msg":
                        payload = row.get("payload") or {}
                        if not isinstance(payload, dict):
                            continue
                        if payload.get("type") == "task_started":
                            self.start_turn()
                        elif payload.get("type") in ("task_complete", "turn_aborted"):
                            self.finished = True
                        elif payload.get("type") == "item_completed":
                            self.completed(payload.get("item"))
                        elif payload.get("type") == "token_count":
                            info = payload.get("info") or {}
                            if info.get("model_context_window") and info.get("last_token_usage"):
                                self.tokens = info["last_token_usage"].get("total_tokens", 0)
                                self.window = info["model_context_window"]
                    elif row.get("type") == "response_item":
                        self.record(row.get("payload"))
                    elif row.get("type") in ("assistant", "user"):
                        msg = row.get("message")
                        if not isinstance(msg, dict):
                            continue
                        content = msg.get("content")
                        if (row["type"] == "user" and not row.get("isMeta") and not row.get("isCompactSummary")
                                and not row.get("sourceToolUseID") and not row.get("toolUseResult")
                                and (isinstance(content, str) or isinstance(content, list) and any(
                                    isinstance(b, dict) and b.get("type") == "text" for b in content)
                                    and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content))):
                            self.start_turn()
                        if row["type"] == "assistant" and msg.get("stop_reason") == "end_turn":
                            self.finished = True
                        if isinstance(content, list):
                            for block in content:
                                self.record(block)
        except OSError:
            return

    # 새 요청은 이전 요청의 대기 표시와 분리하고 세션 누계는 유지한다.
    def start_turn(self):
        self.pending.clear()
        self.errors.clear()
        self.turn.clear()
        self.finished = False

    # Codex 실행 결과의 서버, 도구, 플러그인 출처를 같은 호출 ID에 반영한다.
    def completed(self, item):
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            return
        key = item["id"]
        if failed(item):
            self.errors.add(key)
        if item.get("type") == "McpToolCall" and item.get("server") and item.get("tool"):
            entries = [("MCP", label(f"{item['server']}.{item['tool']}"))]
            plugin = item.get("pluginId")
            if isinstance(plugin, str) and plugin:
                entries.append(("Plugin", label(plugin.split("@", 1)[0])))
        elif item.get("type") == "CommandExecution":
            self.pending.discard(key)
            command = item.get("command")
            if not isinstance(command, list) or not command or not isinstance(command[-1], str):
                return
            entries = [entry for entry in targets({"input": {"cmd": command[-1]}}, "exec_command")
                       if entry[0] == "Doc"]
            if not entries:
                return
            entries += [entry for entry in self.calls.get(key, []) if entry[0] != "Doc"]
        else:
            return
        self.calls[key] = entries
        self.turn.add(key)
        self.pending.discard(key)

    # 호출 ID로 중복을 제외하고 결과가 도착한 호출을 대기 목록에서 제거한다.
    def record(self, item):
        if not isinstance(item, dict):
            return
        kind = item.get("type")
        key = item.get("call_id") or item.get("tool_use_id") or item.get("id")
        if not isinstance(key, str) or not isinstance(kind, str):
            return
        if kind.endswith(("_call_output", "tool_result")):
            self.pending.discard(key)
            if failed(item):
                self.errors.add(key)
            return
        if key in self.calls or not kind.endswith(("_call", "tool_use")):
            return
        name = item.get("name") or kind.removesuffix("_call")
        if not isinstance(name, str) or not label(name):
            return
        self.turn.add(key)
        self.calls[key] = [(kind, label(value)) for kind, value in targets(item, name)
                           if isinstance(value, str) and label(value)]
        if kind in ("tool_use", "server_tool_use", "function_call", "custom_tool_call"):
            self.pending.add(key)

    # 컨텍스트, 에이전트 이름, Subagent와 내장 도구 줄과 Skill, MCP, Plugin, Doc 줄을 (색상, 글자) 목록으로 반환한다.
    # 유형 이름과 에이전트 이름의 색상은 label이고, Doc은 열람 기록이 있을 때만 포함한다.
    def lines(self, context, agent):
        pct = context.get("used_percentage")
        if pct is None and self.window:
            pct = round(100 * self.tokens / self.window, 1)
        if isinstance(pct, (float, int)) and math.isfinite(pct):
            n = max(0, min(10, int(pct / 10)))
            ctx = ("danger" if pct >= 90 else "warning" if pct >= 70 else "success",
                   f"CTX {'█' * n}{'░' * (10 - n)} {pct:g}%")
        else:
            ctx = ("secondary", "CTX --%")
        applied = {key for key in self.turn if any(kind in APPLIED_KINDS for kind, _ in self.calls[key])}
        active = set() if self.finished else {entry for key in self.pending | applied for entry in self.calls[key]}
        total = Counter(entry for entries in self.calls.values() for entry in entries)

        # 같은 도구를 다시 호출하면 최근 호출의 오류 상태를 표시한다.
        latest = {entry: key for key, entries in self.calls.items() for entry in entries}
        errors = {entry for entry, key in latest.items() if key in self.errors}
        flag = os.environ.get("NESTLAB_TOOL_VIEW")
        expanded = flag and Path(flag).is_file()

        # 이름 앞에 점, 뒤에 세션 호출 횟수를 표시한다.
        def item(entries, text):
            text = f"● {text} {sum(total[entry] for entry in entries)}"
            if errors.intersection(entries):
                return ("danger", text)
            return ("success", text) if active.intersection(entries) else ("idle", text)

        # 접힌 상태에서는 실행 중인 항목과 오류만 표시한다.
        recent = {entry: index for index, entries in enumerate(self.calls.values()) for entry in entries}

        def group(kind):
            entries = sorted((entry for entry in recent if entry[0] == kind and
                              (expanded or entry in active or entry in errors)), key=recent.get, reverse=True)
            if not entries and not expanded:
                return []
            if not entries and kind == "Doc":
                return []
            return [("label", kind)] + ([item([entry], entry[1]) for entry in entries] or [("idle", "-")])

        first = [ctx, ("label", f"agent:{agent or 'default'}")] + group("Subagent")
        builtin = [entry for entry in recent if entry[0] == "Built-in"]
        if builtin and (expanded or active.intersection(builtin) or errors.intersection(builtin)):
            first.append(item(builtin, "Built-in"))
        second = [token for kind in LIST_KINDS for token in group(kind)]
        return [first, second] if second else [first]
