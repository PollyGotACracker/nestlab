"""응답 본문의 템플릿(조사·실측·완료 승인 요청, 요구사항 보고, 중단 판정 요청), 템플릿 줄 출처와 요구사항 이름을 검사한다.

호출자: .agents-shared/hooks/check_workflow_response.py, .agents-shared/hooks/show_approval_request.py
입력: 응답 본문 문자열, 저장소 루트, 경과 문서 경로
반환: 누락 항목 목록 또는 템플릿 이름
한계: 정규식 판정이므로 자연어 의미는 판정하지 않는다.
"""

from __future__ import annotations

import re
from pathlib import Path

from sub_docs import FENCE_LINE, HEADING, section, strip_comments, template_text, template_titles, titles, without_guide
from sub_session import transcript_of, read_session, turn, user_messages
from sub_document import filled
from sub_write import read


# 코드 블록과 인용 줄을 뺀 본문을 반환한다.
def body_of(message: str) -> str:
    out, fence = [], False
    for line in message.splitlines():
        if FENCE.match(line):
            fence = not fence
        elif not fence and not line.lstrip().startswith(">"):
            out.append(line)
    return "\n".join(out)


# 응답 본문 제목이 가리키는 템플릿 이름이다. 없으면 None이다.
def form_of(body: str) -> str | None:
    first = body.partition("\n")[0].rstrip()
    if first == "[implement: progress]":
        return None
    for name in FORM_HEADINGS:
        if first == f"[{name.replace('-', ': ', 1)}]":
            return name
    return next((name for name, heading in FORM_HEADINGS.items()
                 if re.search(rf"(?m)^#{{1,6}} {heading}\s*$", body)), None)


# 템플릿의 필수 제목과 `- 항목:` 줄 중 응답 본문에 없거나 값이 빈 것의 목록을 반환한다.
# 절 채움은 코드 블록을 포함한 원문(raw)으로, 항목 줄은 코드 블록을 뺀 본문으로 판정한다. 사용자 안내 절은 템플릿과 응답에서 제외한다.
def form_gap(body: str, form: str, raw: str | None = None) -> list[str]:
    from sub_docs import structure_reason, constraint_reason
    body, raw = without_guide(body), without_guide(raw) if raw else None
    # 제목 구조 오류와 한계, 위험 및 원인 항목의 출처 오류는 줄 번호로 알린다.
    structure = structure_reason(raw or body, form, "응답")
    constraint = constraint_reason(raw or body, label="응답")
    invalid = ([structure.split(":")[0] + " 제목 구조"] if structure else []) + (
        [constraint.split(":")[0] + " 출처와 값"] if constraint else [])
    # 템플릿 주석을 뺀 본문에서 필수 제목과 항목 이름을 구한다.
    template = without_guide(re.sub(r"<!--.*?-->", "", template_text(form), flags=re.S))
    heading = FORM_HEADINGS[form]
    # 직접 제안에는 비교표와 조사 후보 블록이 없다.
    direct = form == "plan-report" and not re.search(r"(?m)^#{3,4} (비교표|후보별 설명|안 )", body)
    if direct:
        template = template.partition("### 비교표")[0] + "### 에이전트 의견\n"
    own = [t for t in titles(template) if "<" not in t and not re.fullmatch(heading, t)]
    labels = list(dict.fromkeys(re.findall(r"(?m)^\s*- ([^:\n<`|]+):", template)))

    # 제목은 본문이 있어야 하고, 항목은 값이 있는 줄이 하나 이상이어야 한다.
    source = raw or body
    none_titles = NONE_TITLES + (("합의된 사항", "다음 논의") if form == "plan-design" else ())
    ok = lambda t: filled(section(source, t)) or (t in none_titles and section(source, t).strip().rstrip(".") == "없음")
    missing = [t for t in own if t not in titles(source) or not ok(t)]
    missing += [l for l in labels if not re.search(rf"(?m)^\s*- {re.escape(l)}:\s*\S", body)]
    # 동적 테스트 항목명은 동적 라벨이므로 해당 절의 최상위 목록 줄로 확인한다.
    if form == "common-measure" and not re.search(
            r"(?m)^- [^\s:<>\n][^:<>\n]*:[ \t]+구현안 [^\s<>.]+\.[ \t]+[^\s<>]",
            re.split(r"(?m)^#{1,6} ", section(body, "동적 테스트 항목"), maxsplit=1)[0]):
        missing.append("동적 테스트 항목의 항목명과 구현안")
    if form == "plan-request" and not report_items(source):
        missing.append("요구사항 목록에 중복 없는 번호, 이름과 다음 줄의 목표를 작성하십시오.")
    if form == "plan-confirmed":
        numbers = [int(n) for n in re.findall(r"(?m)^## 구현안 (\d+)\. ", body)]
        if len(numbers) != len(set(numbers)):
            missing.append("구현안 번호가 중복되었습니다.")
        for value in re.findall(r"(?m)^- 한계: *(.*)$", body):
            if value.strip() != "없음" and not ("출처:" in value and "확인 방법:" in value):
                missing.append("한계 출처와 확인 방법")
                break
        if any(not CODE_MARK.search(text) for text in implementation_texts(source)):
            missing.append("구현 내용의 백틱, 코드 블록 또는 diff")
    return invalid + missing + [g for g in block_gaps(template, body, re.compile(heading)) if g not in missing]


