# Perseverance proposal benchmark reference

This standalone Rust program measures in-memory candidate payload, stream and reservation operations against [Perseverance at baafacf8][pin]. The Blood SDK has no runtime or build dependency on this peer. It runs without a node, database, network, signer or transaction executor.

## Reproduce

Use Python 3.11+, a native Rust build environment and the [pinned checkout and rustup instructions][setup]. From the repository root with `ref` set to that checkout, run

```sh
peer=$(python3 sdk/bench/proposal/reference/build.py "$ref")
python3 sdk/bench/proposal/reference/check.py "$peer" --checkout "$ref"
"$peer" verify encode 128 8 > build/proposal.bin
"$peer" wire id < build/proposal.bin > build/proposal-id.bin
"$peer" bind 10 128 8
"$peer" reserve 10 1024 8 4096
"$peer" fill-mixed 10 1024 8 131072
"$peer" propose 10 4096 8
"$peer" publish 10 4096 8
```

The build checks the clean revision, uses the pinned node toolchain and lockfile, and rejects extra resolved packages apart from the adapter. It builds in `proposal-project` in the native peer build directory. Options include `--offline` for a populated cache, `--jobs N` for compile parallelism (default four), and `--out-dir DIR` for alternate scratch space. Give each checkout its own scratch directory. The release configuration uses the node's production settings and native CPU instructions.

[check.py](check.py) independently constructs the transaction bytes, computes the expected identifier using Python's SHA3-384, packs batches, and determines selection order from head scores. It checks full output and accumulated counts. Its nine payload shapes cover empty, small, near-limit and oversized-entry cases. The largest frame is four bytes under the 5.5 MiB ceiling. Nine pool shapes exercise shallow and deep queues, ties and partial budgets. The optional `--checkout` verifies the six pinned [golden payloads][vectors], including mixed transactions. The script discards timing data.

## Measurement contract

`MODE LOOPS A B [LIMIT]` reports elapsed monotonic nanoseconds and the sum of the per-cycle counters as two decimal integers. Input generation, pool insertion and preparation of the input for each isolated stage occur before the timer. Each cycle includes the cost of allocating and dropping its outputs. `verify MODE A B [LIMIT]` writes one complete binary result with no trailing newline. Compare all verification bytes before collecting timings. The counters alone cannot detect reordering or content changes.

### Payload and stream

A is a transaction count and B is the number of calldata words per transaction. The ordered input is a synthetic v1 Invoke V3 payload. Limits are 65,536 transactions, 5,767,168 payload bytes and 2,097,152 class bytes. For zero-based indices `i` and `j` the sender is `i % 1024 + 1`, nonce `floor(i / 1024)`, tip `i % 97`, calldata word `i * 65537 + j + 1` and the two opaque signature words `[i + 11, i + 17]`. All three resource bounds have amount 100 and price 1,000. Both DA modes are L1. Paymaster and deployment data are empty, and proof facts are absent.

Let `L = 19 + A × (233 + 32 × B)` be the frame length, `H` the 48-byte payload identifier and `P` the number of batches. Each batch in the verification output is preceded by its four-byte big-endian length.

| Mode | Work per cycle | Counter | Verification bytes |
| --- | --- | --- | --- |
| `size` | Measure each entry with `CandidatePayload::entry_len` | L − 19 | One big-endian u32 entry length per transaction |
| `encode` | Encode the typed payload | L | Full frame |
| `decode` | Decode the frame into owned transactions | A | Frame re-encoded after decoding |
| `id` | Validate and identify the frame with `payload_id_of` | H[0] | H |
| `split` | Find entries, validate framing and greedily pack borrowed batches | P | All length-prefixed batches |
| `assemble` | Reconstruct and check a frame from pre-split batches | L | Full frame |
| `build` | Encode, hash trusted bytes and split | L + H[0] + P | H followed by `split` output |
| `bind` | Encode, run `payload_id_of` and split | L + H[0] + P | H followed by `split` output |

The peer links [candidate-value][codec], [pq-profile][digest] and [consensus-profile][profile] by path. `size` measures the encoder's sizing operation used in [Fill::offer][fill]. `id` takes the identity from a call that also returns the decoded transactions. `build` and `bind` compose three operations around the same encoded bytes. `build` trusts the local encoder and calls `pq_profile::digest("payload", bytes)` directly. `bind` rechecks the local bytes as [the node's payload binding][bind] does. Both exclude execution, state roots, other candidate frames, and consensus publication.

