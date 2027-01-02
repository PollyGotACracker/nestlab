"""작업 로그를 생성하고 지정한 절에 내용을 기록한다.

입력: 프로젝트 루트, 작업 ID, 문서 종류와 제목 또는 기록할 절과 내용
반환: 생성하거나 기록한 파일 경로. 입력이나 형식 오류는 ValueError이다.
한계: 사용자의 선택이 필요한 중단 유형은 세션 기록을 확인할 수 없어 기록하지 않는다."""
import re
import tempfile
from pathlib import Path

from sub_paths import TASK_REL
from sub_task_index import STAGES, TASK, index_text, local, now_text, refresh_index, split_index, stamp_status

KINDS = ("status", "research", "refute", "implement")
TASK_ID = re.compile(TASK)
# 항목마다 기록 시각을 표시하는 절
TIMED_SECTIONS = ("진행 상황", "검증 결과")
# 항목 앞의 기록 시각
ITEM_TIME = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d: ")
PLACEHOLDER = re.compile(r"(<[^<>]+>)")
# 줄의 들여쓰기, 목록 기호나 표 구분자와 칸 이름
ITEM = re.compile(r"( *)(\||(?:- |\d+\. )?)(?:([^<>:|`]+):(?= |$))?")


# 작업 ID와 문서 종류의 형식을 검사한다.
def check_names(task: str, kinds: tuple[str, ...]) -> None:
    if not TASK_ID.fullmatch(task):
        raise ValueError("작업 ID는 YYYYMMDD-HHMMSS-kebab-case 형식이어야 합니다.")
    if not kinds or any(kind not in KINDS for kind in kinds):
        raise ValueError(f"문서 종류는 {', '.join(KINDS)} 중에서 지정하십시오.")


# 출력 경로를 먼저 검사하고 기존 문서를 유지한다. 경과 문서가 있으면 현재 작업으로 선택한다.
def create(root: Path, task: str, title: str, kinds: tuple[str, ...] = ("status",)) -> list[Path]:
    from sub_docs import template_text
    check_names(task, kinds)
    if not title.strip() or "\n" in title or "\r" in title:
        raise ValueError("제목은 비어 있지 않은 한 줄이어야 합니다.")
    root = root.resolve()
    folder = local(root, root / TASK_REL / task)
    paths = [local(root, folder / f"{kind}.md") for kind in dict.fromkeys(kinds)]
    status = local(root, folder / "status.md")
    if status in paths or status.is_file():
        split_index(index_text(root))
    folder.mkdir(parents=True, exist_ok=True)
    created = []
    for path in paths:
        text = template_text(path.stem).replace("<작업-id>", task).replace("<작업명>", title.strip())
        if path.stem == "status":
            text = stamp_status(path, text)
        elif path.stem == "research":
            text = text.replace("# 조사 문서: <조사 주제명>", f"# 조사 문서: {title.strip()}", 1)
        try:
            with path.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        except FileExistsError:
            continue
        created.append(path)
    if status.is_file():
        refresh_index(root, task, current=True)
    return created


# 추가할 줄에 목록 기호를 붙이고, 시각을 표시하는 절이면 현재 시각도 붙인다. 하위 줄, 표와 번호 목록은 유지한다.
def item_line(line: str, timed: bool) -> str:
    if not line.strip() or line[0] in " |" or re.match(r"\d+\. ", line):
        return line
    text = line.removeprefix("- ")
    if timed and not ITEM_TIME.match(text):
        text = f"{now_text().replace('.', '-')}: {text}"
    return "- " + text


# 제목 행부터 하위 절을 포함한 절의 끝 행을 반환한다.
def section_end(headings: list, heading: tuple, total: int) -> int:
    return next((index for index, depth, _ in headings if index > heading[0] and depth <= heading[1]), total)


# 줄의 들여쓰기 칸 수, 표 여부와 칸 이름을 반환한다. 칸 이름이 없으면 빈 문자열이다.
def item_key(line: str) -> tuple[int, bool, str]:
    match = ITEM.match(line)
    return len(match[1]), match[2] == "|", match[3] or ""


