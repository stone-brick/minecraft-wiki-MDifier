from minecraft_wiki_mdifier.rendering.markdown_layout import (
    normalize_markdown_layout,
    normalize_markdown_links,
)


class TestMarkdownLayout:
    def test_internal_links_are_relative_and_external_links_absolute(self):
        text = (
            "[Iron](https://minecraft.wiki/w/Iron_Ingot#Usage) "
            "[中文](https://minecraft.wiki/wiki/%E9%93%81%E9%94%AD) "
            "[完](https://minecraft.wiki/w/Page_(x)) "
            "[站外](https://example.com/a) [协议](//example.org/b) "
            "![图](https://minecraft.wiki/images/x.png)"
        )
        assert normalize_markdown_links(text, "en") == (
            "[Iron](Iron_Ingot#Usage) [中文](铁锭) [完](Page_(x)) "
            "[站外](https://example.com/a) [协议](https://example.org/b) "
            "![图](https://minecraft.wiki/images/x.png)"
        )

    def test_relative_short_urls_are_normalized_only_for_current_site(self):
        text = "[a](/w/Iron_Ingot) [b](/wiki/Iron_Ingot) [c](https://zh.minecraft.wiki/w/铁锭)"
        assert normalize_markdown_links(text, "en") == (
            "[a](Iron_Ingot) [b](Iron_Ingot) [c](https://zh.minecraft.wiki/w/铁锭)"
        )

    def test_link_normalization_skips_code_in_layout_normalization(self):
        text = "`[x](https://minecraft.wiki/w/Iron_Ingot)`\n\n```text\n[y](https://minecraft.wiki/w/X)\n```\n"
        result = normalize_markdown_layout(text, "en")
        assert "`[x](https://minecraft.wiki/w/Iron_Ingot)`" in result
        assert "[y](https://minecraft.wiki/w/X)" in result

    def test_collapses_excess_blank_lines_but_keeps_paragraph_break(self):
        text = "First paragraph.\n\n\n\nSecond paragraph.\n\n\n\n\nThird.\n"
        assert normalize_markdown_layout(text) == (
            "First paragraph.\n\nSecond paragraph.\n\nThird.\n"
        )

    def test_removes_empty_template_fence_but_keeps_nonempty_fence(self):
        text = ":::Tr\n\n:::\n\n:::Infobox item\n| Rarity | Common |\n:::\n"
        result = normalize_markdown_layout(text)
        assert ":::Tr" not in result
        assert ":::Infobox item\n| Rarity | Common |\n:::" in result

    def test_clears_empty_language_marker_and_resolves_simple_variant(self):
        text = "## 命令-{}-列表\n\n开始或结束-{zh-cn:刻分析器;zh-tw:刻點分析器;}-\n"
        assert normalize_markdown_layout(text, "zh") == "## 命令列表\n\n开始或结束刻分析器\n"

    def test_does_not_touch_markers_or_spaces_inside_code(self):
        text = (
            "```text\n"
            ":::name\n"
            "line with two spaces  \n"
            "blank line follows\n\n\n"
            "-{}- {{x}}\n"
            "```\n\n"
            "inline `-{}-` and `:::empty` stay\n"
        )
        result = normalize_markdown_layout(text)
        assert ":::name\nline with two spaces  \nblank line follows\n\n\n-{}- {{x}}" in result
        assert "`-{}-`" in result
        assert "`:::empty`" in result

    def test_trailing_space_cleanup_keeps_markdown_hard_break(self):
        text = "## heading   \n\nnormal line \n\nhard break  \nnext\n"
        assert normalize_markdown_layout(text) == (
            "## heading\n\nnormal line\n\nhard break  \nnext\n"
        )

    def test_code_block_at_end_does_not_get_extra_blank_line(self):
        text = "before\n\n```text\ncode\n```\n\n\n"
        result = normalize_markdown_layout(text)
        assert result == "before\n\n```text\ncode\n```\n"
