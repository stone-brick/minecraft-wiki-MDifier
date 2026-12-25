"""测试 CLI convert --detail"""

import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from minecraft_wiki_mdifier.cli import _make_progress, main
from minecraft_wiki_mdifier.exceptions import ConfigError


class TestConvertDetail:
    def test_default_ouputs_markdown(self):
        """默认输出纯 markdown（无 --detail）"""
        with patch("minecraft_wiki_mdifier.cli.convert") as mock_convert:
            mock_convert.return_value = "# 铁锭\ncontent"
            runner = CliRunner()
            result = runner.invoke(main, ["convert", "铁锭"])
            assert result.exit_code == 0
            assert "# 铁锭" in result.output
            assert "templates" not in result.output
            assert "json" not in result.output.lower()

    def test_detail_outputs_json(self):
        """--detail 输出完整 JSON"""
        with patch("minecraft_wiki_mdifier.cli.convert_detailed") as mock:
            mock.return_value = SimpleNamespace(
                title="铁锭",
                markdown="# 铁锭\ncontent",
                source="api",
                templates={"Hatnote": {"class": "hatnote", "text": "note"}},
            )
            runner = CliRunner()
            result = runner.invoke(main, ["convert", "铁锭", "--detail"])
            assert result.exit_code == 0
            data = json.loads(result.output)
            assert data["title"] == "铁锭"
            assert "markdown" in data
            assert "templates" in data
            assert data["templates"]["Hatnote"]["class"] == "hatnote"


class TestSearchCommand:
    """search 命令测试"""

    def test_search_returns_results(self):
        """search 命令返回搜索结果"""
        with patch("minecraft_wiki_mdifier.cli.search") as mock_search:
            mock_search.return_value = [
                {
                    "title": "Diamond",
                    "description": "A precious resource",
                    "url": "https://example.com/Diamond",
                },
                {
                    "title": "Diamond Ore",
                    "description": "An ore that drops diamonds",
                    "url": "https://example.com/Diamond_Ore",
                },
            ]
            runner = CliRunner()
            result = runner.invoke(main, ["search", "diamond"])
            assert result.exit_code == 0
            assert "Diamond" in result.output
            assert "Diamond Ore" in result.output

    def test_search_empty_results(self):
        """search 无结果时显示提示"""
        with patch("minecraft_wiki_mdifier.cli.search") as mock_search:
            mock_search.return_value = []
            runner = CliRunner()
            result = runner.invoke(main, ["search", "nonexistent"])
            assert result.exit_code == 0
            assert "未找到结果" in result.output

    def test_search_with_lang(self):
        """search 命令传递 --lang 参数"""
        with patch("minecraft_wiki_mdifier.cli.search") as mock_search:
            mock_search.return_value = [
                {
                    "title": "鉄インゴット",
                    "description": "Japanese",
                    "url": "https://ja.example.com",
                }
            ]
            runner = CliRunner()
            result = runner.invoke(main, ["search", "鉄", "--lang", "ja"])
            assert result.exit_code == 0
            mock_search.assert_called_once()
            assert mock_search.call_args[1]["lang"] == "ja"

    def test_search_with_num(self):
        """search 命令限制结果数量"""
        with patch("minecraft_wiki_mdifier.cli.search") as mock_search:
            mock_search.return_value = [{"title": "A"}, {"title": "B"}, {"title": "C"}]
            runner = CliRunner()
            result = runner.invoke(main, ["search", "test", "-n", "2"])
            assert result.exit_code == 0
            assert mock_search.call_args.kwargs["limit"] == 2
            assert "3. C" not in result.output