# 기존 줄에 추가할 (줄, 항목 여부)를 병합한다. 미작성 칸과 자리표시자 항목은 제자리에서 바꾸고 나머지 미작성 칸은 유지한다.
# forms는 템플릿의 줄이며 기존 줄이 이와 같으면 미작성으로 판정한다.
def merge_lines(kept: list[str], added: list[tuple[str, bool]], forms: set[str]) -> list[str]:
    from sub_document import Document
    for start, end, body in reversed(Document("\n".join(kept)).blocks):
        if body.strip() in forms:
            del kept[start:end + 1]
    at = None
    for line, item in added:
        indent, _, name = key = item_key(line)

        # 하위 줄은 직전에 기록한 항목 안에서만 대조한다.
        tops = [i for i, text in enumerate(kept) if text.strip() and not item_key(text)[0]]
        nested = at is not None and (indent or not item)
        first = max((i for i in tops if i <= at), default=0) if nested else 0
        last = next((i for i in tops if i > at), len(kept)) if nested else len(kept)
        blank = [i for i in range(first, last) if kept[i].strip() in forms] if item or at is None else []
        field = next((i for i in blank if name and item_key(kept[i]) == key), None)
        if field is not None:
            at = field
            kept[at] = kept[at][:kept[at].index(name)] + line[line.index(name):]
            continue

        # 이름이 없는 자리표시자 항목은 작성한 하위 줄이 없을 때 하위 줄과 함께 제거한다.
        spots = [i for i in blank if "<" in kept[i] and item_key(kept[i]) == (*key[:2], "")]
        for spot in reversed(spots):
            end = next((i for i in range(spot + 1, len(kept)) if not kept[i].strip() or item_key(kept[i])[0] <= indent), len(kept))
            del kept[spot:end if all(text.strip() in forms for text in kept[spot:end]) else spot + 1]
        while kept and not kept[-1].strip():
            kept.pop()
        at = spots[0] if spots else at + 1 if nested else len(kept)
        kept.insert(at, line)
    return kept


# 템플릿의 번호 절 제목을 실제 제목과 대조할 정규식으로 바꾼다. 첫 번째 그룹은 번호이다.
def title_pattern(form: str) -> str:
    return "".join(r"(\d+)" if part in ("<번호>", "<n>") else ".+" if PLACEHOLDER.fullmatch(part) else re.escape(part)
                   for part in PLACEHOLDER.split(form))


# 절의 제목을 찾아 (본문, 제목)을 반환한다. 제목은 (행, 수준, 이름)이다.
# 템플릿의 번호 절은 자리표시자 제목을 바꾸거나 같은 종류의 마지막 절 뒤에 추가한다.
def find_section(text: str, kind: str, name: str) -> tuple[str, tuple]:
    from sub_docs import template_text
    from sub_document import Document
    parent, _, title = name.rpartition("/")
    start, end = 0, None
    if parent:
        text, heading = find_section(text, kind, parent)
        start, end = heading[0], section_end(Document(text).headings, heading, len(text.split("\n")))
    lines, headings = text.split("\n"), Document(text).headings
    inside = [row for row in headings if row[1] > 1 and start <= row[0] < (end or len(lines))]
    found = [row for row in inside if row[2] == title]
    if len(found) == 1:
        return text, found[0]
    if found:
        raise ValueError(f"`{title}` 절이 여러 개입니다. `상위 절/{title}` 형식으로 지정하십시오.")

    # 제목이 여러 번호 절과 일치하면 고정 문구가 가장 긴 템플릿을 우선한다.
    form = template_text(kind)
    form_lines, form_headings = form.split("\n"), Document(form).headings
    forms = sorted((row for row in form_headings if PLACEHOLDER.search(row[2]) and row[1] > 1),
                   key=lambda row: -len(PLACEHOLDER.sub("", row[2])))
    form_of = lambda name: next((row for row in forms if name == row[2] or re.fullmatch(title_pattern(row[2]), name)), None)
    for row in forms:
        pattern = title_pattern(row[2])
        siblings = [item for item in inside if form_of(item[2]) == row]
        match = re.fullmatch(pattern, title)
        if not siblings or not match:
            continue
        for item in siblings:
            if (used := re.fullmatch(pattern, item[2])) and int(used[1]) == int(match[1]):
                raise ValueError(f"같은 번호의 절이 이미 있습니다: {item[2]}. 다른 상위 절에는 `상위 절/{title}` 형식으로 지정하십시오.")
        line = f"{'#' * row[1]} {title}"
        unused = next((item for item in siblings if item[2] == row[2]), None)
        if unused:
            lines[unused[0]] = line
        else:
            position = section_end(headings, siblings[-1], len(lines))
            while not lines[position - 1].strip():
                position -= 1
            block = form_lines[row[0] + 1:section_end(form_headings, row, len(form_lines))]
            lines[position:position] = ["", line, *"\n".join(block).rstrip("\n").split("\n")]
        return find_section("\n".join(lines), kind, name)
    raise ValueError(f"`{title}` 절이 없습니다. 지정할 수 있는 절: {', '.join(dict.fromkeys(row[2] for row in inside))}")


