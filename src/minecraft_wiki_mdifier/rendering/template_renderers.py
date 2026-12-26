"""展开后模板的 Markdown 渲染器与分发。

输入是 TemplateHtmlParser 产出的语义 dict；无网络、无缓存状态。
依赖 thread-local/contextvar 标记配置由 template_context 提供。
"""

from __future__ import annotations

import re

import pypandoc
from bs4 import BeautifulSoup
from markdownify import markdownify as md

from minecraft_wiki_mdifier.rendering.html_extraction import (
    TableReferenceContext,
    extract_cell_markdown,
)
from minecraft_wiki_mdifier.rendering.markdown_utils import (
    format_footnote_definitions,
    render_markdown_table,
)
from minecraft_wiki_mdifier.rendering.markdown_utils import (
    rewrite_wiki_urls as _rewrite_wiki_urls,
)
from minecraft_wiki_mdifier.rendering.template_context import wrap_template as _wrap_template
from minecraft_wiki_mdifier.wiki import LANG_CONFIG

# 匹配 <span class="sprite-file">...</span>，alt 文本对 AI 无意义
_SPRITE_FILE_PATTERN = re.compile(
    r'<span class="sprite-file"[^>]*>.*?</span>',
    re.DOTALL,
)

# format → 渲染方法名
FORMAT_RENDERERS: dict[str, str] = {
    "infobox_table": "_render_template_table",
    "table": "_render_template_table",
    "mcui": "_render_mcui",
}

# 模板名（小写）→ 专用渲染方法名（优先级高于 FORMAT_RENDERERS）
TEMPLATE_RENDERERS: dict[str, str] = {
    "historyline": "_render_history_line",
    "historytable": "_render_history_table",
    "only": "_render_only",
    "id": "_render_id_table",
    "id table": "_render_id_table",
    "navbox items": "_render_navbox_items",
    "bv": "_render_bv",
    "drop sources": "_render_table_grid",
    "lootchestitem": "_render_table_grid",
    "trade uses": "_render_table_grid",
    "droptable": "_render_droptable",
}

# =============================================================================
# 渲染分发（来自 v0.1.3 converter.py）
# =============================================================================


def _render_template_to_markdown(expanded: dict, lang: str) -> str:
    """
    将展开的模板渲染为 Markdown。
    优先 TEMPLATE_RENDERERS（专用渲染器），次优 FORMAT_RENDERERS，
    兜底 markdownify 或 wikitext 表格处理。
    """
    # 优先通过模板名专用渲染器查找
    template_name = expanded.get("template_name", "") or expanded.get("name", "") or ""
    key = template_name.lower()
    if key.startswith("navbox"):
        return ""
    renderer_name = TEMPLATE_RENDERERS.get(key)
    if not renderer_name:
        fmt = expanded.get("format", "text")
        renderer_name = FORMAT_RENDERERS.get(fmt)
    if renderer_name:
        return globals()[renderer_name](expanded, lang)

    # 文本格式：检查是否是 WikiTable 格式（text 以 {| 开头）
    text = expanded.get("text", "")
    if text.strip().startswith("{|"):
        cleaned = _clean_loot_wikitext(text)
        try:
            raw = pypandoc.convert_text(
                cleaned,
                "gfm",
                format="mediawiki",
                extra_args=["--from", "mediawiki", "--wrap=none"],
            )
            return _clean_pandoc_output(raw)
        except Exception:
            return _wikitable_to_markdown(cleaned)

    return _render_html_generic(expanded, lang)


def _render_mcui(expanded: dict, lang: str) -> str:
    """把 mcui 的结构化配方文本放入代码块，避免把内部 | / -> 转义成坏表格。"""
    table = expanded.get("table") or []
    lines = [str(cell).strip() for row in table for cell in row if str(cell).strip()]
    if not lines:
        return _render_html_generic(expanded, lang)
    body = "```text\n" + "\n".join(lines) + "\n```"
    name = expanded.get("template_name") or expanded.get("class")
    return _wrap_template(name, body) if name else body


