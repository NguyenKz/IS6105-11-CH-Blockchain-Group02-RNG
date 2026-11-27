# Data dictionary — replay observation schema

Rows in `data/derived/*/observations.jsonl` follow
`research/schema/bsc_rng_mev_replay.schema.json`. One row per
(context, scenario, cost model, participant count).

## Identity

| field | meaning |
| --- | --- |
| `run_id` | SHA-256 unique run key (schema version, context, scenario, seed, cost model, code fingerprint) |
| `context_id` | `bsc-mainnet:<block_hash>` pinned context |
| `source_block_number` / `pre_state_block` | observed block / fork block (`context_block - 1`) |
| `scenario_id` | `SC-001`..`SC-006` |
| `capability` | `SEARCHER_ONLY`, `BUILDER_REORDER`, `BUILDER_SELECTIVE_INCLUSION` |
| `rng_pattern` | `WEAK_PUBLIC_CONTEXT` or `COMMIT_BEFORE_ENTROPY` |
| `rule_family_id` | `FOMO3D_PUBLIC_CONTEXT_HASH_MODULO` or `DICE2WIN_COMMIT_BLOCKHASH` |
| `rule_provenance_status` | `CONFIRMED` / `RULE_UNCONFIRMED` |
| `participant_count` | 2 (confirmatory) or 2/5/10 (robustness) |
| `seed` | replay seed |
| `cost_model_id` | `FEE_ONLY` / `OPPORTUNITY_LOW` / `OPPORTUNITY_BASE` / `OPPORTUNITY_HIGH` |
| `strategy_variant` | `LEGACY_FIRST_ALTERNATIVE` or `DECLARED_BEST_RESPONSE` |

## Execution

| field | meaning |
| --- | --- |
| `replay_success` | false only for infrastructure/execution failures, with `failure_reason` retained |
| `canonical_order` / `canonical_outcome` | canonical ordering and decoded winner |
| `manipulated_outcome` | counterfactual ordering and decoded winner |
| `canonical_win` / `manipulated_win` | attacker win flags (null when undecided) |
| `excluded_transactions` | declared omissions for selective inclusion |
| `received_set` | transactions delivered to the rule |
| `validity_checks` | canonical/manipulated validity, snapshot restoration, liveness flags |
| `safe_reference_checks` | commit-before-entropy invariants |

## Economics

| field | meaning |
| --- | --- |
| `prize_wei` | declared prize (fixture constant) |
| `attacker_tx_cost_wei` | `REPLAYED` gas x effective price |
| `explicit_bid_or_bribe_wei` | `MODELED` under cost model |
| `opportunity_cost_wei` | `MODELED` under cost model |
| `net_profit_wei` | `DERIVED` |
| `evidence_label_*` | `OBSERVED` / `REPLAYED` / `MODELED` / `DERIVED` per field |

## Sibling files

| file | content |
| --- | --- |
| `receipts.jsonl` | per-branch transaction receipts |
| `traces.jsonl` | call traces per branch |
| `events.jsonl` | decoded contract events |
| `invariants.jsonl` | per-execution invariant verdicts |
| `strategy_traces.jsonl` | declared strategy actions |
