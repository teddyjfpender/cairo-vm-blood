# Perseverance comparison peer

This directory builds the Rust side of the SDK benchmarks in an isolated Cargo project. No Rust object is linked into the Blood SDK. The peer uses [Perseverance at baafacf8](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4). It runs offline once the toolchain and dependency cache are populated. The in-memory modes exclude the node, RPC connections and disk databases. The optional [disk peer](disk/README.md) exercises an isolated RocksDB write path. See [Linux setup](linux/README.md) to build both peers in the same arm64 container.

## Build

From the repository root, use Python 3.11+, Git, rustup and a native Rust build environment. The first build compiles the node's transaction types and their dependencies. With an existing clean checkout set `ref` to its path and skip the Git commands.

```sh
ref="$PWD/build/sdk/perseverance-src"
git init "$ref"
git -C "$ref" fetch --depth 1 https://github.com/starknet-innovation/perseverance.git baafacf8c9a62832d825d9c4b7d08b05399e36e4
git -C "$ref" checkout --detach FETCH_HEAD
rustup toolchain install 1.96.1 --profile minimal
peer=$(python3 sdk/bench/perseverance/build.py "$ref")
python3 sdk/bench/perseverance/check.py "$peer"
```

Use `--offline` to disable Cargo network access, `--jobs N` to change the six-job default and `--out-dir DIR` for a separate project and target directory. Give each Perseverance checkout its own output directory. The script reads the pinned node toolchain, starts with the node lockfile and verifies that every resolved package is in that lockfile except the adapter itself. It runs Cargo from the checkout to use the upstream local source routes. The build uses the production settings with one code generation unit, fat LTO, optimization level 3 and native CPU instructions.

## Protocol

```sh
"$peer" admission 5 1024 8
"$peer" gaps 5 1024 8
"$peer" persist 10000 32 251
"$peer" restore 10000 32 251
"$peer" relay 10000 8 512
"$peer" seen 10 1024 65536
"$peer" verify persist 32 251 > row.bin
"$peer" verify relay 8 512 | "$peer" wire request > push.bin
```

`MODE COUNT A B` prints elapsed nanoseconds and a cumulative counter, separated by one space. The monotonic timer covers COUNT full cycles. Inputs are constructed before the timer. Each cycle includes allocation and reclamation of that cycle's outputs. The peer uses Rust's `black_box` on inputs and outputs where needed. Binary verification uses `verify MODE A B` and emits one cycle's full output. A failing operation returns a nonzero status. Compare the full bytes before collecting samples. The timed counters alone cannot detect a reordering or a payload change.

| Mode | A | B | One cycle | Counter per cycle | Verification bytes |
| --- | --- | --- | --- | --- | --- |
| `admission` | Accounts | Depth | Insert N and drain N | N(N+1)/2 | N popped IDs as little-endian u64s |
| `gaps` | Accounts | Depth | Insert N in reverse, reject N duplicates and drain N | N(N+1)/2 | Same as admission |
| `persist` | Calldata words | Tip | Encode one mempool key and transaction | Total bytes | Key followed by value |
| `restore` | Calldata words | Tip | Decode the same pair | Total bytes | Re-encoded pair after equality check |
| `relay` | Items | Payload bytes per item | Decode and re-encode one Push | Whole message bytes | Re-encoded envelope |
| `seen` | Entries per cache | Events | Run B pairs of lookups and scripted updates | Sum of codes and both final lengths | One byte per event then two little-endian u64s |

### Admission

The driver compiles the unchanged [mc-mempool inner module](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/admission/mc-mempool/src/inner) and the `SettleOutcome` struct from its service layer. Transactions use the actual `mp-transactions` types. There is no signature validation, execution, lock contention or service notification. One cycle constructs and drops an `InnerMempool`, including its priority, hash, time, gap, eviction and limiter indexes. The policy rejects new transactions when full, the tip bump is 12.5%, capacity is N transactions, the byte cap is `usize::MAX` and there is no TTL or separate declare cap.