def _render_template_table(expanded: dict, lang: str) -> str:
    """渲染模板表格为 Markdown（v0.1.3 逻辑）。"""
    table = expanded.get("table") or []
    if not table or not any(table):
        return expanded.get("text", "")
    rendered = render_markdown_table(table, expanded.get("footnotes"))
    name = expanded.get("template_name") or expanded.get("class")
    if not name:
        return rendered
    return _wrap_template(name, rendered)


def _get_cell_text(td, context: TableReferenceContext | None = None) -> str:
    """获取单元格富文本 Markdown；引用转成表后脚注。"""
    return extract_cell_markdown(td, context)


def _render_table_grid(expanded: dict, lang: str) -> str:
    """
    统一渲染表格，支持 rowspan 和 colspan 同时存在

    算法：虚拟网格放置法
    - 多行表头：合并为展平的列定义
    - 数据行：按 col_state 跳过被 rowspan 占据的列
    - colspan > 1 的单元格占用多个列位置
    """
    html = expanded.get("html", "")
    if not html:
        return expanded.get("text", "")

    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if not table:
        return _render_html_generic(expanded, lang)
    context = TableReferenceContext(
        soup, table, keep_images=bool(expanded.get("keep_table_images", False))
    )

    # 1. 解析所有行（BeautifulSoup 元素）
    all_trs = [tr for tr in table.find_all("tr") if tr.find_parent("table") is table]
    if not all_trs:
        return _render_html_generic(expanded, lang)

    # 2. 分离表头行和数据行
    header_trs = []
    data_trs = []
    for tr in all_trs:
        cells = tr.find_all(["th", "td"], recursive=False)
        if not cells:
            continue
        if any(cell.name == "td" for cell in cells):
            # 含 td 的才是数据行；同时保留其中的 th 行标题及 DOM 顺序。
            data_trs.append(cells)
        else:
            header_trs.append(cells)

    if not header_trs:
        return _render_html_generic(expanded, lang)

    # 3. 建立列定义
    col_defs = _build_col_defs(header_trs, context)

    # 4. 渲染数据行
    col_state = {}  # col_index -> (text, remaining_rows)
    rendered_rows = []

    for tds in data_trs:
        row_cells = []
        for td in tds:
            row_cells.append(
                {
                    "text": _get_cell_text(td, context),
                    "colspan": int(td.get("colspan", 1)),
                    "rowspan": int(td.get("rowspan", 1)),
                }
            )
        rendered_row, col_state = _place_row_cells(row_cells, col_defs, col_state)
        rendered_rows.append(rendered_row)

    # 5. 生成 Markdown
    lines = []
    header_cells = [d["text"].replace("\n", "<br/>").replace("|", "\\|") for d in col_defs]
    lines.append("| " + " | ".join(header_cells) + " |")
    lines.append("| " + " | ".join(["---"] * len(col_defs)) + " |")

    for row in rendered_rows:
        cells = [c.replace("\n", "<br/>").replace("|", "\\|") for c in row]
        lines.append("| " + " | ".join(cells) + " |")

    name = expanded.get("template_name") or expanded.get("class")
    rendered = "\n".join(lines)
    footnotes = format_footnote_definitions(context.footnote_entries())
    if footnotes:
        rendered += "\n\n" + footnotes
    if not name:
        return rendered
    return _wrap_template(name, rendered)


# HTML 引用脚注提取正则：提取 cite_note-xxx-N 对应的脚注文本
_DROPTABLE_REF_PATTERN = re.compile(
    r'<li id="cite_note-([^"]+)"[^>]*>.*?<span class="reference-text">(.*?)</span>',
    re.DOTALL,
)


