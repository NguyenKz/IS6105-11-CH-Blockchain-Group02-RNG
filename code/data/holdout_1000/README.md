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
- `normalized/block_contexts.jsonl`: selected ranks 1–1,000, canonical compact
  JSONL serialization of the selected source records. Its digest is recorded
  in `package_manifest.json`; it is not byte-identical to the original
  1,200-row source JSONL.
- `reserve/block_contexts.jsonl`: ranks 1,001–1,200, kept out of the selected
  confirmatory sample.
- `package_manifest.json`: file sizes, SHA-256 digests, counts, and source
  provenance for this split package.

The raw source logs are included under `raw/blocks/` and `raw/receipts/`.
Their file sizes and SHA-256 digests are listed in `source_manifest.json`.
The source manifest paths are relative to the received source package root; in
this repository, that root is this directory.

## Verify package integrity

From the repository root, run:

```bash
python3 - <<'PY'
import hashlib
import json
from pathlib import Path

root = Path("code/data/holdout_1000")
source = json.loads((root / "source_manifest.json").read_text())
for item in source["files"]:
    path = root / item["path"]
    data = path.read_bytes()
    assert len(data) == item["bytes"], f"size mismatch: {item['path']}"
    assert hashlib.sha256(data).hexdigest() == item["sha256"], f"sha256 mismatch: {item['path']}"

package = json.loads((root / "package_manifest.json").read_text())
for item in package["files"]:
    path = root / item["path"]
    data = path.read_bytes()
    assert len(data) == item["bytes"], f"package size mismatch: {item['path']}"
    assert hashlib.sha256(data).hexdigest() == item["sha256"], f"package sha256 mismatch: {item['path']}"

selected = [json.loads(line) for line in (root / "normalized/block_contexts.jsonl").read_text().splitlines()]
reserve = [json.loads(line) for line in (root / "reserve/block_contexts.jsonl").read_text().splitlines()]
assert len(selected) == 1000 and len(reserve) == 200
assert all(row["receipt_count"] == row["transaction_count"] and not row["receipt_failures"] for row in selected + reserve)
print(f"source files: {len(source['files'])}; selected: {len(selected)}; reserve: {len(reserve)}; integrity: PASS")
PY
```

The source manifest verifies the unchanged raw block/receipt files and the
original 1,200-row normalized file. The package manifest verifies the selected
and reserve split. The selected JSONL is compactly reserialized, so its bytes
are expected to differ from the original source JSONL; do not compare that
split file directly to the source JSONL digest.