# 응답 원문에서 구현안마다 `- 구현 내용:` 줄부터 다음 최상위 목록 줄이나 제목 전까지의 원문 목록을 반환한다.
# 코드 블록 안의 줄은 경계로 보지 않는다.
def implementation_texts(raw: str) -> list[str]:
    out, current, fence = [], None, False
    for line in raw.splitlines():
        if not fence and re.match(r"- |#", line):
            current = [] if line.startswith("- 구현 내용:") else None
            if current is not None:
                out.append(current)
        if current is not None:
            current.append(line)
        if FENCE.match(line):
            fence = not fence
    return ["\n".join(lines) for lines in out]


# 설계 논의 응답의 출처 절이 한 개이고 `- 파일:행` 또는 `- URL` 목록 줄만으로 이뤄졌는지 검사해 누락 사유 목록을 반환한다.
# 설계 논의 응답이 아니면 빈 목록이다.
def design_source_gaps(text: str, root: Path) -> list[str]:
    if form_of(body_of(text)) != "plan-design":
        return []
    lines = [line for line in strip_comments(section(text, "출처")).splitlines() if line.strip()]
    if titles(text).count("출처") != 1 or not lines:
        return ["설계 논의의 `## 출처` 절 한 개와 출처 목록"]
    gaps = []
    for line in lines:
        reason = "출처 목록 형식: `- 파일:행` 또는 `- URL`" if not line.startswith("- ") else source_gap(line[2:], root)
        if reason:
            gaps.append(reason)
    return gaps


# 설계 논의와 구현안 응답의 요구사항 줄 중 경과 문서 요구사항 목록에 없는 번호이거나 기록과 다른 이름인 줄의 사유 목록을 반환한다.
# 두 응답이 아니면 빈 목록이다.
def requirement_name_gaps(text: str, status: Path | None) -> list[str]:
    body = body_of(text)
    if status is None or form_of(body) not in ("plan-design", "plan-confirmed"):
        return []
    from sub_docs import requirement_items
    recorded = requirement_items(read(status))
    gaps = []
    for number, name in REQUIREMENT_LINE.findall(body):
        if int(number) not in recorded:
            gaps.append(f"요구사항 {number}은 경과 문서 요구사항 목록에 없습니다")
        elif recorded[int(number)][0] != name:
            gaps.append(f"요구사항 {number}의 이름은 `{recorded[int(number)][0]}`입니다")
    return gaps


# 출처 하나가 http(s) URL이거나 저장소 기준 실재하는 `파일:행`(또는 `파일:시작-끝`)이면 None을 반환한다.
# 아니면 파일 없음, 행 범위 초과, 형식 오류 사유이다. url_only이면 URL만 허용한다.
def source_gap(source: str, root: Path, url_only: bool = False) -> str | None:
    source = source.strip()
    if re.fullmatch(r"https?://\S+", source):
        return None
    if url_only:
        return f"출처 `{source[:40]}`는 URL이어야 합니다"
    found = FILE_SOURCE.match(source)
    if not found:
        return f"출처 `{source[:40]}`는 URL 또는 `파일:행` 형식이어야 합니다"
    path = root / found[1]
    from sub_path import REASON_POLICY, is_secret, norm, secret_patterns
    patterns = secret_patterns()
    if patterns is None:
        return REASON_POLICY
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()) or is_secret(norm(str(resolved), root), patterns):
        return "출처 경로가 허용 범위 밖입니다"
    if not path.is_file():
        return f"출처 파일 없음 `{found[1]}`"
    lines = len(read(path).splitlines())
    if int(found[3] or found[2]) > lines or int(found[2]) < 1:
        return f"출처 행 범위 초과 `{found[0]}`(파일 {lines}행)"
    return None


