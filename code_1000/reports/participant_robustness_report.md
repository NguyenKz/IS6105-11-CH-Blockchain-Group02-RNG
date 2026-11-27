# Participant robustness replay report (EXPLORATORY)

This report compares controlled synthetic adapters with the `VERY_SIMPLE_RULES` baseline. It is not evidence that a historical attack occurred.

| Rule family | Capability | Paired contexts | Canonical win rate | Manipulated win rate | delta_p_win | Validity rate |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| DICE2WIN_COMMIT_BLOCKHASH | BUILDER_REORDER | 600 | 0.245 | 0.245 | +0.000 | 1.000 |
| DICE2WIN_COMMIT_BLOCKHASH | BUILDER_SELECTIVE_INCLUSION | 600 | 0.245 | 0.245 | +0.000 | 1.000 |
| DICE2WIN_COMMIT_BLOCKHASH | SEARCHER_ONLY | 600 | 0.245 | 0.245 | +0.000 | 1.000 |
| FOMO3D_PUBLIC_CONTEXT_HASH_MODULO | BUILDER_REORDER | 600 | 0.307 | 1.000 | +0.693 | 1.000 |
| FOMO3D_PUBLIC_CONTEXT_HASH_MODULO | BUILDER_SELECTIVE_INCLUSION | 600 | 0.307 | 0.562 | +0.255 | 1.000 |
| FOMO3D_PUBLIC_CONTEXT_HASH_MODULO | SEARCHER_ONLY | 600 | 0.307 | 0.307 | +0.000 | 1.000 |

## Evidence status

- Fomo3D mapping: `CONFIRMED` public-context mechanism.
- Dice2Win mapping: `RULE_UNCONFIRMED` for deployed-bytecode linkage; official source mechanism is recorded.
- PancakeSwap VRF: confirmed catalog reference, not implemented or replayed.

Failed contexts: 0.

Economic profit is not claimed because bid and opportunity cost remain modeled.
