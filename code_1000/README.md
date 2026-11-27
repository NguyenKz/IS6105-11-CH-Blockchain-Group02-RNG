# Step 11B artifacts (1,000-context holdout)

This directory is an additive archive copied from the main research
repository's `enhance/crawl` branch. It is kept separate from `code/`, which
contains the previously verified 100-context results.

## Reported result

The branch report states that the primary Fomo3D-inspired
`BUILDER_REORDER` comparison used 1,000 valid paired contexts:

- canonical win rate: `0.5010`;
- manipulated win rate: `0.4990`;
- `delta_p_win`: `-0.0020` (-0.2 percentage points);
- paired 95% interval: `[-0.0620, 0.0600]`;
- two-sided paired randomization p-value: `0.9746`.

The report's interpretation is that this legacy strategy did not show a
stable positive attacker advantage in this sample. This is a branch-reported
result; this package does not independently recompute it.

The branch also reports participant-robustness analysis for 200 contexts at
participant counts 2, 5, and 10. Those results are exploratory and are
reported separately from the 1,000-context confirmatory batch.

## Evidence limitation

The source branch commit is `359dd374c70e06f93b2916a1ea71a86c56569bcd`.
It includes replay code, analysis code/notebook, analysis manifests, result
tables and reports. It does **not** include the raw
`data/derived/confirmatory_holdout/` or
`data/derived/participant_robustness/` observation outputs or corresponding
run manifests. Consequently, report presence and analysis-manifest row counts
do not prove the raw experiment can be replayed or independently audited from
this package.

The branch analysis manifest declares 24,000 confirmatory observation rows
and 14,400 robustness observation rows and contains hashes for input files
that are not present in the branch tree. The report mentions six initial
infrastructure failures and a sequential retry; the underlying retry and
merged raw observations are also not included here.

Request from the author before treating these as verified results:

1. `data/derived/confirmatory_holdout/` outputs: observations, strategy traces,
   receipts, traces, events, invariants and failures;
2. first-pass and retry logs plus the merged manifest, including all six
   infrastructure failure rows;
3. `data/derived/participant_robustness/` outputs and its manifest;
4. exact code commit/fingerprint, input hashes, execution command and
   environment used for the reported runs.

## Provenance

`source_manifest.json` records the source repository, branch, commit, and
SHA-256 for every file copied into this directory. `reproduction/README.md`
contains the branch's original run instructions; those commands are preserved
as source documentation and are not evidence that this report repo contains
their outputs or that they have been executed here.
