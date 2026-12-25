"""
模板展开结果缓存（持久化）

将跨页模板展开结果保存到磁盘，避免重复 API 请求。

存储位置：~/.cache/mdifier/templates.json
有效期：7 天（wiki 内容会更新）
"""

import json
import os
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC
from pathlib import Path

from minecraft_wiki_mdifier.exceptions import CacheError

CACHE_DIR = Path(os.getenv("MDIFFER_CACHE_DIR", Path.home() / ".cache" / "mdifier"))
CACHE_FILE = CACHE_DIR / "templates.json"

# 缓存有效期（7 天，wiki 内容会更新）
CACHE_TTL = 7 * 24 * 3600

# 模块级单例：跨 lang 复用同一份持久化缓存，只在首次使用时懒加载
_SHARED_PERSISTENT_CACHE: dict | None = None
_THREAD_LOCK = threading.RLock()


def get_or_load_persistent_cache() -> dict:
    """懒加载持久化缓存，全局只读一次磁盘。"""
    global _SHARED_PERSISTENT_CACHE
    if _SHARED_PERSISTENT_CACHE is None:
        _SHARED_PERSISTENT_CACHE = load_cache()
    return _SHARED_PERSISTENT_CACHE


def reset_persistent_cache() -> None:
    """重置单例（测试用）。"""
    global _SHARED_PERSISTENT_CACHE
    _SHARED_PERSISTENT_CACHE = None


def _entry_is_fresh(entry: object, now: float) -> bool:
    """ts 缺失/非法一律视为过期；load 与 info/prune 共用同一判定。"""
    if not isinstance(entry, dict):
        return False
    ts = entry.get("ts")
    return isinstance(ts, (int, float)) and not isinstance(ts, bool) and now - ts < CACHE_TTL


@contextmanager
def _cache_file_lock() -> Iterator[None]:
    """同一缓存目录的跨线程、跨进程排他锁。

    锁放在独立的 ``templates.json.lock``；缓存本体通过 os.replace 原子替换，
    不能直接锁会被替换的文件。锁文件不删除，避免 unlink/create 竞态。
    """
    with _THREAD_LOCK:
        lock_path = CACHE_FILE.with_name(f"{CACHE_FILE.name}.lock")
        handle = None
        try:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
            handle = os.fdopen(fd, "r+b")
            if os.name == "nt":
                import errno
                import msvcrt

                # Windows 字节范围锁可以锁零长度文件；不要在取得锁前写入
                # 初始化字节，否则多个首次进程会争抢写入同一被锁字节。
                while True:
                    handle.seek(0)
                    try:
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        break
                    except OSError as exc:
                        if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                            raise
                        time.sleep(0.05)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as exc:
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass
            raise CacheError(f"缓存加锁失败 ({lock_path}): {exc}") from exc

        try:
            yield
        finally:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()


def _read_cache_file() -> dict:
    """读取原始带 ts 的磁盘缓存；调用方必须持有缓存文件锁。"""
    if not CACHE_FILE.exists():
        return {}
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError, TypeError):
        return {}


def _write_cache_file(data: dict) -> None:
    """原子替换缓存文件；调用方必须持有缓存文件锁。"""
    tmp_path: str | None = None
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=CACHE_DIR, prefix=f"{CACHE_FILE.name}.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp_path, CACHE_FILE)
    except (OSError, TypeError, ValueError) as exc:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise CacheError(f"缓存写入失败: {exc}") from exc


def load_cache() -> dict:
    """从磁盘加载缓存；过期或不存在则返回空 dict。

    Returns:
        {cache_key: {name, class, text, html, format, table}}
        ts 只作为磁盘元数据保存，不返回给调用方。
    """
    with _cache_file_lock():
        now = time.time()
        return {
            key: {name: value for name, value in entry.items() if name != "ts"}
            for key, entry in _read_cache_file().items()
            if _entry_is_fresh(entry, now)
        }


def save_cache(cache: dict) -> None:
    """保存缓存到磁盘，保留已有条目的原始抓取时间。

    Args:
        cache: 模板缓存 dict（值中不要求也不应携带 ts）
    """
    with _cache_file_lock():
        existing = _read_cache_file()
        now = time.time()
        # 临界区内读盘→合并→原子替换；其他进程的写入已由文件锁串行化，
        # 不会在合并后丢条目。已有条目保留原始 ts，只有新条目取当前时间。
        merged = {key: entry for key, entry in existing.items() if _entry_is_fresh(entry, now)}
        for key, value in cache.items():
            if not isinstance(value, dict):
                continue
            previous = existing.get(key)
            ts = previous.get("ts") if isinstance(previous, dict) else None
            if not isinstance(ts, (int, float)) or isinstance(ts, bool):
                ts = now
            merged[key] = {
                **{name: item for name, item in value.items() if name != "ts"},
                "ts": ts,
            }
        _write_cache_file(merged)


def clear_cache() -> bool:
    """清空缓存（删除磁盘文件）。

    Returns:
        True 如果文件存在并被删除；False 如果缓存不存在
    """
    with _cache_file_lock():
        if CACHE_FILE.exists():
            CACHE_FILE.unlink()
            return True
        return False


def prune_cache() -> tuple[int, int]:
    """移除过期条目，返回 (removed, remaining)。"""
    with _cache_file_lock():
        raw = _read_cache_file()
        now = time.time()
        fresh = {key: entry for key, entry in raw.items() if _entry_is_fresh(entry, now)}
        if len(fresh) != len(raw):
            _write_cache_file(fresh)
        return len(raw) - len(fresh), len(fresh)


def cache_info() -> dict:
    """在跨进程锁内读取一致的缓存统计。"""
    with _cache_file_lock():
        return _cache_info_unlocked()


def _cache_info_unlocked() -> dict:
    """返回缓存统计信息。

    Returns:
        {
            "path": 缓存文件路径,
            "exists": 是否存在,
            "size_bytes": 文件大小（如果存在）,
            "size_mb": 文件大小 MB,
            "entries": 总条目数,
            "fresh_entries": 未过期条目数,
            "expired_entries": 已过期条目数,
            "oldest_ts": 最早时间戳（ISO 格式）,
            "newest_ts": 最新时间戳（ISO 格式）,
        }
    """
    from datetime import datetime

    info = {
        "path": str(CACHE_FILE),
        "exists": CACHE_FILE.exists(),
        "size_bytes": 0,
        "size_mb": 0.0,
        "entries": 0,
        "fresh_entries": 0,
        "expired_entries": 0,
        "oldest_ts": None,
        "newest_ts": None,
    }
    if not CACHE_FILE.exists():
        return info

    info["size_bytes"] = CACHE_FILE.stat().st_size
    info["size_mb"] = round(info["size_bytes"] / 1024 / 1024, 2)

    data = _read_cache_file()
    info["entries"] = len(data)
    now = time.time()
    ts_list = [
        entry["ts"]
        for entry in data.values()
        if isinstance(entry, dict)
        and isinstance(entry.get("ts"), (int, float))
        and not isinstance(entry.get("ts"), bool)
    ]
    for entry in data.values():
        if _entry_is_fresh(entry, now):
            info["fresh_entries"] += 1
        else:
            info["expired_entries"] += 1
    if ts_list:
        info["oldest_ts"] = datetime.fromtimestamp(min(ts_list), tz=UTC).isoformat()
        info["newest_ts"] = datetime.fromtimestamp(max(ts_list), tz=UTC).isoformat()
    return info