# 검증된 같은 턴의 Stop 재작성에서 원래 보고와 같은 제목의 보완 절을 결합한다.
def completed_response(data: dict, runner: str, message: str) -> str:
    body = body_of(message)
    kind_of = lambda value: form_of(body_of(value))
    if kind_of(message) or (len(body.strip().splitlines()) == 1 and re.match(r"^(?:위반한 지침:|오탐(?:[:： ]|입니다))", body.strip())):
        return message
    all_entries = read_session(transcript_of(data, runner))
    users = [entry for entry in all_entries if user_messages([entry])]
    turn_id = users[-1].get("turn_id") if users else None
    entries = turn(all_entries)[2]
    final = lambda entry: (entry["role"] == "assistant" and entry["text"].strip()
                           and entry.get("channel") in (None, "final") and entry.get("phase") in (None, "final_answer"))
    last = max((index for index, entry in enumerate(entries) if final(entry)), default=-1)
    current_turn = None
    if last >= 0 and entries[last]["text"] == message:
        current_turn = entries[last].get("turn_id")
        entries = entries[:last] + entries[last + 1:]
    active, form, waiting, active_turn = "", None, False, None

    def supplement(original: str, fragment: str, form: str) -> str:
        allowed = set(template_titles(form))
        headings = [(len(match[1]), match[2]) for line in body_of(fragment).splitlines() if (match := HEADING.match(line))]
        if not headings:
            return original
        # 템플릿 밖 제목이 있는 응답은 보완이 아닌 새 전체 응답이므로 이전 응답을 대체한다.
        if any(title not in allowed for _, title in headings):
            return fragment
        level = min(depth for depth, _ in headings)
        template_levels = {match[2]: len(match[1]) for line in template_text(form).splitlines() if (match := HEADING.match(line))}
        for depth, title in headings:
            if depth != level:
                continue
            content = "\n" + section(fragment, title).strip() + "\n\n"
            if title in titles(original):
                original = splice(original, title, lambda _: content)
            else:
                original = original.rstrip() + "\n\n" + "#" * template_levels[title] + " " + title + "\n" + content
        return original

    for entry in entries:
        if entry.get("stop"):
            stop = entry["stop"]
            waiting = bool(active and all(not expected or stop.get("turn_id") in (None, expected) for expected in (turn_id, active_turn, current_turn))
                           and "완료 승인 요청 " in stop["reason"])
        elif final(entry) and (not turn_id or entry.get("turn_id") in (None, turn_id)):
            candidate = kind_of(entry["text"])
            if candidate:
                active, form, waiting, active_turn = entry["text"], candidate, False, entry.get("turn_id")
            elif waiting:
                active, waiting = supplement(active, entry["text"], form), False
    return supplement(active, message, form) if waiting else message


FENCE = re.compile(r"^\s*(```|~~~)")
# 구현 내용 칸에 허용하는 코드 표기(백틱, `~~~` 코드 블록, diff hunk 머리줄)이다.
CODE_MARK = re.compile(r"`|^\s*~~~|^\s*@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@", re.M)
# 에이전트가 직접 쓴 구현 승인 요청 제목이다. 구현 승인 요청 본문은 hook이 생성해 표시한다.
APPROVAL_BLOCK = re.compile(r"^#{1,6} (?:작업 승인 필요|구현 승인 요청)\s*$", re.M)


# 응답 본문 템플릿을 가리키는 제목이다. 제목이 있는 응답은 해당 템플릿의 필수 제목과 항목을 갖춰야 한다.
FORM_HEADINGS = {"common-stop": "중단 판정 요청", "plan-request": "요구사항 목록",
                 "implement-complete": "완료 승인 요청",
                 "common-measure": "동적 테스트 승인 요청", "plan-report": "조사 결과 보고",
                 "plan-design": "설계 논의", "plan-confirmed": r"구현안 \d+\. .+"}


# 요구사항 보고에 허용하는 요구사항 원문 두 줄
REPORT_ITEM = re.compile(r"- 요구사항 (\d+)\. \S[^\n]*\n  목표: \S[^\n]*")
# 설계 논의와 구현안 응답의 요구사항 줄
REQUIREMENT_LINE = re.compile(r"(?m)^- 요구사항: 요구사항 (\d+)\. (.+?)\s*$")


# 모든 항목이 유효하고 번호가 고유한 경우에만 보고 순서대로 원문을 반환한다.
def report_items(text: str) -> dict[int, str]:
    text = without_guide(text)
    if titles(text) != ["요구사항 목록"]:
        return {}
    items = {}
    for block in re.split(r"\n+(?=- )", section(text, "요구사항 목록").strip("\n")):
        match = REPORT_ITEM.fullmatch(block)
        if not match or int(match[1]) in items or PLACEHOLDER.search(block):
            return {}
        items[int(match[1])] = block
    return items