N = accounts × depth, from 1 to 1,048,576. The zero-based index i determines a synthetic validated Invoke V3. Its address is i % accounts + 1, nonce is floor(i / accounts), tip is (73i + 19) % 251, and the hash and arrival timestamp both equal i + 1. The admission order is ascending i. In `gaps` the order is descending i and every insertion is followed by an identical submission that must return `DuplicateTxn`. All account nonces start at zero. Each `pop_next_ready` takes the highest tip among ready heads, breaking ties by higher address. After each pop `update_account_nonce` advances only that account. Neither case pressures the eviction policy or includes replacements or in-flight reservations. A smaller SDK pool may maintain fewer indexes. Results apply to these operations and workloads.

### Persistence codec

The driver compiles `bincode_opts`, `serialize` and `deserialize` verbatim from [mc-db's RocksDB module](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/state/mc-db/src/rocksdb/mod.rs) and uses the hash key and validated transaction stored by [mempool.rs](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/state/mc-db/src/rocksdb/mempool.rs). `restore` also decodes the key to test the full pair. The node's reload iterator reads just the values. This comparison excludes journaling, fsync, crash recovery and RocksDB. It measures encoding or decoding a repeated in-memory row.

The synthetic Invoke V3 in [store.rs](store.rs) has two signature felts, three resource bounds, an alternating mix of compact and full-width calldata words, and a caller-selected u64 tip. The Rust driver accepts up to 1,048,576 calldata words. Use at most 1,048,574 when comparing both peers, since the Blood limit includes both signature words. The on-disk encoding uses bincode 1.3.3 default options and the node's existing serde adapters. The key is a length-prefixed felt.

### Differential storage checks

Use a release build of `sdkbench.main`. Run from the repository root.

```sh
python3 sdk/bench/perseverance/check_rows.py "$peer" build/sdkbench
"$peer" row declare-class 251 | build/sdkbench row declare-class 251 > recovered.bin
```

`row KIND SEED` has no timer. Kinds are `invoke`, `deploy`, `declare`, `declare-class` and `handler`. The seed is a u64. The [Rust generator](rows.rs) builds the real `ValidatedTransaction` type, checks typed equality after decoding with the pinned mc-db codec and emits the serialized key followed by its value. The [Blood verifier](../blood/verify_rows.blood) accepts the pair on stdin, decodes it, constructs the same transaction independently and compares both encodings before returning the bytes. Converted classes are opaque in Blood. The `declare-class` fixture uses the actual Rust `ConvertedClass::Sierra` serializer. The script checks that the class tag and payload are the only changes from the corresponding plain declare. Program and compiled fields are synthetic and only exercise serialization.

The default sweep includes 20 boundary seeds and 12 deterministic random seeds per kind. It covers variable-width u64 and u128 values, full-width felts, optional proof facts, signatures, calldata count boundaries, data availability modes, fees and converted class bytes. Set `--random-seeds N` to change the random count. Four independently packed row fingerprints also check one fixture per transaction kind. Another 30 malformed inputs exercise the SDK decoder directly via `row recode 0`. These rejection checks target SDK integrity rules separately from the Rust-generated valid corpus.

### Relay codec

The driver uses the public [tx-gossip-profile](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/protocol/profiles/tx-gossip-profile) `Network::decode` and `Network::encode` on a v1 Push, including allocation of owned decoded items and the encoded envelope. Genesis is 48 bytes of 0x11 and chain ID is 32 bytes of 0x22. Each item is an opaque Invoke. Byte j in item k is (j + k) % 256 with zero-based indices. The complete message must fit 256 KiB, with 1–64 nonempty items. The input wire is reused each cycle. The benchmark excludes JSON parsing, transaction validation, peer scheduling and network transport.

For arbitrary byte vectors, `wire request` or `wire response` reads one binary message from stdin using the same network binding. A valid input is decoded and re-encoded on stdout. An invalid one produces no output bytes and exits with status 1.

### Relay caches

The driver compiles the unchanged [seen.rs and lru.rs](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/admission/mc-tx-relay/src) with the `RejectionScope` enum extracted from [mc-submit-tx](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/admission/mc-submit-tx/src/error.rs). Each cycle constructs and drops a fresh `SeenCaches`. Both capacities equal A. The long TTL is 4096 ms and the short TTL is 3 ms. A and B each range from 1 to 1,048,576.

Event i runs at i ms starting at zero. Its group G is floor(i / 12) + 1. The identity is a felt and the synthetic digest is the big-endian 32-byte integer 4 × identity + variant. Both are precomputed. Each implementation uses the loop index as the event clock. At every event, call `bytes_seen` followed by `identity_seen`. Apply the verdict with `record` and that identity unless the row says probe. This fixed schedule measures cache operations and eviction under repeated hits and churn. It excludes digest and transaction-hash computation, relay service short circuits and all transaction validation.

| i % 12 | Identity | Variant | Action after lookups |
| --- | --- | --- | --- |
| 0 | G | 0 | Pending |
| 1 | G | 0 | Admitted |
| 2 | G | 1 | Transient |
| 3 | G | 0 | Probe |
| 4 | G | 1 | Probe |
| 5 | G | 1 | Unattributed |
| 6 | G | 2 | Intrinsic |
| 7 | G | 2 | Local |
| 8 | G | 2 | Probe |
| 9 | G | 1 | Probe |
| 10 | max(1, G − floor(A / 2)) | 0 | Probe |
| 11 | 1 | 0 | Probe |

The decision byte is 0 on a bytes miss, 1 on a live entry without identity or 2 on a live entry with matching identity. Add 4 on an identity hit. Verification appends the bytes cache length followed by the identity cache length. Entries expire at their deadline, but untouched expired entries remain in the reported lengths until removed or evicted. A hit refreshes recency only. A local verdict removes the digest. Only an admission records the identity. The [independent model](check.py) checks exact expiry, long-lived hits and eviction down to capacity one.

To compare both cache implementations with the model, run the optional sweep of 178 cases. It includes 80 seeded workloads and 98 combinations of capacity and length around the expiry and eviction boundaries.

```sh
python3 sdk/bench/perseverance/check.py "$peer" --seen-blood build/sdkbench
```

## Differential wire checks

With the SDK's Blood benchmark binary built, run the following from the repository root.

```sh
python3 sdk/bench/perseverance/check_wire.py "$peer" build/sdkbench --checkout "$ref"
```

The check uses no timers. Both programs must accept or reject the same input, return canonical bytes unchanged on success and write nothing to stdout on rejection. The explicit vectors cover all five message kinds, direction, the network binding, sorted canonical hashes, truncations, exact byte and item limits, and transaction kinds. With `--checkout`, it also checks all 40 upstream golden vectors. The script substitutes the driver’s fixed test network in the recorded frames while retaining the bit differences in wrong-network cases. The randomized cases include freshly generated valid messages and mutations to fields, lengths and payloads. Pass `--seed 0x50565458 --mutations 300` to repeat the default sequence. A disagreement prints the case label and input digest.

## Admission decisions

The [trace protocol](TRACE.md) exercises individual pool operations beyond the two throughput workloads. Send decimal commands on stdin. Each response gives status, queued transactions, nonempty accounts, ready accounts, the number of affected hashes and those hashes in order. No time measurement is involved.

```sh
"$peer" trace <<'TRACE'
0 2 1 10 0
1 1 7 0 8 10 0 0 19
1 1 7 0 8 10 0 0 19
1 1 7 0 8 10 0 0 20
5 20 2
5 21 2
TRACE
```

This pool uses a 10 ms TTL. The first repeat is a duplicate (1). At 20 ms the admission cutoff takes precedence and returns too old (4). The sweep leaves the existing entry at exactly 20 ms and expires it at 21 ms. The expected replies are

```text
0 0 0 0 0
0 1 1 1 0
1 1 1 1 0
4 1 1 1 0
0 1 1 1 0
0 0 0 0 1 1
```

For a replacement and nonce gap example, see [the full protocol](TRACE.md#replies). A tip of 8 can be replaced by 9. In oldest-first mode a later or equal arrival conflicts. A declare with a future nonce is refused. When the declare and transaction caps are both full, a new declare at its current nonce reaches the declare limit first. The [smoke checks](check.py) exercise each of these boundaries.
