"""응답과 보고의 본문에서 공용 템플릿의 누락 항목과 출처 오류를 검사한다."""
from __future__ import annotations

import re
from pathlib import Path

from sub_docs import section, template_text, titles, without_guide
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
    own = [t for t in titles(template) if "<" not in t and not re.fullmatch(heading, t)]
    labels = list(dict.fromkeys(re.findall(r"(?m)^\s*- ([^:\n<`|]+):", template)))

    # 제목은 본문이 있어야 하고, 항목은 값이 있는 줄이 하나 이상이어야 한다.
    source = raw or body
    ok = lambda t: filled(section(source, t)) or (t in NONE_TITLES and section(source, t).strip().rstrip(".") == "없음")
    missing = [t for t in own if t not in titles(source) or not ok(t)]
    missing += [l for l in labels if not re.search(rf"(?m)^\s*- {re.escape(l)}:\s*\S", body)]
    # 동적 테스트 항목명은 동적 라벨이므로 해당 절의 최상위 목록 줄로 확인한다.
    if form == "common-measure" and not re.search(
            r"(?m)^- [^\s:<>\n][^:<>\n]*:[ \t]+구현안 [^\s<>.]+\.[ \t]+[^\s<>]",
            re.split(r"(?m)^#{1,6} ", section(body, "동적 테스트 항목"), maxsplit=1)[0]):
        missing.append("동적 테스트 항목의 항목명과 구현안")
    return invalid + missing + [g for g in block_gaps(template, body, re.compile(heading)) if g not in missing]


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


FENCE = re.compile(r"^\s*(```|~~~)")
FORM_HEADINGS = {"common-stop": "중단 판정 요청", "common-measure": "동적 테스트 승인 요청"}
NONE_TITLES = ("구조 변경", "기존 설계", "기존 흐름", "제외한 안")
SOURCED_LINES = ("장점", "단점", "한계", "잠재 위험")
SOURCE_TAIL = re.compile(r"\(출처: ([^)]*)\)\s*$")
FILE_SOURCE = re.compile(r"^([^\s:]+):(\d+)(?:-(\d+))?$")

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
