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
    """用安全占位符保护表格单元格内的模板，避免 Pandoc 静默丢弃或报错。"""
    lines = wikitext.splitlines(keepends=True)
    output: list[str] = []
    placeholders: dict[str, str] = {}
    table_depth = 0
    for raw_line in lines:
        line = raw_line.rstrip("\r\n")
        ending = raw_line[len(line) :]
        stripped = line.lstrip()
        if stripped.startswith("{|"):
            table_depth += 1
        elif table_depth > 0 and stripped[:1] in ("|", "!") and "{{" in line:
            spans = _find_inline_template_spans(line)
            for start, end in reversed(spans):
                token = f"MDIFIERCELLTEMPLATE{len(placeholders):04d}TOKEN"
                placeholders[token] = line[start:end]
                # 两侧留空格，避免与紧邻的 [[wiki link]] 合并导致 Pandoc
                # 把 token 拆进 <a> 标签内部。
                line = line[:start] + f" {token} " + line[end:]
            raw_line = line + ending
        output.append(raw_line)
        if stripped.startswith("|}"):
            table_depth = max(0, table_depth - 1)
    return "".join(output), placeholders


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
        prepared_wikitext = _unwrap_tc_templates(wikitext)
        prepared_wikitext, table_templates = _protect_table_templates(prepared_wikitext)
        result = pypandoc.convert_text(
            prepared_wikitext,
            f"{output_format}+raw_attribute",
            format="mediawiki",
        )
        result = _restore_table_templates(result, table_templates, expander, page_title, lang)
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
