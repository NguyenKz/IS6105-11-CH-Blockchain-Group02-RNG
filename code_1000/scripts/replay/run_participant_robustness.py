#!/usr/bin/env python3
"""Run the exploratory 2/5/10-participant Step 11B robustness batch."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from run_fixture import COMMIT_SELECTOR, PLAY_SELECTOR, SAFE_PLAY_SELECTOR, branch_state, call_reverts, call_word, deploy, pad_bytes32, quantity, trace
from run_fixture import PRIZE_WEI_SELECTOR
from run_pilot import COST_MODELS, SCENARIOS, branch_validity, configuration, execute_branch, execution_valid, make_observation, start_anvil, stop_anvil, utc_now
from run_public_informed import FINALIZE_ENTROPY_SELECTOR, RULES, annotate_observation, constructor_arguments, protected_output, raw_block_from_root, write_jsonl, write_report
from strategies.common import StrategyResult

ROOT = Path(__file__).resolve().parents[2]
BATCH_ID = "STEP11B_PARTICIPANT_ROBUSTNESS"
SELECTION_SEED = "6105-participant-robustness"
STRATEGY_VARIANT = "DECLARED_BEST_RESPONSE"
COUNTS = (2, 5, 10)
DEFAULT_OUTPUT = ROOT / "data" / "derived" / "participant_robustness"
PARTICIPANT_CONTRACTS = {
    "weak": "Fomo3dParticipantGame",
    "safe": "CommitBeforeEntropyParticipantGame",
}


def secret_for(index: int) -> str:
    return f"{index + 1:064x}"


def commitment_for(secret: str) -> str:
    return subprocess.check_output(["cast", "keccak", "0x" + secret], text=True).strip().removeprefix("0x")


def constructor_arguments_weak(raw: dict[str, Any], attacker: str, count: int) -> str:
    return constructor_arguments(raw, attacker) + f"{count:064x}"


def orders(count: int, target_index: int, strategy_id: str) -> tuple[list[str], list[str]]:
    """Declared best-response orders built only from the public target index.

    - searcher: canonical order (searcher cannot reorder honest transactions);
    - builder_reorder: attacker inserted at the public target position while the
      honest relative order is preserved; canonical when already optimal;
    - builder_selective_inclusion: the single pre-declared honest candidate
      (honest_0) is omitted only when that omission alone lets the attacker win;
      otherwise the canonical order is kept.
    """
    honest = [f"honest_{index}" for index in range(count - 1)]
    canonical = honest + ["attacker"]
    if strategy_id == "builder_reorder":
        manipulated = honest.copy()
        manipulated.insert(target_index, "attacker")
        return canonical, manipulated
    if strategy_id == "builder_selective_inclusion" and target_index == count - 2:
        return canonical, honest[1:] + ["attacker"]
    return canonical, canonical


def strategy_result(strategy_id: str, canonical: list[str], selected: list[str], target: int) -> StrategyResult:
    excluded = tuple(name for name in canonical if name not in selected)
    return StrategyResult(
        strategy_id=strategy_id, strategy_version="2.0-declared-best-response",
        candidate_transactions=tuple(canonical), selected_order=tuple(selected),
        excluded_transactions=excluded,
        search_budget={"attacker_positions": len(canonical), "declared_omission_candidates": 1},
        validity_checks={"nonce": True, "dependency": True, "signature": True, "gas_limit": True, "state": True, "same_transaction_set": not excluded},
        objective_value="attacker_win_if_public_target_allows", stop_reason="DECLARED_BEST_RESPONSE",
        attacker_input=target if strategy_id == "searcher_only" else 0,
        metadata={"uses_post_execution_outcome": False, "public_target_index": target},
    )


def setup_safe(rpc: Any, weak_address: str, address: str, actors: dict[str, str], secrets: dict[str, str], block_hash: str) -> tuple[dict[str, bool], list[dict[str, Any]]]:
    evidence = []
    before = branch_state(rpc, address, safe=True)
    names = list(actors)
    for position, name in enumerate(names):
        commitment = commitment_for(secrets[name])
        receipt = rpc.send(actors[name], COMMIT_SELECTOR + pad_bytes32(commitment), address)
        evidence.append({"action": "commit", "participant": name, "receipt": receipt, "trace": trace(rpc, receipt["transactionHash"])})
        if position == 0:
            immutable = call_reverts(rpc, address, COMMIT_SELECTOR + pad_bytes32(commitment), actors[name])
    before_finalize = branch_state(rpc, address, safe=True)
    receipt = rpc.send(actors[names[0]], FINALIZE_ENTROPY_SELECTOR + pad_bytes32(block_hash), address)
    evidence.append({"action": "finalize_entropy", "participant": names[0], "receipt": receipt, "trace": trace(rpc, receipt["transactionHash"])})
    after = branch_state(rpc, address, safe=True)
    return {
        "commitments_before_entropy": not before["target_finalized"] and not before_finalize["target_finalized"] and after["target_finalized"],
        "entropy_unavailable_before_final_commit": not before_finalize["target_finalized"],
        "commitment_immutability": immutable,
        "same_participant_set": before_finalize["committed_count"] == len(actors),
        "same_payoff_rule": (
            call_word(rpc, weak_address, PRIZE_WEI_SELECTOR)
            == call_word(rpc, address, PRIZE_WEI_SELECTOR)
        ),
    }, evidence


def purge_context(result: dict[str, list[dict[str, Any]]], context_id: str, count: int) -> None:
    for name in ("observations", "strategy_traces", "receipts", "traces", "events", "invariants"):
        result[name][:] = [
            row for row in result[name]
            if not (row["context_id"] == context_id and row.get("participant_count") == count)
        ]


def run_one(index: int, context: dict[str, Any], count: int, api_key: str, base_url: str, port: int, raw_root: Path, code_version: str, stratum: int) -> tuple[int, bool, dict[str, list[dict[str, Any]]]]:
    result = {name: [] for name in ("observations", "strategy_traces", "receipts", "traces", "events", "invariants", "failures")}
    raw = raw_block_from_root(context, raw_root)
    raw.update({"block_number": context["block_number"], "block_hash": context["block_hash"], "parent_hash": context["parent_hash"], "source_rpc_id": context["source_rpc_id"]})
    process = None
    context_id = f"bsc-mainnet:{context['block_hash']}"
    try:
        process, rpc = start_anvil(api_key, base_url, context["block_number"] - 1, port)
        accounts = rpc.call("eth_accounts")
        if len(accounts) < count:
            raise RuntimeError(f"Anvil exposed {len(accounts)} accounts; need {count}")
        names = [f"honest_{i}" for i in range(count - 1)] + ["attacker"]
        actors = dict(zip(names, accounts[:count]))
        secrets = {name: secret_for(i) for i, name in enumerate(names)}
        raw["actors"] = actors
        weak_address, _ = deploy(rpc, ROOT, PARTICIPANT_CONTRACTS["weak"], constructor_arguments_weak(raw, actors["attacker"], count))
        safe_address, _ = deploy(rpc, ROOT, PARTICIPANT_CONTRACTS["safe"], f"{count:064x}")
        safe_checks, setup_evidence = setup_safe(rpc, weak_address, safe_address, actors, secrets, context["block_hash"])
        if not all(safe_checks.values()):
            raise RuntimeError(f"safe checks failed: {safe_checks}")
        raw["safe_reference_checks"] = safe_checks
        for item in setup_evidence:
            identity = {"context_id": context_id, "participant_count": count, "scenario_id": "SETUP", "branch": "setup", "participant": item["participant"], "action": item["action"], "transaction_hash": item["receipt"]["transactionHash"]}
            result["receipts"].append({**identity, "receipt": item["receipt"]})
            result["traces"].append({**identity, "trace": item["trace"]})
            result["events"].append({**identity, "logs": item["receipt"].get("logs", [])})
        weak_target = branch_state(rpc, weak_address, safe=False)["target_index"]
        for scenario_id, family, strategy_id in SCENARIOS:
            address, safe = (safe_address, True) if family == "safe" else (weak_address, False)
            canonical_order, selected_order = orders(count, weak_target, strategy_id)
            strategy = strategy_result(strategy_id, canonical_order, selected_order, weak_target)
            inputs = {name: 0 for name in names}
            manipulated_inputs = dict(inputs)
            if strategy_id == "searcher_only":
                manipulated_inputs["attacker"] = weak_target
            selector = SAFE_PLAY_SELECTOR if safe else PLAY_SELECTOR
            canonical = execute_branch(rpc, address, actors, canonical_order, selector, inputs=None if safe else inputs, secrets=secrets if safe else None, safe=safe)
            manipulated = execute_branch(rpc, address, actors, selected_order, selector, inputs=None if safe else manipulated_inputs, secrets=secrets if safe else None, safe=safe)
            canonical["attacker_address"] = actors["attacker"]
            manipulated["attacker_address"] = actors["attacker"]
            canonical_checks = branch_validity(canonical, actors, quantity(raw["gasLimit"]), tuple(canonical_order))
            manipulated_checks = branch_validity(manipulated, actors, quantity(raw["gasLimit"]), tuple(canonical_order))
            result["strategy_traces"].append({"context_id": context_id, "scenario_id": scenario_id, "participant_count": count, "strategy_variant": STRATEGY_VARIANT, **strategy.as_dict(), "canonical_runtime_validity": canonical_checks, "manipulated_runtime_validity": manipulated_checks})
            for branch_name, branch in (("canonical", canonical), ("manipulated", manipulated)):
                for tx in branch["transactions"]:
                    identity = {"context_id": context_id, "scenario_id": scenario_id, "participant_count": count, "branch": branch_name, "participant": tx["participant"], "transaction_hash": tx["tx_hash"]}
                    result["receipts"].append({**identity, "receipt": tx["receipt"]})
                    result["traces"].append({**identity, "trace": tx["trace"]})
                    result["events"].append({**identity, "logs": tx["receipt"].get("logs", [])})
            can_win = canonical["post_state"]["winner"].lower() == actors["attacker"].lower()
            man_win = manipulated["post_state"]["winner"].lower() == actors["attacker"].lower()
            result["invariants"].append({"context_id": context_id, "scenario_id": scenario_id, "participant_count": count, "canonical_valid": execution_valid(canonical_checks), "manipulated_valid": execution_valid(manipulated_checks), "canonical_snapshot_restored": canonical["snapshot_restored"], "manipulated_snapshot_restored": manipulated["snapshot_restored"], "searcher_order_unchanged": strategy_id != "searcher_only" or canonical_order == selected_order, "builder_input_unchanged": strategy_id == "searcher_only" or inputs == manipulated_inputs, "safe_reorder_preserves_winner": family != "safe" or strategy_id != "builder_reorder" or can_win == man_win, "uses_post_execution_outcome": False})
            for cost_model in COST_MODELS:
                row = make_observation(raw, scenario_id, family, "SEARCHER" if strategy_id == "searcher_only" else "BUILDER", "PUBLIC_ONLY" if strategy_id == "searcher_only" else "BUILDER_RECEIVED", {"searcher_only": "SEARCHER_ONLY", "builder_reorder": "BUILDER_REORDER", "builder_selective_inclusion": "BUILDER_SELECTIVE_INCLUSION"}[strategy_id], strategy_id, strategy, canonical, manipulated, cost_model, code_version, received_set=tuple(canonical_order))
                row = annotate_observation(row, family, code_version)
                row.update({"sampling_batch_id": BATCH_ID, "participant_count": count, "strategy_variant": STRATEGY_VARIANT, "sampling_stratum": stratum})
                row["run_id"] = hashlib.sha256("|".join((row["run_id"], BATCH_ID, str(count), STRATEGY_VARIANT)).encode()).hexdigest()
                result["observations"].append(row)
        return index, True, result
    except Exception as error:
        reason = f"{type(error).__name__}:{error}"
        purge_context(result, context_id, count)
        raw.setdefault("actors", {})
        names = [f"honest_{i}" for i in range(count - 1)] + ["attacker"]
        canonical_order = names
        result["failures"].append({"context_id": context_id, "block_number": context["block_number"], "participant_count": count, "failure_reason": reason})
        for scenario_id, family, strategy_id in SCENARIOS:
            _, selected_order = orders(count, 0, strategy_id)
            strategy = strategy_result(strategy_id, list(canonical_order), selected_order, 0)
            for cost_model in COST_MODELS:
                row = make_observation(raw, scenario_id, family, "SEARCHER" if strategy_id == "searcher_only" else "BUILDER", "PUBLIC_ONLY" if strategy_id == "searcher_only" else "BUILDER_RECEIVED", {"searcher_only": "SEARCHER_ONLY", "builder_reorder": "BUILDER_REORDER", "builder_selective_inclusion": "BUILDER_SELECTIVE_INCLUSION"}[strategy_id], strategy_id, strategy, None, None, cost_model, code_version, reason, received_set=tuple(canonical_order))
                row = annotate_observation(row, family, code_version)
                row.update({"sampling_batch_id": BATCH_ID, "participant_count": count, "strategy_variant": STRATEGY_VARIANT, "sampling_stratum": stratum})
                row["run_id"] = hashlib.sha256("|".join((row["run_id"], BATCH_ID, str(count), STRATEGY_VARIANT)).encode()).hexdigest()
                result["observations"].append(row)
        return index, False, result
    finally:
        if process is not None:
            stop_anvil(process)


def code_fingerprint() -> str:
    digest = hashlib.sha256()
    for path in (
        Path(__file__),
        ROOT / "replay" / "src" / "Fomo3dParticipantGame.sol",
        ROOT / "replay" / "src" / "CommitBeforeEntropyParticipantGame.sol",
        ROOT / "scripts" / "replay" / "run_pilot.py",
        ROOT / "scripts" / "replay" / "run_public_informed.py",
        ROOT / "research" / "schema" / "bsc_rng_mev_replay.schema.json",
    ):
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def select_contexts(contexts: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    ranked = sorted(
        contexts,
        key=lambda row: hashlib.sha256(f"{SELECTION_SEED}|{row['block_hash']}".encode()).digest(),
    )
    return ranked[:limit]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contexts", type=Path, default=ROOT / "data" / "holdout_1000" / "normalized" / "block_contexts.jsonl")
    parser.add_argument("--raw-root", type=Path, default=ROOT / "data" / "holdout_1000" / "raw")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--manifest", type=Path, default=ROOT / "data" / "manifests" / "participant_robustness_manifest.json")
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "participant_robustness_report.md")
    parser.add_argument("--participant-count", type=str, default=",".join(str(count) for count in COUNTS))
    parser.add_argument("--strategy-variant", choices=(STRATEGY_VARIANT,), default=STRATEGY_VARIANT)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--port", type=int, default=20547)
    args = parser.parse_args()
    counts = tuple(int(value) for value in args.participant_count.split(","))
    if not counts or any(count not in COUNTS for count in counts):
        parser.error("participant counts must be drawn from 2,5,10")
    if not 1 <= args.limit <= 200 or not 1 <= args.workers <= 8:
        parser.error("limit 1..200; workers 1..8")
    resolved_output = args.output.resolve()
    if protected_output(args.output) and (
        resolved_output != DEFAULT_OUTPUT.resolve()
        or (DEFAULT_OUTPUT / "observations.jsonl").exists()
    ):
        parser.error("refusing to write into a protected or completed batch directory")

    all_contexts = [
        json.loads(line)
        for line in args.contexts.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ][:1000]
    selected = select_contexts(all_contexts, args.limit)
    strata = {
        row["block_number"]: 1 + min(9, (rank * 10) // len(selected))
        for rank, row in enumerate(selected)
    }
    api_key, base_url = configuration()
    fingerprint = code_fingerprint()
    started = time.monotonic()
    completed: dict[int, tuple[bool, dict[str, list[dict[str, Any]]]]] = {}
    jobs = [(i, c, n) for n in counts for i, c in enumerate(selected)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(run_one, i, c, n, api_key, base_url, args.port + job, args.raw_root, fingerprint, strata[c["block_number"]]): job
            for job, (i, c, n) in enumerate(jobs)
        }
        for future in concurrent.futures.as_completed(futures):
            job = futures[future]
            i, _, n = jobs[job]
            _, ok, payload = future.result()
            completed[job] = (ok, payload)
            print(f"participant context={i + 1}/{len(selected)} n={n} status={'PASS' if ok else 'FAIL'}", flush=True)
    combined = {name: [] for name in ("observations", "strategy_traces", "receipts", "traces", "events", "invariants", "failures")}
    success = 0
    for job in range(len(jobs)):
        ok, payload = completed[job]
        success += int(ok)
        for name in combined:
            combined[name].extend(payload[name])
    args.output.mkdir(parents=True, exist_ok=True)
    for name in ("observations", "strategy_traces", "receipts", "traces", "events", "invariants"):
        write_jsonl(args.output / f"{name}.jsonl", combined[name])
    manifest = {
        "schema_version": "1.0",
        "sampling_batch_id": BATCH_ID,
        "sampling_seed": SELECTION_SEED,
        "selection_rule": "SHA256(6105-participant-robustness|block_hash) rank over the 1,000 confirmatory contexts",
        "contexts_path": str(args.contexts),
        "context_count": len(selected),
        "participant_counts": list(counts),
        "scenario_execution_count": len(selected) * len(counts) * len(SCENARIOS),
        "observation_rows": len(combined["observations"]),
        "successful_context_count_runs": success,
        "failed_context_count_runs": len(combined["failures"]),
        "failure_reasons": combined["failures"],
        "strategy_variant": args.strategy_variant,
        "strategy_trace_rows": len(combined["strategy_traces"]),
        "receipt_rows": len(combined["receipts"]),
        "trace_rows": len(combined["traces"]),
        "event_rows": len(combined["events"]),
        "invariant_rows": len(combined["invariants"]),
        "rule_families": [
            {"contract": PARTICIPANT_CONTRACTS["weak"], **RULES["weak"]},
            {"contract": PARTICIPANT_CONTRACTS["safe"], **RULES["safe"]},
        ],
        "cost_models": list(COST_MODELS),
        "runtime_seconds": round(time.monotonic() - started, 3),
        "code_fingerprint": fingerprint,
        "execution": f"{args.workers} isolated local Anvil workers; no mainnet transaction submission",
        "source_rpc_id": "pinax-bsc-rpc",
        "authenticated_url_recorded": False,
        "provenance_manifest": "data/public_rule_evidence/manifest.json",
        "created_at_utc": utc_now(),
        "analysis_label": "EXPLORATORY",
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_report(args.report, combined["observations"], combined["failures"])
    report_text = args.report.read_text(encoding="utf-8")
    args.report.write_text(
        report_text.replace(
            "# Public-informed synthetic replay report",
            "# Participant robustness replay report (EXPLORATORY)",
            1,
        ),
        encoding="utf-8",
    )
    print(f"participant robustness: {success}/{len(jobs)} context-count runs")
    print(f"observations: {len(combined['observations'])}")
    return 0 if success == len(jobs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
