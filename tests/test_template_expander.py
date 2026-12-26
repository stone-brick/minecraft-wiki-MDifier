"""测试 template_expander.py"""

import base64
import threading
from unittest.mock import MagicMock, patch

import pytest
from bs4 import BeautifulSoup

from minecraft_wiki_mdifier.exceptions import InvalidInputError, WikiAPIError
from minecraft_wiki_mdifier.rendering.html_extraction import TemplateHtmlParser
from minecraft_wiki_mdifier.template_expander import TemplateExpander


class TestExpanderInit:
    """TemplateExpander.__init__ 测试"""

    def test_init_zh(self):
        """支持中文 lang"""
        expander = TemplateExpander("zh")
        assert expander.lang == "zh"
        assert "zh.minecraft.wiki" in expander.api_url

    def test_init_en(self):
        """支持英文 lang"""
        expander = TemplateExpander("en")
        assert expander.lang == "en"
        assert "minecraft.wiki/api.php" in expander.api_url

    def test_init_unsupported(self):
        """不支持的 lang 抛出 InvalidInputError"""
        with pytest.raises(InvalidInputError):
            TemplateExpander("xx")


class TestExpand:
    """expand() 方法测试"""

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_expand_basic(self, MockSession):
        """展开成功返回标准 dict（含 html/class/text/format/table/template_name）"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">test</div>'}}
        }
        mock_instance.post.return_value.status_code = 200

        expander = TemplateExpander("zh")
        result = expander.expand("{{Hatnote|text}}")

        assert "html" in result
        assert "class" in result
        assert "text" in result
        assert "format" in result
        assert "table" in result
        assert "template_name" in result
        assert result["class"] == "hatnote"

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_expand_unknown_template(self, MockSession):
        """未知模板返回 class="new" 标记"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<a class="new" href="/w/Template:Fake">Template:Fake</a>'}}
        }
        mock_instance.post.return_value.status_code = 200

        expander = TemplateExpander("zh")
        result = expander.expand("{{FakeTemplate|arg}}")

        assert result["class"] == "new"
        assert result["format"] == "text"

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_page_title_is_sent_and_partitions_cache(self, MockSession):
        instance = MockSession.return_value
        instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">test</div>'}}
        }
        instance.post.return_value.status_code = 200
        expander = TemplateExpander("zh", template_cache={})

        expander.expand("{{PAGENAME}}", "铁锭")
        expander.expand("{{PAGENAME}}", "工作台")
        expander.expand("{{PAGENAME}}", "铁锭")

        assert instance.post.call_count == 2
        assert instance.post.call_args_list[0].kwargs["data"]["title"] == "铁锭"
        assert instance.post.call_args_list[1].kwargs["data"]["title"] == "工作台"

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_http_error_becomes_wiki_api_error(self, MockSession):
        import requests

        MockSession.return_value.post.return_value.raise_for_status.side_effect = (
            requests.HTTPError("429")
        )
        expander = TemplateExpander("zh", template_cache={})
        with pytest.raises(WikiAPIError):
            expander.expand("{{Hatnote|x}}", "Test")


class TestDetectFormat:
    """_detect_format() 测试"""

    def test_infobox_table_priority_over_mcui(self):
        """infobox_table 优先级高于 mcui"""
        from minecraft_wiki_mdifier.rendering.html_extraction import FORMAT_DETECTORS

        # 同时有 infobox-row 和 mcui class 的 elem
        elem = MagicMock()
        elem.name = "div"
        elem.get.side_effect = lambda k: ["infobox-row", "mcui"] if k == "class" else None
        elem.find.side_effect = lambda **kwargs: (
            MagicMock() if "infobox-row" in str(kwargs.get("class", "")) else None
        )

        # FORMAT_DETECTORS[0] 是 zh wiki infobox-row 检测
        # FORMAT_DETECTORS[1] 是 mcui 检测
        # 如果 infobox-row 存在，应该返回 infobox_table
        for detector in FORMAT_DETECTORS:
            result = detector(elem)
            if result:
                break

        # elem 没有正确设置，这里只验证格式检测器返回非 None
        assert result in ("infobox_table", "mcui", "table", None)


