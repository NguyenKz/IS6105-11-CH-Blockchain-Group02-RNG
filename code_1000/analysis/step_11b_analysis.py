#!/usr/bin/env python3
"""Reproducible Step 11B confirmatory + participant-robustness analysis.

Inputs:
- data/derived/confirmatory_holdout/      (1,000 contexts, LEGACY_FIRST_ALTERNATIVE)
- data/derived/participant_robustness/    (200 contexts x {2,5,10}, DECLARED_BEST_RESPONSE, EXPLORATORY)

All bid/opportunity figures stay labeled MODELED. Selective-inclusion liveness
remains NOT_CHECKED. No acceptance criterion requires a positive or
significant effect.
"""
from __future__ import annotations

import hashlib
import json
import math
import platform
from decimal import Decimal
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

TOPIC_ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP_SEED = 6105
BOOTSTRAP_RESAMPLES = 10_000
RANDOMIZATION_RESAMPLES = 10_000
STRATA_COUNT = 10

FAMILIES = {
    "FOMO3D_PUBLIC_CONTEXT_HASH_MODULO": "Fomo3D-inspired weak",
    "DICE2WIN_COMMIT_BLOCKHASH": "Dice2Win-inspired safe reference",
}
CAPABILITIES = [
    "SEARCHER_ONLY",
    "BUILDER_REORDER",
    "BUILDER_SELECTIVE_INCLUSION",
]
WEAK_FAMILY = "FOMO3D_PUBLIC_CONTEXT_HASH_MODULO"
SAFE_FAMILY = "DICE2WIN_COMMIT_BLOCKHASH"
PRIMARY_FAMILY = WEAK_FAMILY
PRIMARY_CAPABILITY = "BUILDER_REORDER"
PARTICIPANT_COUNTS = (2, 5, 10)


