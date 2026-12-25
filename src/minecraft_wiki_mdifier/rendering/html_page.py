"""整页 MediaWiki 渲染 HTML 到 Markdown 的清洗管线。

用于中文非默认地区变体以及原始 HTML 降级结果；与 wikitext/Pandoc 模板展开链路分离。
"""

import re

from bs4 import BeautifulSoup, NavigableString
from markdownify import markdownify as md

from minecraft_wiki_mdifier.rendering.html_extraction import TemplateHtmlParser
from minecraft_wiki_mdifier.rendering.markdown_utils import (
    render_markdown_table,
    rewrite_wiki_urls,
    strip_mediawiki_syntax,
)
from minecraft_wiki_mdifier.wiki import LANG_CONFIG

_VARIANT_HTML_NOISE_SELECTORS = (
    "script",
    "style",
    "noscript",
    "link",
    "meta",
    ".mw-editsection",
    ".mw-indicators",
    ".mw-empty-elt",
    ".catlinks",
    ".printfooter",
    ".navbox",
    ".toc",
    ".mw-jump-link",
    "img",
    "figure",
    ".mw-file-description",
    ".mw-references-wrap",
    ".reflist",
    "sup.reference",
    ".noprint",
    "[hidden]",
)


def html_to_markdown(html: str, lang: str, parser: TemplateHtmlParser) -> str:
    """把 MediaWiki 已按 variant 渲染的整页 HTML 清洗为 Markdown。

    该路径用于中文非默认地区变体：raw wikitext 不经 LanguageConverter，
    因此必须从官方渲染结果读取已转换的正文、标题与模板。
    """
    soup = BeautifulSoup(html, "html.parser")
    root = soup.find(class_="mw-parser-output") or soup

    # mcui 已由 MediaWiki 渲染为 HTML；在这份 DOM 上复用结构化配方提取。
    for mcui in list(root.select(".mcui")):
        if getattr(mcui, "attrs", None) is None:
            continue
        text = parser.parse_mcui(mcui)
        if mcui.find_parent(["td", "th"]):
            # 表格中的行内 code 不能含裸 '|'；用全角竖线保留网格可读性。
            mcui.replace_with(NavigableString(text.replace("|", "│")))
        else:
            mcui.replace_with(NavigableString(f"\n\n```text\n{text}\n```\n\n"))

    for selector in _VARIANT_HTML_NOISE_SELECTORS:
        for node in list(root.select(selector)):
            if getattr(node, "attrs", None) is not None:
                node.decompose()
    for node in list(root.select("[style]")):
        if (
            getattr(node, "attrs", None) is not None
            and "display:none" in node.get("style", "").replace(" ", "").lower()
        ):
            node.decompose()
    for anchor in list(root.select("a")):
        if getattr(anchor, "attrs", None) is not None and not anchor.get_text(strip=True):
            anchor.decompose()

    # 通用 markdownify 对嵌套表/跨行列 HTML 表格不可靠；在 DOM 上复用已经
    # 过测试的矩形矩阵渲染器，再以占位符交给 markdownify。外层表先处理，
    # 嵌套表随外层一起展平，保证最终仍是合法 Markdown 表格。
    placeholders: dict[str, str] = {}
    for table_index, table in enumerate(list(root.find_all("table"))):
        if getattr(table, "attrs", None) is None:
            continue
        rows = parser.parse_table(table, "table")
        if not rows:
            table.decompose()
            continue
        token = f"MDIFIERHTMLTABLE{table_index}TOKEN"
        placeholders[token] = render_markdown_table(rows).strip()
        table.replace_with(NavigableString(f"\n\n{token}\n\n"))

    rendered = md(str(root), heading_style="atx", bullet_char="-")
    for token, table_markdown in placeholders.items():
        rendered = rendered.replace(token, table_markdown)
    static_base = LANG_CONFIG[lang]["static_base"]
    rendered = rewrite_wiki_urls(rendered, static_base)
    # 内部 wiki 链接使用与 wikitext 主路径一致的相对标题形式，避免重复站点前缀。
    rendered = rendered.replace(f"{static_base}/w/", "")
    rendered = strip_mediawiki_syntax(rendered)
    return re.sub(r"\n{3,}", "\n\n", rendered).strip() + "\n"
