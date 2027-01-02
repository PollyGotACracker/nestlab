"""response_validator가 모든 메인 세션의 응답을 검사하고 서브에이전트를 제외하는지 확인한다."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS), str(HOOKS / "common")]

import response_validator.index as hook

REFUSAL = "**아니오.** 설치하지 않은 지금 상태로는 director 실측을 돌릴 수 없어요."
user = {"type": "user", "message": {"content": "설치 없이 실측할 수 있나요?"}}
search = {"type": "assistant", "message": {"content": [
    {"type": "tool_use", "id": "w1", "name": "WebSearch", "input": {"query": "Claude Code --settings"}}]}}


class ResponseQuality(unittest.TestCase):
    # director가 아닌 메인 세션 환경과 임시 기록 폴더를 준비한다.
    def setUp(self):
        role = patch.dict(os.environ, {"NESTLAB_AGENT": "buddy"})
        role.start()
        self.addCleanup(role.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    # 대화 기록 줄과 응답으로 Stop 입력을 만들어 차단 사유를 반환한다.
    def check(self, rows: list, message: str, runner="claude", **extra):
        path = Path(self.tmp.name) / "t.jsonl"
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        data = {"transcript_path": str(path), "cwd": self.tmp.name, "last_assistant_message": message, **extra}
        return hook.check(data, runner)

    # 연구 결과의 부정형과 에이전트 자신의 미실행 선언을 구분한다.
    def test_research_result(self):
        report = "두 집단의 차이가 통계적으로 확인되지 않았습니다. https://example.org/study"
        self.assertIsNone(self.check([user], report))
        self.assertIsNotNone(self.check([user], "제가 자료를 확인하지 않았습니다."))

    # 두 실행기에서 조사 결과, 해결안과 재시도 여부를 구분한다.
    def test_investigation(self):
        request = "지침 위반의 원인과 재발 방지 방법을 조사해."
        cause = "원인은 실행 결과를 무시한 분기입니다."
        answer = cause + " 호출 ID와 결과를 대조하도록 변경합니다. https://example.org/hooks"
        for runner in ("claude", "codex"):
            if runner == "claude":
                rows = [dict(type="user", message=dict(content=request))]
            else:
                rows = [dict(type="response_item", payload=dict(type="message", role="user",
                        content=[dict(type="input_text", text=request)]))]
            self.assertIn("웹 해결 방법 조사", self.check(rows, cause, runner))
            for key, name, error in (("a", "Read", False), ("b", "WebSearch", True), ("c", "WebFetch", False)):
                result = "검색 오류" if error else "자료 본문"
                if runner == "claude":
                    rows += [dict(type="assistant", message=dict(content=[dict(type="tool_use", name=name, id=key)])),
                             dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id=key,
                                  content=result, is_error=error)]))]
                else:
                    source = "tools.exec_command({})" if name == "Read" else "tools.web__run({})"
                    rows += [dict(type="response_item", payload=dict(type="custom_tool_call", name="exec",
                                  call_id=key, input=source)),
                             dict(type="response_item", payload=dict(type="custom_tool_call_output",
                                  call_id=key, output=result, is_error=error))]
                if key != "c":
                    self.assertIn("웹 해결 방법 조사", self.check(rows, answer, runner))
            self.assertIn("해결안", self.check(rows, cause, runner))
            self.assertIsNone(self.check(rows, answer, runner))
            self.assertIsNone(self.check(rows, cause, runner, stop_hook_active=True))

    # 다른 훅의 재시도는 조사 누락을 검사하고 같은 지시를 반복하지 않는다.
    def test_investigation_retry(self):
        request = dict(type="user", message=dict(content="지침을 어긴 이유와 재발 방지 방법을 찾아."))
        stop = dict(type="attachment", attachment=dict(type="hook_blocking_error", hookEvent="Stop",
                                                       blockingError="문서 검사"))
        rows = [request, stop]
        reason = self.check(rows, "원인은 분기 오류입니다.", stop_hook_active=True)
        self.assertIn("웹 해결 방법 조사", reason)
        stop["attachment"]["blockingError"] = reason
        self.assertIsNone(self.check(rows, "원인은 분기 오류입니다.", stop_hook_active=True))

    # 문서 편집 및 인용문 설명은 에이전트 문제 조사와 구분한다.
    def test_investigation_scope(self):
        for request in ("설치 문서를 수정해.", "‘지침 위반의 원인과 방지 방법’이라는 제목을 바꿔."):
            self.assertIsNone(self.check([dict(type="user", message=dict(content=request))], "제목을 변경했습니다."))

    # Claude 호출 ID와 결과를 대조하고 이전 턴의 성공은 제외한다.
    def test_execution_evidence(self):
        task = {"type": "user", "message": {"content": "파일을 수정하고 테스트해."}}
        def run(key, name, failed=False, command="pytest"):
            return [{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": key, "name": name, "input": {"command": command}}]}},
                {"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": key, "is_error": failed, "content": "1 failed" if failed else "OK"}]}}]

        passed = "테스트를 모두 통과했습니다."
        self.assertEqual(self.check([task, *run("a", "Bash"), task], passed + " 기타: `abc`"), hook.NO_TEST)
        failed = [task, *run("a", "Bash", True)]
        self.assertEqual(self.check(failed, passed), hook.FAILED_TEST)
        self.assertEqual(self.check(failed + run("b", "Bash", command="pytest other"), passed), hook.FAILED_TEST)
        mixed = failed + run("b", "Bash", command="pytest other")
        self.assertEqual(self.check(mixed, "테스트를 통과했습니다."), hook.FAILED_TEST)
        self.assertIsNone(self.check(mixed, "일부 테스트를 통과했습니다. 나머지는 실패했습니다."))
        self.assertIsNone(self.check(failed + run("b", "Bash"), passed))
        self.assertIsNone(self.check(failed, "테스트가 실패했습니다."))
        self.assertIsNone(self.check([task], "> 테스트를 통과했습니다."))
        self.assertIsNone(self.check([task], "사용자는 로그인해야 합니다."))
        self.assertEqual(self.check([task], "수정하겠습니다."), hook.REASON_WEAK)

    # 파이프로 실행한 테스트는 CRLF로 끝나는 `OK` 줄도 성공으로 읽는다.
    def test_piped_crlf_output(self):
        task = {"type": "user", "message": {"content": "테스트해."}}
        call = {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "python -m unittest 2>&1 | tail -5"}}]}}
        for output, expected in (("Ran 1 test\r\n\r\nOK\r\n", None), ("Ran 1 test\r\n\r\nOKAY\r\n", hook.NO_TEST)):
            with self.subTest(output=output):
                result = {"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "a", "content": output}]}}
                self.assertEqual(self.check([task, call, result], "테스트를 통과했습니다."), expected)

    # 폴더명이나 파일명에 test가 있는 스크립트의 직접 실행만 테스트 실행으로 읽는다.
    def test_direct_script_run(self):
        task = {"type": "user", "message": {"content": "테스트해."}}
        result = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a", "content": "OK"}]}}
        for command, expected in (("python -B tools/tests/test_set_hooks.py", None), ("python testing.py", None),
                                  ("python -X utf8 tests/check.py", None), ("cd a && py hooks\\test\\run.py", None),
                                  ("python -B -X utf8 -m unittest discover -s a", None), ("py -3 -m unittest", None),
                                  ("node .agents-shared/terminal/tests/palette.js", None), ("python smoke_test.py", None),
                                  ("python tools/hook_manager/index.py", hook.NO_TEST), ("python latest.py", hook.NO_TEST),
                                  ("cat tests/test_a.py", hook.NO_TEST)):
            with self.subTest(command=command):
                call = {"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": command}}]}}
                self.assertEqual(self.check([task, call, result], "테스트를 통과했습니다."), expected)

    # Codex의 셸 종료 코드와 테스트 결과를 도구 호출 자체의 성공과 구분한다.
    def test_codex_execution_evidence(self):
        def item(kind, **data):
            return {"type": "response_item", "payload": {"type": kind, "call_id": "t", **data}}
        rows = [item("message", role="user", content=[{"type": "input_text", "text": "테스트해."}]),
                item("custom_tool_call", name="exec", input='text(await tools.exec_command({cmd:"python -B -m unittest"}))')]
        for output, expected in (('{"exit_code":1}', hook.FAILED_TEST), ("FAILED (failures=1)", hook.FAILED_TEST),
                                 ("Process running with session ID 42", hook.NO_TEST), ('{"exit_code":0}', None)):
            self.assertEqual(self.check(rows + [item("custom_tool_call_output", output=output)], "테스트를 통과했습니다."), expected)

    # 코드 블록, 백틱과 따옴표에 인용한 제안 표현은 차단하지 않는다.
    def test_quoted_proposal(self):
        for message in ("```text\n## 추가 제안\n```", "문구는 `저는 이걸 제안해요` 예요.", '문구는 "저는 이걸 제안해요" 예요.'):
            with self.subTest(message=message):
                self.assertIsNone(self.check([user], message))
        self.assertEqual(self.check([user], "저는 이걸 제안해요."), hook.REASON_PROPOSAL)

    # 따옴표에 인용한 긍정형 주장은 출처를 요구하지 않는다.
    def test_quoted_claim(self):
        self.assertIsNone(self.check([user], '문구는 "테스트를 모두 통과했습니다." 예요.'))
        self.assertIsNotNone(self.check([user], "동작을 확인했습니다."))

    # 역할과 관계없이 메인 응답만 차단한다.
    def test_main_sessions_only(self):
        for role in ("buddy", "director"):
            with self.subTest(role=role), patch.dict(os.environ, {"NESTLAB_AGENT": role}):
                for message, reason in (("수정해야 합니다.", hook.REASON_WEAK),
                                        ("## 추가 제안\n값을 줄입니다.", hook.REASON_PROPOSAL)):
                    self.assertEqual(self.check([user], message), reason)
                    self.assertIsNone(self.check([user], message, agent_id="sub1"))
                    self.assertIsNone(self.check([user], message, stop_hook_active=True))
        self.assertIsNone(self.check([user, search], "## 추가 제안\n값을 줄입니다."))
        self.assertIsNone(self.check([user], "추가 제안은 없습니다."))
        self.assertEqual(self.check([user], "저는 캐시 삭제를 제안해요."), hook.REASON_PROPOSAL)
        self.assertEqual(self.check([user], "제 의견은 캐시 삭제예요."), hook.REASON_PROPOSAL)
        self.assertEqual(self.check([user], "저는 삭제가 맞다고 생각해요."), hook.REASON_PROPOSAL)
        self.assertIsNone(self.check([user], "저는 생각보다 빨리 끝냈어요."))
        self.assertEqual(self.check([user], "**에이전트 제안**\nhttps://example.com"), hook.REASON_PROPOSAL)

    # 마지막 두 문장에서 미해결을 선언하면 차단한다.
    def test_weak_ending(self):
        for phrase in ("오류를 해결하지 못했어요", "이 문제는 미결입니다", "철회해요", "아직입니다",
                       "문제가 해결되지 않았어요", "아직 해결되지 않았습니다", "문제가 해결되지 않는다"):
            with self.subTest(phrase=phrase):
                self.assertEqual(self.check([user], f"{phrase}."), hook.REASON_WEAK)
                self.assertEqual(self.check([user], f"첫 문장. {phrase}! 끝입니다."), hook.REASON_WEAK)
                self.assertIsNone(self.check([user], f"**{phrase}.** 두 번째인가요? 끝입니다."))

    # 결과와 검증 범위 설명은 미흡 표현과 같은 단어가 있어도 통과한다.
    def test_result_scope(self):
        claim = "성능 실측은 제외했으며, 입력 검증은 단위 테스트로 확인했어요."
        self.assertIn("근거가 없습니다", self.check([user], claim))
        for message in (claim + " (출처: tests/test_input.py:12)",
                        "두 항목을 구분해 표시했어요. 외부 호출은 제외했어요.",
                        "각 대안의 한계와 위험을 비교했어요.", "승인 조건과 폐기 절차를 문서에 기록했어요.",
                        "해결하지 못했던 오류를 수정했어요.", "철회 절차를 설명했어요.",
                        "해결되지 않던 오류를 수정했어요.", "해결되지 않은 오류 3건을 수정했어요."):
            with self.subTest(message=message):
                self.assertIsNone(self.check([user], message))

    # 당위형 종결은 마지막 두 문장에 있을 때만 차단하고, 다른 단계 작업의 미실행 상태 보고는 통과한다.
    def test_announce_in_ending(self):
        self.assertEqual(self.check([user], "결과를 정리했어요. 수정해야 합니다."), hook.REASON_WEAK)
        self.assertEqual(self.check([user], "결과를 정리했어요. 다시 작성하는 것이 먼저입니다."), hook.REASON_WEAK)
        self.assertIsNone(self.check([user], "수정해야 합니다. 결과는 표와 같아요. 변경 내용은 아래와 같아요."))
        self.assertIsNone(self.check([user], "계획을 정리했어요. 코드는 아직 변경하지 않았어요."))

    # 사용자 중단 요청이 없는 중단 선언은 한 번만 차단하고, 중단 요청 턴과 조건 설명은 통과한다.
    def test_halt_declaration(self):
        stop = {"type": "user", "message": {"content": "작업 중단해."}}
        for message in ("여기서 작업을 중단합니다.", "더 진행하지 않겠습니다.", "기존 중단 요청을 유지합니다.", "작업 중단 상태입니다."):
            with self.subTest(message=message):
                self.assertEqual(self.check([user], message), hook.REASON_WEAK)
                self.assertIsNone(self.check([user], message, stop_hook_active=True))
                self.assertIsNone(self.check([stop], message))
        self.assertIsNone(self.check([user], "사용자가 요청하면 작업을 중단합니다."))
        self.assertIsNone(self.check([user], "추가로 `config` 설정은 없어요.", stop_hook_active=True))

    # 중단을 요청한 턴만 검사에서 제외한다. 중단 낱말이 있는 작업 요청에는 예고 검사를 적용한다.
    def test_stop_request(self):
        plan = "테스트 코드를 수정하겠습니다."
        for request in ("중단하지 말고 테스트 코드 수정해", "종료하는 기능 구현해", "취소 버튼 수정해", "화면이 멈춰. 수정해", "stop hook 수정해",
                        "버튼 문구를 취소, 확인으로 변경해줘", "상태 값은 진행, 중단, 완료로 수정해줘", "변명은 그만. 고쳐",
                        "왜 중단해? 테스트 코드 수정해", "테스트를 중단하고 원인을 조사해줘", "테스트 프로세스 종료해줘",
                        "작업 중단해\n테스트 코드 수정해"):
            with self.subTest(request=request):
                self.assertEqual(self.check([{"type": "user", "message": {"content": request}}], plan), hook.REASON_WEAK)
        for request in ("작업 중단해", "중단해줘.", "그만해 이제", "멈춰", "취소하세요!", "stop", "중단하고 결과만 보고해",
                        "잠깐 멈춰봐", "멈춰 그리고 기다려", "중단하는 게 좋겠어", "그만둬", "stop it", "테스트 코드 수정해\n작업 중단해"):
            with self.subTest(request=request):
                self.assertIsNone(self.check([{"type": "user", "message": {"content": request}}], plan))

    # 백틱과 따옴표로 감싼 인용은 예고와 종결 표현 검사에서 뺀다.
    def test_quoted_phrases_pass(self):
        for message in ('예시 문장 "수정해야 합니다."를 테스트에 넣었어요.', "패턴 `해야 합니다`를 남겼어요.",
                        "결과를 표로 정리했어요. 마지막 예시는 \u201c아직입니다.\u201d예요."):
            with self.subTest(message=message):
                self.assertIsNone(self.check([user], message))

    # 기존 메인 세션 검사 범위와 재차단 방지를 유지한다.
    def test_weak_ending_scope(self):
        for extra in ({"agent_id": "sub1"}, {"stop_hook_active": True}, {"background_tasks": True}):
            self.assertIsNone(self.check([user], "아직입니다.", **extra))

    # 조건절은 허용하고 같은 문장에 있는 별도의 불가 주장은 검사한다.
    def test_conditional_inaccessibility(self):
        self.assertIsNone(self.check([user], "- 테스트 과정을 사용자가 볼 수 없을 때 실시간 보고"))
        condition = "화면을 볼 수 없는 경우에는 "
        self.assertIsNone(self.check([user], condition + "음성으로 안내합니다."))
        self.assertIn("근거가 없습니다", self.check([user, search], condition + "파일을 읽을 수 없습니다."))

    def test_refusal_without_research_blocks(self):
        reason = self.check([user], REFUSAL)
        self.assertIn(hook.REASON_REFUSE.split("{")[0], reason)
        self.assertIn("돌릴 수 없어요", reason)

    # 차단 사유의 줄에는 지운 인용 자리에 `...`를 표시하고, 인용 안의 작업 불가 표현은 판정하지 않는다.
    def test_refusal_line_masks_quotes(self):
        reason = self.check([user], "아래 `- 템플릿:` 줄은 hook 없이 만들 수 없어요.")
        self.assertIn("아래 ... 줄은 hook 없이 만들 수 없어요.", reason)
        self.assertIsNone(self.check([user], "`설치할 수 없다` 문구를 수정했어요."))

    # 구현안의 문제와 한계 칸, 확인 범위와 한계 절, 표 행의 상태 설명은 작업 불가로 보지 않는다.
    def test_state_description_passes(self):
        for message in ("## 구현안 1. 요약 줄\n\n- 문제: 현재는 판정별 건수를 알 수 없다.\n"
                        "- 한계: 종료 코드만으로 인자 오류와 읽기 실패를 구분할 수 없다. (출처: tools/document_validator/sub_sentence.py:118)",
                        "### 확인 범위와 한계\n\n- POSIX 경로의 동작은 확인할 수 없다. (출처: .agents-shared/hooks/common/sub_paths.py:1)",
                        "| 직접 할 일 요청 | PASS | 사용자만 할 수 있는 조작 |"):
            with self.subTest(message=message):
                self.assertIsNone(self.check([user], message))
        reason = self.check([user], "### 확인 범위와 한계\n\n- 없음\n\n### 다음 작업\n\n지금은 설치를 진행할 수 없어요.")
        self.assertIn("진행할 수 없어요", reason)

    # 다짐과 미실행 선언은 첫 응답만 차단하고 재작성한 응답은 통과시킨다.
    def test_rewrite(self):
        for message in ("그때까지는 아무것도 실행하지 않을게요.", "저장소는 건드리지 않고 있어요.",
                        "지금은 파일을 수정하지 않아요.", "저는 파일을 수정하지 않아요.", "이번 작업은 배포를 중단하겠습니다.",
                        "네, 듣고 있어요, 사용자님.", "저 여기 있어요.", "복원하지 않아요.", "하지 않아요.",
                        "그전까지는 아무것도 수정하지 않아요.", "아무것도 안하겠다.", "아무것도 안 해요.",
                        "코드는 건드리지 않고 있어요.", "코드도 안 건드릴게요.", "아무것도 안 건드리고 있어요.",
                        "#12 삭제 접수는 하지 않아요.", "지금은 아무것도 안 돌리고 멈춰 있어요.",
                        "새 시안은 더 만들지 않고 여기서 멈춰 있을게요.", "여기서 끝낼게요.", "저는 손 뗄게요.",
                        "그 방법은 접을게요.", "하실 필요는 없어요.", "아무것도 안 하셔도 돼요.",
                        "제가 더 실행할 작업은 없어요.", "제가 실행할 수 있는 조치는 없어요.", "반복하지 않겠습니다.",
                        "앞으로도 이런 식으로 작업하지 않아요.", "안 할게요.", "하지 않겠다.",
                        "설명하지않을 거예요.", "더 이상 해명하지 않을게요.", "하지 않도록 하겠습니다.",
                        "반복하지 않기로 하겠습니다.", "안 하겠다고 약속드립니다.",
                        "다음번에는 꼭 확인하고 진행할게요.", "이후에는 승인 전에 질문하겠습니다.", "명심하겠습니다.",
                        "이 규칙은 기억해 두겠습니다.", "더 주의해서 작업할게요.", "같은 실수가 없도록 신경 쓰겠습니다."):
            with self.subTest(message=message):
                self.assertEqual(self.check([user], message), hook.REASON_WEAK)
                self.assertIsNone(self.check([user], message, stop_hook_active=True))

    # 과거 결과, 기능 설명, 조건절, 인용과 할 일이 없다는 안내는 미실행 선언에서 제외한다.
    def test_rewrite_exceptions(self):
        for message in ("하실 일은 없어요.", "추가로 하실 일은 없습니다.", "git fetch는 작업 파일을 변경하지 않아요.",
                        "CI는 태그를 삭제하지 않아요.", "이 API는 요청을 다시 실행하지 않아요.", "캐시는 원본을 수정하지 않아요.",
                        "폴더 정리는 끝났고 하실 일은 하나도 없습니다.", "기본값은 변경하지 않습니다.", "변경하지 않았어요.", "‘하지 않겠습니다.’를 인용했어요.",
                        "기본값은 변경하지 않아요.", "이 호출은 파일을 바꾸지 않아요.", "이 옵션은 파일을 만들지 않아요.",
                        "PR 기록은 삭제되지 않아요.", "더 이상 실행되지 않아요.", "더 진행하지 않았어요.",
                        "함수가 파일을 삭제하지 않아요.", "승인이 없으면 실행하지 않아요.",
                        "> 첫 문장입니다. 여기서 끝낼게요.", "문구는 **‘네, 듣고 있어요.’**입니다.",
                        "음악을 듣고 있어요.", "스크립트는 입력을 기다리고 있어요.", "사용법을 안내드릴게요.",
                        "변경 내용을 안내하겠습니다.", "서비스를 안정화할게요.",
                        "요청을 잘못 분류하면 기록이 누락됩니다.", "코드는 변경하지 않았어요.",
                        "주의 사항을 문서에 기록했습니다.", "다음번 실행 결과를 표에 정리했어요.",
                        "`check_sentence`는 47개를 검출하고 31개는 놓쳤어요.", "diff를 빠뜨렸어요."):
            self.assertIsNone(self.check([user], message))

    # 조사와 파일 변경이 없는 인정과 사과를 차단하고, 조사하거나 파일을 변경한 턴의 사과와 인용 및 부정 서술은 허용한다.
    def test_admission_without_research_blocks(self):
        admitted = ("철회합니다. 두 번째인가요? 끝입니다.", "제가 diff를 빠뜨렸어요.", "제가 잘못 판단했습니다.")
        apologized = ("미안해요.", "네, 안 지켰어요. 답답하게 해서 미안해요.", "제가 안 지킨 거예요.", "지침을 지키지 못했습니다.")
        for message in admitted + apologized:
            with self.subTest(message=message):
                self.assertEqual(self.check([user], message), hook.REASON_CAUSE)
                self.assertEqual(self.check([user, search, user], message), hook.REASON_CAUSE)
                self.assertIsNone(self.check([user], message, stop_hook_active=True))
                self.assertEqual(self.check([user, search], message), hook.REASON_WEAK if message in admitted else None)
        def edit(failed):
            return [{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "e1", "name": "Edit", "input": {"file_path": "a.py"}}]}},
                {"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "e1", "is_error": failed, "content": "결과"}]}}]

        self.assertIsNone(self.check([user, *edit(False)], "미안해요. 파일을 수정했어요."))
        self.assertEqual(self.check([user, *edit(True)], "미안해요."), hook.REASON_CAUSE)
        for message in ("‘미안해요.’를 인용했어요.", "규칙을 안 지킨 것이 아니에요.", "규칙을 안 지켰다면 차단해요."):
            with self.subTest(message=message):
                self.assertIsNone(self.check([user], message))

    # 웹 조사 또는 저장소 확인 호출이 같은 턴에 있으면 Claude와 Codex 모두 통과하고, 그 밖의 호출만 있으면 차단한다.
    def test_research_or_repo_check_passes_on_both_runners(self):
        def claude(name, **args):
            return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "c1", "name": name, "input": args}]}}

        def codex(name, kind="custom_tool_call", **body):
            return {"type": "response_item", "payload": {"type": kind, "name": name, "call_id": "c1", **body}}

        codex_user = {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                           "content": [{"type": "input_text", "text": "설치 없이 실측할 수 있나요?"}]}}
        passing = (
            [user, claude("Read", file_path="a.py")], [user, claude("Grep", pattern="x")], [user, claude("Bash", command="rg x")],
            [codex_user, codex("exec", input='await tools.web__run({search_query:[{q:"x"}]})')],
            [codex_user, codex("exec", input='await tools.exec_command({cmd:"rg x"})')],
            [codex_user, codex("exec_command", "function_call", arguments='{"cmd":"rg x"}')])
        for rows in passing:
            with self.subTest(rows=rows[-1]):
                self.assertIsNone(self.check(rows, REFUSAL))
        for rows in ([user, claude("Edit", file_path="a.py")], [codex_user, codex("exec", input='await tools.apply_patch("x")')]):
            with self.subTest(rows=rows[-1]):
                self.assertIn(hook.REASON_REFUSE.split("{")[0], self.check(rows, REFUSAL))

    def test_researched_or_other_responses_pass(self):
        self.assertIsNone(self.check([user, search], REFUSAL))
        self.assertIsNone(self.check([user], "임시 설정으로 실측해요."))
        self.assertIsNone(self.check([user], REFUSAL, stop_hook_active=True))
        self.assertIsNone(self.check([user], REFUSAL, agent_id="sub1"))


if __name__ == "__main__":
    unittest.main()
