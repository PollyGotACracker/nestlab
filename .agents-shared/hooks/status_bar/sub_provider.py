"""Codex의 하단 상태 요청을 현재 대화의 MCP UI 트리로 변환한다."""
import json
import os
import re
import sys

from sub_agents import discover_agents
from sub_paths import ROOT
from sub_role import codex_rollout, first_line, injected_agent
from sub_usage import Usage

# Codex 하단 글자 색상
TEXT_COLORS = {"success": "green", "warning": "yellow", "danger": "red", "secondary": "magenta",
               "idle": "#9299A3", "label": "cyan"}

# Codex 하단 상태 리소스
URI = "ui://nestlab/footer"
TOOL = {
    "name": "statusline", "title": "Nestlab 상태표시줄(Status Bar)", "description": "컨텍스트 및 도구 상태",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {"openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}},
}


# 화면의 대화가 바뀌면 이전 집계를 폐기한다.
class Footer:
    def __init__(self):
        self.thread_id = None
        self.path = ""
        self.agent = None
        self.usage = Usage()

    # 현재 대화에 해당하는 기록만 표시한다. 에이전트 이름은 하위 대화의 역할, 주입된 성향 문서, 실행 환경 변수 순으로
    # 찾고, 기록이 생성되기 전이나 성향 문서가 기록되기 전이면 다음 요청에서 다시 찾는다.
    def render(self, thread):
        key = thread.get("id", "")
        if key != self.thread_id:
            self.thread_id = key
            self.path = ""
            self.agent = None
            self.usage = Usage()
        if not self.path and re.fullmatch(r"[a-zA-Z0-9_-]+", key):
            self.path = codex_rollout(key)
        if not self.agent:
            name = (first_line(self.path).get("agent_role") or injected_agent(self.path)
                    or os.environ.get("NESTLAB_AGENT"))
            self.agent = discover_agents(ROOT).get(name, name)
        self.usage.read(self.path)
        context = thread.get("usage", {}).get("context", {})
        rows = [[{"type": "text", "props": {"color": TEXT_COLORS[color]}, "children": [value]} for color, value in line]
                for line in self.usage.lines(context, self.agent)]
        return {"type": "col", "props": {"gap": 0},
                "children": [{"type": "row", "props": {"gap": 2, "rowGap": 0, "wrap": "wrap"}, "children": row}
                             for row in rows]}

    # 상태 리소스 이외의 요청으로는 대화 기록을 조회하지 않는다.
    def respond(self, method, params):
        if method == "initialize":
            return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "nestlab_status", "version": "1.0"}}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [TOOL]}
        if method == "tools/call" and params.get("name") == TOOL["name"]:
            return {"content": [{"type": "text", "text": URI}]}
        if method == "resources/templates/list":
            return {"resourceTemplates": []}
        resource = {"uri": URI, "mimeType": "application/json"}
        if method == "resources/list":
            return {"resources": [dict(resource, name="footer")]}
        if method == "resources/read" and params.get("uri") == URI:
            state = params.get("_meta", {}).get("com.openai/codex-statusline-state", {})
            tree = self.render(state.get("thread", {}))
            return {"contents": [dict(resource, text=json.dumps(tree, ensure_ascii=False))]}
        raise KeyError(method)


# 표준 입출력으로 줄 단위 JSON-RPC 요청에 응답한다.
def serve():
    footer = Footer()
    for line in sys.stdin:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if "id" not in request:
                continue
            reply["id"] = request["id"]
            reply["result"] = footer.respond(request["method"], request.get("params", {}))
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        except (ValueError, TypeError, AttributeError, OSError):
            reply["error"] = {"code": -32602, "message": "Invalid parameters"}
        print(json.dumps(reply, ensure_ascii=False), flush=True)
    return 0
