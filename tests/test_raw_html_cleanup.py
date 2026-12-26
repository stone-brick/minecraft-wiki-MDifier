from minecraft_wiki_mdifier.rendering.html_extraction import TemplateHtmlParser
from minecraft_wiki_mdifier.rendering.raw_html_cleanup import normalize_raw_html


class TestNormalizeRawHtml:
    def test_table_with_attributes_becomes_gfm_and_keeps_caption(self):
        markdown = (
            "before\n\n"
            '<table class="wikitable">\n<caption>Summary</caption>\n'
            '<thead><tr><th>Name</th><th colspan="2">Values</th></tr></thead>\n'
            '<tbody><tr><td rowspan="2">A</td><td>x</td><td>y</td></tr>'
            "<tr><td>z</td><td></td></tr></tbody>\n</table>\n\nafter\n"
        )
        result = normalize_raw_html(markdown, "en", TemplateHtmlParser())
        assert "<table" not in result and "<td" not in result
        assert "**Summary**" in result
        assert "| Name | Values |  |" in result
        assert "| A | x | y |" in result
        assert "|  | z |  |" in result or "|  | z |  |" in result.replace("  ", " ")
        assert result.startswith("before") and result.rstrip().endswith("after")

    def test_table_inside_fenced_or_inline_code_is_untouched(self):
        markdown = (
            "<table><tr><td>REAL</td></tr></table>\n\n"
            "```html\n<table><tr><td>FENCED</td></tr></table>\n```\n\n"
            "示例 `<table><tr><td>INLINE</td></tr></table>` 保持。\n"
        )
        result = normalize_raw_html(markdown, "en", TemplateHtmlParser())
        assert "<td>REAL</td>" not in result
        assert "| REAL |" in result
        assert "<table><tr><td>FENCED</td></tr></table>" in result
        assert "`<table><tr><td>INLINE</td></tr></table>`" in result

    def test_figure_becomes_markdown_image_and_layout_tags_are_removed(self):
        markdown = (
            "<div>\n"
            '<figure>\n<img src="Cave Game.png" title="Cave game tech test">\n'
            "<figcaption>Cave game tech test</figcaption>\n</figure>\n"
            "</div>\n"
        )
        result = normalize_raw_html(markdown, "en", TemplateHtmlParser())
        assert "<figure" not in result and "<div" not in result and "<img" not in result
        assert "![Cave game tech test](https://minecraft.wiki/images/Cave%20Game.png)" in result

    def test_inline_br_and_code_are_preserved(self):
        markdown = "| A | B<br/>C |\n| --- | --- |\n| `<code>` | value |\n"
        assert normalize_raw_html(markdown, "en", TemplateHtmlParser()) == markdown

    def test_complex_table_with_links_is_normalized(self):
        markdown = (
            '<table class="wikitable"><thead><tr><th>Name</th><th>Value</th></tr></thead>'
            '<tbody><tr><td><p><a href="x">Link</a></p></td>'
            "<td><p><strong>Bold</strong><br/>line</p></td></tr></tbody></table>"
        )
        result = normalize_raw_html(markdown, "zh", TemplateHtmlParser())
        assert "| Name | Value |" in result
        assert "| [Link](x) | **Bold**<br/>line |" in result

    def test_html_table_with_fenced_code_text_in_a_cell_is_still_normalized(self):
        markdown = (
            "<table><thead><tr><th>Name</th><th>Recipe</th></tr></thead><tbody>"
            "<tr><td>Iron</td><td><p>```text\n[A|B] -> C\n```</p></td></tr>"
            "</tbody></table>\n"
        )
        result = normalize_raw_html(markdown, "en", TemplateHtmlParser())
        assert "<table" not in result and "<td" not in result
        assert "| Iron |" in result
        assert "```text" in result

    def test_bare_fence_line_inside_raw_table_does_not_hide_closing_table(self):
        markdown = (
            '<table><tbody><tr><td><p>```\nclass="x" | text\n```\n'
            "tail</p></td><td>ok</td></tr></tbody></table>\n"
        )
        result = normalize_raw_html(markdown, "ja", TemplateHtmlParser())
        assert "<table" not in result and "<td" not in result
        assert "| ok |" in result
