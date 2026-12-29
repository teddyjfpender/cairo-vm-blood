# Measuring starknet.blood

[All timings and memory measurements](results/README.md) · [Admission and relay API](guides/admission.md) · [Perseverance reference programs](bench/perseverance/README.md)

These comparisons isolate parts of a node’s transaction path. The reference is [Perseverance at baafacf8](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4). Rust and Blood run in separate processes. Each SDK benchmark calls the same public Blood APIs as an application. The SDK has no dependency on any comparison program.

[![Relative admission throughput for all account counts and depths, in both input orders](results/admission.svg)](results/README.md)

## Proposing a block

The [proposal comparisons](bench/proposal) use the same pinned node. They measure candidate reservation, per-offer decisions, publication through the live progress channel, payload encoding, identification, and stream packing and assembly. The [one-command comparison](bench#run-a-proposal-comparison) verifies output equality before timing. Additional untimed runs used `--random-fill 2048` on each peer for 2,063 shapes in each fill mode. The mixed-payload checker with `--cases 1000 --seed 20261229` verified 1,000 original frames and 3,000 required refusals. Of 1,000 additional one-byte changes, the peers agreed on 873 acceptances and 127 refusals. A separate [continuous execution check](bench/proposal/EXECUTION.md) applies the native Blood VM to 100 consecutive blocks and checks the proposal order, receipts and net state changes.

The [70-minute checkpoint](results/proposal-checkpoint.csv) at `d3918220` covers 337,000 rounds, 862,720,000 synthetic transaction inclusions, 6,655,750 batches and 1,769,250 retried deliveries. The whole process peaked at 12.06 MiB. This was a paced test of reuse and reassembly. It ended before the planned 90 minutes. The two-pair timing pilots ran under concurrent load. The full isolated comparison remains outstanding. Linux `wait4` reported identical peaks for several small cases, so verify the effect of the parent process before drawing memory comparisons from Linux runs.

## What each time covers

| Measurement | Work inside the timer | How to interpret it |
| --- | --- | --- |
| Admission | Create a pool, insert all N prevalidated Invoke V3 transactions, drain by priority, advance each sender’s nonce, drop the pool | Nanoseconds per transaction, including drain. No signature, fee, account or execution checks |
| Gaps | Same cycle in reverse insertion order, with one rejected duplicate per transaction | Nanoseconds per original transaction, including the duplicate |
| Encode and decode | Produce an owned database key and value, or read an owned typed row from those bytes | Nanoseconds per row. No file operations |
| Packed relay | Decode a v1 Push to owned items and rebuild the complete envelope | Nanoseconds per item. Blood stores all payloads together. Rust retains individually owned payloads |
| Individual relay | Same operation using individually owned payload vectors in both languages | Includes allocation and reclamation. The Rust operation is repeated in a separate set of pairs |
| Duplicate tracking | Probe two caches for each event, apply the recorded verdict, refresh recency and evict as needed | Nanoseconds per event. Both transaction IDs and payload digests are precomputed |
| Disk | Serialize one row per write, including requested synchronization during writes | Nanoseconds per row. Blood appends a checksummed journal frame. Perseverance writes a RocksDB memtable and WAL through mc-db |

**Admission.** Both processes keep their typed inputs alive. The SDK indexes metadata with a caller-owned payload ID. The reference uses `Arc<ValidatedTransaction>` and maintains additional indexes for the node’s policy choices. Both reject new work when full. There is no contention, TTL, replacement, eviction pressure, validation or networking in these timings. A [separate trace](bench/perseverance/TRACE.md) checks decisions including replacement and expiration. These benchmarks do not predict sustained node TPS.

**Storage.** Each disk sample starts in an empty temporary directory. The timer excludes opening, shutdown, verification and cleanup. Both processes close, reopen and check every row. An interval of zero leaves the writes buffered. Positive intervals add synchronization after each group and the last partial group. The driver does not combine rows into a single write on either side. Production applications can use `DurablePool.stage` and one `commit` for a group. The [storage notes](bench/perseverance/disk/README.md) explain the differences in indexing and maintenance costs.

**Durability.** The macOS journal requests `F_FULLFSYNC` for positive intervals. The Rust WAL uses `fsync`. The report shows the times separately and omits ratios for those cells. On Linux both request `fdatasync` for each interval. [A separate trace](bench/perseverance/linux/README.md#check-linux-barrier-calls-separately) counts calls and the additional directory sync by RocksDB. Hardware queues, virtualization and filesystem behavior affect latency. A successful reopen or simulation does not establish physical power-loss guarantees.

## Measurement protocol

- [The paired runner](bench/compare.py) compares the complete outputs byte for byte before timing a case. It checks drain order, encoded keys and values, decoded rows re-encoded for comparison, relay envelopes, event decisions and cache lengths. The raw JSON records the digest, case parameters, work counter, executable sizes and checksums, and every sample.
- Inputs are prepared before timing. In-memory repetitions are calibrated once for the pair, aiming for 150 ms on the faster side. Each side runs the same number of cycles. A disk sample runs one complete write set. One warmup per implementation precedes the measured pairs. Warmups and calibration are excluded.
- Each sample uses a fresh child. The first implementation alternates between pairs and between successive cases. The runner checks the exit status and the units of work. No outliers are removed. Times use the executable’s monotonic clock. Outer wall times are also retained.
- The report gives the median per unit and median absolute deviation (MAD). Throughput ratios divide the Rust median time by the Blood median time. Small differences within the spread warrant another run. The platform’s `wait4` records the high-water RSS of each individual child, including inputs, initialization, work and any readback. Memory includes the whole process. The table shows median peaks in MiB.
- Native runs used an 18-core Apple M5 Max, 64 GiB RAM, macOS 27.3.1, Blood 0.0.25 and Rust 1.96.1. Both use optimized native builds. The additional Linux arm64 disk run used a five-CPU, 12 GiB Ubuntu guest on the same host. The host was shared. The timing runs were sequential, separate from the continuous tests, with no affinity or clock locking.

## Example binary size

Building and running the [offline quickstart](examples) at `876ad337` with `blood build quickstart.main --release --opt 3 -o ../build/quickstart` from `sdk/` gave these arm64 results. The executable includes the demo, signer, simulated provider, storage and relay paths reached by that program. Sizes depend on which SDK operations the application uses.

| Platform | Bytes on disk | Dynamic dependencies |
| --- | ---: | --- |
| macOS | 799,735 | `libSystem.B.dylib` |
| Linux | 788,672 | `libc.so.6` |

Both binaries returned the same transaction ID after reopening the journal. The dependency lists come from `otool -L` and `readelf -d`. Neither application loads Rust or a third-party Starknet library.

## Reproduce

Run from the repository root with Python 3.11 or newer. Use the SDK commit listed in the [raw results](results/README.md). Follow the [native peer setup](bench/perseverance/README.md#build) and [disk setup](bench/perseverance/disk/README.md#build-and-smoke-test) to obtain a pinned checkout in `ref` and set `peer` and `disk` to the corresponding executable paths. Use a machine with several GiB of free RAM for the extended workload.

```sh
make -C sdk bench-build
python3 sdk/bench/compare.py --peer "$peer" --disk "$disk" \
    --extended --pairs 8 --target-ms 150 --out build/darwin.json
```

Omit `--disk` to skip RocksDB. Omit `--extended` for a smaller sweep. Select specific operations with `--modes admission,gaps,seen`. Use the [Linux procedure](bench/perseverance/linux/README.md) for ten pairs per disk workload in a single guest.

The [report generator](bench/report.py) validates the complete published sweeps and load checks. Run `python3 sdk/bench/report.py --check` to check the committed tables and chart. To render a new full report without changing the published one, place the two JSON files and eight admission and recovery CSV files under a scratch directory with the same filenames, then pass that directory with `--root`.

## Correctness checks

```sh
make sdk-check
make -C sdk package-check
make -C sdk sanitize
python3 sdk/bench/accounts/verify.py
python3 sdk/bench/perseverance/check.py "$peer" --seen-blood build/sdkbench
python3 sdk/bench/perseverance/check_rows.py "$peer" build/sdkbench --random-seeds 180
python3 sdk/bench/perseverance/check_wire.py "$peer" build/sdkbench --checkout "$ref" --mutations 3000
python3 sdk/bench/perseverance/disk/check.py "$disk" "$peer" --blood build/sdkbench
for first in 10000 10400 10800 11200 11600
do
    python3 sdk/bench/check_admission.py build/sdkbench "$peer" \
        --seed "$first" --seeds 400 --steps 62500 --failure build/disagreement.txt
done
```

The [account verification program](bench/accounts/README.md) needs its own pinned starknet-rust checkout. It compares fields, selectors, addresses, signatures, class hashes, signed V3 envelopes and an independently constructed storage multiproof. The [port tests](bench/perseverance/port/README.md) check the JSON used inside the relay envelope separately from binary framing.

## Mainnet archive

The [standalone Blood consumer](bench/mainnet/main.blood) read **1,000 consecutive mainnet blocks**, heights 20,061,000 through 20,061,999, from the [cairo-vm-lean capture](https://github.com/starknet-innovation/cairo-vm-lean/blob/0b99be80f6269e858e9c9daa995c80235947ed3e/tools/oracle/fixtures/windows/20061000-20061999.json.gz). The [driver](bench/mainnet/check.py) checks the digest of the compressed archive, height sequence and parent links. It wraps each recorded block, hash list, trace and state update in a separate JSON-RPC response.

- All 3,159 Invoke V3 and two DeployAccount V3 IDs recomputed from transaction contents matched the receipts, hash lists and traces.
- The consumer compared resource quantities, execution status and revert reasons between traces and receipts. It reported 2,511 successes and 650 reverts. The driver compared signatures, fees, gas amounts and all 13,713 event emitters, keys and data arrays against the original records.
- The SDK serialized each transaction into a relay Response, decoded it, recomputed its ID and checked its signature words. In each 25-block chunk the consumer wrote an isolated journal, requested stable storage, reopened and compared every key, value and nonce in order. It used the recorded chain ID context and a synthetic relay genesis.

This is a check of SDK codecs, transaction IDs and recovery. It does not verify account signatures, execute the transactions or independently authenticate the chain. The [VM execution results](../blood/WINDOW.md) measure a separate capability.

With the pinned cairo-vm-lean checkout available, run the following from the repository root.

```sh
make -C sdk mainnet-check ORACLE=/absolute/path/to/cairo-vm-lean/tools/oracle
```

## Sustained load checks

These are deliberately paced, synthetic workloads. They run without a node, use generated transaction IDs and never send transactions. Every wave or round checks the observed result. Each CSV records elapsed nanoseconds, cumulative work and memory. Use the specified commit for each run. Subsequent changes have separate regression and differential checks.

| Source | Command after building sdkbench | Checks |
| --- | --- | --- |
| `23571e55` | `build/sdkbench soak 21600 512 8 100` | 4,096-item waves with 100 ms pauses. Alternating nonce order, duplicates, row codecs, relay groups, fair queues, cache limits, complete drains |
| `7552d9ee` | `build/sdkbench recovery 18900 128 1000` | A temporary journal, stable commits, nonce advancement, link refusal, timeouts, stale replies, compact and reopen after each 16 rounds |
| `ab25505f` | `build/sdkbench recovery 17100 512 1000` | The same exercise with 512 senders, synchronization after reopening and a priority check on every selected batch |
| `87a69749` | `build/sdkbench soak 3600 8192 16 1250` | 131,072-item waves with 1,250 ms pauses |
| `87a69749` | `build/sdkbench recovery 3600 1024 2500` | 1,024 senders with 2,500 ms pauses |

The 128- and 512-sender journal runs pause for one second between rounds. Each round admits two transactions per sender and consumes the earlier nonce. The writer stages a removal after each checkpoint, discards the uncommitted change and verifies the row remains present after reopening. The commands show the intended durations. A host restart split the first three workloads into separate processes using the same respective binaries and fresh journals. All five workloads stopped early. The report counts work through the last complete sample of each process. The runs overlap in time. They exercise long-lived state independently of the paired timing measurements.

For simulated failures, [checkpoint tests](src/node/storage/checkpoint_tests.blood) cut power on either side of modifying filesystem operations. [Recovery histories](src/node/storage/recovery_tests.blood) compare the committed pool with an uninterrupted in-memory model across replacements, expirations, partial staging and ten simulated crashes per history. [Seeded properties](src/tests/invariants_tests.blood) check Cairo values, row canonicality, malformed relay frames and ownership of every outbound queue slot. [Batch selection](src/node/admission/ready_tests.blood) checks both priority policies against a destructive drain.

```sh
cd sdk
blood test src/tests/invariants_tests.blood src/node/admission/ready_tests.blood --release --guard --seeds 0:5000
blood test src/node/admission/candidates_tests.blood consensus/builder/model_tests.blood --release --guard --seeds 0:5000
blood test src/node/storage/recovery_tests.blood --release --guard --seeds 0:125
```

Each recovery seed runs 32 independent histories, starting at 32 times the seed. These commands cover 5,000 cases per property and 4,000 recovery histories. Advance the property starting seeds by 5,000 and the recovery starting seed by 125 to extend the ranges. Use `--seed N` or the displayed replay token to reproduce a failure.

## Extended correctness runs

| Check | Coverage | Oracle |
| --- | --- | --- |
| Recovery at `5e378ad5` | 15,625 seeds, 500,000 histories, 5,000,000 simulated crashes | In-memory committed state after each interruption |
| Five SDK properties | 100,000 seeds per property | Round trips, destructive drain, queue invariants and agreement between two decoders |
| [Candidate selection](src/node/admission/candidates_tests.blood) at `1d43d375` | 100,000 seeds | A nonce matrix with gaps, ties and varying selection limits |
| [Streaming](consensus/builder/model_tests.blood) at `e43945b5` | 100,000 seeds | Linear duplicate checks, independent one-shot encoding, delivery retries and replay from retained boundaries |

The extended runs use release guards. Simulated crashes exercise the storage state machine and cannot establish physical drive durability. The selection and streaming runs use the first 100,000 seeds in consecutive groups of 5,000.
