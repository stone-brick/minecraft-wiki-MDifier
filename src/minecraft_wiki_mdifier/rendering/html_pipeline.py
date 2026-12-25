"""官方 variant / 降级 HTML → 清洗 → Markdown pipeline。"""

from __future__ import annotations

from minecraft_wiki_mdifier.documents import RenderOptions, RenderOutput
from minecraft_wiki_mdifier.rendering.html_extraction import TemplateHtmlParser
from minecraft_wiki_mdifier.rendering.html_page import html_to_markdown
from minecraft_wiki_mdifier.wiki import WikiPage


class RenderedHtmlPipeline:
    def __init__(self, parser: TemplateHtmlParser):
        self.parser = parser

    def render(self, page: WikiPage, options: RenderOptions) -> RenderOutput:
        return RenderOutput(
            markdown=html_to_markdown(page.content, options.lang, self.parser),
            templates=None,
            uses_template_cache=False,
        )
