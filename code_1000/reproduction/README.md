# Reproduction package — Step 11B + Step 12 artifacts

This package lets a reviewer reproduce the Step 11B confirmatory holdout,
participant-robustness batch, PancakeSwap real-rule gate and all derived
tables/figures/reports. Mainnet access is read-only; all replays run on
local Anvil forks.

## 1. Prerequisites

- Docker Desktop (recommended) — the `topic1` image contains Python,
  Forge, Anvil and Cast. See `../execution_guide.md`.
- A Pinax BSC RPC key. Copy `../.env.example` to `../.env` and fill in
  `PINAX_API_KEY`. Never commit `.env`; no artifact may contain the key or
  the authenticated RPC URL.
- Toolchain versions are pinned in `versions.txt`; Python dependencies in
  `../analysis/requirements.txt`.

## 2. One-context replay smoke test

From `final_project/main_direction/`:

```bash
docker compose build   # once
docker compose run --rm topic1 python scripts/replay/test_public_informed.py
docker compose run --rm topic1 python scripts/replay/run_participant_robustness.py \
  --limit 1 --workers 1 \
  --output data/derived/_smoke_check \
  --manifest data/manifests/_smoke_check.json \
  --report reports/_smoke_check.md
```

Expected: 72 observation rows (1 context x 3 participant counts x 6
scenarios x 4 cost models), `replay_success = true`, schema validation
passes:

```bash
docker compose run --rm topic1 python scripts/replay/validate_result.py \
  --input data/derived/_smoke_check/observations.jsonl \
  --schema research/schema/bsc_rng_mev_replay.schema.json
```

## 3. Full Step 11B sequence

```bash
# A. Confirmatory holdout sampling (deterministic, seed 6105)
docker compose run --rm topic1 python scripts/crawl/sample_holdout.py

# B. Confirmatory replay (1,000 contexts; ~8 min on this machine)
docker compose run --rm topic1 python scripts/replay/run_public_informed.py \
  --contexts data/holdout_1000/normalized/block_contexts.jsonl \
  --limit 1000 --workers 8 \
  --output data/derived/confirmatory_holdout \
  --manifest data/manifests/confirmatory_holdout_manifest.json \
  --report reports/confirmatory_holdout_report.md \
  --batch-id CONFIRMATORY_HOLDOUT --analysis-label CONFIRMATORY

# C. Infrastructure-failure retry + merge (only if contexts failed)
docker compose run --rm topic1 python scripts/replay/merge_confirmatory_retry.py

# D. Participant robustness (200 contexts x {2,5,10})
docker compose run --rm topic1 python scripts/replay/run_participant_robustness.py \
  --limit 200 --workers 8 \
  --output data/derived/participant_robustness \
  --manifest data/manifests/participant_robustness_manifest.json \
  --report reports/participant_robustness_report.md

# E. PancakeSwap canonical draw replay (read-only mainnet evidence)
docker compose run --rm topic1 python scripts/replay/pancakeswap_draw_replay.py

# F. Analysis: tables, figures, report, manifest
docker compose run --rm topic1 python analysis/step_11b_analysis.py
docker compose run --rm topic1 jupyter nbconvert --to notebook --execute \
  --inplace analysis/step_11b_confirmatory_robustness.ipynb
```

## 4. Validation suite

```bash
docker compose run --rm topic1 python scripts/replay/test_public_informed.py
docker compose run --rm topic1 python scripts/replay/test_participant_robustness.py
docker compose run --rm topic1 python scripts/crawl/test_sample_holdout.py
docker compose run --rm topic1 python analysis/test_step_11b_analysis.py
docker compose run --rm topic1 python scripts/replay/validate_result.py \
  --self-test --schema research/schema/bsc_rng_mev_replay.schema.json
docker compose run --rm topic1 python scripts/replay/validate_result.py \
  --input data/derived/confirmatory_holdout/observations.jsonl \
  --schema research/schema/bsc_rng_mev_replay.schema.json
docker compose run --rm topic1 python scripts/replay/validate_result.py \
  --input data/derived/participant_robustness/observations.jsonl \
  --schema research/schema/bsc_rng_mev_replay.schema.json
docker compose run --rm topic1 forge test --root replay
```

## 5. Data availability

Raw block/receipt JSON under `data/holdout_1000/raw/` is large and is not
redistributed. Regenerate with `scripts/crawl/sample_holdout.py` (same
seed, same finalized marker) or verify against
`artifact_inventory.sha256`. Manifests, normalized contexts and all
derived batches are in-repo.

## 6. Key artifacts

- Schema: `research/schema/bsc_rng_mev_replay.schema.json`
- Data dictionary: `reproduction/data_dictionary.md`
- Claims: `research/claims_register.csv`
- Reports: `reports/step_11b_results.md`, `reports/final_report.md`,
  `reports/pancakeswap_real_rule_feasibility.md`
- Analysis: `analysis/step_11b_analysis.py`,
  `analysis/step_11b_confirmatory_robustness.ipynb`,
  `analysis/step_11b_analysis_manifest.json`
- Artifact hashes: `reproduction/artifact_inventory.sha256`

## 7. Boundaries

Synthetic adapters are controlled fixtures, not deployed applications.
Replay results are not evidence of historical attacks. No prevalence,
all-BSC exploitability, or real profitability is inferred. Selective
inclusion keeps `liveness_status = NOT_CHECKED`. Participant counts 2/5/10
are controlled workloads.
