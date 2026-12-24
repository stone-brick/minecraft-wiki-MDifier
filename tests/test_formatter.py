"""测试 MinecraftColorFormatter 的结构化样式解析与普通文本安全。"""

from minecraft_wiki_mdifier.formatters import FormattedRun, MinecraftColorFormatter


class TestStructuredFormatting:
    def setup_method(self):
        self.f = MinecraftColorFormatter()

    def test_color_and_reset_become_structured_runs(self):
        runs = self.f.parse_formatted("&e黄色&r重置")
        assert runs == [
            FormattedRun("黄色", ("yellow",)),
            FormattedRun("重置", ("reset",)),
        ]
        assert self.f.render_formatted(runs) == "[yellow]黄色[reset]重置"

    def test_consecutive_format_codes_stay_ordered(self):
        runs = self.f.parse_formatted("&l&e粗黄")
        assert runs == [FormattedRun("粗黄", ("bold", "yellow"))]
        assert self.f.render_formatted(runs) == "[bold][yellow]粗黄"

    def test_unknown_codes_and_single_slash_are_literal(self):
        runs = self.f.parse_formatted("&j未知 A/B")
        assert self.f.render_formatted(runs) == "&j未知 A/B"

    def test_formatted_linebreak_and_slash_convention_only_in_trusted_parser(self):
        runs = self.f.parse_formatted("第一行&/第二行//第三段")
        assert self.f.render_formatted(runs) == "第一行\n第二行 第三段"

    def test_title_only_drops_minetip_description(self):
        raw = "&e哨兵盔甲纹饰&/&7锻造模板&r//&7可应用于：&r/&9 盔甲"
        assert self.f.format_trusted_title(raw) == "[yellow]哨兵盔甲纹饰"


class TestPlainTextIsNeverGuessedAsMarkup:
    def setup_method(self):
        self.f = MinecraftColorFormatter()

    def test_ampersand_words_and_urls_are_unchanged(self):
        for text in [
            "R&D",
            "AT&T",
            "Q&A",
            "R&R",
            "P&G",
            "AT&T Inc.",
            "Tom & Jerry",
            "https://example.com/a//b",
            "&e不是可信格式字段",
        ]:
            assert self.f.clean(text) == text

    def test_whitespace_normalization_still_works(self):
        assert self.f.clean("  a  b   c  ") == "a b c"
        assert self.f.clean("a  \n  b") == "a\nb"
        assert self.f.clean("") == ""
        assert self.f.clean(None) is None  # type: ignore[arg-type]
