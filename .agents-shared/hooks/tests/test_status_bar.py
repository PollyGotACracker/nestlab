"""두 CLI의 실제 표준 입출력과 임시 세션별 표시 결과를 검사한다."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "status_bar/index.py"


# 실제 사용자 세션 대신 임시 기록을 사용한다.
class StatusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / "sessions").mkdir()

    # 표준 입력으로 요청을 전달하고 실제 출력을 반환한다. 실행 중 점이 공백으로 바뀐 깜박임 단계는 ●로 통일한다.
    def invoke(self, rows, *args, bom=False, columns="", agent=""):
        body = "".join(json.dumps(row) + "\n" for row in rows)
        out = subprocess.check_output([sys.executable, "-B", SCRIPT, *args], env=self.env(columns, agent),
                                       input=body.encode("utf-8-sig" if bom else "utf-8")).decode()
        return re.sub(r"\033\[92m (?= )", "\033[92m●", out)

    # 사용자 환경의 Codex 기록 위치와 에이전트 지정을 임시 값으로 바꾼 환경 변수를 반환한다.
    def env(self, columns="", agent=""):
        return dict(os.environ, CODEX_HOME=str(self.home), ORCA_PANE_KEY="", COLUMNS=columns, NESTLAB_AGENT=agent,
                    NESTLAB_TOOL_VIEW=str(self.home / "expanded"))

    # Codex 상태 요청을 보내고 첫 행의 에이전트 표시를 반환한다.
    @staticmethod
    def agent_label(proc, thread_id):
        state = {"thread": {"id": thread_id, "usage": {"context": {}}}}
        params = {"uri": "ui://nestlab/footer", "_meta": {"com.openai/codex-statusline-state": state}}
        proc.stdin.write(json.dumps({"id": 1, "method": "resources/read", "params": params}) + "\n")
        proc.stdin.flush()
        tree = json.loads(json.loads(proc.stdout.readline())["result"]["contents"][0]["text"])
        return tree["children"][0]["children"][1]["children"][0]

    # 줄을 ANSI 색상 제어 문자와 앞뒤 공백을 제외한 글자로 반환한다.
    @staticmethod
    def plain(out):
        return [re.sub(r"\033\[[\d;]*m", "", line).strip() for line in out.splitlines()]

    # 실행 중인 호출만 점과 색상으로 표시하고, 중복 ID를 한 번만 세며 내장 도구는 이름 없이 횟수만 표시한다.
    def test_claude(self):
        path = self.home / "sample.jsonl"
        call = {"type": "tool_use", "name": "Read", "id": "a"}
        blocks = [call, call, dict(call, id="b"), dict(call, id="c", name="mcp__a__find")]
        rows = [{"type": "assistant", "message": {"content": blocks}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "c"}]}}]
        path.write_text("bad\n" + "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        data = {"agent": {"name": "buddy"}, "context_window": {"used_percentage": 70}, "transcript_path": str(path)}
        out = self.invoke([data], bom=True)
        self.assertIn("\033[93mCTX ███████░░░ 70%\033[0m", out)
        self.assertIn("\033[92m● Built-in 2\033[0m", out)
        self.assertEqual(self.plain(out), ["CTX ███████░░░ 70%  agent:buddy  ● Built-in 2"])
        (self.home / "expanded").touch()
        self.assertIn("\033[90m● a.find 1\033[0m", self.invoke([data]))
        (self.home / "expanded").unlink()
        empty = self.invoke([{}])
        self.assertEqual(self.plain(empty), ["CTX --%  agent:default"])

    # 컨텍스트, Subagent, 내장 도구 줄 뒤에 목록 유형 줄을 두고, 폭을 넘을 때만 유형 이름과 첫 항목을 함께 넘긴다.
    def test_categories(self):
        path = self.home / "sample.jsonl"
        calls = [("Skill", {"skill": "docs:format"}), ("Agent", {"subagent_type": "nico"}),
                 ("mcp__files__read", {}), ("mcp__files__list", {}), ("Grep", {}),
                 ("Read", {"file_path": "skills/review/SKILL.md"})]
        blocks = [{"type": "tool_use", "name": name, "input": args, "id": str(i)}
                  for i, (name, args) in enumerate(calls)]
        path.write_text(json.dumps({"type": "assistant", "message": {"content": blocks}}), encoding="utf-8")
        data = {"transcript_path": str(path)}
        first = "CTX --%  agent:default  Subagent  ● nico 1  ● Built-in 2"
        second = "Skill  ● format 1  MCP  ● files.list 1  ● files.read 1  Plugin  ● docs 1  Doc  ● review 1"
        self.assertEqual(self.plain(self.invoke([data])), [first, second])
        self.assertEqual(self.plain(self.invoke([data], columns="70")), [first, second[:54], second[56:]])

    # 유형 안에서는 최근에 호출한 항목을 앞에 두고 항목 수와 관계없이 모든 이름을 표시한다.
    def test_order(self):
        path = self.home / "sample.jsonl"
        names = ["a", "b", "c", "d", "e", "a"]
        blocks = [{"type": "tool_use", "name": "Skill", "input": {"skill": name}, "id": str(i)}
                  for i, name in enumerate(names)]
        path.write_text(json.dumps({"type": "assistant", "message": {"content": blocks}}), encoding="utf-8")
        out = self.plain(self.invoke([{"transcript_path": str(path)}]))[1]
        self.assertEqual(out, "Skill  ● a 2  ● e 1  ● d 1  ● c 1  ● b 1")

    # 대화 기록의 컨텍스트와 MCP 네임스페이스를 반영한다.
    def test_recorded_usage(self):
        path = self.home / "sample.jsonl"
        info = {"last_token_usage": {"total_tokens": 123}, "model_context_window": 1000}
        rows = [{"type": "event_msg", "payload": {"type": "token_count", "info": info}},
                {"type": "response_item", "payload": {"type": "function_call", "namespace": "mcp__files",
                                                     "name": "list", "call_id": "a"}}]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        out = self.invoke([{"transcript_path": str(path)}])
        self.assertEqual(self.plain(out), ["CTX █░░░░░░░░░ 12.3%  agent:default", "MCP  ● files.list 1"])

    # 결과를 기다리는 호출과 이번 요청에 열람한 스킬 문서는 초록색, 결과 도착이나 요청 종료 뒤에는 회색으로 표시한다.
    def test_turn_evidence(self):
        (self.home / "expanded").touch()
        path = self.home / "events.jsonl"
        call = {"type": "function_call", "namespace": "mcp__files", "name": "list", "call_id": "a"}
        item = {"type": "McpToolCall", "id": "a", "server": "files", "tool": "list", "pluginId": "drive@test"}
        command = {"type": "CommandExecution", "id": "b", "status": "completed",
                   "command": ["pwsh", "-Command", "Get-Content skills/shell/SKILL.md"]}
        started = {"type": "event_msg", "payload": {"type": "task_started"}}
        data = {"transcript_path": str(path)}

        def append(*rows):
            with path.open("a", encoding="utf-8") as stream:
                stream.write("".join(json.dumps(row) + "\n" for row in rows))
            return self.invoke([data])

        out = append(started, {"type": "response_item", "payload": call})
        self.assertIn("\033[92m● files.list 1\033[0m", out)
        out = append({"type": "event_msg", "payload": {"type": "item_completed", "item": item}},
                     {"type": "event_msg", "payload": {"type": "item_completed", "item": command}})
        self.assertIn("\033[90m● files.list 1\033[0m", out)
        self.assertIn("\033[90m● drive 1\033[0m", out)
        self.assertIn("\033[92m● shell 1\033[0m", out)
        out = append(started, {"type": "response_item", "payload": dict(call, call_id="c")},
                     {"type": "event_msg", "payload": {"type": "task_complete"}})
        self.assertIn("\033[90m● files.list 2\033[0m", out)
        self.assertIn("\033[90m● shell 1\033[0m", out)
        self.assertNotIn("\033[92m●", out)

    # 결과가 바로 돌아오는 Skill 호출은 요청이 끝날 때까지 초록색으로 표시하고, 다음 요청에서는 회색으로 표시한다.
    def test_skill_applied(self):
        (self.home / "expanded").touch()
        path = self.home / "skill.jsonl"
        rows = [{"type": "user", "message": {"content": "start"}},
                {"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "name": "Skill", "input": {"skill": "docs:format"}, "id": "a"}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a"}]}}]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        data = {"transcript_path": str(path)}
        out = self.invoke([data])
        self.assertIn("\033[92m● format 1\033[0m", out)
        self.assertIn("\033[92m● docs 1\033[0m", out)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"type": "assistant", "message": {"content": [], "stop_reason": "end_turn"}}) + "\n")
        self.assertIn("\033[90m● format 1\033[0m", self.invoke([data]))

    # 접힌 상태에서도 실패한 호출은 빨간색으로 표시하고 재시도에 성공하면 숨긴다.
    def test_failed_call(self):
        path = self.home / "sessions/rollout-test-one.jsonl"
        rows = []
        for key, error in (("a", True), ("b", False)):
            rows += [{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "mcp__files__list", "id": key}]}},
                     {"type": "user", "message": {"content": [
                         {"type": "tool_result", "tool_use_id": key, "is_error": error}]}}]
            path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            out = self.invoke([{"transcript_path": str(path)}])
            if error:
                self.assertIn("\033[91m● files.list 1\033[0m", out)
            else:
                self.assertEqual(self.plain(out), ["CTX --%  agent:default"])

        rows = [{"type": "response_item", "payload": {"type": "function_call", "call_id": "1", "name": "shell"}},
                {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "1",
                                                      "output": "Process exited with code 1\nOutput:"}}]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        params = {"uri": "ui://nestlab/footer", "_meta": {"com.openai/codex-statusline-state": {"thread": {"id": "one"}}}}
        reply = json.loads(self.invoke([{"id": 1, "method": "resources/read", "params": params}], "--codex"))
        node = json.loads(reply["result"]["contents"][0]["text"])["children"][0]["children"][-1]
        self.assertEqual(node["props"]["color"], "red")

    # 동일 프로세스에서 대화를 전환해도 도구 수와 에이전트 이름이 섞이지 않고 두 행의 UI 트리로 반환한다.
    def test_codex(self):
        (self.home / "expanded").touch()
        path = self.home / "sessions/rollout-test-one.jsonl"
        rows = [{"type": "session_meta", "payload": {"agent_role": "researcher"}},
                {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "patch", "call_id": "a"}},
                {"type": "response_item", "payload": {"type": "function_call", "namespace": "mcp__files",
                                                     "name": "list", "call_id": "b"}},
                {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "a"}}]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        requests = [{"id": 1, "method": "initialize"}, {"method": "notifications/initialized"},
                    {"id": 2, "method": "tools/list"}]
        for key, pct in [("one", 90), ("one", 90), ("two", 0)]:
            thread = {"id": key, "usage": {"context": {"used_percentage": pct}}}
            params = {"uri": "ui://nestlab/footer", "_meta": {"com.openai/codex-statusline-state": {"thread": thread}}}
            requests.append({"id": len(requests), "method": "resources/read", "params": params})
        replies = [json.loads(line)["result"] for line in self.invoke(requests, "--codex").splitlines()]
        self.assertEqual(replies[1]["tools"][0]["title"], "Nestlab 상태표시줄(Status Bar)")
        self.assertEqual(replies[1]["tools"][0]["_meta"]["openai/ui"]["entrypoints"][0]["type"], "statusline")
        trees = [json.loads(r["contents"][0]["text"]) for r in replies[2:]]
        self.assertEqual(trees[0]["type"], "col")
        first, again, second = [[row["children"] for row in tree["children"]] for tree in trees]
        self.assertEqual(first, again)

        def text(node):
            return "".join(child if isinstance(child, str) else text(child) for child in node["children"])

        self.assertEqual([[text(node) for node in row] for row in first],
                         [["CTX █████████░ 90%", "agent:nico", "Subagent", "-", "● Built-in 1"],
                          ["Skill", "-", "MCP", "● files.list 1", "Plugin", "-"]])
        self.assertEqual(first[0][0], {"type": "text", "props": {"color": "red"}, "children": ["CTX █████████░ 90%"]})
        self.assertEqual(first[0][1]["props"]["color"], "cyan")
        self.assertEqual(first[0][3]["props"]["color"], "#9299A3")
        self.assertEqual(first[0][4], {"type": "text", "props": {"color": "#9299A3"}, "children": ["● Built-in 1"]})
        self.assertEqual(first[1][3], {"type": "text", "props": {"color": "green"}, "children": ["● files.list 1"]})
        self.assertEqual([[text(node) for node in row] for row in second],
                         [["CTX ░░░░░░░░░░ 0%", "agent:default", "Subagent", "-"], ["Skill", "-", "MCP", "-", "Plugin", "-"]])

    # 대화 기록이 생기기 전에는 실행 환경 변수나 default를 표시하고, 기록에 성향 문서가 생기면 그 이름으로 바꾼다.
    def test_codex_agent(self):
        command = [sys.executable, "-B", "-u", str(SCRIPT), "--codex"]
        with subprocess.Popen(command, env=self.env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, encoding="utf-8") as proc:
            self.assertEqual(self.agent_label(proc, "new"), "agent:default")
            persona = {"type": "response_item", "payload": {"content": "# Persona\n\n---\ntitle: Buddy persona"}}
            rows = [{"type": "session_meta", "payload": {}}, persona]
            (self.home / "sessions/rollout-test-new.jsonl").write_text(
                "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            self.assertEqual(self.agent_label(proc, "new"), "agent:buddy")
        out = self.invoke([{"id": 1, "method": "resources/read", "params": {
            "uri": "ui://nestlab/footer", "_meta": {"com.openai/codex-statusline-state": {"thread": {"id": "none"}}}}}],
            "--codex", agent="nico")
        self.assertIn("agent:nico", out)


if __name__ == "__main__":
    unittest.main()
