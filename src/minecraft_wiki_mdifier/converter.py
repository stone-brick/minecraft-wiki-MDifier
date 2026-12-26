"""Markdown 转换门面：组装依赖，并按文档类型选择渲染 pipeline。"""

from __future__ import annotations

import threading
from dataclasses import replace

from minecraft_wiki_mdifier.documents import DocumentKind, RenderOptions, RenderOutput
from minecraft_wiki_mdifier.rendering.html_extraction import TemplateHtmlParser
from minecraft_wiki_mdifier.rendering.html_pipeline import RenderedHtmlPipeline
from minecraft_wiki_mdifier.rendering.markdown_layout import normalize_markdown_layout
from minecraft_wiki_mdifier.rendering.wikitext_pipeline import WikitextPipeline
from minecraft_wiki_mdifier.template_expander import TemplateExpander
from minecraft_wiki_mdifier.wiki import WikiPage

DEFAULT_MARKER_OPEN = ":::{name}\n"
DEFAULT_MARKER_CLOSE = "\n:::\n"


class MarkdownConverter:
    """协调模板服务、缓存与两条渲染 pipeline；不包含具体解析规则。"""

    def __init__(
        self,
        lang: str = "zh",
        variant: str | None = None,
        template_cache: dict | None = None,
        use_persistent_cache: bool | None = None,
        keep_table_images: bool = False,
    ):
        self.lang = lang
        self.variant = variant
        self.keep_table_images = bool(keep_table_images)
        self.template_marker_open = DEFAULT_MARKER_OPEN
        self.template_marker_close = DEFAULT_MARKER_CLOSE
        if use_persistent_cache is None:
            # 调用方注入字典时默认只做内存共享，不覆盖磁盘缓存。
            use_persistent_cache = template_cache is None
        self._use_persistent_cache = use_persistent_cache
        if template_cache is not None:
            self._template_cache = template_cache
        elif use_persistent_cache:
            from minecraft_wiki_mdifier.cache import load_cache

            self._template_cache = load_cache()
        else:
            self._template_cache = {}
        self._cache_lock = threading.Lock()
        self._cancelled = False
        self._cancel_lock = threading.Lock()

        self.html_parser = TemplateHtmlParser(keep_table_images=self.keep_table_images)
        self.expander = TemplateExpander(
            lang=lang,
            variant=variant,
            template_cache=self._template_cache,
            cache_lock=self._cache_lock,
            parser=self.html_parser,
        )
        self._wikitext_pipeline = WikitextPipeline(self.expander)
        self._html_pipeline = RenderedHtmlPipeline(self.html_parser)

    def cancel(self) -> None:
        """请求取消批量转换（仅 convert_many 有效）"""
        with self._cancel_lock:
            self._cancelled = True

    @property
    def unresolved_templates(self) -> frozenset[str]:
        return self._wikitext_pipeline.unresolved_templates

    def is_cancelled(self) -> bool:
        with self._cancel_lock:
            return self._cancelled

    def flush_cache(self) -> None:
        if not self._use_persistent_cache:
            return
        from minecraft_wiki_mdifier.cache import save_cache

        with self._cache_lock:
            save_cache(self._template_cache)

    def _options(self) -> RenderOptions:
        return RenderOptions(
            lang=self.lang,
            variant=self.variant,
            marker_open=self.template_marker_open,
            marker_close=self.template_marker_close,
            keep_table_images=self.keep_table_images,
        )

    def render_document(self, page: WikiPage) -> RenderOutput:
        pipeline = (
            self._html_pipeline
            if page.kind is DocumentKind.RENDERED_HTML
            else self._wikitext_pipeline
        )
        output = pipeline.render(page, self._options())
        normalized = normalize_markdown_layout(output.markdown, self.lang)
        if normalized == output.markdown:
            return output
        return replace(output, markdown=normalized)

    def convert_wiki(self, page: WikiPage) -> str:
        return self.render_document(page).markdown
