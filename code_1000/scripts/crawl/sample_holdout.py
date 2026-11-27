#!/usr/bin/env python3
"""Deterministically sample and collect the Step 11B BSC holdout contexts."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from pinax_pilot import CallBudget, DEFAULT_RPC_BASE_URL, RpcClient, block_number, config_value, file_records, get_block, hex_int, load_dotenv, pinax_endpoint, receipt_data, utc_now, write_json

ROOT = Path(__file__).resolve().parents[2]
CHAIN_ID = 56
SEED = "6105"
BATCH_ID = "STEP11B_CONFIRMATORY_HOLDOUT"


def rank_blocks(start: int, end: int, seed: str = SEED) -> list[int]:
    return sorted(range(start, end + 1), key=lambda number: hashlib.sha256(f"{seed}|{CHAIN_ID}|{number}".encode()).digest())


def existing_pilot_numbers() -> set[int]:
    path = ROOT / "data" / "pilot_100" / "normalized" / "block_contexts.jsonl"
    if not path.exists():
        return set()
    return {int(json.loads(line)["block_number"]) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def normalized_row(block: dict[str, Any], receipt_count: int, receipt_mode: str, failures: list[str], rank: int) -> dict[str, Any]:
    return {
        "evidence_label": "OBSERVED", "sampling_batch_id": BATCH_ID,
        "sampling_seed": SEED, "sampling_rank": rank, "source_rpc_id": "pinax-bsc-rpc",
        "block_number": block_number(block), "block_hash": block.get("hash"),
        "parent_hash": block.get("parentHash"), "timestamp": hex_int(block["timestamp"]),
        "transaction_count": len(block.get("transactions") or []),
        "transaction_hashes": [tx["hash"] for tx in block.get("transactions") or [] if isinstance(tx, dict) and tx.get("hash")],
        "receipt_mode": receipt_mode, "receipt_count": receipt_count, "receipt_failures": failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "holdout_1000")
    parser.add_argument("--sample-size", type=int, default=1000)
    parser.add_argument("--reserve-size", type=int, default=200)
    parser.add_argument("--frame-size", type=int, default=2_000_000)
    parser.add_argument("--limit", type=int, help="testing limit; preserves deterministic order")
    parser.add_argument("--skip-receipts", action="store_true", help="smoke-test only")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    requested = min(args.sample_size + args.reserve_size, args.limit or args.sample_size + args.reserve_size)
    if min(args.sample_size, args.reserve_size, args.frame_size, requested) < 1:
        parser.error("sample, reserve, frame and requested sizes must be positive")

    dotenv = load_dotenv(ROOT / ".env")
    api_key = config_value("PINAX_API_KEY", dotenv)
    if not api_key:
        print("PINAX_API_KEY is missing", file=sys.stderr)
        return 2
    base_url = config_value("PINAX_RPC_BASE_URL", dotenv, config_value("PINAX_RPC_URL", dotenv, DEFAULT_RPC_BASE_URL))
    client = RpcClient(pinax_endpoint(str(base_url), api_key), "pinax-bsc-rpc", CallBudget(None))
    finalized = client.call("eth_getBlockByNumber", ["finalized", False])
    finalized_number = block_number(finalized)
    frame_end = finalized_number - 1
    frame_start = max(1, frame_end - args.frame_size + 1)
    ranked = rank_blocks(frame_start, frame_end)
    pilot = existing_pilot_numbers()
    blocks_dir, receipts_dir = args.output / "raw" / "blocks", args.output / "raw" / "receipts"
    normalized_path = args.output / "normalized" / "block_contexts.jsonl"
    normalized_path.parent.mkdir(parents=True, exist_ok=True)
    if args.workers < 1 or args.workers > 16:
        parser.error("workers must be between 1 and 16")
    exclusions: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []

    def collect(item: tuple[int, int]) -> tuple[int, dict[str, Any] | None, dict[str, Any] | None]:
        rank, number = item
        if number in pilot:
            return rank, None, {"block_number": number, "reason": "PILOT_OVERLAP", "sampling_rank": rank}
        block = get_block(client, number, blocks_dir)
        if not block or not block.get("hash") or not block.get("parentHash"):
            return rank, None, {"block_number": number, "reason": "BLOCK_OR_PARENT_MISSING", "sampling_rank": rank}
        if args.skip_receipts:
            receipts, mode, failures = [], "NOT_COLLECTED_SMOKE", []
        else:
            receipts, mode, failures = receipt_data(client, block, receipts_dir)
            if failures or len(receipts) != len(block.get("transactions") or []):
                return rank, None, {"block_number": number, "reason": "RECEIPT_INCOMPLETE", "sampling_rank": rank}
        return rank, normalized_row(block, len(receipts), mode, failures, rank), None

    cursor = 0
    window = max(32, requested // 20)
    while len(rows) < requested and cursor < len(ranked):
        candidates = list(enumerate(ranked[cursor:cursor + requested - len(rows) + window], start=cursor + 1))
        cursor += len(candidates)
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
            for rank, row, exclusion in executor.map(collect, candidates):
                if row is not None:
                    rows.append(row)
                if exclusion is not None:
                    exclusions.append(exclusion)
                if (len(rows) + len(exclusions)) % 50 == 0:
                    print(f"holdout processed={len(rows) + len(exclusions)} valid={len(rows)} target={requested}", flush=True)
        rows.sort(key=lambda row: row["sampling_rank"])
        exclusions.sort(key=lambda row: row["sampling_rank"])
    rows = rows[:requested]

    with normalized_path.open("w", encoding="utf-8") as handle:
        for row in rows: handle.write(json.dumps(row, sort_keys=True) + "\n")
    selected = rows[:min(args.sample_size, len(rows))]
    reserve = rows[len(selected):min(args.sample_size + args.reserve_size, len(rows))]
    manifest = {
        "schema_version": "1.0", "sampling_batch_id": BATCH_ID, "created_at_utc": utc_now(),
        "chain_id": CHAIN_ID, "seed": SEED,
        "finalized_marker": {"number": finalized_number, "hash": finalized.get("hash")},
        "sampling_frame": {"start": frame_start, "end": frame_end, "size": frame_end - frame_start + 1},
        "ranking_formula": "SHA256(seed|chain_id|block_number)",
        "pilot_overlap_count": sum(item["reason"] == "PILOT_OVERLAP" for item in exclusions),
        "selected_count": len(selected), "reserve_count": len(reserve),
        "selected_block_numbers": [row["block_number"] for row in selected],
        "reserve_block_numbers": [row["block_number"] for row in reserve],
        "exclusions": exclusions, "rpc_requests": client.request_count, "rpc_retries": client.retry_count,
        "receipts_collected": not args.skip_receipts, "authenticated_url_recorded": False,
    }
    write_json(args.output / "manifest.json", manifest)
    manifest["files"] = file_records(args.output)
    write_json(args.output / "manifest.json", manifest)
    print(f"selected={len(selected)} reserve={len(reserve)} exclusions={len(exclusions)}")
    return 0 if len(rows) == requested else 1


if __name__ == "__main__":
    raise SystemExit(main())