class TestBatchCommand:
    """batch 命令测试"""

    def test_batch_with_titles(self):
        """batch -t 多标题批量转换"""
        with patch("minecraft_wiki_mdifier.cli.convert_many") as mock_batch:
            mock_result = MagicMock()
            mock_result.results = [
                SimpleNamespace(title="Diamond", markdown="# Diamond\ncontent"),
                SimpleNamespace(title="Iron Ingot", markdown="# Iron Ingot\ncontent"),
            ]
            mock_result.failed = []
            mock_result.unresolved = []
            mock_batch.return_value = mock_result

            runner = CliRunner()
            result = runner.invoke(main, ["batch", "-t", "Diamond", "-t", "Iron Ingot"])
            assert result.exit_code == 0

    def test_batch_partial_failure(self):
        """batch 部分失败时返回退出码 65（EX_DATAERR）"""
        with patch("minecraft_wiki_mdifier.cli.convert_many") as mock_batch:
            mock_result = MagicMock()
            mock_result.results = [SimpleNamespace(title="Diamond", markdown="# Diamond")]
            mock_result.failed = [("UnknownPage", Exception("Not found"))]
            mock_result.unresolved = []
            mock_batch.return_value = mock_result

            runner = CliRunner()
            result = runner.invoke(main, ["batch", "-t", "Diamond", "-t", "UnknownPage"])
            assert result.exit_code == 65  # EX_DATAERR

    def test_batch_invalid_lang(self):
        """batch 无效 --lang 参数被 click.Choice 拒绝"""
        runner = CliRunner()
        result = runner.invoke(main, ["batch", "-t", "Diamond", "--lang", "xx"])
        # click.Choice 验证失败返回 exit_code 2
        assert result.exit_code == 2


class TestCacheCommand:
    """cache 子命令测试"""

    def test_cache_info(self):
        """cache info 显示统计信息"""
        with patch("minecraft_wiki_mdifier.cache.cache_info") as mock_info:
            mock_info.return_value = {
                "path": "/fake/cache",
                "exists": False,
                "size_bytes": 0,
                "size_mb": 0,
                "entries": 0,
                "fresh_entries": 0,
                "expired_entries": 0,
                "oldest_ts": None,
                "newest_ts": None,
            }
            runner = CliRunner()
            result = runner.invoke(main, ["cache", "info"])
            assert result.exit_code == 0
            assert "路径" in result.output

    def test_cache_clear_without_force(self):
        """cache clear 无 -y 时提示确认"""
        with patch("minecraft_wiki_mdifier.cache.cache_info") as mock_info:
            mock_info.return_value = {
                "exists": True,
                "size_mb": 1.5,
                "entries": 10,
            }
            runner = CliRunner()
            result = runner.invoke(main, ["cache", "clear"])
            # 无 -y 时 click.confirm 会 abort，不直接清除
            assert result.exit_code != 0

    def test_cache_clear_with_force(self):
        """cache clear -y 直接清除"""
        with (
            patch("minecraft_wiki_mdifier.cache.clear_cache") as mock_clear,
            patch("minecraft_wiki_mdifier.cache.cache_info") as mock_info,
        ):
            mock_info.return_value = {
                "exists": True,
                "size_mb": 1.5,
                "entries": 10,
            }
            mock_clear.return_value = True
            runner = CliRunner()
            result = runner.invoke(main, ["cache", "clear", "-y"])
            assert result.exit_code == 0

    def test_cache_prune(self, cache_dir):
        """cache prune 真正写回只剩未过期条目。"""
        import time

        from minecraft_wiki_mdifier.cache import CACHE_TTL

        now = time.time()
        path = cache_dir / "templates.json"
        path.write_text(
            json.dumps(
                {
                    "fresh": {"text": "keep", "ts": now},
                    "old": {"text": "drop", "ts": now - CACHE_TTL - 1},
                }
            ),
            encoding="utf-8",
        )
        result = CliRunner().invoke(main, ["cache", "prune"])
        assert result.exit_code == 0
        left = json.loads(path.read_text(encoding="utf-8"))
        assert set(left) == {"fresh"}


class TestCLIErrorHandling:
    """CLI 错误处理测试"""

    def test_convert_unsupported_lang(self):
        """convert 不支持的 lang 被 click.Choice 拒绝"""
        runner = CliRunner()
        result = runner.invoke(main, ["convert", "test", "--lang", "xx"])
        # click.Choice 验证失败返回 exit_code 2
        assert result.exit_code == 2

    def test_batch_nonexistent_input_file(self):
        """batch -i 输入文件不存在时返回错误"""
        runner = CliRunner()
        result = runner.invoke(main, ["batch", "-i", "nonexistent_file.txt"])
        assert result.exit_code != 0


def _batch_result():
    result = MagicMock()
    result.results = [SimpleNamespace(title="Diamond", markdown="# Diamond")]
    result.failed = []
    result.unresolved = []
    return result


