#!/usr/bin/env python3
"""缓存跨进程文件锁的独立实测脚本。

每次运行只使用一个新的临时缓存目录，并在真实独立子进程中验证：
1. 持有锁时，另一个进程的 save_cache 会阻塞到锁释放；
2. 持锁进程异常退出后，操作系统释放锁，后续保存能完成；
3. 多个进程并发 save_cache 后，所有新增条目都保留。

不依赖 pytest，不接触用户真实缓存。退出码 0 表示全部通过。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def _load_cache_module():
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    from minecraft_wiki_mdifier import cache

    return cache


def _run_worker(args: argparse.Namespace) -> int:
    cache = _load_cache_module()
    if args.worker == "hold":
        with cache._cache_file_lock():
            print("READY", flush=True)
            sys.stdin.readline()
        cache.save_cache({"holder": {"text": "holder"}})
        return 0
    if args.worker == "contend":
        print("ATTEMPT", flush=True)
        started = time.perf_counter()
        cache.save_cache({args.key: {"text": "contender"}})
        elapsed = time.perf_counter() - started
        print(json.dumps({"wait_seconds": elapsed}), flush=True)
        return 0
    if args.worker == "crash_holder":
        with cache._cache_file_lock():
            print("READY", flush=True)
            os._exit(17)  # 模拟崩溃：不执行 __exit__，由操作系统回收文件锁。
        return 0
    if args.worker == "stress":
        started = time.perf_counter()
        worker = args.worker_id
        for index in range(args.writes):
            cache.save_cache(
                {f"w{worker}-{index}": {"text": f"payload-{index}", "padding": "x" * 64}}
            )
        elapsed = time.perf_counter() - started
        print(json.dumps({"worker": worker, "elapsed_seconds": elapsed}), flush=True)
        return 0
    raise ValueError(f"unknown worker: {args.worker}")


def _spawn(cache_dir: Path, *worker_args: object):
    env = os.environ.copy()
    env["MDIFFER_CACHE_DIR"] = str(cache_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    return subprocess.Popen(
        [sys.executable, "-B", str(Path(__file__).resolve()), *map(str, worker_args)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )


def _kill(proc: subprocess.Popen | None) -> None:
    if proc is not None and proc.poll() is None:
        proc.kill()
        proc.wait(timeout=5)


def _communicate(
    proc: subprocess.Popen, timeout: float, label: str, *, expected_returncode: int = 0
) -> str:
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill(proc)
        raise RuntimeError(f"{label} 超时（{timeout}s）") from exc
    if proc.returncode != expected_returncode:
        raise RuntimeError(f"{label} 退出 {proc.returncode}: {stderr.strip()}")
    return stdout


def _read_json_line(text: str) -> dict:
    for line in reversed(text.splitlines()):
        if line.strip().startswith("{"):
            return json.loads(line)
    raise RuntimeError(f"worker 未输出 JSON: {text!r}")


def _blocking_probe(cache_dir: Path, timeout: float) -> dict:
    holder = contender = None
    try:
        holder = _spawn(cache_dir, "--worker", "hold")
        ready = holder.stdout.readline().strip()
        if ready != "READY":
            raise RuntimeError(f"holder 未就绪: {ready!r}")
        contender = _spawn(cache_dir, "--worker", "contend", "--key", "contender")
        attempt = contender.stdout.readline().strip()
        if attempt != "ATTEMPT":
            raise RuntimeError(f"contender 未开始: {attempt!r}")
        time.sleep(0.35)
        blocked = contender.poll() is None
        holder.stdin.write("\n")
        holder.stdin.flush()
        _communicate(holder, timeout, "holder")
        contender_rest = _communicate(contender, timeout, "contender")
        wait_seconds = _read_json_line(contender_rest)["wait_seconds"]
        entries = set(json.loads((cache_dir / "templates.json").read_text(encoding="utf-8")))
        expected = {"holder", "contender"}
        passed = blocked and entries == expected
        return {
            "name": "exclusive_blocking",
            "passed": passed,
            "contender_was_blocked": blocked,
            "contender_wait_seconds": round(wait_seconds, 3),
            "entries": sorted(entries),
        }
    finally:
        _kill(contender)
        _kill(holder)


def _crash_release_probe(cache_dir: Path, timeout: float) -> dict:
    holder = None
    try:
        holder = _spawn(cache_dir, "--worker", "crash_holder")
        if holder.stdout.readline().strip() != "READY":
            raise RuntimeError("crash holder 未就绪")
        _communicate(holder, timeout, "crash holder", expected_returncode=17)
        holder_exit = holder.returncode
        contender = _spawn(cache_dir, "--worker", "contend", "--key", "after_crash")
        try:
            output = _communicate(contender, timeout, "after crash")
        finally:
            _kill(contender)
        wait_seconds = _read_json_line(output)["wait_seconds"]
        entries = set(json.loads((cache_dir / "templates.json").read_text(encoding="utf-8")))
        passed = holder_exit == 17 and entries == {"after_crash"}
        return {
            "name": "crash_release",
            "passed": passed,
            "holder_exit_code": holder_exit,
            "successor_wait_seconds": round(wait_seconds, 3),
            "entries": sorted(entries),
        }
    finally:
        _kill(holder)


def _stress_round(cache_dir: Path, workers: int, writes: int, timeout: float) -> dict:
    cache_file = cache_dir / "templates.json"
    cache_file.unlink(missing_ok=True)
    started = time.perf_counter()
    processes = [
        _spawn(cache_dir, "--worker", "stress", "--worker-id", worker, "--writes", writes)
        for worker in range(workers)
    ]
    child_elapsed = []
    try:
        for proc in processes:
            stdout = _communicate(proc, timeout, "stress writer")
            child_elapsed.append(_read_json_line(stdout)["elapsed_seconds"])
    finally:
        for proc in processes:
            _kill(proc)
    wall = time.perf_counter() - started
    entries = set(json.loads(cache_file.read_text(encoding="utf-8")))
    expected = {f"w{worker}-{index}" for worker in range(workers) for index in range(writes)}
    missing = sorted(expected - entries)
    return {
        "name": "concurrent_writes",
        "passed": not missing and len(entries) == len(expected),
        "workers": workers,
        "writes_per_worker": writes,
        "expected_entries": len(expected),
        "actual_entries": len(entries),
        "missing_entries": len(missing),
        "wall_seconds": round(wall, 3),
        "max_worker_seconds": round(max(child_elapsed), 3),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=["hold", "contend", "crash_holder", "stress"])
    parser.add_argument("--worker-id", type=int, default=0)
    parser.add_argument("--writes", type=int, default=25)
    parser.add_argument("--key", default="contender")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--report", type=Path, help="可选：将实测结果写入 JSON")
    args = parser.parse_args(argv)
    if args.worker:
        return _run_worker(args)
    if args.workers < 1 or args.writes < 1 or args.rounds < 1:
        parser.error("--workers/--writes/--rounds 必须 >= 1")

    report: dict = {"checks": [], "stress_rounds": []}
    all_passed = True
    with tempfile.TemporaryDirectory(prefix="mdifier-cache-lock-probe-") as tmp:
        cache_dir = Path(tmp)
        report["cache_dir"] = str(cache_dir)
        print("缓存跨进程文件锁独立实测")
        print(f"隔离缓存目录: {cache_dir}")
        try:
            for name, probe in (
                ("blocking", _blocking_probe),
                ("crash-release", _crash_release_probe),
            ):
                scenario_dir = cache_dir / name
                scenario_dir.mkdir()
                check = probe(scenario_dir, args.timeout)
                report["checks"].append(check)
                all_passed &= bool(check["passed"])
                print(
                    f"[{'PASS' if check['passed'] else 'FAIL'}] {json.dumps(check, ensure_ascii=False)}"
                )
            for round_index in range(1, args.rounds + 1):
                scenario_dir = cache_dir / f"stress-{round_index}"
                scenario_dir.mkdir()
                check = _stress_round(scenario_dir, args.workers, args.writes, args.timeout)
                check["round"] = round_index
                report["stress_rounds"].append(check)
                all_passed &= bool(check["passed"])
                print(
                    f"[{'PASS' if check['passed'] else 'FAIL'}] {json.dumps(check, ensure_ascii=False)}"
                )
        except Exception as exc:
            all_passed = False
            report["error"] = f"{type(exc).__name__}: {exc}"
            print(f"[ERROR] {report['error']}", file=sys.stderr)

    report["passed"] = bool(all_passed)
    print(f"结论: {'全部通过' if all_passed else '存在失败'}")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"JSON 报告: {args.report}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