# 값이 없을 때 `없음`만 쓰는 절이다.
NONE_TITLES = ("구조 변경", "기존 설계", "기존 흐름", "제외한 안")
SOURCED_LINES = ("장점", "단점", "한계", "잠재 위험")
SOURCE_TAIL = re.compile(r"\(출처: ([^)]*)\)\s*$")
FILE_SOURCE = re.compile(r"^([^\s:]+):(\d+)(?:-(\d+))?$")


# text에서 title로 시작하는 제목 절의 본문(다음 같은 수준 이상 제목 전까지)에 edit을 적용한 text 전체를 반환한다. 절이 없으면 text 그대로이다.
def splice(text: str, title: str, edit) -> str:
    # 제목 줄을 찾아 본문의 시작과 끝 위치를 구한다. 코드 블록 안의 줄은 제목으로 보지 않는다.
    start = end = None
    aliases = (title,)
    level, fence, pos = 0, "", 0
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        f = FENCE_LINE.match(bare)
        if f and not fence:
            fence = f.group(1)
        elif f and f.group(1)[0] == fence[0] and len(f.group(1)) >= len(fence):
            fence = ""
        m = None if fence or f else HEADING.match(bare)
        if m and start is not None and len(m.group(1)) <= level:
            end = pos
            break
        if m and start is None and m.group(2).startswith(aliases):
            level, start = len(m.group(1)), pos + len(line)
        pos += len(line)
    if start is None:
        return text

    # 본문만 바꾸고 나머지는 그대로 둔다.
    end = len(text) if end is None else end
    return text[:start] + edit(text[start:end]) + text[end:]


PLACEHOLDER = re.compile(r"<[^<>\n]+>")
HEADING_LINE = re.compile(r"^(#{1,6}) (.+?)\s*$")
ITEM_LINE = re.compile(r"^(\s*)(-|\d+\.)\s+(.*)$")
LABEL_TEXT = re.compile(r"^([^:\n<`|]+):[ \t]*(.*)$")
FREE_LABELS = ("예시",)


# 텍스트를 (제목 수준, 제목, 본문 줄 목록) 구간으로 나눈다. 코드 블록 안의 줄은 제목으로 보지 않는다.
def split_sections(text: str) -> list[tuple[int, str, list[str]]]:
    out, fence = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            fence = not fence
        found = None if fence else HEADING_LINE.match(line)
        if found:
            out.append((len(found[1]), found[2], []))
        elif out:
            out[-1][2].append(line)
    return out


# 템플릿 줄을 응답 줄과 대조하는 정규식 본문으로 바꾼다. 자리표시자는 임의의 내용에, 나머지는 문자 그대로 대응한다.
def shape(text: str) -> str:
    return "".join(".+?" if i % 2 else re.escape(part) for i, part in enumerate(re.split(r"(<[^<>\n]+>)", text)))


# 줄이 `- 항목: 값` 형식이면 (들여쓰기 길이, 항목, 값)을 반환한다. 아니면 None이다.
def label_of(line: str) -> tuple[int, str, str] | None:
    item = ITEM_LINE.match(line)
    label = LABEL_TEXT.match(item[3]) if item else None
    return (len(item[1]), label[1].strip(), label[2].strip()) if label else None


# 템플릿 구간 줄에서 반복 항목(자리표시자가 든 목록 줄과 그 아래 하위 항목 줄)과 반복에 속하지 않는 최상위 항목을 나눈다.
# 반환은 ([(들여쓰기, 목록 기호, 줄 본문, 하위 항목 이름 목록)], 구간 항목 이름 목록)이다.
def template_groups(lines: list[str]) -> tuple[list[tuple[int, str, str, list[str]]], list[str]]:
    groups, labels = [], []
    index = 0
    while index < len(lines):
        line = lines[index]
        item, label = ITEM_LINE.match(line), label_of(line)
        if item and not label and PLACEHOLDER.search(item[3]):
            subs, index = [], index + 1
            while index < len(lines) and (not lines[index].strip() or len(lines[index]) - len(lines[index].lstrip()) > len(item[1])):
                found = label_of(lines[index])
                if found:
                    subs.append(found[1])
                index += 1
            if subs:
                groups.append((len(item[1]), item[2], item[3], subs))
            continue
        if label:
            labels.append(label[1])
        index += 1
    return groups, labels