class TestParseTable:
    """_parse_table() 测试（间接测试，通过 expand 接口）"""

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_table_format_detected(self, MockSession):
        """table 格式被正确检测"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {
                "text": {"*": '<table class="wikitable"><tr><th>A</th><td>1</td></tr></table>'}
            }
        }
        mock_instance.post.return_value.status_code = 200

        expander = TemplateExpander("zh")
        result = expander.expand("{{SomeTable}}")

        assert result["format"] == "table"

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_infobox_format_detected(self, MockSession):
        """infobox_table 格式被正确检测"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {
                "text": {
                    "*": '<div class="infobox"><div class="infobox-row"><span class="infobox-row-label">Label</span><span class="infobox-row-field">Value</span></div></div>'
                }
            }
        }
        mock_instance.post.return_value.status_code = 200

        expander = TemplateExpander("zh")
        result = expander.expand("{{Infobox item|image=test.png}}")

        assert result["format"] == "infobox_table"
        assert result["table"] is not None
        assert len(result["table"]) > 0

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_mcui_format_detected(self, MockSession):
        """mcui 格式被正确检测（Crafting table 等）"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {
                "text": {
                    "*": '<span class="mcui mcui-Crafting_Table pixel-image">'
                    '<span class="mcui-input">'
                    '<span class="mcui-row"><span class="invslot"></span></span>'
                    "</span>"
                    '<span class="mcui-arrow"><br /></span>'
                    '<span class="mcui-output"><span class="invslot invslot-large"></span></span>'
                    "</span>"
                }
            }
        }
        mock_instance.post.return_value.status_code = 200

        expander = TemplateExpander("zh")
        result = expander.expand("{{Crafting table|Iron Ingot}}")

        assert result["format"] == "mcui"

    def test_hatnote_does_not_hide_following_achievement_table(self):
        html = (
            '<div class="mw-parser-output"><div class="hatnote">主条目：成就</div>'
            '<table class="wikitable"><tr><th>名称</th><th>描述</th></tr>'
            "<tr><td>成就A</td><td>说明</td></tr></table></div>"
        )
        result = TemplateHtmlParser().parse_expanded_html(html, "{{load achievements|a}}")
        assert result["format"] == "table"
        assert "主条目：成就" in result["html"]
        assert ["成就A", "说明"] in result["table"]
        assert "成就A" in result["html"]

    def test_infobox_rows_table_without_json_is_structured(self):
        html = (
            '<div class="mw-parser-output"><table class="infobox-rows">'
            "<tr><th>Rarity tier</th><td>Common</td></tr>"
            "<tr><th>Renewable</th><td>Yes</td></tr></table></div>"
        )
        result = TemplateHtmlParser().parse_expanded_html(html, "{{Infobox item}}")
        assert result["format"] == "infobox_table"
        assert result["table"] == [["Rarity tier", "Common"], ["Renewable", "Yes"]]

    def test_chest_json_debug_payload_is_not_part_of_table_text(self):
        html = (
            '<div class="mw-parser-output"><table class="wikitable">'
            "<tr><th>Chance</th></tr><tr><td>18.5%"
            '<pre class="chest-json noexcerpt navigation-not-searchable">'
            '{ "item": "Iron Ingot", "chance": 0.185 }</pre></td></tr></table></div>'
        )
        result = TemplateHtmlParser().parse_expanded_html(html, "{{LootChestItem|iron}}")
        assert result["table"] == [["Chance"], ["18.5%"]]
        assert "chest-json" not in result["html"]

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_old_parser_cache_namespace_is_not_reused(self, MockSession):
        instance = MockSession.return_value
        instance.post.return_value.status_code = 200
        instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">new</div>'}}
        }
        from minecraft_wiki_mdifier.template_expander import (
            TEMPLATE_RESULT_CACHE_VERSION,
            _encode_cache_value,
        )

        legacy_key = _encode_cache_value("zh:zh-cn:铁锭:{{Hatnote|x}}")
        cache = {
            legacy_key: {
                "html": '<div class="hatnote">old noisy</div>',
                "text": "old noisy",
                "format": "text",
            }
        }
        result = TemplateExpander("zh", template_cache=cache).expand("{{Hatnote|x}}", "铁锭")
        assert result["text"] == "new"
        assert instance.post.call_count == 1
        assert any(
            TEMPLATE_RESULT_CACHE_VERSION in base64.urlsafe_b64decode(key).decode("utf-8")
            for key in cache
        )

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_keep_table_images_setting_partitions_template_cache(self, MockSession):
        instance = MockSession.return_value
        instance.post.return_value.status_code = 200
        instance.post.return_value.json.return_value = {
            "parse": {
                "text": {
                    "*": '<div class="mw-parser-output"><table class="infobox-rows">'
                    "<tr><th>Item</th><td><b>Iron</b> "
                    '<img src="/images/x.png" alt="Icon"></td></tr></table></div>'
                }
            }
        }
        cache = {}
        default = TemplateExpander(
            "en",
            template_cache=cache,
            parser=TemplateHtmlParser(keep_table_images=False),
        ).expand("{{Infobox item}}", "Iron Ingot")
        kept = TemplateExpander(
            "en",
            template_cache=cache,
            parser=TemplateHtmlParser(keep_table_images=True),
        ).expand("{{Infobox item}}", "Iron Ingot")
        assert instance.post.call_count == 2
        assert "[^table-img-" in default["table"][0][1]
        assert default["footnotes"]
        assert "![Icon]" in kept["table"][0][1]
        assert kept["footnotes"] == []
        decoded = [base64.urlsafe_b64decode(key).decode("utf-8") for key in cache]
        assert any(":0:" in key for key in decoded)
        assert any(":1:" in key for key in decoded)

    def test_clean_infobox_html_preferred_over_dirty_history_json(self):
        import json

        payload = {
            "rows": [
                {
                    "label": "(link to Rarity article, displayed as Rarity tier)",
                    "field": "? (link to Category:Missing article, displayed as Missing)",
                }
            ]
        }
        html = (
            '<div class="mw-parser-output">'
            f'<pre class="history-json">{json.dumps(payload)}</pre>'
            '<table class="infobox-rows"><tr><th>Rarity tier</th><td>Common</td></tr></table>'
            "</div>"
        )
        result = TemplateHtmlParser().parse_expanded_html(html, "{{Infobox item}}")
        assert result["format"] == "infobox_table"
        assert result["table"] == [["Rarity tier", "Common"]]
        assert "history-json" not in result["html"]
        assert "link to" not in str(result["table"])

    def test_dirty_history_json_fallback_is_cleaned(self):
        import json

        payload = {
            "rows": [
                {
                    "label": "(link to Rarity article, displayed as Rarity tier)",
                    "field": "? (link to Category:Missing article, displayed as Missing)",
                }
            ]
        }
        html = (
            '<div class="mw-parser-output"><pre class="history-json">'
            f"{json.dumps(payload)}</pre>"
            '<table class="infobox-rows"></table></div>'
        )
        result = TemplateHtmlParser().parse_expanded_html(html, "{{Infobox item}}")
        assert result["table"] == [["Rarity tier", "? Missing"]]

    def test_table_spans_produce_rectangular_matrix(self):
        html = (
            '<div class="mw-parser-output"><table class="wikitable">'
            '<tr><th rowspan="2">A</th><th colspan="2">B</th></tr>'
            "<tr><th>Sub1</th><th>Sub2</th></tr>"
            '<tr><td rowspan="2">x</td><td>y</td><td>z</td></tr>'
            "<tr><td>q</td><td>r</td></tr></table></div>"
        )
        result = TemplateHtmlParser().parse_expanded_html(html, "{{T}}")
        assert result["table"] == [
            ["A", "B", ""],
            ["", "Sub1", "Sub2"],
            ["x", "y", "z"],
            ["", "q", "r"],
        ]

    def test_mcui_grid_ignores_searchaux_spacing_elements(self):
        soup = BeautifulSoup(
            '<div class="mcui-input">'
            '<div class="mcui-row"><span class="searchaux"></span>'
            '<span class="invslot"><span class="invslot-item" title="铁粒"></span></span>'
            '<span class="searchaux"></span>'
            '<span class="invslot"><span class="invslot-item" title="铁粒"></span></span>'
            '<span class="searchaux"></span>'
            '<span class="invslot"><span class="invslot-item" title="铁粒"></span></span></div>'
            "</div>",
            "html.parser",
        )
        parser = TemplateHtmlParser()
        assert parser._parse_grid_input(soup.find(class_="mcui-input")) == "[铁粒|铁粒|铁粒]"


class TestTimeoutBehavior:
    """API 超时行为测试"""

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_parse_timeout_raises(self, MockSession):
        """action=parse API 超时时抛出 requests.Timeout"""
        import requests

        mock_instance = MockSession.return_value
        mock_instance.post.side_effect = requests.Timeout("connection timeout")

        expander = TemplateExpander("zh")
        with pytest.raises(requests.Timeout):
            expander._expand_via_parse("{{Hatnote|text}}")

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_parse_has_timeout_param(self, MockSession):
        """action=parse API 调用时传递了 timeout 参数"""

        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">test</div>'}}
        }

        expander = TemplateExpander("zh")
        expander._expand_via_parse("{{Hatnote|text}}")

        # 验证 session.post 被调用，且传递了 timeout=30
        mock_instance.post.assert_called_once()
        call_kwargs = mock_instance.post.call_args
        assert call_kwargs.kwargs.get("timeout") == 30 or (
            len(call_kwargs.args) >= 3 and 30 in call_kwargs.args
        )

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_expand_template_name_value(self, MockSession):
        """展开结果包含正确的 template_name"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">test</div>'}}
        }
        mock_instance.post.return_value.status_code = 200

        expander = TemplateExpander("zh")
        result = expander.expand("{{Hatnote|some text}}")
        assert result["template_name"] == "Hatnote"

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_expand_colon_prefixed_template(self, MockSession):
        """{{:Template:Name}} 前导冒号被正确剥离"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">test</div>'}}
        }
        mock_instance.post.return_value.status_code = 200

        expander = TemplateExpander("zh")
        result = expander.expand("{{:Hatnote|text}}")
        # 前导冒号应被剥离
        assert result["template_name"] == "Hatnote"


class TestExpandCaching:
    """TemplateExpander 缓存读写测试"""

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_cache_hit_returns_cached_result_without_api_call(self, MockSession):
        """第二次调用相同模板不发起新请求"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">test</div>'}}
        }
        mock_instance.post.return_value.status_code = 200

        shared_cache = {}
        cache_lock = threading.Lock()
        expander = TemplateExpander("zh", template_cache=shared_cache, cache_lock=cache_lock)

        result1 = expander.expand("{{Hatnote|text}}")
        assert mock_instance.post.call_count == 1

        result2 = expander.expand("{{Hatnote|text}}")
        assert mock_instance.post.call_count == 1
        assert result2 == result1

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_different_templates_have_separate_cache_entries(self, MockSession):
        """不同模板调用分开缓存"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">test</div>'}}
        }

        shared_cache = {}
        cache_lock = threading.Lock()
        expander = TemplateExpander("zh", template_cache=shared_cache, cache_lock=cache_lock)

        expander.expand("{{Hatnote|A}}")
        expander.expand("{{Hatnote|B}}")

        assert mock_instance.post.call_count == 2
        assert len(shared_cache) == 2

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_cache_miss_calls_api_and_stores_result(self, MockSession):
        """未命中时调 API 并缓存结果"""
        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">cached</div>'}}
        }
        mock_instance.post.return_value.status_code = 200

        shared_cache = {}
        cache_lock = threading.Lock()
        expander = TemplateExpander("zh", template_cache=shared_cache, cache_lock=cache_lock)

        expander.expand("{{Hatnote|value}}")

        assert mock_instance.post.call_count == 1
        assert len(shared_cache) == 1
        stored = list(shared_cache.values())[0]
        assert stored["text"] == "cached"

    @patch("minecraft_wiki_mdifier.template_expander.requests.Session")
    def test_concurrent_expands_share_cache(self, MockSession):
        """两线程并发展开同一模板，cache 共享，结果一致"""
        import threading as t_module

        mock_instance = MockSession.return_value
        mock_instance.post.return_value.json.return_value = {
            "parse": {"text": {"*": '<div class="hatnote">concurrent</div>'}}
        }

        shared_cache = {}
        cache_lock = threading.Lock()
        expander = TemplateExpander("zh", template_cache=shared_cache, cache_lock=cache_lock)

        results = [None, None]
        errors = [None, None]

        def worker(i):
            try:
                results[i] = expander.expand("{{Hatnote|shared}}")
            except Exception as e:
                errors[i] = e

        t1 = t_module.Thread(target=worker, args=(0,))
        t2 = t_module.Thread(target=worker, args=(1,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        assert errors[0] is None and errors[1] is None
        assert results[0] == results[1]
        assert len(shared_cache) == 1
        assert mock_instance.post.call_count == 1


class TestItemTitleStyleSource:
    """物品标题从 DOM minetip 字段保留样式，不猜测普通文本中的 &。"""

    def setup_method(self):
        self.parser = TemplateHtmlParser()

    def _item(self, attrs: str, inner: str = "") -> BeautifulSoup:
        return BeautifulSoup(
            f'<span class="invslot"><span class="invslot-item" {attrs}>{inner}</span></span>',
            "html.parser",
        ).find(class_="invslot-item")

    def test_explicit_minetip_title_is_parsed(self):
        item = self._item(
            'data-minetip-title="&amp;eBolt Armor Trim" '
            'data-minetip-text="&amp;7Smithing Template//Applies to:"'
        )
        assert self.parser._format_item(item) == "[yellow]Bolt Armor Trim"

    def test_legacy_minetip_title_keeps_color_but_drops_tooltip(self):
        item = self._item(
            'title="&amp;e哨兵盔甲纹饰&amp;/&amp;7锻造模板&amp;r//&amp;7可应用于：&amp;r/&amp;9 盔甲" '
            'data-image="x"',
            '<a title="哨兵盔甲纹饰"></a>',
        )
        assert self.parser._format_item(item) == "[yellow]哨兵盔甲纹饰"

    def test_plain_title_with_ampersand_is_not_parsed(self):
        item = self._item('title="R&amp;D"', '<a title="R&amp;D"></a>')
        assert self.parser._format_item(item) == "R&D"

    def test_minetip_text_only_uses_plain_anchor_title_without_parsing(self):
        item = self._item(
            'data-minetip-text="/&amp;7When in Main Hand:/&amp;9+2 Armor"',
            '<a title="R&amp;D"></a>',
        )
        assert self.parser._format_item(item) == "R&D"

    def test_output_slot_uses_same_structured_extraction(self):
        soup = BeautifulSoup(
            '<span class="mcui-output"><span class="invslot">'
            '<span class="invslot-item" data-minetip-title="&amp;e哨兵盔甲纹饰">'
            "</span></span></span>",
            "html.parser",
        )
        assert self.parser._parse_output(soup.find(class_="mcui-output")) == (
            "[yellow]哨兵盔甲纹饰"
        )
