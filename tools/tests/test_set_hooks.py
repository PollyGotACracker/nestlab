#!/usr/bin/env python3
"""임시 홈에서 훅 설치, 설정 병합 및 제거를 검증한다."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hook_manager import index as set_hooks

CLAUDE = {"agent": "x", "permissions": {"deny": ["Read(a)"]},
          "hooks": {"Stop": [{"hooks": [{"command": "<PYTHON> <NESTLAB>/.agents-shared/hooks/a.py"}]}]}}
CODEX = ('sandbox_mode = "workspace-write"\napproval_policy = "on-request"\n\n[features]\nhooks = true\n\n'
         "[[hooks.Stop]]\n\n[[hooks.Stop.hooks]]\ncommand = '<PYTHON> <NESTLAB>/.agents-shared/hooks/a.py'\n")
BEGIN = "# >>> nestlab >>>"
# Claude 사용자 설정 파일 이름
FILLED_CLAUDE = Path(set_hooks.FILLED[0][1]).name


class SetHooksTest(unittest.TestCase):
    # 설치본을 외부 프로젝트에서 호출하고 같은 이름의 사용자 실행 파일을 보존한다.
    def test_task_docs_command_install_and_external_execution(self):
        code = set_hooks.install_bundle(self.home)
        folder = self.home / ".local" / "bin"
        external = self.home / "project"
        external.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(folder) + os.pathsep + os.environ.get("PATH", "")}):
            lines = set_hooks.install_task_docs(self.home, code)
            self.assertIn("- nestlab 커맨드 해석: 설치 위치 확인", lines)
            command = ["cmd", "/d", "/c", "nestlab"] if sys.platform == "win32" else ["nestlab"]
            output = subprocess.run(command + ["task", "responses", "--print", "common-stop"], cwd=external,
                                    check=True, capture_output=True, text=True, encoding="utf-8")
            self.assertIn("[common: stop]", output.stdout)
            self.assertEqual(list(external.iterdir()), [])
            managed = folder / "nestlab.cmd"
            managed.write_bytes(b"custom user command\r\n")
            lines = set_hooks.install_task_docs(self.home, code)
            self.assertEqual(managed.read_bytes(), b"custom user command\r\n")
            self.assertIn("- nestlab.cmd: 기존 파일 충돌, 보존", lines)

    # 재설치 시 이전 작업 커맨드 중 관리 표시가 있는 파일만 제거한다.
    def test_upgrade_launchers(self):
        folder = self.home / ".local/bin"
        folder.mkdir(parents=True)
        for action in ("docs", "select", "responses"):
            for suffix in ("", ".cmd"):
                (folder / f"nestlab-task-{action}{suffix}").write_text("# nestlab task docs launcher\n", encoding="utf-8")
        custom = folder / "nestlab-task-select.cmd"
        custom.write_text("custom", encoding="utf-8")
        set_hooks.install_task_docs(self.home)
        self.assertEqual({p.name for p in folder.iterdir()}, {"nestlab", "nestlab.cmd", "nestlab-task-select.cmd"})
        self.assertEqual(custom.read_text(encoding="utf-8"), "custom")

    # 임시 홈과 설정 원본을 준비한다.
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.bashrc = self.home / ".bashrc"
        self.settings = self.tmp / "settings"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".codex").mkdir()
        for rel in ("claude", "codex/rules"):
            (self.settings / rel).mkdir(parents=True)
        (self.settings / "bashrc.sh").write_text(f"{BEGIN}\nA\n# <<< nestlab <<<\n", encoding="utf-8")
        (self.settings / "claude/settings.example.json").write_text(json.dumps(CLAUDE), encoding="utf-8")
        (self.settings / "codex/config.example.toml").write_text(CODEX, encoding="utf-8")
        (self.settings / "codex/rules/default.rules").write_text('prefix_rule(pattern=["rm"], decision="prompt")\n', encoding="utf-8")

        # 설치본 검사는 전용 시험에서만 실행한다.
        self.check_bundle = set_hooks.check_bundle
        patcher = mock.patch.object(set_hooks, "check_bundle")
        patcher.start()
        self.addCleanup(patcher.stop)

    # 프로젝트 안에서 선택 항목을 누적하고 중복 등록과 전역 설정 변경을 방지한다.
    def test_project_selection(self):
        root = (self.tmp / "project space").resolve()
        claude = root / ".claude/settings.json"
        config = root / ".codex/config.toml"
        set_hooks.write(claude, '{"agent":"rio"}')
        set_hooks.write(config, 'approvals_reviewer = "user"\n[features]\nhooks = true\n')
        for name in ("agent_loader", "task_tracker", "agent_loader"):
            set_hooks.project_hooks(root, {name}, True)
            data = json.loads(set_hooks.read(claude))
            cfg = tomllib.loads(set_hooks.read(config))
            self.assertEqual(data["agent"], "rio")
            self.assertEqual(cfg["approvals_reviewer"], "user")
            for target in (data, cfg):
                self.assertEqual(len(target["hooks"]["SessionStart"]), 1)
                self.assertNotIn("Stop", target["hooks"])
                self.assertIn(root.as_posix(), target["hooks"]["SessionStart"][0]["hooks"][0]["command"])
        for target in (data, cfg):
            self.assertIn("PostToolUse", target["hooks"])
            self.assertEqual(len(target["hooks"]["UserPromptSubmit"][0]["hooks"]), 1)
        self.assertFalse((root / ".bashrc").exists())
        self.assertFalse(self.bundle.exists())
        set_hooks.project_hooks(root, set(), False)
        self.assertEqual(json.loads(set_hooks.read(claude)), {"agent": "rio"})
        self.assertEqual(tomllib.loads(set_hooks.read(config)), {"approvals_reviewer": "user", "features": {"hooks": True}})

    # 이전 진입점 이름으로 선택한 훅도 추가 설치 후 새 경로에서 동작하도록 등록한다.
    def test_upgrade_selected_hooks(self):
        root = (self.tmp / "old project").resolve()
        bundle = root / set_hooks.BUNDLE
        old = {"names": ["load_agent", "show_statusline", "check_doc_rule"], "claude": {}, "codex": ""}
        set_hooks.install_bundle(root, old)
        set_hooks.project_hooks(root, {"task_tracker"}, True)
        self.assertEqual(set_hooks.registered_hooks(root), {"agent_loader", "status_bar", "document_validator", "task_tracker"})
        for config in (root / ".claude/settings.json", root / ".codex/config.toml"):
            text = set_hooks.read(config)
            self.assertIn("/agent_loader/index.py", text)
            self.assertIn("/status_bar/index.py", text)
            self.assertIn("/tools/document_validator/index.py", text)

    # 전체 설치는 상태표시줄과 모든 이벤트를 등록하고 다른 설치본은 보존한다.
    def test_project_all(self):
        root = self.tmp / "project"
        with (mock.patch.object(sys, "argv", ["index.py", "install", "--all", "--path"]),
              mock.patch("builtins.input", side_effect=["relative", f'"{root}"']),
              mock.patch.object(set_hooks, "check_bundle", self.check_bundle)):
            self.assertEqual(set_hooks.main(), 0)
        cfg = tomllib.loads(set_hooks.read(root / ".codex/config.toml"))
        self.assertIn("nestlab_status", cfg["mcp_servers"])
        self.assertEqual(len(cfg["hooks"]["Stop"][0]["hooks"]), 3)
        self.assertNotIn("sandbox_mode", cfg)
        self.assertIn("WorktreeCreate", json.loads(set_hooks.read(root / ".claude/settings.json"))["hooks"])
        with self.assertRaises(ValueError):
            set_hooks.project_hooks(Path.home(), {"agent_loader"}, True)

    # 이전 전역 설치본에 선택 기록이 없어도 등록된 훅을 유지하고 누락된 훅을 추가한다.
    def test_add_to_legacy(self):
        set_hooks.install_bundle(self.home)
        with mock.patch.object(Path, "home", return_value=self.home):
            self.assertEqual(set_hooks.main(["check", "--global"]), 1)
            for name in ("agent_loader", "document_inspector"):
                self.assertEqual(set_hooks.main(["install", "--global", "--add", name]), 0)
            self.assertEqual(set_hooks.registered_hooks(self.home), {"agent_loader", "document_inspector"})
            self.assertEqual(set_hooks.main(["check", "--global"]), 0)
            self.assertFalse(self.bashrc.exists())

    # 임시 홈의 hook 설치 폴더이다.
    @property
    def bundle(self) -> Path:
        return (self.home / set_hooks.BUNDLE).resolve()

    # 설치본의 hook은 저장소 코드가 깨져도 동작하고, 에이전트 문서 경로는 저장소를 가리킨다.
    def test_bundle_runs_apart_from_repository(self):
        repo = (self.tmp / "repo").resolve()
        shutil.copytree(set_hooks.ROOT, repo, ignore=shutil.ignore_patterns(
            ".git", "__pycache__", "assets", "reports", ".agent-logs", "worktrees", "node_modules",
            "settings.json", "config.toml", "wiki-root", "local.json"))
        with mock.patch.object(set_hooks, "ROOT", repo):
            code = set_hooks.install_bundle(self.home)
            self.assertFalse((code / "hooks").exists())
            for path in (repo / ".agents-shared/hooks").rglob("*.py"):
                path.write_text("raise RuntimeError('broken')\n", encoding="utf-8")
            self.check_bundle(code)
            with self.assertRaisesRegex(ValueError, "기존 설치본을 유지"):
                self.check_bundle(repo)
        script = (f"import sys; sys.path.insert(0, {str(code / '.agents-shared/hooks/common')!r}); import sub_paths as p; "
                  "print(p.AGENT_DIR, p.TEMPLATE_DIR, sep='|')")
        shown = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script], check=True, capture_output=True,
                               text=True, encoding="utf-8").stdout
        self.assertEqual([Path(part) for part in shown.strip().split("|")],
                         [repo / ".claude/agents", self.bundle / ".agents-shared/templates/workflow"])

    # 새 복사본이 검사를 통과하지 못하면 기존 설치본과 전역 설정을 유지한다.
    def test_failed_check_keeps_previous_bundle(self):
        self.run_install()
        marker = self.bundle / ".agents-shared/hooks/marker.txt"
        marker.write_text("old", encoding="utf-8")
        before = (self.home / ".codex/config.toml").read_bytes()
        with mock.patch.object(set_hooks, "check_bundle", side_effect=ValueError("x")), self.assertRaises(ValueError):
            self.run_install()
        self.assertTrue(marker.exists())
        self.assertEqual([path.name for path in self.bundle.parent.iterdir()], [self.bundle.name])
        self.assertEqual((self.home / ".codex/config.toml").read_bytes(), before)
        self.run_install()
        self.assertFalse(marker.exists())

    # 제거는 nestlab 항목만 지우고 사용자 항목과 사용자가 만든 실행 파일을 보존한다.
    def test_uninstall_removes_only_nestlab_items(self):
        claude, config = self.home / ".claude" / FILLED_CLAUDE, self.home / ".codex/config.toml"
        rules = self.home / ".codex/rules/default.rules"
        rules.parent.mkdir()
        user = {"model": "m", "permissions": {"deny": ["Read(u)"]}, "hooks": {"Stop": [{"hooks": [{"command": "user"}]}]}}
        claude.write_text(json.dumps(user), encoding="utf-8")
        config.write_text('model = "m"\n\n[features]\nfoo = true\n', encoding="utf-8")
        rules.write_text('prefix_rule(pattern=["rg"], decision="allow")\n', encoding="utf-8")
        self.bashrc.write_text("export X=1\n", encoding="utf-8")
        self.run_install()
        custom = self.home / ".local/bin/nestlab-task-docs"
        custom.write_text("custom", encoding="utf-8")
        set_hooks.uninstall(self.settings, self.bashrc, self.home)
        self.assertEqual(json.loads(claude.read_text(encoding="utf-8")), user)
        self.assertEqual(tomllib.loads(config.read_text(encoding="utf-8")), {"model": "m", "features": {"foo": True}})
        self.assertEqual(rules.read_text(encoding="utf-8"), 'prefix_rule(pattern=["rg"], decision="allow")\n')
        self.assertEqual(self.bashrc.read_text(encoding="utf-8"), "export X=1\n")
        self.assertEqual([path.name for path in custom.parent.iterdir()], ["nestlab-task-docs"])
        self.assertFalse(self.bundle.exists())

    # 저장소 경로로 시작하는 다른 폴더의 사용자 hook은 설치와 제거 뒤에도 보존한다.
    def test_hook_in_similar_folder_is_kept(self):
        claude = self.home / ".claude" / FILLED_CLAUDE
        user = {"hooks": {"Stop": [{"hooks": [{"command": f"python {set_hooks.ROOT.as_posix()}-other/my_hook.py"}]}]}}
        claude.write_text(json.dumps(user), encoding="utf-8")
        self.run_install()
        set_hooks.uninstall(self.settings, self.bashrc, self.home)
        self.assertEqual(json.loads(claude.read_text(encoding="utf-8")), user)

    # 이전 상태표시줄 경로는 제거하고 사용자가 지정한 다른 커맨드는 보존한다.
    def test_legacy_status_without_snapshot(self):
        template = self.settings / "claude/settings.example.json"
        status = {"command": "<PYTHON> <NESTLAB>/.agents-shared/hooks/status_bar/index.py"}
        set_hooks.write(template, json.dumps({"statusLine": status}))
        claude = self.home / ".claude/settings.json"
        for command in ("show_statusline.py", "show_statusline.py.custom"):
            with self.subTest(command=command):
                set_hooks.install_bundle(self.home)
                old = set_hooks.fill(status["command"], code=self.bundle).replace("status_bar/index.py", command)
                set_hooks.write(claude, json.dumps({"statusLine": {"command": old}}))
                set_hooks.uninstall(self.settings, self.bashrc, self.home)
                expected = {} if command == "show_statusline.py" else {"statusLine": {"command": old}}
                self.assertEqual(json.loads(set_hooks.read(claude)), expected)

    # 저장소에 지난 설치 내용이 없어도 설치한 설정을 제거한다.
    def test_uninstall_without_install_record(self):
        self.run_install()
        for _, filled in set_hooks.FILLED:
            (self.settings / filled).unlink()
        set_hooks.uninstall(self.settings, self.bashrc, self.home)
        self.assertEqual(json.loads((self.home / ".claude" / FILLED_CLAUDE).read_text(encoding="utf-8")), {})
        config = tomllib.loads((self.home / ".codex/config.toml").read_text(encoding="utf-8"))
        self.assertEqual({key: value for key, value in config.items() if value}, {})

    # 설치 폴더 자리에 있는 다른 폴더와 링크 대상은 설치와 제거에서 보존한다.
    def test_foreign_bundle_folder_is_kept(self):
        target = self.home / set_hooks.BUNDLE
        target.mkdir(parents=True)
        (target / "user.txt").write_text("user", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "설치를 중단"):
            self.run_install()
        set_hooks.uninstall(self.settings, self.bashrc, self.home)
        self.assertEqual([path.name for path in target.iterdir()], ["user.txt"])

        # 관리 파일이 있는 폴더도 링크로 연결된 대상이면 지우지 않는다.
        linked = self.tmp / "linked"
        target.replace(linked)
        (linked / "repo-root").write_text("x", encoding="utf-8")
        if sys.platform == "win32":
            subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(target), str(linked)], check=True, capture_output=True)
        else:
            target.symlink_to(linked)
        set_hooks.uninstall(self.settings, self.bashrc, self.home)
        self.assertTrue((linked / "user.txt").exists())

    # 설치하지 않은 홈에서 제거해도 파일을 만들지 않는다.
    def test_uninstall_without_install_changes_nothing(self):
        set_hooks.uninstall(self.settings, self.bashrc, self.home)
        self.assertEqual([path.name for path in self.home.rglob("*") if path.is_file()], [])

    # 임시 홈 기준으로 설치를 실행하는 보조 함수이다.
    def run_install(self):
        set_hooks.install(self.settings, self.bashrc, self.home)

    # 자리표시가 실제 경로로 채워지는지 확인한다.
    def test_fills_placeholders(self):
        self.run_install()
        for rel in ("claude/settings.json", "codex/config.toml"):
            text = (self.settings / rel).read_text(encoding="utf-8")
            self.assertNotIn("<NESTLAB>", text)
            self.assertNotIn("<PYTHON>", text)
            self.assertIn(self.bundle.as_posix(), text)

    # 두 셸의 프로필에서 재설치 후 관리 블록 하나와 제거 후 사용자 본문을 확인한다.
    def test_prompt_profiles(self):
        profiles = {self.home / ".zshrc": "prompt.zsh", self.home / "profile.ps1": "prompt.ps1"}
        for path, source in profiles.items():
            path.write_bytes("# 사용자 설정\r\n".encode())
            shutil.copyfile(set_hooks.SETTINGS / source, self.settings / source)
        with mock.patch.object(set_hooks, "prompt_profiles", return_value=profiles):
            self.run_install()
            self.run_install()
            for path, source in profiles.items():
                self.assertEqual(set_hooks.read(path).count(BEGIN), 1)
                self.assertIn(set_hooks.read(self.settings / source).strip(), set_hooks.read(path))
            set_hooks.uninstall(self.settings, self.bashrc, self.home)
            for path in profiles:
                self.assertEqual(path.read_bytes(), "# 사용자 설정\r\n".encode())

    # bashrc 블록이 추가와 교체되고 사용자 줄이 보존되는지 확인한다.
    def test_bashrc_block_is_appended_replaced_and_user_lines_kept(self):
        self.bashrc.parent.mkdir(parents=True, exist_ok=True)
        self.bashrc.write_text("export X=1\n", encoding="utf-8")
        self.run_install()
        self.run_install()
        text = self.bashrc.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("export X=1\n"))
        self.assertEqual(text.count(BEGIN), 1)

    # bashrc 실행 함수가 러너와 에이전트 이름을 터미널 제목으로 보내고 CLI 제목 갱신을 끄는지 확인한다.
    def test_bashrc_functions_send_runner_and_agent_title(self):
        bash = (Path(os.environ.get("ProgramFiles", ""), "Git", "bin", "bash.exe")
                if sys.platform == "win32" else Path("/bin/bash"))
        if not bash.exists():
            self.skipTest("Bash 없음")
        stubs = self.tmp / "bin"
        stubs.mkdir()
        for cli in ("claude", "codex"):
            (stubs / cli).write_text('#!/bin/sh\necho "[$*] off=$CLAUDE_CODE_DISABLE_TERMINAL_TITLE agent=$NESTLAB_AGENT"\n',
                                     encoding="utf-8", newline="\n")
            (stubs / cli).chmod(0o755)
        script = ('PATH="$(cygpath -u "$STUBS" 2>/dev/null || echo "$STUBS"):$PATH"; source "$BASHRC"; '
                  "claude agent rio -p x; claude -v; codex agent nico exec")
        env = {key: value for key, value in os.environ.items() if key not in ("CLAUDE_CODE_DISABLE_TERMINAL_TITLE", "NESTLAB_AGENT")}
        env |= {"STUBS": str(stubs), "BASHRC": (set_hooks.ROOT / ".agents-shared/settings/bashrc.sh").as_posix()}
        output = subprocess.run([str(bash), "--noprofile", "--norc", "-c", script], cwd=self.tmp, env=env,
                                check=True, capture_output=True, text=True, encoding="utf-8").stdout
        idle = "\x1b]0;bash\x07"
        self.assertEqual(output, "\x1b]0;claude-rio\x07[--agent rio -p x] off=1 agent=\n" + idle
                         + "\x1b]0;claude\x07[-v] off=1 agent=\n" + idle
                         + "\x1b]0;codex-nico\x07[--no-daemon -c tui.terminal_title=[] exec] off= agent=nico\n" + idle)

    # 대화형 셸은 경로, 브랜치와 종료 코드 프롬프트를 한 번만 연결하고 비대화형 셸은 연결하지 않는지 확인한다.
    def test_bashrc_prompt_applies_only_to_interactive_shell(self):
        bash = (Path(os.environ.get("ProgramFiles", ""), "Git", "bin", "bash.exe")
                if sys.platform == "win32" else Path("/bin/bash"))
        if not bash.exists():
            self.skipTest("Bash 없음")
        subprocess.run(["git", "init", "-q", "-b", "topic", str(self.tmp)], check=True)
        script = ('source "$BASHRC"; source "$BASHRC"; echo "[$PROMPT_COMMAND]"; '
                  '(exit 3); nestlab_prompt >/dev/null; echo "$NESTLAB_PATH|$NESTLAB_BRANCH|$PS1"')
        env = {key: value for key, value in os.environ.items() if key != "PROMPT_COMMAND"}
        env["BASHRC"] = (set_hooks.ROOT / ".agents-shared/settings/bashrc.sh").as_posix()
        for option, connected in (("-ic", "[nestlab_prompt]"), ("-c", "[]")):
            output = subprocess.run([str(bash), "--noprofile", "--norc", option, script], cwd=self.tmp, env=env,
                                    capture_output=True, text=True, encoding="utf-8").stdout
            self.assertEqual(output.splitlines()[0], connected)
            self.assertIn(f"{self.tmp.name}|topic|", output)
            self.assertIn("exit:3", output)

    # 설치된 bashrc 함수가 제목을 보내지 않아도 저장소 터미널이 러너와 에이전트 이름을 보내는지 확인한다.
    def test_start_shell_sends_title_with_outdated_bashrc(self):
        bash = (Path(os.environ.get("ProgramFiles", ""), "Git", "bin", "bash.exe")
                if sys.platform == "win32" else Path("/bin/bash"))
        if not bash.exists():
            self.skipTest("Bash 없음")
        home = self.tmp / "shell_home"
        home.mkdir()
        (home / ".bash_profile").write_text('claude() { command claude "$@"; }\ncodex() { command codex "$@"; }\n',
                                            encoding="utf-8", newline="\n")
        script = ('source "$START_SHELL"; command() { :; }; '
                  "claude agent rio; claude; codex agent nico; codex")
        env = os.environ | {"HOME": str(home), "CHERE_INVOKING": "1", "NESTLAB_START": "",
                            "START_SHELL": (set_hooks.ROOT / ".agents-shared/terminal/start_shell.sh").as_posix()}
        output = subprocess.run([str(bash), "--noprofile", "--norc", "-c", script], cwd=self.tmp, env=env,
                                check=True, capture_output=True, text=True, encoding="utf-8").stdout
        idle = "\x1b]0;bash\x07"
        self.assertEqual(output, "".join(f"\x1b]0;{title}\x07{idle}"
                                         for title in ("claude-rio", "claude", "codex-nico", "codex")))

    # Claude 설정 병합이 사용자 항목을 보존하고 반복 실행해도 같은지 확인한다.
    def test_claude_merge_keeps_user_items_and_is_idempotent(self):
        path = self.home / ".claude/settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        user = {"model": "m", "permissions": {"deny": ["Read(u)"], "allow": ["Bash(u)"]},
                "hooks": {"Stop": [{"hooks": [{"command": "user"}]}]}}
        path.write_text(json.dumps(user), encoding="utf-8")
        self.run_install()
        first = path.read_text(encoding="utf-8")
        self.run_install()
        self.assertEqual(first, path.read_text(encoding="utf-8"))
        data = json.loads(first)
        self.assertEqual(data["model"], "m")
        self.assertEqual(data["permissions"]["deny"], ["Read(u)", "Read(a)"])
        self.assertEqual(data["permissions"]["allow"], ["Bash(u)"])
        self.assertEqual(len(data["hooks"]["Stop"]), 2)
        self.assertEqual(data["hooks"]["Stop"][0]["hooks"][0]["command"], "user")

    # 지난 설치 스냅숏에 없는 이전 nestlab hook 그룹은 재설치로 지우고 사용자 hook은 보존한다.
    def test_previous_nestlab_groups_removed_without_snapshot(self):
        path = self.home / ".claude/settings.json"
        nestlab = set_hooks.fill("<PYTHON> <NESTLAB>/hooks/a.py")
        user = {"hooks": {"Stop": [{"hooks": [{"command": nestlab}, {"command": nestlab + " --old"}]},
                                   {"hooks": [{"command": "user"}, {"command": nestlab + " --mixed"}]}],
                          "PreToolUse": [{"matcher": ".*", "hooks": [{"command": nestlab + " --old"}]}]}}
        path.write_text(json.dumps(user), encoding="utf-8")
        self.run_install()
        hooks = json.loads(path.read_text(encoding="utf-8"))["hooks"]
        commands = [h["command"] for groups in hooks.values() for g in groups for h in g["hooks"]]
        self.assertEqual(commands, ["user", set_hooks.fill("<PYTHON> <NESTLAB>/.agents-shared/hooks/a.py", code=self.bundle)])
        self.assertNotIn("PreToolUse", hooks)

    # Codex 설정 병합이 사용자 항목을 보존하고 반복 실행해도 같은지 확인한다.
    def test_codex_merge_keeps_user_items_and_is_idempotent(self):
        path = self.home / ".codex/config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('approval_policy = "never"\napprovals_reviewer = "auto_review"\n\n[features]\nfoo = true\n\n[plugins.p]\nenabled = true\n',
                        encoding="utf-8")
        rules = self.home / ".codex/rules/default.rules"
        rules.parent.mkdir(parents=True, exist_ok=True)
        rules.write_text('prefix_rule(pattern=["rg"], decision="allow")\n', encoding="utf-8")
        self.run_install()
        first, first_rules = path.read_text(encoding="utf-8"), rules.read_text(encoding="utf-8")
        self.run_install()
        self.assertEqual(first, path.read_text(encoding="utf-8"))
        self.assertEqual(first_rules, rules.read_text(encoding="utf-8"))
        data = tomllib.loads(first)
        self.assertNotIn("approvals_reviewer", data)
        self.assertEqual(data["approval_policy"], "on-request")
        self.assertEqual(data["sandbox_mode"], "workspace-write")
        self.assertEqual(data["features"], {"foo": True, "hooks": True})
        self.assertTrue(data["plugins"]["p"]["enabled"])
        self.assertEqual(len(data["hooks"]["Stop"]), 1)
        self.assertTrue(first_rules.startswith('prefix_rule(pattern=["rg"]'))
        self.assertIn('pattern=["rm"]', first_rules)

    # 예제 [features]의 새 키는 추가되고 사용자 값은 보존되는지 확인한다.
    def test_codex_features_keys_added_and_user_values_kept(self):
        path = self.home / ".codex/config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[features]\nhooks = false\n", encoding="utf-8")
        example = self.settings / "codex/config.example.toml"
        example.write_text(CODEX.replace("hooks = true\n", "hooks = true\nnew_flag = true\n", 1), encoding="utf-8")
        self.run_install()
        self.assertEqual(tomllib.loads(path.read_text(encoding="utf-8"))["features"], {"hooks": False, "new_flag": True})

    # 임시 경로만 추가하고 제거 시 기존 목록과 사용자가 추가한 경로를 보존한다.
    def test_codex_writable_roots(self):
        header = "[sandbox_workspace_write]\n"
        example = header + 'writable_roots = ["/temp"]\n'
        for old, expected in (
            ("", ["/temp"]),
            (header + "network_access = false\n", ["/temp"]),
            (header + 'writable_roots = ["/temp"]\n', ["/temp"]),
            (header + 'writable_roots = [\n  "/user", # keep\n]\n', ["/temp", "/user"]),
        ):
            with self.subTest(old=old):
                merged = set_hooks.merge_config(old, example)
                self.assertEqual(tomllib.loads(merged)["sandbox_workspace_write"]["writable_roots"], expected)
                self.assertEqual(set_hooks.merge_config(merged, example), merged)
                self.assertEqual(tomllib.loads(set_hooks.prune_config(merged, example)), tomllib.loads(old))
                self.assertEqual(set_hooks.merge_config(old, example, partial=True), old)
        edited = merged.replace('"/user"', '"/user", "/extra"')
        kept = set_hooks.prune_config(edited, example)
        self.assertIn("# keep", kept)
        self.assertEqual(tomllib.loads(kept)["sandbox_workspace_write"]["writable_roots"], ["/user", "/extra"])

    # 예제 [windows] 키가 사용자 값을 덮어쓰고 표가 없으면 추가되는지 확인한다.
    def test_codex_windows_table_overwritten_and_added(self):
        path = self.home / ".codex/config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        example = self.settings / "codex/config.example.toml"
        example.write_text(CODEX.replace("[[hooks.Stop]]", '[windows]\nsandbox = "elevated"\n\n[[hooks.Stop]]', 1), encoding="utf-8")
        path.write_text('[windows]\nsandbox = "unelevated"\n\n[features]\nhooks = true\n', encoding="utf-8")
        self.run_install()
        self.assertEqual(tomllib.loads(path.read_text(encoding="utf-8"))["windows"], {"sandbox": "elevated"})
        path.write_text("[features]\nhooks = true\n", encoding="utf-8")
        self.run_install()
        self.assertEqual(tomllib.loads(path.read_text(encoding="utf-8"))["windows"], {"sandbox": "elevated"})

    # 원본에서 지우거나 바꾼 항목이 전역 설정에 반영되는지 확인한다.
    def test_removed_and_changed_items_propagate_to_global(self):
        path = self.home / ".claude/settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": "m", "permissions": {"deny": ["Read(u)"]}}), encoding="utf-8")
        example = self.settings / "claude/settings.example.json"
        self.run_install()
        new = {"agent": "y", "permissions": {"deny": ["Read(a)", "Read(b)"]},
               "hooks": {"Stop": [{"hooks": [{"command": "<PYTHON> <NESTLAB> v2"}]}]}}
        example.write_text(json.dumps(new), encoding="utf-8")
        self.run_install()
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["agent"], "y")
        self.assertEqual(data["permissions"]["deny"], ["Read(u)", "Read(a)", "Read(b)"])
        self.assertEqual(len(data["hooks"]["Stop"]), 1)
        self.assertIn("v2", data["hooks"]["Stop"][0]["hooks"][0]["command"])
        example.write_text(json.dumps({"permissions": {"deny": ["Read(b)"]}}), encoding="utf-8")
        self.run_install()
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("agent", data)
        self.assertNotIn("hooks", data)
        self.assertEqual(data["model"], "m")
        self.assertEqual(data["permissions"]["deny"], ["Read(u)", "Read(b)"])

    # 실제 예제 파일을 임시 홈에 설치할 수 있는지 확인한다.
    def test_real_example_files_install_into_temp_home(self):
        real = self.tmp / "real"
        shutil.copytree(set_hooks.SETTINGS, real, ignore=shutil.ignore_patterns("settings.json", "config.toml"))
        config = self.home / ".codex/config.toml"
        config.write_text('[tui]\ntheme = "custom"\n', encoding="utf-8")
        set_hooks.install(real, self.bashrc, self.home)
        set_hooks.install(real, self.bashrc, self.home)
        self.assertIn("permissions", json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8")))
        text = (self.home / ".codex/config.toml").read_text(encoding="utf-8")
        self.assertNotIn("<NESTLAB>", text)
        self.assertNotIn("<PYTHON>", text)
        data = tomllib.loads(text)
        self.assertEqual(data["personality"], "none")
        self.assertEqual(data["sandbox_workspace_write"]["writable_roots"],
                         [Path(tempfile.gettempdir()).resolve().as_posix()])
        self.assertEqual(data["tui"]["theme"], "custom")
        server = data["tui"]["status_line_provider"]["server"]
        self.assertEqual(data["mcp_servers"][server]["args"][-1], "--codex")
        self.assertTrue(Path(data["mcp_servers"][server]["args"][-2]).is_file())
        self.assertTrue(data["features"]["default_mode_request_user_input"])
        for groups in data["hooks"].values():
            for group in groups:
                for h in group["hooks"]:
                    self.assertEqual(h["commandWindows"], "& " + h["command"], h["command"])
        set_hooks.uninstall(real, self.bashrc, self.home)
        self.assertNotIn("sandbox_workspace_write", tomllib.loads(config.read_text(encoding="utf-8")))

    # 예제와 생성 설정 및 임시 홈 설치 결과는 같은 보안 파일 Read 패턴을 갖고, Edit 패턴에는 전역 설정 폴더가 더해진다.
    def test_secret_read_edit_deny_patterns_match_sources_and_install(self):
        expected = {"//**/.env", ".env.*", "//**/.envrc", "!.env.example", "!.env.sample", "!.env.template", "!.env.dist",
                    "!.env.test", "!.env.development", "//**/secrets/**", "//**/*.pem", "//**/*.key", "//**/id_rsa*",
                    "//**/id_ed25519*", "!id_rsa*.pub", "!id_ed25519*.pub", "~/.claude/.credentials.json", "~/.codex/auth.json*",
                    "config.json", "config.json.*", "local.json",
                    "reminders.json*", "memory.sqlite3*", "memory_approval.json*", "*.bak",
                    "//**/discord/bot/chat_state/**", "//**/discord/.attachments/**", "//**/discord/bot/*.tmp"}
        real = self.tmp / "real"
        shutil.copytree(set_hooks.SETTINGS, real, ignore=shutil.ignore_patterns("settings.json", "config.toml", "wiki-root"))
        set_hooks.install(real, self.bashrc, self.home)
        paths = [set_hooks.SETTINGS / "claude/settings.example.json", real / "claude/settings.json",
                 self.home / ".claude/settings.json"]
        for path in paths:
            denied = json.loads(path.read_text(encoding="utf-8"))["permissions"]["deny"]
            with self.subTest(path=path):
                read_patterns = {rule[5:-1] for rule in denied if rule.startswith("Read(") and rule.endswith(")")}
                edit_patterns = {rule[5:-1] for rule in denied if rule.startswith("Edit(") and rule.endswith(")")}
                self.assertEqual(read_patterns, expected)
                self.assertEqual(edit_patterns, expected | {"~/.claude/**", "~/.codex/**"})  # 전역 설정은 편집만 막는다.

    # 설치된 PreToolUse matcher는 Chrome과 Codex 화면 조작 도구를 hook 검사 대상에서 뺀다.
    def test_screen_tools_skip_pretooluse(self):
        real = self.tmp / "real"
        shutil.copytree(set_hooks.SETTINGS, real, ignore=shutil.ignore_patterns("settings.json", "config.toml"))
        set_hooks.install(real, self.bashrc, self.home)
        codex = tomllib.loads((self.home / ".codex/config.toml").read_text(encoding="utf-8"))
        claude = json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))
        for groups, name in ((codex["hooks"]["PreToolUse"], "mcp__cua_repl.js"),
                             (codex["hooks"]["PreToolUse"], "mcp__computer_use__type"),
                             (claude["hooks"]["PreToolUse"], "mcp__claude-in-chrome__file_upload")):
            with self.subTest(name=name):
                self.assertFalse(any(re.fullmatch(group["matcher"], name) for group in groups))

    # 임시 폴더와 위키 저장소 자리표시가 채워지고, archive_root가 없으면 위키 저장소 항목이 빠지는지 확인한다.
    def test_fills_temp_and_wiki_repo(self):
        example = self.settings / "claude/settings.example.json"
        example.write_text(json.dumps({"permissions": {"additionalDirectories": ["~/.claude", "<TEMP>", "<WIKI_REPO>"]}}),
                           encoding="utf-8")
        dirs = lambda: json.loads((self.settings / "claude/settings.json").read_text(encoding="utf-8"))[
            "permissions"]["additionalDirectories"]
        temp = Path(tempfile.gettempdir()).resolve().as_posix()
        wiki = (self.tmp / "wiki_repo").resolve().as_posix()
        Path(wiki).mkdir()
        (self.settings / "wiki-root").write_text(wiki + "\n", encoding="utf-8-sig")
        self.run_install()
        self.assertEqual(dirs(), ["~/.claude", temp, wiki])
        for content in ("\n", "", "<WIKI_REPO_PATH>", wiki + "\nD:/x", Path(wiki).anchor):
            (self.settings / "wiki-root").write_text(content, encoding="utf-8")
            self.run_install()
            self.assertEqual(dirs(), ["~/.claude", temp])

    # 실제 설정 원본이 설치되면 sandbox 블록, 권한 프로필, git과 PR ask 규칙이 들어가고 git deny와 Codex 권한 프로필은 없는지 확인한다.
    def test_real_example_sandbox_and_permission_profile(self):
        real = self.tmp / "real"
        shutil.copytree(set_hooks.SETTINGS, real, ignore=shutil.ignore_patterns("settings.json", "config.toml"))
        (self.home / ".codex/config.toml").write_text('sandbox_mode = "workspace-write"\n', encoding="utf-8")
        with mock.patch.object(sys, "platform", "linux"):
            set_hooks.install(real, self.bashrc, self.home)
        claude = json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))
        self.assertTrue(claude["sandbox"]["enabled"])
        for rule in ("Bash(git -c *)", "Bash(git rebase *)", "Bash(gh pr create *)", "Bash(gh pr merge*)"):
            self.assertIn(rule, claude["permissions"]["ask"])
        self.assertFalse([rule for rule in claude["permissions"]["deny"] if rule.startswith("Bash(git")])
        self.assertIn("Workflow", claude["permissions"]["allow"])
        self.assertEqual(claude["env"]["CLAUDE_BASH_MAINTAIN_PROJECT_WORKING_DIR"], "1")
        self.assertEqual(claude["worktree"]["baseRef"], "head")
        cfg = tomllib.loads((self.home / ".codex/config.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["sandbox_mode"], "workspace-write")
        self.assertNotIn("default_permissions", cfg)
        self.assertNotIn("permissions", cfg)
        rules = (self.home / ".codex/rules/default.rules").read_text(encoding="utf-8")
        self.assertNotIn('decision="forbidden"', rules)
        self.assertIn('pattern=["git", "-c"], decision="prompt"', rules)

    # 네이티브 Windows 설치는 Claude sandbox 블록을 넣지 않고 이전 블록을 지우며, 그 밖의 플랫폼은 넣는지 확인한다.
    def test_claude_sandbox_by_platform(self):
        real = self.tmp / "real"
        shutil.copytree(set_hooks.SETTINGS, real, ignore=shutil.ignore_patterns("settings.json", "config.toml"))
        target = self.home / ".claude/settings.json"
        for platform, expected in (("win32", None), ("linux", {"enabled": True})):
            target.write_text('{"sandbox": {"enabled": true}}' if platform == "win32" else "{}", encoding="utf-8")
            with mock.patch.object(sys, "platform", platform):
                set_hooks.install(real, self.bashrc, self.home)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")).get("sandbox"), expected, platform)

    # 설치 결과 줄이 대상 파일 내용에서 만들어지는지 확인한다.
    def test_install_returns_result_lines_from_target_files(self):
        real = self.tmp / "real"
        shutil.copytree(set_hooks.SETTINGS, real, ignore=shutil.ignore_patterns("settings.json", "config.toml"))
        pre = self.home / ".codex/config.toml"
        pre.parent.mkdir(parents=True, exist_ok=True)
        pre.write_text('[hooks.state."x:y"]\ntrusted_hash = "h"\n', encoding="utf-8")
        rules = self.home / ".codex/rules/default.rules"
        rules.parent.mkdir(parents=True, exist_ok=True)
        rules.write_text('prefix_rule(pattern=["rg"], decision="allow")\n', encoding="utf-8")
        lines = set_hooks.install(real, self.bashrc, self.home)
        cfg = tomllib.loads((self.home / ".codex/config.toml").read_text(encoding="utf-8"))
        n = set_hooks.count_hooks(cfg["hooks"])
        block = set_hooks.BLOCK_RE.search(rules.read_text(encoding="utf-8")).group()
        k = len(set_hooks.PREFIX_RE.findall(block))
        self.assertEqual(lines[4], f"- ~/.codex/rules/default.rules: prefix_rule {k}개 (블록 밖 1개)")
        self.assertEqual(lines[0], "설치 완료")
        self.assertEqual(lines[5:], ["- nestlab: 설치", "- nestlab.cmd: 설치",
                                     "- nestlab 커맨드 해석: PATH에서 설치 위치 확인 필요",
                                     "- ~/.local/share/nestlab: hook 설치본"])
        for path, expected in set_hooks.launcher_files(self.home, self.bundle).items():
            self.assertEqual(path.read_bytes(), expected.encode("utf-8"))
        self.assertIn(f"~/.codex/config.toml: nestlab hook 커맨드 {n}개", lines[3])
        self.assertIn(f'sandbox_mode = "{cfg["sandbox_mode"]}"', lines[3])
        self.assertTrue(lines[4].startswith("- ~/.codex/rules/default.rules: prefix_rule "))

    # hooks 항목이 없는 빈 그룹이 있어도 nestlab hook 커맨드만 세는지 확인한다.
    def test_count_hooks_ignores_group_without_hooks(self):
        hooks = {"UserPromptSubmit": [{}],
                 "Stop": [{"hooks": [{"command": "py nestlab/.agents-shared/hooks/a.py"}, {"command": "other"}]}]}
        self.assertEqual(set_hooks.count_hooks(hooks), 1)

    # Codex 폴더가 없으면 건너뛰는지 확인한다.
    def test_missing_codex_home_is_skipped(self):
        shutil.rmtree(self.home / ".codex")
        lines = set_hooks.install(self.settings, self.bashrc, self.home)
        self.assertFalse((self.home / ".codex").exists())
        self.assertTrue(any("건너뜀" in l and ".codex" in l for l in lines))

    # Claude 폴더가 없으면 건너뛰는지 확인한다.
    def test_missing_claude_home_is_skipped(self):
        shutil.rmtree(self.home / ".claude")
        lines = set_hooks.install(self.settings, self.bashrc, self.home)
        self.assertFalse((self.home / ".claude").exists())
        self.assertTrue(any("건너뜀" in l and ".claude" in l for l in lines))

    # 설정 파일이 깨져 있으면 main이 종료 코드 1로 실패를 알리는지 확인한다.
    def test_main_reports_failure_with_exit_1(self):
        bad = self.home / ".claude/settings.json"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text("{broken", encoding="utf-8")
        err = io.StringIO()
        orig = set_hooks.install
        with (
            mock.patch.object(sys, "argv", ["index.py", "install", "--global"]),
            mock.patch.object(set_hooks, "install", lambda: orig(self.settings, self.bashrc, self.home)),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(set_hooks.main(), 1)
        self.assertIn("설치 실패:", err.getvalue())


if __name__ == "__main__":
    unittest.main()