# 구간 줄에 `- 항목: 값` 줄이 있고 값이 비지 않았으며 자리표시자가 남지 않았는지 확인해 문제 목록을 반환한다.
def label_gaps(lines: list[str], labels: list[str], where: str) -> list[str]:
    found = {}
    for index, line in enumerate(lines):
        label = label_of(line)
        if label:
            value = label[2]
            end = index + 1
            while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > label[0]):
                end += 1
            if not value:
                value = "\n".join(lines[index + 1:end]).strip()
                if value and not any(re.sub(r"^\s*(?:-|\d+\.)(?:\s|$)", "", child).strip() for child in lines[index + 1:end]):
                    value = ""
            found.setdefault(label[1], []).append(value)
    gaps = []
    for name in labels:
        values_ = found.get(name)
        if not values_ or not any(values_):
            gaps.append(f"{where} > {name}")
        elif name not in FREE_LABELS and any(PLACEHOLDER.search(v) for v in values_):
            gaps.append(f"{where} > {name}: 자리표시자가 남아 있습니다")
    return gaps


# 템플릿 본문(template)과 응답 본문(body)을 구간 단위로 대조한다. top이 있으면 템플릿의 첫 제목은 그 패턴의 응답 제목과 대응하는 템플릿 제목이다.
# 번호 자리표시자 제목은 같은 수준에서 같은 형태의 응답 제목마다, 목록 항목은 같은 들여쓰기의 같은 형태 줄마다 검사한다.
def block_gaps(template_body: str, body: str, top: re.Pattern | None = None) -> list[str]:
    template = split_sections(re.sub(r"<!--.*?-->", "", template_body, flags=re.S))
    response = split_sections(body)
    gaps = []
    for position, (level, title, lines) in enumerate(template):
        groups, labels = template_groups(lines)
        repeated = (top is None or position > 0) and PLACEHOLDER.search(title)
        if repeated:
            pattern = re.compile(shape(title) + "$")
            matched = [(t, l) for lv, t, l in response if lv == level and pattern.match(t)]
            if not matched:
                # 템플릿의 자리표시자 제목은 번호와 이름 칸을 뺀 블록 이름만 알린다.
                gaps.append(f"`{' '.join(re.sub(r'<[^<>]*>[.]?', '', title).split())}` 블록이 없습니다")
        elif top is not None and position == 0:
            matched = [(t, l) for lv, t, l in response if top.fullmatch(t)]
        elif top is None and position == 0:
            continue
        else:
            matched = [(t, l) for lv, t, l in response if t == title]
            # 템플릿 전체 대조(top 없음)에서는 응답에 없는 절도 누락이다. top이 있는 템플릿은 제목 누락 검사가 맡는다.
            if top is None and not matched:
                gaps.append(f"`{title}` 절이 없습니다")
        for name, inner in matched:
            if repeated and PLACEHOLDER.search(name):
                gaps.append(f"{name} 제목에 자리표시자가 남아 있습니다")
            gaps += label_gaps(inner, labels, name)
            for indent, bullet, text, subs in groups:
                pattern = shape(text)
                start = re.compile(rf"^ {{{indent}}}{r'-' if bullet == '-' else r'\d+\.'}\s+{pattern}$")
                for number, line in enumerate(inner):
                    if not start.match(line):
                        continue
                    end = number + 1
                    while end < len(inner) and (not inner[end].strip() or len(inner[end]) - len(inner[end].lstrip()) > indent):
                        end += 1
                    gaps += label_gaps(inner[number + 1:end], subs, f"{name} > {line.strip()[:30]}")
    return gaps


# 템플릿 줄 중 `(출처: …)` 칸이 있는 항목의 응답 줄이 실재하는 출처를 갖췄는지 검사한다.
# 값이 `없음`이면 출처를 요구하지 않고, 템플릿 칸이 `<URL>`뿐이면 URL만 허용한다.
def source_gaps(body: str, form: str, root: Path) -> list[str]:
    gaps = []
    for line in re.sub(r"<!--.*?-->", "", template_text(form), flags=re.S).splitlines():
        label, tag = label_of(line), re.search(r"\(출처: ([^)]*)\)\s*$", line)
        if not label or not tag or label[1] in SOURCED_LINES:
            continue
        url_only = tag[1].strip() == "<URL>"
        for found in re.finditer(rf"(?m)^\s*[-*]\s+{re.escape(label[1])}:[ \t]*(.*)$", body):
            value = found[1].strip()
            if value.split(" (출처")[0].strip() == "없음":
                continue
            mark = SOURCE_TAIL.search(value)
            if not mark:
                gaps.append(f"{label[1]} 출처 필요")
                continue
            reason = next((r for s in re.split(r",\s*", mark[1]) if (r := source_gap(s, root, url_only))), None)
            if reason:
                gaps.append(f"{label[1]}: {reason}")
    return gaps
