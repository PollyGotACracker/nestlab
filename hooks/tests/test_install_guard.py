"""저장소 전용 PreToolUse의 전역 설치 차단과 적용 범위를 검증한다."""
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "hooks"))
from install_guard import index as guard
from sub_protected_path import BUNDLE, HOME


class InstallGuardTest(unittest.TestCase):
    # 설치 도구 호출과 수동 교체를 셸 입력으로만 전달한다.
    def test_install_commands(self):
        for command in (
            "nestlab hook --all --global", "nestlab.cmd hook uninstall -g", "nestlab hook -ag",
            "nestlab hook install --global", "nestlab hook --global",
            'mv x "$HOME/.local/bin/nestlab"', 'mv x "$HOME/.local/bin/nestlab.cmd"',
            "python tools/nestlab/index.py hook install agent_loader --global",
            "nestlab agent install", "nestlab skill install --all --global",
            "nestlab terminal install", "nestlab.cmd terminal uninstall", "python tools/terminal_manager/index.py install",
            "echo x >> ~/.zshrc", 'cp x "$HOME/Documents/PowerShell/profile.ps1"',
            'cp x "$HOME/AppData/Roaming/Code/User/settings.json"',
            "python tools/hook_manager/index.py install -g",
            "python -m tools.hook_manager.index uninstall --global",
            "cd tools/hook_manager && python index.py install --global",
            "python -m tools.nestlab.index hook --global --all",
            "python tools/set_hooks.py install", "cd tools && py -3 set_hooks.py install",
            'sudo rm -f "$HOME/.local/share/nestlab/hooks/a.py"',
            '$p="tools/set_hooks.py"; python "$p" install',
            'Start-Process python -ArgumentList "tools/set_hooks.py", "install"',
            r'& "C:\Python\python.exe" -B -X utf8 .\tools\set_hooks.py install',
            "bash -c 'python -m tools.set_hooks install'", "python tools/set_hooks.py uninstall",
            "python -c 'from tools import set_hooks; set_hooks.install()'",
            "python -c 'from tools import set_hooks; tmp=mkdtemp(); set_hooks.install()'",
            "python - <<'PY'\nfrom tools.set_hooks import install_bundle\ninstall_bundle(Path.home())\nPY",
            "@'\nfrom tools import set_hooks\nlive=Path.home()/set_hooks.BUNDLE\nsrc.replace(live/entry)\n'@ | python -B -",
            "python -c \"(Path.home()/'.local'/'share'/'nestlab'/'a').write_text('x')\"",
            f"""python -c "shutil.copy2('a', '{(HOME / BUNDLE).as_posix()}/a')" """,
            'cp x "$HOME/.local/share/nestlab/hooks/a.py"', "echo x > ~/.local/share/nestlab/a",
            "cd ~/.local/share/nestlab && cp x hooks/a.py", "tee ~/.codex/rules/default.rules",
            'mv x "$HOME/.local/bin/nestlab-task-docs"', "echo x >> ~/.bashrc",
        ):
            for powershell in (True, False):
                with self.subTest(command=command, powershell=powershell):
                    self.assertTrue(guard.shell_install(command, ROOT, powershell))
        for command in (r'Copy-Item x "$env:USERPROFILE\.local\share\nestlab\hooks\a.py"',
                        '$x = Join-Path $HOME ".local/share/nestlab"; Copy-Item a $x',
                        'Copy-Item -Destination "$HOME/.local/share/nestlab" -Path x',
                        'Set-Content "$HOME/.claude/settings.json" x',
                        "Set-Content $PROFILE.CurrentUserAllHosts x", "'x' >> $PROFILE", "[IO.File]::WriteAllText($PROFILE, 'x')",
                        "Start-Process nestlab -ArgumentList terminal,install",
                        "Start-Process -FilePath nestlab -Verb RunAs -ArgumentList 'hook install --global'"):
            self.assertTrue(guard.shell_install(command, ROOT, True), command)
        # 보호 대상이 들어 있는 상위 폴더의 삭제와 이동도 차단한다.
        for command in ("rm -rf ~/AppData/Roaming/Code/User", "rm -rf ~/AppData/Roaming/Code/User/*", "mv ~/.claude backup"):
            self.assertTrue(guard.shell_install(command, ROOT, False), command)

    # 조회, 사용법, 설치 도구 테스트와 임시 폴더 작업은 허용한다.
    def test_allow_read_and_local_work(self):
        for command in ("python tools/set_hooks.py --help", "python tools/tests/test_set_hooks.py",
                        "nestlab hook --all", "nestlab hook check -g", "nestlab hook --list --global",
                        "nestlab terminal check", "nestlab terminal install --help", "cat ~/.zshrc",
                        "cp x .vscode/settings.json",
                        "nestlab skill --all", "nestlab hook install agent_loader",
                        "nestlab hook install --all", "nestlab task responses --help",
                        "python tools/hook_manager/index.py install --all",
                        "python -m tools.hook_manager.index check -g",
                        'echo "python tools/set_hooks.py install"', 'rg "set_hooks.py install"',
                        "python -c \"print('set_hooks.install()')\"", 'Get-Content "$HOME/.local/share/nestlab/a"',
                        "cp ~/.local/share/nestlab/hooks/a.py .", "cp x ~/.local/share/nestlab-copy/a",
                        "python -c 'shutil.copytree(Path.home()/set_hooks.BUNDLE, temp)'",
                        "cp x .agents-shared/hooks/a.py", "cp x ./tmp/.local/share/nestlab/a",
                        "Get-Content $PROFILE", "rm -rf ~/Documents/other", "mv a.txt ~/Documents",
                        "Start-Process nestlab -ArgumentList terminal,check", "Start-Process notepad README.md"):
            self.assertFalse(guard.shell_install(command, ROOT, True), command)

    # 인라인 설치와 파일 변경은 입력 코드만 검사한다. 설치 함수의 이름이나 읽기 원본으로 차단하지 않는다.
    def test_inline_targets(self):
        for code, deny in (
            ("import subprocess; subprocess.run(['python', 'tools/set_hooks.py', 'install'])", True),
            ("import subprocess; cmd=['python','-m','tools.set_hooks','uninstall']; subprocess.check_call(cmd)", True),
            ("from pathlib import Path; (Path.home()/'.local/share/nestlab/repo-root').touch()", True),
            ("import os; os.remove(os.path.expanduser('~/.local/share/nestlab/repo-root'))", True),
            ("from pathlib import Path; d=Path.home(); (d/'.local/share/nestlab/hooks/test.py').write_text('test')", True),
            ("from pathlib import Path; d=Path.home(); Path(f'{d}/.local/share/nestlab/repo-root').touch()", True),
            ("from pathlib import Path; from tools.set_hooks import BUNDLE; (Path.home()/BUNDLE/'repo-root').unlink()", True),
            ("import tools.set_hooks as s; from pathlib import Path; h=Path.home(); s.install_bundle(home=h)", True),
            ("from tools.set_hooks import install_bundle as f; from pathlib import Path; f(Path.home())", True),
            ("from tools.set_hooks import *; install()", True),
            ("from tools.hook_manager.index import *; install()", True),
            ("import tools.hook_manager.index as h; h.main(['install','--global'])", True),
            ("import tools.hook_manager.index as h; h.main(['check','--global'])", False),
            ("from tools.hook_manager import index as h; h.install()", True),
            ("from tools.hook_manager.index import install_bundle; install_bundle(Path('tmp'))", False),
            ("from tools import set_hooks; go = set_hooks.install; go()", True),
            ("import sys; from tools import set_hooks; sys.argv=['x','install']; set_hooks.main()", True),
            ("import runpy; runpy.run_path('tools/set_hooks.py', run_name='__main__')", True),
            ("import importlib; importlib.import_module('tools.set_hooks').install()", True),
            ("import importlib; m=importlib.import_module('tools.set_hooks'); m.install()", True),
            ("from pathlib import Path; [p.unlink() for p in (Path.home()/'.local/share/nestlab/hooks').glob('*.py')]", True),
            ("import os, shutil; shutil.copy2('a', os.environ['USERPROFILE']+'/.local/share/nestlab/a')", True),
            ("import os; open(os.path.join(os.environ.get('HOME'),'.local/share/nestlab/a'),'w').write('x')", True),
            ("from pathlib import Path; p: Path = Path.home()/'.local/share/nestlab/a'; p.write_text('x')", True),
            ("from pathlib import Path; [print(p.read_text()) for p in (Path.home()/'.local/share/nestlab').rglob('*.py')]", False),
            ("from pathlib import Path; [p.unlink() for p in Path('tmp').glob('*.py')]", False),
            ("from pathlib import Path; [(Path('tmp') / s / 'x').mkdir() for s in ('a', 'b')]", False),
            ("import os; [os.remove(p) for p in ('tmp/a', os.path.expanduser('~/.local/share/nestlab/a'))]", True),
            ("import unittest; unittest.main()", False),
            ("import tempfile, pathlib, tools.set_hooks as s; s.install_bundle(pathlib.Path(tempfile.mkdtemp()))", False),
            ("from tools import set_hooks; from tempfile import TemporaryDirectory; from pathlib import Path; "
             "d=TemporaryDirectory(); set_hooks.install_bundle(Path(d.name))", False),
            ("from pathlib import Path; Path('tmp.txt').write_text((Path.home()/'.local/share/nestlab/repo-root').read_text())", False),
            ("import subprocess; subprocess.run(['python', 'tools/set_hooks.py', '--help'])", False),
            ("from pathlib import Path; Path('tmp.txt').write_text('~/.local/share/nestlab/repo-root')", False),
            ("print('~/.local/share/nestlab/repo-root'.replace('a','b'))", False),
        ):
            for powershell in (True, False):
                with self.subTest(code=code, powershell=powershell):
                    self.assertEqual(guard.shell_install(f'python -c "{code}"', ROOT, powershell), deny)
        code = ("from pathlib import Path\nfrom tools import set_hooks\nfrom tempfile import TemporaryDirectory\n"
                "with TemporaryDirectory() as tmp:\n    set_hooks.install_bundle(Path(tmp))")
        self.assertFalse(guard.shell_install(f"python - <<'PY'\n{code}\nPY", ROOT, False))
        loop = "from pathlib import Path\nfor p in (Path.home()/'.local/share/nestlab').rglob('*.py'):\n    p.unlink()"
        self.assertTrue(guard.shell_install(f"python - <<'PY'\n{loop}\nPY", ROOT, False))
        self.assertTrue(guard.shell_install("python -Bc 'from tools import set_hooks; set_hooks.install()'", ROOT, False))
        self.assertTrue(guard.shell_install("python -Wignore tools/set_hooks.py install", ROOT, False))

    # PowerShell의 경로, 본문과 리다이렉트 대상을 구분한다.
    def test_powershell_content(self):
        dest = '"$HOME/.local/share/nestlab/repo-root"'
        for command, deny in (
            (f"Set-Content -Path tmp/test.txt -Value {dest}", False),
            (f"Set-Content tmp/test.txt {dest}", False),
            (f"Add-Content -Value {dest} -LiteralPath tmp/test.txt", False),
            (f"Out-File -FilePath notes.md -InputObject {dest}", False),
            (f"New-Item -Path notes.md -ItemType File -Value {dest}", False),
            (f"Set-Content -Value local -LiteralPath {dest}", True),
            (f"'x' | Out-File -Append {dest}", True),
            (f"New-Item -ItemType File -Force {dest}", True),
            (f"Set-Content tmp/test.txt value > {dest}", True),
        ):
            self.assertEqual(guard.shell_install(command, ROOT, True), deny, command)

    # 현재 저장소의 하위 폴더와 외부의 동명 저장소에서 같은 도구 호출을 대조한다.
    def test_scope_and_edits(self):
        path = str(HOME / BUNDLE / "hooks" / "a.py")
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / ROOT.name
            subprocess.run(["git", "init", "-q", str(other)], check=True)
            for name, args in (("Bash", {"command": "python tools/set_hooks.py install", "workdir": tmp}),
                               ("Write", {"file_path": path}), ("Edit", {"file_path": path}),
                               ("Edit", {"file_path": "~/.local/share/nestlab/hooks/a.py"}),
                               ("apply_patch", {"patch": "*** Update File: a\n*** Move to: " + path})):
                data = {"tool_name": name, "tool_input": args, "permission_mode": "bypassPermissions"}
                self.assertTrue(guard.blocked({**data, "cwd": str(ROOT / "tools")}), name)
                self.assertFalse(guard.blocked({**data, "cwd": str(other)}), name)
            self.assertFalse(guard.blocked({"cwd": str(ROOT), "tool_name": "Read", "tool_input": {"file_path": path}}))
        # git으로 저장소 루트를 찾지 못해도 하위 폴더의 설치 호출을 차단한다.
        with patch.object(guard, "project_root", side_effect=Path):
            self.assertTrue(guard.blocked({"cwd": str(ROOT / "tools"), "tool_name": "Bash",
                                           "tool_input": {"command": "python set_hooks.py install"}}))

    # 두 프로젝트 설정의 진입점과 실제 표준 입출력을 확인한다.
    def test_pre_tool_use(self):
        claude = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
        codex = tomllib.loads((ROOT / ".codex/config.toml").read_text(encoding="utf-8"))
        for config in (claude, codex):
            entry = config["hooks"]["PreToolUse"][0]
            self.assertRegex("Bash", entry["matcher"])
            self.assertIn("hooks/install_guard/index.py", entry["hooks"][0]["command"])
        self.assertIn("hooks/install_guard/index.py", codex["hooks"]["PreToolUse"][0]["hooks"][0]["commandWindows"])
        for command, deny in (("python tools/set_hooks.py install", True), ("git status", False)):
            data = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(ROOT)}
            out = subprocess.run([sys.executable, "-B", "-X", "utf8", guard.__file__], input=json.dumps(data),
                                 capture_output=True, encoding="utf-8", check=True).stdout
            if deny:
                verdict = json.loads(out)["hookSpecificOutput"]
                self.assertEqual(verdict["permissionDecision"], "deny")
                self.assertEqual(verdict["permissionDecisionReason"], guard.DENY)
            else:
                self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
