"""Deterministic client sharding across worker processes with exclusive client ownership."""
from __future__ import annotations
from concurrent.futures import ProcessPoolExecutor
import hashlib
from typing import Callable


def shard_for(client_id: str, workers: int) -> int:
    if workers < 1:
        raise ValueError("workers must be positive")
    return int(hashlib.sha256(client_id.encode()).hexdigest(), 16) % workers


def assign_shards(client_ids: list[str], workers: int) -> dict[int, list[str]]:
    if workers < 1:
        raise ValueError("workers must be positive")
    if len(client_ids) != len(set(client_ids)):
        raise ValueError("client_ids must be unique across shards")
    buckets: dict[int, list[str]] = {w: [] for w in range(workers)}
    for cid in sorted(client_ids):
        buckets[shard_for(cid, workers)].append(cid)
    return {w: cids for w, cids in buckets.items() if cids}


def run_sharded(
    client_ids: list[str],
    workers: int,
    worker_fn: Callable[[int, list[str]], dict],
) -> dict[int, dict]:
    """Execute shard-exclusive client workloads either inline (workers=1) or across processes."""
    shards = assign_shards(client_ids, workers)
    if workers <= 1 or len(shards) <= 1:
        return {shard_id: worker_fn(shard_id, cids) for shard_id, cids in shards.items()}
    results: dict[int, dict] = {}
    with ProcessPoolExecutor(max_workers=min(workers, len(shards))) as pool:
        futures = {pool.submit(worker_fn, shard_id, cids): shard_id for shard_id, cids in shards.items()}
        for fut, shard_id in futures.items():
            results[shard_id] = fut.result()
    return results
