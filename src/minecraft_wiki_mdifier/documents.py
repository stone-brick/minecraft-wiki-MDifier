"""文档来源、渲染选项与渲染结果的显式类型。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum


class DocumentKind(StrEnum):
    """决定使用哪条渲染 pipeline 的输入形态。"""

    WIKITEXT = "wikitext"
    RENDERED_HTML = "rendered_html"


class DocumentOrigin(StrEnum):
    """页面内容的来源，用于区分相同形态的不同抓取/渲染路径。"""

    API_WIKITEXT = "api_wikitext"
    OFFICIAL_VARIANT = "official_variant"
    HTML_FALLBACK = "html_fallback"


@dataclass(frozen=True)
class RenderOptions:
    lang: str
    variant: str | None = None
    marker_open: str = ":::{name}\n"
    marker_close: str = "\n:::\n"
    keep_table_images: bool = False


@dataclass(frozen=True)
class RenderOutput:
    """pipeline 的输出；templates=None 表示该路径不参与模板展开缓存。"""

    markdown: str
    unresolved: frozenset[str] = frozenset()
    templates: Mapping[str, dict] | None = None
    uses_template_cache: bool = False
