"""wikitext → Pandoc → 模板展开 → Markdown pipeline。"""

from __future__ import annotations

import threading

from minecraft_wiki_mdifier import pandoc_trimmer
from minecraft_wiki_mdifier.documents import RenderOptions, RenderOutput
from minecraft_wiki_mdifier.rendering.raw_html_cleanup import normalize_raw_html
from minecraft_wiki_mdifier.template_expander import TemplateExpander
from minecraft_wiki_mdifier.wiki import WikiPage


class WikitextPipeline:
    def __init__(self, expander: TemplateExpander):
        self.expander = expander
        self._unresolved: set[str] = set()
        self._unresolved_lock = threading.Lock()

    @property
    def unresolved_templates(self) -> frozenset[str]:
        with self._unresolved_lock:
            return frozenset(self._unresolved)

    def _record_unresolved(self, name: str) -> None:
        with self._unresolved_lock:
            self._unresolved.add(name)

    def render(self, page: WikiPage, options: RenderOptions) -> RenderOutput:
        markdown = pandoc_trimmer.wikitext_to_format(
            page.content,
            self.expander,
            page.title,
            "commonmark_x",
            options.lang,
            marker_open=options.marker_open,
            marker_close=options.marker_close,
            on_unresolved=self._record_unresolved,
        )
        markdown = normalize_raw_html(markdown, options.lang, self.expander.parser)
        return RenderOutput(
            markdown=markdown,
            unresolved=self.unresolved_templates,
            templates=self.expander.get_used_cache(),
            uses_template_cache=True,
        )
