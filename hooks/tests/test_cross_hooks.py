"""생성기 템플릿 출력이 해당 hook을 통과하는지와 차단 사유가 지시하는 호출을 다른 hook이 허용하는지 확인하는 교차 시험.

템플릿 문구와 질문 표본의 원문은 고정하지 않는다. 템플릿이나 차단 사유가 바뀌어도 hook끼리 맞으면 통과한다.
"""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS), str(HOOKS / "common"), str(HOOKS / "check_tool_use"), str(HOOKS.parent / "shared" / "tools")]

import check_workflow_response as stop_hook
import check_context_size as context_hook
import check_response_quality as quality
import check_tool_use as tool_hook
import record_workflow_stage as prompt_hook
from create_task_responses import response_text
import sub_docs
import sub_question
import sub_scope
import save_subagent_result as reports
from sub_task_docs import create

TASK = "20261124-120000-cross"
QUESTION_TOOL = "AskUserQuestion"


# 템플릿의 주석을 지우고 자리표시자와 생성기가 채우는 요구사항 자리를 값으로 채운다. 출처 자리는 URL, 번호 자리는 1이다.
def fill(text: str) -> str:
    text = sub_docs.strip_comments(text).replace("<파일:행 | URL>", "https://example.com/a")
    text = re.sub(r"\{요구사항 (?:이름|목표)\}", "값", text)
    return re.sub(r"<[^<>\n]+>", lambda m: "1" if m[0] == "<번호>" else "값", text)


# 대화 기록 줄 목록을 JSONL 파일로 쓰고 경로를 반환한다.
def save(path: Path, rows: list) -> str:
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    return str(path)


