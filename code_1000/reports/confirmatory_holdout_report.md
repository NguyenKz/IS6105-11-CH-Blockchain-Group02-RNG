# Public-informed synthetic replay report

This report compares controlled synthetic adapters with the `VERY_SIMPLE_RULES` baseline. It is not evidence that a historical attack occurred.

| Rule family | Capability | Paired contexts | Canonical win rate | Manipulated win rate | delta_p_win | Validity rate |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| DICE2WIN_COMMIT_BLOCKHASH | BUILDER_REORDER | 1000 | 0.499 | 0.499 | +0.000 | 1.000 |
| DICE2WIN_COMMIT_BLOCKHASH | BUILDER_SELECTIVE_INCLUSION | 1000 | 0.499 | 0.499 | +0.000 | 1.000 |
| DICE2WIN_COMMIT_BLOCKHASH | SEARCHER_ONLY | 1000 | 0.499 | 0.499 | +0.000 | 1.000 |
| FOMO3D_PUBLIC_CONTEXT_HASH_MODULO | BUILDER_REORDER | 1000 | 0.501 | 0.499 | -0.002 | 1.000 |
| FOMO3D_PUBLIC_CONTEXT_HASH_MODULO | BUILDER_SELECTIVE_INCLUSION | 1000 | 0.501 | 0.499 | -0.002 | 1.000 |
| FOMO3D_PUBLIC_CONTEXT_HASH_MODULO | SEARCHER_ONLY | 1000 | 0.501 | 0.501 | +0.000 | 1.000 |

## Evidence status

- Fomo3D mapping: `CONFIRMED` public-context mechanism.
- Dice2Win mapping: `RULE_UNCONFIRMED` for deployed-bytecode linkage; official source mechanism is recorded.
- PancakeSwap VRF: confirmed catalog reference, not implemented or replayed.

Failed contexts: 0.

Economic profit is not claimed because bid and opportunity cost remain modeled.

## Infrastructure retry audit

The first pass recorded six `RuntimeError:Anvil did not become ready` failures at blocks 127287375, 127299150, 127980212, 128145566, 128260891, 128430876 under eight parallel fork workers. Those six contexts were retried sequentially with identical pinned inputs into `data/derived/confirmatory_holdout_retry/` and merged by logical key. All six passed; the merged batch holds 1,000/1,000 successful contexts. The original failure rows are preserved as hashes in `data/manifests/confirmatory_holdout_merge.json`.
