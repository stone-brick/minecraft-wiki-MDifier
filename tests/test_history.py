from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests
from click.testing import CliRunner

from minecraft_wiki_mdifier import compare_revisions, convert_detailed
from minecraft_wiki_mdifier import history as history_api
from minecraft_wiki_mdifier.cli import main
from minecraft_wiki_mdifier.documents import DocumentOrigin
from minecraft_wiki_mdifier.exceptions import InvalidInputError, PageNotFoundError
from minecraft_wiki_mdifier.lib import (
    CompareResult,
    ConvertResult,
    HistoryResult,
    RevisionInfo,
    _resolve_and_fetch,
)
from minecraft_wiki_mdifier.wiki import WikiFetcher, WikiPage, parse_url, parse_url_info


def _response(status_code=200, json_data=None):
    response = MagicMock(spec=requests.Response)
    response.status_code = status_code
    response.json.return_value = json_data
    return response


class TestHistoricalURL:
    def test_parse_url_info_extracts_oldid_and_compatible_tuple(self):
        url = "https://minecraft.wiki/w/Java_Edition_protocol/Packets?oldid=3447129#History"
        info = parse_url_info(url)
        assert info.lang == "en"
        assert info.title == "Java_Edition_protocol/Packets"
        assert info.oldid == 3447129
        assert parse_url(url) == ("en", "Java_Edition_protocol/Packets")

    @pytest.mark.parametrize("query", ["oldid=0", "oldid=-1", "oldid=abc", "oldid="])
    def test_invalid_oldid_is_rejected(self, query):
        with pytest.raises(InvalidInputError):
            parse_url_info(f"https://minecraft.wiki/w/Page?{query}")

    def test_multiple_oldids_are_rejected(self):
        with pytest.raises(InvalidInputError):
            parse_url_info("https://minecraft.wiki/w/Page?oldid=1&oldid=2")


class TestHistoricalFetch:
    @patch("minecraft_wiki_mdifier.wiki.requests.Session")
    def test_wikitext_fetch_uses_oldid_and_records_revid(self, MockSession):
        session = MockSession.return_value
        session.get.return_value = _response(
            json_data={"parse": {"title": "Page", "wikitext": {"*": "old text"}, "revid": 42}}
        )
        page = WikiFetcher("en").fetch("IgnoredTitle", oldid=42)
        params = session.get.call_args.kwargs["params"]
        assert params["action"] == "parse"
        assert params["oldid"] == "42"
        assert params["prop"] == "wikitext"
        assert "page" not in params
        assert page.content == "old text"
        assert page.revid == 42
        assert page.origin is DocumentOrigin.API_WIKITEXT

    @patch("minecraft_wiki_mdifier.wiki.requests.Session")
    def test_variant_html_fetch_accepts_oldid(self, MockSession):
        session = MockSession.return_value
        session.get.return_value = _response(
            json_data={"parse": {"title": "鐵錠", "text": {"*": "<div>old</div>"}, "revid": 7}}
        )
        page = WikiFetcher("zh", variant="zh-tw").fetch("铁锭", oldid=7)
        params = session.get.call_args.kwargs["params"]
        assert params["oldid"] == "7"
        assert params["variant"] == "zh-tw"
        assert params["prop"] == "text"
        assert page.revid == 7
        assert page.origin is DocumentOrigin.OFFICIAL_VARIANT

    def test_oldid_failure_never_falls_back_to_latest_html(self):
        fetcher = WikiFetcher("zh")
        fetcher.fetch_via_api = MagicMock(side_effect=PageNotFoundError("old missing"))
        fetcher.fetch_via_html = MagicMock()
        with pytest.raises(PageNotFoundError):
            fetcher.fetch("铁锭", oldid=5)
        fetcher.fetch_via_html.assert_not_called()

    @pytest.mark.parametrize("oldid", [0, -1, True, "42"])
    def test_invalid_oldid_is_rejected(self, oldid):
        with pytest.raises(InvalidInputError):
            WikiFetcher("en").fetch("Page", oldid=oldid)

    def test_fetch_many_passes_oldids_per_item(self):
        fetcher = WikiFetcher("en")
        seen = []

        def fake_fetch(title, oldid=None):
            seen.append((title, oldid))
            return WikiPage(title, "x", "api", revid=oldid)

        fetcher.fetch = fake_fetch
        pages = fetcher.fetch_many(["A", "B"], max_workers=1, oldids=[10, None])
        assert seen == [("A", 10), ("B", None)]
        assert [page.revid for page in pages] == [10, None]


