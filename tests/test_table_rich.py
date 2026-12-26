import re

from bs4 import BeautifulSoup

from minecraft_wiki_mdifier.rendering.html_extraction import (
    TemplateHtmlParser,
    extract_cell_markdown,
)
from minecraft_wiki_mdifier.rendering.html_page import html_to_markdown
from minecraft_wiki_mdifier.rendering.template_renderers import (
    _render_table_grid,
    _render_template_to_markdown,
)


def _infobox_with_reference():
    return (
        '<div class="mw-parser-output"><table class="infobox-rows">'
        "<tr><th>Written in</th><td><b>Java</b> and <code>JVM</code> "
        '<sup class="reference" id="cite_ref-java_1-0"><a href="#cite_note-java-1">[1]</a></sup>'
        "</td></tr>"
        '<tr><td class="infobox-footer" colspan="2"><b>Notes</b>'
        '<div class="mw-references-wrap"><ol class="references">'
        '<li id="cite_note-java-1"><span class="mw-cite-backlink">↑</span>'
        '<span class="reference-text"><a href="https://example.org/java">Java site</a></span></li>'
        "</ol></div></td></tr></table></div>"
    )


def test_rich_cell_keeps_bold_italic_code_and_link_but_drops_titles():
    soup = BeautifulSoup(
        "<td><b>Bold</b> and <i>italic</i>, <code>a_b</code> "
        '<a href="/w/Iron_Ingot" title="tooltip">Iron Ingot</a><br/>next</td>',
        "html.parser",
    )
    result = extract_cell_markdown(soup.td)
    assert result == ("**Bold** and *italic*, `a_b` [Iron Ingot](/w/Iron_Ingot)\nnext")
    assert "tooltip" not in result
    assert "\\_" not in result


def test_infobox_reference_becomes_table_footnote_not_footer_row():
    parser = TemplateHtmlParser()
    parsed = parser.parse_expanded_html(_infobox_with_reference(), "{{Infobox program}}")
    assert parsed["table"][0][0] == "Written in"
    marker = parsed["table"][0][1]
    assert "**Java**" in marker and "`JVM`" in marker
    assert re.search(r"\[\^table-ref-[0-9a-f]{8}-java-1-[0-9a-f]{8}\]$", marker)
    assert len(parsed["table"]) == 1
    assert len(parsed["footnotes"]) == 1
    label, text = parsed["footnotes"][0]
    assert f"[^{label}]" in marker
    assert "[Java site](https://example.org/java)" in text

    rendered = _render_template_to_markdown(parsed, "en")
    assert ":::Infobox program\n| Written in |" in rendered
    assert re.search(r"\[\^table-ref-[0-9a-f]{8}-java-1-[0-9a-f]{8}\]", rendered)
    table_end = rendered.index("\n\n[^table-ref-")
    definition = rendered[table_end:]
    assert "[Java site](https://example.org/java)" in definition
    assert rendered.rstrip().endswith(":::")
    assert table_end < rendered.rfind("\n:::")
    assert "↑" not in rendered
    assert "Notes" not in rendered


def test_html_page_table_preserves_formatting_and_moves_reference_after_table():
    html = _infobox_with_reference().replace(
        "<tr><th>Written in</th>",
        '<tr><th><a href="/w/Java_(language)">Language</a></th>',
    )
    rendered = html_to_markdown(html, "en", TemplateHtmlParser())
    assert "[Language](Java_(language))" in rendered
    assert "**Java**" in rendered
    assert "`JVM`" in rendered
    assert "[Java site](https://example.org/java)" in rendered
    # Definition appears after the table's final row, not in a Notes row.
    assert "Notes" not in rendered
    table_line = next(line for line in rendered.splitlines() if line.startswith("| [Language]"))
    assert re.search(r"\[\^table-ref-[0-9a-f]{8}-java-1-[0-9a-f]{8}\]", table_line)
    definition_line = next(
        line for line in rendered.splitlines() if line.startswith("[^table-ref-")
    )
    assert "[Java site]" in definition_line
    assert rendered.index(definition_line) > rendered.index(table_line)


def test_table_grid_preserves_rich_text_and_footnote(tmp_path):
    html = (
        "<table><tr><th>Name</th><th>Note</th></tr>"
        '<tr><td><a href="/w/Iron_Ingot"><strong>Iron Ingot</strong></a></td>'
        '<td>value <sup class="reference"><a href="#cite_note-x-1">[1]</a></sup></td></tr>'
        "<tr><td>Plain</td><td><code>x_y</code></td></tr></table>"
        '<div class="mw-references-wrap"><ol class="references">'
        '<li id="cite_note-x-1"><span class="reference-text">'
        "Note <i>text</i></span></li></ol></div>"
    )
    result = _render_table_grid({"html": html, "template_name": "TestTable"}, "en")
    assert "| [**Iron Ingot**](/w/Iron_Ingot) | value [^table-ref-" in result
    assert "-x-1-" in result
    assert "| Plain | `x_y` |" in result
    assert re.search(r"\n\n\[\^table-ref-[0-9a-f]{8}-x-1-[0-9a-f]{8}\]:", result)
    assert "Note *text*" in result


def test_navbox_is_removed_but_sibling_content_remains():
    html = (
        '<div class="mw-parser-output"><p>Keep this.</p>'
        '<table class="navbox"><tr><td>Navigation</td></tr></table>'
        '<div class="toc">Contents</div><div class="catlinks">Category</div></div>'
    )
    parser = TemplateHtmlParser()
    parsed = parser.parse_expanded_html(html, "{{Navbox blocks}}")
    assert "Keep this." in parsed["html"]
    for noise in ("Navigation", "Contents", "Category"):
        assert noise not in parsed["html"]

    assert (
        _render_template_to_markdown({"template_name": "Navbox blocks", "html": html}, "en") == ""
    )


def test_html_page_removes_table_navbox_before_converting_tables():
    html = (
        '<div class="mw-parser-output"><p>Keep.</p>'
        '<table class="navbox"><tr><td>Navigation noise</td></tr></table>'
        '<table class="wikitable"><tr><th>Name</th><th>Value</th></tr>'
        "<tr><td><b>Iron</b></td><td>1</td></tr></table></div>"
    )
    rendered = html_to_markdown(html, "en", TemplateHtmlParser())
    assert "Keep." in rendered
    assert "Navigation noise" not in rendered
    assert "| **Iron** | 1 |" in rendered
