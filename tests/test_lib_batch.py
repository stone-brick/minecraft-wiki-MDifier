"""测试 convert_many 编排（mock WikiFetcher）"""

from types import SimpleNamespace
from unittest.mock import patch

from minecraft_wiki_mdifier.exceptions import NetworkError
from minecraft_wiki_mdifier.wiki import WikiPage


def _make_page(title: str, content: str = "{{Hatnote|x}}") -> WikiPage:
    return WikiPage(title=title, content=content, source="api")


def _make_convert_result(title: str) -> SimpleNamespace:
    """构造 ConvertResult-like 对象（SimpleNamespace 替代）"""
    return SimpleNamespace(title=title, markdown=f"#{title}\nbody", source="api", templates={})


class TestConvertMany:
    def test_lang_validation(self):
        """不支持的 lang 抛 InvalidInputError"""
        from minecraft_wiki_mdifier import convert_many
        from minecraft_wiki_mdifier.exceptions import InvalidInputError

        try:
            convert_many(["X"], lang="xx")
        except InvalidInputError as e:
            assert "xx" in str(e)
        else:
            raise AssertionError("应该抛 InvalidInputError")

    def test_dedup(self):
        """重复标题不去重——dedup 在 CLI 层"""
        from minecraft_wiki_mdifier import convert_many

        with (
            patch("minecraft_wiki_mdifier.lib.WikiFetcher") as MF,
            patch("minecraft_wiki_mdifier.lib._convert_one") as CO,
        ):

            def mock_fetch(titles, **kwargs):
                return [_make_page(t) for t in titles]

            MF.return_value.fetch_many.side_effect = mock_fetch
            CO.side_effect = lambda c, p, t: _make_convert_result(t)
            # convert_many 本身不去重（CLI batch_cmd 负责去重）
            result = convert_many(["A", "A", "B", "A"])
            # 4 次调用 _convert_one（不去重）
            assert CO.call_count == 4
            assert len(result.results) == 4

    def test_failed_aggregation(self):
        """失败页面聚合到 result.failed，含异常类型名"""
        from minecraft_wiki_mdifier import convert_many

        with (
            patch("minecraft_wiki_mdifier.lib.WikiFetcher") as MF,
            patch("minecraft_wiki_mdifier.lib._convert_one") as CO,
        ):

            def mock_fetch(titles, **kwargs):
                return [_make_page(t) for t in titles]

            MF.return_value.fetch_many.side_effect = mock_fetch

            def mock_convert(c, p, t):
                if t == "BAD":
                    raise ValueError("测试失败")
                return _make_convert_result(t)

            CO.side_effect = mock_convert
            result = convert_many(["GOOD", "BAD"])
            assert len(result.results) == 1
            assert len(result.failed) == 1
            title, msg = result.failed[0]
            assert title == "BAD"
            assert "ValueError" in msg
            assert "测试失败" in msg

    def test_progress_callback(self):
        """进度回调被正确调用（顺序不保证，因为 as_completed）"""
        from minecraft_wiki_mdifier import convert_many

        calls = []
        with (
            patch("minecraft_wiki_mdifier.lib.WikiFetcher") as MF,
            patch("minecraft_wiki_mdifier.lib._convert_one") as CO,
        ):

            def mock_fetch(titles, **kwargs):
                return [_make_page(t) for t in titles]

            MF.return_value.fetch_many.side_effect = mock_fetch
            CO.side_effect = lambda c, p, t: _make_convert_result(t)

            def on_progress(done, total, title):
                calls.append((done, total, title))

            convert_many(["A", "B", "C"], on_progress=on_progress)

        # 3 次回调，done 范围 1-3
        assert len(calls) == 3
        done_values = sorted(c[0] for c in calls)
        assert done_values == [1, 2, 3]
        # total 总是 3
        assert all(c[1] == 3 for c in calls)
        # titles 包含 A/B/C
        titles = {c[2] for c in calls}
        assert titles == {"A", "B", "C"}

    def test_unresolved_collection(self):
        """_unresolved 被收集到 result.unresolved"""
        from minecraft_wiki_mdifier import convert_many

        with (
            patch("minecraft_wiki_mdifier.lib.WikiFetcher") as MF,
            patch("minecraft_wiki_mdifier.lib._convert_one") as CO,
            patch("minecraft_wiki_mdifier.lib.MarkdownConverter") as MC,
        ):

            def mock_fetch(titles, **kwargs):
                return [_make_page(t) for t in titles]

            MF.return_value.fetch_many.side_effect = mock_fetch
            CO.side_effect = lambda c, p, t: _make_convert_result(t)
            # 生产 converter 的只读属性（内部 _unresolved 由 _record_unresolved 更新）
            MC.return_value.unresolved_templates = frozenset({"test_template"})
            result = convert_many(["X"])
            assert "test_template" in result.unresolved


class TestConvertDetailed:
    def test_templates_are_populated(self):
        """convert_detailed 返回的 templates 非空"""
        from minecraft_wiki_mdifier import convert_detailed

        with (
            patch("minecraft_wiki_mdifier.lib.WikiFetcher") as MF,
            patch("minecraft_wiki_mdifier.lib.MarkdownConverter") as MC,
        ):
            MF.return_value.fetch.return_value = _make_page("铁锭")
            MC.return_value.convert_wiki.return_value = "# 铁锭\nbody"
            used = {"opaque-key": {"class": "hatnote", "text": "note"}}
            MC.return_value.expander.get_used_cache.return_value = used
            result = convert_detailed("铁锭")
            assert result.templates == used