class TestHistoryFetch:
    @patch("minecraft_wiki_mdifier.wiki.requests.Session")
    def test_history_paginates_and_parses_metadata(self, MockSession):
        session = MockSession.return_value
        first = {
            "query": {
                "pages": [
                    {
                        "pageid": 290319,
                        "title": "Packets",
                        "revisions": [
                            {
                                "revid": 30,
                                "parentid": 29,
                                "timestamp": "2026-02-21T16:43:50Z",
                                "user": "Alice",
                                "comment": "fix",
                                "size": 100,
                                "tags": ["mobile edit"],
                            },
                            {
                                "revid": 29,
                                "timestamp": "2026-02-20T00:00:00Z",
                                "user": "Bob",
                                "comment": "",
                                "size": 90,
                            },
                        ],
                    }
                ]
            },
            "continue": {"rvcontinue": "next-token"},
        }
        second = {
            "query": {
                "pages": [
                    {
                        "pageid": 290319,
                        "title": "Packets",
                        "revisions": [
                            {
                                "revid": 28,
                                "parentid": 27,
                                "timestamp": "2026-02-19T00:00:00Z",
                                "user": "Carol",
                                "comment": "older",
                                "size": 80,
                                "tags": [],
                            }
                        ],
                    }
                ]
            }
        }
        session.get.side_effect = [_response(json_data=first), _response(json_data=second)]
        result = WikiFetcher("en").fetch_history("Packets", limit=3)
        assert result.title == "Packets"
        assert result.pageid == 290319
        assert [revision.revid for revision in result.revisions] == [30, 29, 28]
        assert result.revisions[0].tags == ("mobile edit",)
        assert result.revisions[1].parentid is None
        first_params = session.get.call_args_list[0].kwargs["params"]
        second_params = session.get.call_args_list[1].kwargs["params"]
        assert first_params["rvprop"] == "ids|timestamp|user|comment|size|tags"
        assert first_params["rvlimit"] == "3"
        assert second_params["rvlimit"] == "1"
        assert second_params["rvcontinue"] == "next-token"

    @patch("minecraft_wiki_mdifier.wiki.requests.Session")
    def test_history_missing_page(self, MockSession):
        MockSession.return_value.get.return_value = _response(
            json_data={"query": {"pages": [{"title": "Missing", "missing": True}]}}
        )
        with pytest.raises(PageNotFoundError):
            WikiFetcher("en").fetch_history("Missing")

    def test_history_rejects_nonpositive_limit(self):
        with pytest.raises(InvalidInputError):
            WikiFetcher("en").fetch_history("Page", limit=0)


class TestHistoricalLibrary:
    @patch("minecraft_wiki_mdifier.lib.WikiFetcher")
    def test_url_oldid_and_explicit_override_reach_fetcher(self, MockFetcher):
        page = WikiPage("Packets", "old", "api", revid=10)
        MockFetcher.return_value.fetch.return_value = page
        resolved_page, lang = _resolve_and_fetch("https://minecraft.wiki/w/Packets?oldid=10", None)
        MockFetcher.assert_called_once_with(lang="en", variant=None)
        MockFetcher.return_value.fetch.assert_called_once_with("Packets", oldid=10)
        assert resolved_page is page

        MockFetcher.reset_mock()
        _resolve_and_fetch("https://minecraft.wiki/w/Packets?oldid=10", None, oldid=11)
        assert MockFetcher.return_value.fetch.call_args.kwargs["oldid"] == 11
        assert lang == "en"

    def test_convert_detailed_exposes_revid(self):
        page = WikiPage("Packets", "old", "api", revid=10)
        with (
            patch(
                "minecraft_wiki_mdifier.lib._resolve_and_fetch",
                return_value=(page, "en"),
            ),
            patch("minecraft_wiki_mdifier.lib.MarkdownConverter") as MockConverter,
        ):
            MockConverter.return_value.convert_wiki.return_value = "markdown"
            MockConverter.return_value.expander.get_used_cache.return_value = {}
            result = convert_detailed("Packets", lang="en", oldid=10)
        assert result.revid == 10
        assert result.markdown == "markdown"

    @patch("minecraft_wiki_mdifier.lib.WikiFetcher")
    def test_history_api_uses_url_language(self, MockFetcher):
        expected = HistoryResult(
            title="Packets",
            pageid=1,
            revisions=(RevisionInfo(10, None, "2026-01-01T00:00:00Z", "A", "c", 5),),
        )
        MockFetcher.return_value.fetch_history.return_value = expected
        result = history_api("https://minecraft.wiki/w/Packets?oldid=10", limit=5)
        MockFetcher.assert_called_once_with(lang="en")
        MockFetcher.return_value.fetch_history.assert_called_once_with("Packets", limit=5)
        assert result is expected

    def test_compare_revisions_builds_unified_diff(self):
        left = ConvertResult("Packets", "line1\nold\nline3\n", "api", {}, revid=10)
        right = ConvertResult("Packets", "line1\nnew\nline3\n", "api", {}, revid=20)
        with patch(
            "minecraft_wiki_mdifier.lib.convert_detailed", side_effect=[left, right]
        ) as mock_convert:
            result = compare_revisions("Packets", 10, 20, lang="en")
        assert isinstance(result, CompareResult)
        assert result.from_revid == 10 and result.to_revid == 20
        assert result.from_markdown == left.markdown
        assert result.to_markdown == right.markdown
        assert "-old" in result.diff and "+new" in result.diff
        assert mock_convert.call_count == 2
        assert mock_convert.call_args_list[0].kwargs["oldid"] == 10
        assert mock_convert.call_args_list[1].kwargs["oldid"] == 20

    def test_compare_rejects_different_pages(self):
        left = ConvertResult("A", "a", "api", {}, revid=1)
        right = ConvertResult("B", "b", "api", {}, revid=2)
        with (
            patch("minecraft_wiki_mdifier.lib.convert_detailed", side_effect=[left, right]),
            pytest.raises(InvalidInputError),
        ):
            compare_revisions("A", 1, 2, lang="en")

    def test_convert_many_forwards_url_oldids(self):
        from minecraft_wiki_mdifier import lib as lib_mod

        left = WikiPage("Packets", "old", "api", revid=10)
        right = WikiPage("Packets", "new", "api", revid=20)
        fake_converter = SimpleNamespace(_cancelled=False, unresolved_templates=frozenset())

        def fake_convert_one(_converter, page, title):
            return ConvertResult(page.title, page.content, page.source, {}, revid=page.revid)

        with (
            patch.object(lib_mod, "WikiFetcher") as MockFetcher,
            patch.object(lib_mod, "_convert_one", side_effect=fake_convert_one),
        ):
            MockFetcher.return_value.fetch_many.return_value = [left, right]
            result = lib_mod.convert_many(
                [
                    "https://minecraft.wiki/w/Packets?oldid=10",
                    "https://minecraft.wiki/w/Packets?oldid=20",
                ],
                max_workers=1,
                template_cache={},
                converter_factory=lambda *args: fake_converter,
            )
        MockFetcher.return_value.fetch_many.assert_called_once_with(
            ["Packets", "Packets"], max_workers=1, oldids=[10, 20]
        )
        assert [item.revid for item in result.results] == [10, 20]
        assert not result.failed


