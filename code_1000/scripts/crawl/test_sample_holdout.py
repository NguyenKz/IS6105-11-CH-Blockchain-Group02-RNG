#!/usr/bin/env python3
"""Pure deterministic checks for Step 11B sampling."""

from sample_holdout import rank_blocks


def main() -> None:
    first = rank_blocks(100, 300)
    second = rank_blocks(100, 300)
    assert first == second
    assert len(first) == 201
    assert len(set(first)) == 201
    assert set(first) == set(range(100, 301))
    assert first != list(range(100, 301))
    print("holdout sampling tests: PASS")


if __name__ == "__main__":
    main()
