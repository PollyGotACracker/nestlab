"""워크플로 문서의 계획, 구현, 완료 단계를 사용자 메시지와 director 응답 순서대로 진행해 hook과 응답 생성기의 단계 전환을 확인하는 흐름 시험."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS), str(HOOKS / "common"), str(HOOKS / "check_tool_use"), str(HOOKS.parent / "tools")]

import check_tool_use as tool_hook
import check_workflow_response as stop_hook
import record_workflow_stage as prompt_hook
import show_approval_request as display_hook
from create_task_responses import response_text
from sub_docs import measure_pending
from sub_form import body_of, form_gap
from sub_scope import unreviewed_items
from sub_task_docs import create

TASK = "20261219-120000-flow"
SOURCE = "https://example.com/a"
GOAL = "로그 줄을 같은 형식으로 기록한다."
# 빈 줄과 `#` 주석 줄이 있는 코드 블록을 포함한 구현 내용 입력 값이다.
IMPLEMENTATION = "`hooks/log.py` 수정\n\n  ```python\n  # 공용 형식\n  FORMAT = \"%(message)s\"\n  ```\n\n  모듈별 형식을 공용 형식으로 바꾼다."
# plan-confirmed 자리표시자별 입력 값이다. 표에 없는 자리표시자는 `값`을 넣는다.
CONFIRMED = {"<번호>": "1", "<이름>": "로그 형식 통일",
             "<구현안의 구체적 작업 내용>": IMPLEMENTATION,
             "<설계 자체의 제약 | 없음>": "없음", "<파일:행 | URL>": SOURCE, "<방법>": "원문 열람",
             "<외부 이슈의 조건과 영향 | 없음>": "없음", "<URL>": SOURCE, "<동적 테스트 대상과 방법 | 없음>": "없음",
             "<실측이 필요한 이유 | 없음>": "없음", "<제외하거나 별도 논의할 내용 | 없음>": "없음"}
# director가 구현 승인 요청 전에 채우는 구현 문서 작업 계획부터 재검증 요청까지의 본문이다.
WORK_PLAN = f"""## 작업 계획

### 배정 범위

- worker: 로그 모듈 수정 (구현안 1)

### 조회 대상

- .agents-shared/hooks/check_tool_use.py: 1-10, 진입점 설명

### 변경 대상

- .agents-shared/hooks/check_tool_use.py: 로그 함수 교체 (구현안 1)

### 생성 대상

- 없음

### 문서 갱신 대상

- docs/workflow.md: "검색어와 일치 없음"(검색어: 로그 형식) (구현안 1)

## 검증 계획

- 실행 위치: 저장소 루트
- 검증 커맨드
  - `python -m unittest`: 구현안 1
- 실제 검증: 로그 한 줄 출력 확인 (확인 수단 출처: {SOURCE})

### 잠재적 위험

- 없음

### 진행 순서

1. 로그 모듈 수정 (담당: worker)
2. 결과물 검증 (담당: reviewer)

### 작업 기준 자료

- 로그 형식:
  - 출처: {SOURCE}
  - 조사 결과:
    - 한 줄 형식

## 재구현 요청

- 없음

## 재검증 요청

