# Verify proposal replay against continuous Blood execution

[check_execution.py](check_execution.py) checks 100 consecutive SN_MAIN blocks, 20,061,000 through 20,061,099. It runs both native Blood VM modes and both proposal peers. It reports counts only. The SDK has no dependency on this Python client, the Rust executable or the external archive.

## Run

Use Python 3.11+ and the [proposal build instructions](README.md#reproduce). Set `peer` to the compiled Rust reference. Set `ORACLE` to the `tools/oracle` directory of the cairo-vm-lean checkout. From the repository root, run

```sh
make
python3 -B sdk/bench/proposal/check_execution.py "$ORACLE" --peer "$peer"
```

The VM defaults to `build/blood-vm` and the Blood client to `build/proposalbench`. Use `--vm` or `--blood` to select a different build. The checker creates a temporary image under `build/execution-check`, verifies that the binaries stayed unchanged and exits nonzero on a mismatch.

## Scope

The [continuous chain adapter](../../../blood/stack/modern/chain.py) builds a receipt-free image from the digest-pinned `modern.json.gz` and `execution.json.gz`. Every captured block, receipt, transaction ID list, trace and update must also match the first 100 records in the [1,000-block proposal archive](reference/README.md#ordered-replay-from-sn_main). Both native `chain` runs start at the same parent with 75 classes, initial state openings and block-hash history. The VM carries its own execution state across heights. No archived post-state or receipt enters execution.

For each height the checker requires agreement between `fast` and `ref`, including VM work counters. It then uses the [receipt verifier](../../../blood/stack/modern/window_check.py) to check IDs, execution status, failure text, fees, gas, ordered events and messages, successful call results, nonces, writes and deployments against the capture. It folds the VM's effects and final alias writes into a net change set and checks the full state diff. The archived root links are checked for continuity. The checker does not recompute Patricia roots.

Each peer receives the same canonical v1 payload in captured transaction order. Its `wire replay-ids` output must match the VM's transaction IDs byte for byte. Its `verify replay` output must match the independently calculated payload identifier and all length-prefixed batches. The peers use scripted inclusion for every captured transaction. Actual execution runs separately in the native VM. Included reverts still pay fees and advance nonces, and their transactions must remain in the payload.

The pinned cohort contains 374 Invoke V3 transactions, with 279 successes and 95 included reverts. It covers 1,525 events, four deployments during calls and 2,104 net changes. All 100 blocks are nonempty. This cohort has no outgoing L1 messages or DeployAccount transactions. The continuous image format requires nonempty Invoke V3 blocks. [Archive replay](replay.py) separately checks DeployAccount payloads without VM execution.