[build.py](build.py) takes the constants, helpers, `entries_of`, `pack` and private `assemble` verbatim from [stream v2][v2], plus its error type. The [adapter](v2.rs) supplies the imports. The split omits the 19-byte header. Each part holds at most 1 MiB. An entry exceeding that size can span multiple batches. Assembly uses the actual `StreamFinPart` type with the expected length and count. Its unused identity and signature fields are inert. Stream operations check framing and alignment only. The isolated stream benchmarks operate on already ordered data and omit the surrounding protocol messages.

### Candidate reservations

For `reserve` and `reserve-copy`, A is the number of accounts, B is the contiguous depth per account and N = A × B is between 1 and 1,048,576. The optional budget defaults to N and can range from zero to 1,048,576. The pool uses the [native admission fixtures][admission] in ascending index order, tip scoring, reject-new policy, no TTL and capacity N. The hash and arrival time each equal `i + 1`.

The build copies the [mc-mempool inner modules][pool] unchanged and imports the service's `SettleOutcome` type. Each cycle opens a fresh owner at height zero, calls `borrow_on_branch(owner, budget, budget, true, &())`, reads the selected arrivals and closes the owner. This is the interleaved selection used by [candidate construction][selection]. Ready accounts are ranked by descending initial head tip, with the higher address winning ties. Each round visits those accounts in that order and takes the next consecutive nonce. Closing the owner releases references without consuming the transactions.

