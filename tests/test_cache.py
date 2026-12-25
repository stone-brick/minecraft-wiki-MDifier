"""测试 cache 模块"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from minecraft_wiki_mdifier.cache import (
    CACHE_TTL,
    _cache_file_lock,
    cache_info,
    clear_cache,
    load_cache,
    prune_cache,
    save_cache,
)


class TestCache:
    def test_lock_uses_empty_file_without_prelock_write(self, cache_dir):
        """Windows 锁可作用于零长度文件；取得锁前写初始化字节会与并发者竞态。"""
        with _cache_file_lock():
            lock_file = cache_dir / "templates.json.lock"
            assert lock_file.exists()
            assert lock_file.stat().st_size == 0
        assert lock_file.stat().st_size == 0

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


def _subprocess_env(monkeypatch, cache_dir):
    monkeypatch.setenv("MDIFFER_CACHE_DIR", str(cache_dir))
    repo_src = str(Path(__file__).resolve().parents[1] / "src")
    old_pythonpath = os.environ.get("PYTHONPATH")
    monkeypatch.setenv(
        "PYTHONPATH", repo_src + (os.pathsep + old_pythonpath if old_pythonpath else "")
    )
    return os.environ.copy()


def test_save_waits_for_cross_process_lock(cache_dir, monkeypatch):
    """子进程持锁时，本进程 save 必须阻塞，释放后两边的条目都要保留。"""
    holder_code = "\n".join(
        [
            "import sys",
            "from minecraft_wiki_mdifier.cache import _cache_file_lock, save_cache",
            "with _cache_file_lock():",
            "    print('locked', flush=True)",
            "    sys.stdin.readline()",
            "save_cache({'child': {'text': 'from child'}})",
        ]
    )
    proc = subprocess.Popen(
        [sys.executable, "-B", "-c", holder_code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_subprocess_env(monkeypatch, cache_dir),
    )
    try:
        assert proc.stdout.readline().strip() == "locked"
        completed = threading.Event()

        def save_from_parent():
            save_cache({"parent": {"text": "from parent"}})
            completed.set()

        thread = threading.Thread(target=save_from_parent)
        thread.start()
        assert completed.wait(0.3) is False
        proc.stdin.write("\n")
        proc.stdin.flush()
        _, stderr = proc.communicate(timeout=20)
        assert proc.returncode == 0, stderr
        thread.join(timeout=10)
        assert completed.is_set()
        raw = json.loads((cache_dir / "templates.json").read_text(encoding="utf-8"))
        assert {"child", "parent"} <= set(raw)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_concurrent_process_saves_keep_every_entry(cache_dir, monkeypatch):
    """多个独立进程并发做读盘→合并→替换，不应丢失任何新增条目。"""
    worker_code = "\n".join(
        [
            "import sys",
            "from minecraft_wiki_mdifier.cache import save_cache",
            "worker = sys.argv[1]",
            "for index in range(8):",
            "    save_cache({f'{worker}-{index}': {'text': str(index)}})",
        ]
    )
    env = _subprocess_env(monkeypatch, cache_dir)
    processes = [
        subprocess.Popen(
            [sys.executable, "-B", "-c", worker_code, str(worker)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        for worker in range(4)
    ]
    failures = []
    for proc in processes:
        _, stderr = proc.communicate(timeout=60)
        if proc.returncode != 0:
            failures.append(stderr)
    assert failures == []
    assert set(load_cache()) == {f"{worker}-{index}" for worker in range(4) for index in range(8)}
    assert (cache_dir / "templates.json.lock").exists()
