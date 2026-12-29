# Block proposal measurements

This directory compares [Blood's builder](../../consensus/builder) with [Perseverance at baafacf8](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4). The two executables run separately. The [Rust adapter](reference) builds the actual mempool, candidate selection, serialization, identity and packing code. The [Blood client](blood) uses the public SDK. Both run on prevalidated offers with **scripted execution outcomes**.

The [continuous execution check](EXECUTION.md) separately compares both peers with the native Blood VM on 100 consecutive mainnet heights. It covers 374 transactions, including 95 reverts.

## What one operation does

| Mode | Inside the timed interval |
| --- | --- |
| `propose` | Open a candidate, reserve ready transactions in round-robin priority order, obtain each offer, run the fill decision, include all, encode the payload, validate and identify the frame, pack v2 batches, release the owner |
| `publish` | Same reservation, selection and inclusion as `propose`. Publish each committed entry at the 64 KiB threshold. Retain the final payload and separate owned batches. Excludes the payload ID |
| `publish-shared` | Same outputs. Blood retains one backing frame with a four-byte end offset per batch for vectored writes. Rust repeats its production publication path |
| `replay` | Use recorded order and precomputed mainnet IDs, apply the fill decision, encode all transactions, validate the ID and pack batches. No reordering or reservations |
| `reserve` | Open, borrow, observe every selected transaction and release. The reference returns shared transaction pointers. Blood reads the prevalidated rows by slot |
| `reserve-copy` | Additionally materialize a vector of owned transactions on both sides |
| `fill` | Run the per-offer size, deadline, hash and duplicate checks with included outcomes and encode the final frame |
| `fill-mixed` | Use smaller entries, nonce and transaction rejections and the block capacity stop. Check the byte limit before consulting the outcome |
| `shape` | Get the encoded sizes of prevalidated transactions using `entry_size` and Rust's `entry_len` |
| `size` | Blood's stricter `entry_len` validates field limbs, including every calldata word. The same Rust call uses its typed field invariant |
| `encode`, `decode` | Encode a typed payload into an owned frame, or decode a frame into owned transactions |
| `id` | Validate a frame and return its 48-byte payload ID. The Rust call also materializes a decoded payload. Blood scans the received bytes |
| `split`, `assemble` | Check and greedily pack borrowed ranges, or assemble the ordered parts into an owned frame |
| `build` | Encode, hash already-validated output and split |
| `bind` | Encode, validate the locally encoded bytes as in the producer, hash and split |

Each direction verifies the same externally observable result. The [reference contract](reference/README.md) lists source files, counters, limits, prepared transaction types, thresholds and the exact rejection schedule. Both sides retain the prepared input until timing ends. Both integrated proposers populate their pools directly without a second input vector. The reference owns Blockifier forms and clones included executable transactions. Blood holds borrowed rows, numeric positions and hashes. Rust's `Arc` clones can share underlying arrays. These differences affect **whole-process** memory and reflect the two interfaces. The process peaks include setup, the retained fixtures, scratch space and allocator behavior. They cannot be interpreted as incremental memory used only by the builder.

**Live publication.** The driver starts just after Init. For each inclusion the Rust peer consumes a real `BuildProgress` report, drives `Emission::on` and retains the upstream owned messages. The Blood path publishes directly after resolving the ticket. Both flush after at least 65,536 pending bytes and on completion. Neither injects a 20 ms timer tick. This keeps the batch boundaries independent of implementation speed. The Rust close builds and discards inert final metadata. Blood checks its acknowledged summary. The peer checks compare all batched bytes and retain the complete frame. This workload omits authentication, transport, execution and payload hashing. Use `propose` to measure construction with payload hashing.

The integrated case uses synthetic Invoke V3 transactions, ready IDs and signatures. The replay uses signed Invoke V3 and DeployAccount V3 data from the [pinned mainnet window](../../BENCHMARKS.md#mainnet-archive). It compares every recomputed ID to a receipt before timing. The three original block heights cover one transaction, the median nonempty count including a deployment and the busiest block. The aggregate concatenates 1,000 blocks to stress larger lists. Transactions that reverted on chain are still included. **Neither path executes the VM.** The measurements omit authorization, proof and signature verification, state roots, persistence, networking, consensus votes and finality.

## Reproduce

For a [single Make command](../#run-a-proposal-comparison), set absolute paths and run `make -C sdk proposal-compare PERSEVERANCE="$ref" ORACLE="$ORACLE"`. It writes to `build/sdk/results/`. To run the steps separately, follow the procedure below.

Use the [pinned peer setup](reference/README.md#reproduce), Python 3.11 or later, Blood 0.0.25 and the [cairo-vm-lean archive](../../BENCHMARKS.md#mainnet-archive). Set `ref` to the clean Perseverance checkout and `ORACLE` to the oracle directory. Run the following from the repository root.

```sh
make -C sdk proposal-check
peer=$(python3 sdk/bench/proposal/reference/build.py "$ref")
for binary in build/proposalbench "$peer"
do
    python3 -B sdk/bench/proposal/reference/check.py "$binary" --checkout "$ref" --random-fill 56
done
python3 -B sdk/bench/proposal/check_payload.py "$peer"
python3 -B sdk/bench/proposal/check_stream.py "$peer"
python3 -B sdk/bench/proposal/replay.py "$ORACLE" "$peer" build/proposalbench
python3 -B sdk/bench/proposal/run.py --peer "$peer" --archive "$ORACLE" \
    --out build/proposals.json --pairs 10 --first-pairs 40 --target-ms 100
python3 -B sdk/bench/proposal/preparation.py "$ORACLE" --out build/preparation.json
```

The checker constructs expected transaction bytes, ordering, batch boundaries and payload identities independently in Python. For the timing runner, omit `--archive` to skip recorded blocks. Filter with `--modes propose,fill,bind`. For fair comparisons, freeze both executables, run sequentially on one host and keep unrelated work off the machine. Compiler settings are in the [SDK Makefile](../../Makefile) and the [peer build script](reference/build.py).

The [runner](run.py) rejects identical binaries, checks the reported program roles and pinned reference revision, and compares complete outputs before timing each case. It checks the exit status and the expected work counter for every sample. It alternates which process runs first and varies the initial order across shapes. It discards calibration and a warmup per implementation. No measured samples are removed. Every fresh process has its own monotonic timer and `wait4` memory reading. Input setup, loading, transaction ID preparation, output verification and process launch are outside those timers. Each process's outer wall time is recorded separately.

- **Repeated calls** use equal loop counts on both sides. Calibration targets 100 ms on the faster side with a cap targeting 300 ms on the slower side. For extreme differences, one side can be much shorter. Results are medians and median absolute deviations across per-process averages.
- **First call** measures a single proposal in a fresh process with a populated pool. The 95th percentile uses the nearest rank across those individual calls. A fresh process incurs first-use costs even after warming other processes.
- **Sustained reuse** is an independent paced check. Run `build/proposalbench sustain 5400 25` to exercise two simultaneously live owners, incremental publication, retries and receiving for 90 minutes. Each set of four rounds includes 1, 2,048, 4,095 and 4,096 transactions in turn, then pauses for 25 ms. The third round stops at the last offer. Its CSV records cumulative work, elapsed and active time, and RSS. The writer verifies exact reassembly, transaction counts, identities and release of both owners on every round.

## Preparing transaction IDs in parallel

[preparation.py](preparation.py) measures the optional [worker package](../../consensus/prepare) separately from the two-peer comparison. It computes the real transaction IDs of each replay input at worker limits of 1, 2, 4, 8 and 16. It warms each process once and checks the final vector against every receipt ID. Each limit appears twice in each ordering position over ten runs. The four inputs use 2,000, 80, 60 and 2 iterations respectively, fixed across worker limits. Only hashing into preallocated slots is timed. Decoding, signature checks, execution, process startup and output comparison are outside this measurement. Use it to choose a worker limit for a particular load.

## Check the published comparison

The [validator](verify_results.py) checks the full case order, executable identities, verification digests, number of pairs, alternation, work, timers, memory, medians, dispersion and first-call percentiles. It also checks the ordered ID measurements against the replay inputs and requires byte-for-byte agreement between the two platforms. The [report generator](report.py) builds the tables and chart. Pass `--root DIR` to use local measurements with the same filenames.