def _render_droptable(expanded: dict, lang: str) -> str:
    """
    渲染 DropTable 模板为 Markdown，同时保留掉落注释脚注。

    action=parse 返回的 HTML 中，droptable-references div 包含脚注内容。
    我们先用 markdownify 渲染表格 HTML，再提取脚注并生成 Markdown 脚注。
    """
    # 优先使用 raw_html（含 references div），否则降级到 html
    html = expanded.get("raw_html") or expanded.get("html", "")

    # 提取脚注：key → label + text
    # 注意：raw_html 包含多个版本（Java/Bedrock）的 DropTable，
    # 但脚注内容相同，只保留 base_key（如 random_disc）去重
    footnotes: dict[str, tuple[str, str]] = {}  # cite_key → (label, text)
    seen_base: set[str] = set()  # 记录已处理的 base_key（如 random_disc）
    for m in _DROPTABLE_REF_PATTERN.finditer(html):
        cite_key = m.group(1)  # 如 random_disc-1
        raw_text = m.group(2).strip()
        # 解码 HTML 实体
        text_soup = BeautifulSoup(raw_text, "html.parser")
        text = text_soup.get_text(separator=" ", strip=True)
        # base_key = cite_key 去掉尾部序号（如 random_disc-1 → random_disc）
        parts = cite_key.rsplit("-", 1)
        base_key = parts[0] if len(parts) == 2 and parts[1].isdigit() else cite_key
        if base_key not in seen_base:
            seen_base.add(base_key)
            footnotes[cite_key] = (chr(64 + len(footnotes) + 1), text)

    # 用 markdownify 渲染 tabber div（去除 references 避免干扰）
    soup = BeautifulSoup(html, "html.parser")
    for ref_div in soup.find_all("div", class_="droptable-references"):
        ref_div.decompose()
    for style in soup.find_all("style"):
        style.decompose()

    # 移除 sprite-file span（干扰 markdownify）
    html_clean = _SPRITE_FILE_PATTERN.sub("", str(soup))
    rendered = md(html_clean, heading_style="atx", bullet_char="-")

    # 替换相对路径
    static_base = LANG_CONFIG[lang]["static_base"]
    rendered = _rewrite_wiki_urls(rendered, static_base)

    # 转换 Pandoc 风格的 [[A]](cite_note-xxx) 或 [A](cite_note-xxx) 为 [^A]
    def replace_ref(m):
        # m.group(1) 是链接文本（如 A），m.group(2) 是 cite_key（如 random_disc-1）
        cite_id = m.group(2)
        parts = cite_id.rsplit("-", 1)
        base_key = parts[0] if len(parts) == 2 and parts[1].isdigit() else cite_id
        # 查找 base_key 对应的 label
        for key, (label, _) in footnotes.items():
            key_parts = key.rsplit("-", 1)
            key_base = key_parts[0] if len(key_parts) == 2 and key_parts[1].isdigit() else key
            if key_base == base_key:
                return f"[^{label}]"
        return m.group(0)  # 未找到则保留原样

    # 支持 [[A]](cite_note-xxx) 和 [A](cite_note-xxx) 两种格式
    rendered = re.sub(r"\[+([^\]]*?)\]+\(#cite_note-([^)]+)\)", replace_ref, rendered)

    # 生成脚注
    footnote_lines = []
    for _cite_key, (label, text) in footnotes.items():
        footnote_lines.append(f"[^{label}]: {text}")

    if footnote_lines:
        rendered = rendered.rstrip() + "\n\n" + "\n".join(footnote_lines) + "\n"

    name = expanded.get("template_name") or expanded.get("class")
    if name:
        rendered = _wrap_template(name, rendered)

    return rendered


