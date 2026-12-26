"""
模板展开结果的纯 HTML 提取。

不负责网络请求、缓存或语言验证；输入为 MediaWiki action=parse 返回的 HTML，
输出渲染层使用的语义 dict（html/text/format/table/template_name 等）。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from minecraft_wiki_mdifier.formatters import MinecraftColorFormatter

_logger = logging.getLogger(__name__)


# 格式检测器：(elem) -> 格式字符串 | None
FormatDetector = Callable[[object], str | None]
FORMAT_DETECTORS: list[FormatDetector] = [
    # 1. zh wiki infobox 表格
    lambda e: "infobox_table" if e.find(class_=["infobox-row", "infobox-rows"]) else None,
    # 2. mcui（elem 本身有 mcui class，或内部有 mcui 元素）
    lambda e: "mcui" if ("mcui" in (e.get("class") or []) or e.find(class_="mcui")) else None,
    # 3. 一般表格（根元素是 table，或 wrapper 内包含非 mcui 的表格）
    lambda e: (
        "table" if (e.name == "table" or e.find("table")) and not e.find(class_="mcui") else None
    ),
]

_LINK_LABEL_PATTERN = re.compile(r"\(link to .*? article, displayed as (.*?)\)")

_CELL_BLOCK_TAGS = {
    "address",
    "article",
    "aside",
    "blockquote",
    "caption",
    "dd",
    "div",
    "dl",
    "dt",
    "figcaption",
    "figure",
    "footer",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "li",
    "main",
    "nav",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "ul",
}
_CELL_IGNORED_TAGS = {"noscript", "script", "style"}


def extract_cell_text(cell) -> str:
    """提取表格单元格文本：inline 节点正常拼接，仅换行标签/块级边界换行。

    旧实现使用 ``get_text(separator="\\n")``，会把 ``<a>``、``<span>`` 和
    上标引用都拆成换行，最终渲染成大量无意义的 ``<br/>``。
    """
    parts: list[str] = []

    def walk(node) -> None:
        if isinstance(node, Comment):
            return
        if isinstance(node, NavigableString):
            parts.append(re.sub(r"\s+", " ", str(node)))
            return
        if not isinstance(node, Tag):
            return
        name = (node.name or "").lower()
        if name in _CELL_IGNORED_TAGS:
            return
        if name == "br":
            parts.append("\n")
            return
        is_block = name in _CELL_BLOCK_TAGS
        if is_block:
            parts.append("\n")
        for child in node.children:
            walk(child)
        if is_block:
            parts.append("\n")

    walk(cell)
    lines = [re.sub(r"\s+", " ", line).strip() for line in "".join(parts).split("\n")]
    return "\n".join(line for line in lines if line)


def _clean_history_text(value: object) -> str:
    """把 history-json 中的 HTML/链接说明文本还原成可读纯文本。"""
    text = BeautifulSoup(str(value or ""), "html.parser").get_text(separator=" ", strip=True)
    return _LINK_LABEL_PATTERN.sub(lambda match: match.group(1).strip(), text)


class TemplateHtmlParser:
    """把模板展开结果解析为渲染层语义结构；无网络/缓存状态。"""

    def __init__(self, formatter: MinecraftColorFormatter | None = None):
        self.formatter = formatter or MinecraftColorFormatter()

    def parse_expanded_html(self, html: str, template_call: str | None = None) -> dict:
        """
        解析展开后的HTML，提取class和内容

        Args:
            html: 渲染后的HTML内容
            template_call: 原始模板调用字符串

        Returns:
            dict: {
                "html": 原始HTML,
                "class": 主要元素的class,
                "text": 主要元素的文本内容,
                "format": 格式类型,
                "table": 表格数据（如果有的话）,
                "template_name": 语义模板名
            }
        """
        soup = BeautifulSoup(html, "html.parser")
        container = soup.find("div", class_="mw-content-ltr")
        if container is None:
            container = soup

        # 提取 history-json 后立即移除，避免内部 JSON 混进抓取结果。
        infobox_json = None
        for pre in soup.find_all("pre", class_=lambda c: c and "history-json" in c):
            try:
                import json

                infobox_json = json.loads(pre.get_text(strip=True))
            except json.JSONDecodeError as exc:
                _logger.debug("infobox_json decode failed: %s", exc)
            pre.decompose()
        # 新版 LootChestItem 在每个单元格里附带机器可读的 chest-json 数据，
        # 这是隐藏的调试载荷，不属于表格文本。
        for pre in soup.find_all("pre", class_=lambda c: c and "chest-json" in c):
            pre.decompose()
        for tag in container.find_all(["style", "script"]):
            tag.decompose()
        # primary 只用于给通用渲染器提供语义样式名；解析/渲染必须保留整个
        # parser output，不能只取第一个带 class 的后代（它可能只是 hatnote）。
        primary = container.find(class_=lambda c: c and "mw-parser-output" not in c)

        # 从 template_call 提取语义名称
        template_name = None
        if template_call:
            name_part = template_call.lstrip("{").rstrip("}").split("|")[0].strip()
            if ":" in name_part:
                name_part = name_part.split(":", 1)[1]
            template_name = name_part

        main_class = None
        if primary is not None:
            classes = primary.get("class", [])
            main_class = classes[0] if classes else None

        fmt = self.detect_format(container)
        result = {
            "html": str(container),
            "raw_html": str(container),
            "class": main_class,
            "text": container.get_text(separator=" ", strip=True),
            "format": fmt,
            "table": None,
            "template_name": template_name,
        }

        if fmt in ("infobox_table", "table", "mcui"):
            result["table"] = self.parse_table(container, fmt, infobox_json)
        return result

    def detect_format(self, elem, infobox_json: dict | None = None) -> str:
        """检测HTML格式类型"""
        for detector in FORMAT_DETECTORS:
            fmt = detector(elem)
            if fmt:
                return fmt
        return "text"

    @staticmethod
    def _span_value(cell, name: str) -> int:
        try:
            return max(1, int(str(cell.get(name, 1)).strip()))
        except (TypeError, ValueError):
            return 1

    def table_to_matrix(self, table, extractor: Callable) -> list[list[str]]:
        """按 HTML table grid 规则展开 rowspan/colspan，返回等宽矩阵。"""
        rows = [tr for tr in table.find_all("tr") if tr.find_parent("table") is table]
        cells_by_position: dict[tuple[int, int], str] = {}
        for row_index, tr in enumerate(rows):
            col_index = 0
            for cell in tr.find_all(["th", "td"], recursive=False):
                while (row_index, col_index) in cells_by_position:
                    col_index += 1
                text = extractor(cell)
                colspan = self._span_value(cell, "colspan")
                rowspan = self._span_value(cell, "rowspan")
                for dr in range(rowspan):
                    for dc in range(colspan):
                        cells_by_position.setdefault(
                            (row_index + dr, col_index + dc),
                            text if dr == 0 and dc == 0 else "",
                        )
                col_index += colspan
        if not cells_by_position:
            return []
        row_count = max(row for row, _ in cells_by_position) + 1
        col_count = max(col for _, col in cells_by_position) + 1
        return [
            [cells_by_position.get((row, col), "") for col in range(col_count)]
            for row in range(row_count)
        ]

    def parse_table(self, elem, fmt: str, infobox_json: dict | None = None) -> list[list[str]]:
        """解析HTML表格"""
        if fmt == "infobox_table":
            infobox_rows = elem.find_all(class_="infobox-row")
            if infobox_rows:
                return [
                    [
                        row.find(class_="infobox-row-label").get_text(strip=True)
                        if row.find(class_="infobox-row-label")
                        else "",
                        row.find(class_="infobox-row-field").get_text(strip=True)
                        if row.find(class_="infobox-row-field")
                        else "",
                    ]
                    for row in infobox_rows
                ]

            # 当前 wiki 的 infobox-rows 是真正的 table；优先使用干净 HTML，
            # history-json 只在没有可解析表格时降级。
            table = (
                elem
                if elem.name == "table" and "infobox-rows" in (elem.get("class") or [])
                else elem.find("table", class_=lambda c: c and "infobox-rows" in c)
            )
            if table:
                rows = self.table_to_matrix(table, extract_cell_text)
                if rows:
                    return rows

            if infobox_json:
                rows = []
                for entry in infobox_json.get("rows", []):
                    field_html = entry.get("field", "")
                    field_text = _clean_history_text(
                        field_html if field_html else entry.get("field_plain", "")
                    )
                    label_text = _clean_history_text(entry.get("label", ""))
                    rows.append([label_text, field_text])
                return rows
            return []

        if fmt == "mcui":
            elem_classes = elem.get("class") or []
            root_mcui = elem if "mcui" in elem_classes else elem.find(class_="mcui")
            if root_mcui:
                table = root_mcui.find("table")
                if table:
                    return self.table_to_matrix(table, lambda cell: self._extract_table_cell(cell))
                return [[self.parse_mcui(root_mcui)]]

        table = elem if elem.name == "table" else elem.find("table")
        if table:
            return self.table_to_matrix(table, self._extract_table_cell)
        return []

    def _extract_table_cell(self, cell) -> str:
        mcui = cell.find(class_="mcui")
        if mcui:
            return self.parse_mcui(mcui)
        return extract_cell_text(cell)

    def parse_mcui(self, mcui) -> str:
        """解析 mcui 结构，输出语义化文本"""
        parts = []

        mcui_classes = mcui.get("class") or []
        is_furnace = any("Furnace" in cls for cls in mcui_classes)
        is_smithing = any("Smithing" in cls for cls in mcui_classes)

        inputs = []

        if is_smithing:
            slots = self._collect_smithing_inputs(mcui)
            if slots:
                inputs.append(" + ".join(slots))
        else:
            mcui_input = mcui.find(class_="mcui-input")
            if mcui_input:
                if is_furnace:
                    inputs.append(self._parse_furnace_input(mcui_input))
                elif mcui_input.find(class_="mcui-row"):
                    inputs.append(self._parse_grid_input(mcui_input))
                else:
                    inputs.append(self._parse_single_input(mcui_input))

            mcui_input_pattern = mcui.find(class_="mcui-inputPattern")
            if mcui_input_pattern:
                pattern = self._parse_single_input(mcui_input_pattern)
                if pattern:
                    inputs.append(pattern)

        inputs = [s for s in inputs if s]
        if inputs:
            parts.append(" ".join(inputs))

        if is_smithing:
            output_text = self._collect_smithing_output(mcui)
            if output_text:
                parts.append(f"-> {output_text}")
        else:
            mcui_output = mcui.find(class_="mcui-output")
            if mcui_output:
                output = self._parse_output(mcui_output)
                if output:
                    parts.append(f"-> {output}")

        return " ".join(parts) if parts else "?"

    def _parse_single_input(self, container) -> str:
        """解析单个输入槽位"""
        items = container.find_all(class_="invslot-item")
        if not items:
            return ""
        return "/".join(self._format_item(i) for i in items)

    def _collect_smithing_inputs(self, mcui) -> list[str]:
        """Smithing 模板：invslot 在 template-Smithing_Table-slots 下"""
        slots_container = mcui.find(class_="template-Smithing_Table-slots")
        if not slots_container:
            return []
        result = []
        for child in slots_container.children:
            if not hasattr(child, "get") or not child.get("class"):
                continue
            cls = child.get("class") or []
            if "searchaux" in cls:
                continue
            if "invslot" in cls:
                style = child.get("style", "")
                if "margin-left" in style:
                    continue
                item = child.find(class_="invslot-item")
                if item:
                    result.append(self._format_item(item))
        return result

    def _collect_smithing_output(self, mcui) -> str:
        """Smithing 模板的输出：通过 style="margin-left: 72px" 标识"""
        slots_container = mcui.find(class_="template-Smithing_Table-slots")
        if not slots_container:
            return ""
        for child in slots_container.children:
            if not hasattr(child, "get") or not child.get("class"):
                continue
            cls = child.get("class") or []
            if "invslot" in cls:
                style = child.get("style", "")
                if "margin-left" in style:
                    item = child.find(class_="invslot-item")
                    if item:
                        return self._item_title(item)
        return ""

    def _parse_grid_input(self, mcui_input) -> str:
        """3x3 网格输入：每行独立，用 | 分隔单元格，/ 分隔行"""
        rows_text = []
        for row in mcui_input.find_all(class_="mcui-row"):
            cells = []
            for child in row.children:
                if not hasattr(child, "get"):
                    continue
                cls = child.get("class") or []
                if not cls:
                    continue
                if "searchaux" in cls:
                    # searchaux 是网格单元格之间的隐藏布局间隔，不是空格子。
                    continue
                if "invslot" in cls:
                    items = child.find_all(class_="invslot-item")
                    if items:
                        cell_text = "/".join(self._format_item(i) for i in items)
                        cells.append(cell_text)
                    else:
                        cells.append("_")
            rows_text.append("|".join(cells))
        return "[" + " / ".join(rows_text) + "]"

    def _parse_furnace_input(self, mcui_input) -> str:
        """熔炉输入：物品 + 燃料"""
        parts = []
        for child in mcui_input.children:
            if not hasattr(child, "get"):
                continue
            cls = child.get("class") or []
            if not cls:
                continue
            if "searchaux" in cls:
                continue
            elif "mcui-fuel" in cls:
                parts.append("+ 任意燃料")
            elif "invslot" in cls:
                items = child.find_all(class_="invslot-item")
                if items:
                    titles = "/".join(self._format_item(i) for i in items)
                    parts.append(titles)
        return " ".join(parts)

    def _format_item(self, item) -> str:
        """格式化单个物品（含数量）"""
        title = self._item_title(item)

        parent = item.find_parent(class_="invslot")
        if parent:
            ss = parent.find(class_="invslot-stacksize")
            if ss:
                count = ss.get_text(strip=True)
                return f"{title}x{count}"
        return title

    def _item_title(self, item) -> str:
        """从 DOM 字段提取物品标题，只对可信 minetip 字段解析样式。

        MediaWiki 的现代 minetip 把格式化标题放在 ``data-minetip-title``；
        其他语言/版本可能生成带 ``&/`` 分隔符的 ``title`` 属性。普通
        ``<a title>`` 文本（可能是 R&D 之类）绝不经过 & 码解析器。
        """
        minetip_title = item.get("data-minetip-title")
        if minetip_title:
            return self.formatter.format_trusted_title(minetip_title) or "?"

        raw_title = item.get("title")
        if raw_title:
            if "&/" in raw_title:
                rendered = self.formatter.format_trusted_title(raw_title)
                if rendered:
                    return rendered
            return self.formatter.clean(raw_title) or "?"

        link = item.find("a", title=True)
        if link and link.get("title"):
            return self.formatter.clean(link.get("title")) or "?"

        text = item.get_text(" ", strip=True)
        if text:
            return self.formatter.clean(text) or "?"

        minetip_text = item.get("data-minetip-text")
        if minetip_text:
            rendered = self.formatter.format_trusted_title(minetip_text)
            if rendered:
                return rendered
        return "?"

    def _parse_output(self, mcui_output) -> str:
        """输出物品"""
        for child in mcui_output.children:
            if not (hasattr(child, "get") and child.get("class")):
                continue
            cls = child.get("class") or []
            if "searchaux" in cls:
                continue
            elif "invslot" in cls:
                item = child.find(class_="invslot-item")
                if item:
                    return self._format_item(item)
        return ""
