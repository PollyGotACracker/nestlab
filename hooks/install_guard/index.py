#!/usr/bin/env python3
"""PreToolUse: nestlab에서 공용 훅의 전역 설치와 설치본 직접 변경을 차단한다."""
from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / ".agents-shared" / "hooks"
sys.path[:0] = [str(HOOKS / "common"), str(HOOKS), str(Path(__file__).resolve().parent)]

from sub_docs import project_root
from sub_path import CHANGE_ALL, changed_tokens, expand_home, norm
from sub_paths import BUNDLE, CLAUDE_HOME_NAME, CODEX_HOME_NAME
from sub_python import python_install
from sub_search import Command, base_name, parse, program, resolved, variables
from sub_task_launchers import launcher_files, legacy_launchers
from sub_worktree import origin
from sub_write import HEREDOC, HERE_STRING, QUOTED, SHELLS, bash_command, targets

# 설치 도구가 관리하는 사용자 경로
HOME = Path.home()
FILES = {HOME / ".bashrc", HOME / CLAUDE_HOME_NAME / "settings.json", HOME / CODEX_HOME_NAME / "config.toml",
         HOME / CODEX_HOME_NAME / "rules/default.rules", *launcher_files(HOME), *legacy_launchers(HOME)}
COPY = {"cp", "copy", "copy-item", "cpi", "install", "rsync", "xcopy"}
CONTENT = {"set-content", "add-content", "set-item", "sc", "ac", "out-file", "new-item", "ni"}
WRITE = CHANGE_ALL | {"move-item", "move", "rename-item", "ren", "set-item", "tee-object", "sc", "ac",
                      "del", "erase", "ri", "unlink", "ln", "chmod", "robocopy"}
INTERPRETER = re.compile(r"python(?:\d+(?:\.\d+)?)?|py|node|ruby|perl")
# 인라인 코드 옵션. `-Bc`처럼 결합한 Python 옵션을 포함한다.
CODE_OPTION = re.compile(r"-(?:[bBdEiIOPqsSuvx]*c|e)")
JOIN_HOME = re.compile(r"""\(?\bJoin-Path\s+(\$(?:env:)?(?:HOME|USERPROFILE))\s+["']?([^'"\s;)]+)["']?\)?""", re.I)
INSTALL_CALL = re.compile(r"\b(?:install|uninstall|install_bundle|install_task_docs)\s*\(")
INSTALLER = re.compile(r"""(?:^|[/\\\s])(?:set_hooks\.py|tools\.set_hooks|set_hooks)[,\s]+(?:uninstall|install)\b""", re.I)
INLINE_WRITE = re.compile(r"\b(?:copy(?:2|file|tree)?|move|replace|rename|unlink|rmtree|write_\w+|writeFileSync|"
                          r"""copyFileSync|WriteAll\w+|AppendAll\w+|Delete)\s*\(|\bopen\([^)]*['"][rwaxbt]*[wax+]""", re.I)
DENY = "nestlab의 전역 훅 설치와 설치본 변경은 사용자 터미널에서 직접 실행하십시오."


# 홈 변수, 상대 경로와 링크를 실제 설치 경로와 대조한다.
def installed(token: str, cwd: Path) -> bool:
    path = Path(norm(expand_home(token), cwd))
    return any(p.is_relative_to(HOME / BUNDLE) or p in FILES for p in (path, path.resolve()))


# 인라인 코드에서 설치 함수와 전역 경로를 사용하는 쓰기 호출을 찾는다.
def inline_install(code: str, cwd: Path, python: bool = False) -> bool:
    if python:
        try:
            tree = ast.parse(code.strip())
        except SyntaxError:
            pass
        else:
            return python_install(tree, cwd, installed, shell_install)
    plain = QUOTED.sub("", code)
    if ("set_hooks" in plain or "hook_manager" in plain) and INSTALL_CALL.search(plain):
        return True
    if not INLINE_WRITE.search(code):
        return False
    # 복사 원본은 쓰기 대상에서 제외한다. Path.home() 뒤의 경로 조각은 홈 기준으로 결합한다.
    text = re.sub(r"""\b(copy(?:2|file|tree)?)\s*\([^,\n]+,""", r"\1(", code, flags=re.I)
    if "set_hooks.BUNDLE" in text or "hook_manager.index.BUNDLE" in text:
        return True
    text = re.sub(r"""['"]\s*/\s*['"]""", "/", text.replace("\\", "/"))
    text = re.sub(r"""(?:Path\.home|os\.homedir)\(\)\s*/\s*(['"])""", r"\1~/", text)
    return any(installed(m[0][1:-1], cwd) for m in QUOTED.finditer(text))


