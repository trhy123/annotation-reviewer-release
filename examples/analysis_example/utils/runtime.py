from __future__ import annotations
import hashlib, json, os, platform, sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from importlib.metadata import PackageNotFoundError, version
import multiprocessing
from pathlib import Path


def write_manifest(path, *, inputs, config, package_version, extra=None):
    def digest(p):
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1024*1024), b""):
                h.update(chunk)
        return h.hexdigest()
    dependencies = {}
    for name in ("numpy", "pandas", "scipy", "threadpoolctl"):
        try:
            dependencies[name] = version(name)
        except PackageNotFoundError:
            continue
    payload = {"package_version": package_version, "python": sys.version, "platform": platform.platform(),
               "dependencies": dependencies,
               "inputs": [{"path": str(p), "sha256": digest(p)} for p in inputs],
               "config": config, "extra": extra or {}}
    Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def worker_limit(*, cpu_budget=None, memory_budget_mb=None, estimated_task_mb=None, reserve_cpus=1):
    """Conservative worker count; memory budget is explicit and estimates are caller supplied."""
    cpus = os.cpu_count() or 1
    available = max(1, cpus - max(0, reserve_cpus))
    cpu_limit = available if cpu_budget is None else max(0, min(available, int(cpu_budget)))
    if memory_budget_mb is None or estimated_task_mb is None or estimated_task_mb <= 0:
        return cpu_limit
    mem_limit = int(memory_budget_mb // estimated_task_mb)
    return max(0, min(cpu_limit, mem_limit))


def _invoke_task(worker, task, inner_threads):
    try:
        from threadpoolctl import threadpool_limits
    except ImportError:
        threadpool_limits = None
    try:
        if threadpool_limits is None:
            return {"ok": True, "result": worker(task), "task": task}
        with threadpool_limits(limits=inner_threads):
            return {"ok": True, "result": worker(task), "task": task}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "task": task}


def run_process_tasks(worker, tasks, *, max_workers=1, inner_threads=1):
    """Run independent, picklable tasks with deterministic result order and failure isolation.

    Workers must open their own read-only SQLite connection and write only to task-specific
    temporary/output paths. The helper deliberately does not share DB handles or output files.
    """
    tasks = list(tasks)
    if not tasks:
        return []
    if max_workers < 1:
        raise ValueError("Resource budget does not allow one task.")
    if max_workers == 1:
        return [_invoke_task(worker, task, inner_threads) for task in tasks]
    results = [None] * len(tasks)
    # Spawn is portable across Windows/macOS/Linux and avoids forking a GUI/BLAS process.
    with ProcessPoolExecutor(max_workers=int(max_workers), mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = {pool.submit(_invoke_task, worker, task, inner_threads): i for i, task in enumerate(tasks)}
        for future in as_completed(futures):
            index = futures[future]
            try:
                results[index] = future.result()
            except Exception as exc:
                results[index] = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "task": tasks[index]}
    return results
