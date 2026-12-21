"""check_tool_use의 작업 위치 변경, 보안 파일 예외와 검증 커맨드 허용 판정 시험."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS), str(HOOKS / "common"), str(HOOKS / "check_tool_use")]

import check_tool_use as tool_hook
import sub_input
import sub_path
from sub_worktree import file_path

# 설정 원본과 같은 보안 문서 Read 규칙
SECRET_RULES = ["//**/.env", "//**/.env.*", "//**/.envrc", "!.env.example", "!.env.sample", "!.env.template", "!.env.dist",
                "!.env.test", "!.env.development", "//**/secrets/**", "//**/*.pem", "//**/*.key", "//**/id_rsa*",
                "//**/id_ed25519*", "!id_rsa*.pub", "!id_ed25519*.pub"]
TASK_DOC = ".agent-logs/task/20261221-000000-move/research.md"


class CheckToolUse(unittest.TestCase):
    # git 저장소인 임시 폴더, 고정 보안 규칙 설정과 buddy 메인 세션 환경을 준비한다.
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        for folder in ("hooks", "secrets", str(Path(TASK_DOC).parent)):
            (self.root / folder).mkdir(parents=True)
        settings = self.root / "settings.json"
        settings.write_text(json.dumps({"permissions": {"deny": [f"Read({rule})" for rule in SECRET_RULES]}}), encoding="utf-8")
        for target in (patch.object(sub_path, "SETTINGS", settings), patch.dict(os.environ, {"NESTLAB_AGENT": "buddy"})):
            target.start()
            self.addCleanup(target.stop)

    # Bash 호출을 PreToolUse 검사로 판정한다. 허용이면 None이다.
    def bash(self, command: str, **tool_input):
        data = {"tool_name": "Bash", "tool_input": {"command": command, "description": "판정 시험", **tool_input},
                "cwd": str(self.root), "transcript_path": ""}
        return tool_hook.check(data, "claude")

    # Read 호출을 PreToolUse 검사로 판정한다. 허용이면 None이다.
    def read(self, name: str):
        data = {"tool_name": "Read", "tool_input": {"file_path": str(self.root / name)}, "cwd": str(self.root), "transcript_path": ""}
        return tool_hook.check(data, "claude")

    # 사용자 설정 오류에는 설정 원본을 적용하고 명시한 빈 목록은 유지한다.
    def test_secret_settings_fallback(self):
        base = self.root / "base.json"
        base.write_text('{"permissions":{"deny":["Read(guarded.demo)"]}}', encoding="utf-8")
        with patch.object(sub_path, "CLAUDE_SETTINGS_EXAMPLE", base):
            for invalid in ("{", "[]", '{"permissions":null}', '{"permissions":{"deny":"invalid"}}',
                            '{"permissions":{"deny":["Read(other.demo)",null]}}'):
                with self.subTest(invalid=invalid):
                    sub_path.SETTINGS.write_text(invalid, encoding="utf-8")
                    self.assertIn("보안 문서", self.read("guarded.demo") or "")
                    self.assertIsNone(self.read("ordinary.demo"))
            sub_path.SETTINGS.write_text('{"permissions":{"deny":[]}}', encoding="utf-8")
            self.assertIsNone(self.read("guarded.demo"))

    # 두 설정이 모두 잘못되면 파일 접근, 자동 승인, 전달과 로컬 출처 검사를 거부한다.
    def test_secret_settings_unavailable(self):
        from allow_approved_request import decide
        with patch.object(sys, "path", [str(HOOKS / "check_workflow_response"), *sys.path]):
            from sub_form import source_gap
        sub_path.SETTINGS.write_text("{", encoding="utf-8")
        with patch.object(sub_path, "CLAUDE_SETTINGS_EXAMPLE", self.root / "missing.json"):
            event = {"tool_name": "Read", "tool_input": {"file_path": "ordinary.demo"}, "cwd": str(self.root)}
            self.assertIn("보안 규칙", self.read("ordinary.demo") or "")
            self.assertIn("보안 규칙", self.bash("ls") or "")
            self.assertEqual(decide(event, "claude")["behavior"], "deny")
            with self.assertRaisesRegex(ValueError, "보안 규칙"):
                file_path(self.root, "ordinary.demo")
            self.assertIn("보안 규칙", source_gap("hooks/code.py:1", self.root) or "")
            self.assertIsNone(source_gap("https://example.org", self.root))
            self.assertIsNotNone(sub_path.source_leak("hooks/code.py:1", {}, self.root))

    # 경로 한정 규칙은 동명 파일을 허용하고 인라인 코드, 홈 변수와 문자열 조합으로 만든 보호 경로를 차단한다.
    def test_scoped_secret_paths(self):
        from allow_approved_request import decide
        sub_path.SETTINGS.write_text('{"permissions":{"deny":["Read(~/private/guarded.demo)"]}}', encoding="utf-8")
        with patch.object(sub_path, "HOME", self.root):
            self.assertIsNone(self.read("public/guarded.demo"))
            self.assertIsNone(self.bash("cat public/guarded.demo"))
            self.assertIn("보안 문서", self.read("private/guarded.demo") or "")
            for command in ("python -c \"open('private/guarded.demo')\"", "cat $HOME/private/guarded.demo",
                            "python -c \"import os;open(os.path.expanduser('~')+'/private/guarded.demo')\""):
                with self.subTest(command=command):
                    self.assertIn("보안 문서", self.bash(command) or "")
            event = {"tool_name": "PowerShell", "cwd": str(self.root), "transcript_path": ""}
            for folder, expected in (("public", "allow"), ("private", "deny")):
                event["tool_input"] = {"command": f"Get-Content {folder}\\guarded.demo", "description": "경로 시험"}
                result = decide(event, "codex")
                self.assertEqual(result if isinstance(result, str) else result["behavior"], expected)

    # 저장소 루트와 내부 경로로의 작업 위치 변경은 허용하고, 따옴표 안 문장과 인자 속 예약어 뒤의 cd는 이동으로 보지 않는다.
    def test_move_inside_project_allowed(self):
        for command in ("cd hooks && ls", f"cd {self.root.as_posix()} && ls", "Set-Location -Path hooks", "pushd hooks",
                        "bash -c 'cd hooks && ls'", 'echo "a; cd .."', "echo then cd .."):
            with self.subTest(command=command):
                self.assertIsNone(self.bash(command))

    # 작업 위치 변경 뒤와 Codex workdir 안의 상대 경로는 이동한 위치 기준으로 판정한다.
    # 시험 저장소가 임시 폴더 안이므로 임시 폴더 허용을 끄고 저장소 경계만 판정한다.
    @patch.object(sub_path, "in_temp", return_value=False)
    def test_relative_path_after_move(self, _):
        for command, workdir in (("cd hooks && cat ../settings.json", None), ("cat ../settings.json", "hooks")):
            with self.subTest(command=command, workdir=workdir):
                extra = {"workdir": str(self.root / workdir)} if workdir else {}
                self.assertIsNone(self.bash(command, **extra))
        for command, reason in (("cat ../settings.json", "세션 경로 밖"), ("cd hooks && cat ../../settings.json", "세션 경로 밖"),
                                ("cd hooks && cat ../secrets/a.txt", "보안 문서")):
            with self.subTest(command=command):
                self.assertRegex(self.bash(command) or "", reason)

    # 저장소 밖, 홈, 이전 위치, 변수 경로로의 이동은 셸 예약어 뒤에서도 막고 보안 폴더로의 이동은 보안 문서 사유로 막는다.
    def test_move_outside_project_denied(self):
        for command in ("cd ..", "cd C:/Windows", "cd", "cd ~", "cd -", "cd $HOME", "sl ..", "bash -c 'cd .. && ls'",
                        "if true; then cd ..; fi", "{ cd ..; }", "while false; do cd ..; done"):
            with self.subTest(command=command):
                self.assertRegex(self.bash(command) or "", "저장소 밖이거나 정할 수 없는 작업 위치")
        self.assertRegex(self.bash("cd secrets && ls") or "", "보안 문서")

    # 위키 저장소로의 이동과 git -C는 저장소 밖이어도 허용하고, 위키 설정이 없으면 막는다.
    def test_move_to_wiki_repo(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        wiki = Path(outside.name).resolve()
        commands = (f"cd {wiki.as_posix()} && ls", f"git -C {wiki.as_posix()} status")
        with patch.object(sub_path, "archive_root", return_value=wiki):
            for command in commands:
                with self.subTest(command=command):
                    self.assertIsNone(self.bash(command))
        with patch.object(sub_path, "archive_root", return_value=None):
            for command in commands:
                with self.subTest(command=command, wiki=None):
                    self.assertIsNotNone(self.bash(command))

    # Codex workdir는 저장소 안이면 허용하고 밖이면 막는다.
    def test_workdir(self):
        self.assertIsNone(self.bash("ls", workdir=str(self.root / "hooks")))
        self.assertRegex(self.bash("ls", workdir=str(self.root.parent)) or "", "저장소 밖이거나 정할 수 없는 작업 위치")

    # 검증 배정의 worktree 줄이 같은 저장소의 linked worktree이면 그 경로로의 이동과 git -C를 허용하고, 일반 폴더나 줄이 없으면 막는다.
    def test_reviewer_assigned_worktree(self):
        (self.root / "a.txt").write_text("a", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "a.txt"], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        tree, plain = Path(outside.name).resolve() / "tree", Path(outside.name).resolve() / "plain"
        subprocess.run(["git", "-C", str(self.root), "worktree", "add", "-q", "--detach", str(tree)], check=True)
        self.addCleanup(subprocess.run, ["git", "-C", str(self.root), "worktree", "remove", "--force", str(tree)])
        plain.mkdir()
        spec = str(Path(TASK_DOC).parent / "spec.md").replace("\\", "/")

        # 배정 요청 본문으로 reviewer 세션의 Bash 호출을 판정한다.
        def check(prompt: str, command: str):
            transcript = self.root / "agent.jsonl"
            transcript.write_text(json.dumps({"type": "user", "message": {"content": prompt}}) + "\n", encoding="utf-8")
            data = {"tool_name": "Bash", "cwd": str(self.root), "agent_id": "a1", "agent_type": "ricky",
                    "agent_transcript_path": str(transcript), "transcript_path": "",
                    "tool_input": {"command": command, "description": "판정 시험"}}
            return tool_hook.check(data, "claude")

        for folder, line, allowed in ((tree, f"\nworktree: {tree.as_posix()}", True), (plain, f"\nworktree: {plain.as_posix()}", False),
                                      (tree, "", False)):
            for command in (f"cd {folder.as_posix()} && git status", f"git -C {folder.as_posix()} diff"):
                with self.subTest(folder=folder.name, line=bool(line), command=command):
                    reason = check(f"task: verify\ninput: {spec}{line}", command)
                    self.assertEqual(reason is None, allowed, reason)
        self.assertIsNone(sub_input.format_reason(f"task: verify\ninput: {spec}\nworktree: {tree.as_posix()}", "ricky"))
        self.assertTrue(sub_input.format_reason(f"task: implement\ninput: {spec}\nworktree: {tree.as_posix()}", "jelly"))

    # 입력 문서가 있는 서브에이전트는 입력 문서 작업 폴더 경계로 이동할 수 없고 그 밖의 저장소 경로로는 이동할 수 있다.
    def test_subagent_move_to_task_folder_denied(self):
        transcript = self.root / "agent.jsonl"
        transcript.write_text(json.dumps({"type": "user", "message": {"content": f"input: {TASK_DOC}"}}) + "\n", encoding="utf-8")
        data = {"tool_name": "Bash", "cwd": str(self.root), "agent_id": "a1", "agent_type": "jelly",
                "agent_transcript_path": str(transcript), "transcript_path": ""}
        for command, denied in (("cd .agent-logs/task && cat 20261221-000000-move/status.md", True), ("cd hooks && ls", False)):
            with self.subTest(command=command):
                reason = tool_hook.check({**data, "tool_input": {"command": command, "description": "판정 시험"}}, "claude")
                self.assertEqual(bool(reason and "입력 문서가 아닙니다" in reason), denied)

    # 예외 접미사의 env 파일과 공개키는 읽을 수 있고, 실제 값 파일, 접미사가 더 붙은 파일과 보안 폴더나 보안 이름 폴더 안 파일은 막는다.
    def test_secret_exceptions(self):
        for name in (".env.example", ".env.sample", ".env.template", ".env.dist", ".env.test", ".env.development", "id_rsa.pub"):
            with self.subTest(name=name):
                self.assertIsNone(self.read(name))
        for name in (".env", ".env.local", ".env.production", ".env.development.local", "secrets/.env.example", "id_rsa",
                     ".envrc", ".env/prod", ".env/.env.example"):
            with self.subTest(name=name):
                self.assertRegex(self.read(name) or "", "보안 문서")

    # 커맨드 문자열 검사도 예외 파일 이름은 통과시키고 실제 값 파일 이름은 막는다.
    def test_secret_text_exceptions(self):
        self.assertIsNone(self.bash("cat .env.example"))
        for command in ("cat .env", "cat .env.local", "grep -n KEY .env.example.bak"):
            with self.subTest(command=command):
                self.assertRegex(self.bash(command) or "", "보안 문서")

    # worktree 전달 대상은 예외 접미사 env 파일을 포함하고 실제 값 파일과 보안 이름 폴더 안 파일은 거부한다.
    def test_worktree_transfer_exceptions(self):
        self.assertEqual(file_path(self.root, ".env.example"), self.root / ".env.example")
        for name in (".env", ".env/prod", ".envrc"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                file_path(self.root, name)

    # Codex worktree 생성 명령의 준비 커밋은 셸 호출 workdir 기준으로 계산한 worktree 경로의 식별자를 기록한다.
    def test_prepared_command_uses_workdir(self):
        from sub_prepare import prepared_command, snapshot_id
        (self.root / "a.txt").write_text("a", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "a.txt"], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True)
        data = {"cwd": str(self.root), "tool_input": {"command": "git worktree add ../wt", "workdir": str(self.root / "hooks")}}
        commit = prepared_command(data).split()[-1]
        message = subprocess.run(["git", "-C", str(self.root), "log", "-1", "--format=%B", commit],
                                 capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(message, "worktree snapshot " + snapshot_id(self.root / "wt"))

    # director 승인 전에도 인터프리터 옵션이 붙은 unittest와 인자가 붙은 hook 시험 파일 실행은 허용하고, 목록 밖 스크립트는 막는다.
    def test_unittest_allowed_before_approval(self):
        for command in ("python -B -m unittest discover -s hooks/tests", "python -X utf8 -m unittest discover -s hooks/tests",
                        "python hooks/tests/test_check_tool_use.py -v", "python -B tools/tests/test_set_hooks.py"):
            with self.subTest(command=command):
                self.assertIsNone(tool_hook.script_reason(command, self.root))
        for command in ("python tools/other.py", "python -B other.py"):
            with self.subTest(command=command):
                self.assertEqual(tool_hook.script_reason(command, self.root), tool_hook.REASON_SCRIPT)

    # hook을 실행하는 인터프리터의 절대 경로 실행은 허용하고 그 경로의 삭제는 막는다.
    def test_interpreter_path(self):
        python = Path(sys.executable).as_posix()
        self.assertIsNone(self.bash(f'"{python}" -m unittest discover -s hooks/tests'))
        self.assertRegex(self.bash(f'rm "{python}"') or "", "세션 경로 밖")

    # director 메인의 SendMessage는 서브에이전트(agentId 또는 세션이 생성한 이름) 수신자에게 배정 형식만 보내고, 다른 수신자는 검사하지 않는다.
    def test_send_message_to_subagent(self):
        doc = ".agent-logs/task/20261221-000000-move/spec.md"
        valid = f"task: reimplement\ninput: {doc}"
        transcript = self.root / "main.jsonl"
        spawn = {"type": "tool_use", "id": "t1", "name": "Agent", "input": {"name": "fixer", "subagent_type": "jelly", "prompt": valid}}
        transcript.write_text(json.dumps({"type": "assistant", "message": {"content": [spawn]}}) + "\n", encoding="utf-8")
        send = lambda to, message: tool_hook.check({"tool_name": "SendMessage", "tool_input": {"to": to, "message": message},
                                                    "cwd": str(self.root), "transcript_path": str(transcript)}, "claude")
        free = "이전 대화에서 정한 대로 수정하세요."
        with patch.dict(os.environ, {"NESTLAB_AGENT": "director"}):
            self.assertIsNone(send("a7b301809a35e71e7", valid))
            self.assertEqual(send("a7b301809a35e71e7", free), sub_input.REASON_UNSUPPORTED)
            self.assertEqual(send("a7b301809a35e71e7", f"task: verify\n{valid.splitlines()[1]}\n추가 설명"), sub_input.REASON_UNSUPPORTED)
            self.assertIsNone(send("fixer", valid))
            for to in ("fixer", "fixer [3fa9c1]"):
                with self.subTest(to=to):
                    self.assertEqual(send(to, free), sub_input.REASON_UNSUPPORTED)
            self.assertIsNone(send("main", "자유 형식 메시지"))
            self.assertIsNone(send("nestlab-48", "자유 형식 메시지"))
        self.assertIsNone(send("a7b301809a35e71e7", "buddy 세션의 자유 형식 메시지"))


if __name__ == "__main__":
    unittest.main()
