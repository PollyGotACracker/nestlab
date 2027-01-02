"""Markdown 링크가 가리키는 파일과 제목이 있는지 확인한다."""
from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import unquote

from .sub_config import paths

# 본문에서 제외할 코드와 HTML 주석
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1", re.S | re.M)
INLINE_CODE = re.compile(r"`[^`\n]*`")
COMMENT = re.compile(r"<!--.*?-->", re.S)
# 링크의 주소와 제목. 주소는 `<주소>` 형식과 한 단계 괄호를 포함한다.
ADDRESS = r"(<[^<>\n]+>|(?:[^()\s<]|\([^()\s]*\))+)(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\)))?\s*"
LINK = re.compile(rf"\]\(\s*{ADDRESS}\)")
# `[이름]: 주소` 형식의 참조 정의. 각주는 제외한다.
DEFINITION = re.compile(rf"^ {{0,3}}\[(?!\^)[^\]\n]+\]:\s*{ADDRESS}$")
EXTERNAL = re.compile(r"[A-Za-z][\w+.-]+:|//")
# 문서 첫머리의 메타데이터, `#` 제목과 다음 줄의 `===`, `---`로 표시한 제목, HTML 앵커
FRONTMATTER = re.compile(r"\A---\n.*?^---$", re.S | re.M)
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$|^ {0,3}(?![-*+][ \t]|\d+[.)][ \t]|[>|#])(\S.*?)[ \t]*\n {0,3}(?:=+|-+)[ \t]*$", re.M)
HTML_ANCHOR = re.compile(r"<[A-Za-z][^<>]*?\s(?:id|name)=[\"']([^\"'<>]+)")


# 코드 블록, HTML 주석과 인라인 코드를 같은 줄 수의 빈 내용으로 바꾼다. keep_inline이면 인라인 코드의 글자를 남긴다.
def without_code(text: str, keep_inline: bool = False) -> str:
    text = FENCE.sub(lambda m: "\n" * m[0].count("\n"), text)
    text = INLINE_CODE.sub(lambda m: re.sub(r"[<>]", "", m[0]) if keep_inline else "", text)
    return COMMENT.sub(lambda m: "\n" * m[0].count("\n"), text)


# 문서의 HTML 앵커와 제목의 GitHub 앵커 집합을 반환한다. 같은 제목은 -1, -2를 붙인 앵커도 넣는다.
def anchors(text: str) -> set[str]:
    text = without_code(FRONTMATTER.sub("", text), keep_inline=True)
    out, seen = {name.lower() for name in HTML_ANCHOR.findall(text)}, {}
    for titles in HEADING.findall(text):
        title = re.sub(r"\[([^\[\]]*)\]\([^()]*\)|<[^<>]+>", r"\1", "".join(titles))
        slug = re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")
        out.add(f"{slug}-{seen[slug]}" if slug in seen else slug)
        seen[slug] = seen.get(slug, 0) + 1
    return out


# 문서의 상대 링크 중 대상 파일이 없거나 대상 제목이 없는 (행 번호, 링크) 목록을 반환한다. only가 있으면 그 파일을 가리키는 링크만 본다.
def broken_links(path: Path, only: set[Path] | None = None) -> list[tuple[int, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    out = []
    for n, line in enumerate(without_code(text).splitlines(), 1):
        for address in LINK.findall(line) + DEFINITION.findall(line):
            target = unquote(address.strip("<>"))
            # 외부 주소와 `<경로>` 같은 템플릿 자리표시자는 제외한다.
            if EXTERNAL.match(target) or address.startswith("<") and not re.search(r"[.#/]", target):
                continue
            file, _, anchor = target.partition("#")
            dest = (path.parent / file).resolve() if file else path.resolve()
            if paths.LOG_DIR.name in map(os.path.normcase, dest.parts):
                continue
            if only is not None and dest not in only:
                continue
            if not dest.exists():
                out.append((n, target))
            elif anchor and dest.suffix.lower() == ".md" and anchor.lower() not in anchors(dest.read_text(encoding="utf-8", errors="replace")):
                out.append((n, target))
    return out