# 절 또는 머리말 칸에 내용을 추가하거나 교체한다. 훅과 같은 쓰기 검사를 통과한 결과만 저장한다.
def write_section(root: Path, task: str, kind: str, name: str, values: list[str], replace: bool = False) -> Path:
    from sub_docs import template_text
    from sub_document import Document
    from sub_scope import check_write
    check_names(task, (kind,))
    root = root.resolve()
    path = local(root, root / TASK_REL / task / f"{kind}.md")
    if not path.is_file():
        raise ValueError(f"문서가 없습니다: {path}. `nestlab task docs -t <작업 ID> -T <제목> {kind}`로 먼저 생성하십시오.")
    values = "\n".join("\n".join(values).splitlines()).strip("\n").split("\n")
    if not any(line.strip() for line in values):
        raise ValueError("기록할 내용을 지정하십시오.")
    content = Document("\n".join(values))
    if content.headings:
        raise ValueError("내용에 제목을 쓸 수 없습니다. 제목은 --section으로 지정하십시오.")
    if path.resolve() != path or path.stat().st_nlink != 1:
        raise ValueError("링크로 연결된 작업 로그는 수정할 수 없습니다.")
    raw = path.read_bytes()
    text = "\n".join(raw.decode("utf-8").splitlines()) + "\n"

    # 첫 절 앞의 칸은 값만 교체하고, 절은 하위 절을 유지한 채 본문만 변경한다.
    field = re.search(rf"(?m)^- {re.escape(name)}: .*$", text.split("\n## ", 1)[0])
    if field:
        value = " ".join(values)
        if name == "작업 단계" and value not in STAGES:
            raise ValueError(f"작업 단계는 {', '.join(STAGES)} 중에서 지정하십시오.")
        text = f"{text[:field.start()]}- {name}: {value}{text[field.end():]}"
    else:
        text, heading = find_section(text, kind, name)
        lines, start = text.split("\n"), heading[0] + 1
        end = next((index for index, _, _ in Document(text).headings if index >= start), len(lines))
        if not replace:
            # 코드 블록과 주석 안의 줄은 원문을 유지한다.
            added = [(item_line(line, heading[2] in TIMED_SECTIONS), True) if visible.strip() else (line, False)
                     for line, visible in zip(values, content.lines)]
            forms = {line.strip() for line in template_text(kind).split("\n") if line.strip()}
            values = merge_lines("\n".join(lines[start:end]).strip("\n").split("\n"), added, forms)
        lines[start:end] = ["", *values, ""]
        text = "\n".join(lines).rstrip("\n") + "\n"

    # 역할에 관계없이 가장 많은 항목을 확인하는 director 기준으로 검사한다.
    data = {"tool_name": "Write", "cwd": str(root), "tool_input": {"file_path": str(path), "content": text}}
    if reason := check_write(data, "director", [path]):
        raise ValueError(reason)
    if kind == "status":
        split_index(index_text(root))
        text = stamp_status(path, text, bool(re.search(r"(?m)^- 작업 단계: 완료$", text)))
    data = (text.replace("\n", "\r\n") if b"\r\n" in raw else text).encode("utf-8")
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        pending = Path(folder) / path.name
        pending.write_bytes(data)
        pending.replace(path)
        if kind == "status":
            try:
                refresh_index(root, task)
            except (OSError, ValueError):
                pending.write_bytes(raw)
                pending.replace(path)
                raise
    return path
