#!/usr/bin/env python3
"""프로젝트 훅 또는 기존 전역 설정과 훅을 설치하거나 제거한다."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

# 저장소 모듈 import 오류 메시지도 UTF-8로 나오도록 먼저 설정한다.
for stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from sub_repo_paths import paths
from sub_install_path import install_path, manager_args

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = paths.SETTINGS_DIR
BASHRC = Path.home() / ".bashrc"
# 예제 파일에서 만들 실제 설정 파일이다.
FILLED = [(f"{path.parent.name}/{path.stem}.example{path.suffix}", f"{path.parent.name}/{path.name}")
          for path in paths.GENERATED_SETTINGS]
# 홈 폴더 기준 hook 설치 폴더와 그 폴더에 복사하는 저장소 항목이다.
BUNDLE = paths.BUNDLE
BUNDLE_ITEMS = (paths.HOOK_REL, "tools", paths.TOOL_REL, f"{paths.SHARED_NAME}/templates",
                f"{paths.SHARED_NAME}/settings/claude/settings.example.json", f"{paths.SHARED_NAME}/settings/codex/rules")
BEGIN, END = "# >>> nestlab >>>", "# <<< nestlab <<<"
PREFIX_RE = re.compile(r"^prefix_rule[(]", re.M)
BLOCK_RE = re.compile(re.escape(BEGIN) + ".*?" + re.escape(END), re.S)
sys.path.insert(0, str(ROOT / paths.HOOK_REL / "common"))
from sub_task_launchers import LAUNCHERS, MARKER, launcher_files, legacy_launchers, trusted_launcher


# 설치할 진입점을 각각 독립된 프로세스에서 불러온다. 불러오지 못하면 교체 전에 중단한다.
def check_bundle(code: Path) -> None:
    load = "import runpy, sys; sys.path.insert(0, sys.argv[2]); runpy.run_path(sys.argv[1], run_name='check')"
    hooks = ROOT / paths.HOOK_REL
    entries = set(hooks.glob("*/index.py"))
    entries.update(hooks / name / "index.py" for name in available_hooks() if name != "document_validator")
    entries.add(ROOT / "tools/document_validator/index.py")
    entries.add(ROOT / paths.NESTLAB_CLI.relative_to(paths.CODE_ROOT))
    entries.update(ROOT / path.relative_to(paths.CODE_ROOT) for path in LAUNCHERS.values())
    entries.add(ROOT / paths.MANAGE_WORKTREE.relative_to(paths.ROOT))
    for source in sorted(entries):
        path = code / source.relative_to(ROOT)
        done = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", load, str(path), str(path.parent)],
                              cwd=code, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode:
            raise ValueError(f"공용 훅을 불러오지 못해 기존 설치본을 유지합니다: {path.relative_to(code)}\n{done.stderr[-2000:]}")


# 설치 폴더 자리에 이 도구가 설치하지 않은 폴더나 링크가 있으면 True이다.
def foreign_bundle(bundle: Path) -> bool:
    linked = bundle.resolve() != bundle.parent.resolve() / bundle.name
    return linked or (bundle.exists() and not (bundle / paths.REPO_FILE.name).is_file())


# 저장소의 hook 코드를 홈의 설치 폴더에 복사하고 그 경로를 반환한다. 새 복사본이 검사를 통과한 뒤에만 기존 설치본과 교체한다.
def install_bundle(home: Path, selected: dict | None = None) -> Path:
    bundle = home / BUNDLE
    if foreign_bundle(bundle):
        raise ValueError(f"{bundle}에 다른 폴더나 링크가 있어 설치를 중단합니다.")
    bundle.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=bundle.parent) as temp:
        stage = Path(temp) / "new"
        prepare_bundle(stage)
        if selected:
            write(stage / "selected.json", json.dumps(selected, ensure_ascii=False))
        old = Path(temp) / "old"
        if bundle.exists():
            bundle.replace(old)
        try:
            stage.replace(bundle)
        except OSError:
            if old.exists():
                old.replace(bundle)
            raise
    return bundle.resolve()


# 공용 훅 사이의 import를 유지하도록 공용 코드 전체를 복사하고 실행을 검사한다.
def prepare_bundle(stage: Path) -> None:
    for item in BUNDLE_ITEMS:
        source, target = ROOT / item, stage / item
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        else:
            shutil.copy2(source, target)
    write(stage / paths.REPO_FILE.name, ROOT.as_posix() + "\n")
    print("공용 훅 설치본을 검사합니다.", file=sys.stderr, flush=True)
    check_bundle(stage)


# 관리 표시가 없는 기존 파일이나 링크이면 True이다.
def foreign(path: Path) -> bool:
    return path.is_symlink() or (path.exists() and (
        not path.is_file() or MARKER not in path.read_text(encoding="utf-8", errors="replace")))


# 관리 표시가 있는 실행 파일만 갱신하고 알 수 없는 기존 파일은 보존한다. code는 실행할 스크립트가 있는 코드 루트이다.
def install_task_docs(home: Path, code: Path = ROOT) -> list[str]:
    lines = []
    for path, body in launcher_files(home, code).items():
        if foreign(path):
            lines.append(f"- {path.name}: 기존 파일 충돌, 보존")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode("utf-8"))
        if sys.platform != "win32":
            path.chmod(path.stat().st_mode | 0o111)
        lines.append(f"- {path.name}: 설치")
    lines.extend(remove_task_docs(home, legacy_only=True))
    usable = trusted_launcher("nestlab", home, code)
    lines.append("- nestlab 커맨드 해석: " + ("설치 위치 확인" if usable else "PATH에서 설치 위치 확인 필요"))
    return lines


# 재설치 시에는 이전 커맨드만, 제거 시에는 관리 표시가 있는 모든 실행 파일을 제거한다.
def remove_task_docs(home: Path, *, legacy_only: bool = False) -> list[str]:
    lines = []
    targets = legacy_launchers(home)
    if not legacy_only:
        targets += tuple(launcher_files(home))
    for path in targets:
        if foreign(path):
            lines.append(f"- {path.name}: 기존 파일 충돌, 보존")
        elif path.exists():
            path.unlink()
            lines.append(f"- {path.name}: 제거")
    return lines


# 위키 설정 파일의 저장소 루트 경로를 반환한다. 파일이 없거나 값이 비었으면 None이다.
def archive_root(settings: Path) -> str | None:
    path = settings / "wiki-root"
    try:
        value = path.read_text(encoding="utf-8-sig").strip() if path.exists() else ""
    except (OSError, UnicodeError):
        return None
    root = Path(value)
    # hook의 판정과 같이 존재하는 절대 경로 폴더만 인정하고 드라이브 루트는 제외한다.
    usable = "\n" not in value and root.is_absolute() and root.is_dir() and root.resolve() != Path(root.resolve().anchor)
    return root.as_posix() if usable else None


# 예제 텍스트의 자리표시를 실제 경로로 바꾼다. code는 hook을 실행할 코드 루트이다. archive_root가 없으면 `<WIKI_REPO>` 항목을 뺀다.
def fill(text: str, settings: Path = SETTINGS, code: Path = ROOT) -> str:
    # JSON 문자열 안에 들어가도록 경로를 이스케이프한다.
    esc = lambda value: json.dumps(value, ensure_ascii=False)[1:-1]
    wiki_repo = archive_root(settings)
    if wiki_repo:
        text = text.replace("<WIKI_REPO>", esc(wiki_repo))
    else:
        text = re.sub(r',\s*"<WIKI_REPO>"', "", text)
    temp = Path(tempfile.gettempdir()).resolve().as_posix()
    return text.replace("<NESTLAB>", code.as_posix()).replace("<PYTHON>", Path(sys.executable).as_posix()).replace(
        "<TEMP>", esc(temp))


# 텍스트의 nestlab 블록을 교체하고, 없으면 끝에 추가한다. 블록은 마커를 포함해야 한다.
def put_block(text: str, block: str) -> str:
    if BLOCK_RE.search(text):
        return BLOCK_RE.sub(lambda _: block, text, count=1)
    return text + ("\n" if text and not text.endswith("\n") else "") + ("\n" if text else "") + block + "\n"


# 텍스트에서 nestlab 블록과 put_block이 블록 앞에 추가한 빈 줄을 지운다.
def drop_block(text: str) -> str:
    return re.sub(r"(?:(?<=\n)\n)?" + BLOCK_RE.pattern + r"\n?", "", text, flags=re.S)


# 본문을 마커로 감싼다.
def wrap(body: str) -> str:
    return f"{BEGIN}\n{body.strip(chr(10))}\n{END}"


# src의 dict는 재귀 병합, list는 없는 항목만 추가, 그 밖의 값은 덮어쓴다.
def merge_json(dst: dict, src: dict) -> None:
    for key, value in src.items():
        if isinstance(value, dict) and isinstance(dst.get(key), dict):
            merge_json(dst[key], value)
        elif isinstance(value, list) and isinstance(dst.get(key), list):
            dst[key] += [v for v in value if v not in dst[key]]
        else:
            dst[key] = value


# old와 값이 같은 항목을 dst에서 지운다. hook 그룹은 값 동일성으로만 비교하므로 저장소 경로가 바뀌면 이전 경로 항목이 남는다.
def prune_json(dst: dict, old: dict) -> None:
    for key, value in old.items():
        if key not in dst:
            continue
        if isinstance(value, dict) and isinstance(dst[key], dict):
            prune_json(dst[key], value)
            if not dst[key]:
                del dst[key]
        elif isinstance(value, list) and isinstance(dst[key], list):
            dst[key] = [v for v in dst[key] if v not in value]
            if not dst[key]:
                del dst[key]
        elif dst[key] == value:
            del dst[key]


# Claude hook 설정에서 설치본(code)의 파일을 실행하는 hook을 지운다. 그 hook만 있던 그룹과 이벤트도 지운다.
# 지난 설치 스냅숏에 없는 nestlab 그룹도 지우므로 재설치 후 같은 hook이 중복 등록되지 않는다.
def drop_nestlab_hooks(hooks: dict, code: Path) -> None:
    prefix = code.as_posix() + "/"
    for event in list(hooks):
        if not isinstance(hooks[event], list):
            continue
        kept = []
        for group in hooks[event]:
            entries = group.get("hooks") if isinstance(group, dict) else None
            if isinstance(entries, list):
                rest = [h for h in entries if not (isinstance(h, dict) and prefix in str(h.get("command", "")))]
                if not rest and entries:
                    continue
                group = {**group, "hooks": rest}
            kept.append(group)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]


# 기존 배열의 주석과 순서를 보존하고 설치 관리자가 추가한 경로만 표시한다.
def merge_roots(text: str, roots: list[str], *, remove: bool = False) -> str:
    if not roots:
        return text
    table = "sandbox_workspace_write"
    current = tomllib.loads(text).get(table, {})
    existing = current.get("writable_roots", [])
    if not isinstance(existing, list) or not all(isinstance(p, str) for p in existing):
        raise ValueError("writable_roots에는 경로 목록을 지정하십시오.")
    marker = " # nestlab writable roots"
    header = re.search(r"(?m)^[ \t]*\[sandbox_workspace_write\][^\n]*(?:\n|$)", text)
    if not header:
        if remove:
            return text
        if table in tomllib.loads(text):
            raise ValueError("기존 sandbox_workspace_write 형식을 유지합니다. TOML 표로 지정하십시오.")
        text = text.rstrip("\n") + ("\n\n" if text else "") + f"[{table}]{marker}\n"
        start = len(text)
    else:
        start = header.end()
    following = re.search(r"(?m)^[ \t]*\[[\w\[]", text[start:])
    end = start + following.start() if following else len(text)
    body = text[start:end]
    if remove:
        for root in roots:
            item = json.dumps(root, ensure_ascii=False)
            body = body.replace(f"\n  {item},{marker}\n", "", 1)
        body = body.replace(f"writable_roots = []{marker}\n", "", 1)
        if not body.strip() and header and header[0].strip() == f"[{table}]{marker}":
            start = header.start()
    else:
        missing = [p for p in roots if p not in existing]
        if not missing:
            return text
        if "writable_roots" not in current:
            body = f"writable_roots = []{marker}\n" + body
        key = re.search(r"(?m)^[ \t]*writable_roots\s*=\s*\[", body)
        if not key:
            raise ValueError("기존 writable_roots 형식을 유지합니다. TOML 배열로 지정하십시오.")
        items = "".join(f"\n  {json.dumps(p, ensure_ascii=False)},{marker}\n" for p in missing)
        body = body[:key.end()] + items + body[key.end():]
        if start and text[start - 1] != "\n":
            body = "\n" + body
    result = text[:start] + body + text[end:]
    tomllib.loads(result)
    return result


# config.toml 최상위 키를 예제 값으로 맞추고 전역 approvals_reviewer 줄을 지운다.
# 예제 [features]의 키가 없으면 추가하고, [windows] 키를 덮어쓰며, hook 표는 마커 블록으로 교체한다.
def merge_config(old: str, example: str, partial: bool = False) -> str:
    # 첫 표 앞의 최상위 키 영역을 나누고 approvals_reviewer 줄을 지운다.
    m = re.search(r"^\[", old, re.M)
    cut = m.start() if m else len(old)
    head, rest = old[:cut], old[cut:]
    if not partial:
        head = re.sub(r"^approvals_reviewer\s*=.*\n?", "", head, flags=re.M)

    # 예제의 최상위 키를 같은 이름 줄에 덮어쓰고 없으면 앞에 추가한다.
    settings = tomllib.loads(example)
    for key, value in settings.items():
        if isinstance(value, dict):
            continue
        line = f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
        head, n = re.subn(rf"^{key}\s*=.*\n?", lambda _: line, head, count=1, flags=re.M)
        if not n:
            head = line + head
    text = head + rest

    # 예제 [features]의 키 중 사용자 설정에 없는 키를 추가하고 hook 표를 마커 블록으로 교체한다.
    have = tomllib.loads(text).get("features", {})
    lines = "".join(f"{key} = {json.dumps(value)}\n"
                    for key, value in settings.get("features", {}).items() if key not in have)
    if lines:
        m = re.search(r"^\[features\][^\n]*\n", text, re.M)
        if m:
            text = text[:m.end()] + lines + text[m.end():]
        else:
            text = text.rstrip("\n") + "\n\n[features]\n" + lines
    # 예제 [windows]의 키를 사용자 설정 [windows] 표의 같은 키 줄에 덮어쓰고, 표나 키가 없으면 추가한다.
    for key, value in settings.get("windows", {}).items():
        line = f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
        m = re.search(r"^\[windows\][^\n]*\n", text, re.M)
        if not m:
            text = text.rstrip("\n") + "\n\n[windows]\n" + line
            continue
        nxt = re.compile(r"^\[", re.M).search(text, m.end())
        end = nxt.start() if nxt else len(text)
        body, n = re.subn(rf"^{key}\s*=.*\n?", lambda _: line, text[m.end():end], count=1, flags=re.M)
        text = text[:m.end()] + (body if n else line + body) + text[end:]
    # 사용자가 선택한 다른 하단 표시 방식은 유지한다.
    if "status_line_provider" not in tomllib.loads(text).get("tui", {}):
        provider = re.search(r"^status_line_provider = .*", example, re.M)
        if provider:
            header = re.search(r"^\[tui\][^\n]*\n", text, re.M)
            if header:
                text = text[:header.end()] + provider[0] + "\n" + text[header.end():]
            else:
                text = text.rstrip() + "\n\n[tui]\n" + provider[0] + "\n"
    if not partial:
        text = merge_roots(text, settings.get("sandbox_workspace_write", {}).get("writable_roots", []))
    start = re.search(r"^\[(?:\[hooks\.|mcp_servers\.)", example, re.M)
    return put_block(text, wrap(example[start.start():])) if start else text


# config.toml에서 마커 블록과 installed(지난 설치 내용)와 값이 같은 키 줄을 지운다. 대상은 merge_config가 쓰는 최상위 키와 표이다.
def prune_config(text: str, installed: str) -> str:
    data = tomllib.loads(installed)
    text = drop_block(text)
    text = merge_roots(text, data.get("sandbox_workspace_write", {}).get("writable_roots", []), remove=True)
    for table in ("", "features", "windows", "tui"):
        values = data.get(table, {}) if table else {k: v for k, v in data.items() if not isinstance(v, dict)}
        header = re.search(rf"^\[{table}\][^\n]*\n", text, re.M) if table else None
        if table and not header:
            continue
        start = header.end() if header else 0
        following = re.compile(r"^\[", re.M).search(text, start)
        end = following.start() if following else len(text)
        kept = []
        for line in text[start:end].splitlines(keepends=True):
            try:
                pair = tomllib.loads(line)
            except tomllib.TOMLDecodeError:  # 여러 줄 값의 일부이다.
                pair = {}
            if not pair or any(values.get(key) != value for key, value in pair.items()):
                kept.append(line)
        text = text[:start] + "".join(kept) + text[end:]
    return text


# 파일을 줄바꿈 LF로 읽는다. 파일이 없으면 빈 문자열이다.
def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.exists() else ""


# 상위 폴더를 만들고 파일을 LF로 쓴다.
def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


# hook 설정에서 nestlab hook 커맨드 개수를 센다.
def count_hooks(hooks: dict) -> int:
    return sum(any(part in h.get("command", "") for part in (f"/{paths.HOOK_REL}/", "/tools/document_validator/index.py"))
               for groups in hooks.values() if isinstance(groups, list) for g in groups for h in g.get("hooks", []))


# 쓴 대상 파일을 다시 읽어 결과 줄을 만든다.
def report(bashrc: Path, claude: Path, config: Path, rules: Path, home: Path) -> list[str]:
    # 홈 기준 경로 표기 함수이다.
    def name(p: Path) -> str:
        return "~/" + p.relative_to(home).as_posix() if p.is_relative_to(home) else p.as_posix()

    # bashrc와 Claude 설정 결과 줄을 만든다.
    lines = ["설치 완료",
             f"- {name(bashrc)}: nestlab 블록" if BLOCK_RE.search(read(bashrc)) else f"- {name(bashrc)}: nestlab 블록 없음"]
    if claude.parent.is_dir():
        lines.append(f"- {name(claude)}: nestlab hook 커맨드 {count_hooks(json.loads(read(claude)).get('hooks', {}))}개")
    else:
        lines.append(f"- {name(claude.parent)}: 건너뜀 (설정 폴더 없음)")

    # Codex 설정과 규칙 결과 줄을 만든다.
    if config.parent.is_dir():
        cfg = tomllib.loads(read(config))
        text = read(rules)
        m = BLOCK_RE.search(text)
        inside = len(PREFIX_RE.findall(m.group())) if m else 0
        outside = len(PREFIX_RE.findall(text)) - inside
        lines += [f"- {name(config)}: nestlab hook 커맨드 {count_hooks(cfg.get('hooks', {}))}개, "
                  f"sandbox_mode = {json.dumps(cfg.get('sandbox_mode'))}, approval_policy = {json.dumps(cfg.get('approval_policy'))}",
                  f"- {name(rules)}: prefix_rule {inside}개" + (f" (블록 밖 {outside}개)" if outside else "")]
    else:
        lines.append(f"- {name(config.parent)}: 건너뜀 (설정 폴더 없음)")
    return lines


# 셸별 프로필 경로와 프롬프트 원본을 반환한다. 별도 홈에서 실행하면 실제 사용자 환경과 분리한다.
def prompt_profiles(home: Path) -> dict[Path, str]:
    profiles = {}
    env = os.environ if home == Path.home() else {}
    zshrc = Path(env.get("ZDOTDIR") or home) / ".zshrc"
    if zshrc.is_file() or shutil.which("zsh"):
        profiles[zshrc] = "prompt.zsh"
    if sys.platform == "win32":
        documents = home / "Documents"
        profiles[documents / "WindowsPowerShell/profile.ps1"] = "prompt.ps1"
        pwsh = documents / "PowerShell/profile.ps1"
    else:
        pwsh = Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "powershell/profile.ps1"
    if pwsh.is_file() or shutil.which("pwsh"):
        profiles[pwsh] = "prompt.ps1"
    return profiles


# 셸 프로필의 nestlab 블록만 교체하거나 제거하고 사용자 본문의 인코딩과 줄바꿈을 보존한다.
def update_prompt(path: Path, source: Path | None) -> None:
    original = path.read_bytes() if path.exists() else b""
    encoding = "utf-16" if original.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8"
    text = original.decode(encoding)
    newline = "\r\n" if "\r\n" in text else "\n"
    current = text.replace("\r\n", "\n")
    result = put_block(current, wrap(read(source))) if source else drop_block(current)
    if current != result:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(result.replace("\n", newline).encode(encoding))


# hook 설치본, 셸 프로필과 전역 설정을 설치하고 결과 줄 목록을 반환한다.
def install(settings: Path = SETTINGS, bashrc: Path = BASHRC, home: Path | None = None) -> list[str]:
    # hook 설치본과 bashrc 블록을 넣고 예제 파일에서 실제 설정 파일을 만든다.
    home = home or Path.home()
    code = install_bundle(home)
    write(bashrc, put_block(read(bashrc), read(settings / "bashrc.sh").strip("\n")))
    for profile, filename in prompt_profiles(home).items():
        if (settings / filename).is_file():
            update_prompt(profile, settings / filename)
    old = json.loads(read(settings / "claude/settings.json") or "{}")  # 지난 설치 내용, 덮어쓰기 전에 읽는다.
    for src, dst in FILLED:
        write(settings / dst, fill(read(settings / src), settings, code))

    # 이전 설치 항목을 빼고 Claude 전역 설정에 병합한다.
    claude = home / paths.CLAUDE_HOME_NAME / "settings.json"
    if claude.parent.is_dir():
        data = json.loads(read(claude) or "{}")
        prune_json(data, old)
        if isinstance(data.get("hooks"), dict):
            drop_nestlab_hooks(data["hooks"], code)
        new = json.loads(read(settings / "claude/settings.json"))
        # 네이티브 Windows는 샌드박스가 없으므로 sandbox 블록을 넣지 않고 이전 설치의 블록도 지운다.
        if sys.platform == "win32":
            new.pop("sandbox", None)
            if data.get("sandbox") == {"enabled": True}:
                del data["sandbox"]
        merge_json(data, new)
        write(claude, json.dumps(data, ensure_ascii=False, indent=2) + "\n")

    # Codex 설정과 규칙을 병합한다.
    codex = home / ".codex"
    rules = codex / "rules" / "default.rules"
    if codex.is_dir():
        write(codex / "config.toml", merge_config(read(codex / "config.toml"), read(settings / "codex/config.toml")))
        write(rules, put_block(read(rules), wrap(read(settings / "codex/rules/default.rules"))))
    return report(bashrc, claude, codex / "config.toml", rules, home) + install_task_docs(home, code) + [
        f"- ~/{BUNDLE.as_posix()}: hook 설치본"]


# 전역 설정, bashrc 블록, 실행 파일, hook 설치본 순으로 nestlab 항목을 제거하고 결과 줄 목록을 반환한다.
# 설정 값은 지난 설치 내용과 같은 항목만 지우고, 설치할 때 덮어쓴 이전 값은 되돌리지 않는다.
# 설치본이 있는데 저장소에 지난 설치 내용이 없으면 예제 파일로 설치 내용을 구한다.
def uninstall(settings: Path = SETTINGS, bashrc: Path = BASHRC, home: Path | None = None) -> list[str]:
    home = home or Path.home()
    code = home / BUNDLE
    foreign_code = foreign_bundle(code)
    owned = code.exists() and not foreign_code
    code = code.resolve()
    installed = {dst: read(settings / dst) or (fill(read(settings / src), settings, code) if owned else "") for src, dst in FILLED}
    lines = ["제거 완료"]

    # 설정이 참조하는 hook 파일을 지우기 전에 설정의 hook 등록부터 지운다.
    claude = home / paths.CLAUDE_HOME_NAME / "settings.json"
    if claude.exists():
        data = json.loads(read(claude) or "{}")
        prune_json(data, json.loads(installed["claude/settings.json"] or "{}"))
        if isinstance(data.get("hooks"), dict):
            drop_nestlab_hooks(data["hooks"], code)
            if not data["hooks"]:
                del data["hooks"]
        write(claude, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        lines.append("- Claude 사용자 설정: nestlab 항목 제거")
    config = home / paths.CODEX_HOME_NAME / "config.toml"
    if config.exists():
        write(config, prune_config(read(config), installed["codex/config.toml"]))
        lines.append("- Codex 사용자 설정: nestlab 항목 제거")
    for path, name in ((config.parent / "rules" / "default.rules", "Codex 커맨드 규칙"), (bashrc, "bashrc")):
        if BLOCK_RE.search(read(path)):
            write(path, drop_block(read(path)))
            lines.append(f"- {name}: nestlab 블록 제거")

    for profile in prompt_profiles(home):
        update_prompt(profile, None)

    # 실행 파일과 hook 설치본을 지운다.
    lines += remove_task_docs(home)
    if owned:
        shutil.rmtree(code)
        lines.append(f"- ~/{BUNDLE.as_posix()}: hook 설치본 제거")
    elif foreign_code:
        lines.append(f"- ~/{BUNDLE.as_posix()}: 다른 폴더나 링크, 보존")
    return lines


# 공용 훅 폴더명과 독립 실행 도구 이름
ENTRY = re.compile(rf"<NESTLAB>/(?:{re.escape(paths.HOOK_REL)}|tools)/(\w+)(?:/index)?\.py")


# Claude Code와 Codex의 설정 예제에 등록한 훅을 중복 없이 반환한다.
def available_hooks() -> list[str]:
    return sorted({name for src, _ in FILLED for name in ENTRY.findall(read(SETTINGS / src))})


# 등록용 식별자와 설정 원본의 표시명을 함께 출력한다.
def hook_labels(names) -> str:
    settings = json.loads(read(SETTINGS / FILLED[0][0]))
    entries = [settings.get("statusLine", {})]
    entries.extend(entry for groups in settings.get("hooks", {}).values()
                   for group in groups for entry in group["hooks"])
    labels = {name: entry["statusMessage"] for entry in entries if "statusMessage" in entry
              for name in ENTRY.findall(entry["command"])}
    return "\n".join(f"{name}\t{labels[name]}" if name in labels else name for name in sorted(names))


# 선택한 훅이 있는 이벤트와 해당 커맨드만 유지한다.
def selected_settings(names: set[str], code: Path) -> tuple[dict, str]:
    claude = json.loads(read(SETTINGS / FILLED[0][0]))
    codex = read(SETTINGS / FILLED[1][0])
    hooks = {}
    for event, groups in claude["hooks"].items():
        for group in groups:
            entries = [h for h in group["hooks"] if names.intersection(ENTRY.findall(h["command"]))]
            if entries:
                hooks.setdefault(event, []).append({**group, "hooks": entries})
    data = {"hooks": hooks} if hooks else {}

    # 같은 이벤트의 여러 matcher와 각 커맨드의 Windows 설정을 함께 유지한다.
    body, _, server = codex.partition("[mcp_servers.nestlab_status]")
    blocks = []
    for group in re.split(r"(?m)(?=^\[\[hooks\.\w+\]\])", body)[1:]:
        header, *entries = re.split(r"(?m)(?=^\[\[hooks\.\w+\.hooks\]\])", group)
        kept = [entry for entry in entries if names.intersection(ENTRY.findall(entry))]
        if kept:
            blocks.append(header + "".join(kept))
    if blocks:
        blocks.insert(0, "[features]\nhooks = true\n\n")
    if "status_bar" in names:
        data["statusLine"] = claude["statusLine"]
        provider = re.search(r"^status_line_provider = .*", body, re.M)[0]
        blocks.insert(0, f"[tui]\n{provider}\n\n")
        blocks.append("[mcp_servers.nestlab_status]" + server)
    return json.loads(fill(json.dumps(data), code=code)), fill("".join(blocks), code=code)


# Claude Code 설정과 Codex 설정에서 설치본(code)을 실행하는 항목을 (도구, 이벤트, 훅 이름)으로 반환한다.
def registrations(claude: dict, codex: dict, code: Path) -> set[tuple[str, str, str]]:
    found = set()
    for runner, data, status in (("Claude Code", claude, claude.get("statusLine")),
                                 ("Codex", codex, codex.get("mcp_servers", {}).get("nestlab_status"))):
        for event, entry in {**data.get("hooks", {}), "statusLine": status}.items():
            text = json.dumps(entry, ensure_ascii=False).replace(code.as_posix() + "/", "<NESTLAB>/")
            found.update((runner, event, name) for name in ENTRY.findall(text))
    return found


# 지정 폴더의 설정에 등록된 훅을 (도구, 이벤트, 훅 이름)으로 반환한다.
def registered_events(root: Path) -> set[tuple[str, str, str]]:
    claude = json.loads(read(root / paths.CLAUDE_HOME_NAME / "settings.json") or "{}")
    codex = tomllib.loads(read(root / paths.CODEX_HOME_NAME / "config.toml"))
    return registrations(claude, codex, (root / BUNDLE).resolve())


# 지정 폴더의 설정에 등록된 훅 이름을 반환한다.
def registered_hooks(root: Path) -> set[str]:
    return {name for *_, name in registered_events(root)}


# 지난 설치 내용 중 현재 설정에서 누락된 등록을 반환한다. 선택 기록이 없으면 전역 전체 설치의 설정 파일과 대조하고,
# 설정 파일도 없으면 모든 훅의 설치 예시와 대조한다. 설정 폴더가 없는 도구는 설치 대상이 아니므로 제외한다.
def missing_hooks(root: Path) -> list[tuple[str, str, str]]:
    code = (root / BUNDLE).resolve()
    record = code / "selected.json"
    generated = [SETTINGS / name for _, name in FILLED]
    if record.exists():
        state = json.loads(read(record))
        claude, codex = state["claude"], state["codex"]
    elif all(path.is_file() for path in generated):
        claude, codex = json.loads(read(generated[0])), read(generated[1])
    else:
        claude, codex = selected_settings(set(available_hooks()), code)
    homes = {"Claude Code": root / paths.CLAUDE_HOME_NAME, "Codex": root / paths.CODEX_HOME_NAME}
    missing = registrations(claude, tomllib.loads(codex), code) - registered_events(root)
    return sorted(entry for entry in missing if homes[entry[0]].is_dir())


# 지정 폴더의 설정과 설치본만 변경한다. 선택 설치는 기존 선택 목록에 이름을 추가한다.
def project_hooks(root: Path, names: set[str], installing: bool, *, user_home: bool = False) -> list[str]:
    root = root.resolve()
    code = root / BUNDLE
    claude = root / paths.CLAUDE_HOME_NAME / "settings.json"
    config = root / paths.CODEX_HOME_NAME / "config.toml"
    record = code / "selected.json"
    if (root == Path.home().resolve()) != user_home or any(p.resolve() != p for p in (code, claude, config, record)):
        raise ValueError("사용자 홈이나 링크 대신 프로젝트 폴더를 지정하십시오.")
    if any(code.is_relative_to((ROOT / item).resolve()) for item in BUNDLE_ITEMS):
        raise ValueError("설치 원본 내부에는 복사본을 생성할 수 없습니다.")
    if any(c in root.as_posix() for c in "'\"$%!\x60\n\r"):
        raise ValueError("셸에서 해석하는 특수 문자가 없는 경로를 지정하십시오.")
    legacy = user_home and code.exists() and not record.exists()
    if code.exists() and (foreign_bundle(code) or not (legacy or record.is_file())):
        raise ValueError(f"기존 설치 대상 보존: {code}")
    if not installing and not record.exists():
        return [f"설치본 없음: {code}"]

    previous = json.loads(read(record)) if record.exists() else {"names": [], "claude": {}, "codex": ""}
    names = set(previous["names"]) | names if installing else set()
    data = json.loads(read(claude) or "{}")
    text = read(config)
    old, old_config = previous["claude"], previous["codex"]
    if not isinstance(data, dict):
        raise ValueError("Claude 설정의 최상위 값은 객체여야 합니다.")
    if legacy:
        names.update(registered_hooks(root))
        drop_nestlab_hooks(data.get("hooks", {}), code)
        text = drop_block(text)
    if old:
        prune_json(data, old)
    if old_config:
        text = prune_config(text, old_config)
    elif BLOCK_RE.search(text):
        raise ValueError("기존 Codex 설치 블록을 보존합니다. 설치 위치를 확인하십시오.")

    # 현재 설치본에 진입점이 있는 훅만 등록하고 나머지 이름은 결과에 표시한다.
    excluded = names.difference(available_hooks())
    names -= excluded
    new, example = selected_settings(names, code)
    if "statusLine" in data:
        new.pop("statusLine", None)
    merge_json(data, new)
    if example:
        current = tomllib.loads(text)
        if "hooks" in current.get("features", {}):
            example = example.replace("[features]\nhooks = true\n\n", "")
        if "status_line_provider" in current.get("tui", {}):
            example = re.sub(r"\[tui\]\nstatus_line_provider = .*\n\n", "", example)
        text = merge_config(text, example, partial=True)
    tomllib.loads(text)

    # 두 설정의 구문을 검사한 뒤 설치하고 제거 시에는 참조부터 해제한다.
    if installing:
        snapshot = {"names": sorted(names), "claude": new, "codex": example}
        install_bundle(root, None if legacy else snapshot)
    if old or new:
        write(claude, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    if example or old_config:
        write(config, text)
    if not installing:
        shutil.rmtree(code)
        return [f"훅 제거 완료: {code}"]
    result = [f"훅 설치 완료: {code}", hook_labels(names)]
    if excluded:
        result.append(f"지원하지 않는 훅 제외: {', '.join(sorted(excluded))}")
    return result


# 인자에 따라 설치하거나 제거하고 결과를 출력한다.
# 실패하면 사유를 stderr에 쓰고 1을, 인자가 잘못되면 사용법을 쓰고 2를 반환한다.
def main(argv=None) -> int:
    names = available_hooks()
    parser, args = manager_args(argv, "nestlab hook", names)
    if args.action == "list":
        print(hook_labels(names))
        return 0
    installing = args.action == "install"
    try:
        root = Path.home() if args.user_home else install_path(parser, args.path)
        code = root.resolve() / BUNDLE
        record = code / "selected.json"
        if args.action == "check":
            if not code.is_dir() or foreign_bundle(code):
                print(f"훅 미설치: {code}")
                return 1
            selected, missing = registered_hooks(root), missing_hooks(root)
            print(f"훅 설치본: {code}", hook_labels(selected) or "등록된 훅 없음", sep="\n")
            for entry in missing:
                print("등록 누락:", *entry)
            return int(not selected or bool(missing))
        if args.user_home and not args.selected and (installing or not record.exists()):
            print(*(install() if installing else uninstall()), sep="\n")
        else:
            print(*project_hooks(root, set(args.selected or names), installing, user_home=args.user_home), sep="\n")
    except (OSError, ValueError) as e:
        label = {"install": "설치", "check": "확인"}.get(args.action, "제거")
        print(f"{label} 실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
