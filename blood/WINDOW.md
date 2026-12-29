# Block execution in Blood

## Extended coverage

At [the tested revision](https://github.com/teddyjfpender/cairo-vm-c/commit/d16c48c), both modes agreed on all emitted receipts and faults.
They completed **921/1,000 snapshots**, including 821 of the 900
additional heights. The complete blocks accounted for 2,607 of 3,161
transactions. Including prefixes of incomplete blocks, 2,825 receipts
matched the archive. The [report](results/extended-arm64.json) records
the 79 incomplete heights and the input and worker digests.

| First reported failure or exclusion | Heights |
| --- | ---: |
| Missing input or class with a legacy class in the reference trace | 56 |
| Unsupported secp256k1 or secp256r1 syscall | 18 |
| Unsupported instruction extension | 2 |
| Mixed block containing DeployAccount | 2 |
| Unsupported SHA-256 syscall | 1 |

The missing-input category is an association with the trace. The fault
code alone does not identify which class or opening was missing.

The [extended verifier](stack/modern/extended.py) checks the pinned accounts
capture for heights 20,061,000–20,061,999. The first 100 overlap the
continuous window. Each snapshot uses the reference state at its own
parent. Earlier reference changes advance that state only after the input
for a height has been built. Even when a block fails, the next height
is still tested against the correct parent. The legacy bindings remain
in place. A lookup requiring unavailable code fails.

This is an untimed check of transaction execution. The capture lacks
complete alias openings. It cannot establish continuous root agreement.
It compares single-worker reference execution to the optimized worker
with four lanes, including the position and diagnostics of any fault.
It also compares every emitted receipt to the archive, including any
successful prefix before a failure. Only complete blocks count toward
coverage. A mixed block with an unsupported envelope is counted as
incomplete in full.

With `ORACLE` pointing to the pinned Lean oracle containing the additional
`fixtures/windows` archives, run `make -C blood verify-extended`. The
underlying Python verifier writes `build/extended.json` and exits 1 on
incomplete coverage. A disagreement aborts verification. Each reason in
the report describes the first failure encountered in that block.

## Operating envelope

Blood executes this profile independently. Unsupported operations
reject the batch. This pre-release lacks the coverage and external
review needed for general mainnet deployment. The input adapter accepts
SN_MAIN 0.14.4 with blob DA, nonempty Invoke V3 blocks, L1 nonce and fee
DA modes, empty paymaster and account-deployment data. Supported prices,
tips, nonces and transaction lengths are bounded by
[the adapter](stack/modern/chain.py) and [the reader](modern.blood).
The fee calculator includes outbound L1 messages and assumes no proof
facts. The final fee must fit a u64. The modern archive contains no
outbound messages, so message coverage here is limited to local checks
and C pricing vectors. Inbound L1Handler execution remains unsupported.

The registry supports 30 hint encodings and nine builtin kinds. Supported
syscalls are StorageRead, StorageWrite, EmitEvent, GetExecutionInfo,
GetBlockHash, GetClassHashAt, SendMessageToL1, Keccak, CallContract,
LibraryCall and Deploy. The Keccak syscall consumes complete 17-lane
blocks, checks each lane fits u64 and charges a step-metered frame once
plus its successful rounds.
Nested contract deployment differs from a DeployAccount transaction.
The [signed controls](https://github.com/teddyjfpender/cairo-vm-c/blob/547d6d9/blood/STACK.md) separately exercise DeployAccount,
transfers and rollback. The modern driver does not cover arbitrary
Declare, DeployAccount or L1Handler envelopes, arbitrary versions, all
Cairo 0 hints, extensions, every syscall or a full execution-info tree.
Limit and post-execution failures can abort a candidate where a complete
implementation would generate a specific revert receipt.

### Execution and isolation

`chain IMAGE fast N` admits one to eight concurrent transaction bodies.
The default width is one. A Blood task scope lends immutable class plans
and hint operands to the lanes. Each lane owns separate memory, caches
and a candidate journal. Value dependencies include writes and reads
from reverted children. The coordinator processes the receipts in
transaction order, checks balances at the serial boundaries and executes
the fee transfer on the current parent. A stale candidate is discarded.
Read-only validation may be retained after checking its complete read
set and class generation. Otherwise Blood repeats validation too.

Each attempt gets a separate draw range within the block seed. Every
block checks sender nonces against the carried parent. A failed call
unwinds nested frames before the lane can be reused. The batch API
publishes no bytes until the entire image has been consumed. The host
must discard any buffers on a runtime trap. See the
[host API](rust/README.md) for direct Rust and C integration.

### Running a batch

Authenticate the parent, class hashes, compiled code, history, prices
and header chain before supplying external JSON. The external adapter
checks shape and continuity. It relies on the caller for authentication.
Use only trusted input with process-level time and memory limits. The
reader loads the full text image. Its internal item limits do not bound
total input memory.

```sh
make -C blood
python3 -B blood/stack/modern/chain.py --json input.json build/input.words
build/blood-vm chain build/input.words fast > build/candidate.tmp &&
    mv build/candidate.tmp build/candidate.jsonl
```

The [schema](stack/modern/chain.py) takes one parent, ten history hashes,
explicit zero and nonzero openings, a class map and ordered blocks.
Use `--export` with the pinned fixtures to see the exact input shape.
The image carries no later bindings or state snapshots. Each line of
output is a JSON array of receipts in transaction order. The final
receipt carries the block's alias edits. The worker stages at most
128 MiB of encoded transaction rows before writing stdout. An execution
fault discards the batch. Check the process exit status even after a
successful read because an output device can fail midway.

Limits include 512 classes, 1,024 blocks, 1,024 transactions per block,
32,768 live storage slots, 8,192 initial class and nonce entries each,
4,096 words per signature or calldata, 300 call levels, 16,384 calls and
10 million raw VM steps per transaction. Internal VM segment and event
limits also apply. Up to 3,072 initial slots use the small index, which
can also hold one delayed hash per block for all 1,024 blocks. Larger
parents use the 32,768-slot index. This cap includes any delayed hashes
added during execution. Supply their authenticated zero openings up front
or leave room for them. `window-sync` is a diagnostic interface that can emit
partial results before a fault. Use `chain` for batch delivery.

Before treating this as a production sequencer, expand the profile and
failure semantics, test broader independently sampled blocks, audit the
implementation and compiler, and integrate admission, bouncer limits,
persistent state, parallel scheduling and proving handoff. No live
deployment or consensus integration is included.