class TestHistoricalCLI:
    def test_convert_oldid_and_detail_revid(self):
        result = SimpleNamespace(
            title="Packets", markdown="old", source="api", templates={}, revid=3447129
        )
        with patch("minecraft_wiki_mdifier.cli.convert_detailed", return_value=result) as mock:
            result_cli = CliRunner().invoke(
                main, ["convert", "Packets", "--lang", "en", "--oldid", "3447129", "--detail"]
            )
        assert result_cli.exit_code == 0, result_cli.output
        data = __import__("json").loads(result_cli.output)
        assert data["revid"] == 3447129
        assert mock.call_args.kwargs["oldid"] == 3447129

    def test_history_json_output(self):
        history_result = HistoryResult(
            title="Packets",
            pageid=9,
            revisions=(
                RevisionInfo(30, 29, "2026-02-21T16:43:50Z", "Alice", "fix", 100, ("tag",)),
                RevisionInfo(29, None, "2026-02-20T00:00:00Z", "Bob", "", 90),
            ),
        )
        with patch("minecraft_wiki_mdifier.cli.history", return_value=history_result) as mock:
            result = CliRunner().invoke(main, ["history", "Packets", "--json", "-n", "2"])
        assert result.exit_code == 0, result.output
        data = __import__("json").loads(result.output)
        assert data["title"] == "Packets"
        assert [revision["revid"] for revision in data["revisions"]] == [30, 29]
        assert mock.call_args.kwargs["limit"] == 2

    def test_history_human_output(self):
        history_result = HistoryResult(
            title="Packets",
            pageid=9,
            revisions=(RevisionInfo(30, 29, "2026-02-21T16:43:50Z", "Alice", "fix\nmessage", 100),),
        )
        with patch("minecraft_wiki_mdifier.cli.history", return_value=history_result):
            result = CliRunner().invoke(main, ["history", "Packets"])
        assert result.exit_code == 0
        assert "30" in result.output and "Alice" in result.output and "fix message" in result.output

    def test_compare_command_prints_diff(self, tmp_path):
        compare_result = CompareResult(
            title="Packets",
            from_revid=10,
            to_revid=20,
            diff="--- oldid=10\n+++ oldid=20\n-old\n+new\n",
            from_markdown="old\n",
            to_markdown="new\n",
        )
        with patch(
            "minecraft_wiki_mdifier.cli.compare_revisions", return_value=compare_result
        ) as mock:
            result = CliRunner().invoke(main, ["compare", "Packets", "10", "20"])
        assert result.exit_code == 0, result.output
        assert "-old" in result.output and "+new" in result.output
        assert mock.call_args.args[1:] == (10, 20)

        out = tmp_path / "diff.patch"
        with patch("minecraft_wiki_mdifier.cli.compare_revisions", return_value=compare_result):
            saved = CliRunner().invoke(main, ["compare", "Packets", "10", "20", "-o", str(out)])
        assert saved.exit_code == 0
        assert out.read_text(encoding="utf-8") == compare_result.diff
