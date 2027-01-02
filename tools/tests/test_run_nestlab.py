"""임시 프로젝트와 사용자 홈에서 nestlab 커맨드의 적용 범위를 검증한다."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "nestlab/index.py"
sys.path.insert(0, str(CLI.parents[2] / ".agents-shared/hooks/common"))
from sub_task_launchers import launcher_files


class NestlabTest(unittest.TestCase):
    # 실제 홈과 분리된 사용자 설정과 현재 프로젝트를 준비한다.
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.home = base / "home"
        self.project = base / "current project"
        self.project.mkdir()
        (self.home / ".codex").mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))

    # 설치 도구의 종료 코드와 진단 메시지를 확인한다.
    def cli(self, *args, expected=0):
        result = subprocess.run([sys.executable, "-B", str(CLI), *args], cwd=self.project,
                                env=self.env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stdout

    # 임시 저장소의 위키 설정만 갱신하고 잘못된 입력에서는 기존 값을 유지한다.
    def test_wiki_path(self):
        repo = self.project
        settings = repo / ".agents-shared/settings"
        settings.mkdir(parents=True)
        target = settings / "wiki-root"
        for rel in ("tools/nestlab/index.py", "tools/wiki_path_manager/index.py",
                    "tools/common/sub_repo_paths.py", ".agents-shared/hooks/common/sub_paths.py"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(CLI.parents[2] / rel, repo / rel)
        wiki = repo / "wiki folder"
        wiki.mkdir()
        command = [sys.executable, "-B", str(repo / "tools/nestlab/index.py"), "wiki", "path"]
        self.assertEqual(subprocess.run(command, cwd=self.home, env=self.env, capture_output=True).returncode, 1)
        for value, code in ((str(wiki), 0), ("relative", 2), (str(repo / "missing"), 2),
                            (str(target), 2), (wiki.anchor, 2)):
            result = subprocess.run([*command, value], cwd=repo, env=self.env, capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual(target.read_text(encoding="utf-8"), wiki.resolve().as_posix() + "\n")

        result = subprocess.run(command, cwd=self.home, env=self.env, capture_output=True, check=True)
        self.assertEqual(result.stdout.decode("utf-8").strip(), wiki.resolve().as_posix())

    # 다른 프로그램이 Windows 실행 파일을 직접 호출하면 cmd가 해석하는 문자도 인자로 전달하고 종료 코드를 유지한다.
    @unittest.skipUnless(os.name == "nt", "Windows 실행 파일")
    def test_windows_launcher_arguments(self):
        code = self.home / "code"
        entry = code / "tools/nestlab/index.py"
        entry.parent.mkdir(parents=True)
        entry.write_text(f"import json, runpy, sys\nargs = runpy.run_path({str(CLI)!r})['command_args']()\n"
                         "print(json.dumps(args))\nsys.exit(7)\n", encoding="utf-8")
        launcher, body = next(item for item in launcher_files(self.home, code).items() if item[0].suffix == ".cmd")
        launcher.parent.mkdir(parents=True)
        launcher.write_bytes(body.encode("utf-8"))
        for value in ("내용", "연구R&D", "첫 줄\n둘째 줄", "100% %PATH%", "a & b | c > d", '따옴표 "안"'):
            with self.subTest(value=value):
                result = subprocess.run([str(launcher), "-a", value], env=self.env, capture_output=True, text=True)
                self.assertEqual((result.returncode, json.loads(result.stdout)), (7, ["-a", value]))

        # cmd에서 연결한 커맨드는 그대로 실행한다.
        result = subprocess.run(f'cmd /c "call "{launcher}" -a x & echo next"', env=self.env, capture_output=True, text=True)
        self.assertEqual(result.stdout.split("\n")[:2], ['["-a", "x"]', "next"])

    # 동작별 도움말과 허용 옵션을 구분한다.
    def test_actions(self):
        for tool, action in (("skill", "install"), ("hook", "install")):
            self.assertIn(f"nestlab {tool} {action}", self.cli(tool, action, "-h"))
            self.assertIn("--all", self.cli(tool, action, "--help"))
            self.cli(tool, action, expected=2)
            self.cli(tool, action, "wiki" if tool == "skill" else "agent_loader", "--all", expected=2)
            self.cli(tool, "check", "--all", expected=2)
            self.cli(tool, "uninstall", "unknown", expected=2)
        self.assertIn("agent_loader\tNestlab 에이전트 지침 로더(Agent Loader)", self.cli("hook", "list"))

    # 위치가 충돌하거나 상대경로이면 설치하지 않는다.
    def test_location_errors(self):
        for target in ("skill", "hook"):
            self.cli(target, "--all", "--global", "--path", str(self.project), expected=2)
            self.cli(target, "--all", "-p", "relative", expected=2)
            self.cli(target, "install", "unknown", expected=2)
        self.assertFalse(list(self.project.iterdir()))
        self.assertFalse(list((self.home / ".codex").iterdir()))

    # 경로를 생략하면 현재 폴더에만 적용하고 전역 옵션은 임시 홈에만 적용한다.
    def test_scope(self):
        for tool, name, entry in (("skill", "wiki", ".agents/skills/wiki/SKILL.md"),
                                  ("hook", "agent_loader", ".local/share/nestlab/selected.json")):
            self.assertIn(name, self.cli(tool, "--list"))
            self.cli(tool, "install", name)
            self.assertTrue((self.project / entry).is_file())
            self.assertFalse((self.home / entry).exists())
            self.cli(tool, "check")
            self.cli(tool, "install", name, "-g")
            self.assertTrue((self.home / entry).is_file())
            teardown = ["uninstall", "--all"] if tool == "skill" else ["uninstall"]
            self.cli(tool, *teardown, "--global")
            self.assertFalse((self.home / entry).exists())
            self.assertTrue((self.project / entry).exists())
            self.cli(tool, *teardown)
            self.assertFalse((self.project / entry).exists())


if __name__ == "__main__":
    unittest.main()