def read_jsonl(path: Path) -> pd.DataFrame:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return pd.DataFrame(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_inputs(topic_root: Path = TOPIC_ROOT) -> dict[str, Any]:
    confirm_dir = topic_root / "data" / "derived" / "confirmatory_holdout"
    robust_dir = topic_root / "data" / "derived" / "participant_robustness"
    paths = {
        "confirm_observations": confirm_dir / "observations.jsonl",
        "confirm_manifest": topic_root / "data" / "manifests" / "confirmatory_holdout_manifest.json",
        "robust_observations": robust_dir / "observations.jsonl",
        "robust_manifest": topic_root / "data" / "manifests" / "participant_robustness_manifest.json",
        "robust_invariants": robust_dir / "invariants.jsonl",
    }
    return {
        "paths": paths,
        "confirm_observations": read_jsonl(paths["confirm_observations"]),
        "confirm_manifest": json.loads(paths["confirm_manifest"].read_text(encoding="utf-8")),
        "robust_observations": read_jsonl(paths["robust_observations"]),
        "robust_manifest": json.loads(paths["robust_manifest"].read_text(encoding="utf-8")),
        "robust_invariants": read_jsonl(paths["robust_invariants"]),
    }


def validate_inputs(inputs: dict[str, Any]) -> pd.DataFrame:
    confirm = inputs["confirm_observations"]
    robust = inputs["robust_observations"]
    confirm_fee = confirm[confirm["cost_model_id"] == "FEE_ONLY"]
    robust_fee = robust[robust["cost_model_id"] == "FEE_ONLY"]
    logical = ["context_id", "scenario_id", "participant_count", "cost_model_id"]
    checks = {
        "confirm_observation_rows": len(confirm) == 24_000,
        "confirm_contexts": confirm["context_id"].nunique() == 1_000,
        "confirm_fee_rows": len(confirm_fee) == 6_000,
        "confirm_no_failures": bool(confirm["replay_success"].all()),
        "confirm_unique_logical_keys": not confirm.duplicated(logical).any(),
        "confirm_unique_run_ids": not confirm["run_id"].duplicated().any(),
        "confirm_strategy_legacy": (confirm["strategy_variant"] == "LEGACY_FIRST_ALTERNATIVE").all(),
        "robust_observation_rows": len(robust) == 14_400,
        "robust_contexts": robust["context_id"].nunique() == 200,
        "robust_fee_rows": len(robust_fee) == 3_600,
        "robust_no_failures": bool(robust["replay_success"].all()),
        "robust_unique_logical_keys": not robust.duplicated(logical).any(),
        "robust_unique_run_ids": not robust["run_id"].duplicated().any(),
        "robust_strategy_best_response": (
            robust["strategy_variant"] == "DECLARED_BEST_RESPONSE"
        ).all(),
        "robust_participant_counts": sorted(robust["participant_count"].unique()) == [2, 5, 10],
        "robust_contexts_subset_of_confirm": robust["context_id"].isin(confirm["context_id"]).all(),
        "confirm_participant_count_two": (confirm["participant_count"] == 2).all(),
        "selective_liveness_unchecked": (
            confirm[confirm["capability"] == "BUILDER_SELECTIVE_INCLUSION"]["validity_checks"].map(
                lambda checks: not checks.get("liveness_checked", False)
            ).all()
            and robust[robust["capability"] == "BUILDER_SELECTIVE_INCLUSION"]["validity_checks"].map(
                lambda checks: not checks.get("liveness_checked", False)
            ).all()
        ),
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise AssertionError(f"Step 11B input validation failed: {', '.join(failed)}")
    return pd.DataFrame(
        {"check": list(checks), "status": ["PASS" if value else "FAIL" for value in checks.values()]}
    )


def prepare_rows(frame: pd.DataFrame) -> pd.DataFrame:
    rows = frame[frame["cost_model_id"] == "FEE_ONLY"].copy()
    rows["family_label"] = rows["rule_family_id"].map(FAMILIES)
    rows["execution_valid"] = rows["replay_success"].astype(bool)
    decided = rows["canonical_win"].notna() & rows["manipulated_win"].notna()
    rows["valid_pair"] = rows["execution_valid"] & decided
    rows["outcome_difference"] = np.where(
        rows["valid_pair"],
        rows["manipulated_win"].astype(int) - rows["canonical_win"].astype(int),
        np.nan,
    )
    rows["liveness_checked"] = rows["validity_checks"].map(
        lambda checks: checks.get("liveness_checked") if isinstance(checks, dict) else None
    )
    canonical_orders = rows["canonical_order"].map(tuple)
    manipulated_orders = rows["manipulated_outcome"].map(
        lambda outcome: tuple(outcome["order"]) if isinstance(outcome, dict) else ()
    )
    rows["order_changed"] = rows["valid_pair"] & (canonical_orders != manipulated_orders)
    rows["tx_omitted"] = rows["excluded_transactions"].map(lambda txs: len(txs) > 0)
    return rows


def bootstrap_interval(
    values: np.ndarray,
    *,
    seed: int = BOOTSTRAP_SEED,
    resamples: int = BOOTSTRAP_RESAMPLES,
) -> tuple[float, float]:
    values = np.sort(np.asarray(values, dtype=float))
    if values.size == 0:
        return math.nan, math.nan
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, values.size, size=(resamples, values.size))
    means = values[indices].mean(axis=1)
    return tuple(np.percentile(means, [2.5, 97.5]).tolist())


def paired_randomization_pvalue(
    differences: np.ndarray,
    *,
    seed: int = BOOTSTRAP_SEED,
    resamples: int = RANDOMIZATION_RESAMPLES,
) -> float:
    """Two-sided paired sign-flip randomization p-value on the mean."""
    differences = np.asarray(differences, dtype=float)
    differences = differences[~np.isnan(differences)]
    if differences.size == 0:
        return math.nan
    observed = abs(differences.mean())
    rng = np.random.default_rng(seed)
    signs = rng.choice((-1.0, 1.0), size=(resamples, differences.size))
    permuted_means = np.abs((signs * differences).mean(axis=1))
    return float((1 + (permuted_means >= observed).sum()) / (resamples + 1))


def transition_counts(group: pd.DataFrame) -> dict[str, int]:
    valid = group[group["valid_pair"]]
    canonical = valid["canonical_win"].astype(bool)
    manipulated = valid["manipulated_win"].astype(bool)
    return {
        "loss_to_win": int((~canonical & manipulated).sum()),
        "win_to_loss": int((canonical & ~manipulated).sum()),
        "unchanged_win": int((canonical & manipulated).sum()),
        "unchanged_loss": int((~canonical & ~manipulated).sum()),
    }


def worst_case_bounds(group: pd.DataFrame) -> dict[str, float]:
    """delta_p_win bounds treating undecided/missing pairs as best/worst case.

    Missing manipulated outcomes are assigned loss (lower bound) and win
    (upper bound) respectively; canonical outcomes stay as observed.
    """
    decided = group["valid_pair"]
    canonical = group["canonical_win"].fillna(False).astype(int)
    manipulated = group["manipulated_win"]
    lower = ((manipulated.fillna(False).astype(int)) - canonical).mean()
    upper = ((manipulated.fillna(True).astype(int)) - canonical).mean()
    point = (
        (manipulated[decided].astype(int) - canonical[decided]).mean()
        if decided.any()
        else math.nan
    )
    return {
        "delta_point": float(point) if decided.any() else math.nan,
        "delta_worst_lower": float(lower),
        "delta_worst_upper": float(upper),
        "undecided_pairs": int((~decided).sum()),
    }


def summarize_dataset(rows: pd.DataFrame, dataset: str) -> pd.DataFrame:
    records: list[dict[str, Any]] = []
    group_cols = ["family_id", "capability"]
    work = rows.rename(columns={"rule_family_id": "family_id"})
    extra = ["participant_count"] if "participant_count" in rows.columns else []
    for keys, group in work.groupby(group_cols + extra, sort=True):
        keys = keys if isinstance(keys, tuple) else (keys,)
        row = dict(zip(group_cols + extra, keys))
        valid = group[group["valid_pair"]]
        differences = valid["outcome_difference"].to_numpy(dtype=float)
        low, high = bootstrap_interval(differences)
        bounds = worst_case_bounds(group)
        records.append({
            "dataset": dataset,
            **row,
            "family_label": FAMILIES.get(row["family_id"], row["family_id"]),
            "total_pairs": len(group),
            "valid_pairs": len(valid),
            "failed_pairs": int((~group["execution_valid"]).sum()),
            "validity_rate": float(group["execution_valid"].mean()),
            "canonical_wins": int(valid["canonical_win"].sum()),
            "manipulated_wins": int(valid["manipulated_win"].sum()),
            "canonical_win_rate": float(valid["canonical_win"].mean()),
            "manipulated_win_rate": float(valid["manipulated_win"].mean()),
            "delta_p_win": float(differences.mean()),
            "ci_95_low": low,
            "ci_95_high": high,
            "delta_worst_lower": bounds["delta_worst_lower"],
            "delta_worst_upper": bounds["delta_worst_upper"],
            "winner_change_rate": float((differences != 0).mean()),
            "reorder_action_rate": float(group["order_changed"].mean()),
            "omission_action_rate": float(group["tx_omitted"].mean()),
            "liveness_status": (
                "NOT_CHECKED"
                if row["capability"] == "BUILDER_SELECTIVE_INCLUSION"
                else "NOT_APPLICABLE"
            ),
            **transition_counts(group),
        })
    return pd.DataFrame(records)


def randomization_table(rows: pd.DataFrame, dataset: str) -> pd.DataFrame:
    records = []
    work = rows.rename(columns={"rule_family_id": "family_id"})
    for (family_id, capability), group in work.groupby(
        ["family_id", "capability"], sort=True
    ):
        differences = group.loc[group["valid_pair"], "outcome_difference"].to_numpy(float)
        p_value = paired_randomization_pvalue(differences)
        records.append({
            "dataset": dataset,
            "family_id": family_id,
            "capability": capability,
            "paired_contexts": int((~np.isnan(differences)).sum()),
            "observed_delta_p_win": float(np.nanmean(differences)),
            "randomization_p_two_sided": p_value,
            "is_primary_comparison": bool(
                family_id == PRIMARY_FAMILY and capability == PRIMARY_CAPABILITY
            ),
        })
    return pd.DataFrame(records)


def block_strata(rows: pd.DataFrame, dataset: str) -> pd.DataFrame:
    work = rows.rename(columns={"rule_family_id": "family_id"}).copy()
    block_col = "source_block_number" if "source_block_number" in work else "pre_state_block"
    work["_stratum"] = pd.qcut(
        work[block_col].astype("int64"), STRATA_COUNT, labels=False, duplicates="drop"
    )
    records = []
    for (stratum, family_id, capability), group in work.groupby(
        ["_stratum", "family_id", "capability"], sort=True
    ):
        valid = group[group["valid_pair"]]
        differences = valid["outcome_difference"].to_numpy(dtype=float)
        records.append({
            "dataset": dataset,
            "stratum": int(stratum),
            "block_min": int(group[block_col].min()),
            "block_max": int(group[block_col].max()),
            "family_id": family_id,
            "capability": capability,
            "pairs": len(group),
            "delta_p_win": float(np.nanmean(differences)),
        })
    return pd.DataFrame(records)


def legacy_vs_best_response(
    confirm: pd.DataFrame, robust: pd.DataFrame
) -> pd.DataFrame:
    """Match robustness n=2 best-response rows to confirmatory legacy rows."""
    legacy = confirm[
        ["context_id", "rule_family_id", "capability", "outcome_difference", "valid_pair"]
    ].rename(columns={"outcome_difference": "legacy_difference"})
    best = robust[robust["participant_count"] == 2][
        ["context_id", "rule_family_id", "capability", "outcome_difference", "valid_pair"]
    ].rename(columns={"outcome_difference": "best_response_difference"})
    paired = legacy.merge(
        best,
        on=["context_id", "rule_family_id", "capability"],
        how="inner",
        validate="one_to_one",
    )
    paired = paired[paired["valid_pair_x"] & paired["valid_pair_y"]]
    records = []
    for (family_id, capability), group in paired.groupby(
        ["rule_family_id", "capability"], sort=True
    ):
        difference = (group["best_response_difference"] - group["legacy_difference"]).to_numpy(float)
        low, high = bootstrap_interval(difference)
        records.append({
            "family_id": family_id,
            "capability": capability,
            "matched_contexts": len(group),
            "legacy_delta_p_win": float(group["legacy_difference"].mean()),
            "best_response_delta_p_win": float(group["best_response_difference"].mean()),
            "difference": float(difference.mean()),
            "ci_95_low": low,
            "ci_95_high": high,
        })
    return pd.DataFrame(records)


def economic_summary(rows: pd.DataFrame, dataset: str) -> pd.DataFrame:
    records = []
    valid = rows[
        rows["replay_success"]
        & rows["canonical_win"].notna()
        & rows["manipulated_win"].notna()
    ]
    group_cols = ["rule_family_id", "capability", "cost_model_id"]
    if "participant_count" in rows.columns:
        group_cols.append("participant_count")
    for keys, group in valid.groupby(group_cols, sort=True):
        keys = keys if isinstance(keys, tuple) else (keys,)
        row = dict(zip(group_cols, keys))
        n = len(group)
        difference_sum = sum(
            int(manipulated) - int(canonical)
            for canonical, manipulated in zip(group["canonical_win"], group["manipulated_win"])
        )
        delta = Decimal(difference_sum) / Decimal(n)
        prize = Decimal(str(group["prize_wei"].iloc[0]))
        tx_cost = sum(Decimal(str(value)) for value in group["attacker_tx_cost_wei"]) / Decimal(n)
        bid = sum(Decimal(str(value)) for value in group["explicit_bid_or_bribe_wei"]) / Decimal(n)
        opportunity = sum(Decimal(str(value)) for value in group["opportunity_cost_wei"]) / Decimal(n)
        total_cost = tx_cost + bid + opportunity
        incremental_payout = delta * prize
        net_profit = incremental_payout - total_cost
        break_even = None
        if delta > 0:
            break_even = int((total_cost / delta).to_integral_value(rounding="ROUND_CEILING"))
        records.append({
            "dataset": dataset,
            **row,
            "family_label": FAMILIES.get(row["rule_family_id"], row["rule_family_id"]),
            "valid_pairs": n,
            "delta_p_win": float(delta),
            "declared_prize_wei": str(int(prize)),
            "mean_tx_cost_wei": str(int(tx_cost)),
            "mean_bid_wei": str(int(bid)),
            "mean_opportunity_cost_wei": str(int(opportunity)),
            "mean_total_cost_wei": str(int(total_cost)),
            "incremental_expected_payout_wei": str(int(incremental_payout)),
            "net_profit_at_declared_prize_wei": str(int(net_profit)),
            "break_even_prize_wei": None if break_even is None else str(break_even),
            "cost_evidence": "REPLAYED_FEE_PLUS_MODELED_BID_AND_OPPORTUNITY",
        })
    return pd.DataFrame(records)


def safe_reference_comparison(rows: pd.DataFrame, dataset: str) -> pd.DataFrame:
    valid = rows[rows["valid_pair"]]
    pivot = valid.pivot_table(
        index=["context_id", "capability"] + (["participant_count"] if "participant_count" in rows.columns else []),
        columns="rule_family_id",
        values="outcome_difference",
    )
    index_names = ["capability"] + (
        ["participant_count"] if "participant_count" in rows.columns else []
    )
    records = []
    for keys, group in pivot.groupby(level=index_names):
        keys = keys if isinstance(keys, tuple) else (keys,)
        row = dict(zip(index_names, keys))
        paired = group[[WEAK_FAMILY, SAFE_FAMILY]].dropna()
        reduction = (paired[WEAK_FAMILY] - paired[SAFE_FAMILY]).to_numpy(dtype=float)
        low, high = bootstrap_interval(reduction)
        records.append({
            "dataset": dataset,
            **row,
            "paired_contexts": len(paired),
            "weak_delta_p_win": float(paired[WEAK_FAMILY].mean()),
            "safe_delta_p_win": float(paired[SAFE_FAMILY].mean()),
            "delta_reduction": float(reduction.mean()),
            "ci_95_low": low,
            "ci_95_high": high,
            "safe_provenance_status": "RULE_UNCONFIRMED",
        })
    return pd.DataFrame(records)


def coverage_table(inputs: dict[str, Any]) -> pd.DataFrame:
    confirm = inputs["confirm_observations"]
    robust = inputs["robust_observations"]
    confirm_manifest = inputs["confirm_manifest"]
    robust_manifest = inputs["robust_manifest"]
    return pd.DataFrame([
        {
            "dataset": "CONFIRMATORY_HOLDOUT",
            "analysis_label": "CONFIRMATORY",
            "strategy_variant": "LEGACY_FIRST_ALTERNATIVE",
            "observation_rows": len(confirm),
            "scenario_executions": len(confirm[confirm["cost_model_id"] == "FEE_ONLY"]),
            "contexts": confirm["context_id"].nunique(),
            "participant_counts": "2",
            "failed_contexts": 0,
            "retried_infrastructure_failures": len(
                confirm_manifest.get("failure_reasons", [])
            ),
        },
        {
            "dataset": "PARTICIPANT_ROBUSTNESS",
            "analysis_label": "EXPLORATORY",
            "strategy_variant": "DECLARED_BEST_RESPONSE",
            "observation_rows": len(robust),
            "scenario_executions": len(robust[robust["cost_model_id"] == "FEE_ONLY"]),
            "contexts": robust["context_id"].nunique(),
            "participant_counts": "2,5,10",
            "failed_contexts": int(robust_manifest.get("failed_context_count_runs", 0)),
            "retried_infrastructure_failures": 0,
        },
    ])


def build_results(inputs: dict[str, Any]) -> dict[str, pd.DataFrame]:
    audit = validate_inputs(inputs)
    confirm = prepare_rows(inputs["confirm_observations"])
    robust = prepare_rows(inputs["robust_observations"])
    confirm_summary = summarize_dataset(confirm, "CONFIRMATORY_HOLDOUT")
    robust_summary = summarize_dataset(robust, "PARTICIPANT_ROBUSTNESS")
    return {
        "audit": audit,
        "coverage": coverage_table(inputs),
        "confirm_summary": confirm_summary,
        "robust_summary": robust_summary,
        "randomization": pd.concat(
            [
                randomization_table(confirm, "CONFIRMATORY_HOLDOUT"),
                randomization_table(robust, "PARTICIPANT_ROBUSTNESS"),
            ],
            ignore_index=True,
        ),
        "strata_confirm": block_strata(confirm, "CONFIRMATORY_HOLDOUT"),
        "strata_robust": block_strata(robust, "PARTICIPANT_ROBUSTNESS"),
        "legacy_vs_best_response": legacy_vs_best_response(confirm, robust),
        "economics_confirm": economic_summary(
            inputs["confirm_observations"], "CONFIRMATORY_HOLDOUT"
        ),
        "economics_robust": economic_summary(
            inputs["robust_observations"], "PARTICIPANT_ROBUSTNESS"
        ),
        "safe_reference_confirm": safe_reference_comparison(confirm, "CONFIRMATORY_HOLDOUT"),
        "safe_reference_robust": safe_reference_comparison(robust, "PARTICIPANT_ROBUSTNESS"),
    }


def _save_figure(fig: plt.Figure, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160, bbox_inches="tight", metadata={"Software": "Step 11B analysis"})
    plt.close(fig)


def create_figures(results: dict[str, pd.DataFrame], figures_dir: Path) -> list[Path]:
    plt.rcParams.update({
        "figure.figsize": (10, 5.5),
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.alpha": 0.22,
        "font.size": 10,
    })
    paths: list[Path] = []

    summary = results["confirm_summary"]
    ordered = summary.sort_values(["family_id", "capability"]).reset_index(drop=True)
    labels = [
        f"{FAMILIES[row.family_id]}\n{row.capability}" for row in ordered.itertuples()
    ]
    values = ordered["delta_p_win"].to_numpy()
    lower = values - ordered["ci_95_low"].to_numpy()
    upper = ordered["ci_95_high"].to_numpy() - values
    fig, ax = plt.subplots(figsize=(10, 6))
    ax.errorbar(
        values, np.arange(len(values)), xerr=[lower, upper], fmt="o", color="#264653", capsize=4
    )
    ax.axvline(0, color="#555555", linewidth=1)
    ax.set_yticks(np.arange(len(labels)), labels)
    ax.set_xlabel("delta_p_win with paired bootstrap 95% interval")
    ax.set_title("Confirmatory holdout (1,000 contexts): paired capability effects")
    path = figures_dir / "step_11b_01_confirmatory_delta_ci.png"
    _save_figure(fig, path)
    paths.append(path)

    strata = results["strata_confirm"]
    weak = strata[
        (strata["family_id"] == WEAK_FAMILY)
        & (strata["capability"] == "BUILDER_REORDER")
    ].sort_values("stratum")
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.bar(
        weak["stratum"].astype(str),
        weak["delta_p_win"],
        color="#486581",
    )
    ax.axhline(0, color="#555555", linewidth=1)
    ax.set_xlabel("Block-range stratum (decile, oldest to newest)")
    ax.set_ylabel("delta_p_win")
    ax.set_title("Confirmatory builder-reorder effect across 10 block strata (weak family)")
    for tick, (_, srow) in zip(ax.get_xticklabels(), weak.iterrows()):
        tick.set_rotation(45)
    ax2 = ax.twiny()
    ax2.set_xlim(ax.get_xlim())
    ax2.set_xticks(range(len(weak)))
    ax2.set_xticklabels(
        [f"{int(b/1e6)}M" for b in weak["block_min"]], fontsize=8
    )
    ax2.set_xlabel("stratum block minimum (millions)", fontsize=8)
    path = figures_dir / "step_11b_02_block_strata.png"
    _save_figure(fig, path)
    paths.append(path)

    robust = results["robust_summary"]
    pivot = robust[
        (robust["family_id"] == WEAK_FAMILY)
    ].pivot_table(
        index="capability", columns="participant_count", values="delta_p_win"
    ).reindex(CAPABILITIES)
    fig, ax = plt.subplots(figsize=(10, 5))
    pivot.plot(kind="bar", ax=ax, color=["#486581", "#2a9d8f", "#e9c46a"])
    ax.axhline(0, color="#555555", linewidth=1)
    ax.set_xlabel("Capability")
    ax.set_ylabel("delta_p_win")
    ax.set_title("Exploratory participant robustness (200 contexts, DECLARED_BEST_RESPONSE)")
    ax.legend(title="participant_count")
    path = figures_dir / "step_11b_03_participant_counts.png"
    _save_figure(fig, path)
    paths.append(path)

    economics = results["economics_confirm"]
    positive = economics[
        (economics["rule_family_id"] == WEAK_FAMILY)
        & (economics["capability"] == "BUILDER_REORDER")
    ]
    fig, ax = plt.subplots(figsize=(10, 5.5))
    prizes = np.geomspace(1e-4, 1e0, 300)
    colors = {
        "FEE_ONLY": "#486581",
        "OPPORTUNITY_LOW": "#2a9d8f",
        "OPPORTUNITY_BASE": "#e9c46a",
        "OPPORTUNITY_HIGH": "#d64545",
    }
    for _, row in positive.iterrows():
        delta = float(row["delta_p_win"])
        total_cost = int(row["mean_total_cost_wei"])
        net = delta * prizes - total_cost
        ax.plot(prizes / 1e18, net / 1e18, label=row["cost_model_id"], color=colors.get(row["cost_model_id"]))
    ax.axhline(0, color="#555555", linewidth=1)
    ax.set_xscale("log")
    ax.set_xlabel("Declared prize (BNB, log scale)")
    ax.set_ylabel("Modeled net profit per attempt (BNB)")
    ax.set_title("MODELED economic sensitivity: confirmatory builder reorder (weak family)")
    ax.legend(title="cost_model_id")
    path = figures_dir / "step_11b_04_economic_sensitivity.png"
    _save_figure(fig, path)
    paths.append(path)
    return paths


TABLE_EXPORTS = {
    "audit": "step_11b_input_audit.csv",
    "coverage": "step_11b_coverage.csv",
    "confirm_summary": "step_11b_confirmatory_summary.csv",
    "robust_summary": "step_11b_participant_summary.csv",
    "randomization": "step_11b_randomization_test.csv",
    "strata_confirm": "step_11b_block_strata_confirmatory.csv",
    "strata_robust": "step_11b_block_strata_robustness.csv",
    "legacy_vs_best_response": "step_11b_legacy_vs_best_response.csv",
    "economics_confirm": "step_11b_economic_sensitivity_confirmatory.csv",
    "economics_robust": "step_11b_economic_sensitivity_robustness.csv",
    "safe_reference_confirm": "step_11b_safe_reference_confirmatory.csv",
    "safe_reference_robust": "step_11b_safe_reference_robustness.csv",
}


def _markdown_table(frame: pd.DataFrame, columns: list[str]) -> str:
    display = frame[columns].copy()
    for column in display.select_dtypes(include=["float"]).columns:
        display[column] = display[column].map(
            lambda value: "" if pd.isna(value) else f"{value:.4f}"
        )
    header = "| " + " | ".join(columns) + " |"
    separator = "| " + " | ".join("---" for _ in columns) + " |"
    rows = [
        "| " + " | ".join(str(value) for value in row) + " |"
        for row in display.itertuples(index=False, name=None)
    ]
    return "\n".join([header, separator, *rows])


def write_reports(results: dict[str, pd.DataFrame], reports_dir: Path) -> None:
    confirm = results["confirm_summary"]
    robust = results["robust_summary"]
    randomization = results["randomization"]
    matched = results["legacy_vs_best_response"]
    economics = results["economics_confirm"]
    safe = results["safe_reference_confirm"]
    strata = results["strata_confirm"]

    primary = randomization[
        randomization["is_primary_comparison"]
        & (randomization["dataset"] == "CONFIRMATORY_HOLDOUT")
    ].iloc[0]
    summary_columns = [
        "family_id", "capability", "valid_pairs", "canonical_win_rate",
        "manipulated_win_rate", "delta_p_win", "ci_95_low", "ci_95_high",
        "reorder_action_rate", "omission_action_rate", "liveness_status",
    ]
    transition_columns = [
        "family_id", "capability", "loss_to_win", "win_to_loss",
        "unchanged_win", "unchanged_loss",
    ]
    rand_columns = [
        "dataset", "family_id", "capability", "paired_contexts",
        "observed_delta_p_win", "randomization_p_two_sided",
    ]
    matched_columns = [
        "family_id", "capability", "matched_contexts", "legacy_delta_p_win",
        "best_response_delta_p_win", "difference", "ci_95_low", "ci_95_high",
    ]
    robust_columns = [
        "family_id", "capability", "participant_count", "valid_pairs",
        "delta_p_win", "ci_95_low", "ci_95_high",
    ]
    econ_columns = [
        "rule_family_id", "capability", "cost_model_id", "delta_p_win",
        "mean_total_cost_wei", "break_even_prize_wei", "cost_evidence",
    ]
    safe_columns = [
        "capability", "paired_contexts", "weak_delta_p_win", "safe_delta_p_win",
        "delta_reduction", "ci_95_low", "ci_95_high", "safe_provenance_status",
    ]
    strata_weak = strata[
        (strata["family_id"] == WEAK_FAMILY)
        & (strata["capability"] == "BUILDER_REORDER")
    ]
    strata_columns = ["stratum", "block_min", "block_max", "pairs", "delta_p_win"]

    text = f"""# Step 11B confirmatory + robustness results

All numbers are derived from controlled local replay on pinned BSC contexts.
They do not show that a historical BSC actor performed an attack. Bid and
opportunity-cost figures are `MODELED`; selective-inclusion liveness is
`NOT_CHECKED`.

## 1. Confirmatory holdout (1,000 contexts, LEGACY_FIRST_ALTERNATIVE)

{_markdown_table(confirm, summary_columns)}

Transition counts:

{_markdown_table(confirm, transition_columns)}

The confirmatory primary comparison (weak Fomo3D-inspired family, builder
reorder) has `delta_p_win = {primary['observed_delta_p_win']:+.4f}` with a
two-sided paired randomization p-value of
`{primary['randomization_p_two_sided']:.4f}` (10,000 sign-flip resamples,
seed {BOOTSTRAP_SEED}). The pre-registered strategy did **not** produce a
stable positive attacker advantage on the 1,000-context holdout. All six
initial infrastructure failures (`Anvil did not become ready`) passed on
sequential retry; final validity is 1.000 and no outcome was missing, so the
worst-case bounds equal the point estimates.

## 2. Paired randomization tests

{_markdown_table(randomization, rand_columns)}

## 3. Results across 10 block-range strata (confirmatory, weak family, reorder)

{_markdown_table(strata_weak, strata_columns)}

## 4. Legacy vs declared best-response on 200 matched contexts

{_markdown_table(matched, matched_columns)}

On identical contexts, `DECLARED_BEST_RESPONSE` reorder lifts the weak-family
attacker win rate while the legacy first-alternative strategy does not. This
separates the capability ceiling from the deployed Step 10/11 strategy: the
advantage is strategy-dependent, not guaranteed by builder position alone.

## 5. Participant robustness (200 contexts x {{2, 5, 10}}, EXPLORATORY)

{_markdown_table(robust, robust_columns)}

Participant counts are controlled workloads, not complete block competition.
Larger counts dilute the single-attacker win rate but keep the
builder-capability ordering intact.

## 6. Economic sensitivity (MODELED, confirmatory)

{_markdown_table(economics, econ_columns)}

## 7. Weak vs safe reference (confirmatory)

{_markdown_table(safe, safe_columns)}

## Claim boundary

- Synthetic adapters are not deployed applications; replay is not evidence of
  a historical attack.
- No prevalence, all-BSC exploitability, or real profitability is inferred.
- Selective inclusion keeps `liveness_status = NOT_CHECKED`.
- Participant counts 2/5/10 are controlled workloads.
"""
    (reports_dir / "step_11b_results.md").write_text(text, encoding="utf-8")


def export_results(
    inputs: dict[str, Any],
    results: dict[str, pd.DataFrame],
    topic_root: Path = TOPIC_ROOT,
) -> dict[str, Any]:
    tables_dir = topic_root / "reports" / "tables"
    figures_dir = topic_root / "reports" / "figures"
    tables_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)
    table_paths = {}
    for key, filename in TABLE_EXPORTS.items():
        path = tables_dir / filename
        results[key].to_csv(path, index=False)
        table_paths[key] = path
    figure_paths = create_figures(results, figures_dir)
    write_reports(results, topic_root / "reports")

    manifest = {
        "analysis": "STEP_11B_CONFIRMATORY_ROBUSTNESS",
        "bootstrap_seed": BOOTSTRAP_SEED,
        "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
        "randomization_seed": BOOTSTRAP_SEED,
        "randomization_resamples": RANDOMIZATION_RESAMPLES,
        "strata_count": STRATA_COUNT,
        "primary_comparison": {
            "family_id": PRIMARY_FAMILY,
            "capability": PRIMARY_CAPABILITY,
        },
        "python_version": platform.python_version(),
        "dependency_versions": {
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "matplotlib": matplotlib.__version__,
        },
        "input_hashes": {
            name: sha256(path) for name, path in inputs["paths"].items()
        },
        "row_counts": {
            "confirm_observations": len(inputs["confirm_observations"]),
            "robust_observations": len(inputs["robust_observations"]),
            "robust_invariants": len(inputs["robust_invariants"]),
        },
        "outputs": {
            "tables": [f"reports/tables/{name}" for name in TABLE_EXPORTS.values()],
            "figures": [
                str(path.relative_to(topic_root)) for path in figure_paths
            ],
            "reports": ["reports/step_11b_results.md"],
        },
        "output_sha256": {
            **{f"reports/tables/{name}": sha256(path) for name, path in table_paths.items()},
            **{
                str(path.relative_to(topic_root)): sha256(path)
                for path in figure_paths
            },
            "reports/step_11b_results.md": sha256(
                topic_root / "reports" / "step_11b_results.md"
            ),
        },
    }
    manifest_path = topic_root / "analysis" / "step_11b_analysis_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def run_analysis(
    topic_root: Path = TOPIC_ROOT, *, export: bool = True
) -> tuple[dict[str, Any], dict[str, pd.DataFrame], dict[str, Any] | None]:
    inputs = load_inputs(topic_root)
    results = build_results(inputs)
    manifest = export_results(inputs, results, topic_root) if export else None
    return inputs, results, manifest


if __name__ == "__main__":
    _, result_tables, _ = run_analysis()
    primary = result_tables["randomization"][
        result_tables["randomization"]["is_primary_comparison"]
        & (result_tables["randomization"]["dataset"] == "CONFIRMATORY_HOLDOUT")
    ].iloc[0]
    print(
        f"primary delta_p_win={primary['observed_delta_p_win']:+.4f} "
        f"p={primary['randomization_p_two_sided']:.4f}"
    )
    print("Step 11B analysis: PASS")
