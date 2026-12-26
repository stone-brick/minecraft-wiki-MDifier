"""Markdown 输出共享工具：URL、模板表格、MediaWiki 残留清理。"""

import re
from urllib.parse import unquote


def resolve_language_markup(text: str, lang: str) -> str:
    """解析简单的 ``-{zh-cn:A;zh-tw:B}-`` 语言转换标记并去掉空标记。"""
    pattern = re.compile(r"-\{([^{}]*)\}-")
    preferred = "zh-cn" if lang == "zh" else lang

    def replace(match: re.Match) -> str:
        body = match.group(1).strip()
        if not body:
            return ""
        pairs: list[tuple[str, str]] = []
        for part in body.split(";"):
            if ":" in part:
                code, value = part.split(":", 1)
                pairs.append((code.strip().lower(), value))
        for candidate in (preferred, "zh-cn", "zh-hans", "zh"):
            for code, value in pairs:
                if code == candidate:
                    return value
        return pairs[0][1] if pairs else body

    return pattern.sub(replace, text)


def format_footnote_definitions(footnotes: list[tuple[str, str]] | None) -> str:
    if not footnotes:
        return ""
    definitions: list[str] = []
    for label, text in footnotes:
        definition = re.sub(r"\s*\n\s*", " ", str(text)).strip()
        definitions.append(f"[^{label}]: {definition}")
    return "\n".join(definitions)


def render_markdown_table(
    table: list[list[str]], footnotes: list[tuple[str, str]] | None = None
) -> str:
    """把不齐的矩形/锯齿表格补齐为合法 GFM 表格，并在表后输出脚注定义。"""
    if not table or not any(table):
        return ""
    width = max(len(row) for row in table)
    normalized = [
        [str(cell) if cell is not None else "" for cell in row] + [""] * (width - len(row))
        for row in table
    ]

    def format_cell(cell: str) -> str:
        return str(cell).replace("\r\n", "\n").replace("\n", "<br/>").replace("|", "\\|")

    lines = ["| " + " | ".join(format_cell(cell) for cell in row) + " |" for row in normalized]
    lines.insert(1, "| " + " | ".join(["---"] * width) + " |")
    if footnotes:
        lines.append("")
        lines.append(format_footnote_definitions(footnotes))
    return "\n".join(lines)


def rewrite_wiki_urls(rendered: str, static_base: str) -> str:
    """补全相对 wiki URL，保留已有绝对/协议相对 URL 和 ASCII 百分号编码。"""
    for prefix in ("/images/", "/w/"):
        rendered = re.sub(
            rf"(?<![\w:/]){re.escape(prefix)}",
            f"{static_base}{prefix}",
            rendered,
        )
    # 只解码非 ASCII 的 UTF-8 百分号序列，保留 %20/%28 等 URL 语法字符。
    return re.sub(
        r"(?:%[89A-Fa-f][0-9A-Fa-f])+",
        lambda match: unquote(match.group(0)),
        rendered,
    )


def strip_mediawiki_syntax(text: str) -> str:
    """
    清理 Pandoc 直接输出的 MediaWiki 残留语法：
    - {.wikilink} 属性
    - [text](url "title") 中的 title 悬浮提示
    - [[File:]] [[Category:]] [[|]]
    - 剩余的 [{=mediawiki}] 标记
    """
    # 清理 {.classname} 和 {#idname} 后缀（MediaWiki 元素属性语法）
    text = re.sub(r"\{[.#][^{}]*\}", "", text)
    # 清理 title 属性：![](url "title") → ![](url)，[](url "title") → [](url)
    text = re.sub(r'(!?\[.*?\]\([^)]*)\s+"[^"]*"\)', r"\1)", text)
    # 清理 [[File:]] [[Category:]]
    text = re.sub(r"\[\[File:.*?\]\]", "", text)
    text = re.sub(r"\[\[Category:.*?\]\]", "", text)
    # 清理 [[|]] 格式的管道链接
    text = re.sub(r"\[\[([^\]|]+?)\|([^\]]*?)\]\]", r"[\2](\1)", text)
    # 清理空的 [](/)
    text = re.sub(r"!\[\]\(\)", "", text)
    # 清理 mediawiki 标记残留
    text = re.sub(r"`\{=mediawiki\}`", "", text)
    # 简化 interwiki 链接：[cs:Title](cs:Title) → [cs:Title]
    # 简化 interwiki 链接并补全为完整 URL
    # [cs:Železný ingot](cs:Železný_ingot) → [cs:Železný ingot](https://cs.minecraft.wiki/Železný_ingot)
    text = re.sub(
        r"\[([a-z]{2,3}):([^\]]+)\]\([a-z]{2,3}:([^\)]+)\)",
        lambda m: f"[{m.group(1)}:{m.group(2)}](https://{m.group(1)}.minecraft.wiki/{m.group(3)})",
        text,
    )
    return text
