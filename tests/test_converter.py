"""测试 converter.py"""

import base64
from unittest.mock import MagicMock, patch

from minecraft_wiki_mdifier.converter import MarkdownConverter
from minecraft_wiki_mdifier.documents import DocumentKind, DocumentOrigin, RenderOutput
from minecraft_wiki_mdifier.wiki import WikiPage


class TestEncodeCacheValue:
    """实际使用的 TemplateExpander 缓存键编码器测试。"""

    def test_encode_never_contains_pipe(self):
        from minecraft_wiki_mdifier.template_expander import _encode_cache_value

        for value in ["a|b", "x|y|z", "key=value", "{}|[]", "中文|english"]:
            encoded = _encode_cache_value(value)
            assert "|" not in encoded

    def test_encode_decode_roundtrip(self):
        from minecraft_wiki_mdifier.template_expander import _encode_cache_value

        for value in ["simple", "a|b|c", "key=value", "123|456|789"]:
            encoded = _encode_cache_value(value)
            assert base64.urlsafe_b64decode(encoded).decode("utf-8") == value


class TestMarkdownConverter:
    def test_injected_cache_does_not_enable_persistence(self):
        converter = MarkdownConverter(lang="zh", template_cache={})
        assert converter._use_persistent_cache is False

    def test_marker_attributes_exist_and_have_defaults(self):
        converter = MarkdownConverter(lang="zh", use_persistent_cache=False)
        assert converter.template_marker_open == ":::{name}\n"
        assert converter.template_marker_close == "\n:::\n"

    def test_record_unresolved_is_exposed_by_property(self):
        converter = MarkdownConverter(lang="zh", use_persistent_cache=False)
        converter._wikitext_pipeline._record_unresolved("Trade uses")
        assert converter.unresolved_templates == frozenset({"Trade uses"})

    def test_html_page_uses_rendered_markup_renderer(self):
        converter = MarkdownConverter(lang="zh", variant="zh-tw", use_persistent_cache=False)
        page = WikiPage(
            title="鐵錠", content='<div class="mw-parser-output">…</div>', source="html"
        )
        with patch(
            "minecraft_wiki_mdifier.rendering.html_pipeline.html_to_markdown",
            return_value="# 鐵錠\n",
        ) as render_html:
            assert converter.convert_wiki(page) == "# 鐵錠\n"
        render_html.assert_called_once_with(page.content, "zh", converter.html_parser)

    def test_explicit_document_kind_selects_html_pipeline(self):
        converter = MarkdownConverter(lang="zh", use_persistent_cache=False)
        page = WikiPage(
            title="鐵錠",
            content="<div>…</div>",
            source="html",
            origin=DocumentOrigin.OFFICIAL_VARIANT,
        )
        assert page.kind is DocumentKind.RENDERED_HTML
        sentinel = RenderOutput(markdown="# 鐵錠\n")
        converter._html_pipeline.render = MagicMock(return_value=sentinel)
        output = converter.render_document(page)
        assert output is sentinel
        called_page, options = converter._html_pipeline.render.call_args.args
        assert called_page is page
        assert options.lang == "zh"

    def test_legacy_source_infers_document_kind(self):
        assert WikiPage("X", "x", "api").kind is DocumentKind.WIKITEXT
        fallback = WikiPage("X", "<div>…</div>", "html")
        assert fallback.kind is DocumentKind.RENDERED_HTML
        assert fallback.origin is DocumentOrigin.HTML_FALLBACK


class TestCancelThreadSafety:
    """cancel() 和 is_cancelled() 线程安全测试"""

    def test_cancel_is_thread_safe(self):
        import threading

        converter = MarkdownConverter(lang="zh", use_persistent_cache=False)
        converter._cancelled = False

        call_count = {"cancel": 0, "check": 0}
        results = []

        def cancel_repeatedly():
            for _ in range(100):
                converter.cancel()
                call_count["cancel"] += 1

        def check_cancelled_repeatedly():
            for _ in range(100):
                results.append(converter.is_cancelled())
                call_count["check"] += 1

        threads = [
            threading.Thread(target=cancel_repeatedly),
            threading.Thread(target=cancel_repeatedly),
            threading.Thread(target=check_cancelled_repeatedly),
            threading.Thread(target=check_cancelled_repeatedly),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert call_count["check"] == 200
        assert converter.is_cancelled() is True
