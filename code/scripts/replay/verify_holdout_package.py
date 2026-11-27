#!/usr/bin/env python3
"""Verify holdout raw logs and the selected/reserve normalized package."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
HOLDOUT = ROOT / "data" / "holdout_1000"


def verify_files(entries: list[dict[str, object]], base: Path) -> None:
    for item in entries:
        path = base / str(item["path"])
        data = path.read_bytes()
        assert len(data) == item["bytes"], f"size mismatch: {item['path']}"
        assert hashlib.sha256(data).hexdigest() == item["sha256"], (
            f"sha256 mismatch: {item['path']}"
        )


def main() -> None:
    source = json.loads((HOLDOUT / "source_manifest.json").read_text())
    raw_entries = [
        item for item in source["files"] if str(item["path"]).startswith("raw/")
    ]
    assert len(raw_entries) == 2520, f"expected 2520 raw files, found {len(raw_entries)}"
    verify_files(raw_entries, HOLDOUT)

    package = json.loads((HOLDOUT / "package_manifest.json").read_text())
    verify_files(package["files"], HOLDOUT)

    selected = [
        json.loads(line)
        for line in (HOLDOUT / "normalized/block_contexts.jsonl")
        .read_text()
        .splitlines()
    ]
    reserve = [
        json.loads(line)
        for line in (HOLDOUT / "reserve/block_contexts.jsonl")
        .read_text()
        .splitlines()
    ]
    assert len(selected) == 1000 and len(reserve) == 200
    assert all(
        row["receipt_count"] == row["transaction_count"] and not row["receipt_failures"]
        for row in selected + reserve
    )
    assert len({row["block_hash"] for row in selected}) == 1000
    assert len({row["block_hash"] for row in reserve}) == 200
    print("holdout raw files: 2520; selected: 1000; reserve: 200; integrity: PASS")
    print(
        "Note: source_manifest.json's original full normalized JSONL digest "
        "cannot be checked against the selected split file."
    )


if __name__ == "__main__":
    main()
