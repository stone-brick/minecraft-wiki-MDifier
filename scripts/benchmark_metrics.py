"""Benchmark helper metrics: HTTP instrumentation and latency projection.

Kept separate from benchmark.py so the pure calculations can be tested without
creating temp benchmark dirs or importing the package. No network I/O occurs at
import time.
"""

from __future__ import annotations

import threading
import time

import requests


class NetworkRecorder:
    """记录一次转换里所有 requests 顶层调用的墙钟耗时与重叠区间。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._calls: list[tuple[str, float, float, int, int | None]] = []
        self._original_send = None

    def __enter__(self):
        self._original_send = requests.Session.send
        original = self._original_send
        recorder = self

        def recording_send(session, request, **kwargs):
            started = time.perf_counter()
            response = None
            try:
                response = original(session, request, **kwargs)
                return response
            finally:
                ended = time.perf_counter()
                retry_count = 0
                if response is not None:
                    raw = getattr(response, "raw", None)
                    retries = getattr(raw, "retries", None)
                    history = getattr(retries, "history", [])
                    retry_count = len(history) if isinstance(history, list) else 0
                status = getattr(response, "status_code", None)
                method = str(getattr(request, "method", "?"))
                with recorder._lock:
                    recorder._calls.append((method, started, ended, retry_count, status))

        requests.Session.send = recording_send
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._original_send is not None:
            requests.Session.send = self._original_send
        return False

    @staticmethod
    def _union_seconds(intervals: list[tuple[float, float]]) -> float:
        if not intervals:
            return 0.0
        merged: list[list[float]] = []
        for start, end in sorted(intervals):
            if end <= start:
                continue
            if not merged or start > merged[-1][1]:
                merged.append([start, end])
            else:
                merged[-1][1] = max(merged[-1][1], end)
        return sum(end - start for start, end in merged)

    def summary(self, origin: float, total_seconds: float) -> dict:
        with self._lock:
            calls = list(self._calls)
        by_method: dict[str, dict] = {}
        intervals: list[tuple[float, float]] = []
        total_request_seconds = 0.0
        retries = 0
        for method, started, ended, retry_count, _status in calls:
            duration = max(0.0, ended - started)
            total_request_seconds += duration
            retries += retry_count
            start = max(0.0, started - origin)
            end = min(max(0.0, total_seconds), max(0.0, ended - origin))
            if end > start:
                intervals.append((start, end))
            bucket = by_method.setdefault(method, {"request_count": 0, "request_seconds_sum": 0.0})
            bucket["request_count"] += 1
            bucket["request_seconds_sum"] += duration
        for bucket in by_method.values():
            bucket["request_seconds_sum"] = round(bucket["request_seconds_sum"], 4)
            bucket["avg_seconds"] = round(
                bucket["request_seconds_sum"] / bucket["request_count"], 4
            )
        busy = self._union_seconds(intervals)
        count = len(calls)
        avg_latency = total_request_seconds / count if count else 0.0
        concurrency = total_request_seconds / busy if busy > 0 else 0.0
        return {
            "request_count": count,
            "request_seconds_sum": round(total_request_seconds, 4),
            "avg_request_ms": round(avg_latency * 1000, 2),
            "network_busy_seconds": round(busy, 4),
            "network_busy_share": round(busy / total_seconds, 4) if total_seconds else 0.0,
            "non_network_seconds": round(max(0.0, total_seconds - busy), 4),
            "effective_http_concurrency": round(concurrency, 3),
            "retry_count": retries,
            "by_method": by_method,
        }


def project_with_latency(
    elapsed_seconds: float, network: dict, assumed_avg_request_ms: float
) -> float:
    """按假设的平均 HTTP 请求耗时投影总时间（保留实测有效并发度）。

    仅调整网络在途墙钟：非网络时间固定为实测 E-U，网络在途时间按
    请求数×假设平均请求耗时/实测有效并发度 估计。它不是对真实 RTT 的
    纯网络传输拆分，也不模拟重试或队列变化。
    """
    count = float(network.get("request_count", 0))
    if count <= 0:
        return elapsed_seconds
    busy = float(network.get("network_busy_seconds", 0.0))
    concurrency = float(network.get("effective_http_concurrency", 0.0))
    if busy <= 0 or concurrency <= 0:
        return elapsed_seconds
    concurrency = max(0.01, concurrency)
    target_busy = count * (assumed_avg_request_ms / 1000.0) / concurrency
    return max(0.0, elapsed_seconds - busy + target_busy)