# 사용자 메시지와 에이전트 텍스트 기록 줄이다.
user = lambda text: {"type": "user", "message": {"content": text}}
agent = lambda text: {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


class CrossHooks(unittest.TestCase):
    # 인정 표현과 응답 마지막 두 문장의 미흡 판정을 독립적으로 검사한다.
    def test_admission_and_ending_patterns(self):
        for text in ("건너뛰었고", "건너뛰었다", "건너뛰었습니다"):
            self.assertEqual(quality.admissions(text), [])
        self.assertEqual(quality.admissions("제가 누락했습니다."), ["누락했"])
        self.assertEqual(quality.admissions("누락했습니다."), [])
        self.assertEqual(quality.admissions("앞 응답에서 코드를 빠뜨린 부분이에요."), [])
        self.assertEqual(quality.admissions("제가 diff를 빠뜨린 탓입니다."), ["제가 diff를 빠뜨린"])
        self.assertEqual(quality.admissions("제가 diff를 빠뜨렸어요."), ["빠뜨렸"])
        self.assertEqual(quality.check({"last_assistant_message": "철회합니다."}), quality.REASON_CAUSE)

    # 원인 인정, 부실 작성, 잘못 분류, 생략, 미해결 중단, 반복 지적 유발을 감지하고 조건, 부정 서술과 화자 없는 서술은 감지하지 않는다.
    def test_admission_added_patterns(self):
        for text, hit in (("제가 설계 논의 템플릿을 고른 것이 문제였습니다.", "것이 문제였"),
                          ("제가 부실하게 작성한 구현안을 제출했습니다.", "부실하게 작성"),
                          ("제가 질문을 설계 논의로 잘못 분류했습니다.", "잘못 분류"),
                          ("제가 변경 함수를 생략한 채 요청했습니다.", "생략한 채"),
                          ("제가 문제를 해결하지 않고 중단했습니다.", "제가 문제를 해결하지 않고 중단했습니다"),
                          ("같은 내용을 여러 번 지적하게 해드렸습니다.", "지적하게 해드렸")):
            with self.subTest(text=text):
                self.assertEqual(quality.admissions(text), [hit])
        for text in ("요청을 잘못 분류하면 기록이 누락됩니다.", "제가 고른 것이 문제였던 것은 아닙니다.",
                     "옵션을 생략한 채 실행하면 기본값을 씁니다.", "응답 형식이 맞지 않은 것이 문제였습니다.",
                     "검사 도구가 31개를 놓쳤어요.", "질문을 설계 논의로 잘못 분류했습니다."):
            with self.subTest(text=text):
                self.assertEqual(quality.admissions(text), [])

    # 생성기로 만든 작업 문서와 director 세션 환경을 준비한다.
    def setUp(self):
        role = patch.dict(os.environ, {"NESTLAB_AGENT": "director"})
        role.start()
        self.addCleanup(role.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        create(self.root, TASK, "교차", "plan")
        self.folder = self.root / ".agent-logs" / "task" / TASK
        self.proposal = fill(sub_docs.template_text("plan-confirmed").replace("<URL>", "https://example.com/a"))
        self.seq = 0

    # 대화 기록 파일 경로를 새로 만든다.
    def transcript(self, rows: list) -> str:
        self.seq += 1
        return save(self.root / f"t{self.seq}.jsonl", rows)

    # 질문 템플릿 줄로 만든 질문 도구 입력이다. kind는 질문 머리말이다.
    def question(self, text: str, labels=("확정", "폐기")) -> dict:
        return {"questions": [{"id": "q1", "header": "결정", "question": text,
                               "options": [{"label": l, "description": "값"} for l in labels]}]}

    # director 질문 도구 호출을 PreToolUse hook으로 판정한다. 허용이면 None이다.
    def ask(self, text: str):
        data = {"tool_name": QUESTION_TOOL, "tool_input": self.question(text), "cwd": str(self.root), "agent_type": "director",
                "transcript_path": self.transcript([user("시작"), agent(self.proposal)])}
        return tool_hook.check(data, "claude")

    # director의 작업 문서 쓰기를 PreToolUse hook으로 판정한다. 허용이면 None이다.
    def write(self, name: str, content: str):
        data = {"tool_name": "Write", "tool_input": {"file_path": str(self.folder / name), "content": content},
                "cwd": str(self.root), "agent_type": "director", "transcript_path": self.transcript([user("시작")])}
        return tool_hook.check(data, "claude")

    # 작업 문서 주석은 자리표시자를 모두 채운 절에서만 지우고, 채우지 않은 절의 작성 안내 주석은 남긴다.
    def test_strip_filled_section_comments(self):
        status = self.folder / "status.md"
        status.write_text("# 작업\n\n## 원인 분석\n\n<!-- 원인 안내 -->\n\n원인: 형식이 다르다.\n\n"
                          "## 검증 결과\n\n<!-- 검증 안내 -->\n\n- <검증 결과>\n", encoding="utf-8")
        sub_docs.strip_task_comments(status)
        self.assertEqual(status.read_text(encoding="utf-8"), "# 작업\n\n## 원인 분석\n\n원인: 형식이 다르다.\n\n"
                                                             "## 검증 결과\n\n<!-- 검증 안내 -->\n\n- <검증 결과>\n")

    # 생성기 템플릿으로 만든 작업 문서 네 종류의 원문 쓰기는 PreToolUse hook을 통과한다.
    def test_generated_docs_pass_write_hook(self):
        for name in ("status.md", "spec.md", "research.md", "refute.md"):
            with self.subTest(name=name):
                self.assertIsNone(self.write(name, (self.folder / name).read_text(encoding="utf-8")))

    # 기존 읽기 도구와 Codex의 직접 커맨드 및 중첩 커맨드를 구분한다.
    def test_rule_reads(self):
        doc = "rules/harness-rules.md"
        cmd = f"Get-Content -Encoding UTF8 C:/repo/{doc}"
        for name, args, expected in [
            ("Read", {"file_path": doc}, True), ("Bash", {"command": f"cat {doc}"}, True),
            ("PowerShell", {"command": cmd}, True), ("exec_command", {"cmd": cmd}, True),
            ("exec", {"input": 'await tools.exec_command({cmd:"' + cmd + '"})'}, True),
            ("exec", {"input": 'await tools.exec_command({cmd:"Write-Output ' + doc + '"})'}, False),
            ("exec_command", {"cmd": cmd + ".bak"}, False), ("apply_patch", {"input": cmd}, False),
            ("Grep", {"pattern": ".", "path": doc}, True), ("Bash", {"command": f"rg -n . {doc}"}, True),
            ("PowerShell", {"command": f"Select-String . {doc}"}, True),
        ]:
            with self.subTest(name=name, args=args), patch.object(sub_scope, "read_session", return_value=[{"calls": [(name, args)]}]):
                self.assertEqual(sub_scope.rules_read({}, doc), expected)

    # 결과가 오류인 읽기 호출은 읽은 것으로 보지 않는다.
    def test_rule_read_failed_call(self):
        doc = "rules/harness-rules.md"
        entries = [{"calls": [("Read", {"file_path": doc})], "ids": ["t1"]}, {"calls": [], "outcomes": {"t1": False}}]
        with patch.object(sub_scope, "read_session", return_value=entries):
            self.assertFalse(sub_scope.rules_read({}, doc))
        entries[1]["outcomes"] = {"t1": True}
        with patch.object(sub_scope, "read_session", return_value=entries):
            self.assertTrue(sub_scope.rules_read({}, doc))


    # 조사와 반증 보고는 각 담당의 의견이 있어야 저장 검사를 통과한다.
    def test_report_opinions(self):
        for kind, role in (("research", "researcher"), ("refute", "reviewer")):
            with self.subTest(kind=kind):
                report = fill(reports.result_template(kind)).replace("값회차", "1회차")
                report = report.replace("(출처: 값)", "(출처: https://example.com/a)")
                self.assertEqual(reports.result_gaps(kind, report, ["1"]), [])
                label = f"- {role} 의견:"
                for replacement in ("", label):
                    changed = re.sub(rf"(?m)^{label}.*$", replacement, report)
                    gaps = reports.result_gaps(kind, changed, ["1"])
                    self.assertTrue(any(f"{role} 의견" in gap for gap in gaps), gaps)

    # 내부 대안 네 개를 모두 전달하고 재제출, 주장 누락과 반증 판정 누락을 검사한다.
    def test_all_options_reach_refutation(self):
        research, refute = self.folder / "research.md", self.folder / "refute.md"
        research.write_text("# 조사 문서\n\n## 조사 결과\n", encoding="utf-8")
        sample = fill(reports.result_template("research")).replace("(출처: 값)", "(출처: https://example.com/a)")
        head, rest = sample.split("#### 안 1.")
        option, tail = rest.split("#### 주장 목록")
        claim, limit = tail.split("#### 한계")
        options = "".join(f"#### 안 {i}." + option for i in range(1, 5))
        claims = [claim.replace("안 1.", f"안 {i}.") for i in range(1, 5)]
        report = head + options + "#### 주장 목록" + "".join(claims) + "#### 한계" + limit
        self.assertTrue(reports.result_gaps("research", report.replace(claims[2], ""), ["1"]))
        for _ in range(2):
            self.assertIsNone(reports.write_result(research, "", report, False))
        self.assertEqual(len(reports.CLAIM_LINE.findall(refute.read_text(encoding="utf-8"))), 4)
        self.assertIn("기존 대안", reports.write_result(research, "", sample, False))
        verdict = fill(reports.result_template("refute")).replace("값회차", "1회차")
        verdict = verdict.replace("(출처: 값)", "(출처: https://example.com/a)")
        verdict = re.sub(r"(?m)^- 주장 1: .*", "- 주장 1: 지지 | 출처: https://example.com/a", verdict)
        self.assertIn("판정이 없습니다", reports.write_result(refute, "", verdict, True))
        line = "- 주장 1: 지지 | 출처: https://example.com/a"
        verdict = verdict.replace(line, "\n".join(line.replace("1:", f"{i}:") for i in range(1, 5)))
        self.assertIsNone(reports.write_result(refute, "", verdict, True))

    # 결과 저장은 director가 배정한 실행만 검사한다.
    def test_report_save_checks_director_assignment_only(self):
        data = {"agent_type": "researcher", "last_assistant_message": "답변", "cwd": str(self.root)}
        main = self.transcript([{"type": "agent-setting", "agentSetting": "nico"}, user("질문")])
        self.assertIsNone(reports.save({**data, "transcript_path": main}, "claude"))
        parent = self.transcript([{"type": "agent-setting", "agentSetting": "rio"}])
        child = self.transcript([user("조사 요청")])
        assigned = {**data, "transcript_path": parent, "agent_id": "a1", "agent_transcript_path": child}
        self.assertIn("input 줄", reports.save(assigned, "claude"))

    # 한 항목의 재조사는 다른 항목의 대안과 주장을 보존한다.
    def test_replace_one_research_item(self):
        text = "## 조사 결과\n### 조사 1. 첫 결과\n이전\n### 조사 2. 둘째 결과\n보존\n"
        result = reports.insert_result(text, "research", [("1", "### 조사 1. 첫 결과\n변경")])
        self.assertEqual([n for n, _ in reports.research_blocks(result)], ["1", "2"])
        self.assertEqual(dict(reports.research_blocks(result)), {"1": "### 조사 1. 첫 결과\n변경",
                                                               "2": "### 조사 2. 둘째 결과\n보존"})

    # 결과 절 유무와 완료 순서에 관계없이 조사 번호를 숫자로 정렬한다.
    def test_research_number_order(self):
        blocks = [(n, f"### 조사 {n}. 항목 결과\n내용") for n in ("10", "2", "1")]
        for text in ("# 조사 문서", "## 조사 결과\n\n## 다음 절\n보존"):
            result = reports.insert_result(text, "research", blocks)
            self.assertEqual([n for n, _ in reports.research_blocks(result)], ["1", "2", "10"])
            if "보존" in text:
                self.assertIn("## 다음 절\n보존", result)

    # 구현 진행의 자유 본문에서 다른 서식의 제목을 인용해도 별도 서식으로 판정하지 않는다.
    def test_progress_body_is_free(self):
        text = sub_docs.template_text("implement-progress")
        self.assertEqual(text, "[implement: progress]")
        self.assertIsNone(stop_hook.form_of(text + "\n\n## 조사 결과 보고\n내용"))

    # 요구사항 확정 질문은 질문 hook이 막고, 기록된 요구사항의 plan-confirmed 구현안 응답은 Stop hook을 통과한다.
    def test_confirmed_templates_pass_hooks(self):
        from sub_record import record_requirements
        record_requirements(self.folder / "status.md", {1: "- 요구사항 1. 값\n  목표: 값"})
        self.assertEqual(self.ask("요구사항 1. 값: 값."), sub_question.REASON_CONFIRM)
        message = {"last_assistant_message": self.proposal, "cwd": str(self.root), "agent_type": "director",
                   "transcript_path": self.transcript([user("시작"), agent(self.proposal)])}
        self.assertIsNone(stop_hook.check(message, "claude", record=False))

    # Stop hook이 질문 문장으로 끝난 응답에 주는 사유는 질문 hook이 막는 `<종류> <번호>.` 질문을 지시하지 않는다.
    def test_stop_question_reason_is_allowed_by_question_hook(self):
        ending = "어느 쪽으로 할까요?"
        data = {"last_assistant_message": ending, "cwd": str(self.root), "agent_type": "director",
                "transcript_path": self.transcript([user("시작"), agent(ending)])}
        reason = stop_hook.check(data, "claude")
        self.assertIsNotNone(reason)
        self.assertNotIn("검토", reason)
        self.assertNotRegex(reason, r"\S+ <번호>\.")

    # 구현안 뒤 사용자 메시지를 UserPromptSubmit hook으로 처리한다. 결과 문장을 반환한다.
    def prompt(self, text: str, response: str | None = None):
        rows = [user("시작"), agent(self.proposal if response is None else response), user(text)]
        return prompt_hook.record_confirmation({"prompt": text, "cwd": str(self.root), "agent_type": "director",
                                                "transcript_path": self.transcript(rows)})

    # 요구사항 보고 원문을 보존하고, 직접 편집과 결과 줄 위조를 차단한다.
    def test_report_list_locked(self):
        path = self.folder / "status.md"
        fields = ["3", "첫째: 원문", "목표: 그대로", "1", "둘째", "둘째 목표"]
        report = response_text(self.root, "plan-request", json.dumps(fields))
        self.assertRegex(report, r"(?s)^\[plan: request\]\n\n## 📌 안내: .*\n\n## 요구사항 목록\n\n- 요구사항 3\. ")
        rows = [user("시작"), agent("안녕하세요.\n\n" + report), user("계속")]
        data = {"prompt": "계속", "cwd": str(self.root), "agent_type": "director",
                "transcript_path": self.transcript(rows)}
        prompt_hook.decide(data)
        status = path.read_text(encoding="utf-8")
        original = sub_docs.section(report, "요구사항 목록").strip()
        self.assertEqual(sub_docs.strip_comments(sub_docs.section(status, "요구사항 목록")).strip(), original)
        summary = response_text(self.root, "plan-report", json.dumps(["항목", "3", "질문", "결과 요약", "의견"]))
        data["transcript_path"] = self.transcript([user("시작"), agent(summary), user("계속")])
        prompt_hook.decide(data)
        self.assertEqual(path.read_text(encoding="utf-8"), status)
        self.assertIsNone(self.write("status.md", status))
        for change in ("", original.replace("둘째 목표", "변경"), original + "\n- 요구사항 5. 추가\n  목표: 새 목표",
                       original + "\n  결과: 확정 (사용자 확인 시각: 2026-12-19 10:00:00)", original + "\n<!-- 수정 -->"):
            with self.subTest(change=change):
                self.assertIsNotNone(self.write("status.md", status.replace(original, change)))
        for suffix in ("\n  결과: 확정 (사용자 확인 시각: 2026-12-19 10:00:00)", "\n- 요구사항 3. 중복\n  목표: 값", "\n- 요구사항 2. 누락"):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                response_text(self.root, "plan-request", json.dumps(fields[:-1] + ["변경" + suffix]))
            data["transcript_path"] = self.transcript([user("시작"), agent(report.replace("둘째 목표", "변경") + suffix), user("계속")])
            prompt_hook.decide(data)
            self.assertEqual(path.read_text(encoding="utf-8"), status)

        edit = {"file_path": str(path), "old_string": "둘째 목표", "new_string": "변경"}
        patch = f"*** Begin Patch\n*** Update File: {path.as_posix()}\n@@\n-  목표: 둘째 목표\n+  목표: 변경\n*** End Patch"
        for tool, args, runner in (("Edit", edit, "claude"), ("apply_patch", {"input": patch}, "codex")):
            with self.subTest(tool=tool):
                call = dict(data, tool_name=tool, tool_input=args)
                self.assertEqual(tool_hook.check(call, runner), sub_scope.REASON_LOCKED)

        self.prompt("승인", self.proposal)
        self.assertEqual(sub_docs.requirement_items(path.read_text(encoding="utf-8"))[1], ("둘째", "둘째 목표", "확정"))

    # 요구사항 보고는 미확정 목표를 갱신하고 확정 항목의 같은 원문 재보고는 결과를 유지하며, 폐기는 같은 요구사항에 연결된 구현안을 모두 제거한다.
    def test_report_and_linked_proposals(self):
        status = self.folder / "status.md"
        spec = self.folder / "spec.md"

        def report(goal):
            reply = f"[plan: request]\n\n## 요구사항 목록\n\n- 요구사항 3. 값\n  목표: {goal}"
            rows = [user("시작"), agent(reply), user("계속")]
            prompt_hook.decide({"prompt": "계속", "cwd": str(self.root), "agent_type": "director",
                                "transcript_path": self.transcript(rows)})
            return sub_docs.requirement_items(status.read_text(encoding="utf-8"))

        self.assertEqual(report("초안")[3], ("값", "초안", ""))
        self.assertEqual(report("값")[3], ("값", "값", ""))
        first = self.proposal.replace("요구사항 1. 값", "요구사항 3. 값")
        second = first[first.index("## 구현안 1."):].replace("## 구현안 1.", "## 구현안 2.")
        self.prompt("승인", first + "\n\n" + second)
        self.assertEqual(report("값")[3], ("값", "값", "확정"))
        import sub_document
        state = sub_document.Document(status.read_text(encoding="utf-8"))
        body = spec.read_text(encoding="utf-8")
        self.assertEqual(body.count("### 구현안 "), 2)
        sub_document.check_numbers(state, sub_document.Document(body))
        for invalid in ("요구사항 4. 값", "요구사항 오류. 값", ""):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                sub_document.check_numbers(state, sub_document.Document(body.replace("요구사항 3. 값", invalid, 1)))
        self.prompt("요구사항 3 폐기\n승인", first)
        self.assertNotRegex(spec.read_text(encoding="utf-8"), r"### 구현안 [12]\.")
        self.assertEqual(report("값")[3], ("값", "값", "폐기"))

    # 확정한 요구사항의 이름과 목표를 바꿔 다시 보고하면 미확정으로 재기록되고,
    # 다시 확정한 구현안은 생성기가 채운 새 이름과 목표로 경과 문서와 구현 문서에 같게 기록된다.
    def test_changed_requirement_reconfirmed(self):
        status, spec = self.folder / "status.md", self.folder / "spec.md"

        def report(item):
            rows = [user("시작"), agent(f"[plan: request]\n\n## 요구사항 목록\n\n{item}"), user("계속")]
            prompt_hook.decide({"prompt": "계속", "cwd": str(self.root), "agent_type": "director",
                                "transcript_path": self.transcript(rows)})
            return sub_docs.requirement_items(status.read_text(encoding="utf-8"))[1]

        self.prompt("승인")
        self.assertEqual(report("- 요구사항 1. 값\n  목표: 값"), ("값", "값", "확정"))
        self.assertEqual(report("- 요구사항 1. 새 이름\n  목표: 새 목표"), ("새 이름", "새 목표", ""))

        names = re.findall(r"<[^<>\n]+>", sub_docs.without_guide(sub_docs.strip_comments(sub_docs.template_text("plan-confirmed"))))
        values = ["https://example.com/a" if "URL" in n else "1" if n == "<번호>"
                  else "`a.py` 수정" if n == "<구현안의 구체적 작업 내용>" else "값" for n in names]
        shown = response_text(self.root, "plan-confirmed", json.dumps(values))
        with self.assertRaisesRegex(ValueError, "번호가 중복"):
            response_text(self.root, "plan-confirmed", json.dumps([values, values]))
        repeated = shown + "\n\n" + shown[shown.index("## 구현안 1."):]
        before = spec.read_bytes()
        self.assertIn("번호가 중복", self.prompt("승인", repeated))
        self.assertEqual(spec.read_bytes(), before)
        self.assertIn("- 요구사항: 요구사항 1. 새 이름\n- 목표: 새 목표", shown)
        self.prompt("승인", shown)
        self.assertEqual(sub_docs.requirement_items(status.read_text(encoding="utf-8"))[1], ("새 이름", "새 목표", "확정"))
        recorded = spec.read_text(encoding="utf-8")
        self.assertIn("#### 요구사항\n\n요구사항 1. 새 이름\n\n#### 목표\n\n- 새 목표", recorded)

        values[names.index("<번호>", 2)] = "9"
        with self.assertRaisesRegex(ValueError, "요구사항 9"):
            response_text(self.root, "plan-confirmed", json.dumps(values))

    # 확정 답을 기록하면 경과 문서 요구사항 목록 절에 요구사항 번호 줄이 생기고, 그 절을 director가 직접 바꾸는 쓰기는 막힌다.
    def test_confirmed_answer_record_is_locked(self):
        self.check_confirmed_record("값")

    # 여러 줄 표는 구현 문서에서 들여쓰기를 보존한다.
    def test_confirmed_table(self):
        self.check_confirmed_record("표를 저장한다.\n  | 이름 | 값 |\n  | --- | --- |\n  | 항목 | 1 |")

    # 구현안 뒤 승인 메시지로 구현안 원문을 구현 문서에 기록하고 답변 기록과 수정 잠금을 대조한다.
    def check_confirmed_record(self, expected):
        self.proposal = self.proposal.replace("- 기대 결과:\n  값", "- 기대 결과: " + expected)
        self.assertEqual(self.prompt("진행해 주세요. 승인"), prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=1, dropped=0))
        from sub_task_responses import approval_text
        spec = (self.folder / "spec.md").read_text(encoding="utf-8")
        self.assertIn("- " + expected, spec)
        scope = "#### 대상과 범위\n\n- 대상: 값\n- 범위: 값\n- 경계: 값"
        self.assertIn(scope, spec)
        shown = approval_text(self.folder / "status.md")
        self.assertIn("- 요구사항: 요구사항 1. 값\n- 목표: 값", shown)
        self.assertNotIn("#### 대상과 범위", shown)
        self.assertIsNone(self.write("spec.md", spec))
        self.assertEqual(self.write("spec.md", spec.replace("- 범위: 값", "- 범위: 변경")), sub_scope.REASON_SPEC_LOCKED)
        status = (self.folder / "status.md").read_text(encoding="utf-8")
        self.assertRegex(sub_docs.section(status, "요구사항 목록"),
                         r"(?m)^- 요구사항 1\. 값\n  목표: 값\n  결과: 확정 \(사용자 확인 시각: \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\)$")
        self.assertEqual(sub_docs.review_pending(status), [])
        self.assertEqual(sub_docs.review_done_numbers(status), {"1"})
        self.assertIsNone(self.write("status.md", status))
        self.assertEqual(self.write("status.md", status.replace("결과: 확정 (", "결과: 폐기 (")), sub_scope.REASON_LOCKED)

    # 같은 턴에서 철회한 구현안은 승인 대상에서 제외한다.
    def test_withdrawn_proposal(self):
        rows = [user("시작"), agent(self.proposal), agent("구현안을 철회합니다."), user("승인")]
        data = {"prompt": "승인", "cwd": str(self.root), "transcript_path": self.transcript(rows)}
        self.assertIsNone(prompt_hook.record_confirmation(data))

    # 같은 초과 구간에서는 작업 기록 지시만 생략하고 기준 미만으로 내려간 뒤에는 다시 지시한다.
    def test_context_reminder_after_compaction(self):
        high = {"type": "assistant", "message": {"usage": {"input_tokens": 200000}}}
        low = {"type": "assistant", "message": {"usage": {"input_tokens": 9000}}}
        data = {"cwd": str(self.root), "agent_type": "director", "transcript_path": self.transcript([high])}
        reason, notice = context_hook.check(data)
        self.assertIn("작업 정보를", reason)
        stop = {"type": "attachment", "attachment": {"type": "hook_blocking_error", "hookName": "Stop",
                "blockingError": {"blockingError": reason}}}
        for rows, expected in [([high, stop, high], (None, notice)), ([high, stop, low], (None, None)),
                               ([high, stop, low, high], (reason, notice))]:
            data["transcript_path"] = self.transcript(rows)
            self.assertEqual(context_hook.check(data), expected)

    # 손상된 줄이 있어도 나머지 줄의 마지막 사용량을 읽는다.
    def test_context_usage_skips_broken_lines(self):
        claude = {"type": "assistant", "message": {"usage": {"input_tokens": 250000}}}
        codex = {"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {"total_tokens": 250000}}}}
        path = self.root / "broken.jsonl"
        for runner, row in (("claude", claude), ("codex", codex)):
            for broken in (b'{"type":', b"[]", b"\xff\xfe", b'{"type":"assistant","message":"x"}', b'{"type":"event_msg","payload":"x"}'):
                for lines in ((broken, json.dumps(row).encode()), (json.dumps(row).encode(), broken)):
                    with self.subTest(runner=runner, lines=lines):
                        path.write_bytes(b"\n".join(lines))
                        self.assertEqual(context_hook.context_usage(str(path), runner), (250000, False))

    # compact 문구는 director와 Codex에서 에이전트에게 안내를 지시하고, 그 밖의 Claude 메인에서 사용자에게 실행을 요청한다.
    def test_compact_notice_audience(self):
        data = {"cwd": str(self.root), "transcript_path": self.transcript([user("시작")])}
        guide = "컨텍스트가 200,000 토큰 이상입니다. 사용자가 compact를 실행하도록 안내하십시오."
        direct = "컨텍스트가 200,000 토큰 이상입니다. compact를 실행하십시오."
        with patch.object(context_hook, "context_usage", return_value=(200000, False)):
            for role, runner, expected in (("director", "claude", guide), ("assistant", "claude", direct), ("assistant", "codex", guide)):
                with self.subTest(role=role, runner=runner):
                    self.assertEqual(context_hook.check({**data, "agent_type": role}, runner)[1], expected)

    # 컨텍스트 기록 뒤 같은 턴의 확정 요청에 일부 승인과 폐기를 적용한다.
    def test_context_followup_decisions(self):
        two = self.proposal + "\n\n" + self.proposal.split("\n", 1)[1].replace(
            "## 구현안 1. 값", "## 구현안 2. 둘째").replace("요구사항 1. 값", "요구사항 3. 셋째")
        stop = {"type": "attachment", "attachment": {"type": "hook_blocking_error", "hookName": "Stop",
                "blockingError": {"blockingError": "컨텍스트가 200,000 토큰 이상입니다. 대화에만 있는 작업 정보를 기록하십시오."}}}
        prompt = "요구사항 3 폐기\n1 승인"
        notice = agent("작업 경과를 기록했습니다. 위 구현안의 확정을 기다리고 있습니다.")
        rows = [user("시작"), agent(two), stop]
        data = {"prompt": prompt, "cwd": str(self.root)}
        for tail in ([agent("앞의 구현안을 철회합니다.")], [user("계속"), notice],
                     [agent("[plan: design]\n\n다른 구현안의 확정을 기다립니다.")]):
            data["transcript_path"] = self.transcript(rows + tail + [user(prompt)])
            self.assertIsNone(prompt_hook.record_confirmation(data))
        data["transcript_path"] = self.transcript(rows + [notice, user(prompt)])
        self.assertEqual(prompt_hook.record_confirmation(data),
                         prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=1, dropped=1))
        items = sub_docs.requirement_items((self.folder / "status.md").read_text(encoding="utf-8"))
        self.assertEqual({n: v[2] for n, v in items.items()}, {1: "확정", 3: "폐기"})
        spec = (self.folder / "spec.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?m)^### 구현안 (\d+)\.", spec), ["1"])

    # 안내 뒤 본문만 기록하고 코드 예시와 다른 서식은 제외한다.
    def test_intro_before_form(self):
        for text in ("예시\n```markdown\n" + self.proposal + "\n```", "[plan: design]\n" + self.proposal):
            self.assertIsNone(self.prompt("승인", text))
        self.assertEqual(self.prompt("승인", "아래 구현안을 확인하십시오.\n\n" + self.proposal),
                         prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=1, dropped=0))
        self.assertEqual(self.prompt("요구사항 1 폐기", "안내입니다.\n\n" + self.proposal),
                         prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=0, dropped=1))
        self.assertNotIn("### 구현안 1.", (self.folder / "spec.md").read_text(encoding="utf-8"))

    # 구현안 두 개 뒤 승인은 두 요구사항을 기록하고, 승인이 없는 메시지는 구현 문서를 바꾸지 않는다.
    def test_confirmation_needs_approval(self):
        two = self.proposal + "\n\n" + self.proposal.split("\n", 1)[1].replace("## 구현안 1. 값", "## 구현안 2. 둘째").replace("요구사항 1. 값", "요구사항 2. 둘째")
        spec = self.folder / "spec.md"
        before = spec.read_text(encoding="utf-8")
        self.assertIsNone(self.prompt("2번 기대 결과를 고쳐 주세요", two))
        for reply in ("미승인", "불승인", "안 승인 !", "1, 2 승인", "요구사항 1, 2 폐기\n승인", "1 2\n승인"):
            self.prompt(reply, two)
            self.assertEqual(spec.read_text(encoding="utf-8"), before, reply)
        self.prompt("1번만 승인", two)
        self.assertEqual(sub_docs.review_done_numbers((self.folder / "status.md").read_text(encoding="utf-8")), {"1"})
        self.assertEqual(self.prompt("진행해 주세요. 승인", two), prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=2, dropped=0))
        status = (self.folder / "status.md").read_text(encoding="utf-8")
        self.assertEqual(sub_docs.review_done_numbers(status), {"1", "2"})

    # 기록된 요구사항은 `요구사항 <번호> 폐기` 줄과 승인으로 폐기 절이 된다.
    def test_drop_line_with_approval(self):
        self.prompt("진행해 주세요. 승인")
        self.assertIsNone(self.prompt("요구사항 1 폐기\n승인", "추가 설명입니다."))
        self.assertIn("### 구현안 1.", (self.folder / "spec.md").read_text(encoding="utf-8"))
        self.assertEqual(self.prompt("요구사항 1 폐기\n승인"),
                         prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=0, dropped=1))
        status = (self.folder / "status.md").read_text(encoding="utf-8")
        self.assertRegex(sub_docs.section(status, "요구사항 목록"), r"(?m)^- 요구사항 1\. 값\n  목표: 값\n  결과: 폐기 ")

    # `승인` 없이 보낸 `요구사항 <번호> 폐기` 줄은 폐기만 기록하고 구현안은 기록하지 않는다.
    def test_drop_line_without_approval(self):
        self.assertEqual(self.prompt("요구사항 1 폐기"), prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=0, dropped=1))
        self.assertNotIn("### 구현안 1.", (self.folder / "spec.md").read_text(encoding="utf-8"))
        status = (self.folder / "status.md").read_text(encoding="utf-8")
        self.assertRegex(sub_docs.section(status, "요구사항 목록"), r"(?m)^- 요구사항 1\. 값\n  목표: .*\n  결과: 폐기 ")

    # 구현 문서 읽기 실패와 경과 문서 교체 실패 시 두 원본을 보존한다.
    def test_confirmation_write_failure(self):
        status, spec = self.folder / "status.md", self.folder / "spec.md"
        state, original = status.read_bytes(), spec.read_bytes()
        for damaged in (b"\xff", b"# empty", "```markdown\n## 구현안 목록\n```".encode()):
            spec.write_bytes(damaged)
            self.assertIn("기록하지 못했습니다", self.prompt("승인"))
            self.assertEqual((status.read_bytes(), spec.read_bytes()), (state, damaged))
        spec.write_bytes(original)
        replace = Path.replace

        def fail_status(source, target):
            if target == status:
                raise PermissionError
            return replace(source, target)

        with patch.object(Path, "replace", fail_status):
            self.assertIn("기록하지 못했습니다", self.prompt("승인"))
        self.assertEqual((status.read_bytes(), spec.read_bytes()), (state, original))

    # 구현안 응답에서 폐기 줄을 쓴 구현안은 기록하지 않고 폐기로 기록하며, 나머지 구현안은 기록한다.
    def test_drop_shown_proposal(self):
        two = self.proposal + "\n\n" + self.proposal.split("\n", 1)[1].replace("## 구현안 1. 값", "## 구현안 2. 둘째").replace("요구사항 1. 값", "요구사항 2. 둘째")
        self.assertEqual(self.prompt("요구사항 2 폐기\n승인", two), prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=1, dropped=1))
        status = (self.folder / "status.md").read_text(encoding="utf-8")
        self.assertRegex(sub_docs.section(status, "요구사항 목록"), r"(?m)^- 요구사항 2\. 둘째\n  목표: .*\n  결과: 폐기 ")
        self.assertEqual(sub_docs.review_done_numbers(status), {"1", "2"})
        self.assertNotIn("### 구현안 2. 둘째", (self.folder / "spec.md").read_text(encoding="utf-8"))

    # 여러 번호의 폐기 줄은 요구사항을 모두 폐기하고, 마지막 줄의 번호 승인은 그 구현안만 기록하며 나열하지 않은 구현안은 기록하지 않는다.
    # 승인한 구현안이 폐기한 요구사항에 연결되면 아무것도 기록하지 않고, 직전 응답에 없는 승인 번호는 결과 문장에 알린다.
    def test_pick_and_drop_lines(self):
        status, spec = self.folder / "status.md", self.folder / "spec.md"
        start = self.proposal.index("## 구현안 1.")
        item = self.proposal[start:]
        six = self.proposal[:start] + "\n\n".join(
            item.replace("## 구현안 1. 값", f"## 구현안 {n}. 안{n}").replace("요구사항 1. 값", f"요구사항 {n}. 값") for n in range(1, 7))
        before = status.read_text(encoding="utf-8"), spec.read_text(encoding="utf-8")
        self.assertEqual(self.prompt("요구사항 5 폐기\n5 6 승인", six), prompt_hook.REASON_PICK_CONFLICT.format(task=TASK, numbers="5"))
        self.assertEqual((status.read_text(encoding="utf-8"), spec.read_text(encoding="utf-8")), before)

        self.assertEqual(self.prompt("요구사항 1 2 폐기\n5 6 9 승인", six),
                         prompt_hook.RECORDED_CONFIRMATION.format(task=TASK, count=2, dropped=2)
                         + " " + prompt_hook.NOTICE_PICK_MISSING.format(numbers="9"))
        items = sub_docs.requirement_items(status.read_text(encoding="utf-8"))
        self.assertEqual({n: items.get(n, ("", "", ""))[2] for n in range(1, 7)},
                         {1: "폐기", 2: "폐기", 3: "", 4: "", 5: "확정", 6: "확정"})
        self.assertEqual(re.findall(r"(?m)^### 구현안 (\d+)\.", spec.read_text(encoding="utf-8")), ["5", "6"])

    # 구현 문서 재구현 요청 절의 템플릿 예시 줄은 번호 검사에서 제외하고, 번호가 없는 실제 항목은 막는다.
    def test_reimplement_example_line(self):
        import sub_document
        numbers = {"1"}
        self.assertIsNone(sub_document.check_refs("- <수정 대상 경로>: <수정 위치> (구현안 <번호>)\n", numbers, "재구현 요청"))
        with self.assertRaises(ValueError):
            sub_document.check_refs("- tools/a.py: 함수 수정\n", numbers, "재구현 요청")

    # 재구현 선택지와 중단 선택지가 있는 중단 판정 요청 응답이다. reimplement는 재구현 선택지 계획안이다.
    def stop_response(self, reimplement="재구현 요청 1. hooks/a.py: check 함수"):
        options = [[reimplement, "차단 사유를 출력한다"], ["작업 중단", "구현안 1 보류"]]
        return response_text(self.root, "common-stop", json.dumps(
            ["선택 필요", "구현안 1", "수정 방식 선택", "https://example.com/a", "구현안 1", options]))

    # 중단 판정 요청 뒤 재구현 선택지 번호 답장만 구현 문서 재구현 요청 절에 기록하고, 다른 답장과 응답은 기록하지 않는다.
    def test_reimplement_by_stop_reply(self):
        spec = self.folder / "spec.md"
        spec.write_text(spec.read_text(encoding="utf-8").replace("### 구현안 <번호>. <구현안 이름>", "### 구현안 1. 이름"),
                        encoding="utf-8")
        before = spec.read_text(encoding="utf-8")
        reply = lambda text, response: prompt_hook.record_reimplement(
            {"prompt": text, "cwd": str(self.root), "agent_type": "director",
             "transcript_path": self.transcript([user("시작"), agent(response), user(text)])})
        for text, response in (("2", self.stop_response()), ("3", self.stop_response()), ("1", self.proposal),
                               ("1 승인", self.stop_response())):
            with self.subTest(text=text):
                self.assertIsNone(reply(text, response))
                self.assertEqual(spec.read_text(encoding="utf-8"), before)
        self.assertEqual(reply("1", self.stop_response("재구현 요청 9. hooks/a.py: check 함수")),
                         prompt_hook.REASON_REIMPLEMENT_NUMBER.format(task=TASK, number="9"))
        self.assertEqual(reply("1", self.stop_response()), prompt_hook.RECORDED_REIMPLEMENT.format(task=TASK, number="1"))
        body = sub_docs.section(spec.read_text(encoding="utf-8"), "재구현 요청")
        self.assertRegex(body, r"- hooks/a\.py: check 함수 \(구현안 1\) \(근거: 사용자 \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\)\n"
                               r"  - 기대 결과: 차단 사유를 출력한다")

    # 중단 유형 기록은 중단 판정 요청에 대한 번호나 사용자정의 계획 답장으로만 허용하고, 일반 답장은 거부한다.
    def test_stop_judgment_by_reply(self):
        import sub_judgment
        new, old = "- 중단 유형: 선택 필요\n", "- 중단 유형: <충족 불가>\n"
        for rows, allowed in (([agent(self.stop_response()), user("1")], True),
                              ([agent(self.stop_response()), user("0. 다른 방식으로 진행")], True),
                              ([agent(self.stop_response()), user("그건 아니에요")], False),
                              ([agent(self.proposal), user("1")], False)):
            with self.subTest(rows=rows):
                reason = sub_judgment.check_stage(new, old, self.transcript([user("시작"), *rows]))
                self.assertEqual(reason, None if allowed else sub_judgment.REASON_STOP_TYPE)

    # 중단 판정 요청에서 중단 후속 작업을 고른 답장만 중단 선택으로 판정한다.
    def test_stop_chosen(self):
        from sub_completion import stop_chosen
        from sub_session import read_session
        for text, expected in (("2", True), ("1", False), ("작업 중단", False)):
            with self.subTest(text=text):
                session = read_session(self.transcript([user("시작"), agent(self.stop_response()), user(text)]))
                self.assertEqual(stop_chosen(session, text), expected)

    # 재구현 선택은 질문 도구로 묻지 않는다.
    def test_reimplement_question_blocked(self):
        self.assertEqual(self.ask("재구현 요청 1. hooks/a.py: check 함수"), sub_question.REASON_REIMPLEMENT)

    # director 사용자 메시지에 주입한 템플릿별 입력 순서로 채운 값은 생성기 검사를 통과하고, 출처가 없는 한계 값은 생성기가 거부한다.
    def test_injected_order_passes_generator(self):
        from sub_record import record_requirements
        record_requirements(self.folder / "status.md", {1: "- 요구사항 1. 값\n  목표: 값"})
        context = prompt_hook.decide({"prompt": "질문", "cwd": str(self.root), "agent_type": "director", "transcript_path": ""})
        orders = dict(re.findall(r"(?m)^- ([\w-]+(?: 직접 제안)?): (\[.*\])$", context))
        self.assertIn("JSON 문자열 배열", context)
        self.assertIn("구현안별 값 배열", context)
        self.assertNotIn("implement-progress", context)
        self.assertIn("plan-design", orders)
        self.assertIn("plan-request", orders)
        self.assertIn("plan-report 직접 제안", orders)
        self.assertNotIn("implement-complete", orders)
        self.assertIn("common-stop", orders)
        self.assertNotIn("<사용자정의 계획>", orders["common-stop"])
        value = lambda name: ("https://example.com/a" if "URL" in name else "1" if name == "<번호>"
                              else "`a.py` 수정" if name == "<구현안의 구체적 작업 내용>" else "값")
        for name, order in orders.items():
            with self.subTest(name=name):
                form = name.split()[0]
                self.assertTrue(response_text(self.root, form, json.dumps([value(n) for n in json.loads(order)])))
        names = json.loads(orders["plan-confirmed"])
        values = [value(n) for n in names]
        limit = names.index("<설계 자체의 제약 | 없음>")
        values[limit], values[limit + 1] = "제약", "값"
        with self.assertRaisesRegex(ValueError, "템플릿 검사"):
            response_text(self.root, "plan-confirmed", json.dumps(values))

    # 구현 단계에서만 자유 형식 입력을 안내하고 진행 본문을 그대로 출력한다.
    def test_injected_progress_input(self):
        status = self.folder / "status.md"
        status.write_text(status.read_text(encoding="utf-8").replace("작업 단계: 계획", "작업 단계: 구현"), encoding="utf-8")
        context = prompt_hook.respond_context({"cwd": str(self.root)})
        self.assertIn("implement-progress: JSON 배열 대신 자유 형식 본문", context)
        self.assertNotIn("구현안별 값 배열", context)
        self.assertIn("검증 중입니다.", response_text(self.root, "implement-progress", "검증 중입니다."))

    # director 외 세션의 사용자 메시지에는 템플릿별 표준 입력 순서를 주입하지 않는다.
    def test_no_injection_outside_director(self):
        with patch.dict(os.environ, {"NESTLAB_AGENT": "buddy"}):
            context = prompt_hook.decide({"prompt": "질문", "cwd": str(self.root), "agent_type": "buddy", "transcript_path": ""})
        self.assertNotIn(prompt_hook.RESPOND_NOTICE, context or "")

    # 템플릿 검사는 생성기가 맡으므로 Stop hook은 칸이 빈 템플릿 형식 응답을 차단하지 않는다.
    def test_stop_skips_template_check(self):
        message = "[plan: design]\n\n## 설계 논의\n\n## 출처\n\n- https://example.com/a\n"
        data = {"last_assistant_message": message, "cwd": str(self.root), "agent_type": "director",
                "transcript_path": self.transcript([user("시작"), agent(message)])}
        self.assertIsNone(stop_hook.check(data, "claude", record=False))

    # 설계 논의 응답은 출처 절이 없거나 목록 줄이 아닌 출처, 없는 파일 출처가 있으면 Stop hook이 막는다.
    def test_stop_requires_design_sources(self):
        head = "[plan: design]\n\n## 설계 논의\n\n의견\n"
        for tail in ("", "\n## 출처\n\nhttps://example.com/a\n", "\n## 출처\n\n- missing.py:1\n"):
            with self.subTest(tail=tail):
                message = head + tail
                data = {"last_assistant_message": message, "cwd": str(self.root), "agent_type": "director",
                        "transcript_path": self.transcript([user("시작"), agent(message)])}
                self.assertRegex(stop_hook.check(data, "claude", record=False) or "", "설계 논의의 출처")

    # 설계 논의와 구현안 응답은 경과 문서에 기록된 요구사항 번호와 이름이면 통과하고, 없는 번호나 다른 이름이면 Stop hook이 막는다.
    def test_stop_requires_recorded_requirement_names(self):
        from sub_record import record_requirements
        record_requirements(self.folder / "status.md", {1: "- 요구사항 1. 값\n  목표: 값"})
        design = "[plan: design]\n\n## 설계 논의\n\n- 요구사항: {line}\n\n의견\n\n## 출처\n\n- https://example.com/a\n"
        for template in (design, self.proposal.replace("요구사항 1. 값", "{line}")):
            for line, blocked in (("요구사항 1. 값", False), ("요구사항 1. 다른 이름", True), ("요구사항 9. 값", True)):
                with self.subTest(form=template[:15], line=line):
                    message = template.replace("{line}", line)
                    data = {"last_assistant_message": message, "cwd": str(self.root), "agent_type": "director",
                            "transcript_path": self.transcript([user("시작"), agent(message)])}
                    reason = stop_hook.check(data, "claude", record=False) or ""
                    self.assertEqual(reason.startswith("요구사항 줄을 경과 문서와 맞추고"), blocked)

    # 요구사항 보고는 기존 목록 순서를 유지해 바뀐 미확정 항목을 제자리에서 교체하고, 새 번호는 보고 순서대로 끝에 추가하며,
    # 같은 원문으로 다시 보고한 확정과 폐기 항목은 결과 줄과 사용자 확인 시각을 유지한다.
    def test_report_keeps_order(self):
        from sub_record import put_requirements
        body = ("\n- 요구사항 1. 가\n  목표: 가\n  결과: 확정 (사용자 확인 시각: 2026-12-20 10:00:00)\n"
                "- 요구사항 2. 나\n  목표: 나\n"
                "- 요구사항 3. 다\n  목표: 다\n  결과: 폐기 (사용자 확인 시각: 2026-12-20 11:00:00)\n\n")
        report = {5: "- 요구사항 5. 마\n  목표: 마", 2: "- 요구사항 2. 새 나\n  목표: 새 나",
                  4: "- 요구사항 4. 라\n  목표: 라", 3: "- 요구사항 3. 다\n  목표: 다", 1: "- 요구사항 1. 가\n  목표: 가"}
        self.assertEqual(put_requirements(body, {}, "", report),
                         "\n- 요구사항 1. 가\n  목표: 가\n  결과: 확정 (사용자 확인 시각: 2026-12-20 10:00:00)\n"
                         "- 요구사항 2. 새 나\n  목표: 새 나\n"
                         "- 요구사항 3. 다\n  목표: 다\n  결과: 폐기 (사용자 확인 시각: 2026-12-20 11:00:00)\n"
                         "- 요구사항 5. 마\n  목표: 마\n"
                         "- 요구사항 4. 라\n  목표: 라\n\n")

    # 주입 지시가 안내한 응답 생성과 템플릿 출력은 승인 전에 실행되고, 문서 생성기의 템플릿 출력과 질문 템플릿 생성은 막힌다.
    def test_response_command_allowed_before_approval(self):
        root = HOOKS.parent
        responses, docs = "shared/tools/create_task_responses.py", "shared/tools/create_task_docs.py"
        allowed = [f"python {responses} plan-design", f"python {responses} --print-template question-task"]
        blocked = [f"python {docs} --print-template plan-design", f"python {responses} question-task"]
        for command in allowed:
            with self.subTest(command=command):
                self.assertIsNone(tool_hook.script_reason(command, root))
        for command in blocked:
            with self.subTest(command=command):
                self.assertEqual(tool_hook.script_reason(command, root), tool_hook.REASON_SCRIPT)

    # 요구사항 확인 기록이 없는 요구사항 절에 director가 사용자 확인 시각을 직접 쓰는 구현 문서 쓰기는 막힌다.
    def test_spec_stamp_without_record_is_denied(self):
        spec = (self.folder / "spec.md").read_text(encoding="utf-8")
        forged = spec.replace("### 구현안 <번호>. <구현안 이름>", "### 구현안 1. 이름").replace("<확정 답의 기록 시각>", "2026-11-24 00:00:00")
        self.assertEqual(self.write("spec.md", forged), sub_scope.REASON_SPEC_LOCKED)


if __name__ == "__main__":
    unittest.main()
