"""Markdown 输出共享工具：URL、模板表格、MediaWiki 残留清理。"""

import re
from urllib.parse import unquote


def render_markdown_table(table: list[list[str]]) -> str:
    """把不齐的矩形/锯齿表格补齐为合法 GFM 表格。"""
    if not table or not any(table):
        return ""
    width = max(len(row) for row in table)
    normalized = [
        [str(cell) if cell is not None else "" for cell in row] + [""] * (width - len(row))
        for row in table
    ]

    def format_cell(cell: str) -> str:
        return str(cell).replace("\n", "<br/>").replace("|", "\\|")

    lines = ["| " + " | ".join(format_cell(cell) for cell in row) + " |" for row in normalized]
    lines.insert(1, "| " + " | ".join(["---"] * width) + " |")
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
