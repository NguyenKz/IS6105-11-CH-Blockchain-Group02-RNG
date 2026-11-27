#!/usr/bin/env python3
"""Pure checks for the participant-robustness declared best-response runner."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import run_participant_robustness as runner


def test_orders_searcher_keeps_canonical() -> None:
    for count in (2, 5, 10):
        canonical, selected = runner.orders(count, 0, "searcher_only")
        assert selected == canonical
        assert selected[-1] == "attacker" and len(selected) == count


def test_orders_reorder_uses_public_target_only() -> None:
    for count in (2, 5, 10):
        honest = [f"honest_{i}" for i in range(count - 1)]
        for target in range(count):
            canonical, selected = runner.orders(count, target, "builder_reorder")
            assert canonical == honest + ["attacker"]
            assert [name for name in selected if name != "attacker"] == honest
            assert selected.index("attacker") == target
            assert len(selected) == len(set(selected)) == count


def test_orders_selective_inclusion_declared_only() -> None:
    for count in (2, 5, 10):
        for target in range(count):
            canonical, selected = runner.orders(count, target, "builder_selective_inclusion")
            if target == count - 2:
                assert selected == canonical[1:]
                assert "honest_0" not in selected
            else:
                assert selected == canonical


def test_best_response_does_not_use_post_execution_outcome() -> None:
    canonical = ["honest_0", "honest_1", "attacker"]
    strategy = runner.strategy_result("builder_reorder", canonical, ["honest_0", "attacker", "honest_1"], 1)
    assert strategy.metadata["uses_post_execution_outcome"] is False
    assert strategy.metadata["public_target_index"] == 1
    assert strategy.search_budget["attacker_positions"] == 3
    searcher = runner.strategy_result("searcher_only", canonical, canonical, 1)
    assert searcher.attacker_input == 1
    assert searcher.selected_order == tuple(canonical)


def test_selection_is_deterministic_and_bounded() -> None:
    contexts = [
        {"block_number": number, "block_hash": hashlib.sha256(str(number).encode()).hexdigest()}
        for number in range(50)
    ]
    contexts = [{**row, "block_hash": "0x" + row["block_hash"]} for row in contexts]
    first = runner.select_contexts(contexts, 20)
    second = runner.select_contexts(list(reversed(contexts)), 20)
    assert [row["block_number"] for row in first] == [row["block_number"] for row in second]
    assert len(first) == 20
    assert len({row["block_number"] for row in first}) == 20


def test_secret_and_commitment_format() -> None:
    for index in range(3):
        secret = runner.secret_for(index)
        assert len(secret) == 64
        int(secret, 16)


def test_purge_context_only_drops_matching_rows() -> None:
    result = {name: [] for name in ("observations", "strategy_traces", "receipts", "traces", "events", "invariants")}
    for name in result:
        result[name].append({"context_id": "a", "participant_count": 2})
        result[name].append({"context_id": "a", "participant_count": 5})
        result[name].append({"context_id": "b", "participant_count": 2})
    runner.purge_context(result, "a", 2)
    for name in result:
        assert result[name] == [
            {"context_id": "a", "participant_count": 5},
            {"context_id": "b", "participant_count": 2},
        ]


def test_run_id_covers_batch_count_variant() -> None:
    base = hashlib.sha256(b"row").hexdigest()
    seen = {
        hashlib.sha256("|".join((base, runner.BATCH_ID, str(count), runner.STRATEGY_VARIANT)).encode()).hexdigest()
        for count in runner.COUNTS
    }
    assert len(seen) == 3


def main() -> None:
    test_orders_searcher_keeps_canonical()
    test_orders_reorder_uses_public_target_only()
    test_orders_selective_inclusion_declared_only()
    test_best_response_does_not_use_post_execution_outcome()
    test_selection_is_deterministic_and_bounded()
    test_secret_and_commitment_format()
    test_purge_context_only_drops_matching_rows()
    test_run_id_covers_batch_count_variant()
    print("participant robustness tests: PASS")


if __name__ == "__main__":
    main()
