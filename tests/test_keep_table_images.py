from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from minecraft_wiki_mdifier import config as config_mod
from minecraft_wiki_mdifier import lib
from minecraft_wiki_mdifier.cli import main
from minecraft_wiki_mdifier.config import load_config, save_config
from minecraft_wiki_mdifier.rendering.html_extraction import TemplateHtmlParser
from minecraft_wiki_mdifier.rendering.html_page import html_to_markdown
from minecraft_wiki_mdifier.rendering.markdown_layout import normalize_markdown_layout
from minecraft_wiki_mdifier.rendering.template_renderers import _render_template_to_markdown
from minecraft_wiki_mdifier.wiki import WikiPage

_TABLE_WITH_IMAGE = (
    '<div class="mw-parser-output"><table class="infobox-rows">'
    "<tr><th>Item</th><td><b>Iron Ingot</b> "
    '<a href="/w/Iron_Ingot"><span class="sprite-file">'
    '<img src="/images/a.png?x" alt="Icon"></span>Iron</a></td></tr></table></div>'
)


def test_table_images_default_to_footnote_reference():
    parser = TemplateHtmlParser()
    parsed = parser.parse_expanded_html(_TABLE_WITH_IMAGE, "{{Infobox item}}")
    row = parsed["table"][0][1]
    assert "**Iron Ingot**" in row
    assert "![Icon]" not in row
    assert "[^table-img-" in row
    assert len(parsed["footnotes"]) == 1
    label, text = parsed["footnotes"][0]
    assert label.startswith("table-img-")
    assert text == "![Icon](/images/a.png?x)"

    rendered = normalize_markdown_layout(_render_template_to_markdown(parsed, "en"), "en")
    assert "| **Iron Ingot** [Iron](/w/Iron_Ingot)" not in rendered
    assert "[Iron](Iron_Ingot)" in rendered
    assert f"[^{label}]: ![Icon](https://minecraft.wiki/images/a.png?x)" in rendered
    assert rendered.index("[^table-img-") < rendered.index(f"[^{label}]:")


def test_keep_table_images_true_keeps_icon_in_cell_without_footnote():
    parser = TemplateHtmlParser(keep_table_images=True)
    parsed = parser.parse_expanded_html(_TABLE_WITH_IMAGE, "{{Infobox item}}")
    row = parsed["table"][0][1]
    assert "![Icon](/images/a.png?x)" in row
    assert "[![Icon](/images/a.png?x)Iron](/w/Iron_Ingot)" in row
    assert parsed["footnotes"] == []
    assert parsed["keep_table_images"] is True


def test_keep_table_images_uses_parent_title_when_img_alt_is_empty():
    html = (
        '<div class="mw-parser-output"><table class="wikitable"><tr><th>A</th></tr>'
        '<tr><td><a href="/w/Iron" title="Iron">'
        '<span class="sprite-file"><img src="/images/b.png"></span></a></td></tr></table></div>'
    )
    rendered = html_to_markdown(html, "en", TemplateHtmlParser(keep_table_images=True))
    assert "[![Iron](" in rendered
    assert "https://minecraft.wiki/images/b.png" in rendered


def test_html_variant_table_image_follows_keep_table_images():
    html = _TABLE_WITH_IMAGE.replace('class="infobox-rows"', 'class="wikitable"')
    default = html_to_markdown(html, "en", TemplateHtmlParser())
    assert "[^table-img-" in default
    assert "![Icon](https://minecraft.wiki/images/a.png?x)" in default
    assert default.count("![Icon]") == 1  # only the footnote definition

    kept = html_to_markdown(html, "en", TemplateHtmlParser(keep_table_images=True))
    assert "![Icon](https://minecraft.wiki/images/a.png?x)" in kept
    assert "[^table-img-" not in kept


def test_config_keep_table_images_default_false_and_typed(monkeypatch):
    assert load_config()["keep_table_images"] is False
    save_config("keep_table_images", "true")
    assert load_config()["keep_table_images"] is True
    monkeypatch.setenv("MDIFFER_KEEP_TABLE_IMAGES", "false")
    cfg, sources = config_mod.load_config_with_sources()
    assert cfg["keep_table_images"] is False
    assert sources["keep_table_images"] == "env"


@patch("minecraft_wiki_mdifier.lib.MarkdownConverter")
@patch("minecraft_wiki_mdifier.lib._resolve_and_fetch")
def test_convert_functions_pass_keep_table_images_option(mock_fetch, MockConverter):
    mock_fetch.return_value = (WikiPage("Page", "x", "api", revid=1), "en")
    MockConverter.return_value.convert_wiki.return_value = "markdown"
    MockConverter.return_value.expander.get_used_cache.return_value = {}

    assert lib.convert("Page", lang="en", keep_table_images=True) == "markdown"
    assert MockConverter.call_args.kwargs["keep_table_images"] is True
    assert lib.convert_detailed("Page", lang="en", keep_table_images=False).markdown == "markdown"
    assert MockConverter.call_args.kwargs["keep_table_images"] is False

    lib._config["keep_table_images"] = True
    lib.convert("Page", lang="en")
    assert MockConverter.call_args.kwargs["keep_table_images"] is True


def test_cli_convert_keep_table_images_overrides_config():
    cfg = config_mod.DEFAULT_CONFIG.copy()
    cfg["keep_table_images"] = True
    runner = CliRunner()
    with (
        patch("minecraft_wiki_mdifier.cli.load_config_with_sources", return_value=(cfg, {})),
        patch("minecraft_wiki_mdifier.cli.convert", return_value="markdown") as mock_convert,
    ):
        assert runner.invoke(main, ["convert", "Page"]).exit_code == 0
        assert mock_convert.call_args.kwargs["keep_table_images"] is True
        assert runner.invoke(main, ["convert", "Page", "--no-keep-table-images"]).exit_code == 0
        assert mock_convert.call_args.kwargs["keep_table_images"] is False


def test_cli_batch_forwards_keep_table_images_to_converter_factory():
    cfg = config_mod.DEFAULT_CONFIG.copy()
    cfg["keep_table_images"] = True
    batch_result = MagicMock(results=[], failed=[], unresolved=[])
    runner = CliRunner()
    with (
        patch("minecraft_wiki_mdifier.cli.load_config_with_sources", return_value=(cfg, {})),
        patch("minecraft_wiki_mdifier.cli.convert_many", return_value=batch_result) as mock_batch,
    ):
        result = runner.invoke(
            main,
            [
                "batch",
                "-t",
                "Page",
                "--no-progress",
                "--marker-format",
                "<<{name}>>||<</{name}>>",
            ],
        )
    assert result.exit_code == 0, result.output
    assert mock_batch.call_args.kwargs["keep_table_images"] is True
    factory = mock_batch.call_args.kwargs["converter_factory"]
    converter = factory("en", None, {})
    assert converter.html_parser.keep_table_images is True