`reserve` reads the returned shared handles. `reserve-copy` also performs the [service's owned transaction conversion][copy] before observing the arrivals. Both exclude async service locks, backend height lookup, settlement and cleanup of abandoned owners. Compare `reserve-copy` only when both peers produce owned transactions. Verification returns the ordered arrival times as little-endian u64 values. The counter sums those times.

### Filling a candidate from prepared offers

`fill LOOPS COUNT WORDS [CAP]` and `fill-mixed LOOPS COUNT WORDS [CAP]` drive [the node's ready-offer path][fill]. CAP limits the entire output in bytes, from 19 through 5,767,168 inclusive. Its default is 5,767,168. Both inputs follow the Invoke fixture above, with the original full-width size formula bounding the input. Both modes encode the final payload in the timed cycle, return its length as the counter, and emit it in full under `verify`.

The adapter prepares the offers before timing. Each uses a distinct synthetic ID `i + 1` for both its mempool and ready hashes. Rust converts each typed offer using [the node conversion][convert], `ValidatedTransaction::into_blockifier_for_sequencing` and [CandidateTx::verified][executable]. It checks that the flags and ID survive conversion. The prepared forms and fixture remain resident, which affects process memory even though the timer excludes setup. IDs are opaque inputs. Transaction hashing and account validation are outside the workload.

Each cycle creates a fresh `Fill` and submits the offers in order to `Fill::step` with a precomputed `Ready`. The code checks its deadline, computes the entry length and checks the remaining payload budget before consulting the scripted executor. A skipped offer leaves the remaining budget available to later offers. A successful offer records the included hash, stores the executable transaction clone and appends its owned payload transaction. The Rust loop clones each typed input before handing it to the consuming method. This ownership cost is included. The verification path also checks that the included executable IDs correspond to the accepted input subsequence.

`fill` reports `Included` on every execution. `fill-mixed` shortens calldata to `floor(WORDS / 4)` for `i % 4 == 1`. Its outcomes use the original zero-based offer index, including any earlier skipped offers. The first matching row applies.

| Condition | Scripted outcome |
| --- | --- |
| `i == COUNT − floor(COUNT / 8)` | `BlockFull` ends selection before that transaction |
| `i % 8 == 2` | Nonce rejection |
| `i % 8 == 5` | Transaction rejection with reason `transaction` |
| Otherwise | Included |

[build.py](build.py) extracts the complete `Fill::new`, `step`, `offer`, [refusal methods][refusal] and required upstream transaction and outcome types. The [adapter](fill.rs) supplies the codec limits and the `ExecuteOffer` implementation. It provides types for unused scheduler handles and fails the run if the node requests serial preparation. It exercises only the already-prepared branch with matching, unique IDs. The benchmark excludes the scheduler, real execution, rejection classification from VM errors, resource accounting beyond the payload cap, state roots and persistence. It makes no throughput claim for an executing node. The verifier covers both schedules under fifteen shapes and rejects invalid caps. Use `--random-fill 56` to add 56 deterministic input shapes, or `--skip-fill` to check an older executable without these commands.

### Combined in-memory proposer

`propose LOOPS COUNT WORDS` starts each cycle from a populated pool and ends after releasing the reservation owner. It uses the full-width Invoke V3 fixture and payload limits above. The pool is populated in ascending index order before timing, with the same synthetic ID `i + 1` assigned to the hash and arrival time. Every offer has a prepared Blockifier form. The working set includes those forms and the pool's validated transactions throughout the run.

Each iteration performs these steps.

1. Open a fresh owner and borrow all COUNT transactions with the interleaved policy. This workload uses up to 1,024 accounts, head tip `i % 97` and sender `i % 1024 + 1`. The last round may contain fewer accounts. This differs from the smaller data fields and tip schedule of the isolated `reserve` fixture.
2. Clone the selected `ValidatedTransaction` values as in the reservation service. [Invoke calldata and signature][rows] are reference counted, so this clone shares their arrays.
3. Run [convert_offer][offer] and the node's proof-facts filter on each selected row. The conversion materializes fresh candidate vectors in reservation order. Look up the prepared executable by arrival index and pass it to `Fill::step`. The executor reports `Included` for every offer.
4. Encode the resulting payload, recheck it with `payload_id_of`, split the entries and close the owner. Verification checks the included executable hashes against the reservations.

The output format and timed counter are those of `bind`. The reservation order changes the identifier and the batches. The combined path retains the same limits on scope as the individual stages. It measures the in-memory work from a prepared transaction pool to the split payload with scripted outcomes. It excludes the node's async service layer, compilation, transaction execution, commitments to execution results, state transitions and network messages.

The verifier checks fourteen workloads from zero entries to a near-limit payload, including tied account scores, partial final rounds, and a single transaction spanning multiple parts. Use `--skip-propose` when testing the previous peer. `--skip-fill` also skips this combined path.

### Publishing batches during a build

`publish LOOPS COUNT WORDS` uses the same pool, selection, conversion and included outcomes as `propose`. It emits batches as the builder commits entries. The cycle retains the complete encoded frame and an owned list of all Batch messages. The counter adds the frame length, including the 19-byte header, to the number of batches. An empty build returns 19 and emits no batches.

1. [The adapter](publication.rs) connects `Fill::with_progress` to a fresh [BuildProgress channel][progress]. It models one unheld attempt immediately after Init. After each `Fill::step` it drains the committed transaction synchronously on the same thread.
2. [Emission::on][emit] encodes the transaction with [v2::entry][v2], pushes the bytes and calls `Emitter::flush(FLUSH_BYTES)`. At 65,536 pending bytes the emitter packs entries through the one crossing the threshold, subject to the upstream batch reserve. Each flush starts fresh. For eight calldata words, 134 entries occupy 65,526 bytes and the 135th triggers the flush.
3. [Outgoing::batch][outgoing] copies each batch into an owned message. The node's `Emission::on` clones those messages into its retained list for restreaming. The adapter discards each transport copy and retains that list. Both copies count toward the timed cost.
4. The peer encodes the entire payload. `Emission::closing` and `Emitter::finish` each check the committed prefix against it. The latter packs the remaining entries and constructs the final messages with inert identity and signature fields. The adapter appends the last batches to the list and releases the reservation owner.

[build.py](build.py) extracts the complete upstream emission, emitter and outgoing methods, the [Part type][part] and the vendored [stream message types][messages]. The adapter supplies a zeroed stream ID, an empty token for comparing inputs at close and an already-open emitter. The cycle excludes Init, candidate hashing, signing, authentication, network transport and the async scheduler. It omits the node's 20 ms timer to make batch boundaries deterministic. It measures the byte-triggered path without retries, held attempts or execution.

`verify publish COUNT WORDS` checks batch indices and message sequences, reassembles the frame with `v2::assemble`, compares it byte for byte with the locally encoded frame and returns the length-prefixed batches in `split` format. [check.py](check.py) independently computes all bytes and counters for nineteen publication shapes, covering the flush threshold, partial tails, empty input, near-limit payloads and entries spanning several batches. Use `--skip-publish` for executables without this command.

### Ordered replay from SN_MAIN

Use the pinned capture at `cairo-vm-lean/tools/oracle/fixtures/windows/20061000-20061999.json.gz`. Its compressed SHA-256 is `8666383d4e7c04946d1100e4f91c218b0112c47b597c6756ec0769871d6434a7`. [replay.py](../replay.py) accepts the archive path or the directory `cairo-vm-lean/tools/oracle`. It checks the archive hash, block numbers, version, transaction counts and receipt ID lists before constructing the canonical payloads.

```sh
archive="$PWD/../cairo-vm-lean/tools/oracle"
python3 sdk/bench/proposal/replay.py "$archive" "$peer" build/proposalbench
python3 sdk/bench/proposal/replay.py "$archive" --emit 20061430 > build/replay.bin
"$peer" wire replay-ids < build/replay.bin > build/replay-ids.bin
"$peer" verify replay < build/replay.bin > build/replay-output.bin
"$peer" replay 10 < build/replay.bin
```

| Label | Selection | Transactions | Frame bytes |
| --- | --- | ---: | ---: |
| `20061001` | First single-transaction block | 1 | 412 |
| `20061430` | Median nonempty transaction count, first such block with a DeployAccount | 2 | 768 |
| `20061595` | Largest transaction count | 72 | 78,267 |
| `aggregate` | All 1,000 blocks in height order, combined into one synthetic payload | 3,161 | 2,555,370 |

The archive contains 3,159 Invoke V3 and two DeployAccount V3 transactions. `wire replay-ids` emits their actual transaction IDs as consecutive 32-byte big-endian values. [The Rust adapter](replay.rs) decodes the v1 payload, checks the supported transaction fields, uses `convert::to_node` and [mp-transactions][hash] to calculate SN_MAIN 0.14.4 transaction hashes, rejects duplicates and prepares the executable forms. These steps precede the timer. The checker compares the IDs with the receipts and independently checks the complete payload identity, batch bytes and accumulated counter.

`replay LOOPS` takes that prepared list through `Fill::step` in the supplied order. All offers are marked included, including transactions with a reverted receipt. Encoding, `payload_id_of` and v2 packing complete each cycle. `verify replay` and the counter use the `bind` format. The benchmark preserves capture order without mempool selection. It measures proposal assembly with a scripted executor and excludes block execution, signature checks and state or receipt reproduction.

## Independent byte inputs

`wire decode` reads a frame and re-encodes its decoded content. `wire id` returns the raw validated payload identifier. `wire split` returns the length-prefixed batches. `wire assemble` expects a big-endian u32 payload length, a big-endian u32 entry count and those batches. It returns the reconstructed frame. Each command reads stdin to EOF, bounds its input and exits nonzero on an error. Compare the shared v1 payload subset when the SDK excludes dev storage transactions.

[setup]: ../../perseverance/README.md#build
[admission]: ../../perseverance/README.md#admission
[pin]: https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4
[codec]: https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/protocol/commitments/candidate-value
[digest]: https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/protocol/profiles/pq-profile
[profile]: https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/protocol/profiles/consensus-profile
[vectors]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/protocol/commitments/candidate-value/tests/fixtures/candidate-value-v1.json
[v2]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/consensus/stream/src/v2.rs
[fill]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/build.rs#L271-L502
[bind]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/bind.rs#L83-L85
[pool]: https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/admission/mc-mempool/src/inner
[selection]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/set.rs#L434-L443
[copy]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/admission/mc-mempool/src/reservation.rs#L194-L201
[convert]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/convert.rs
[executable]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/execution/mc-exec/src/candidate/execute.rs#L53-L253
[refusal]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/refused.rs#L51-L84
[rows]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/protocol/types/mp-transactions/src/lib.rs#L30-L31
[offer]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/build.rs#L105-L113
[hash]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/protocol/types/mp-transactions/src/compute_hash.rs
[progress]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/progress.rs
[emit]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/consensus/application/src/driver/emit.rs
[outgoing]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/consensus/stream/src/publish.rs
[part]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/consensus/context/src/types.rs#L224-L226
[messages]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/third_party/vendor/malachite/code/crates/engine/src/util/streaming.rs
