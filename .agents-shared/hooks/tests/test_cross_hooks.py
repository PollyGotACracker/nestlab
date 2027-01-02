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
sys.path[:0] = [str(HOOKS), str(HOOKS / "common"), str(HOOKS.parent / "tools")]

import context_monitor.index as context_hook
import tool_guard.index as tool_hook
import permission_handler.index as permission
from sub_task_launchers import launcher_files
import sub_docs
import sub_scope
import result_recorder.index as reports
from sub_task_docs import create

TASK = "20261124-120000-cross"


# 템플릿의 자리표시자와 생성기가 채우는 요구사항 자리를 값으로 채운다. 출처 자리는 URL, 번호 자리는 1이다.
def fill(text: str) -> str:
    text = text.replace("<파일:행 | URL>", "https://example.com/a")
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
    # 생성기로 만든 작업 로그와 director 세션 환경을 준비한다.
    def setUp(self):
        role = patch.dict(os.environ, {"NESTLAB_AGENT": "director"})
        role.start()
        self.addCleanup(role.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        create(self.root, TASK, "교차", ("status", "research", "refute", "implement"))
        self.folder = self.root / ".agent-logs" / "task" / TASK
        self.seq = 0

    # 대화 기록 파일 경로를 새로 만든다.
    def transcript(self, rows: list) -> str:
        self.seq += 1
        return save(self.root / f"t{self.seq}.jsonl", rows)

    # director의 작업 로그 쓰기를 PreToolUse hook으로 판정한다. 허용이면 None이다.
    def write(self, name: str, content: str):
        data = {"tool_name": "Write", "tool_input": {"file_path": str(self.folder / name), "content": content},
                "cwd": str(self.root), "agent_type": "director",
                "transcript_path": self.transcript([user("작업 로그 작성")])}
        return tool_hook.check(data, "claude")

    # 생성기 템플릿으로 만든 작업 로그 네 종류의 원문 쓰기는 PreToolUse hook을 통과한다.
    def test_generated_docs_pass_write_hook(self):
        for name in ("status.md", "implement.md", "research.md", "refute.md"):
            with self.subTest(name=name):
                self.assertIsNone(self.write(name, (self.folder / name).read_text(encoding="utf-8")))

    # 작업 로그의 제목 오류는 문서별 도움말로 안내한다.
    def test_document_help(self):
        for kind in ("status", "implement", "research", "refute"):
            name = kind + ".md"
            body = (self.folder / name).read_text(encoding="utf-8")
            reason = self.write(name, body + "\n## 잘못된 절\n")
            self.assertIn(f"nestlab task docs {kind} --help", reason)

    # 검증 결과와 원인 분석의 출처 기준을 구분한다.
    def test_status_source(self):
        result = "## 검증 결과\n- 확인 범위와 한계: 임시 프로젝트에서 실행했다."
        self.assertIsNone(sub_docs.constraint_reason(result, "status"))
        reason = sub_docs.constraint_reason("## 원인 분석\n- 원인: 설정 오류", "status")
        self.assertIn("nestlab task docs status --help", reason)

    # 외부 저장소에서 같은 이름의 폴더에 Python 파일을 작성할 수 있다.
    def test_external_write(self):
        for folder in ("hooks", "tools", ".agents-shared/hooks", ".agents-shared/tools"):
            with self.subTest(folder=folder):
                self.assertIsNone(sub_scope.check_write({"cwd": str(self.root)}, "assistant", [self.root / folder / "demo.py"]))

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
        # 마지막 응답으로 제출한 반증 결과는 두 도구에서 같은 회차에 저장한다.
        parent = self.transcript([{"type": "agent-setting", "agentSetting": "rio"}])
        child = self.transcript([user(f"task: refute\ninput: .agent-logs/task/{TASK}/refute.md")])
        data = {"agent_type": "ricky", "agent_id": "a1", "last_assistant_message": verdict, "cwd": str(self.root),
                "transcript_path": parent, "agent_transcript_path": child}
        for runner in ("claude", "codex"):
            with self.subTest(runner=runner):
                self.assertIsNone(reports.save(data, runner))
                self.assertEqual(sub_docs.loop_count(refute.read_text(encoding="utf-8")), 1)

    # 결과 저장은 director가 배정한 실행만 검사한다.
    def test_report_save_checks_director_assignment_only(self):
        data = {"agent_type": "researcher", "last_assistant_message": "답변", "cwd": str(self.root)}
        main = self.transcript([{"type": "agent-setting", "agentSetting": "nico"}, user("질문")])
        self.assertIsNone(reports.save({**data, "transcript_path": main}, "claude"))
        parent = self.transcript([{"type": "agent-setting", "agentSetting": "rio"}])
        child = self.transcript([user("조사 요청")])
        assigned = {**data, "transcript_path": parent, "agent_id": "a1", "agent_transcript_path": child}
        self.assertIsNone(reports.save(assigned, "claude"))
        self.assertIsNone(reports.save(assigned, "codex"))

    # 조사만 요청한 작업에서는 반증 문서를 생성하지 않는다.
    def test_research_without_refutation(self):
        target = self.root / "refute.md"
        reports.write_claims(target, "- 주장 1: 조사 결과 (출처: https://example.com/a)")
        self.assertFalse(target.exists())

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

    # 기록은 경과 문서가 있을 때만 지시한다. 같은 초과 구간에서는 안내를 생략하고 기준 미만으로 내려간 뒤에는 다시 지시한다.
    def test_context_reminder_after_compaction(self):
        high = {"type": "assistant", "message": {"usage": {"input_tokens": 200000}}}
        low = {"type": "assistant", "message": {"usage": {"input_tokens": 9000}}}
        data = {"cwd": str(self.root), "agent_type": "director", "transcript_path": self.transcript([high])}
        reason, notice = context_hook.check(data)
        self.assertEqual(reason, "컨텍스트가 200,000 토큰 이상입니다. 진행 중인 작업이 있으면 작업 로그에 결정 사항, 현재 결과와 다음 작업을 기록하십시오.")
        with patch.object(context_hook, "selected_status", return_value=None):
            self.assertEqual(context_hook.check(data), (reason, notice))
        stop = {"type": "attachment", "attachment": {"type": "hook_blocking_error", "hookName": "Stop",
                "blockingError": {"blockingError": reason}}}
        shown = {"type": "attachment", "attachment": {"type": "hook_system_message", "hookName": "Stop", "content": notice}}
        asked = {"type": "attachment", "attachment": {"type": "hook_additional_context", "hookName": "PostToolUse:Bash",
                 "content": [context_hook.REQUEST]}}
        for rows, expected in [([high, stop, shown, high], (None, None)), ([high, stop, shown, low], (None, None)),
                               ([high, asked, high], (None, context_hook.USER_NOTICE)),
                               ([high, stop, shown, low, high], (reason, notice))]:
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
                        self.assertEqual(context_hook.context_usage(str(path), runner)[0], 250000)

    # 작업 중인 메인 세션은 역할에 관계없이 기록과 압축을 안내한다.
    def test_compact_notice_audience(self):
        data = {"cwd": str(self.root), "transcript_path": self.transcript([user("시작")])}
        guide = "컨텍스트가 200,000 토큰 이상입니다. 사용자에게 compact 실행을 안내하십시오."
        with patch.object(context_hook, "context_usage", return_value=(200000, float("inf"), "")):
            for role in ("assistant", "director", "worker", "documenter", "researcher", "reviewer"):
                for runner in ("claude", "codex"):
                    with self.subTest(role=role, runner=runner):
                        current = {**data, "agent_type": role, "hook_event_name": "PostToolUse"}
                        self.assertEqual(context_hook.check(current, runner)[1], guide)
                        self.assertTrue(context_hook.handoff(current, runner))

    # 설치한 실행 파일과 일치하는 작업 커맨드만 허용하고 변조된 실행 파일은 거부한다.
    def test_task_launcher(self):
        with patch.object(permission, "TASK_DOCS_HOME", self.root):
            for path, body in launcher_files(self.root).items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body.encode("utf-8"))
                with patch("sub_task_launchers.shutil.which", return_value=str(path)):
                    command = f"{path.name} task responses --print question-task"
                    self.assertIsNone(tool_hook.script_reason(command, self.root))
                    self.assertTrue(permission.task_docs_command(f"{path.name} task select -t {TASK}", self.root))
                    self.assertTrue(permission.task_docs_command(f"{path.name} task docs -t {TASK} -T 제목 implement", self.root))
                    self.assertFalse(permission.task_docs_command(f"{path.name} hook --help", self.root))
                    self.assertFalse(permission.task_docs_command(f"{path.name} task unknown --help", self.root))
                    path.write_bytes(b"modified")
                    self.assertEqual(tool_hook.script_reason(command, self.root), tool_hook.REASON_SCRIPT)

    # 응답과 질문 생성 및 조회를 허용하고 작업 로그 관리자와 미등록 템플릿의 조회는 차단한다.
    def test_response_commands(self):
        root = HOOKS.parents[1]
        responses = ".agents-shared/tools/task_response_generator/index.py"
        docs = ".agents-shared/tools/task_log_manager/index.py"
        allowed = [f"python -B {responses} common-measure", f"python -B {responses} --print question-task",
                   f"python -B {responses} -p question-task"]
        blocked = [f"python -B {docs} --print common-measure",
                   f"python -B {responses} -p unknown"]
        for command in allowed:
            with self.subTest(command=command):
                self.assertIsNone(tool_hook.script_reason(command, root))
        for command in blocked:
            with self.subTest(command=command):
                self.assertEqual(tool_hook.script_reason(command, root), tool_hook.REASON_SCRIPT)

if __name__ == "__main__":
    unittest.main()
