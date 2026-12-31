"""Markdown 문서 수정 후 전체 읽기와 diff, 문장, 링크 검사를 검증한다."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS), str(HOOKS / "common")]

import document_inspector.index as hook

START = datetime(2026, 12, 18, 3, 0, 0, tzinfo=timezone.utc)


# 기준 시각에서 seconds초 뒤의 기록 timestamp 문자열이다.
def at(seconds: int) -> str:
    return (START + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


# 사용자 메시지, 도구 호출, 도구 결과, Stop 차단 기록 줄이다.
user = lambda text, s=0: {"type": "user", "timestamp": at(s), "message": {"content": text}}
call = lambda name, tin, s=1, i="c1": {"type": "assistant", "timestamp": at(s), "message": {"content": [
    {"type": "tool_use", "id": i, "name": name, "input": tin}]}}
result = lambda s=2, i="c1": {"type": "user", "timestamp": at(s), "message": {"content": [
    {"type": "tool_result", "tool_use_id": i, "content": "ok"}]}}
blocked = lambda s=3: {"type": "attachment", "timestamp": at(s), "attachment": {
    "type": "hook_blocking_error", "hookEvent": "Stop", "blockingError": hook.REASON_HEAD}}


# Codex 도구 호출과 결과를 기록 시각이 있는 항목으로 반환한다.
def event(seconds, **payload):
    return {"type": "response_item", "timestamp": at(seconds), "payload": payload}


class DocReadBase(unittest.TestCase):
    # 기준 시각 전에 커밋한 문서가 있는 git 저장소를 준비한다.
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.touch("a.md", "# 제목\n\n본문\n", -60)
        self.touch("b.py", "x = 1\n", -60)
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"]):
            subprocess.run(["git", *args], cwd=self.root, check=True)

    # 파일을 쓰고 수정 시각을 기준 시각에서 seconds초 뒤로 둔다.
    def touch(self, name: str, text: str, seconds: int):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        moment = (START + timedelta(seconds=seconds)).timestamp()
        os.utime(path, (moment, moment))

    # 대화 기록 줄을 파일로 쓰고 경로를 반환한다.
    def transcript(self, rows: list) -> str:
        path = self.root.parent / f"{self.root.name}.jsonl"
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        self.addCleanup(path.unlink, missing_ok=True)
        return str(path)


class CheckDocRead(DocReadBase):
    # 직접 호출과 중첩 호출의 작업 폴더별로 동명 문서의 전체 읽기를 구분한다.
    def test_codex_workdir(self):
        sub = self.root / "sub"
        sub.mkdir()
        self.touch("sub/a.md", "# 제목", 1)
        direct = {"cmd": "Get-Content a.md", "workdir": str(sub)}
        nested = {"input": "await tools.exec_command(" + json.dumps(direct) + "); "
                           "await tools.exec_command({workdir: '.', cmd: 'cat b.md'})"}
        for name, args in (("exec_command", direct), ("exec", nested)):
            for target in ("sub/a.md", "a.md"):
                rows = [event(1, type="custom_tool_call", name="apply_patch", call_id="w",
                              input=f"*** Begin Patch\n*** Update File: {target}\n@@\n-# 이전\n+# 제목\n*** End Patch"),
                        event(2, type="custom_tool_call_output", call_id="w", output="ok"),
                        event(3, type="function_call", name=name, call_id="r", arguments=json.dumps(args)),
                        event(4, type="function_call_output", call_id="r", output="ok")]
                data = {"cwd": str(self.root), "transcript_path": self.transcript(rows)}
                output = subprocess.check_output([sys.executable, "-B", str(HOOKS / "document_inspector/index.py"), "--runner", "codex"],
                                                 input=json.dumps(data).encode())
                self.assertEqual(bool(output), target == "a.md", (name, target, output))

    # 로그 폴더는 직접 쓰기, 셸 변경, 양방향 링크 검사에서 모두 건너뛴다.
    def test_skip_agent_logs(self):
        log = self.root / ".agent-logs" / "task" / "t" / "status.md"
        log.parent.mkdir(parents=True)
        self.touch(log, "## 무엇인가\n[링크](../../../a.md#없는-절)", 11)
        rows = [user("기록"), call("Write", {"file_path": str(log)}), result(),
                call("Bash", {"command": "python fix.py"}, 10, "shell"), result(12, "shell")]
        self.assertEqual(self.check(rows), ([], None))
        self.touch("a.md", "[기록](.agent-logs/missing.md)", 15)
        names, reason = self.check(rows + [call("Edit", {"file_path": "a.md"}, 15, "edit"), result(16, "edit")])
        self.assertEqual(names, ["a.md"])
        self.assertIn(hook.REASON_HEAD, reason)
        self.assertNotIn(".agent-logs", reason)

    # 새 파일 작성과 추가 패치 모두 전체 읽기 뒤에도 문장 오류를 보고한다.
    def test_created_document_stop(self):
        self.touch("new.md", "# 제목\n\n작업하겠습니다.", 1)
        claude = [user("작성"), call("Write", {"file_path": "new.md"}), result(),
                  call("Read", {"file_path": "new.md"}, 3, "read"), result(4, "read")]
        codex = [event(1, type="custom_tool_call", name="apply_patch", call_id="add",
                       input="*** Begin Patch\n*** Add File: new.md\n+# 제목\n+\n+작업하겠습니다.\n*** End Patch"),
                 event(2, type="custom_tool_call_output", call_id="add", output="ok"),
                 event(3, type="function_call", name="exec_command", call_id="r", arguments=json.dumps({"cmd": "cat new.md"})),
                 event(4, type="function_call_output", call_id="r", output="ok")]
        for runner, rows in (("claude", claude), ("codex", codex)):
            data = {"cwd": str(self.root), "transcript_path": self.transcript(rows)}
            output = subprocess.check_output([sys.executable, "-B", str(HOOKS / "document_inspector/index.py"), "--runner", runner],
                                             input=json.dumps(data).encode())
            reason = json.loads(output)["reason"]
            self.assertIn("new.md:3 [오류]", reason)
            self.assertNotIn(hook.REASON_HEAD, reason)

    # 기존 문서의 변경되지 않은 줄과 새 문서의 마지막 줄도 검사한다.
    def test_whole_file_after_create_and_edit(self):
        self.touch("a.md", "# 제목\n\n## 무엇인가\n", -50)
        subprocess.run(["git", "add", "a.md"], cwd=self.root, check=True)
        for name, tool in (("a.md", "Edit"), ("new.md", "Write")):
            self.touch(name, "# 변경\n\n## 무엇인가\n", 1)
            rows = [user("작성"), call(tool, {"file_path": name}), result(),
                    call("Read", {"file_path": name}, 3, "r"), result(4, "r")]
            reason = self.check(rows)[1]
            self.assertIn(name + ":3 [오류]", reason)
            self.assertNotIn(hook.REASON_HEAD, reason)

    # 문맥 검토 안내 뒤에는 오류만 다시 차단한다.
    def test_review_once(self):
        path = self.root / "a.md"
        self.touch("a.md", "다만, 비교가 필요하다.", 1)
        self.assertIn("[검토]", hook.reason_for([path], self.root, [path], []))
        self.assertIsNone(hook.reason_for([path], self.root, [path], [], True))
        self.touch("a.md", "## 무엇인가", 2)
        self.assertIn("[오류]", hook.reason_for([path], self.root, [path], [], True))

    # Codex Stop은 패치 뒤 전체를 읽은 경우에만 통과한다.
    def test_codex_stop_after_patch(self):
        rows = [event(1, type="custom_tool_call", name="apply_patch", call_id="edit",
                      input="*** Begin Patch\n*** Update File: a.md\n@@\n-이전\n+변경\n*** End Patch"),
                event(2, type="custom_tool_call_output", call_id="edit", output="ok")]
        self.touch("b.md", "본문", -60)
        for command, blocked in (("Get-Content a.md -First 1", True), ("Get-Content a.md", False),
                                 ("Get-Content a.md | Where-Object { $_ -match '제목' }", True),
                                 ("cat a.md | wc -l", True), ("Get-Content a.md,b.md", False)):
            transcript = self.transcript(rows + [
                event(3, type="function_call", name="exec_command", call_id="r", arguments=json.dumps({"cmd": command})),
                event(4, type="function_call_output", call_id="r", output="ok")])
            data = {"cwd": str(self.root), "transcript_path": transcript}
            output = subprocess.check_output([sys.executable, "-B", str(HOOKS / "document_inspector/index.py"), "--runner", "codex"],
                                             input=json.dumps(data).encode())
            if blocked:
                self.assertIn("문서 전체의 품질을 검증하십시오", json.loads(output)["reason"])
            else:
                self.assertEqual(output, b"")

    # Stop 입력으로 (수정 문서 이름 목록, 차단 사유)를 반환한다.
    def check(self, rows: list):
        files = hook.md_files(self.root)
        paths, unread = hook.edited_docs(self.root, hook.read_session(self.transcript(rows)))
        return [p.name for p in paths], hook.reason_for(paths, self.root, files, unread) if paths else None

    # 직접 수정한 추적 문서는 원본 대조를 안내한다.
    def test_edit_tool_block(self):
        edit = call("Edit", {"file_path": str(self.root / "a.md"), "old_string": "설명", "new_string": "안내"})
        names, reason = self.check([user("수정"), edit, result()])
        self.assertEqual(names, ["a.md"])
        self.assertIn("원본과 대조하십시오", reason)

    # 이전 턴의 편집과 현재 셸 호출 중 외부에서 수정한 문서는 제외한다.
    def test_current_turn_only(self):
        self.touch("other.md", "새 문서", 11)
        rows = [user("이전"), call("Write", {"file_path": "other.md"}), result(), user("현재", 5)]
        for command in ("Get-Location", "python fix.py"):
            current = rows + [call("PowerShell", {"command": command}, 10, "shell"), result(12, "shell")]
            self.assertEqual(self.check(current), ([], None))
            current += [call("Edit", {"file_path": "a.md"}, 13, "edit"), result(14, "edit")]
            self.assertEqual(self.check(current)[0], ["a.md"])

    # Codex exec 안에서 성공한 패치만 검사한다.
    def test_nested_patch(self):
        patch = "*** Begin Patch\\n*** Update File: a.md\\n@@\\n-old\\n+new\\n*** End Patch"
        edit = event(1, type="custom_tool_call", name="exec", call_id="p", input=f'await tools.apply_patch("{patch}")')
        for failed, expected in ((False, ["a.md"]), (True, [])):
            rows = [edit, event(2, type="custom_tool_call_output", call_id="p", output="ok", is_error=failed)]
            _, unread = hook.edited_docs(self.root, hook.read_session(self.transcript(rows)))
            self.assertEqual([p.name for p in unread], expected)

    # 손상된 줄 이전의 차단은 무시하고 이후의 정상 턴에서 Stop 사유만 읽는다.
    def test_previous_stop_reason(self):
        other = blocked()
        other["attachment"]["hookEvent"] = "PreToolUse"
        path = self.transcript([user("이전"), blocked(), None, user("현재"), blocked(), other])
        session = hook.read_session(path)
        self.assertEqual(hook.previous_stop_reason(session), hook.REASON_HEAD)
        self.assertEqual(hook.previous_stop_reason(session[:3]), "")
        self.assertEqual(hook.previous_stop_reason(session[:4]), "")

    def test_no_edit_and_repeated_stop(self):
        self.touch("b.py", "x = 2\n", 11)
        self.assertEqual(self.check([user("수정"), call("Bash", {"command": "python fix.py"}, 10), result(12)])[0], [])
        self.touch("a.md", "# 제목\n", 30)
        self.assertEqual(self.check([user("수정"), call("Bash", {"command": "cat a.md"}, 10), result(12)])[0], [])
        self.touch("a.md", "# 제목\n", 11)
        rows = [user("수정"), call("Edit", {"file_path": "a.md"}, 10), result(12), blocked(13)]
        self.assertIn(hook.REASON_HEAD, self.check(rows)[1])
        rows += [call("Bash", {"command": "cat a.md"}, 15, "read"), result(16, "read")]
        self.assertIsNone(self.check(rows)[1])

    # 수정 문서에서 참조하는 링크와 다른 문서에서 참조하는 링크를 함께 검사한다.
    def test_reports_broken_links(self):
        self.touch("a.md", "# 새 제목\n\n[링크](c.md#없는-절)\n", 11)
        self.touch("c.md", "# 있는 절\n\n[처음](a.md#제목) [본문](a.md#새-제목)\n", -60)
        _, reason = self.check([user("수정"), call("Edit", {"file_path": "a.md"}, 10), result(12)])
        self.assertIn("a.md:3 c.md#없는-절", reason)
        self.assertIn("c.md:3 a.md#제목", reason)
        self.assertNotIn("a.md#새-제목", reason)

    # 수정 전 읽기, 부분 읽기, 실패한 읽기는 수정 후 전체 읽기로 인정하지 않는다.
    def test_last_write_requires_full_read(self):
        file = {"file_path": str(self.root / "a.md")}
        edit = call("Edit", {**file, "old_string": "설명", "new_string": "안내"}, 3, "edit")
        rows = [user("수정"), call("Read", file), result(), edit, result(4, "edit")]
        self.assertIn(hook.REASON_HEAD, self.check(rows)[1])
        partial = call("Read", {**file, "limit": 1}, 5, "partial")
        self.assertIn(hook.REASON_HEAD, self.check(rows + [partial, result(6, "partial")])[1])
        read = call("Read", file, 7, "read")
        failed = result(8, "read")
        failed["message"]["content"][0]["is_error"] = True
        self.assertIn(hook.REASON_HEAD, self.check(rows + [read, failed])[1])
        rows += [read, result(8, "read")]
        self.assertIsNone(self.check(rows)[1])
        self.assertIn(hook.REASON_HEAD, self.check(rows + [edit, result(10, "edit")])[1])

    # 여러 문서를 수정하면 마지막 수정 후 읽지 않은 문서만 안내한다.
    def test_multiple_documents(self):
        self.touch("new.md", "내용", 1)
        rows = [user("수정"), call("Write", {"file_path": "new.md"}), result(),
                call("Write", {"file_path": "a.md"}, 3, "write"), result(4, "write"),
                call("PowerShell", {"command": "Get-Content a.md"}, 5, "read"), result(6, "read")]
        reason = self.check(rows)[1]
        self.assertIn("new.md", reason)
        self.assertNotIn("a.md", reason)


if __name__ == "__main__":
    unittest.main()
