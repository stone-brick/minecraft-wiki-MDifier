"""测试 cache 模块"""

import json
import time

from minecraft_wiki_mdifier.cache import (
    CACHE_TTL,
    cache_info,
    clear_cache,
    load_cache,
    prune_cache,
    save_cache,
)


class TestCache:
    def test_load_cache_file_not_exists(self, cache_dir):
        """文件不存在返回空 dict"""
        assert load_cache() == {}

    def test_save_then_load(self, cache_dir):
        """保存后能加载回，内部 ts 不泄漏给调用方"""
        data = {
            "Hatnote|x": {
                "name": "hatnote",
                "class": "hatnote",
                "text": "test",
                "html": "<div>x</div>",
                "format": "text",
                "table": None,
            }
        }
        save_cache(data)
        loaded = load_cache()
        assert loaded == data

    def test_save_adds_timestamp_only_on_disk(self, cache_dir):
        save_cache({"k": {"text": "x"}})
        raw = json.loads((cache_dir / "templates.json").read_text(encoding="utf-8"))
        assert raw["k"]["ts"] > 0
        assert "ts" not in load_cache()["k"]

    def test_existing_timestamp_not_slid_but_new_entry_gets_now(self, cache_dir):
        now = time.time()
        original = now - 3 * 24 * 3600
        (cache_dir / "templates.json").write_text(
            json.dumps({"old": {"text": "x", "ts": original}}), encoding="utf-8"
        )
        loaded = load_cache()
        loaded["new"] = {"text": "y"}
        save_cache(loaded)
        raw = json.loads((cache_dir / "templates.json").read_text(encoding="utf-8"))
        assert raw["old"]["ts"] == original
        assert raw["new"]["ts"] >= now

    def test_expired_entries_filtered(self, cache_dir):
        expired_ts = time.time() - CACHE_TTL - 86400
        (cache_dir / "templates.json").write_text(
            json.dumps({"k": {"text": "x", "ts": expired_ts}}), encoding="utf-8"
        )
        assert "k" not in load_cache()

    def test_missing_timestamp_filtered_and_counted_expired(self, cache_dir):
        (cache_dir / "templates.json").write_text(
            json.dumps({"missing": {"text": "x"}, "ok": {"text": "y", "ts": time.time()}}),
            encoding="utf-8",
        )
        assert set(load_cache()) == {"ok"}
        info = cache_info()
        assert info["entries"] == 2
        assert info["fresh_entries"] == 1
        assert info["expired_entries"] == 1

    def test_corrupted_json_returns_empty(self, cache_dir):
        (cache_dir / "templates.json").write_text("{ invalid json", encoding="utf-8")
        assert load_cache() == {}

    def test_clear_cache_existing(self, cache_dir):
        (cache_dir / "templates.json").write_text("{}", encoding="utf-8")
        assert clear_cache() is True
        assert not (cache_dir / "templates.json").exists()

    def test_clear_cache_missing(self, cache_dir):
        assert clear_cache() is False

    def test_cache_info_existing(self, cache_dir):
        save_cache({"k1": {"text": "x"}, "k2": {"text": "y"}})
        info = cache_info()
        assert info["exists"] is True
        assert info["entries"] == 2
        assert info["fresh_entries"] == 2
        assert info["expired_entries"] == 0
        assert info["size_bytes"] >= 0
        assert info["size_mb"] >= 0.0
        assert info["oldest_ts"] is not None
        assert info["newest_ts"] is not None

    def test_cache_info_missing(self, cache_dir):
        info = cache_info()
        assert info["exists"] is False
        assert info["entries"] == 0
        assert info["size_bytes"] == 0

    def test_prune_cache_preserves_fresh_only(self, cache_dir):
        now = time.time()
        raw = {
            "old": {"text": "old", "ts": now - CACHE_TTL - 1},
            "fresh": {"text": "fresh", "ts": now},
        }
        (cache_dir / "templates.json").write_text(json.dumps(raw), encoding="utf-8")
        assert prune_cache() == (1, 1)
        left = json.loads((cache_dir / "templates.json").read_text(encoding="utf-8"))
        assert set(left) == {"fresh"}

    def test_save_merges_fresh_entries_from_other_process(self, cache_dir):
        now = time.time()
        (cache_dir / "templates.json").write_text(
            json.dumps({"other": {"text": "external", "ts": now}}), encoding="utf-8"
        )
        save_cache({"mine": {"text": "local"}})
        raw = json.loads((cache_dir / "templates.json").read_text(encoding="utf-8"))
        assert set(raw) == {"other", "mine"}
        assert isinstance(raw["mine"]["ts"], float)
