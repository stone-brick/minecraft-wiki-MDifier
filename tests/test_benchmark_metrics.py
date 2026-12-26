import pytest
import requests

from scripts.benchmark_metrics import NetworkRecorder, project_with_latency


def test_union_seconds_merges_overlapping_requests():
    intervals = [(0.0, 2.0), (1.0, 4.0), (4.0, 5.0), (10.0, 11.0)]
    assert NetworkRecorder._union_seconds(intervals) == pytest.approx(6.0)


def test_network_summary_uses_union_not_sum_for_busy_share():
    recorder = NetworkRecorder()
    recorder._calls = [
        ("GET", 1.0, 3.0, 0, 200),
        ("GET", 2.0, 5.0, 0, 200),
        ("POST", 6.0, 8.0, 1, 200),
    ]
    summary = recorder.summary(origin=0.0, total_seconds=10.0)
    assert summary["request_count"] == 3
    assert summary["request_seconds_sum"] == pytest.approx(7.0)
    assert summary["avg_request_ms"] == pytest.approx(2333.33, abs=0.01)
    assert summary["network_busy_seconds"] == pytest.approx(6.0)
    assert summary["network_busy_share"] == pytest.approx(0.6)
    assert summary["non_network_seconds"] == pytest.approx(4.0)
    assert summary["effective_http_concurrency"] == pytest.approx(7.0 / 6.0, abs=0.001)
    assert summary["retry_count"] == 1
    assert summary["by_method"]["GET"]["request_count"] == 2
    assert summary["by_method"]["GET"]["avg_seconds"] == pytest.approx(2.5)
    assert summary["by_method"]["POST"]["request_count"] == 1


def test_network_recorder_restores_session_send():
    original = requests.Session.send
    with NetworkRecorder():
        assert requests.Session.send is not original
    assert requests.Session.send is original


def test_latency_projection_preserves_non_network_time():
    network = {
        "request_count": 10,
        "network_busy_seconds": 8.0,
        "effective_http_concurrency": 1.25,
    }
    # target busy = 10 * 0.5s / 1.25 = 4s; local = 10 - 8 = 2s.
    assert project_with_latency(10.0, network, 500.0) == pytest.approx(6.0)
    assert project_with_latency(10.0, network, 0.0) == pytest.approx(2.0)
    assert project_with_latency(10.0, {"request_count": 0}, 500.0) == 10.0
