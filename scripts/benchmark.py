#!/usr/bin/env python3
"""
性能观察脚本：比较批内并发、临时共享缓存和持久缓存。

先固定使用同一套批内内存缓存，分别跑 1/4 个抓页线程比较并发；
再比较清理后的持久缓存冷/热读取。每场景仅单次观察，不是统计基准。
所有缓存都重定向到临时目录，不会清空用户缓存。
"""

import atexit
import tempfile
import time
from pathlib import Path

from minecraft_wiki_mdifier import cache as cache_module
from minecraft_wiki_mdifier import convert_many

PAGES = ["工作台", "苦力怕", "苹果", "铁锭", "Minecraft"]

_TEMP_CACHE = tempfile.TemporaryDirectory(prefix="mdifier-benchmark-")
cache_module.CACHE_DIR = Path(_TEMP_CACHE.name)
cache_module.CACHE_FILE = cache_module.CACHE_DIR / "templates.json"
atexit.register(_TEMP_CACHE.cleanup)


def _reset_cache() -> None:
    cache_module.clear_cache()
    cache_module.reset_persistent_cache()


def run_benchmark() -> dict[str, float]:
    """运行四项性能观察，返回 {场景: 耗时秒}。"""
    results = {}

    # 1/2: 都使用批内共享内存缓存，只改变抓页线程数。
    _reset_cache()
    t0 = time.perf_counter()
    convert_many(PAGES, lang="zh", max_workers=1, template_cache={})
    results["串行（批内共享缓存）"] = time.perf_counter() - t0

    _reset_cache()
    t0 = time.perf_counter()
    convert_many(PAGES, lang="zh", max_workers=4, template_cache={})
    results["并发（批内共享缓存）"] = time.perf_counter() - t0

    # 3: 冷持久缓存（清理后首次加载）；4: 同进程热持久缓存。
    _reset_cache()
    t0 = time.perf_counter()
    convert_many(PAGES, lang="zh", max_workers=4, template_cache=None)
    results["持久缓存（冷）"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    convert_many(PAGES, lang="zh", max_workers=4, template_cache=None)
    results["持久缓存（热）"] = time.perf_counter() - t0

    return results


def format_results(results: dict[str, float]) -> str:
    """格式化为 Markdown 表格（加速比均相对首项单次观察）。"""
    baseline = results["串行（批内共享缓存）"]
    rows = []
    for name, elapsed in results.items():
        speedup = baseline / elapsed if elapsed > 0 else float("inf")
        rows.append(f"| {name} | {elapsed:.2f}s | {speedup:.1f}x |")
    header = "| 方案 | 耗时 | 相对加速比 |\n| --- | --- | --- |"
    return header + "\n" + "\n".join(rows)


if __name__ == "__main__":
    print("=" * 60)
    print("性能观察（单次，非统计基准；缓存仅使用临时目录）")
    print(f"页面: {PAGES}")
    print("=" * 60)
    print()
    results = run_benchmark()
    print("结果:")
    print(format_results(results))
