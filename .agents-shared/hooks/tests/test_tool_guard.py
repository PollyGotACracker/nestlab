"""tool_guard의 작업 위치 변경, 보안 파일 예외와 검증 커맨드 허용 판정 테스트."""
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

HOOKS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOOKS), str(HOOKS / "common"), str(HOOKS / "tool_guard")]

import tool_guard.index as tool_hook
import sub_input
import sub_path
from sub_worktree import file_path

# 설정 원본과 같은 보안 문서 Read 규칙
SECRET_RULES = ["//**/.env", ".env.*", "//**/.envrc", "!.env.example", "!.env.sample", "!.env.template", "!.env.dist",
                "!.env.test", "!.env.development", "//**/secrets/**", "//**/*.pem", "//**/*.key", "//**/id_rsa*",
                "//**/id_ed25519*", "!id_rsa*.pub", "!id_ed25519*.pub"]
TASK_DOC = ".agent-logs/task/20261221-000000-move/research.md"


class GeneratedSettingTest(unittest.TestCase):
    # 설정 원본과 실제 경로가 일치할 때만 조회 예외를 허용한다.
    def test_generated_setting_realpath(self):
        source = Path.cwd() / "link/main.toml"
        other = Path.cwd() / "real/main.toml"
        with patch.object(sub_path, "GENERATED_SETTINGS", (source,)):
            for target, allowed in ((source, True), (other, False)):
                with self.subTest(target=target), patch.object(os.path, "realpath", return_value=str(target)):
                    self.assertEqual(sub_path.generated_setting(str(source)), allowed)


class ToolGuardCase(unittest.TestCase):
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

    # 셸 호출을 PreToolUse 검사로 판정한다. 허용이면 None이다.
    def bash(self, command: str, tool: str = "Bash", **tool_input):
        data = {"tool_name": tool, "tool_input": {"command": command, "description": "판정 시험", **tool_input},
                "cwd": str(self.root), "transcript_path": ""}
        return tool_hook.check(data, "claude")

    # Read 호출을 PreToolUse 검사로 판정한다. 허용이면 None이다.
    def read(self, name: str):
        data = {"tool_name": "Read", "tool_input": {"file_path": str(self.root / name)}, "cwd": str(self.root), "transcript_path": ""}
        return tool_hook.check(data, "claude")