def _build_col_defs(header_trs, context: TableReferenceContext | None = None) -> list[dict]:
    """从任意行数的表头网格生成展平列名，支持 rowspan/colspan 混用。"""
    if not header_trs:
        return []
    occupied: dict[tuple[int, int], str] = {}
    for row_index, row in enumerate(header_trs):
        col_index = 0
        for th in row:
            while (row_index, col_index) in occupied:
                col_index += 1
            try:
                rowspan = max(1, int(th.get("rowspan", 1)))
                colspan = max(1, int(th.get("colspan", 1)))
            except (TypeError, ValueError):
                rowspan, colspan = 1, 1
            text = extract_cell_markdown(th, context).replace("\n", " ")
            for dr in range(rowspan):
                for dc in range(colspan):
                    occupied.setdefault(
                        (row_index + dr, col_index + dc),
                        text if dr == 0 else "",
                    )
            col_index += colspan
    if not occupied:
        return []
    col_count = max(col for _, col in occupied) + 1
    col_defs = []
    for col in range(col_count):
        labels: list[str] = []
        for row in range(len(header_trs)):
            text = occupied.get((row, col), "")
            if text and (not labels or labels[-1] != text):
                labels.append(text)
        if len(labels) <= 1:
            flattened = labels[0] if labels else ""
        else:
            flattened = f"{labels[0]}({' / '.join(labels[1:])})"
        col_defs.append({"text": flattened})
    return col_defs


def _place_row_cells(row_cells: list, col_defs: list, col_state: dict) -> tuple[list[str], dict]:
    """
    将数据单元格放置到网格中

    1. 从左到右扫描，按 col_state 跳过被 rowspan 占据的列
    2. 将单元格按 colspan 占据多个列
    3. 每行结束后统一缩减所有 rowspan remaining
    """
    num_cols = len(col_defs)
    placed = [""] * num_cols
    # col_state 的值是“包括本行在内还要占用几行”；先缩短上一行遗留的 rowspan。
    next_state = {
        col: (text, remaining - 1) for col, (text, remaining) in col_state.items() if remaining > 1
    }
    cursor = 0
    for cell in row_cells:
        span = max(1, int(cell.get("colspan", 1)))
        rowspan = max(1, int(cell.get("rowspan", 1)))
        free_cols: list[int] = []
        scan = cursor
        while scan < num_cols and len(free_cols) < span:
            if scan not in col_state:
                free_cols.append(scan)
            scan += 1
        if not free_cols:
            break
        placed[free_cols[0]] = cell["text"]
        if rowspan > 1:
            for col in free_cols:
                next_state[col] = (cell["text"], rowspan - 1)
        cursor = free_cols[-1] + 1
    return placed, next_state


def _render_html_generic(expanded: dict, lang: str) -> str:
    """使用 markdownify 将 HTML 转为 Markdown（v0.1.3 逻辑）"""
    html = expanded.get("html", "")
    text = expanded.get("text", "")
    if not html and not text:
        return ""
    if not html:
        return text

    # 移除 EnvSprite 的 sprite-file span
    html = _SPRITE_FILE_PATTERN.sub("", html)

    rendered = md(html, heading_style="atx", bullet_char="-")

    # 替换相对路径为完整 URL，并仅解码非 ASCII 的百分号序列
    static_base = LANG_CONFIG[lang]["static_base"]
    rendered = _rewrite_wiki_urls(rendered, static_base)

    name = expanded.get("template_name") or expanded.get("class")
    if not name:
        return rendered
    return _wrap_template(name, rendered)


def _render_history_line(info: dict, lang: str) -> str:
    """
    渲染 HistoryLine 模板为时间线格式
    解析 action=parse 返回的 HTML 表格行
    输出：- **版本号** — 描述
    """
    html = info.get("html", "")
    text = info.get("text", "")

    # 如果有 HTML，解析它
    if html:
        soup = BeautifulSoup(html, "html.parser")
        tr = soup.find("tr")
        if tr:
            ths = tr.find_all("th")
            tds = tr.find_all("td")

            version_str = ths[0].get_text(strip=True) if ths else ""
            description = tds[-1].get_text(strip=True) if tds else ""

            if description:
                line = f"- **{version_str}** — {description}" if version_str else f"- {description}"
            elif version_str:
                line = f"- **{version_str}**"
            else:
                return ""

            return _wrap_template("HistoryLine", line)

    # Fallback 到纯文本
    if text:
        return _wrap_template("HistoryLine", text)

    return ""


