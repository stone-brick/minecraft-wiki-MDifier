"""Pandoc wikitext 预处理与模板占位符展开编排。

具体模板语义渲染位于 rendering.template_renderers，整页 HTML 清洗位于 html_page。
"""

import re
from collections.abc import Callable

import pypandoc

from minecraft_wiki_mdifier.rendering.markdown_utils import strip_mediawiki_syntax
from minecraft_wiki_mdifier.rendering.template_context import (
    _INLINE_MODE,
    _UNRESOLVED_RECORDER,
    _WRAP_CONFIG,
    notify_unresolved,
)
from minecraft_wiki_mdifier.rendering.template_renderers import _render_template_to_markdown
from minecraft_wiki_mdifier.template_expander import TemplateExpander
from minecraft_wiki_mdifier.wiki import LANG_CONFIG

# =============================================================================
# 辅助函数
# =============================================================================


def _get_english_title(chinese_title: str, lang: str, session) -> str | None:
    """
    通过 langlinks API 获取页面的英文名称

    Args:
        chinese_title: 中文页面标题
        lang: 语言代码

    Returns:
        英文标题，或 None（查询失败时）
    """
    if lang != "zh":
        return None

    api_url = LANG_CONFIG["zh"]["api"]
    params = {
        "action": "query",
        "titles": chinese_title,
        "prop": "langlinks",
        "lllang": "en",
        "format": "json",
    }
    try:
        resp = session.post(api_url, data=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        pages = data.get("query", {}).get("pages", {})
        for page in pages.values():
            langlinks = page.get("langlinks", [])
            for link in langlinks:
                if link.get("lang") == "en":
                    return link.get("*")
    except Exception:
        pass
    return None


def _has_table_data(expanded: dict) -> bool:
    """检测展开结果是否包含实际表格数据（而非只有表头）"""
    # 检查 HTML 中是否有 <td> 元素（数据单元格）来判断是否有真实数据
    html = expanded.get("html", "")
    if html and "<td" in html:
        return True
    # 回退：检查 table 是否有足够多行
    table = expanded.get("table", [])
    if table and len(table) > 2:
        return True
    return False


# =============================================================================
# 正则
# =============================================================================

# 匹配 ```{=mediawiki} 块（模板残留）
_MEDIAWIKI_BLOCK_PATTERN = re.compile(
    r"```\{=mediawiki\}\s*(.*?)\s*```",
    re.DOTALL,
)

# 匹配内联模板 `{{...}}`{=mediawiki}
_MEDIAWIKI_INLINE_PATTERN = re.compile(
    r"`(\{\{.*?\}\})`\{=mediawiki\}",
    re.DOTALL,
)


def _find_inline_template_spans(text: str) -> list[tuple[int, int]]:
    """找出一行内最外层 {{…}} 的范围（含嵌套模板）。"""
    spans: list[tuple[int, int]] = []
    index = 0
    while index < len(text) - 1:
        if text[index : index + 2] != "{{":
            index += 1
            continue
        depth = 1
        cursor = index + 2
        while cursor < len(text) - 1 and depth:
            if text[cursor : cursor + 2] == "{{":
                depth += 1
                cursor += 2
            elif text[cursor : cursor + 2] == "}}":
                depth -= 1
                cursor += 2
            else:
                cursor += 1
        if depth:
            break
        spans.append((index, cursor))
        index = cursor
    return spans


def _split_template_arguments(template_call: str) -> list[str]:
    """按顶层 ``|`` 切分模板；嵌套模板和内部链接里的竖线不切。"""
    inner = template_call[2:-2]
    parts: list[str] = []
    start = 0
    depth = 0
    cursor = 0
    while cursor < len(inner):
        if inner[cursor : cursor + 2] in ("{{", "[["):
            depth += 1
            cursor += 2
        elif inner[cursor : cursor + 2] in ("}}", "]]"):
            depth = max(0, depth - 1)
            cursor += 2
        elif inner[cursor] == "|" and depth == 0:
            parts.append(inner[start:cursor])
            start = cursor + 1
            cursor += 1
        else:
            cursor += 1
    parts.append(inner[start:])
    return parts


def _wikitext_protected_ranges(wikitext: str) -> list[tuple[int, int]]:
    """代码、注释和 nowiki 等不应展开模板的区域。"""
    pattern = re.compile(
        r"<!--.*?-->|<nowiki\b[^>]*>.*?</nowiki>|<pre\b[^>]*>.*?</pre>|"
        r"<code\b[^>]*>.*?</code>|<syntaxhighlight\b[^>]*>.*?</syntaxhighlight>",
        re.DOTALL | re.IGNORECASE,
    )
    return [(match.start(), match.end()) for match in pattern.finditer(wikitext)]


def _inside_ranges(position: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in ranges)


def _replace_magic_templates(wikitext: str) -> str:
    """在进 Pandoc 前精确替换不生成 HTML 的魔术模板。"""
    protected = _wikitext_protected_ranges(wikitext)
    pattern = re.compile(r"\{\{\s*(!|=|\\?'|-)\s*\}\}")

    def replace(match: re.Match) -> str:
        if _inside_ranges(match.start(), protected):
            return match.group(0)
        name = match.group(1).strip()
        if name == "-":
            return ""
        if name in ("'", "\\'"):
            return "'"
        if name == "!":
            return "|"
        return name

    return pattern.sub(replace, wikitext)


def _repair_table_openings(wikitext: str) -> str:
    """补全历史页面中缺少结束引号的表格起始行（Pandoc 比 MediaWiki 严格）。"""
    output: list[str] = []
    for raw_line in wikitext.splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        ending = raw_line[len(line) :]
        if line.lstrip().startswith("{|") and line.count('"') % 2:
            line += '"'
        output.append(line + ending)
    return "".join(output)


def _table_regions(wikitext: str) -> list[tuple[int, int]]:
    """返回成对 ``{|`` … ``|}`` 表格区域的字符区间（支持嵌套）。"""
    stack: list[int] = []
    regions: list[tuple[int, int]] = []
    offset = 0
    for raw_line in wikitext.splitlines(keepends=True):
        stripped = raw_line.lstrip()
        if stripped.startswith("{|"):
            stack.append(offset)
        if stripped.startswith("|}") and stack:
            start = stack.pop()
            if not stack:
                regions.append((start, offset + len(raw_line)))
        offset += len(raw_line)
    return regions


def _expand_row_templates(
    wikitext: str, expander: TemplateExpander, page_title: str, lang: str = "zh"
) -> str:
    """把表格区域中位于行首的整行模板批量展开成 wikitext 行。"""
    regions = _table_regions(wikitext)
    protected = _wikitext_protected_ranges(wikitext)
    candidates: list[tuple[int, int, str]] = []
    for start, end in _find_inline_template_spans(wikitext):
        if not _inside_ranges(start, regions) or _inside_ranges(start, protected):
            continue
        line_start = wikitext.rfind("\n", 0, start) + 1
        if wikitext[line_start:start].strip():
            continue
        candidates.append((start, end, wikitext[start:end]))
    if not candidates:
        return wikitext
    try:
        expanded = expander.expand_wikitext_batch([call for _, _, call in candidates], page_title)
    except Exception:
        return wikitext
    for start, end, call in reversed(candidates):
        replacement = expanded.get(call)
        if replacement is not None:
            wikitext = (
                wikitext[:start] + _resolve_language_markup(replacement, lang) + wikitext[end:]
            )
    return wikitext


def _resolve_language_markup(wikitext: str, lang: str) -> str:
    """解析 expandtemplates 返回的简单语言转换标记，去掉空转换标记。"""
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

    return pattern.sub(replace, wikitext)


def _unwrap_tc_templates(wikitext: str) -> str:
    """把表格单元格中的 {{tc|class|content}} 还原成原生单元格内容。

    ``tc`` 展开为单元格属性 + ``|`` + 内容；Pandoc 无法解析这种“属性后跟模板”
    的 MediaWiki 写法，但属性本身只是颜色/排序样式，保留其中的内容即可。
    """
    lines = wikitext.splitlines(keepends=True)
    output: list[str] = []
    table_depth = 0
    for raw_line in lines:
        line = raw_line.rstrip("\r\n")
        ending = raw_line[len(line) :]
        stripped = line.lstrip()
        if stripped.startswith("{|"):
            table_depth += 1
            output.append(raw_line)
            continue
        if table_depth > 0 and stripped[:1] in ("|", "!") and "{{" in line:
            spans = _find_inline_template_spans(line)
            for start, end in reversed(spans):
                arguments = _split_template_arguments(line[start:end])
                if not arguments or arguments[0].strip().lower() != "tc":
                    continue
                content = arguments[-1] if len(arguments) > 1 else ""
                prefix = line[:start]
                after_marker = prefix.lstrip()[1:].strip()
                separator = "| " if after_marker else ""
                line = line[:start] + separator + content + line[end:]
            raw_line = line + ending
        output.append(raw_line)
        if stripped.startswith("|}"):
            table_depth = max(0, table_depth - 1)
    return "".join(output)


def _protect_table_templates(wikitext: str) -> tuple[str, dict[str, str]]:
    """用安全占位符保护表格内的模板（含跨行模板），避免丢弃或解析失败。"""
    regions = _table_regions(wikitext)
    protected = _wikitext_protected_ranges(wikitext)
    placeholders: dict[str, str] = {}
    for start, end in reversed(_find_inline_template_spans(wikitext)):
        if not _inside_ranges(start, regions) or _inside_ranges(start, protected):
            continue
        line_start = wikitext.rfind("\n", 0, start) + 1
        if not wikitext[line_start:start].strip():
            # 行首模板应生成整行；若 expandtemplates 失败而残留，不能塞进单元格 token。
            continue
        token = f"MDIFIERCELLTEMPLATE{len(placeholders):04d}TOKEN"
        placeholders[token] = wikitext[start:end]
        # 两侧留空格，避免与紧邻的 [[wiki link]] 合并。
        wikitext = wikitext[:start] + f" {token} " + wikitext[end:]
    return wikitext, placeholders


def _restore_table_templates(
    text: str,
    placeholders: dict[str, str],
    expander: TemplateExpander,
    page_title: str,
    lang: str,
) -> str:
    """渲染占位模板并写回 Pandoc 输出（保持 inline，不插块级标记）。"""
    for token, template_call in placeholders.items():
        try:
            expanded = expander.expand(template_call, page_title)
            expanded_text = expanded.get("text", "")
            if expanded_text.startswith("[[:Template:") and expanded_text.endswith("]]"):
                notify_unresolved(template_call)
                rendered = template_call
            else:
                inline_token = _INLINE_MODE.set(True)
                try:
                    rendered = _render_template_to_markdown(expanded, lang).strip()
                finally:
                    _INLINE_MODE.reset(inline_token)
        except Exception:
            notify_unresolved(template_call)
            rendered = template_call
        text = text.replace(token, rendered)
    return text


def _protect_block_templates(wikitext: str) -> tuple[str, dict[str, str]]:
    """保护表格外独占行起始的顶层模板。

    Pandoc 会把含有行首嵌套模板（如 ``{{#if:…}}``）的大 Infobox 截断成多个
    raw block，也会漏掉 ``{{/ED}}`` 这类以符号开头的模板名；先整体占位，
    再由现有模板渲染器一次性渲染。
    """
    regions = _table_regions(wikitext)
    protected = _wikitext_protected_ranges(wikitext)
    placeholders: dict[str, str] = {}
    for start, end in reversed(_find_inline_template_spans(wikitext)):
        if _inside_ranges(start, regions) or _inside_ranges(start, protected):
            continue
        call = wikitext[start:end]
        line_start = wikitext.rfind("\n", 0, start) + 1
        if wikitext[line_start:start].strip():
            continue
        token = f"MDIFIERBLOCKTEMPLATE{len(placeholders):04d}TOKEN"
        placeholders[token] = call
        wikitext = wikitext[:start] + f"\n\n{token}\n\n" + wikitext[end:]
    return wikitext, placeholders


def _restore_block_templates(
    text: str,
    placeholders: dict[str, str],
    expander: TemplateExpander,
    page_title: str,
    lang: str,
) -> str:
    for token, template_call in placeholders.items():
        try:
            expanded = expander.expand(template_call, page_title)
            expanded_text = expanded.get("text", "")
            if expanded_text.startswith("[[:Template:") and expanded_text.endswith("]]"):
                notify_unresolved(template_call)
                rendered = template_call
            else:
                rendered = _render_template_to_markdown(expanded, lang)
        except Exception:
            notify_unresolved(template_call)
            rendered = template_call
        text = text.replace(token, f"\n\n{rendered}\n\n")
    return text


# =============================================================================
# 注册表（来自 v0.1.3 converter.py）
# =============================================================================

# =============================================================================
# 入口
# =============================================================================


def wikitext_to_format(
    wikitext: str,
    expander: TemplateExpander,
    page_title: str,
    output_format: str,
    lang: str = "zh",
    *,
    marker_open: str = ":::{name}\n",
    marker_close: str = "\n:::\n",
    on_unresolved: Callable[[str], None] | None = None,
) -> str:
    """
    将 WikiText 转换为指定格式

    Args:
        wikitext: Wiki 文本
        expander: TemplateExpander 实例
        page_title: 页面标题（用于模板展开）
        output_format: Pandoc Markdown writer，例如 commonmark_x / gfm
        lang: 语言代码
        marker_open/marker_close: 块级模板标记模板，{name} 会替换为模板名；
            两者为空字符串时禁用标记
        on_unresolved: 模板展开/渲染失败时的回调，参数为模板名

    Returns:
        转换后的字符串
    """
    wrap_token = _WRAP_CONFIG.set((marker_open, marker_close))
    unresolved_token = _UNRESOLVED_RECORDER.set(on_unresolved)
    try:
        # pypandoc 预处理：raw_attribute 保留无法处理的模板为 {=mediawiki} 块。
        # 表格单元格中的模板先改成安全占位符：Pandoc 会静默丢弃它们，且
        # {{tc|…}} 生成“属性 | 内容”的写法会直接触发解析错误。
        prepared_wikitext = _repair_table_openings(_replace_magic_templates(wikitext))
        prepared_wikitext = _expand_row_templates(prepared_wikitext, expander, page_title, lang)
        prepared_wikitext = _unwrap_tc_templates(prepared_wikitext)
        prepared_wikitext, table_templates = _protect_table_templates(prepared_wikitext)
        prepared_wikitext, block_templates = _protect_block_templates(prepared_wikitext)
        result = pypandoc.convert_text(
            prepared_wikitext,
            f"{output_format}+raw_attribute",
            format="mediawiki",
        )
        result = _restore_table_templates(result, table_templates, expander, page_title, lang)
        result = _restore_block_templates(result, block_templates, expander, page_title, lang)
        # 替换 {=mediawiki} 块为渲染后的 Markdown
        return _replace_mediawiki_blocks(result, expander, page_title, lang)
    finally:
        _UNRESOLVED_RECORDER.reset(unresolved_token)
        _WRAP_CONFIG.reset(wrap_token)


# =============================================================================
# 模板块替换
# =============================================================================


def _replace_mediawiki_blocks(
    text: str,
    expander: TemplateExpander,
    page_title: str,
    lang: str,
) -> str:
    """替换文本中的 {=mediawiki} 块（块级和内联）为展开后的模板内容"""

    def block_replacer(match: re.Match) -> str:
        template_content = match.group(1).strip()
        if not template_content:
            return ""
        embedded = _is_embedded_raw_block(match)

        def render_result(result: dict) -> str:
            if not embedded:
                return _render_template_to_markdown(result, lang)
            # Pandoc 会把列表项里的行内模板提升成 raw block；它虽占据整段
            # fence，却仍嵌在 "- " 等行内容器中，不能插入块级模板围栏。
            token = _INLINE_MODE.set(True)
            try:
                return _render_template_to_markdown(result, lang).strip()
            finally:
                _INLINE_MODE.reset(token)

        try:
            expanded = expander.expand(template_content, page_title)
            expanded_text = expanded.get("text", "")
            if expanded_text.startswith("[[:Template:") and expanded_text.endswith("]]"):
                notify_unresolved(template_content)
                return match.group(0)

            # Trade uses 空表格修复：尝试注入英文参数重试
            tmpl_name = expanded.get("template_name", "").lower()
            if tmpl_name == "trade uses" and not _has_table_data(expanded):
                english_name = _get_english_title(page_title, lang, expander.session)
                if english_name:
                    retried = expander.expand(f"{{{{Trade uses|{english_name}}}}}", page_title)
                    if _has_table_data(retried):
                        return render_result(retried)

            return render_result(expanded)
        except Exception:
            notify_unresolved(template_content)
            return match.group(0)

    def inline_replacer(match: re.Match) -> str:
        template_content = match.group(1).strip()
        if not template_content:
            return match.group(0)
        token = _INLINE_MODE.set(True)
        try:
            expanded = expander.expand(template_content, page_title)
            expanded_text = expanded.get("text", "")
            if expanded_text.startswith("[[:Template:") and expanded_text.endswith("]]"):
                notify_unresolved(template_content)
                return match.group(0)

            # Trade uses 空表格修复（内联模板同理）
            tmpl_name = expanded.get("template_name", "").lower()
            if tmpl_name == "trade uses" and not _has_table_data(expanded):
                english_name = _get_english_title(page_title, lang, expander.session)
                if english_name:
                    retried = expander.expand(f"{{{{Trade uses|{english_name}}}}}", page_title)
                    if _has_table_data(retried):
                        return _render_template_to_markdown(retried, lang).strip()

            return _render_template_to_markdown(expanded, lang).strip()
        except Exception:
            notify_unresolved(template_content)
            return match.group(0)
        finally:
            _INLINE_MODE.reset(token)

    # 先替换块级模板
    text = _MEDIAWIKI_BLOCK_PATTERN.sub(block_replacer, text)
    # 再替换内联模板
    text = _MEDIAWIKI_INLINE_PATTERN.sub(inline_replacer, text)
    # 清理 Pandoc 直接输出的 MediaWiki 残留语法
    text = strip_mediawiki_syntax(text)
    return text


def _is_embedded_raw_block(match: re.Match) -> bool:
    """判断 fenced raw block 是否嵌在列表、表格等同一行的容器中。

    Pandoc 的 raw block/inline 由语法位置决定，不等价于模板语义。例：
    ``- ```{=mediawiki}\\n  {{ItemLink|x}}\\n  ``` `` 的 fence 前同一行
    已有列表标记，整段替换成带换行的块级标记会破坏列表项。
    """
    source = match.string
    start, end = match.span()
    line_start = source.rfind("\n", 0, start) + 1
    next_newline = source.find("\n", end)
    line_end = len(source) if next_newline < 0 else next_newline
    return bool(source[line_start:start].strip() or source[end:line_end].strip())
