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
```

The build checks the clean revision, uses the pinned node toolchain and lockfile, and rejects extra resolved packages apart from the adapter. It builds in `proposal-project` in the native peer build directory. Options include `--offline` for a populated cache, `--jobs N` for compile parallelism (default four), and `--out-dir DIR` for alternate scratch space. Give each checkout its own scratch directory. The release configuration uses the node's production settings and native CPU instructions.

[check.py](check.py) independently constructs the transaction bytes, computes the expected identifier using Python's SHA3-384, packs batches, and determines selection order from head scores. It checks full output and accumulated counts. Its nine payload shapes cover empty, small, near-limit and oversized-entry cases. The largest frame is four bytes under the 5.5 MiB ceiling. Nine pool shapes exercise shallow and deep queues, ties and partial budgets. The optional `--checkout` verifies the six pinned [golden payloads][vectors], including mixed transactions. The script discards timing data.

## Measurement contract

`MODE LOOPS A B [BUDGET]` reports elapsed monotonic nanoseconds and the sum of the per-cycle counters as two decimal integers. Input generation, pool insertion and preparation of the input for each isolated stage occur before the timer. Each cycle includes the cost of allocating and dropping its outputs. `verify MODE A B [BUDGET]` writes one complete binary result with no trailing newline. Compare all verification bytes before collecting timings. The counters alone cannot detect reordering or content changes.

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

[build.py](build.py) takes the constants, helpers, `entries_of`, `pack` and private `assemble` verbatim from [stream v2][v2], plus its error type. Only the imports needed by these functions are supplied. The split omits the 19-byte header. Each part holds at most 1 MiB. An entry exceeding that size can span multiple batches. Assembly uses the actual `StreamFinPart` type with the expected length and count. Its unused identity and signature fields are inert. Stream operations check framing and alignment only. The benchmarks operate on already ordered data and omit the surrounding protocol messages.

### Candidate reservations

For `reserve` and `reserve-copy`, A is the number of accounts, B is the contiguous depth per account and N = A × B is between 1 and 1,048,576. The optional budget defaults to N and can range from zero to 1,048,576. The pool uses the [native admission fixtures][admission] in ascending index order, tip scoring, reject-new policy, no TTL and capacity N. The hash and arrival time each equal `i + 1`.

The build copies the [mc-mempool inner modules][pool] unchanged and imports the service's `SettleOutcome` type. Each cycle opens a fresh owner at height zero, calls `borrow_on_branch(owner, budget, budget, true, &())`, reads the selected arrivals and closes the owner. This is the interleaved selection used by [candidate construction][selection]. Ready accounts are ranked by descending initial head tip, with the higher address winning ties. Each round visits those accounts in that order and takes the next consecutive nonce. Closing the owner releases references without consuming the transactions.

`reserve` reads the returned shared handles. `reserve-copy` also performs the [service's owned transaction conversion][copy] before observing the arrivals. Both exclude async service locks, backend height lookup, settlement and cleanup of abandoned owners. Compare `reserve-copy` only when both peers produce owned transactions. Verification returns the ordered arrival times as little-endian u64 values. The counter sums those times.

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
[fill]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/build.rs#L432-L502
[bind]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/bind.rs#L83-L85
[pool]: https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/admission/mc-mempool/src/inner
[selection]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/set.rs#L434-L443
[copy]: https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/admission/mc-mempool/src/reservation.rs#L194-L201