def _render_history_table(info: dict, lang: str) -> str:
    """
    渲染 HistoryTable 模板为时间线格式
    解析 action=parse 返回的 HTML 表格结构
    """
    html = info.get("html", "")
    if not html:
        return _wrap_template("HistoryTable", "")

    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if not table:
        return _wrap_template("HistoryTable", "")

    lines = []
    current_section = ""

    for tr in table.find_all("tr"):
        ths = tr.find_all("th")
        tds = tr.find_all("td")

        # Section header row: 只有 th 且 colspan >= 6
        if ths and not tds:
            first_th = ths[0]
            if first_th.get("colspan") and int(first_th.get("colspan", 0)) >= 6:
                current_section = first_th.get_text(strip=True)
                continue

        # Data row: 有 td 的行
        if tds:
            # 版本号在第一个 th 中（如果有）
            version_str = ths[0].get_text(strip=True) if ths else ""

            # 描述在最后一个 td 中
            description = tds[-1].get_text(strip=True) if tds else ""

            if description:
                line = f"- **{version_str}** — {description}" if version_str else f"- {description}"
                if current_section:
                    line = f"[{current_section}] {line}"
                lines.append(line)

    if not lines:
        return _wrap_template("HistoryTable", "")

    return _wrap_template("HistoryTable", "\n".join(lines))


def _render_only(info: dict, lang: str) -> str:
    """渲染 Only 模板为上游已本地化的扁平文本，并保留模板标记。"""
    text = str(info.get("text") or "").strip()
    return _wrap_template("Only", text) if text else ""


def _render_id_table(info: dict, lang: str) -> str:
    """
    渲染 ID / ID table 模板为结构化表格
    使用 action=parse 返回的 table 数据
    """
    table = info.get("table", [])
    if not table:
        # Fallback 到纯文本
        text = info.get("text", "")
        return _wrap_template("ID table", text) if text else ""

    def format_cell(cell: str) -> str:
        """格式化单元格：转义 | 和换行"""
        return str(cell).replace("\n", "<br/>").replace("|", "\\|")

    lines = []
    for row in table:
        lines.append("| " + " | ".join(format_cell(cell) for cell in row) + " |")

    if len(table) > 0:
        col_count = len(table[0])
        lines.insert(1, "| " + " | ".join(["---"] * col_count) + " |")

    return _wrap_template("ID table", "\n".join(lines))


def _render_navbox_items(info: dict, lang: str) -> str:
    """
    渲染 Navbox items 模板为分类列表格式
    保留 HTML 中的分类层级结构
    """
    html = info.get("html", "")
    if not html:
        text = info.get("text", "")
        return _wrap_template("Navbox items", text) if text else ""

    soup = BeautifulSoup(html, "html.parser")
    navbox = soup.find("table", class_="navbox")

    # 如果有 navbox 表格，提取分类结构
    if navbox:
        lines = []
        current_category = ""

        for elem in navbox.find_all(["th", "li"]):
            th_class = elem.get("class", [])
            text = elem.get_text(strip=True)
            if not text:
                continue
            if "navbox-top" in th_class:
                continue
            elif "navbox-middle" in th_class:
                if current_category and lines:
                    lines.append("")
                lines.append(f"**{text}**")
                current_category = text
            elif th_class and "navbox-middle" not in th_class and elem.name == "th":
                lines.append(f"*{text}*")
            elif elem.name == "li":
                # 跳过 Wikipedia 标准顶级导航链接（查/论/编等单字）
                if len(text) <= 2 and text in (
                    "查",
                    "论",
                    "编",
                    "阅",
                    "历",
                    "View",
                    "Discuss",
                    "Edit",
                ):
                    continue
                lines.append(f"- {text}")

        if lines:
            return _wrap_template("Navbox items", "\n".join(lines))

    # 处理简单的 ul/li 结构（测试用例兼容）
    ul = soup.find("ul")
    if ul:
        items = []
        for li in ul.find_all("li"):
            text = li.get_text(strip=True)
            if text:
                items.append(f"- {text}")
        if items:
            return _wrap_template("Navbox items", "\n".join(items))

    # Fallback: 用 markdownify 处理
    return _render_html_generic(info, lang)


