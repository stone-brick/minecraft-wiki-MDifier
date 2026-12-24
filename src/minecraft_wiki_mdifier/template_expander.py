"""
模板展开器

通过 MediaWiki API 展开模板，获取渲染后的HTML
"""

from __future__ import annotations

import base64
import logging
import re
import threading
from collections.abc import Callable
from concurrent.futures import Future

import requests
from bs4 import BeautifulSoup

from minecraft_wiki_mdifier._session import create_session
from minecraft_wiki_mdifier._validators import validate_lang
from minecraft_wiki_mdifier.exceptions import WikiAPIError
from minecraft_wiki_mdifier.formatters import MinecraftColorFormatter
from minecraft_wiki_mdifier.wiki import LANG_CONFIG

_logger = logging.getLogger(__name__)


def _encode_cache_value(v: str) -> str:
    """URL-safe base64 编码，避免分隔符冲突。"""
    return base64.urlsafe_b64encode(v.encode("utf-8")).decode("ascii")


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


def _clean_history_text(value: object) -> str:
    """把 history-json 中的 HTML/链接说明文本还原成可读纯文本。"""
    text = BeautifulSoup(str(value or ""), "html.parser").get_text(separator=" ", strip=True)
    return _LINK_LABEL_PATTERN.sub(lambda match: match.group(1).strip(), text)


class TemplateExpander:
    """模板展开器"""

    def __init__(
        self,
        lang: str = "zh",
        variant: str | None = None,
        template_cache: dict | None = None,
        cache_lock: threading.Lock | None = None,
    ):
        validate_lang(lang)
        self.lang = lang
        self.variant = variant if variant is not None else LANG_CONFIG[lang]["variant"]
        self.api_url = LANG_CONFIG[lang]["api"]
        self.session = create_session()
        self.formatter = MinecraftColorFormatter()
        self._template_cache = template_cache if template_cache is not None else {}
        self._cache_lock = cache_lock if cache_lock is not None else threading.Lock()
        # 正在展开的缓存键 -> Future；同 key 并发只发一次请求。
        self._in_flight: dict[str, Future] = {}
        # 本实例实际使用（命中或新展开）的缓存键，供 convert_detailed 筛选。
        self._used_cache_keys: set[str] = set()

    def expand(self, template_call: str, page_title: str | None = None) -> dict:
        """
        展开模板调用

        Args:
            template_call: 模板调用字符串，如 "{{Hatnote|text}}"
            page_title: 页面标题（用于解析上下文）

        Returns:
            dict: {
                "html": 渲染后的HTML,
                "class": HTML元素的class,
                "text": 提取的文本内容,
                "format": 格式类型 ("text", "infobox_table", "table", "mcui"),
                "table": 表格数据（如果有的话）
            }
        """
        # 模板可以依赖 PAGENAME 等页面上下文，不能跨页面/跨站点复用同一条目。
        page_context = page_title or ""
        cache_key = _encode_cache_value(
            f"{self.lang}:{self.variant}:{page_context}:{template_call}"
        )
        with self._cache_lock:
            if cache_key in self._template_cache:
                self._used_cache_keys.add(cache_key)
                return self._template_cache[cache_key]
            future = self._in_flight.get(cache_key)
            if future is None:
                future = Future()
                self._in_flight[cache_key] = future
                owner = True
            else:
                owner = False

        if not owner:
            return future.result()

        try:
            result = self._expand_via_parse(template_call, page_title)
        except BaseException as exc:
            with self._cache_lock:
                self._in_flight.pop(cache_key, None)
                self._used_cache_keys.add(cache_key)
            future.set_exception(exc)
            raise

        with self._cache_lock:
            self._template_cache[cache_key] = result
            self._used_cache_keys.add(cache_key)
            self._in_flight.pop(cache_key, None)
            future.set_result(result)
        return result

    def get_used_cache(self) -> dict:
        """返回本实例实际使用过的模板缓存条目（浅拷贝）。"""
        with self._cache_lock:
            return {
                key: self._template_cache[key]
                for key in self._used_cache_keys
                if key in self._template_cache
            }

    def _expand_via_parse(self, template_call: str, page_title: str | None = None) -> dict:
        """
        通过 action=parse API 展开模板
        支持 variant 参数，可正确处理 zh-cn/zh-tw/zh-hk 语言变体

        Args:
            template_call: 模板调用字符串

        Returns:
            标准展开结果 dict
        """
        params = {
            "action": "parse",
            "text": template_call,
            "format": "json",
            "prop": "text",
            "variant": self.variant,
        }
        if page_title:
            params["title"] = page_title
        resp = self.session.post(self.api_url, data=params, timeout=30)
        try:
            resp.raise_for_status()
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise WikiAPIError(f"模板展开请求失败: {exc}") from exc

        if data.get("error"):
            raise WikiAPIError(f"模板展开 API 错误: {data['error']}")
        try:
            html = data["parse"]["text"]["*"]
        except (KeyError, TypeError) as exc:
            raise WikiAPIError(f"模板展开响应缺少 parse.text: {template_call}") from exc

        return self._parse_expanded_html(html, template_call)

    def _parse_expanded_html(self, html: str, template_call: str | None = None) -> dict:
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

        fmt = self._detect_format(container)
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
            result["table"] = self._parse_table(container, fmt, infobox_json)
        return result

    def _detect_format(self, elem, infobox_json: dict | None = None) -> str:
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

    def _table_to_matrix(self, table, extractor: Callable) -> list[list[str]]:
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

    def _parse_table(self, elem, fmt: str, infobox_json: dict | None = None) -> list[list[str]]:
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
                rows = self._table_to_matrix(
                    table, lambda cell: cell.get_text(separator="\n", strip=True)
                )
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
                    return self._table_to_matrix(table, lambda cell: self._extract_table_cell(cell))
                return [[self._parse_mcui(root_mcui)]]

        table = elem if elem.name == "table" else elem.find("table")
        if table:
            return self._table_to_matrix(table, self._extract_table_cell)
        return []

    def _extract_table_cell(self, cell) -> str:
        mcui = cell.find(class_="mcui")
        if mcui:
            return self._parse_mcui(mcui)
        return cell.get_text(separator="\n", strip=True)

    def _parse_mcui(self, mcui) -> str:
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
