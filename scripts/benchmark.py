#!/usr/bin/env python3
"""性能观察脚本：比较批内并发、临时共享缓存和持久缓存。

每个场景都使用真实 Wiki 页面；缓存和配置被重定向到独立临时目录，不会读取或
清空用户缓存。串行/并发批使用每次新建的批内共享内存缓存；持久缓存场景比较：

- cold：清空磁盘缓存 + 清空进程内单例，首次抓取并写入；
- warm_disk：保留磁盘缓存但清空进程内单例，模拟新进程从磁盘加载；
- warm_process：沿用上一场景的进程内单例，测同进程再次转换。

脚本支持重复轮次、JSON 报告与中位数/范围；结果仍是单机单时段的实测观察，
不是跨机器性能保证。

HTTP 埋点记录 requests.Session.send 的每次顶层调用、耗时和重叠区间；网络在途
占比用区间并集除以总墙钟，不把并发请求的等待时间重复相加。--assumed-latency-ms
按假设的单次 HTTP 请求平均耗时投影总时间（含服务端处理，不等同于 ping RTT）。
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

# 必须在导入 minecraft_wiki_mdifier 前重定向缓存与配置，保证不触碰用户状态。
_TEMP_ROOT = tempfile.TemporaryDirectory(prefix="mdifier-benchmark-")
atexit.register(_TEMP_ROOT.cleanup)
for _name in [key for key in os.environ if key.upper().startswith("MDIFFER_")]:
    os.environ.pop(_name, None)
os.environ["MDIFFER_CACHE_DIR"] = str(Path(_TEMP_ROOT.name) / "cache")
os.environ["XDG_CONFIG_HOME"] = str(Path(_TEMP_ROOT.name) / "config")

import pypandoc  # noqa: E402
from benchmark_metrics import NetworkRecorder, project_with_latency  # noqa: E402

from minecraft_wiki_mdifier import (  # noqa: E402
    __version__,
    convert_many,  # noqa: E402
)
from minecraft_wiki_mdifier import cache as cache_module  # noqa: E402

PAGES = ["工作台", "苦力怕", "苹果", "铁锭", "Minecraft"]
SCENARIOS = [
    ("serial_in_memory", "串行（批内共享缓存）", 1, {}),
    ("concurrent4_in_memory", "并发4（批内共享缓存）", 4, {}),
    ("persistent_cold", "持久缓存（冷启动）", 4, None),
    ("persistent_warm_disk", "持久缓存（热磁盘）", 4, None),
    ("persistent_warm_process", "持久缓存（同进程内存热）", 4, None),
]


def _reset_to_empty_disk() -> None:
    cache_module.clear_cache()
    cache_module.reset_persistent_cache()


def _reset_process_cache() -> None:
    cache_module.reset_persistent_cache()


def _run_convert(max_workers: int, template_cache: dict | None) -> dict:
    started = time.perf_counter()
    with NetworkRecorder() as recorder:
        result = convert_many(
            PAGES,
            lang="zh",
            max_workers=max_workers,
            template_cache=template_cache,
        )
    elapsed = time.perf_counter() - started
    return {
        "elapsed_seconds": round(elapsed, 3),
        "network": recorder.summary(started, elapsed),
        "results": len(result.results),
        "failed": list(result.failed),
        "unresolved": list(result.unresolved),
    }


def run_round(round_index: int) -> list[dict]:
    measurements = []
    for scenario_id, label, workers, template_cache in SCENARIOS:
        if scenario_id == "persistent_cold":
            _reset_to_empty_disk()
        elif scenario_id == "persistent_warm_disk":
            _reset_process_cache()
            # 此时只保留磁盘缓存，下一次 convert_many 会真正 load_cache。
        # serial/concurrent 每次传入新的内存 dict；不读取持久缓存。
        actual_cache = {} if template_cache == {} else template_cache
        result = _run_convert(workers, actual_cache)
        result.update(
            {
                "round": round_index,
                "scenario": scenario_id,
                "label": label,
                "max_workers": workers,
            }
        )
        measurements.append(result)
        print(
            f"round {round_index} {scenario_id}: {result['elapsed_seconds']:.3f}s "
            f"results={result['results']} failed={len(result['failed'])} "
            f"unresolved={len(result['unresolved'])} "
            f"http={result['network']['request_count']} "
            f"busy={result['network']['network_busy_share']:.1%}",
            flush=True,
        )
        if result["failed"] or result["unresolved"] or result["results"] != len(PAGES):
            raise RuntimeError(
                f"benchmark scenario incomplete: {scenario_id}: "
                f"failed={result['failed']} unresolved={result['unresolved']}"
            )
    return measurements


def summarize(rounds: list[dict]) -> list[dict]:
    by_scenario: dict[str, list[dict]] = {}
    for row in rounds:
        by_scenario.setdefault(row["scenario"], []).append(row)
    serial_median = statistics.median(
        row["elapsed_seconds"] for row in by_scenario["serial_in_memory"]
    )
    summary = []
    for scenario_id, label, _workers, _cache in SCENARIOS:
        values = [row["elapsed_seconds"] for row in by_scenario[scenario_id]]
        median = statistics.median(values)
        summary.append(
            {
                "scenario": scenario_id,
                "label": label,
                "median_seconds": round(median, 3),
                "min_seconds": round(min(values), 3),
                "max_seconds": round(max(values), 3),
                "speedup_vs_serial": round(serial_median / median, 2) if median else None,
                "runs": len(values),
                "network": {
                    "request_count_median": statistics.median(
                        row["network"]["request_count"] for row in by_scenario[scenario_id]
                    ),
                    "avg_request_ms_median": statistics.median(
                        row["network"]["avg_request_ms"] for row in by_scenario[scenario_id]
                    ),
                    "busy_seconds_median": statistics.median(
                        row["network"]["network_busy_seconds"] for row in by_scenario[scenario_id]
                    ),
                    "busy_share_median": statistics.median(
                        row["network"]["network_busy_share"] for row in by_scenario[scenario_id]
                    ),
                    "effective_http_concurrency_median": statistics.median(
                        row["network"]["effective_http_concurrency"]
                        for row in by_scenario[scenario_id]
                    ),
                },
            }
        )
    return summary


def format_summary(summary: list[dict]) -> str:
    header = (
        "| 场景 | 中位耗时 | 范围 | 相对串行中位数 | HTTP请求数 | 平均请求耗时 | 网络在途占比 |\n"
        "| --- | --- | --- | --- | ---: | ---: | ---: |"
    )
    rows = [
        f"| {item['label']} | {item['median_seconds']:.2f}s | "
        f"{item['min_seconds']:.2f}–{item['max_seconds']:.2f}s | "
        f"{item['speedup_vs_serial']:.2f}x | {item['network']['request_count_median']:.0f} | "
        f"{item['network']['avg_request_ms_median']:.1f}ms | "
        f"{item['network']['busy_share_median']:.1%} |"
        for item in summary
    ]
    return header + "\n" + "\n".join(rows)


def build_projections(summary: list[dict], assumed_latency_ms: list[float]) -> list[dict]:
    if not assumed_latency_ms:
        return []
    return [
        {
            "assumed_avg_request_ms": assumed,
            "scenarios": [
                {
                    "scenario": item["scenario"],
                    "label": item["label"],
                    "measured_median_seconds": item["median_seconds"],
                    "projected_seconds": round(
                        project_with_latency(
                            item["median_seconds"],
                            {
                                "request_count": item["network"]["request_count_median"],
                                "network_busy_seconds": item["network"]["busy_seconds_median"],
                                "effective_http_concurrency": item["network"][
                                    "effective_http_concurrency_median"
                                ],
                            },
                            assumed,
                        ),
                        2,
                    ),
                }
                for item in summary
            ],
        }
        for assumed in assumed_latency_ms
    ]


def _report(args, rounds: list[dict], summary: list[dict], projections: list[dict]) -> dict:
    try:
        pandoc_version = pypandoc.get_pandoc_version()
    except OSError:
        pandoc_version = None
    return {
        "measured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "environment": {
            "platform": platform.platform(),
            "processor": platform.processor() or platform.machine(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "pandoc": str(pandoc_version) if pandoc_version else None,
            "package": __version__,
        },
        "method": {
            "pages": PAGES,
            "lang": "zh",
            "repeats": args.repeats,
            "isolated_cache_dir": str(Path(_TEMP_ROOT.name) / "cache"),
            "isolated_config_dir": str(Path(_TEMP_ROOT.name) / "config"),
            "notes": [
                "serial/concurrent use a fresh per-batch in-memory cache dict",
                "cold clears disk and in-process persistent singleton",
                "warm_disk resets in-process singleton while keeping disk cache",
                "warm_process reuses the in-process singleton from warm_disk",
                "timings include live network unless all required templates are cached",
            ],
        },
        "rounds": rounds,
        "summary": summary,
        "projections": projections,
        "assumed_latency_ms_note": (
            "assumed_latency_ms is the average wall time of one client HTTP request "
            "(includes DNS/TLS/network and server think time); projection keeps measured "
            "non-network time and effective HTTP concurrency fixed."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3, help="重复轮数（默认 3）")
    parser.add_argument("--report", type=Path, help="可选 JSON 报告输出路径")
    parser.add_argument(
        "--assumed-latency-ms",
        type=float,
        action="append",
        default=[],
        metavar="MS",
        help="假设单次 HTTP 请求的平均耗时（毫秒，可多次），投影总耗时",
    )
    args = parser.parse_args(argv)
    if args.repeats < 1:
        parser.error("--repeats 必须 >= 1")

    print("性能观察（真实 Wiki 页面；缓存/配置仅使用独立临时目录）")
    print(f"页面: {PAGES}")
    print(f"重复: {args.repeats} 轮")
    rounds: list[dict] = []
    try:
        for round_index in range(1, args.repeats + 1):
            rounds.extend(run_round(round_index))
    except Exception as exc:
        print(f"benchmark aborted: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    summary = summarize(rounds)
    print("\n汇总（各轮中位数）:")
    print(format_summary(summary))
    projections = build_projections(summary, args.assumed_latency_ms)
    if projections:
        print("\n按假设单次 HTTP 请求平均耗时投影（非线性保证；口径见 docs/benchmarks.md）:")
        for projection in projections:
            print(f"\n假设平均请求耗时 {projection['assumed_avg_request_ms']:.1f}ms:")
            for item in projection["scenarios"]:
                print(
                    f"  {item['label']}: 约 {item['projected_seconds']:.2f}s "
                    f"(实测中位 {item['measured_median_seconds']:.2f}s)"
                )
    report = _report(args, rounds, summary, projections)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"\nJSON 报告: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
