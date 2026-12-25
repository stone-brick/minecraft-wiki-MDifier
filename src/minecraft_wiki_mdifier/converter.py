"""
Markdown 转换器

Wikitext → pypandoc 预处理 → 模板展开 → 渲染
"""

import threading

from minecraft_wiki_mdifier import pandoc_trimmer
from minecraft_wiki_mdifier.template_expander import TemplateExpander
from minecraft_wiki_mdifier.wiki import WikiPage

DEFAULT_MARKER_OPEN = ":::{name}\n"
DEFAULT_MARKER_CLOSE = "\n:::\n"


class MarkdownConverter:
    """Markdown 转换器（精简包装器）"""

    def __init__(
        self,
        lang: str = "zh",
        variant: str | None = None,
        template_cache: dict | None = None,
        use_persistent_cache: bool | None = None,
    ):
        self.lang = lang
        self.variant = variant
        self.template_marker_open = DEFAULT_MARKER_OPEN
        self.template_marker_close = DEFAULT_MARKER_CLOSE
        if use_persistent_cache is None:
            # 调用方注入字典时默认只做内存共享，不覆盖磁盘缓存。
            use_persistent_cache = template_cache is None
        self._use_persistent_cache = use_persistent_cache
        # 跨页共享的模板缓存（外部注入实现多批次共享）
        if template_cache is not None:
            self._template_cache = template_cache
        elif use_persistent_cache:
            from minecraft_wiki_mdifier.cache import load_cache

            self._template_cache = load_cache()
        else:
            self._template_cache = {}
        self._cache_lock = threading.Lock()
        # 未展开的模板名（驼峰映射缺失或模板不存在）
        self._unresolved: set[str] = set()
        self._unresolved_lock = threading.Lock()
        # 取消标志（convert_many 检查）
        self._cancelled = False
        self._cancel_lock = threading.Lock()
        self.expander = TemplateExpander(
            lang=lang,
            variant=variant,
            template_cache=self._template_cache,
            cache_lock=self._cache_lock,
        )

    def cancel(self) -> None:
        """请求取消批量转换（仅 convert_many 有效）"""
        with self._cancel_lock:
            self._cancelled = True

    @property
    def unresolved_templates(self) -> frozenset[str]:
        with self._unresolved_lock:
            return frozenset(self._unresolved)

    def _record_unresolved(self, name: str) -> None:
        with self._unresolved_lock:
            self._unresolved.add(name)

    def is_cancelled(self) -> bool:
        with self._cancel_lock:
            return self._cancelled

    def flush_cache(self) -> None:
        if not self._use_persistent_cache:
            return
        from minecraft_wiki_mdifier.cache import save_cache

        with self._cache_lock:
            save_cache(self._template_cache)

    def convert_wiki(self, page: WikiPage) -> str:
        if page.source == "html":
            return pandoc_trimmer.html_to_markdown(page.content, self.lang, self.expander)
        return self._convert_wikitext(page.content, page.title)

    def _convert_wikitext(self, wikitext: str, title: str) -> str:
        return pandoc_trimmer.wikitext_to_format(
            wikitext,
            self.expander,
            title,
            "commonmark_x",
            self.lang,
            marker_open=self.template_marker_open,
            marker_close=self.template_marker_close,
            on_unresolved=self._record_unresolved,
        )
