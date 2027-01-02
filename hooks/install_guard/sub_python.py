"""인라인 Python 코드의 설치 호출과 변경 경로를 실행 없이 검사한다."""
from __future__ import annotations

import ast
import os
import re
import shlex
from pathlib import Path

from sub_paths import BUNDLE

# 설치 함수, 하위 프로세스와 파일 변경 함수
INSTALL = {"install", "uninstall", "install_bundle", "install_task_docs", "remove_task_docs", "main", "project_hooks"}
INSTALLER = re.compile(r"(?<!\w)(?:set_hooks|hook_manager[./\\]index)(?:\.py)?$")
RUN = {"run_path", "run_module"}
PROCESS = {"run", "Popen", "call", "check_call", "check_output", "system", "popen"}
COPY = {"copy", "copy2", "copyfile", "copytree"}
MOVE = {"move", "rename", "replace"}
WRITE = {"touch", "remove", "unlink", "rmtree", "rmdir", "mkdir", "makedirs", "chmod", "write_text", "write_bytes"}
CHECKED = INSTALL | RUN | PROCESS | COPY | MOVE | WRITE | {"open"}


# 변수와 경로 조합을 대입 순서대로 해석하고 실제 변경 인자만 검사한다.
def python_install(tree: ast.Module, cwd: Path, installed, contains_installed, shell_install) -> bool:
    values = {}
    aliases = {}

    # import와 대입으로 지정한 별칭을 원래 함수 또는 모듈 이름으로 바꾼다.
    def qualified(node: ast.AST) -> str:
        if isinstance(node, ast.Attribute):
            return f"{qualified(node.value)}.{node.attr}"
        if isinstance(node, ast.Call) and node.args and qualified(node.func).split(".")[-1] in ("import_module", "__import__"):
            return text(node.args[0]) or ""
        name = ast.unparse(node)
        return aliases.get(name, name)

    # 경로처럼 문자열이어야 하는 값을 구한다. 목록과 알 수 없는 값은 None이다.
    def text(node: ast.AST) -> str | None:
        found = value(node)
        return found if isinstance(found, str) else None

    # 경로 문자열과 프로세스 인자 목록을 구한다. 알 수 없는 값은 None이다.
    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            owner, _, name = aliases.get(node.id, "").rpartition(".")
            if name == "BUNDLE" and INSTALLER.search(owner):
                return str(BUNDLE)
            return values.get(node.id)
        if isinstance(node, ast.JoinedStr):
            parts = [value(part.value if isinstance(part, ast.FormattedValue) else part) for part in node.values]
            return "".join(parts) if all(isinstance(part, str) for part in parts) else None
        if isinstance(node, (ast.List, ast.Tuple)):
            return [text(item) for item in node.elts]
        if isinstance(node, ast.Attribute):
            if node.attr == "BUNDLE":
                return str(BUNDLE)
            if node.attr == "executable":
                return "python"
            if node.attr == "name":
                return value(node.value)
        if (isinstance(node, ast.Subscript) and qualified(node.value).endswith("environ")
                and value(node.slice) in ("HOME", "USERPROFILE")):
            return str(Path.home())
        if isinstance(node, ast.BinOp):
            left, right = value(node.left), value(node.right)
            if isinstance(node.op, ast.Div) and isinstance(left, str) and left:
                return os.path.join(left, right if isinstance(right, str) else "")
            if isinstance(node.op, ast.Add) and left and type(left) is type(right):
                return left + right
        if isinstance(node, ast.Call):
            name = qualified(node.func).split(".")[-1]
            args = [text(a) for a in node.args]
            if name == "home" or (name in ("getenv", "get") and args and args[0] in ("HOME", "USERPROFILE")):
                return str(Path.home())
            if name in ("mkdtemp", "TemporaryDirectory", "gettempdir"):
                import tempfile
                return tempfile.gettempdir()
            # 폴더 순회 결과는 순회한 폴더로 판정한다.
            if name in ("glob", "rglob", "iterdir") and isinstance(node.func, ast.Attribute):
                return text(node.func.value) or (args[0] if args else None)
            if name in ("sorted", "list") and args:
                return value(node.args[0])
            if name in ("Path", "join", "str", "expanduser", "fspath") and args and all(args):
                return os.path.join(*args)
            if name in ("resolve", "expanduser", "joinpath") and isinstance(node.func, ast.Attribute):
                base = text(node.func.value)
                if base and all(args):
                    return os.path.join(base, *args)
        return None

    # 파일 복사의 원본, 쓰기 본문과 읽기 전용 open은 변경 대상에서 제외한다.
    def blocked(call: ast.Call) -> bool:
        func = call.func
        owner, _, name = qualified(func).rpartition(".")
        if name not in CHECKED:
            return False
        args = [text(arg) for arg in call.args]
        keys = {kw.arg: text(kw.value) for kw in call.keywords}
        base = text(func.value) if isinstance(func, ast.Attribute) else None
        first, second, third = (args + [None] * 3)[:3]

        if name in INSTALL and INSTALLER.search(owner):
            if name == "main":
                argv = value(call.args[0]) if call.args else None
                if isinstance(argv, list) and all(isinstance(arg, str) for arg in argv):
                    return shell_install(shlex.join(["python", "-m", owner, *argv]), cwd, False)
            if name == "project_hooks":
                root = keys.get("root", first)
                return not root or installed(str(Path(root) / BUNDLE), cwd)
            full = name in ("install", "uninstall")
            home = keys.get("home", third if full else first)
            bashrc = keys.get("bashrc", second)
            return (not home or installed(str(Path(home) / BUNDLE), cwd)
                    or full and (not bashrc or installed(bashrc, cwd)))
        if name in RUN:
            return keys.get("run_name", third) == "__main__" and bool(INSTALLER.search(first or ""))
        if name in PROCESS:
            command = next((value(kw.value) for kw in call.keywords if kw.arg == "args"), value(call.args[0]) if call.args else None)
            if isinstance(command, list):
                command = shlex.join([part or "" for part in command])
            return bool(command and shell_install(command, cwd, False))

        if name in COPY:
            paths = [keys.get("dst", second)]
        elif name == "replace" and base and len(args) >= 2:
            # str.replace(old, new)는 Path.replace(target)과 달리 파일을 바꾸지 않는다.
            return False
        elif name in MOVE:
            paths = [base, keys.get("src", first), keys.get("dst", second), keys.get("target")]
        elif name in ("write_text", "write_bytes"):
            paths = [base]
        elif name in WRITE:
            paths = [base or keys.get("path", first)]
        elif name == "open" and any(c in (keys.get("mode", first if base else second) or "") for c in "wax+"):
            paths = [base or keys.get("file", first)]
        else:
            return False
        # 이동하거나 삭제하는 폴더 안의 설치 경로도 검사한다.
        source = base or (keys.get("src", first) if owner in ("os", "shutil") else None)
        removed = paths if name == "rmtree" else [source] if name in MOVE else []
        return (any(path is not None and installed(path, cwd) for path in paths)
                or any(path and contains_installed(path, cwd) for path in removed))

    # 대입한 값과 별칭을 이후 문장에서 참조하도록 저장한다.
    def bind(target: ast.AST | None, source: ast.AST | None, loop: bool = False) -> None:
        if not isinstance(target, ast.Name) or source is None:
            return
        found = value(source)
        # 목록을 순회하는 변수는 설치 경로인 항목을 우선하고, 없으면 첫 항목으로 판정한다.
        if loop and isinstance(found, list):
            items = [item for item in found if item]
            found = next((item for item in items if installed(item, cwd)), items[0] if items else None)
        values[target.id] = found
        name = qualified(source)
        if isinstance(source, (ast.Name, ast.Attribute)) or name != ast.unparse(source):
            aliases[target.id] = name
        else:
            aliases.pop(target.id, None)

    # 중첩 블록에서도 호출을 먼저 검사하고, 이후 문장에서 대입한 값을 참조한다. 반복 변수는 본문보다 먼저 저장한다.
    def visit(node: ast.AST) -> bool:
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            prefix = (node.module or "") + "." if isinstance(node, ast.ImportFrom) else ""
            aliases.update({item.asname or item.name: prefix + item.name for item in node.names})
            if INSTALLER.search(prefix.rstrip(".")) and node.names[0].name == "*":
                aliases.update({name: prefix + name for name in INSTALL | {"BUNDLE"}})
        if isinstance(node, (ast.For, ast.AsyncFor)):
            bind(node.target, node.iter, loop=True)
        for part in getattr(node, "generators", []):
            bind(part.target, part.iter, loop=True)
        if isinstance(node, ast.Call) and blocked(node):
            return True
        if any(visit(child) for child in ast.iter_child_nodes(node)):
            return True
        if isinstance(node, ast.withitem):
            bind(node.optional_vars, node.context_expr)
        if isinstance(node, (ast.AnnAssign, ast.NamedExpr)):
            bind(node.target, node.value)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                bind(target, node.value)
        return False

    return visit(tree)
