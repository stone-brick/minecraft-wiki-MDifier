"""归一化 Pandoc/模板输出中的块级原始 HTML，同时保护代码示例。

仅处理平衡的块级 ``table``/``figure`` 以及布局包装 ``div``/``section``。
行内 ``br``/``code``/``sup`` 等由 Markdown 表格或模板有意生成，保持原样。
"""

from __future__ import annotations

import re
from urllib.parse import quote

from bs4 import BeautifulSoup

from minecraft_wiki_mdifier.rendering.html_extraction import TemplateHtmlParser
from minecraft_wiki_mdifier.rendering.markdown_layout import code_ranges, inside_code
from minecraft_wiki_mdifier.rendering.markdown_utils import render_markdown_table
from minecraft_wiki_mdifier.wiki import LANG_CONFIG


def _replace_tag_elements(text: str, tag: str, renderer) -> str:
    """按平衡标签替换代码区外的块级元素；支持同名嵌套。"""
    token_pattern = re.compile(rf"<(/?){tag}\b[^>]*>", re.IGNORECASE)
    protected = code_ranges(text)
    output: list[str] = []
    cursor = 0
    depth = 0
    start = None
    for match in token_pattern.finditer(text):
        # 已进入某个原始 HTML 元素后，内部的 ``` 是单元格内容，不再当作
        # Markdown 围栏；必须继续数到该元素真正的结束标签。
        if depth == 0 and inside_code(match.start(), protected):
            continue
        if not match.group(1):
            if depth == 0:
                start = match.start()
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0 and start is not None:
                replacement = renderer(text[start : match.end()])
                output.append(text[cursor:start])
                output.append(replacement)
                cursor = match.end()
                start = None
    output.append(text[cursor:])
    return "".join(output)


def _image_url(src: str, lang: str) -> str:
    if src.startswith(("http://", "https://", "//")):
        return src
    base = str(LANG_CONFIG[lang]["static_base"]).rstrip("/")
    if src.startswith("/"):
        return base + src
    return f"{base}/images/{quote(src, safe='/%:?=&+#')}"


def _render_table(raw_html: str, lang: str, parser: TemplateHtmlParser) -> str:
    soup = BeautifulSoup(raw_html, "html.parser")
    table = soup.find("table")
    if table is None:
        return raw_html
    parsed_table = parser.parse_table_rich(table, "table", scope=soup)
    if not parsed_table.rows:
        caption = table.find("caption")
        return f"\n\n{caption.get_text(' ', strip=True)}\n\n" if caption else ""
    rendered = render_markdown_table(parsed_table.rows, parsed_table.footnotes)
    caption = table.find("caption")
    if caption:
        caption_text = caption.get_text(" ", strip=True)
        if caption_text:
            rendered = f"**{caption_text}**\n\n{rendered}"
    return f"\n\n{rendered}\n\n"


def _render_figure(raw_html: str, lang: str) -> str:
    soup = BeautifulSoup(raw_html, "html.parser")
    figure = soup.find("figure") or soup
    img = figure.find("img")
    caption = figure.find("figcaption")
    caption_text = caption.get_text(" ", strip=True) if caption else ""
    if img is None:
        return f"\n\n{caption_text}\n\n" if caption_text else ""
    src = str(img.get("src") or "").strip()
    if not src:
        return f"\n\n{caption_text}\n\n" if caption_text else ""
    alt = caption_text or str(img.get("alt") or img.get("title") or "image")
    alt = alt.replace("[", r"\[").replace("]", r"\]")
    return f"\n\n![{alt}]({_image_url(src, lang)})\n\n"


def _remove_layout_tags(text: str) -> str:
    protected = code_ranges(text)
    pattern = re.compile(r"</?(?:div|section)\b[^>]*>", re.IGNORECASE)
    return pattern.sub(
        lambda match: match.group(0) if inside_code(match.start(), protected) else "", text
    )


def normalize_raw_html(markdown: str, lang: str, parser: TemplateHtmlParser) -> str:
    """把块级原始 HTML 转成 Markdown；保留代码区与行内标签。"""
    rendered = _replace_tag_elements(
        markdown, "table", lambda raw: _render_table(raw, lang, parser)
    )
    rendered = _replace_tag_elements(rendered, "figure", lambda raw: _render_figure(raw, lang))
    rendered = _remove_layout_tags(rendered)
    return rendered
