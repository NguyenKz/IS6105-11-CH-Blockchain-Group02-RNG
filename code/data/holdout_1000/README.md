# Confirmatory holdout context package

## Status and interpretation

This directory contains source context and raw BSC block/receipt evidence for
the preregistered confirmatory sample. It does **not** contain replay
observations. The context and raw RPC evidence are labeled `OBSERVED`; they
must not be described as replayed experimental outcomes.

The supplied source package had 1,200 normalized contexts:

- ranks 1–1,000: selected confirmatory contexts, packaged in
  `normalized/block_contexts.jsonl`;
- ranks 1,001–1,200: 200 reserve contexts, packaged separately in
  `reserve/block_contexts.jsonl`.

The original source manifest is retained as `source_manifest.json`. The sample
is independent of the 100-context pilot by block hash (zero overlap). The
source manifest records chain ID 56, seed `6105`, a 2,000,000-block sampling
frame, zero exclusions, and 1,000 selected block numbers.

Integrity checks confirmed the source manifest's 2,521 listed files match
their byte sizes and SHA-256 digests. The 1,200 context records have unique
block numbers and sampling ranks; each record has matching transaction and
receipt counts and no receipt failures. The selected sample has 1,000
contexts and 79,355 transactions/receipts. The reserve has 200 contexts and
16,439 transactions/receipts.

## Raw evidence layout

- `raw/blocks/` and `raw/receipts/`: 1,260 block files and 1,260 receipt files
  tracked with Git LFS. This covers the 1,000 selected contexts, 200 reserve
  contexts, and 60 additional crawl-companion files listed in
  `source_manifest.json`.
- `raw.zip`: portable archive of the same `raw/` tree for offline handoff.
  Contents match the extracted LFS files and pass
  `verify_holdout_package.py`.

## Replay status

The existing midterm report's 100-context results remain unchanged. The
current public-informed runner reads the fixed `pilot_100` input and rejects
limits over 100. No 1,000-context replay was performed for this package, and
no holdout outcome or derived metric is claimed. The report should continue
to identify the confirmatory replay as not run until a compatible replay
execution is performed and validated.

## Files

- `source_manifest.json`: unchanged manifest received with the full source
  dataset, including selected and reserve block numbers and source file hashes.
- `normalized/block_contexts.jsonl`: selected ranks 1–1,000.
- `reserve/block_contexts.jsonl`: ranks 1,001–1,200, kept out of the selected
  confirmatory sample.
- `package_manifest.json`: file sizes, SHA-256 digests, counts, and source
  provenance for this split package.
- `raw/`: extracted OBSERVED block and receipt JSON evidence (Git LFS).
- `raw.zip`: compressed copy of `raw/` for portable transfer.

## Verify package integrity

From the repository root, run:

```bash
python3 code/scripts/replay/verify_holdout_package.py
```

If you only received `raw.zip`, extract it into this directory first:

```bash
unzip -o code/data/holdout_1000/raw.zip -d code/data/holdout_1000
```

The verifier checks raw-file sizes and SHA-256 against `source_manifest.json`,
then checks the selected/reserve split against `package_manifest.json`. The
selected JSONL is compactly reserialized, so its bytes differ from the original
1,200-row source JSONL; the verifier intentionally does not compare that split
file to the original source digest.
