"""셸 커맨드와 인라인 코드에서 전역 설치 및 설치본 변경 여부를 판별한다."""
from __future__ import annotations

import ast
import re
from pathlib import Path

from sub_protected_path import HOME, PROFILE_VARIABLE, contains_installed, installed
from sub_path import CHANGE_ALL, changed_tokens, norm
from sub_python import python_install
from sub_search import Command, base_name, parse, program, resolved, variables
from sub_write import HEREDOC, HERE_STRING, QUOTED

# 셸 커맨드와 인라인 코드 검사 패턴
COPY = {"cp", "copy", "copy-item", "cpi", "install", "rsync", "xcopy"}
CONTENT = {"set-content", "add-content", "set-item", "sc", "ac", "out-file", "new-item", "ni"}
WRITE = CHANGE_ALL | {"move-item", "move", "rename-item", "ren", "set-item", "tee-object", "sc", "ac",
                      "del", "erase", "ri", "unlink", "ln", "chmod", "robocopy"}
REMOVE = {"rm", "rmdir", "rd", "del", "erase", "ri", "remove-item"}
MOVE = {"mv", "move", "move-item", "ren", "rename-item"}
# 복사하거나 이동할 위치를 지정하는 옵션
DESTINATION = re.compile(r"-(?:t|-target-directory|dest\w*|newname)", re.I)
# PowerShell에서 프로그램을 실행하는 커맨드와 실행할 프로그램 및 인자 밖의 매개변수
START = {"start-process", "saps", "start"}
START_OPTION = re.compile(r"\s-(?:verb|windowstyle|workingdirectory)\s+\S+|\s-[a-z]{3,}(?=\s)", re.I)
INTERPRETER = re.compile(r"python(?:\d+(?:\.\d+)?)?|py|node|ruby|perl")
# 인라인 코드 옵션. `-Bc`처럼 결합한 Python 옵션을 포함한다.
CODE_OPTION = re.compile(r"-(?:[bBdEiIOPqsSuvx]*c|e)")
JOIN_HOME = re.compile(r"""\(?\bJoin-Path\s+(\$(?:env:)?(?:HOME|USERPROFILE))\s+["']?([^'"\s;)]+)["']?\)?""", re.I)
INSTALL_CALL = re.compile(r"\b(?:install|uninstall|install_bundle|install_task_docs)\s*\(")
INSTALLER = re.compile(r"""(?:^|[/\\\s])(?:set_hooks\.py|tools\.set_hooks|set_hooks)[,\s]+(?:uninstall|install)\b""", re.I)
INLINE_WRITE = re.compile(r"\b(?:copy(?:2|file|tree)?|move|replace|rename|unlink|rmtree|write_\w+|writeFileSync|"
                          r"""copyFileSync|WriteAll\w+|AppendAll\w+|Delete)\s*\(|\bopen\([^)]*['"][rwaxbt]*[wax+]""", re.I)


# 인라인 코드에서 설치 함수와 전역 경로를 사용하는 쓰기 호출을 찾는다.
def inline_install(code: str, cwd: Path, python: bool = False) -> bool:
    if python:
        try:
            tree = ast.parse(code.strip())
        except SyntaxError:
            pass
        else:
            return python_install(tree, cwd, installed, contains_installed, shell_install)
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
    return bool(PROFILE_VARIABLE.search(text)) or any(installed(m[0][1:-1], cwd) for m in QUOTED.finditer(text))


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
        words = [part for w in call.words[program(call.words):]
                 for part in (w.text.split("=", 1) if w.text.startswith("--target-directory=") else [w.text])]
        if not words:
            continue
        name = base_name(words[0])
        args = [a for a in words[1:] if not a.startswith("-")]

        # 프로젝트 설치와 조회는 허용하고 사용자 전역 설치 변경을 차단한다.
        if name in {"nestlab", "nestlab.cmd", "index.py", "uv", "poetry", "pipenv"} | START or INTERPRETER.fullmatch(name):
            tokens = [next(resolved(w, values)).rstrip(",") for w in words]
            if name in START:
                tokens = START_OPTION.sub("", " ".join(tokens).replace(",", " ")).split()
            for index, word in enumerate(tokens[:-1]):
                entry = word.replace("\\", "/").lower()
                if entry in ("index.py", "./index.py"):
                    entry = f"{cwd.name.lower()}/index.py"
                cli = base_name(entry) in ("nestlab", "nestlab.cmd") or entry.endswith(("nestlab/index.py", "nestlab.index"))
                # 에이전트와 터미널 설정은 항상 사용자 전역에 설치한다.
                if (entry.endswith(("agent_manager/index.py", "agent_manager.index", "terminal_manager/index.py", "terminal_manager.index"))
                        or cli and tokens[index + 1] in ("agent", "terminal")):
                    if set(tokens[index + 1:]).intersection({"install", "uninstall"}) and not set(tokens).intersection({"-h", "--help"}):
                        return True
                    continue
                if entry.endswith(("hook_manager/index.py", "hook_manager.index", "skill_manager/index.py", "skill_manager.index")):
                    options = tokens[index + 1:]
                elif cli and tokens[index + 1] in ("hook", "skill"):
                    options = tokens[index + 2:]
                else:
                    continue
                global_scope = any(o == "--global" or re.fullmatch(r"-a*g[agA]*", o) for o in options)
                if global_scope and not set(options).intersection({"--help", "-h", "--list", "-l", "check"}):
                    return True

        # 셸 래퍼, 직접 실행, Python 모듈 호출과 표준 입력으로 전달한 설치 코드를 검사한다.
        if name in ("cd", "pushd", "set-location", "sl", "push-location") and args:
            cwd = Path(norm(next(resolved(args[0], values)), cwd))
        if INTERPRETER.fullmatch(name) or name in {"set_hooks.py", "uv", "poetry", "pipenv"} | START:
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
        moved = next((b for a, b in zip(words, words[1:]) if DESTINATION.fullmatch(a)), None)
        if name in CONTENT:
            dest = next((b for a, b in zip(words, words[1:]) if a.lower() in ("-path", "-literalpath", "-filepath")), None)
            positional = [b for a, b in zip(words, words[1:]) if not b.startswith("-")
                          and a.lower() not in ("-value", "-inputobject", "-encoding", "-filter", "-stream", "-itemtype", "-type", "-name")]
            paths.update([dest] if dest else positional[:1])
        elif name in COPY:
            paths.update([moved] if moved else args[-1:])
        elif name in WRITE or (name == "sed" and any(a.startswith("-i") for a in words)):
            paths.update(args)
        if any(installed(path, cwd) for token in paths for path in resolved(token, values)):
            return True
        sources = [arg for arg in args if arg != moved] if moved else args[:-1]
        removed = args if name in REMOVE else sources if name in MOVE else []
        if any(contains_installed(path, cwd) for token in removed for path in resolved(token, values)):
            return True
    return False