class CheckToolUse(ToolGuardCase):
    # git 실행에 실패하면 무시 여부를 확인할 수 없는 설정 및 데이터 파일과 폴더 검색은 막고, 그 밖의 파일은 허용한다.
    def test_ignored_check_without_git(self):
        for name in ("private.yaml", "a.py"):
            (self.root / name).write_text("x", encoding="utf-8")
        read = {"tool_name": "Read", "tool_input": {"file_path": str(self.root / "private.yaml")}}
        failure = subprocess.TimeoutExpired("git", 5)
        with patch.object(sub_path.subprocess, "run", side_effect=failure):
            for runner in ("claude", "codex"):
                self.assertEqual(self.pre("", runner, **read)[0], "deny")
                for command in ("cat private.yaml", "grep -r x ."):
                    with self.subTest(command=command, runner=runner):
                        self.assertEqual(self.pre(command, runner)[0], "deny")
                self.assertEqual(self.pre("cat a.py", runner), (None, ""))
        self.assertEqual(self.pre("", **read), (None, ""))

    # git이 무시하는 설정 및 데이터 파일은 이름 목록에 없어도 막고, 추적 파일, 다른 형식과 의존 패키지 폴더는 허용한다.
    def test_ignored_data_files(self):
        (self.root / ".gitignore").write_text("private.yaml\nnotes.md\nnode_modules/\n", encoding="utf-8")
        (self.root / "node_modules").mkdir()
        for name in ("private.yaml", "notes.md", "node_modules/pkg.yaml", "public.yaml"):
            (self.root / name).write_text("x", encoding="utf-8")
        self.assertIn("보안 문서", self.read("private.yaml") or "")
        for command in ("cat private.yaml", "cat *.yaml", "grep -r x .", "python -c \"open('private.yaml')\"",
                        "git ls-files -o | xargs cat", "git ls-files -o -i --exclude-standard | xargs cat", "cat $PWD/private.yaml"):
            self.assertIn("보안 문서", self.bash(command) or "", command)
        for command in ("grep -n 'private.yaml' public.yaml", "git commit -m 'private.yaml'", "rg x"):
            self.assertIsNone(self.bash(command), command)
        for name in ("notes.md", "node_modules/pkg.yaml", "public.yaml"):
            with self.subTest(name=name):
                self.assertIsNone(self.read(name))

        # 입력 리다이렉트, 변수, 붙여 쓴 옵션과 작업 위치 이동으로도 읽지 못한다.
        for command in ("cat < private.yaml", 'F=private.yaml; cat "$F"', "grep -eKEY private.yaml", "dd if=private.yaml",
                        "node -e 'require(\"fs\").readFileSync(`private.yaml`)'"):
            with self.subTest(command=command):
                self.assertIn("보안 문서", self.bash(command) or "")
        self.assertIsNone(self.bash("grep -A 3 'private.yaml' notes.md"))
        # 현재 위치의 다른 표기와 실행되지 않는 `cd`로도 읽지 못한다.
        for command in ("cd hooks; cat $OLDPWD/private.yaml", "cd hooks; cat ~-/private.yaml",
                        "false && cd hooks; python -c \"print(open('private.yaml').read())\""):
            with self.subTest(command=command):
                self.assertIn("보안 문서", self.bash(command) or "")
        self.assertIn("보안 문서", self.bash('Get-Content "$(Get-Location)\\private.yaml"', tool="PowerShell") or "")
        # Codex의 `Bash` 입력에 적힌 PowerShell 문법도 Claude와 같이 차단한다.
        if os.name == "nt":
            call = {"tool_name": "Bash", "tool_input": {"command": "Get-Content .\\private.yaml"}, "cwd": str(self.root),
                    "transcript_path": ""}
            self.assertIn("보안 문서", sub_path.check_paths(call, "codex") or "")

    # 설치 도구가 생성한 설정 원본은 git이 무시해도 조회를 허용하고, 같은 폴더의 다른 무시 파일과 다른 폴더의 동명 파일은 막는다.
    def test_generated_settings(self):
        (self.root / ".gitignore").write_text("codex/\nother/\n", encoding="utf-8")
        for name in ("codex/config.toml", "other/config.toml"):
            (self.root / name).parent.mkdir()
            (self.root / name).write_text("x", encoding="utf-8")
        with patch.object(sub_path, "GENERATED_SETTINGS", (self.root / "codex/config.toml",)):
            self.assertIsNone(self.read("codex/config.toml"))
            for command in ("cat codex/config.toml", "cd codex && cat config.toml", "cat codex/*.toml", "sed -n 1,5p codex/config.toml",
                            "sed -n '1,5p' \"codex/config.toml\"",
                            "rg --hidden --no-ignore 'x|y' codex 2>/dev/null | sort | head", "echo a; cat codex/config.toml;"):
                with self.subTest(command=command):
                    self.assertIsNone(self.bash(command))
            self.assertIsNone(self.bash("Get-Content codex/config.toml | Select-String x", tool="PowerShell"))

            self.assertIn("보안 문서", self.read("other/config.toml") or "")
            (self.root / "codex/private.toml").write_text("x", encoding="utf-8")
            for command in ("cat other/config.toml", "cat codex/private.toml", "cat codex/*.toml", "rg --hidden --no-ignore x codex"):
                with self.subTest(command=command):
                    self.assertIn("보안 문서", self.bash(command) or "")

    # 설정 원본은 편집 도구와 조회로 확인되지 않은 커맨드를 막는다. 래퍼, 변수, 인라인 코드와 조회 뒤에 이은 쓰기도 포함한다.
    def test_generated_settings_write(self):
        (self.root / ".gitignore").write_text("codex/\n", encoding="utf-8")
        (self.root / "codex").mkdir()
        (self.root / "codex/config.toml").write_text("x", encoding="utf-8")
        with patch.object(sub_path, "GENERATED_SETTINGS", (self.root / "codex/config.toml",)):
            write = {"tool_name": "Write", "tool_input": {"file_path": str(self.root / "codex/config.toml"), "content": "y"},
                     "cwd": str(self.root), "transcript_path": ""}
            self.assertIn("설정 원본", tool_hook.check(write, "claude") or "")
            # 차단 문구는 작업 위치를 옮긴 뒤의 실제 파일로 정한다.
            self.assertIn("설정 원본", self.bash("cd codex && rm config.toml") or "")
            (self.root / "sub/codex").mkdir(parents=True)
            (self.root / "sub/codex/config.toml").write_text("x", encoding="utf-8")
            self.assertIn("보안 문서", self.bash("cd sub && cat codex/config.toml") or "")
            for command in ("rm codex/config.toml", "sudo rm codex/config.toml", "bash -c 'rm codex/config.toml'", "cd codex && rm config.toml",
                            "F=codex/config.toml; rm $F", "rm codex/*", "truncate -s 0 codex/config.toml", "sed -n 1,5p -i codex/config.toml",
                            "sed -n 1p \"-e\" 'w codex/config.toml' codex/config.toml",
                            "sort a.md -o codex/config.toml", "echo y > codex/config.toml", "cat a.md >& codex/config.toml",
                            "rg --pre rm x codex/config.toml", "cat a.md > codex/config.toml",
                            "cat codex/config.toml; rm codex/config.toml", "cat codex/config.toml | xargs rm",
                            "python -c \"open('codex/config.toml', 'w')\"", "sed -n 1p -e 'w codex/config.toml' codex/config.toml",
                            "cat codex/config.toml; echo 'rm codex/config.toml' | sh", "GIT_EXTERNAL_DIFF=rm git diff codex/config.toml",
                            "rg --hostname-bin ./x.sh x codex/config.toml", "echo \"$(rm codex/config.toml)\""):
                with self.subTest(command=command):
                    self.assertIsNotNone(self.bash(command))
            for command in ("Copy-Item a.md codex/config.toml", "del codex/config.toml", "Get-Content a.md | Tee-Object codex/config.toml",
                            "$x = Get-Item codex/config.toml; $x.Delete()", "echo (Get-Item codex/config.toml).Delete()",
                            "Get-Item codex/config.toml | Select-Object {$_.Delete()}",
                            r'gc codex/config.toml; echo "a\"; ri codex/config.toml; echo \""'):
                with self.subTest(command=command):
                    self.assertIsNotNone(self.bash(command, tool="PowerShell"))

    # 전역 설정 폴더는 파일을 직접 수정하는 커맨드를 막고 조회를 허용한다.
    def test_global_settings_in_place(self):
        for command in ("sed -i s/x/y/ ~/.codex/config.toml", "sed --in-place s/x/y/ ~/.codex/config.toml",
                        "perl -pi -e s/x/y/ ~/.codex/config.toml"):
            with self.subTest(command=command):
                self.assertIn("쓸 수 없습니다", self.bash(command) or "")
        for command in ("sed -n 1,5p ~/.codex/config.toml", "perl -Mstrict -ne 'print' ~/.codex/config.toml"):
            with self.subTest(command=command):
                self.assertIsNone(self.bash(command))

    # 설정 원본의 조회 예외를 다른 작업 폴더의 동명 파일에 적용하지 않는다.
    def test_generated_settings_bypass(self):
        (self.root / ".gitignore").write_text("*.toml\n", encoding="utf-8")
        (self.root / "codex").mkdir()
        (self.root / "codex/config.toml").write_text("x", encoding="utf-8")
        with patch.object(sub_path, "GENERATED_SETTINGS", (Path.cwd() / "codex/config.toml",)):
            for command in ("cat codex/config.toml", "rg --no-ignore x codex"):
                with self.subTest(command=command):
                    self.assertIn("보안 문서", self.bash(command) or "")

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
        from permission_handler.index import decide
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
        from permission_handler.index import decide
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

    # 폴더 전체 검색과 와일드카드가 실제 보안 문서를 읽으면 차단하고, 읽지 않는 범위의 검색은 허용한다.
    def test_search_reaching_secret(self):
        for name in (".env", ".env.example", "hooks/app.py", "secrets/a.txt"):
            (self.root / name).write_text("KEY=dummy", encoding="utf-8")
        for command in ("grep -r KEY .", "grep -rn KEY", "grep --recursive -e KEY .", "sudo grep -R KEY .", "bash -c 'grep -r KEY .'",
                        "ls && grep -r KEY . | head", "echo $(grep -r KEY .)", "cd hooks && grep -r KEY ..", "grep -r --include='.e*' KEY .",
                        "rg -uu KEY", "rg --hidden KEY", "rg --no-ignore KEY", "rg -g '.e*' KEY", "findstr /s KEY *.*",
                        "find . -type f -exec cat {} +", "find . -type f | xargs cat", "cat $(find . -type f)",
                        "Get-ChildItem -Recurse | Select-String KEY", "gci -r | gc", "cat .e*", "cat .en?", "cat .en[v]", "cat .{env,x}",
                        "cat s*/a.txt", "cat ./.e*", 'D=.; grep -r KEY "$D"', "D='.' && grep -r KEY ${D}/", "$d = '.'; gci -r $d | gc",
                        "for d in hooks .; do grep -r KEY $d; done", 'cat "./".e*', "D=.; cat $D/.e*", "grep -r KEY $UNKNOWN_DIR",
                        "grep -r KEY $(pwd)"):
            with self.subTest(command=command):
                self.assertIn("보안 문서", self.bash(command) or "")
        for command in ("grep -r KEY hooks", 'D=hooks; grep -r KEY "$D"', "for d in hooks; do grep -r KEY $d; done",
                        'grep -r "$KEY" hooks', "cd hooks && grep -r KEY .", "grep -r --include='*.py' KEY .", "grep KEY hooks/app.py",
                        "grep -r --exclude='.env' --exclude-dir=secrets KEY .", "rg -t py KEY", "rg KEY hooks", "rg --files",
                        "rg --hidden -g '!.env' -g '!secrets' KEY", "find . -name '*.py' -exec cat {} +", "find . -type f",
                        "Get-ChildItem -Recurse -Filter *.py | Select-String KEY", "cat hooks/*.py", "ls *", "git grep KEY", "cat .env.example"):
            with self.subTest(command=command):
                self.assertIsNone(self.bash(command))
        (self.root / ".gitignore").write_text(".env\nsecrets/\n", encoding="utf-8")
        self.assertIsNone(self.bash("rg --hidden KEY"))
        self.assertIn("보안 문서", self.bash("rg --hidden --no-ignore KEY") or "")

    # 검색 확인이 제한 시간을 넘기면 검색 범위를 좁히도록 차단한다.
    def test_search_time_limit(self):
        import sub_search
        with patch.object(sub_search, "SEARCH_SECONDS", -1):
            self.assertIn("하위 폴더", self.bash("grep -r KEY .") or "")
            self.assertIsNone(self.bash("grep KEY hooks/app.py"))

    # 검색 확인용 더미 파일을 만든다.
    def make_files(self, *names: str):
        for name in names or (".env", "hooks/app.py", "src/main.py", "secrets/a.txt", "certs/cert.pem", "sub/.env",
                              "app/[id]/.env"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("KEY=dummy", encoding="utf-8")

    # 커맨드마다 차단 여부를 확인한다.
    def assert_blocked(self, commands, blocked: bool, tool: str = "Bash"):
        for command in commands:
            with self.subTest(command=command, tool=tool):
                reason = self.bash(command, tool)
                self.assertEqual(reason is not None, blocked, reason)

    # 따옴표, 주석과 다른 커맨드의 인자에 든 제외 옵션 모양은 뒤 커맨드의 보안 파일 판정을 지우지 않는다.
    def test_exclude_option_does_not_hide_commands(self):
        self.make_files()
        self.assert_blocked(("echo \"a --exclude='\" ; cat .env ; echo \"'\"", "# --exclude='\ncat .env\necho \"'\"",
                             "echo \"a -g '!\" ; cat .env ; echo \"'\"", "echo --exclude=.env", "cat -- grep --exclude .env",
                             "cat grep .e*", "find . -name .env -prune -exec cat {} +",
                             "find . ! -name .env -prune -o -type f -exec cat {} +",
                             "find . -name .env -prune -o -type f | xargs cat", "xargs grep --exclude .env < a.txt; cat .env",
                             "python x.py grep -r --exclude=.env KEY hooks", "grep -r --exclude=\"$(cat .env)\" KEY hooks"), True)

    # 제외 옵션은 도구의 적용 대상(파일, 폴더, 검색 루트)대로 해석하고, 보안 파일이 모두 제외되면 허용한다.
    def test_exclude_meaning(self):
        self.make_files()
        self.assert_blocked(("grep -r --exclude=secrets --exclude=.env --exclude='*.pem' KEY .",
                             "rg --hidden -g '!/.env' -g '!*.pem' -g '!secrets' KEY"), True)
        self.assert_blocked(("grep -r --exclude .env --exclude '*.pem' --exclude-dir secrets KEY .",
                             "bash -c 'grep -r --exclude=.env --exclude=cert.pem --exclude-dir=secrets KEY .'",
                             "rg --hidden -g '!{.env,secrets,*.pem}' KEY",
                             "rg --hidden -g '!**/secrets/**' --iglob '!.ENV' -g '!*.pem' KEY",
                             "find . \\( -name .env -o -name '*.pem' -o -name secrets \\) -prune -o -type f -exec cat {} +"), False)

    # 결합 옵션, 리다이렉트, 경로 glob, 서브셸, 변수, 파이프와 중첩 스크립트의 검색 위치를 확인한다.
    def test_search_forms(self):
        self.make_files()
        self.assert_blocked(("grep -rnA3 KEY", "grep -rm1 KEY", "grep -rnA 3 KEY", "grep -r KEY certs 2>/dev/null",
                             "rg -g 'certs/**' KEY", "rg -g '*.{pem,md}' KEY", "(cd hooks && ls); grep -r KEY .",
                             "pushd hooks; popd; grep -r KEY .", "F=.e*; cat $F", "grep -r KEY app/[id]",
                             "find . -name '*.py' -o -type f -exec cat {} +", "find . -type f | while read f; do cat \"$f\"; done",
                             "bash <<EOF\ngrep -r KEY .\nEOF", "git grep --no-index KEY", "rg --files --hidden | xargs cat",
                             "echo .e* | xargs cat", "cat < .e*", "findstr //s KEY *", "cmd //c \"findstr /s KEY *\"",
                             "cat $UNKNOWN_X/.e*", "for d in hooks; do for e in .; do grep -r KEY $e; done; done"), True)
        self.assert_blocked(("grep -r KEY src 2>/dev/null", "grep -rnA 3 KEY src", "rg -g 'src/**' KEY", "(cd hooks && grep -r KEY .)",
                             "pushd hooks; grep -r KEY .", "find . -name '*.py' -o -name '*.md' -exec cat {} +"), False)

    # PowerShell과 findstr의 와일드카드는 점 파일을 포함하고, 목록을 파일로 받는 형식을 검색으로 본다.
    def test_powershell_search_forms(self):
        self.make_files()
        self.assert_blocked(("Get-Content *", "Select-String KEY *", "findstr KEY *.*", "findstr /si KEY *",
                             "cmd /c \"findstr /s KEY *\"", "Get-Content (Get-ChildItem -Recurse -File).FullName",
                             "Select-String KEY (gci -r -File)", "foreach ($f in Get-ChildItem -Recurse -File) { Get-Content $f }",
                             "gci -r -File -Depth 3 | gc", "Get-ChildItem -Path src,secrets -Recurse | Get-Content",
                             "gci -r -Include *.py,*.pe* | Select-String KEY", "$d = Resolve-Path .; gci -r $d | gc"), True, "PowerShell")
        self.assert_blocked(("Get-Content src\\*", "gci -r src -Depth 3 | gc", "gci -r -Include *.py | Select-String KEY",
                             "Get-ChildItem -Recurse -File | ForEach-Object { $_.FullName }"), False, "PowerShell")

    # 파일을 읽지 않는 커맨드는 검색 검사로 차단하지 않는다.
    def test_search_skips_non_readers(self):
        self.make_files()
        self.assert_blocked(("ls .e*", "ls -R | cat", "find . -type f -exec ls {} +", "find . -type f | xargs ls", "git grep -rn KEY",
                             "echo grep -r KEY .", "findstr /s KEY src\\*.*", "grep -r KEY hooks > $OUT_X", "echo $((2*3))",
                             "for f in *; do echo $f; done"), False)

    # 값을 받는 옵션, 줄여 쓴 옵션, 대소문자와 옵션 순서를 실제 도구와 같게 해석한다.
    def test_grep_option_meaning(self):
        self.make_files()
        rest = "--exclude='*.pem' --exclude-dir=secrets KEY ."
        self.assert_blocked(("grep KEY --label --exclude .env", "grep KEY --group-separator --exclude .env", "grep --recurs KEY .",
                             "grep -r --label x KEY", "grep -r --binary-files without-match KEY", "grep -r --devices skip KEY",
                             f"grep -r --exclude=.ENV {rest}", "grep -r --exclude=.env --exclude='*.pem' --exclude-dir=SECRETS KEY .",
                             f"grep -r --exclude=.env --include='.e*' {rest}", "grep -d recurse KEY .", "rgrep KEY .", "grep -r --include=\"$X\" KEY ."), True)
        self.assert_blocked((f"grep -r --include='.e*' --exclude=.env {rest}", "grep --exclude='.env*' KEY .e*",
                             "grep -r --exclude={.env,cert.pem} --exclude-dir=secrets KEY ."), False)

    # rg의 파일 종류, 값 옵션, glob 기준 위치와 정보 출력 옵션을 실제 도구와 같게 해석한다.
    def test_rg_option_meaning(self):
        self.make_files()
        rest = "-g '!*.pem' -g '!secrets' KEY"
        self.assert_blocked(("rg -t txt KEY", "rg --type-add 'zz:.e*' -t zz KEY", "rg --hidden --sortr path KEY",
                             "rg --hidden --max-filesize 1M KEY", "rg --hidden --engine default KEY", "rg --hidden --context-separator x KEY",
                             f"rg --hidden -g '!.ENV' {rest}", "rg --hidden -g '!.env' -g '!*.pem' -g '!SECRETS' KEY",
                             "rg --hidden -g '!/.env' KEY sub", "rg --hidden -g '!secrets' KEY secrets", "rg --hidden -g '![]x]' KEY",
                             "rg --hidden -g '!.env' -g '.e*' KEY", "rg -. KEY", "rg -uu KEY", "rg --hidden -T txt KEY",
                             "rg --glob-case-insensitive -g '.ENV*' KEY", f"rg -uu {rest}", f"rg -. {rest}",
                             f"rg --type-add 'zz:.e*' -t zz {rest}", "rg --hidden -g=.e* KEY"), True)
        self.assert_blocked(("rg -T txt --hidden KEY secrets", "rg --hidden --type-list", "rg -t sh --hidden KEY",
                             "rg --files | grep '\\.py$' | xargs cat", f"rg --hidden -g=!.env {rest}"), False)

    # rg의 무시 규칙은 추적 파일과 `.ignore`에도 적용하고, 무시된 폴더를 직접 지정한 검색과 재포함 규칙은 읽는 것으로 본다.
    def test_rg_ignore_rules(self):
        self.make_files()
        rules = ".env\nsecrets/\n*.pem\n"
        for name in (".ignore", ".gitignore"):
            (self.root / name).write_text(rules, encoding="utf-8")
            subprocess.run(["git", "-C", str(self.root), "add", "-f", ".env"], check=True)
            self.assert_blocked(("rg --hidden KEY", "rg KEY"), False)
            self.assert_blocked(("rg KEY secrets", "cd secrets && rg KEY", "rg --hidden --no-ignore-vcs KEY", "rg -u KEY"), True)
            (self.root / name).unlink()
        (self.root / ".gitignore").write_text(rules, encoding="utf-8")
        self.assert_blocked(("cd sub && rg --hidden --no-ignore-parent KEY",), True)
        self.assert_blocked(("rg -g '.e*' KEY",), True)
        (self.root / ".ignore").write_text("!.env\n", encoding="utf-8")
        self.assert_blocked(("rg --hidden KEY",), True)

    # git grep과 git ls-files는 git이 출력한 파일과 경로 지정으로 판정한다.
    def test_git_search_scope(self):
        self.make_files()
        self.assert_blocked(("git grep --untracked KEY", "git grep --untr KEY", "git -C sub grep --untracked KEY",
                             "git ls-files -o | xargs cat", "git grep --no-index KEY secrets"), True)
        self.assert_blocked(("git grep KEY", "git grep --untracked KEY -- '*.py'", "git grep --no-index KEY -- '*.py'",
                             "git grep --untracked KEY -- src", "git ls-files -o | grep '\\.py$' | xargs cat", "git ls-files -o",
                             "git grep --untracked KEY -- . ':!*.env' ':!*.pem' ':!secrets'"), False)
        git = ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.org"]
        subprocess.run([*git, "add", "-f", ".env"], check=True)
        subprocess.run([*git, "commit", "-qm", "x"], check=True)
        self.assert_blocked(("git grep KEY", "git ls-files | xargs cat", "git grep KEY HEAD"), True)
        self.assertIn(":!이름", self.bash("git grep KEY") or "")
        subprocess.run([*git, "rm", "-q", "--cached", ".env"], check=True)
        self.assert_blocked(("git grep KEY HEAD",), True)
        self.assert_blocked(("git grep KEY",), False)

    # find의 부정, 묶음, 깊이, 정규식과 검색 위치 옵션을 해석하고, 확인할 수 없는 이름 조건은 읽는 것으로 본다.
    def test_find_conditions(self):
        self.make_files()
        run = "-exec cat {} +"
        self.assert_blocked((f"find . ! -name .ENV ! -name '*.pem' ! -name a.txt -type f {run}", f"find . -type f ! \\( -name '*.py' \\) {run}",
                             f"find . \\( -name '*.py' -o -type f \\) {run}", f"find . \\( -type f -o -name '*.py' \\) {run}",
                             "echo a | find . -type f | tee /dev/null | xargs cat", f"find . ! ! -name .env {run}",
                             f"find . ! -name .env ! -name '*.pem' ! -name secrets -type f {run}", f"find . -name '*.py' {run} , -type f {run}",
                             f"X='*'; find . -name \"$X\" -type f {run}", "find . -type f -okdir cat {} \\;",
                             f"find . -maxdepth 2 -name '*.txt' {run}", "find . -name '.e*' -prune -o -name '*.md' | xargs cat",
                             f"find . -name '.e*' -prune -type f -o -name '*.md' {run} -o -name '.e*' {run}", "find . -type f | grep -v '\\.py$' | xargs grep KEY",
                             "while read f; do cat \"$f\"; done < <(find . -type f)"), True)
        self.assert_blocked((f"find -L src -type f {run}", f"find . -maxdepth 1 -name '*.txt' {run}", f"find . -type f -regex '.*\\.py' {run}",
                             "find . -type f | grep '\\.py$' | xargs grep KEY", "find . -type f | grep -E '\\.(py|md)$' | xargs grep KEY",
                             "while read f; do cat \"$f\"; done < <(find src -type f)"), False)

    # 셸의 부정 대괄호, 문자 클래스, 중괄호 범위와 점 파일 옵션을 해석한다.
    def test_shell_glob_forms(self):
        self.make_files()
        self.assert_blocked(("cat .[^.]*", "cat .en[[:alpha:]]", "cat .e{m..o}v", "shopt -s dotglob; cat *", "shopt -s globstar; cat **"), True)
        self.assert_blocked(("cat *", "cat [^.]*", "cat x{1..3}*"), False)

    # node_modules 안의 보안 파일은 git 무시 규칙을 따르는 rg 검색에서만 제외한다.
    def test_node_modules_scope(self):
        self.make_files("node_modules/p/.env", "hooks/app.py")
        self.assert_blocked(("grep -r KEY .", "rg --hidden --no-ignore KEY"), True)
        self.assert_blocked(("grep -r --exclude-dir=node_modules KEY .", "rg --hidden KEY"), False)

    # findstr의 `-` 옵션과 직접 펼치는 와일드카드, PowerShell의 별칭과 겹친 이름 조건을 해석한다.
    def test_windows_option_meaning(self):
        self.make_files()
        self.assert_blocked(("findstr -s KEY '*.txt'", "findstr KEY \"*.*\"", "findstr KEY 'secrets/*'"), True)
        self.assert_blocked(("findstr KEY 'src/*'", "findstr -n KEY src/main.py"), False)
        self.assert_blocked(("gci -s -File | sls KEY", "findstr -s KEY '*.txt'", "gci -r *.txt | gc", "gci -r .e* | gc",
                             "gci -r -File -Exclude *.txt | gc", "gci -Depth 0 -File | gc", "gci -LiteralPath secrets -r | gc",
                             "gci -r -Filter *.* | gc"), True, "PowerShell")
        self.assert_blocked(("gci -r -Filter * -Include *.py | sls KEY", "gci -r -File -Exclude *.txt,*.p*,.e* | gc",
                             "gci -LiteralPath src -r | gc"), False, "PowerShell")

    # 와일드카드가 많은 glob도 제한 시간 안에 판정하고, 검색 검사의 오류는 차단한다.
    def test_search_failure_blocks(self):
        import sub_search
        self.make_files()
        start = time.perf_counter()
        self.assert_blocked(("rg --hidden -g '!" + "**" * 200 + "z' KEY", "rg --hidden -g '!" + "*a" * 200 + "' KEY"), True)
        self.assertLess(time.perf_counter() - start, 3)
        with patch.object(sub_search, "find_secret", side_effect=ValueError):
            self.assertIn("확인할 수 없습니다", self.bash("grep -r KEY src") or "")

    # 차단 사유는 검색 도구의 제외 표기를 안내한다.
    def test_search_reason_by_tool(self):
        self.make_files()
        for command, tool, guide in (("grep -r KEY .", "Bash", "--exclude-dir"), ("rg --hidden KEY", "Bash", "-g '!이름'"),
                                     ("Get-Content *", "PowerShell", "-Include")):
            with self.subTest(command=command):
                self.assertIn(guide, self.bash(command, tool) or "")

    # 값 조합이 많은 검색은 제한 시간 안에 범위를 좁히라는 사유로 차단한다.
    def test_search_combinations_time_limit(self):
        values = " ".join(map(str, range(150)))
        loops = "".join(f"for {name} in {values}; do " for name in "abc")
        start = time.perf_counter()
        self.assertIn("하위 폴더", self.bash(loops + "grep -r KEY x$a$b$c; done; done; done") or "")
        self.assertLess(time.perf_counter() - start, 6)

    # git 무시 파일은 검색마다 git을 한 번만 호출해 제외한다.
    def test_ignored_files_checked_once(self):
        self.make_files(*(f"secrets/{i}.pem" for i in range(20)))
        (self.root / ".gitignore").write_text("secrets/\n", encoding="utf-8")
        import sub_search
        with patch.object(sub_search, "ignored_paths", wraps=sub_path.ignored_paths) as ignored:
            self.assertIsNone(self.bash("rg KEY"))
        self.assertEqual(ignored.call_count, 1)

    # 긴 입력도 hook 제한 시간 안에 판정한다.
    def test_long_input_time(self):
        for command in ("{ " * 10000, "ls" + "\n" * 20000, " \n" * 10000, "$x=\n" * 5000, "echo a|" * 2800, "echo a | bash " * 1400,
                        '\\"' * 5000, '"$(' * 6600, "eval " * 4000, "watch -n " * 2200):
            with self.subTest(command=command[:8]):
                start = time.perf_counter()
                self.bash(command)
                self.assertLess(time.perf_counter() - start, 3)

    # 손상된 기록으로 승인 요청을 생략하거나 조회를 거부하지 않는지 확인한다.
    def test_prompt_with_damaged_transcript(self):
        path = self.root / "damaged.jsonl"
        for line in (b"\xff", b'{"type":"user","message":5}', b'{"payload":42}',
                     b'{"payload":{"agent_role":["buddy"]}}', b'{"payload":{"agent_role":{"id":1}}}'):
            with self.subTest(line=line):
                path.write_bytes(line)
                self.assertEqual(self.pre("git push", transcript_path=str(path))[0], "ask")
                self.assertEqual(self.pre("git status", transcript_path=str(path)), (None, ""))

    # 대기 사용자 메시지는 승인 창 판정과 함께 전달한다.
    def test_waiting_message_keeps_ask(self):
        out = io.StringIO()
        data = {"tool_name": "Bash", "tool_input": {"command": "git push --force", "description": "판정 시험"},
                "cwd": str(self.root), "transcript_path": ""}
        with patch.object(tool_hook, "waiting_context", return_value="대기 메시지"), \
                patch.object(sys, "argv", ["hook", "--runner", "claude"]), \
                patch.object(sys, "stdin", io.StringIO(json.dumps(data))), patch.object(sys, "stdout", out):
            tool_hook.main()
        output = json.loads(out.getvalue())["hookSpecificOutput"]
        self.assertEqual((output["permissionDecision"], output["additionalContext"]), ("ask", "대기 메시지"))

    # 브랜치 강제 삭제와 모든 push는 승인 창을 띄우고, 병합 브랜치 삭제는 띄우지 않는다.
    def test_delete_and_push_prompts(self):
        for command in ("git branch -D x", "git branch --delete --force x", "git branch -d -f x", "git branch -df x",
                        "git push --delete origin x", "git push -d origin x", "git push origin --delete x", "git push origin :main",
                        "git push origin ':main'", "git push --mirror", "git push", "git push origin master", "git push origin HEAD:main",
                        "git push --dry-run", "git push origin master v1.0 v1.1", "git push -q origin master",
                        "cd hooks && git fetch -q origin; git status -sb | head -1; git push origin master v1.0 2>&1; echo \"exit $?\""):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command)[0], "ask")
                self.assertIsNone(self.permit(command))
        for command in ("git branch -d x", "git branch --delete x", "git branch -f x HEAD", "git push --help", "git stash push"):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command), (None, ""))
        for command in ("git push origin :main", "git push --delete origin x", "git push origin master"):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command, "codex"), (None, ""))
                self.assertIsNone(self.permit(command, "codex"))
        self.assertEqual(self.pre("git -C . push origin master", "codex")[0], "deny")

    # 공동 작성자 이름, 이메일, 생성 도구와 세션 표기를 두 runner 모두 실행 전에 차단한다.
    def test_commit_attribution(self):
        blocked = (
            'git commit -m "변경" -m "Co-Authored-By: Claude Opus 5.5 <agent@example.invalid>"',
            "git -C . commit --message='변경\n\nco-authored-by: Person <noreply@anthropic.com>'",
            "git add . && git commit -am title --trailer='Co-authored-by=Codex <dev@example.invalid>'",
            "git commit --no-verify -m 'co-authored-by:Person <noreply@openai.com>'",
            "git commit -m \"$(cat <<'EOF'\ntitle\n\nClaude-Session: private\nEOF\n)\"",
            "git commit -F - <<'EOF'\ntitle\n\nhttps://claude.ai/code/session_private\nEOF",
            "git commit -m @'\ntitle\n\nCodex-Session: private\n'@",
            "bash -c 'git commit -m \"Generated with Claude Code\"'",
            "git commit -m '🤖 Generated with [Claude Code](https://claude.com/claude-code)'",
            "git commit -m title --trailer='Contributor: Codex <agent@example.invalid>'",
            "git commit -m title --trailer='Contributor: Claude Opus 5.5'",
            "git commit -m 'Reviewed-by: Co\u200bdex'",
            "git commit -m 'Co-Authored-By: C.l.a.u.d.e <agent@example.invalid>'",
            "git commit -m 'Co-Authored-By:\n  Claude Assistant <agent@example.invalid>'",
            "git commit-tree HEAD -m 'Co-Authored-By:Claude'",
            "git commit -m 'Co-Authored-By: claude-fable-5 <agent@example.invalid>'",
            "git commit -m 'AI agent: Claude Opus 5.5'",
            "git commit -m 'Co-Authored-By: Gemini 3 Pro <agent@example.invalid>'",
            "git commit -m 'Co-Authored-By: GitHub Copilot <agent@example.invalid>'",
            "git commit -m 'Generated with GitHub Copilot'",
            "git commit -m title --author='Codex <agent@example.invalid>'",
            "GIT_AUTHOR_NAME='Claude Code' git commit -m title",
        )
        for command in blocked:
            for runner in ("claude", "codex"):
                with self.subTest(command=command, runner=runner):
                    decision, reason = self.pre(command, runner)
                    self.assertEqual(decision, "deny")
                    self.assertIn("AI 작성자", reason)
                    self.assertNotIn("private", reason)
                    self.assertNotIn("@", reason)
        self.assertEqual(self.permit(blocked[0], permission_mode="bypassPermissions")["behavior"], "deny")
        self.assertIn("AI 작성자", self.bash(blocked[6], "PowerShell") or "")
        self.assertIn("AI 작성자", self.bash('git commit -m "title`n`nCo-Authored-By: Codex"', "PowerShell") or "")

    # 파일이나 편집기 등 실행 전에 확인할 수 없는 메시지는 거부하고, 사람의 서명과 설명은 허용한다.
    def test_commit_message_inputs(self):
        for command in ("git commit", "git commit --amend", "git commit --am", "git commit -F msg.md", "git commit --edit -m title",
                        'git commit -m "$message"', "git commit -m title $opts", "git commit -C HEAD", "cat msg | git commit -F -",
                        'git commit --no-verify -m "$(cat msg)"'):
            with self.subTest(command=command):
                self.assertIn("커밋 메시지", self.pre(command)[1])
        with patch.object(tool_hook, "commit_reason", side_effect=ValueError):
            self.assertEqual(self.pre("git commit -m title"), ("deny", tool_hook.REASON_ERROR))
        for command in ("git commit -m 'fix: Claude-Session 검사 수정'",
                        "git commit -m title --trailer 'Co-authored-by: Taylor <t@example.invalid>'",
                        "git commit -m 'Co-authored-by: Claude Monet <painter@example.invalid>'",
                        "git commit -m 'Co-authored-by: Claude-Marie Dupont <human@example.invalid>'",
                        "git commit -m 'docs: Gemini와 Copilot 설정 추가'", "GIT_AUTHOR_NAME=Taylor git commit -m title",
                        "git commit -m title --author='Taylor <human@example.invalid>'",
                        "git commit -m 'Agent 목록에 Codex 추가'", "git commit -m 'AI 응답을 OpenAI 형식으로 변환'",
                        "git commit -m 'agent: Codex 설정 추가'", "git commit -m 'title\n\n- Model: OpenAI 응답 형식 변환 추가'",
                        "git commit -m 'title\n\n- AI agent: Codex 설정 로드 순서 수정\n- Loaded by Codex: 설정 순서 정리'",
                        "git commit -m 'Co-authored-by: Taylor <human@openai.com>'",
                        "git commit -m title --trailer='Co-authored-by: Taylor <alex.codex@example.invalid>'",
                        "git commit -m title --trailer='Project-Ref: Codex integration'",
                        "git commit -m 'Generated with Claude Code 표기를 제거하는 방법을 설명합니다.'",
                        "git commit -F - <<'EOF'\n이 저장소의 제목\n\nProject-Ref: 123\nEOF",
                        "git log --grep='Co-Authored-By: Codex' && git commit -m title",
                        "echo 'git commit -m Claude-Session: private'"):
            for runner in ("claude", "codex"):
                with self.subTest(command=command, runner=runner):
                    self.assertEqual(self.pre(command, runner), (None, ""))

    # 설치본은 nestlab에서만 조회하며, 파일 변경과 보안 파일 접근은 거부한다.
    def test_read_installed_bundle(self):
        read = "cat ~/.local/share/nestlab/repo-root"
        for runner in ("claude", "codex"):
            with self.subTest(runner=runner):
                self.assertIn("세션 경로 밖", self.pre(read, runner)[1])
                with patch.object(sub_path, "ROOT", self.root):
                    self.assertEqual(self.pre(read, runner), (None, ""))
                    self.assertEqual(self.pre("Get-Content ~/.local/share/nestlab/repo-root", runner), (None, ""))
                    for command in ("grep -n x ~/.local/share/nestlab/a", "wc -l ~/.local/share/nestlab/a",
                                    "diff ~/.local/share/nestlab/a a", "ls ~/.local/share/nestlab 2>/dev/null | head -5"):
                        self.assertEqual(self.pre(command, runner), (None, ""), command)
                    for command in ("cat ~/.local/share/nestlab/a | python -", "python ~/.local/share/nestlab/a.py",
                                    "ls ~/.local/share/nestlab | tee ~/.local/share/nestlab/a",
                                    "rm ~/.local/share/nestlab/repo-root", "Add-Content ~/.local/share/nestlab/repo-root x",
                                    "cat ~/.local/share/nestlab/.env", "cat ~/.local/share/nestlab-copy/repo-root"):
                        self.assertEqual(self.pre(command, runner)[0], "deny", command)

    # Claude의 bypassPermissions에서는 승인 대상만 승인 창을 유지하고, 그 밖의 git 쓰기와 조회는 허용한다.
    def test_bypass_mode_allows_git_write(self):
        mode = {"permission_mode": "bypassPermissions"}
        for command in ("export A=1; git add -u; T=$(git write-tree); for c in a b; do echo $c; done", "(git commit -m x)", "git add -A"):
            with self.subTest(command=command):
                self.assertEqual(self.permit(command, **mode), "allow")
                self.assertIsNone(self.permit(command))
                self.assertIsNone(self.permit(command, "codex"))
                self.assertIsNone(self.permit(command, "codex", **mode))
        for command in ("git push origin master", "git add -u; git push origin master", "git rebase x", "git commit --amend -m x"):
            with self.subTest(command=command):
                self.assertIsNone(self.permit(command, **mode))
        for command in ("for c in a b; do git log $c; done", "git push --help", "git tag -l"):
            with self.subTest(command=command):
                self.assertEqual(self.permit(command, **mode), "allow")

    # PowerShell의 `\`로 끝나는 따옴표 인자 뒤 커맨드도 승인 창을 띄운다.
    def test_powershell_backslash_prompt(self):
        command = 'Get-ChildItem "src\\"; git reset --hard; Write-Output "done"'
        self.assertEqual(self.pre(command, tool_name="PowerShell")[0], "ask")

    # 원본 checkout의 구현 담당 git 쓰기는 PreToolUse도 거부하고, 저장소를 바꾸는 환경 변수가 있으면 자동 허용하지 않는다.
    def test_implementer_origin_and_git_env(self):
        event = {"agent_id": "a1", "agent_type": "jelly"}
        for command in ("git rm a.txt", "git mv a.txt b.txt", "git checkout -- a.txt"):
            with self.subTest(command=command):
                decision, reason = self.pre(command, **event)
                self.assertEqual(decision, "deny")
                self.assertIn("linked worktree에서만", reason)
        (self.root / "tree").mkdir()
        (self.root / "tree" / ".git").write_text("gitdir: dummy", encoding="utf-8")
        from permission_handler.index import implementer_git
        for command, expected in (("git rm a.txt", "allow"), ("GIT_WORK_TREE=../repo git checkout -- a.txt", None),
                                  ("GIT_DIR=../repo/.git git rm a.txt", None)):
            with self.subTest(command=command):
                self.assertEqual(implementer_git({"tool_name": "Bash", "tool_input": {"command": command},
                                                  "cwd": str(self.root / "tree"), **event}), expected)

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

    # 홈 환경 변수로 지정한 경로도 실제 홈 경로로 판정한다. 변수 값 출력, PATH 목록과 다시 대입한 변수는 허용한다.
    def test_home_variable_paths(self):
        for command in ("cat $HOME/Desktop/a.txt", 'cat "${HOME}/Desktop/a.txt"', "ls $HOME", "echo x > $HOME/a.txt",
                        "HOME=/tmp/a true; cat $HOME/Desktop/a.txt", 'git -C "$HOME/other" restore .'):
            with self.subTest(command=command):
                self.assertIn("세션 경로 밖", self.bash(command) or "")
        for command in ("Get-Content $env:USERPROFILE\\Desktop\\a.txt", 'Get-Content "$HOME\\.other\\a.txt"',
                        "Get-Content $env:APPDATA\\other\\a.txt"):
            with self.subTest(command=command):
                self.assertIn("세션 경로 밖", self.bash(command, tool="PowerShell") or "")
        self.assertIsNotNone(self.bash("rm $HOME/.claude/a.txt"))
        for command in ("echo $HOME", 'export PATH="$HOME/bin:$PATH"; ls', "cat $HOME/.claude/a.txt",
                        "HOME=$(mktemp -d); cat $HOME/a.txt", "for home in a b; do ls $home/c; done"):
            with self.subTest(command=command):
                self.assertIsNone(self.bash(command))

    # 임시 폴더로의 이동, git -C와 Codex workdir는 변수, `/tmp`와 mktemp 표기도 허용한다.
    def test_move_to_temp_allowed(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        temp = Path(outside.name).as_posix()
        for command in (f"cd {temp} && ls", f'S="{temp}"; cd "$S" && ls', f"export S={temp}\ncd $S/sub", f"git -C {temp} status",
                        'cd "$NESTLAB_TEST_TEMP" && ls', 'D=$(mktemp -d); cd "$D"', "cd $(mktemp -d) && ls",
                        f"bash -c 'S={temp}; cd $S && ls'"):
            with self.subTest(command=command), patch.dict(os.environ, {"NESTLAB_TEST_TEMP": temp}):
                self.assertIsNone(self.bash(command))
        for command in (f'$S = "{temp}"; Set-Location $S', f'$S="{temp}"; cd $S', '$S = "$env:NESTLAB_TEST_TEMP/a"; cd $S'):
            with self.subTest(command=command), patch.dict(os.environ, {"NESTLAB_TEST_TEMP": temp}):
                self.assertIsNone(self.bash(command, tool="PowerShell"))
        self.assertIsNone(self.bash("ls", workdir=temp))
        if os.name == "nt":
            self.assertIsNone(self.bash("cd /tmp && cat /tmp/a.log"))
            # `/tmp`를 임시 폴더로 연결하지 않는 PowerShell에서는 드라이브 루트의 폴더이다.
            self.assertIn("저장소 밖", self.bash("cd /tmp", tool="PowerShell") or "")

    # 변수로 이동해도 임시 폴더 밖 위치, 값을 알 수 없는 변수와 이동한 위치의 보안 문서는 막는다.
    def test_move_by_variable_denied(self):
        for command in ("S=C:/Windows; cd $S", "cd $NESTLAB_TEST_UNKNOWN", "cd $S; S=/tmp", "S=/tmp; S=C:/Windows; cd $S",
                        "S=$(cat a.txt); cd $S", "S=/tmp; unset S; cd $S", "S=/tmp true; cd $S", "S=/tmp; read S; cd $S"):
            with self.subTest(command=command):
                self.assertRegex(self.bash(command) or "", "저장소 밖이거나 정할 수 없는 작업 위치")
        self.assertIn("보안 문서", self.bash("S=secrets; cd $S && ls") or "")
        (self.root / ".gitignore").write_text("private.yaml\n", encoding="utf-8")
        (self.root / "hooks" / "private.yaml").write_text("x", encoding="utf-8")
        for command in ("S=hooks; cd $S && cat private.yaml", "S=hooks; cd $S && cat *.yaml"):
            with self.subTest(command=command):
                self.assertIn("보안 문서", self.bash(command) or "")

    # 저장소 밖, 홈, 이전 위치, 변수 경로로의 이동은 셸 예약어 뒤에서도 막고 보안 폴더로의 이동은 보안 문서 사유로 막는다.
    # 시험 저장소가 임시 폴더 안이므로 임시 폴더 허용을 끄고 저장소 경계만 판정한다.
    @patch.object(sub_path, "in_temp", new=lambda path: False)
    def test_move_outside_project_denied(self):
        for command in ("cd ..", "cd C:/Windows", "cd", "cd ~", "cd -", "cd $HOME", "sl ..", "bash -c 'cd .. && ls'",
                        "if true; then cd ..; fi", "{ cd ..; }", "while false; do cd ..; done"):
            with self.subTest(command=command):
                self.assertRegex(self.bash(command) or "", "저장소 밖이거나 정할 수 없는 작업 위치")
        self.assertRegex(self.bash("cd secrets && ls") or "", "보안 문서")

    # PreToolUse 진입점의 출력을 (판정, 사유)로 반환한다. 출력이 없으면 (None, "")이다.
    def pre(self, command: str, runner: str = "claude", **event):
        data = {"tool_name": "Bash", "tool_input": {"command": command, "description": "판정 시험"},
                "cwd": str(self.root), "transcript_path": "", **event}
        out = io.StringIO()
        with patch.object(sys, "argv", ["hook", "--runner", runner]), patch.object(sys, "stdin", io.StringIO(json.dumps(data))), \
                patch.object(sys, "stdout", out):
            tool_hook.main()
        output = json.loads(out.getvalue())["hookSpecificOutput"] if out.getvalue() else {}
        return output.get("permissionDecision"), output.get("permissionDecisionReason", "")

    # PermissionRequest 판정을 반환한다.
    def permit(self, command: str, runner: str = "claude", **event):
        from permission_handler.index import decide
        return decide({"tool_name": "Bash", "tool_input": {"command": command, "description": "판정 시험"},
                       "cwd": str(self.root), "transcript_path": "", **event}, runner)

    # 설정 원본의 ask 규칙에 맞는 커맨드는 단독, 감싼 형태와 두 셸 도구 모두에서 승인 창을 띄운다.
    def test_ask_rules_prompt_in_every_form(self):
        from sub_write import needs_prompt
        source = HOOKS.parent / "settings/claude/settings.example.json"
        rules = json.loads(source.read_text(encoding="utf-8"))["permissions"]["ask"]
        forms = ("{}", "({})", 'echo "$({})"', "if true; then {}; fi", "for i in 1; do {}; done", "timeout 5 {}", "nice -n 5 {}",
                 "bash -c '{}'", 'bash -x -c "{}"', 'eval "{}"', "env -i {}", "A=1 {}", "ls && {}", "until {}; do ls; done",
                 "ls | xargs {}", "winpty {}", "setsid {}", "powershell {}", "cmd /c {}", 'cmd //c "{}"', "find . -exec {} \\;",
                 "$x = {}", "2>/dev/null {}", "&>/dev/null {}", "git submodule foreach {}", "git submodule foreach --recursive '{}'",
                 "# don't\n{} # it's", "echo \\'; {}; echo \\'", "bash -c $'{}'", 'echo "{}" | bash', 'bash <<< "{}"',
                 'echo "a`n"; {}; echo "b`n"', "echo `{}`", "&{{{}}}", "if($true){{{}}}", "1..2|%{{{}}}", "bash <<EOF\n{}\nEOF",
                 "cat <<'EOF' | bash\n{}\nEOF", 'powershell "{}"', "'{}' | iex", "echo {} | bash", "bash -c -- '{}'", "env -S '{}'",
                 "npx {}", "@'\n{}\n'@ | iex", "find . -ok {} \\;", 'bash -c "$(echo {})"', 'eval "$(echo {})"', "bash <(echo '{}')",
                 "source <(echo '{}')", "cat <<EOF; {}\na\nEOF", "cat <<EOF && {}\na\nEOF", "cat <<EOF | tee x; {}\na\nEOF", "watch '{}'",
                 "watch -n 5 '{}'", "script -c '{}' /dev/null", "su -c '{}'", "flock f -c '{}'", "ksh -c '{}'", "echo '{}' | env bash")
        for rule in rules:
            command = rule[len("Bash("):-1].replace(" * ", " origin main ").replace("*", "").strip() + " x"
            for form in forms:
                with self.subTest(command=form.format(command)):
                    self.assertTrue(needs_prompt(form.format(command)))
        for form in forms:
            command = form.format("git push --force")
            for tool in ("Bash", "PowerShell"):
                with self.subTest(command=command, tool=tool):
                    self.assertEqual(self.pre(command, tool_name=tool)[0], "ask")
                    self.assertIsNone(self.permit(command, tool_name=tool))

    # 전역 옵션, 실행 파일 경로, 줄 연결과 인자 순서를 바꾼 커맨드도 승인 창을 띄운다.
    def test_prompt_with_other_spelling(self):
        for command in ("git --no-pager rebase x", "git --git-dir=.git rebase x", "git --git-dir .git rebase x", "git.exe rebase x",
                        "git -C . rebase x", "git -C . -c a.b=c status", "git -c 'a.b=c d' status", r"git -c a.b=c\ d status",
                        "git --config-env=a.b=C status", "git re\\\nbase x", "git push $(git branch --show-current) --force",
                        'echo "$(git push origin "main" --force)"', "git push origin main --force-with-lease=main", "git rm -rf x",
                        "gh pr new", "gh pr merge", "gh pr merge 1 --squash", "gh -R o/r pr close 1", "ls && gh pr merge 1",
                        "gh -R o/r pr create", "gh pr -R o/r create", "git push origin +main", "git push -f>/dev/null",
                        '& "C:/Program Files/Git/cmd/git.exe" rebase x', "unknown-wrapper git -c a.b=c status",
                        "unknown-wrapper git clean -f", "git -c a.b=c restore a.txt", "git restore a.txt && git clean -f", 'bash -c "echo $(git push "a" --force)"',
                        "git bisect run git reset --hard", "git -C . bisect run git clean -fd", "cat <<EOF\n$(git push --force)\nEOF",
                        "cat <<EOF\n# `git reset --hard`\nEOF", "git reset --har", "git commit --am -m x", "git push --forc",
                        'g""it reset --hard', "g''it reset --hard"):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command)[0], "ask")
                self.assertIsNone(self.permit(command))

    # 파일을 복원하는 git checkout은 승인 창을 띄우고, 브랜치 전환과 생성은 띄우지 않는다.
    def test_checkout_path_prompts(self):
        from sub_write import needs_prompt
        for command in ("git checkout .", "git checkout a.txt", "git checkout src/", "git checkout ./src", "git checkout HEAD -- a.txt",
                        "git checkout HEAD a", "git checkout --ours a.txt", "git checkout -q -- a", 'git checkout "my file"',
                        'git checkout "src/[id]/page.tsx"', "git checkout '*.py'", "git checkout 'a.txt'", r"git checkout .\src", "git checkout src\\", "git checkout a.7z",
                        "git checkout --pathspec-from-file=x"):
            with self.subTest(command=command):
                self.assertTrue(needs_prompt(command))
        for command in ("git checkout main", "git checkout feature/login", "git checkout -b fix origin/main", "git checkout v1.2",
                        "git checkout --track origin/a.b", "git checkout main 2>/dev/null", "git checkout -", "git checkout main && ls a.txt",
                        "git checkout main --", 'git checkout "$branch"', "if ($a) {git checkout main}"):
            with self.subTest(command=command):
                self.assertFalse(needs_prompt(command))

    # 조회 커맨드와 인자 문자열에 커맨드 이름이 든 호출은 승인 창 없이 허용한다.
    def test_no_prompt_for_reads(self):
        for command in ("git status", "git --no-pager log -c", 'git log --grep "git rebase x"', "echo git rebase x", "git stash list",
                        "git worktree list", "gh pr view 1", "gh pr merge --help", "git -C . diff", 'grep -n "git push --force" a.txt',
                        'echo "a; git push --force" "$(date)"', "ls # a; git clean -fd", "bash hooks/x.sh git clean",
                        "git rebase --help", 'echo "$(echo "a; git push --force")"', "gh pr create --help", "echo git restore a.txt",
                        "grep -rn git restore .", "man git restore", "cat <<'EOF'\ngit push --force\nEOF", "head git restore",
                        "tail -n 3 git restore", "wc -l git restore", "find . -name git restore",
                        "cat <<'END-MSG'\ngit reset --hard\nEND-MSG", "cat <<'EOF'\n$(git push --force)\nEOF",
                        "cat <<EOF\n\\$(git push --force)\nEOF", "gh pr create -h", "git rebase -h",
                        "cat <<EOF; ls\ngit push --force\nEOF", 'echo "$(echo git push --force)"', "watch 'git status'"):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command), (None, ""))
                self.assertEqual(self.pre(command, "codex"), (None, ""))
                self.assertEqual(self.permit(command), "allow")
        for command in ('git commit -m "git rebase x"', "git commit -m @'\ndon't do it\ngit reset --hard\n'@", "git add -A",
                        "git commit -m \"$(cat <<'EOF'\nfix: a\n\ngit reset --hard\nEOF\n)\""):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command), (None, ""))
        for command in ("git commit -m '--amend'", "git checkout -qb new origin/main", "git switch --force-create x", "git reset --h"):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command), (None, ""))

    # git restore는 옵션과 감싼 형태를 포함해 모든 메인 세션과 구현 담당에게 승인 창 없이 허용한다.
    def test_restore_without_prompt(self):
        for event in ({}, {"agent_id": "a1", "agent_type": "jelly"}):
            for command in ("git restore a.txt", "git restore .", "git restore --staged a.txt", "git restore --source=HEAD -- a.txt",
                            "git --no-pager restore a.txt", "git restore [ab].py", "bash -c 'git restore a.txt'", "git status && git restore a.txt"):
                for runner in ("claude", "codex"):
                    with self.subTest(event=event, command=command, runner=runner):
                        self.assertEqual(self.pre(command, runner, **event), (None, ""))
                        self.assertEqual(self.permit(command, runner, **event), "allow")

    # 대상 폴더를 알 수 없는 git restore는 승인 창을 띄우고, 저장소 밖 폴더의 git restore는 셸 -c 안에서도 막는다.
    def test_restore_in_other_folder(self):
        for command in ("git -C $NESTLAB_TEST_UNKNOWN restore .", 'git -C "$NESTLAB_TEST_UNKNOWN/other" restore .', "git --work-tree=$X restore ."):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command)[0], "ask")
                self.assertIsNone(self.permit(command))
        for command in ("git -C C:/Windows restore .", "bash -c 'git -C C:/Windows restore .'"):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command)[0], "deny")
        self.assertEqual(self.pre("git -C hooks restore ."), (None, ""))

    # GitHub API 조회와 변경 요청을 두 실행 환경의 승인 규칙과 대조한다.
    def test_api_prompt(self):
        for args in ("repos/a/b", "--help", "-X GET search/issues -f q=test", "repos/a/b --method=HEAD"):
            for runner in ("claude", "codex"):
                with self.subTest(args=args, runner=runner):
                    self.assertEqual(self.pre("gh api " + args, runner), (None, ""))
        for args in ("-X POST repos/a/b/pulls", "--method PUT repos/a/b/pulls/1/merge",
                     "-X PATCH repos/a/b/git/refs/heads/main", "--method DELETE repos/a/b/git/refs/heads/topic",
                     "repos/a/b/pulls -f title=test", "repos/a/b --input body.json", "graphql -F query=@doc",
                     "repos/a/b --method=PATCH", "repos/a/b -X $method"):
            with self.subTest(args=args):
                command = "gh api " + args
                self.assertEqual(self.pre(command)[0], "ask")
                self.assertIsNone(self.permit(command))
                if args.startswith(("-X ", "--method ")):
                    self.assertIsNone(self.permit(command, "codex"))
                    self.assertIsNone(self.pre(command, "codex")[0])
                else:
                    self.assertEqual(self.permit(command, "codex")["behavior"], "deny")
                    self.assertEqual(self.pre(command, "codex")[0], "deny")

    # Codex는 규칙이 승인 창을 띄우는 형식만 통과시키고 다른 형식은 고칠 형식과 함께 차단한다.
    def test_codex_prompt_forms(self):
        for command in ("git push --force origin main", "git rebase x", "git -c a.b=c status", "ls && git clean -fd", "gh pr new",
                        "gh pr merge 1", "gh pr close 1",
                        'git commit --amend -m "a b"', "git commit --amend -m 'a $b'", "git reset --hard 'HEAD~1'", "git checkout .",
                        "git push origin main", "git push origin main --force", "git push origin -f", "git push origin '--force'",
                        "git push origin '+main'"):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command, "codex"), (None, ""))
                self.assertIsNone(self.permit(command, "codex"))
        for command in ("git -C . rebase x", "git --no-pager rebase x",
                        "(git clean -f)", "bash -c 'git clean -f'", "git clean -f > /dev/null", "A=1 git clean -f",
                        "git reset --hard HEAD~1", "git reset --hard HEAD^", 'git commit --amend -m "a $b"',
                        r'git commit --amend -m "a \"b\" c"', "git clean -fd # note", "git checkout [ab].py",
                        "git commit --amend -F - <<EOF\na\nEOF", "git checkout HEAD -- a.txt", "git checkout 'a.txt'",
                        "git reset 'HEAD~1' '--hard'", "git commit -m x '--amend'"):
            with self.subTest(command=command):
                decision, reason = self.pre(command, "codex")
                self.assertEqual(decision, "deny")
                self.assertIn("순서의 단독 커맨드", reason)

    # git 전역 옵션을 붙여도 역할별 쓰기 제한과 저장소 밖 git -C 차단을 유지한다. 임시 폴더 허용은 끄고 판정한다.
    @patch.object(sub_path, "in_temp", new=lambda path: False)
    def test_git_options_keep_checks(self):
        for command in (r"git -c a.b=c\ d -C .. status", "git --no-pager -C .. status"):
            with self.subTest(command=command):
                self.assertEqual(sub_path.git_dir_outside(command, self.root, self.root), "..")
        for agent, expected in (("director", "deny"), ("researcher", "deny")):
            extra = {} if agent == "director" else {"agent_id": "a1", "agent_type": agent}
            with self.subTest(agent=agent), patch.dict(os.environ, {"NESTLAB_AGENT": agent}):
                self.assertEqual(self.pre("git bisect run git reset --hard", **extra)[0], expected)
        self.assertIn("세션 경로 밖", self.bash("git -c a.b=c -C C:/Windows status") or "")
        self.assertEqual(sub_path.git_dir_outside("git -c 'a.b=c d' -C .. status", self.root, self.root), "..")
        self.assertIsNone(sub_path.git_dir_outside("git -c 'a.b=c d' -C hooks status", self.root, self.root))
        for command in ("git reset --hard", "git -c a.b=c reset --hard", "git --no-pager restore a.txt", "2>/dev/null git restore a.txt",
                        "git submodule foreach git reset --hard", "git checkout HEAD -- a.txt", "git apply a.patch",
                        "unknown-wrapper git apply a.patch"):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command, agent_id="a1", agent_type="nico")[0], "deny")
        with patch.dict(os.environ, {"NESTLAB_AGENT": "director"}):
            for command in ("git commit -m x", "git -c a.b=c commit -m x", "git -c a.b=c --no-pager commit -m x",
                            r"git -c a.b=c\ d commit -m x", "(git commit -m x)", "git restore a.txt && git commit -m x"):
                with self.subTest(command=command):
                    self.assertEqual(self.bash(command), tool_hook.REASON_SCRIPT)

    # director의 Git 쓰기는 승인 상태와 메인 및 하위 세션 구분 없이 두 runner 모두 거부한다.
    def test_director_discard_prompts(self):
        for runner in ("claude", "codex"):
            for event in ({"agent_type": "rio"}, {"agent_type": "director", "agent_id": "sub"}):
                for command in ("git restore a.txt", "git reset --hard", "git checkout -- a.txt",
                                "git -c a.b=c restore a.txt", "git apply a.patch", "git clean -fd"):
                    with self.subTest(command=command, runner=runner, event=event):
                        self.assertEqual(self.pre(command, runner, permission_mode="bypassPermissions", **event)[0], "deny")
                        self.assertEqual(self.permit(command, runner, **event)["behavior"], "deny")

    # director는 로그 문서만 쓸 수 있다. 여러 파일을 수정하는 패치도 모든 경로를 검사한다.
    def test_director_write_scope(self):
        incident = ".agent-logs/incident/check.md"
        for event in ({"agent_type": "director"}, {"agent_type": "rio", "agent_id": "sub"}):
            for path, allowed in ((incident, True), ("README.md", False), (".agent-logs/../other.md", False),
                                  (str(self.root.parent / "other.md"), False), ("", False)):
                with self.subTest(event=event, path=path):
                    data = dict(event, tool_name="Write", tool_input={"file_path": path, "content": "확인"},
                                cwd=str(self.root))
                    self.assertEqual(tool_hook.check(data, "claude") is None, allowed)
            for patch_text in ("", f"*** Update File: {incident}\n*** Move to: other.md",
                               f"*** Update File: {incident}\n  *** Move to: other.md",
                               f"*** Add File: {incident}\n*** Delete File: other.md"):
                data = dict(event, tool_name="apply_patch", tool_input={"input": patch_text}, cwd=str(self.root))
                self.assertIsNotNone(tool_hook.check(data, "codex"))
        self.assertIsNone(tool_hook.check(dict(data, agent_type="buddy", tool_input={"input": "*** Add File: other.md"}),
                                          "codex"))

    # 로그 경로가 외부 링크이거나 다른 파일의 하드 링크이면 쓰기를 차단한다.
    def test_director_link_scope(self):
        import sub_scope
        path = self.root / ".agent-logs/incident/check.md"
        with patch.object(sub_scope, "project_root", return_value=self.root):
            with patch.object(Path, "resolve", return_value=self.root / "other.md"):
                self.assertEqual(sub_scope.check_write({}, "director", [path]), sub_scope.REASON_OUTSIDE_LOG)
            with patch.object(Path, "is_file", return_value=True), patch.object(Path, "stat") as stat:
                stat.return_value.st_nlink = 2
                self.assertEqual(sub_scope.check_write({}, "director", [path]), sub_scope.REASON_OUTSIDE_LOG)

    # 구현 담당의 단일 git rm, checkout --는 linked worktree에서 승인 창 없이 허용하고, 다른 커맨드를 포함하면 승인 창을 띄운다.
    def test_implementer_worktree_git(self):
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init",
                        "--allow-empty"], check=True)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        tree = Path(outside.name).resolve() / "tree"
        subprocess.run(["git", "-C", str(self.root), "worktree", "add", "-q", "--detach", str(tree)], check=True)
        self.addCleanup(subprocess.run, ["git", "-C", str(self.root), "worktree", "remove", "--force", str(tree)])
        for agent in ("jelly", "pepper"):
            event = {"cwd": str(tree), "agent_id": "a1", "agent_type": agent}
            for command in ("git checkout -- a.txt", "git rm -f a.txt", "git rm --force a.txt", "git mv a.txt b.txt"):
                for runner in ("claude", "codex"):
                    with self.subTest(agent=agent, command=command, runner=runner):
                        self.assertEqual(self.pre(command, runner, **event), (None, ""))
                        self.assertEqual(self.permit(command, runner, **event), "allow")
            for command in ("(git rm -f a.txt)", 'git rm -f "$(git push --force)"'):
                with self.subTest(agent=agent, command=command):
                    self.assertEqual(self.pre(command, **event)[0], "ask")
                    self.assertIsNone(self.permit(command, **event))
            self.assertIsNone(self.permit("git checkout main", **event))
            for command in ("GIT_INDEX_FILE=../x git rm a.txt", "GIT_COMMON_DIR=../x git rm a.txt"):
                with self.subTest(agent=agent, command=command):
                    self.assertIsNone(self.permit(command, **event))
                    self.assertIsNone(self.permit(command, permission_mode="bypassPermissions", **event))
            origin = {**event, "cwd": str(self.root)}
            for command in ("git rm -f a.txt", "git rm a && ls", "bash -c 'git rm a'", "git --no-pager rm a", "ls; git checkout -- a"):
                with self.subTest(agent=agent, command=command):
                    self.assertEqual(self.pre(command, **origin)[0], "deny")
                    self.assertEqual(self.permit(command, **origin)["behavior"], "deny")
            self.assertEqual(self.pre("git status && ls", **origin), (None, ""))
            self.assertEqual(self.pre('echo "git rm a"', **origin), (None, ""))

    # 구분자, 따옴표와 셸 이름이 반복되는 입력도 hook 제한 시간 안에 판정한다.
    def test_git_calls_scale(self):
        from sub_write import git_calls
        for unit in ("bash -c ", "sudo ", "$(", "; ", "\n ", "if ", "A=1 ", '"$(git ', "git -c a=b ", "a/", "`", "$x = ", "git checkout a ",
                     "echo 'a' ", "# '\n", "git submodule foreach ", "> a ", "echo a ", "a git ", "{a} ", "bash <<A\n", "@'\n"):
            with self.subTest(unit=unit):
                start = time.perf_counter()
                git_calls(unit * 4000)
                self.assertLess(time.perf_counter() - start, 3)

    # 위키 저장소로의 이동과 git -C는 저장소 밖이어도 허용하고, 위키 설정이 없으면 막는다. 임시 폴더 허용은 끄고 판정한다.
    @patch.object(sub_path, "in_temp", new=lambda path: False)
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

    # Codex workdir는 저장소 안이면 허용하고 밖이면 막는다. 임시 폴더 허용은 끄고 판정한다.
    @patch.object(sub_path, "in_temp", new=lambda path: False)
    def test_workdir(self):
        self.assertIsNone(self.bash("ls", workdir=str(self.root / "hooks")))
        self.assertRegex(self.bash("ls", workdir=str(self.root.parent)) or "", "저장소 밖이거나 정할 수 없는 작업 위치")

    # 검증 배정의 worktree 줄이 같은 저장소의 linked worktree이면 그 경로로의 이동과 git -C를 허용하고, 일반 폴더나 줄이 없으면 막는다.
    # 임시 폴더 허용은 끄고 판정한다.
    @patch.object(sub_path, "in_temp", new=lambda path: False)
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
        implement = str(Path(TASK_DOC).parent / "implement.md").replace("\\", "/")

        # 배정 요청 본문으로 reviewer 세션의 Bash 호출을 판정한다.
        def check(prompt: str, command: str):
            transcript = self.root / "agent.jsonl"
            transcript.write_text(json.dumps({"type": "user", "message": {"content": prompt}}) + "\n", encoding="utf-8")
            data = {"tool_name": "Bash", "cwd": str(self.root), "agent_id": "a1", "agent_type": "ricky",
                    "agent_transcript_path": str(transcript), "transcript_path": "",
                    "tool_input": {"command": command, "description": "판정 시험"}}
            worktree = sub_path.assigned_worktree(data, self.root, self.root)
            return (sub_path.move_reason(command, data, self.root, self.root, [], None, worktree)
                    or sub_path.git_dir_outside(command, self.root, self.root, worktree))

        for folder, line, allowed in ((tree, f"\nworktree: {tree.as_posix()}", True), (plain, f"\nworktree: {plain.as_posix()}", False),
                                      (tree, "", False)):
            for command in (f"cd {folder.as_posix()} && git status", f"git -C {folder.as_posix()} diff"):
                with self.subTest(folder=folder.name, line=bool(line), command=command):
                    reason = check(f"task: verify\ninput: {implement}{line}", command)
                    self.assertEqual(reason is None, allowed, reason)
        self.assertIsNone(sub_input.format_reason(f"task: verify\ninput: {implement}\nworktree: {tree.as_posix()}", "ricky"))
        self.assertTrue(sub_input.format_reason(f"task: implement\ninput: {implement}\nworktree: {tree.as_posix()}", "jelly"))

    # 입력 문서가 있는 서브에이전트는 입력 문서 작업 폴더 경계로 이동할 수 없고 그 밖의 저장소 경로로는 이동할 수 있다.
    def test_subagent_move_to_task_folder_denied(self):
        transcript = self.root / "agent.jsonl"
        transcript.write_text(json.dumps({"type": "user", "message": {"content": f"input: {TASK_DOC}"}}) + "\n", encoding="utf-8")
        data = {"tool_name": "Bash", "cwd": str(self.root), "agent_id": "a1", "agent_type": "jelly",
                "agent_transcript_path": str(transcript), "transcript_path": ""}
        for command, denied in (("cd .agent-logs/task && cat 20261221-000000-move/status.md", True), ("cd hooks && ls", False)):
            with self.subTest(command=command):
                reason = tool_hook.check({**data, "tool_input": {"command": command, "description": "판정 시험"}}, "claude")
                self.assertEqual(bool(reason and "대신 입력 문서" in reason), denied)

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

    # Codex worktree 생성 커맨드의 준비 커밋은 셸 호출 workdir 기준으로 계산한 worktree 경로의 식별자를 기록한다.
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

    # director는 조회만 허용한다. 임의 스크립트, 복합 커맨드의 쓰기와 파일 출력 옵션은 거부한다.
    def test_director_shell(self):
        for command in ("rg -n test hooks", "Get-Content a.md | Select-Object -First 3", "git diff --stat",
                        "git log --pretty=oneline", "Get-Content a.md; Get-Content b.md"):
            with self.subTest(command=command):
                self.assertIsNone(self.pre(command, agent_type="rio")[0])
        for command in ("python -B -m unittest discover", "python script.py", "git diff --output=a",
                        "Get-Content a.md | Set-Content b.md", "git status && Move-Item a b", "unknown.exe",
                        "nestlab task worktree apply -w tmp", "rg --pre script pattern", "rg a > output",
                        "git log '--output=a'", 'rg "--pre" script pattern', "git log -ofile"):
            with self.subTest(command=command):
                self.assertEqual(self.pre(command, agent_type="rio")[0], "deny")

    # 검증한 실행 파일의 작업 문서 생성과 지정 및 검사만 허용한다.
    def test_director_task_commands(self):
        from permission_handler import index as permission
        from sub_task_launchers import launcher_files
        task = "20261221-000000-move"
        launcher, body = next(iter(launcher_files(self.root).items()))
        launcher.parent.mkdir(parents=True)
        launcher.write_bytes(body.encode())
        with patch.object(permission, "TASK_DOCS_HOME", self.root), \
                patch("sub_task_launchers.shutil.which", return_value=str(launcher)):
            docs = f"nestlab task docs -t {task} -T 제목"
            for command in (docs, docs + " research implement", f"nestlab task select -t {task}",
                            "nestlab doc validate -s -t docs", "nestlab task responses --print question-task",
                            """'["값"]' | nestlab task responses common-stop""",
                            """printf '%s' '["값"]' | nestlab task responses common-measure"""):
                with self.subTest(command=command):
                    self.assertIsNone(self.pre(command, agent_type="rio")[0])
                    self.assertEqual(self.permit(command, agent_type="rio"), "allow")
            for command in (docs + " --stage plan", docs + " -r ..", docs + " && git restore file",
                            docs + " -r hooks", docs + " unexpected", docs + " >log", "nestlab wiki path .",
                            "echo '[]' | nestlab task responses common-stop > output"):
                with self.subTest(command=command):
                    self.assertEqual(self.pre(command, agent_type="rio")[0], "deny")
            launcher.write_bytes(b"modified")
            self.assertEqual(self.pre(docs, agent_type="rio")[0], "deny")

    # 작업 문서 없는 일반 배정은 허용하되 기록 정보가 포함되거나 검사할 수 없는 입력은 거부한다.
    def test_director_assignment(self):
        session = "00000000-0000-0000-0000-000000000000"
        for runner, tool in (("claude", "Agent"), ("codex", "spawn_agent")):
            for message, allowed in (("안내 문서의 오탈자를 수정하십시오.", True), (session, False),
                                     ("task: implement", False), ("task: implement\ninput: " + TASK_DOC, False)):
                with self.subTest(runner=runner, message=message):
                    data = {"tool_name": tool, "agent_type": "rio", "cwd": str(self.root), "session_id": session,
                            "transcript_path": "none", "tool_input": {"agent_type": "jelly", "message": message,
                                                                      "fork_turns": "none"}}
                    self.assertEqual(tool_hook.check(data, runner) is None, allowed)
        data["tool_input"]["message"] = "gAAAAAencoded="
        self.assertEqual(tool_hook.check(data, "codex"), sub_input.REASON_CIPHER)

    # hook을 실행하는 인터프리터의 절대 경로 실행은 허용하고 그 경로의 삭제는 막는다.
    def test_interpreter_path(self):
        python = Path(sys.executable).as_posix()
        self.assertIsNone(self.bash(f'"{python}" -m unittest discover -s hooks/tests'))
        self.assertRegex(self.bash(f'rm "{python}"') or "", "세션 경로 밖")

    # 일반 요청은 허용하고 작업 문서 배정은 형식을 검사한다.
    def test_send_message_to_subagent(self):
        doc = ".agent-logs/task/20261221-000000-move/implement.md"
        valid = f"task: reimplement\ninput: {doc}"
        transcript = self.root / "main.jsonl"
        spawn = {"type": "tool_use", "id": "t1", "name": "Agent", "input": {"name": "fixer", "subagent_type": "jelly", "prompt": valid}}
        transcript.write_text(json.dumps({"type": "assistant", "message": {"content": [spawn]}}) + "\n", encoding="utf-8")
        send = lambda to, message: tool_hook.check({"tool_name": "SendMessage", "tool_input": {"to": to, "message": message},
                                                    "cwd": str(self.root), "transcript_path": str(transcript)}, "claude")
        free = "이전 대화에서 정한 대로 수정하세요."
        with patch.dict(os.environ, {"NESTLAB_AGENT": "director"}):
            self.assertIsNone(send("a7b301809a35e71e7", valid))
            self.assertIsNone(send("a7b301809a35e71e7", free))
            self.assertEqual(send("a7b301809a35e71e7", f"task: verify\n{valid.splitlines()[1]}\n추가 설명"), sub_input.REASON_UNSUPPORTED)
            self.assertIsNone(send("fixer", valid))
            for to in ("fixer", "fixer [3fa9c1]"):
                with self.subTest(to=to):
                    self.assertIsNone(send(to, free))
            self.assertIsNone(send("main", "자유 형식 메시지"))
            self.assertIsNone(send("nestlab-48", "자유 형식 메시지"))
        self.assertIsNone(send("a7b301809a35e71e7", "buddy 세션의 자유 형식 메시지"))


if __name__ == "__main__":
    unittest.main()