class TestLanguageResolution:
    @patch("minecraft_wiki_mdifier.lib.WikiFetcher")
    def test_url_language_used_when_lang_omitted(self, MockFetcher):
        from minecraft_wiki_mdifier.lib import _resolve_and_fetch

        page = WikiPage("Iron Ingot", "# x", "api")
        MockFetcher.return_value.fetch.return_value = page
        resolved_page, lang = _resolve_and_fetch("https://minecraft.wiki/wiki/Iron_Ingot", None)
        assert resolved_page is page
        assert lang == "en"
        MockFetcher.assert_called_once_with(lang="en", variant=None)

    @patch("minecraft_wiki_mdifier.lib.WikiFetcher")
    def test_explicit_lang_overrides_url_language(self, MockFetcher):
        from minecraft_wiki_mdifier.lib import _resolve_and_fetch

        MockFetcher.return_value.fetch.return_value = WikiPage("X", "x", "api")
        assert _resolve_and_fetch("https://minecraft.wiki/wiki/Iron_Ingot", "zh")[1] == "zh"
        MockFetcher.assert_called_once_with(lang="zh", variant=None)

    @patch("minecraft_wiki_mdifier.lib.WikiFetcher")
    def test_plain_title_uses_config_language(self, MockFetcher, monkeypatch):
        from minecraft_wiki_mdifier import lib as lib_mod
        from minecraft_wiki_mdifier.lib import _resolve_and_fetch

        monkeypatch.setitem(lib_mod._config, "lang", "en")
        MockFetcher.return_value.fetch.return_value = WikiPage("X", "x", "api")
        assert _resolve_and_fetch("Iron Ingot", None)[1] == "en"

    @patch("minecraft_wiki_mdifier.lib.WikiFetcher")
    def test_variant_is_forwarded_to_fetcher(self, MockFetcher):
        from minecraft_wiki_mdifier.lib import _resolve_and_fetch

        MockFetcher.return_value.fetch.return_value = WikiPage("鐵錠", "<div>...</div>", "html")
        page, lang = _resolve_and_fetch("铁锭", "zh", "zh-tw")
        assert lang == "zh"
        assert page.source == "html"
        MockFetcher.assert_called_once_with(lang="zh", variant="zh-tw")

    @patch("minecraft_wiki_mdifier.lib._convert_one")
    @patch("minecraft_wiki_mdifier.lib.WikiFetcher")
    def test_batch_variant_fetches_rendered_html(self, MockFetcher, mock_convert):
        from minecraft_wiki_mdifier import convert_many

        MockFetcher.return_value.fetch_many.return_value = [
            WikiPage("鐵錠", '<div class="mw-parser-output">…</div>', "html")
        ]
        mock_convert.return_value = SimpleNamespace(title="鐵錠", markdown="…")
        result = convert_many(["铁锭"], lang="zh", variant="zh-tw", template_cache={})
        MockFetcher.assert_called_once_with(lang="zh", variant="zh-tw")
        assert len(result.results) == 1


class TestBatchFailureAndIsolation:
    @patch("minecraft_wiki_mdifier.lib.save_cache")
    def test_empty_batch_returns_empty_without_touching_cache(self, mock_save):
        from minecraft_wiki_mdifier import convert_many

        result = convert_many([])
        assert result.results == [] and result.failed == [] and result.unresolved == []
        mock_save.assert_not_called()

    @patch("minecraft_wiki_mdifier.lib.WikiFetcher")
    def test_original_fetch_exception_is_preserved(self, MockFetcher):
        from minecraft_wiki_mdifier import convert_many

        MockFetcher.return_value.fetch_many.return_value = [NetworkError("offline")]
        result = convert_many(["A"], template_cache={})
        assert result.results == []
        assert result.failed[0][0] == "A"
        assert result.failed[0][1].startswith("NetworkError: offline")

    def test_injected_cache_is_not_flushed(self):
        from minecraft_wiki_mdifier import lib as lib_mod

        shared = {}
        with (
            patch.object(
                lib_mod, "_resolve_and_fetch", return_value=(WikiPage("A", "x", "api"), "zh")
            ),
            patch.object(lib_mod, "MarkdownConverter") as MockConverter,
        ):
            MockConverter.return_value.convert_wiki.return_value = "markdown"
            assert lib_mod.convert("A", template_cache=shared) == "markdown"
            assert MockConverter.call_args.kwargs["template_cache"] is shared
            assert MockConverter.call_args.kwargs["use_persistent_cache"] is False
            MockConverter.return_value.flush_cache.assert_not_called()

    def test_html_variant_does_not_load_or_flush_template_cache(self):
        from minecraft_wiki_mdifier import lib as lib_mod
        from minecraft_wiki_mdifier.documents import DocumentOrigin

        page = WikiPage("鐵錠", "<div>…</div>", "html", origin=DocumentOrigin.OFFICIAL_VARIANT)
        with (
            patch.object(lib_mod, "_resolve_and_fetch", return_value=(page, "zh")),
            patch.object(lib_mod, "get_or_load_persistent_cache") as mock_load,
            patch.object(lib_mod, "MarkdownConverter") as MockConverter,
        ):
            MockConverter.return_value.convert_wiki.return_value = "markdown"
            assert lib_mod.convert("铁锭", lang="zh", variant="zh-tw") == "markdown"
            mock_load.assert_not_called()
            assert MockConverter.call_args.kwargs["use_persistent_cache"] is False
            MockConverter.return_value.flush_cache.assert_not_called()
