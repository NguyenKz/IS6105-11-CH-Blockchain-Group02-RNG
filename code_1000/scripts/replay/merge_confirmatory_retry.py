#!/usr/bin/env python3
"""Merge the Step 11B infrastructure retry into the confirmatory holdout batch.

The initial 1,000-context confirmatory run left six contexts with
``replay_success=false`` because Anvil workers did not become ready under
parallel fork startup. Those contexts were retried sequentially into
``data/derived/confirmatory_holdout_retry/``. This script replaces the failure
rows in place by logical key, keeps an audit trail of the original failure
records, and regenerates the manifest and report.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BASE_DIR = ROOT / "data" / "derived" / "confirmatory_holdout"
RETRY_DIR = ROOT / "data" / "derived" / "confirmatory_holdout_retry"
BASE_MANIFEST = ROOT / "data" / "manifests" / "confirmatory_holdout_manifest.json"
RETRY_MANIFEST = ROOT / "data" / "manifests" / "confirmatory_holdout_retry_manifest.json"
MERGE_MANIFEST = ROOT / "data" / "manifests" / "confirmatory_holdout_merge.json"
REPORT = ROOT / "reports" / "confirmatory_holdout_report.md"
EVIDENCE_FILES = ("strategy_traces", "receipts", "traces", "events", "invariants")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, sort_keys=True) for row in rows) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def merge_rows(
    base_rows: list[dict[str, Any]],
    retry_rows: list[dict[str, Any]],
    retried_contexts: set[str],
) -> list[dict[str, Any]]:
    """Replace every base row of a retried context with the retry rows.

    Base rows are grouped contiguously per context in sampling order; retry
    rows keep the same per-context order, so replacement preserves the file
    ordering exactly.
    """
    retry_by_context: dict[str, list[dict[str, Any]]] = {}
    for row in retry_rows:
        retry_by_context.setdefault(row["context_id"], []).append(row)
    merged: list[dict[str, Any]] = []
    for row in base_rows:
        context_id = row["context_id"]
        if context_id in retried_contexts:
            replacement = retry_by_context.get(context_id, [])
            if replacement:
                merged.extend(replacement)
                retry_by_context[context_id] = []
        else:
            merged.append(row)
    leftovers = [row for rows in retry_by_context.values() for row in rows]
    merged.extend(leftovers)
    return merged


def main() -> int:
    base_manifest = json.loads(BASE_MANIFEST.read_text(encoding="utf-8"))
    retry_manifest = json.loads(RETRY_MANIFEST.read_text(encoding="utf-8"))
    initial_failures = base_manifest["failure_reasons"]

    contexts = {
        json.loads(line)["block_number"]: json.loads(line)
        for line in (RETRY_DIR / "input_contexts.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    failed_blocks = {item["block_number"] for item in initial_failures}
    if set(contexts) != failed_blocks:
        raise AssertionError("retry contexts differ from initially failed contexts")
    retried_context_ids = {
        f"bsc-mainnet:{row['block_hash']}" for row in contexts.values()
    }
    stratum = {
        f"bsc-mainnet:{row['block_hash']}": 1 + min(9, ((row["sampling_rank"] - 1) * 10) // 1000)
        for row in contexts.values()
    }

    base_observations = load_jsonl(BASE_DIR / "observations.jsonl")
    retry_observations = load_jsonl(RETRY_DIR / "observations.jsonl")

    base_failed = [row for row in base_observations if not row["replay_success"]]
    if {row["context_id"] for row in base_failed} != retried_context_ids:
        raise AssertionError("failed observation contexts differ from retry contexts")
    if not all(row["replay_success"] for row in retry_observations):
        raise AssertionError("retry output still contains failed observations")

    base_keys = {
        (row["context_id"], row["scenario_id"], row["seed"], row["cost_model_id"]): row
        for row in base_failed
    }
    retry_keys = {
        (row["context_id"], row["scenario_id"], row["seed"], row["cost_model_id"]): row
        for row in retry_observations
    }
    if set(base_keys) != set(retry_keys):
        raise AssertionError("retry logical keys do not match the failed rows")
    for key, retry_row in retry_keys.items():
        if retry_row["run_id"] != base_keys[key]["run_id"]:
            raise AssertionError(f"run_id changed across retry: {key}")
        retry_row["sampling_stratum"] = stratum[retry_row["context_id"]]

    merged_observations = merge_rows(base_observations, retry_observations, retried_context_ids)
    logical_keys = [
        (row["context_id"], row["scenario_id"], row["seed"], row["cost_model_id"])
        for row in merged_observations
    ]
    run_ids = [row["run_id"] for row in merged_observations]
    if len(set(logical_keys)) != len(logical_keys) or len(set(run_ids)) != len(run_ids):
        raise AssertionError("merged observations contain duplicate keys")
    if len(merged_observations) != len(base_observations):
        raise AssertionError("merged observation count changed")

    superseded = [
        {
            "context_id": row["context_id"],
            "scenario_id": row["scenario_id"],
            "cost_model_id": row["cost_model_id"],
            "run_id": row["run_id"],
            "failure_reason": row["failure_reason"],
            "row_sha256": hashlib.sha256(
                json.dumps(row, sort_keys=True).encode("utf-8")
            ).hexdigest(),
        }
        for row in base_failed
    ]

    write_jsonl(BASE_DIR / "observations.jsonl", merged_observations)
    for name in EVIDENCE_FILES:
        merged = merge_rows(
            load_jsonl(BASE_DIR / f"{name}.jsonl"),
            load_jsonl(RETRY_DIR / f"{name}.jsonl"),
            retried_context_ids,
        )
        write_jsonl(BASE_DIR / f"{name}.jsonl", merged)

    merged_manifest = dict(base_manifest)
    merged_manifest["successful_contexts"] = int(
        sum(1 for row in merged_observations if row["cost_model_id"] == "FEE_ONLY" and row["replay_success"])
        // 6
    )
    merged_manifest["failed_contexts"] = 0
    merged_manifest["observation_rows"] = len(merged_observations)
    merged_manifest["strategy_trace_rows"] = len(load_jsonl(BASE_DIR / "strategy_traces.jsonl"))
    merged_manifest["receipt_rows"] = len(load_jsonl(BASE_DIR / "receipts.jsonl"))
    merged_manifest["trace_rows"] = len(load_jsonl(BASE_DIR / "traces.jsonl"))
    merged_manifest["event_rows"] = len(load_jsonl(BASE_DIR / "events.jsonl"))
    merged_manifest["invariant_rows"] = len(load_jsonl(BASE_DIR / "invariants.jsonl"))
    merged_manifest["retry"] = {
        "kind": "infrastructure_retry",
        "reason": "Anvil did not become ready during parallel fork startup; retried sequentially with identical inputs",
        "initial_failure_reasons": initial_failures,
        "retry_manifest": "data/manifests/confirmatory_holdout_retry_manifest.json",
        "retry_output_dir": "data/derived/confirmatory_holdout_retry/",
        "retried_block_numbers": sorted(failed_blocks),
        "retried_contexts": len(retried_context_ids),
        "superseded_failure_rows": len(superseded),
        "merged_at_utc": utc_now(),
        "runtime_seconds": retry_manifest.get("runtime_seconds"),
        "merge_manifest": "data/manifests/confirmatory_holdout_merge.json",
    }
    BASE_MANIFEST.write_text(
        json.dumps(merged_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    merge_manifest = {
        "schema_version": "1.0",
        "merge_kind": "infrastructure_retry_logical_key_merge",
        "merged_at_utc": merged_manifest["retry"]["merged_at_utc"],
        "base_manifest": "data/manifests/confirmatory_holdout_manifest.json",
        "retry_manifest": "data/manifests/confirmatory_holdout_retry_manifest.json",
        "retried_block_numbers": sorted(failed_blocks),
        "retried_context_ids": sorted(retried_context_ids),
        "superseded_failure_rows": superseded,
        "merged_file_sha256": {
            name: sha256_file(BASE_DIR / f"{name}.jsonl")
            for name in ("observations", *EVIDENCE_FILES)
        },
        "merged_observation_rows": len(merged_observations),
        "logical_key_count": len(set(logical_keys)),
        "run_id_count": len(set(run_ids)),
    }
    MERGE_MANIFEST.write_text(
        json.dumps(merge_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from run_public_informed import write_report  # noqa: E402

    write_report(REPORT, merged_observations, [])
    report_text = REPORT.read_text(encoding="utf-8")
    report_text += (
        "\n## Infrastructure retry audit\n\n"
        "The first pass recorded six `RuntimeError:Anvil did not become ready` "
        "failures at blocks "
        + ", ".join(str(number) for number in sorted(failed_blocks))
        + " under eight parallel fork workers. Those six contexts were retried "
        "sequentially with identical pinned inputs into "
        "`data/derived/confirmatory_holdout_retry/` and merged by logical key. "
        "All six passed; the merged batch holds 1,000/1,000 successful contexts. "
        "The original failure rows are preserved as hashes in "
        "`data/manifests/confirmatory_holdout_merge.json`.\n"
    )
    REPORT.write_text(report_text, encoding="utf-8")

    print(f"merged {len(retried_context_ids)} retried contexts")
    print(f"observations: {len(merged_observations)} rows, all successful")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