# 실행할 커맨드와 쓰기 대상만 검사한다. 임의의 외부 스크립트 내부는 해석하지 않는다.
def shell_install(command: str, cwd: Path, powershell: bool) -> bool:
    if powershell:
        command = JOIN_HOME.sub(r'"\1/\2"', command)
    calls = [c for c in parse(command, powershell) if isinstance(c, Command)]
    values = {**variables(calls), "HOME": [str(HOME)], "USERPROFILE": [str(HOME)]}
    for key, value in re.findall(r"""\$(\w+)\s*=\s*["']([^"'\n]+)["']""", command):
        if values.get(key) == [None]:
            values[key] = [value]
    for call in calls:
        words = [w.text for w in call.words[program(call.words):]]
        if not words:
            continue
        name = base_name(words[0])
        args = [a for a in words[1:] if not a.startswith("-")]

        # 프로젝트 설치와 조회는 허용하고 사용자 전역 훅 변경만 차단한다.
        if name in ("nestlab", "nestlab.cmd", "index.py", "uv", "poetry", "pipenv", "start-process") or INTERPRETER.fullmatch(name):
            tokens = [next(resolved(w, values)).rstrip(",") for w in words]
            for index, word in enumerate(tokens[:-1]):
                entry = word.replace("\\", "/").lower()
                if entry in ("index.py", "./index.py"):
                    entry = f"{cwd.name.lower()}/index.py"
                if entry.endswith(("hook_manager/index.py", "hook_manager.index")):
                    options = tokens[index + 1:]
                elif tokens[index + 1] == "hook" and (base_name(entry) in ("nestlab", "nestlab.cmd")
                                                      or entry.endswith(("nestlab/index.py", "nestlab.index"))):
                    options = tokens[index + 2:]
                else:
                    continue
                global_scope = any(o == "--global" or re.fullmatch(r"-a*g[agA]*", o) for o in options)
                if global_scope and not set(options).intersection({"--help", "-h", "--list", "-l", "check"}):
                    return True

        # 셸 래퍼, 직접 실행, Python 모듈 호출과 표준 입력으로 전달한 설치 코드를 검사한다.
        if name in ("cd", "pushd", "set-location", "sl", "push-location") and args:
            cwd = Path(norm(next(resolved(args[0], values)), cwd))
        if INTERPRETER.fullmatch(name) or name in ("set_hooks.py", "uv", "poetry", "pipenv", "start-process"):
            code = next((b for a, b in zip(words, words[1:]) if CODE_OPTION.fullmatch(a)), "")
            if not code and INSTALLER.search(" ".join(next(resolved(w, values)) for w in words)):
                return True
            if not code and (body := HERE_STRING.search(command) or HEREDOC.search(command)):
                code = body[0].partition("\n")[2].rpartition("\n")[0]
            if code and inline_install(code, cwd, name.startswith("py")):
                return True
        elif "::" in call.raw and inline_install(call.raw, cwd):
            return True

        # 복사 원본 조회는 허용한다. 이동과 삭제는 원본도 변경한다.
        paths = changed_tokens(call.raw, redirects_only=name in CONTENT)
        if name in CONTENT:
            dest = next((b for a, b in zip(words, words[1:]) if a.lower() in ("-path", "-literalpath", "-filepath")), None)
            positional = [b for a, b in zip(words, words[1:]) if not b.startswith("-")
                          and a.lower() not in ("-value", "-inputobject", "-encoding", "-filter", "-stream", "-itemtype", "-type", "-name")]
            paths.update([dest] if dest else positional[:1])
        elif name in COPY:
            dest = next((b for a, b in zip(words, words[1:]) if a.lower() in ("-destination", "-t", "--target-directory")), None)
            paths.update([dest] if dest else args[-1:])
        elif name in WRITE or (name == "sed" and any(a.startswith("-i") for a in words)):
            paths.update(args)
        if any(installed(path, cwd) for token in paths for path in resolved(token, values)):
            return True
    return False


# 현재 저장소 폴더 안과 같은 Git 원본을 사용하는 worktree에서만 전역 설치 여부를 판정한다.
def blocked(data: dict) -> bool:
    cwd = Path(data.get("cwd") or ".").resolve()
    # git 실행에 실패해도 저장소 폴더 안의 호출은 검사한다.
    if not cwd.is_relative_to(ROOT):
        project = project_root(cwd)
        if not ((project / ".git").is_file() and origin(project) == ROOT):
            return False
    if data.get("tool_name") in SHELLS:
        base = cwd / ((data.get("tool_input") or {}).get("workdir") or ".")
        return shell_install(bash_command(data), base, os.name == "nt" or data["tool_name"] == "PowerShell")
    return any(installed(str(path.relative_to(cwd) if path.is_relative_to(cwd) else path), cwd)
               for path in targets(data) or [])


# 도구 호출을 거부할 때만 PreToolUse 결과를 출력한다.
def main() -> None:
    try:
        if not blocked(json.load(sys.stdin)):
            return
        reason = DENY
    except Exception:
        reason = "전역 설치 여부를 검사하지 못했습니다. 훅 입력과 설치 경로를 확인하십시오."
    json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                     "permissionDecisionReason": reason}}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
