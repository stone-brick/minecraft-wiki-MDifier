"""最终 Markdown 布局归一化，保护 fenced/inline code 不参与清理。"""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

from minecraft_wiki_mdifier.rendering.markdown_utils import (
    resolve_language_markup,
    rewrite_wiki_urls,
)
from minecraft_wiki_mdifier.wiki import LANG_CONFIG, SITE_LANGS


def code_ranges(text: str) -> list[tuple[int, int]]:
    """返回 fenced code 与行内 code 在 text 中的字符区间。"""
    ranges: list[tuple[int, int]] = []
    start = None
    fence_marker = ""
    offset = 0
    for line in text.splitlines(keepends=True):
        stripped = line.lstrip()
        # 只识别真正的围栏行；原始 HTML 表格单元格内可能出现以 ``` 开头、
        # 后面紧跟 </p> 的代码内容，不能因此把整张表误判进 code range。
        match = re.fullmatch(r"(`{3,}|~{3,})[A-Za-z0-9_+.-]*\s*", stripped)
        if match:
            marker = match.group(1)
            if start is None:
                start = offset
                fence_marker = marker
            elif marker[0] == fence_marker[0] and len(marker) >= len(fence_marker):
                ranges.append((start, offset + len(line)))
                start = None
                fence_marker = ""
        offset += len(line)
    if start is not None:
        ranges.append((start, len(text)))
    for match in re.finditer(r"(`+)(?!`)([^\n]*?)(?<!`)\1(?!`)", text):
        if not inside_code(match.start(), ranges):
            ranges.append((match.start(), match.end()))
    return sorted(ranges)


def inside_code(position: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in ranges)


def _decode_non_ascii(value: str) -> str:
    return re.sub(
        r"(?:%[89A-Fa-f][0-9A-Fa-f])+",
        lambda match: unquote(match.group(0)),
        value,
    )


def _is_image_link(text: str, close_bracket: int) -> bool:
    depth = 0
    for index in range(close_bracket, -1, -1):
        if index > 0 and text[index - 1] == "\\":
            continue
        if text[index] == "]":
            depth += 1
        elif text[index] == "[":
            depth -= 1
            if depth == 0:
                return index > 0 and text[index - 1] == "!"
    return False


def _normalize_destination(destination: str, lang: str) -> str:
    if not destination or destination.startswith(("#", "mailto:", "tel:")):
        return destination
    candidate = f"https:{destination}" if destination.startswith("//") else destination
    parts = urlsplit(candidate)
    if parts.scheme.lower() in ("http", "https") and parts.hostname:
        host = parts.hostname.lower().rstrip(".")
        base_host = str(urlsplit(str(LANG_CONFIG[lang]["static_base"])).hostname or "").lower()
        if SITE_LANGS.get(host) == lang or host == base_host:
            for prefix in ("/w/", "/wiki/"):
                if parts.path.startswith(prefix):
                    relative = _decode_non_ascii(parts.path[len(prefix) :])
                    if parts.query:
                        relative += f"?{parts.query}"
                    if parts.fragment:
                        relative += f"#{parts.fragment}"
                    return relative
            return destination
        if destination.startswith("//"):
            return f"https:{destination}"
        return destination
    for prefix in ("/w/", "/wiki/"):
        if destination.startswith(prefix):
            return _decode_non_ascii(destination[len(prefix) :])
    return destination


def normalize_markdown_links(text: str, lang: str) -> str:
    """站内超链接用相对标题，站外 URL 保持绝对；图片 URL 不改动。"""
    replacements: list[tuple[int, int, str]] = []
    cursor = 0
    while True:
        marker = text.find("](", cursor)
        if marker < 0:
            break
        if marker > 0 and text[marker - 1] == "\\":
            cursor = marker + 2
            continue
        close_bracket = marker
        start = marker + 2
        depth = 1
        index = start
        while index < len(text) and depth:
            char = text[index]
            if char == "\\":
                index += 2
                continue
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            index += 1
        if depth:
            break
        cursor = index
        if _is_image_link(text, close_bracket):
            continue
        inner = text[start : index - 1]
        if not inner:
            continue
        wrap_angle = inner.startswith("<") and ">" in inner
        if wrap_angle:
            end = inner.index(">")
            destination = inner[1:end]
        else:
            match = re.search(r"\s", inner)
            end = match.start() if match else len(inner)
            destination = inner[:end]
        normalized = _normalize_destination(destination, lang)
        if normalized != destination:
            wrapped = f"<{normalized}>" if wrap_angle else normalized
            replacements.append(
                (start, start + len(destination) + (2 if wrap_angle else 0), wrapped)
            )
    for start, end, replacement in reversed(replacements):
        text = text[:start] + replacement + text[end:]
    return text