class TestFixedCLIBehavior:
    def test_convert_passes_raw_lang_so_lib_can_read_url(self):
        with patch("minecraft_wiki_mdifier.cli.convert") as mock_convert:
            mock_convert.return_value = "# ok"
            result = CliRunner().invoke(main, ["convert", "https://minecraft.wiki/wiki/Iron_Ingot"])
            assert result.exit_code == 0
            assert mock_convert.call_args.kwargs["lang"] is None

    def test_batch_no_markers_reaches_converter(self):
        with patch("minecraft_wiki_mdifier.cli.convert_many") as mock_batch:
            mock_batch.return_value = _batch_result()
            result = CliRunner().invoke(main, ["batch", "-t", "Diamond", "--no-markers"])
            assert result.exit_code == 0
            factory = mock_batch.call_args.kwargs["converter_factory"]
            converter = factory("en", None, {})
            assert converter.template_marker_open == ""
            assert converter.template_marker_close == ""

    def test_batch_marker_format_and_config_reach_converter(self):
        cfg = {
            "lang": "zh",
            "variant": None,
            "workers": 4,
            "output_dir": None,
            "marker_format": "<x>{name}</x>||</x>",
            "no_markers": False,
        }
        with (
            patch("minecraft_wiki_mdifier.cli.load_config_with_sources", return_value=(cfg, {})),
            patch("minecraft_wiki_mdifier.cli.convert_many") as mock_batch,
        ):
            mock_batch.return_value = _batch_result()
            result = CliRunner().invoke(main, ["batch", "-t", "Diamond"])
            assert result.exit_code == 0
            converter = mock_batch.call_args.kwargs["converter_factory"]("zh", None, {})
            assert converter.template_marker_open == "<x>{name}</x>"
            assert converter.template_marker_close == "</x>"

    def test_batch_directory_write_failure_is_not_success(self, tmp_path):
        with (
            patch("minecraft_wiki_mdifier.cli.convert_many", return_value=_batch_result()),
            patch(
                "minecraft_wiki_mdifier.cli._emit_results",
                return_value=[PermissionError("denied")],
            ),
        ):
            result = CliRunner().invoke(main, ["batch", "-t", "Diamond", "-o", str(tmp_path)])
        assert result.exit_code == 77
        assert "0 成功" in result.output
        assert "1 失败" in result.output

    def test_config_error_exits_78(self):
        with patch(
            "minecraft_wiki_mdifier.cli.load_config_with_sources",
            side_effect=ConfigError("bad toml"),
        ):
            result = CliRunner().invoke(main, ["config", "list"])
        assert result.exit_code == 78
        assert "bad toml" in result.output


class TestProgressReporter:
    def test_disabled_reporter_has_no_output(self):
        with patch("minecraft_wiki_mdifier.cli.click.echo") as echo:
            progress = _make_progress(10, enabled=False)
            progress(1, 10, "Title")
            progress.close()
        echo.assert_not_called()

    def test_tqdm_reporter_updates_and_closes(self):
        bar = MagicMock()
        with patch("tqdm.tqdm", return_value=bar) as tqdm_cls:
            progress = _make_progress(3, enabled=True)
            tqdm_cls.assert_called_once_with(total=3, unit="page", dynamic_ncols=True)
            title = "A title that is deliberately longer than thirty characters"
            progress(1, 3, title)
            bar.update.assert_called_once_with(1)
            bar.set_postfix_str.assert_called_once_with(title[:30])
            progress.close()
            progress.close()
            bar.close.assert_called_once_with()

    def test_fallback_reporter_throttles_text_output(self):
        with (
            patch.dict(sys.modules, {"tqdm": None}),
            patch("minecraft_wiki_mdifier.cli.click.echo") as echo,
        ):
            progress = _make_progress(100, enabled=True)
            for done in (1, 4, 5, 99, 100):
                progress(done, 100, "Title")
            progress.close()
        assert [call.args[0] for call in echo.call_args_list] == [
            "\r进度: 5/100",
            "\r进度: 99/100",
            "\r进度: 100/100",
        ]
        assert all(call.kwargs == {"nl": False, "err": True} for call in echo.call_args_list)

    def test_batch_closes_progress_when_conversion_raises(self):
        progress = MagicMock()
        with (
            patch("minecraft_wiki_mdifier.cli._make_progress", return_value=progress),
            patch("minecraft_wiki_mdifier.cli.convert_many", side_effect=RuntimeError("boom")),
        ):
            result = CliRunner().invoke(main, ["batch", "-t", "Diamond"])
        assert result.exit_code == 70
        progress.close.assert_called_once_with()