def _render_bv(info: dict, lang: str) -> str:
    """
    渲染 bv (Bilibili 视频) 模板
    提取 iframe src 为视频链接
    """
    html = info.get("html", "")
    if not html:
        text = info.get("text", "")
        return _wrap_template("bv", text) if text else ""

    soup = BeautifulSoup(html, "html.parser")
    iframe = soup.find("iframe", class_="embedvideo-player")
    if iframe:
        src = iframe.get("src", "")
        if src:
            # 转换为 Markdown 链接格式
            return _wrap_template("bv", f"[视频]({src})")

    # Fallback: 用 markdownify 处理
    return _render_html_generic(info, lang)


# =============================================================================
# 清理辅助（来自 refactor/document-blocks）
# =============================================================================


def _clean_loot_wikitext(text: str) -> str:
    """清理跨行 style/rowspan 等后的 wikitext"""
    lines = text.strip().splitlines()
    result = []
    for line in lines:
        line = re.sub(r"\s*style=\"[^\"]*\"", "", line)
        line = re.sub(r"\s*class=\"[^\"]*\"", "", line)
        line = re.sub(r"\s*rowspan=\"[^\"]*\"", "", line)
        line = re.sub(r"\s*colspan=\"[^\"]*\"", "", line)
        line = re.sub(r"\s*data-title=\"[^\"]*\"", "", line)
        result.append(line)
    return "\n".join(result)


def _clean_pandoc_output(text: str) -> str:
    """清理 Pandoc GFM 表格的空列和占位符"""
    lines = text.splitlines()
    cleaned = []
    for line in lines:
        if "||" in line:
            parts = line.split("|")
            if all(p.strip() in ("", "---") for p in parts if p.strip()):
                cleaned.append(line)
                continue
            filtered = [p for p in parts if p.strip() != "" or p == parts[0] or p == parts[-1]]
            cleaned.append("|".join(filtered) if filtered else line)
        else:
            cleaned.append(line)
    return "\n".join(cleaned)


def _wikitable_to_markdown(text: str) -> str:
    """将 wikitext {| ... |} 格式直接转为 Markdown"""
    lines = text.strip().splitlines()
    if not lines:
        return ""

    result_lines = []
    header_done = False
    in_table = False

    for line in lines:
        line = line.strip()
        if line.startswith("{|"):
            in_table = True
            header_done = False
            continue
        if line == "|}" and in_table:
            in_table = False
            continue
        if not in_table:
            continue

        if line.startswith("|-"):
            continue
        if line.startswith("!"):
            cells = re.split(r"!([^![]*)", line)
            header_cells = []
            for cell in cells:
                cell = cell.strip().removesuffix("||")
                if cell:
                    header_cells.append(cell)
            if header_cells and not header_done:
                result_lines.append("| " + " | ".join(header_cells) + " |")
                result_lines.append("| " + " | ".join(["---"] * len(header_cells)) + " |")
                header_done = True
            continue
        if line.startswith("|"):
            cells = re.split(r"(?<!!)\|\|", line.lstrip("|"))
            row_cells = [c.strip() for c in cells]
            if any(row_cells):
                result_lines.append("| " + " | ".join(row_cells) + " |")

    return "\n".join(result_lines)