def _mask_code(markdown: str) -> tuple[str, list[tuple[str, str]]]:
    """把代码片段替换成不含换行的唯一 token，布局清理之后原样还原。"""
    text = markdown.replace("\r\n", "\n").replace("\r", "\n")
    ranges = code_ranges(text)
    output: list[str] = []
    blocks: list[tuple[str, str]] = []
    cursor = 0
    for index, (start, end) in enumerate(ranges):
        if start < cursor:
            continue
        block = text[start:end]
        # 让 fenced code 的结尾换行留在 token 外面：否则 `TOKEN\n正文`
        # 在还原成多行内容后会多出/粘连换行。
        trailing_newline = ""
        if end < len(text) and block.endswith("\n") and text[end - 1] == "\n":
            block = block[:-1]
            end -= 1
            trailing_newline = "\n"
        token = f"\x00MDIFIERCODE{index:04d}\x00"
        while token in text:
            token += "\x00"
        output.append(text[cursor:start])
        output.append(token)
        output.append(trailing_newline)
        blocks.append((token, block))
        cursor = end + len(trailing_newline)
    output.append(text[cursor:])
    return "".join(output), blocks


def _normalize_layout(masked: str, lang: str) -> str:
    text = resolve_language_markup(masked, lang)
    # 表格/HTML 提取出的站内图片路径先补全，随后普通超链接再转回相对标题。
    text = rewrite_wiki_urls(text, str(LANG_CONFIG[lang]["static_base"]))
    text = normalize_markdown_links(text, lang)

    # 同一引用可能出现在多张表中（标签由引用与文本确定）；只保留首个定义。
    seen_table_refs: set[str] = set()
    kept_lines: list[str] = []
    for line in text.split("\n"):
        match = re.match(r"^\[\^(table-ref-[^\]]+)\]:", line)
        if match:
            label = match.group(1)
            if label in seen_table_refs:
                continue
            seen_table_refs.add(label)
        kept_lines.append(line)
    text = "\n".join(kept_lines)

    lines = text.split("\n")
    cleaned: list[str] = []
    for line in lines:
        stripped = line.rstrip(" \t")
        # 行尾两个空格是 Markdown 硬换行；但标题、表格行、模板围栏和
        # 代码围栏的尾部空白没有硬换行语义，应全部去掉。
        is_block_line = bool(re.match(r"^\s*(?:#{1,6}\s|\||:::|```|~~~)", line))
        if line.endswith("  ") and not is_block_line:
            cleaned.append(stripped + "  ")
        else:
            cleaned.append(stripped)
    text = "\n".join(cleaned)

    # 只删除完全空的默认模板围栏，保留有内容的模板块。
    text = re.sub(
        r"(?m)^:::[^\n]*\S[^\n]*\n(?:[ \t]*\n)*^:::[ \t]*(?:\n|$)",
        "",
        text,
    )

    # 多个空行压缩成一个空行；保留行尾两个空格表示的 Markdown 硬换行。
    output: list[str] = []
    blank_run = 0
    for line in text.split("\n"):
        if not line.strip():
            blank_run += 1
            if blank_run <= 2 and output:
                output.append("")
        else:
            blank_run = 0
            output.append(line)
    text = "\n".join(output)
    # 相邻多组空行可能因删除空围栏产生，再压一次。
    text = re.sub(r"\n(?:[ \t]*\n){2,}", "\n\n", text)
    return text.strip("\n") + ("\n" if text.strip("\n") else "")


def normalize_markdown_layout(markdown: str, lang: str = "zh") -> str:
    """清理最终 Markdown 的布局噪声；代码块及硬换行保持不变。"""
    if not markdown:
        return ""
    masked, blocks = _mask_code(markdown)
    normalized = _normalize_layout(masked, lang)
    for token, block in blocks:
        normalized = normalized.replace(token, block)
    return normalized