- 없음
"""
CAUSE = f"- 원인: 모듈마다 다른 로그 형식을 쓴다.\n  - 근거 내용: 두 형식이 섞여 있다.\n  - 출처: {SOURCE}\n  - 한계: 없음"
SCOPE = "- 승인 행동: 로그 모듈 수정\n- 영향 범위: 로그 모듈\n- 범위 밖: 없음"
REVIEW = ("- 2026-12-19 20:00:00: 로그 형식 단위 시험 (구현안 1) (정적, 검증)\n  - PASS: python -m unittest 통과\n"
          "  - 결과물: .agents-shared/hooks/check_tool_use.py\n  - 문서 갱신: 해당 없음\n  - 남은 문제: 없음\n  - 확인 범위와 한계: 없음")

user = lambda text: {"type": "user", "message": {"content": text}}
agent = lambda text: {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


class WorkflowFlow(unittest.TestCase):
    # director 세션 환경과 빈 작업 폴더를 준비한다.
    def setUp(self):
        role = patch.dict(os.environ, {"NESTLAB_AGENT": "director"})
        role.start()
        self.addCleanup(role.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / ".agent-logs" / "task").mkdir(parents=True)
        self.folder = self.root / ".agent-logs" / "task" / TASK
        self.history, self.seq = [], 0

    # 지금까지의 대화 기록을 JSONL 파일로 쓰고 경로를 반환한다.
    def transcript(self) -> str:
        self.seq += 1
        path = self.root / f"t{self.seq}.jsonl"
        path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in self.history) + "\n", encoding="utf-8")
        return str(path)

    # 사용자 메시지를 UserPromptSubmit hook에 넣고 추가 맥락을 반환한다.
    def prompt(self, text: str) -> str:
        self.history.append(user(text))
        return prompt_hook.decide({"prompt": text, "cwd": str(self.root), "agent_type": "director",
                                   "transcript_path": self.transcript()}) or ""

    # director 응답을 Stop hook에 넣고 차단 사유를 반환한다. 통과하면 None이다.
    def say(self, text: str):
        self.history.append(agent(text))
        return stop_hook.check({"last_assistant_message": text, "cwd": str(self.root), "agent_type": "director",
                                "transcript_path": self.transcript()}, "claude", record=False)

    # director의 작업 문서 쓰기를 PreToolUse hook으로 판정하고 허용되면 파일에 쓴다. 차단 사유를 반환한다.
    def write(self, name: str, content: str):
        path = self.folder / name
        reason = tool_hook.check({"tool_name": "Write", "tool_input": {"file_path": str(path), "content": content},
                                  "cwd": str(self.root), "agent_type": "director", "transcript_path": self.transcript()}, "claude")
        if reason is None:
            path.write_text(content, encoding="utf-8")
        return reason

    # director의 서브에이전트 배정을 PreToolUse hook으로 판정한다. 허용이면 None이다.
    def assign(self, kind: str, name: str, role: str = "jelly"):
        prompt = f"task: {kind}\ninput: .agent-logs/task/{TASK}/{name}"
        return tool_hook.check({"tool_name": "Agent", "tool_input": {"subagent_type": role, "description": kind, "prompt": prompt},
                                "cwd": str(self.root), "agent_type": "director", "transcript_path": self.transcript()}, "claude")

    read = lambda self, name: (self.folder / name).read_text(encoding="utf-8")
    stage = lambda self: re.search(r"(?m)^- 작업 단계: (.*)$", self.read("status.md"))[1]
    respond = lambda self, form, values: response_text(self.root, form, json.dumps(values, ensure_ascii=False))

    # 신규 작업 착수부터 요구사항 기록, 구현안 승인 기록까지 진행한다.
    def plan_until_confirmed(self):
        self.assertIn(prompt_hook.NEW_TASK, self.prompt("[plan new] 로그 형식을 통일해 주세요."))
        create(self.root, TASK, "로그 형식 통일", "plan")
        self.assertEqual(self.stage(), "계획")
        self.assertIsNone(self.say(self.respond("plan-request", ["1", "로그 형식 통일", GOAL])))
        self.assertIn(prompt_hook.RECORDED_REQUIREMENTS.format(task=TASK, count=1), self.prompt("네, 맞아요."))
        design = self.respond("plan-design", ["1", "의견", "director 의견", "없음", "없음", SOURCE])
        self.assertIsNone(self.say(design))
        self.prompt("좋아요.")
        order = json.loads(re.search(r"(?m)^- plan-confirmed: (\[.*\])$", prompt_hook.respond_context({"cwd": str(self.root)}))[1])
        self.assertIsNone(self.say(self.respond("plan-confirmed", [CONFIRMED.get(name, "값") for name in order])))

    # 구현 문서의 director 칸과 작업 계획, 경과 문서 원인 분석과 구현 승인 범위를 채운다.
    def fill_documents(self, cause: str = CAUSE, scope: bool = True):
        spec = self.read("spec.md").replace("- 목적: <설계 | 구현 | 디버깅>", "- 목적: 구현")
        spec = spec.replace("- <정적 검증 내용 또는 hook 표준 입력 실행 커맨드와 실제 응답 문장> (<정적 | 실제 동작>)", "- 로그 형식 단위 시험 (정적)")
        spec = spec.replace("- 차단 동작: <있음 | 없음>", "- 차단 동작: 없음")
        spec = re.sub(r"(?m)^\| <차단 \\\| 허용> .*$", "| 허용 | 로그 한 줄 | `python -m unittest` | 출력 없음 |", spec)
        self.assertIsNone(self.write("spec.md", spec[:spec.index("## 작업 계획")] + WORK_PLAN))
        status = re.sub(r"(?ms)(^## 원인 분석\n).*?(?=^## )", lambda m: m[1] + "\n" + cause + "\n\n", self.read("status.md"))
        if scope:
            status = re.sub(r"(?m)^- 승인 행동: .*\n- 영향 범위: .*\n- 범위 밖: .*$", SCOPE, status)
        self.assertIsNone(self.write("status.md", status))

    # 문서에 적힌 순서대로 계획, 구현 승인, 구현, 검증, 완료 승인 요청과 `[complete]`를 진행하면 단계가 완료로 기록된다.
    def test_full_flow(self):
        self.run_full_flow("[complete]")

    # 완료 승인 요청 뒤 메시지 끝의 `승인`도 단계를 완료로 기록한다.
    def test_full_flow_approval(self):
        self.run_full_flow("확인했어요. 승인")

    # 구현안 범위, 빈 목록, 상태가 없거나 잘못된 항목을 구분한다.
    def test_dynamic_pending(self):
        status = ("## 동적 테스트\n- 없음\n- <항목>\n- 터미널\n  - 구현안: 2\n  - 상태: 대기\n"
                  "- 브라우저\n  - 시점: 사후\n- 화면\n  - 상태: 미완료\n- 입력\n  - 상태: 완료\n")
        self.assertEqual(measure_pending(status, targets={"1"}), ["화면"])
        self.assertEqual(measure_pending(status, ("사전", "사후")), ["터미널", "브라우저", "화면"])

    # 동적 테스트 승인 요청에 실행 환경을 명시해야 한다.
    def test_dynamic_approval_form(self):
        create(self.root, TASK, "로그 형식 통일", "plan")
        message = self.respond("common-measure", ["터미널", "1", "로그", "CLI", "사전", "로그", "출력 1회",
                                                  "1원", "없음", "로그 확인", "없음", SOURCE])
        self.assertIn("## 동적 테스트 항목", message)
        broken = message.replace("  - 환경: CLI", "")
        self.assertIn("환경", form_gap(body_of(broken), "common-measure", broken))

    # 사전 테스트 승인 직후 명시한 단독 커맨드만 실행하고 구현 단계로 전환하지 않는다.
    def test_measure_command_scope(self):
        create(self.root, TASK, "로그 형식 통일", "plan")
        cmd = "python check.py sample"
        request = self.respond("common-measure", ["터미널", "1", "로그", "CLI", "사전", "로그",
                                                   f"`{cmd}` 1회 실행", "없음", "없음", "로그 확인", "없음", SOURCE])
        for answer, shown, command, allowed in [
            ("승인", request, cmd, True), ("사전 동적 테스트 승인", request, cmd, True),
            ("안 승인", request, cmd, False), ("1 승인", request, cmd, False),
            ("승인", request, cmd + " extra", False), ("승인", request, "python other.py", False),
            ("승인", request, "cd hooks && " + cmd, False), ("승인", request.replace("사전", "사후"), cmd, False),
            ("승인", request.replace("`python check.py sample`", "<!-- `python check.py sample` -->"), cmd, False),
            ("승인", "추가 설명입니다.", cmd, False),
        ]:
            with self.subTest(answer=answer, command=command, allowed=allowed):
                self.history = [user("시작"), agent(shown), user(answer)]
                data = {"tool_name": "Bash", "cwd": str(self.root), "transcript_path": self.transcript(),
                        "tool_input": {"command": command, "description": "사전 동작 확인"}}
                reason = tool_hook.check(data, "claude")
                self.assertEqual(reason is None, allowed, reason)
                self.assertEqual(self.stage(), "계획")
                if allowed:
                    call = {"type": "tool_use", "id": "first", "name": "Bash", "input": data["tool_input"]}
                    self.history.append({"type": "assistant", "message": {"content": [call]}})
                    data["transcript_path"] = self.transcript()
                    self.assertIsNone(tool_hook.check(dict(data, tool_use_id="first"), "claude"))
                    self.assertEqual(tool_hook.check(dict(data, tool_use_id="second"), "claude"), tool_hook.REASON_SCRIPT)

    # 두 완료 커맨드 중 [complete] 경로에서는 사전 및 사후 테스트의 차단 조건도 확인한다.
    def run_full_flow(self, command: str):
        self.plan_until_confirmed()
        self.assertIn(prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=1, dropped=0), self.prompt("이대로 진행해요. 승인"))
        self.assertRegex(self.read("status.md"), r"(?m)^  결과: 확정 \(사용자 확인 시각: ")
        self.assertIn("### 구현안 1. 로그 형식 통일", self.read("spec.md"))
        self.assertIn("#### 구현 내용\n\n- `hooks/log.py` 수정\n\n```python\n# 공용 형식\nFORMAT = \"%(message)s\"\n```\n\n"
                      "모듈별 형식을 공용 형식으로 바꾼다.\n", self.read("spec.md"))

        self.fill_documents()
        if command == "[complete]":
            status = self.read("status.md")
            self.assertIn("## 검증 결과\n", status)
            self.assertEqual(re.findall(r"(?m)^## (.+)$", status)[-3:], ["검증 결과", "동적 테스트", "중단 사유"])
            section = status.split("## 동적 테스트\n")[1].split("## 중단 사유")[0]
            self.assertEqual(re.findall(r"(?m)^  - (.+?):", section), ["환경", "시점", "대상", "방법", "비용", "상태", "결과"])
            items = ("\n- 터미널\n  - 환경: CLI\n  - 시점: 사전\n  - 대상: 로그\n  - 방법: 출력\n"
                     "  - 비용: 없음\n  - 상태: 대기\n  - 결과: 기록 없음\n"
                     "- 브라우저\n  - 환경: Edge\n  - 시점: 사후\n  - 대상: 로그\n  - 방법: 조회\n"
                     "  - 비용: 없음\n  - 상태: 대기\n  - 결과: 기록 없음\n\n")
            status = status.replace(section, items)
            self.assertIsNone(self.write("status.md", status))
            self.assertIn("터미널", self.say(f"구현 승인 요청: {TASK}") or "")
            self.assertIsNone(self.write("status.md", status.replace("상태: 대기\n  - 결과: 기록 없음", "상태: 완료\n  - 결과: 출력 성공", 1)))
        self.assertIsNone(self.say(f"구현 승인 요청: {TASK}"))
        # 표시 hook은 요청 줄을 작업 문서 링크와 구현안의 번호와 이름, 요구사항, 목표만 있는 본문으로 바꾸고 앞뒤 문장은 유지한다.
        shown = display_hook.with_request(f"앞\n구현 승인 요청: {TASK}\n뒤", str(self.root))
        self.assertTrue(shown.startswith("앞\n[plan: implement]") and shown.endswith("뒤"))
        self.assertIn(f"(.agent-logs/task/{TASK}/status.md)", shown)
        self.assertIn(f"### 구현안 1. 로그 형식 통일\n\n- 요구사항: 요구사항 1. 로그 형식 통일\n- 목표: {GOAL}", shown)
        self.assertNotIn("- 구현 내용:", shown)
        self.assertNotIn("- 기대 결과:", shown)
        self.assertEqual(display_hook.with_request("요청 줄 없는 본문", str(self.root)), "요청 줄 없는 본문")
        self.assertIn(prompt_hook.RECORDED_APPROVAL.format(task=TASK), self.prompt("승인"))
        self.assertEqual(self.stage(), "구현")
        self.assertRegex(self.read("status.md"), r"(?m)^- 사용자 승인 상태: 승인$")
        if command == "[complete]":
            self.assertEqual(unreviewed_items(self.root), [])
            current = self.read("status.md")
            self.assertIsNone(self.write("status.md", current.replace("  - 상태: 완료", "  - 상태: 대기")))
            self.assertEqual(unreviewed_items(self.root), ["터미널"])
            self.assertIsNone(self.write("status.md", current))

        # 구현 단계에서도 director의 저장소 파일 쓰기는 차단한다. 작업 문서 쓰기는 아래에서 허용된다.
        # 시험 저장소가 임시 폴더에 있으므로 임시 경로 허용을 끄고 판정한다.
        with patch("sub_scope.in_temp", return_value=False):
            self.assertIn(".agent-logs/", self.write("../../../src.py", "x = 1\n") or "")
        self.assertIsNone(self.assign("implement", "spec.md"))
        self.assertIsNone(self.assign("verify", "spec.md", "ricky"))
        self.assertIsNotNone(self.assign("research", "research.md", "nico"))

        status = re.sub(r"(?ms)(^## 검증 결과\n).*?(?=^## )", lambda m: m[1] + "\n" + REVIEW + "\n\n", self.read("status.md"))
        self.assertIsNone(self.write("status.md", status))
        complete = self.respond("implement-complete", [
            f".agent-logs/task/{TASK}/status.md", "1", "로그 형식 통일", "PASS", "python -m unittest 통과", "없음", "해당 없음",
            "없음", SOURCE, "```text\n모듈별 형식 → 공용 형식\n```", "feat", "로그 형식 통일", "- 로그 형식 통일", "1", ""])
        if command == "[complete]":
            self.assertIn("브라우저", self.say(complete) or "")
            self.assertIsNone(self.write("status.md", status.replace("상태: 대기\n  - 결과: 기록 없음", "상태: 완료\n  - 결과: 조회 성공")))
        self.assertIsNone(self.say(complete))
        if command != "[complete]":
            self.prompt("1 승인")
            self.assertEqual(self.stage(), "구현")
            self.assertIsNone(self.say(complete))
        context = self.prompt(command)
        self.assertIn(prompt_hook.RECORDED.format(task=TASK, stage="완료"), context)
        self.assertNotIn(prompt_hook.RESPOND_NOTICE, context)
        self.assertEqual(self.stage(), "완료")
        index = (self.root / ".agent-logs" / "task" / "index.md").read_text(encoding="utf-8")
        self.assertIn(f"- [로그 형식 통일]({TASK}/status.md)", index.split("## 완료 작업 목록", 1)[1])

    # 일부 구현안 승인이나 요구사항 폐기는 작업 전체의 구현 승인이 아니다.
    def test_partial_answer_cannot_start_implementation(self):
        self.plan_until_confirmed()
        self.prompt("승인")
        self.fill_documents()
        for reply in ("1 승인", "1 폐기\n승인", "1, 2 승인"):
            self.assertIsNone(self.say(f"구현 승인 요청: {TASK}"))
            self.prompt(reply)
            self.assertEqual(self.stage(), "계획")

    # 구현 승인 요청 뒤 첫 `승인`만 승인을 기록하고, 구현 진행 뒤 다시 보낸 `승인`은 승인을 다시 기록하거나 완료로 기록하지 않는다.
    # 대화 기록에 현재 메시지가 아직 없는 경우와 이미 있는 경우를 모두 확인한다.
    def test_repeat_approval_not_recorded(self):
        self.plan_until_confirmed()
        self.prompt("이대로 진행해요. 승인")
        self.fill_documents()
        self.assertIsNone(self.say(f"구현 승인 요청: {TASK}"))
        pending = {"prompt": "승인", "cwd": str(self.root), "agent_type": "director", "transcript_path": self.transcript()}
        self.assertEqual(prompt_hook.record_approval(pending), prompt_hook.RECORDED_APPROVAL.format(task=TASK))
        self.history.append(user("승인"))
        approved = self.read("status.md")
        self.say("[implement: progress]\n\n구현을 배정했어요.")
        pending["transcript_path"] = self.transcript()
        self.assertIsNone(prompt_hook.record_approval(pending))
        self.assertNotIn(prompt_hook.RECORDED_APPROVAL.format(task=TASK), self.prompt("승인"))
        self.assertEqual(self.read("status.md"), approved)
        self.assertEqual(self.stage(), "구현")

    # 승인 키워드가 없는 답은 구현안을 기록하지 않고, 검증 칸이 빈 구현 문서의 구현 승인 요청은 차단된다.
    def test_plan_gates(self):
        self.plan_until_confirmed()
        self.assertNotIn("구현안 1개를 구현 문서에", self.prompt("기대 결과를 조금 고쳐 주세요."))
        self.assertNotIn("### 구현안 1.", self.read("spec.md"))
        # 같은 구현안 응답을 다시 표시한 뒤 승인한다.
        self.history.append(self.history[-2])
        self.prompt("승인")
        self.assertRegex(self.say(f"구현 승인 요청: {TASK}") or "", "검증")

    # 검증 기록이 없을 때 `[complete]`는 구현 단계를 유지한다.
    def test_complete_needs_review(self):
        self.plan_until_confirmed()
        self.prompt("승인")
        self.fill_documents()
        self.say(f"구현 승인 요청: {TASK}")
        self.prompt("승인")
        self.assertIn("구현 단계를 유지합니다", self.prompt("[complete]"))
        self.assertEqual(self.stage(), "구현")

    # 원인이 없는 작업은 `- 원인: 없음`으로 구현 승인을 요청할 수 있고, 원인 칸이 자리표시자이면 차단된다.
    def test_cause_none(self):
        self.plan_until_confirmed()
        self.prompt("승인")
        self.fill_documents(cause="- 원인: <확인된 원인 | 없음>")
        self.assertRegex(self.say(f"구현 승인 요청: {TASK}") or "", "원인")
        self.fill_documents(cause="- 원인: 없음")
        self.assertIsNone(self.say(f"구현 승인 요청: {TASK}"))

    # 승인 행동, 영향 범위, 범위 밖 칸이 비면 구현 승인 요청이 차단된다.
    def test_scope_required(self):
        self.plan_until_confirmed()
        self.prompt("승인")
        self.fill_documents(scope=False)
        self.assertRegex(self.say(f"구현 승인 요청: {TASK}") or "", "구현 승인 범위")

    # 구현 승인 없이 `[implement]`를 보내면 계획 단계를 유지하고 구현 배정은 차단된다.
    def test_implement_needs_approval(self):
        self.plan_until_confirmed()
        self.prompt("승인")
        self.fill_documents()
        self.assertIn(prompt_hook.REASON_NOT_APPROVED, self.prompt("[implement]"))
        self.assertEqual(self.stage(), "계획")
        self.assertIsNotNone(self.assign("implement", "spec.md"))

    # 계획 단계의 조사 배정은 조사 계획이 있으면 승인 키워드 없이 허용되고, 구현 배정은 차단된다.
    def test_plan_stage_assignments(self):
        self.prompt("[plan new] 조사가 필요한 작업")
        create(self.root, TASK, "조사 작업", "plan")
        research = self.read("research.md")
        research = research.replace("<사용자 지시나 지침이 정한 구현 제외 대상 | 없음> (출처: <파일:행 | URL>)", "없음")
        research = research.replace("### 조사 <번호>. <항목명>\n", "### 조사 1. 로그 형식\n", 1)
        self.assertIsNone(self.write("research.md", research))
        self.assertIsNone(self.assign("research", "research.md", "nico"))
        self.assertIsNotNone(self.assign("implement", "spec.md"))


if __name__ == "__main__":
    unittest.main()
