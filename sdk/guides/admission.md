# Transaction admission, storage and relay

These components are single-writer building blocks for a Starknet node. The integration target is [Perseverance at baafacf8](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4). Start with the [offline consumer](../examples/admission.blood) and the [comparison methodology](../BENCHMARKS.md).

## Choose an ownership model

| Application | API | Payload ownership |
| --- | --- | --- |
| Node with its own storage | `AdmissionPool` | The host retains bytes and provides a stable `payload_id` |
| Service with a private append log | `DurablePool` | The pool owns typed records and its locked journal |
| Database integration | `StoredTransaction`, `StoreRow`, `JournalBatch` | The host controls encoding buffers and persistence barriers |
| Relay dispatcher | `ValidationQueue`, `RelaySeen`, `RelayLink` | The dispatcher owns queued bytes and per-connection state |

Each pool expects **already validated** transactions. Verify account authorization, chain, hash, class, fees and state against the node's rules before admission. Pass the authoritative account nonce when a sender enters an empty pool. Manage one writer per network. Use a mailbox or another ownership boundary when multiple workers feed a writer. Avoid splitting a single sender across independent writers.

## Keep the ready set small

`AdmissionPool.new(PoolLimits { ... })` requires `max_transactions` and `max_bytes`. Set `max_per_account`, `max_declares` and `ttl_ms` for your workload. A zero TTL disables age checks. The pool rejects new work at capacity and leaves eviction policy to the caller.

1. Use `check` to check a candidate without changing state. Keep exclusive access between a check and insert. `insert` returns the displaced metadata on replacement.
2. Each account holds its earliest nonce directly. Later nonces use an ordered map. Only a head matching the account's current nonce enters the ready heap. A gap blocks that account.
3. Choose `.Tip` for higher tips first or `.Oldest` for earlier arrival first. The default replacement minimum is 1,250 basis points. The comparison uses exact integer products. Extremely large values can differ from rounding through floating point. A declaration must use the current account nonce.
4. `reserve_next` takes a ready head out of circulation. Consume its linear reservation once with `release` or `commit` on the issuing pool. For multiple writers, assign distinct `PoolLimits.pool_id` values and route each lease by `lease.pool_id()` before consuming it. A state update can invalidate the reservation. Check the return value before using its result.
5. After consuming a transaction, call `advance` with the new chain nonce. This removes stale transactions and returns their metadata into a reusable vector. Neither `pop_ready` nor reservation commit invents a new chain nonce. Once an account empties the host supplies its next starting nonce.
6. Sweep with `expire(now, budget, mut removed)`. Use the same timestamp epoch and millisecond units for every arrival and sweep. Use persisted time for durable arrivals. An insertion at the cutoff is rejected. Sweeps remove transactions strictly older than it.

To select several senders for parallel work, keep a reusable `ReadyBatch.new()`. Call `pool.ready_batch(64, mut batch)` or `queue.ready_batch(64, mut batch)?` for a durable queue. Iterate through `batch.hashes()` and call `find` for each ID. Selection walks just the relevant part of the ready heap. For *k* returned IDs it takes O(*k* log(*k* + 1)) time and O(*k*) temporary space. Only the ready head of each account is eligible, including heads already offered to other proposals. Exclusive reservations hide a head. A batch is a snapshot. Recheck membership and readiness if the pool changes before execution.

The byte budget charges 512 bytes of logical metadata per transaction plus `payload_bytes`. `StoredTransaction.admission(id)` includes owned vector capacities. Index capacity, allocator rounding, process overhead and retained scratch buffers affect RSS. Use both limits and measure process memory. Before a reorganization, stop writes and reconstruct the pool against the replacement state. Nonces advance monotonically.

## Select transactions for a proposal

```blood
namespace app

pub fn proposal_ids(mut pool: starknet.AdmissionPool, height: u64, budget: u64)
    -> Vec<starknet.Felt> fails { starknet.AdmissionError } {
    let lease = pool.reserve_candidate(height, budget, budget)?
    defer pool.close_candidate(move lease)
    let ids = Vec.with_capacity<starknet.Felt>(lease.len())
    for i in 0u64..lease.len() {
        let .Some(tx) = pool.offer(lease, i) else { fail .Missing }
        ids.push(tx.hash)
    }
    move ids
}
```

The example collects an ID snapshot. For production, keep the linear lease open during the proposal and pass each borrowed row to the builder in place. Put the `defer` immediately after opening the lease so every exit releases it. For `DurablePool`, `offer(lease, i)?` lends the stored transaction directly. Supply a distinct pool ID for every live writer and every reopened instance that might receive an old handle.

- Each candidate starts at the ready heads in priority order. Later rounds take one consecutive nonce per account, keeping the initial order. A gap or a deferred expiry ends that run. The last parameter caps each account, with zero meaning one. Each lease has a fixed number of positions. `release_offer(lease, i)` releases just one without renumbering the rest.
- Up to 62 candidates can share a transaction. They pin its replacement and postpone expiry until the first sweep after the last release. A sweep charges one unit of budget for visiting a held entry. When the best head is held, `pop_ready` returns `.None` and `reserve_next` fails with `.Reserved`. Use the candidate API throughout a proposal round.
- Confirmed state takes precedence. Apply canonical nonce advances and removals under the same writer, commit durable changes, then call `confirm_height(height)` to retire all candidates through that height. An invalidated position returns `.None` even after slot reuse. A durable `stage_remove` is authoritative and can invalidate a held row. The height fence and leases live in memory. Restore the fence from the chain on startup.
- A lease retains one eight-byte slot index per offer plus shared scratch space proportional to the selected heads. Buffers keep their high-water capacity for reuse. Bound the per-proposal budget and number of concurrent proposals according to available memory. Selection starts at the pool nonce and does not incorporate speculative parent state.

## Acknowledge after committing

```blood
namespace app

pub fn persist(path: str, network: starknet.RelayNetwork, limits: starknet.PoolLimits,
               move row: starknet.StoredTransaction, nonce: starknet.Felt, now: u64) -> u64
    needs { std.sys.Fs }
    fails { starknet.AdmissionError, starknet.JournalError, std.sys.IoError } {
    let pool = starknet.DurablePool.open(path, network, limits, .Strict)?
    defer pool.discard()
    let _ = pool.stage(move row, nonce, now)?
    pool.commit()?
}
```

In a running service, keep the handle open. Group accepted rows and removals with `stage`, `stage_remove`, `stage_advance` and `stage_expired` before `commit`. Cap both batching delay and group size. One group can contain up to 65,536 changes and 64 MiB including its header. The return value is the committed frame sequence. Only publish the group's results and start outbound relay **after commit succeeds**.

A rejected stage leaves prior successful stages pending. Reads remain hidden until commit. To abandon the group, consume the handle with `discard` and reopen. `close` reports uncommitted changes. A failed write or sync leaves persistence uncertain. Reopen, replay, and reconcile the affected hashes before retrying.

Opening a writer synchronizes the parent directory even when the journal already exists. This covers a previous writer that exited between rename and directory sync. The durable pool also synchronizes recovered frames before publishing them, including a complete final frame left by an interrupted commit.

Use a private directory on a filesystem supporting exclusive locks, atomic same-directory rename and directory synchronization. Keep the network identity and pool settings consistent across restarts. The header binds genesis and chain, while policy remains caller configuration. CRC32C detects accidental damage. Protect access to the journal separately.

| Operation | Guarantee and recovery |
| --- | --- |
| `DurablePool.open(..., .Strict)` | Refuses incomplete frames, invalid rows, mismatched networks, bad sequences and checksum failures |
| `.RepairIncomplete` | Explicitly truncates an incomplete final append. Check `repaired_bytes()`. A damaged checkpoint or complete corrupt frame still fails |
| `journal_bytes()` and `compact()` | Between commits, stream live rows into a new file, sync it, atomically rename it and sync the parent directory. Keep space for both files. Checkpoint frames advance the sequence |
| `Journal.append(..., .Buffered)` | Writes into the OS without requesting a barrier |
| `.Ordered` and `.Stable` | Request the Blood filesystem's corresponding barrier. `DurablePool.commit` uses Stable. Hardware, operating system and virtualization determine the underlying guarantees |

A process crash during compaction may leave a sibling temporary file. Recovery reads the configured journal path only. Keep the writer stopped during any manual cleanup. The journal format is private to this SDK preview. A node using RocksDB can integrate the row codec independently.

## Exchange rows with Perseverance

`StoredTransaction.encode_into` reuses a `StoreRow` key and value. `decode_store_row` checks widths, tags, canonical encodings and limits. Supported rows cover current Invoke V3, DeployAccount V3, Declare V3 and L1Handler. Invoke proof facts are retained. A nonempty raw proof is rejected because the reference row cannot carry it. Converted declaration class bytes pass through opaquely up to 4,154,982 bytes. Validate them in the host. At most 1,048,576 variable-length field words are accepted per row. The [row comparison](../bench/perseverance/check_rows.py) uses actual serialized Rust values.

## Relay bounded work

Bind a `RelayNetwork` to a 48-byte consensus genesis and a 32-byte chain ID. Use `protocol_name()` for negotiation. Limit transport reads with `RelayDirection.read_cap()` before allocating. Check `inspect` with the expected direction. Its frame and items borrow the receive buffer. Use `own_items` for independent ownership or reuse a `RelayGroup` through `capture` and `encode_group_into`.

- **Inbound.** Feed validated frame items to `ValidationQueue.offer`. It limits total work and each peer's share of free items and bytes. A busy response leaves the item retryable. `pop` rotates across peers. Assign stable peer IDs for the lifetime of the work.
- **Identity.** A popped job's `candidate(mut decoder, chain, arrived_at)` parses a non-query V3 submission, checks the JSON against its item kind and computes the ID for your Starknet chain. Reuse one `RpcDecoder` per worker. The current strict path refuses nonempty proofs or proof facts, unknown fields and older gas bounds. For declarations, the port defaults a missing or null ABI to the empty string. The standalone flattened class parser requires a string. Inspect `row()` and `sierra()` before validation. After checking a declaration, pass the host's serialized converted class to `into_row`. For other kinds pass `[]`. An ID alone proves no authorization.
- **Duplicates.** `RelaySeen` tracks two bounded LRUs. One identifies exact transaction bytes by SHA3-256 over kind and payload. The other records admitted transaction IDs. After local validation call `record` with the actual outcome. A hit refreshes recency without extending the expiry deadline. Zero entries disables suppression.
- **Outbound.** Use one `RelayLink` per peer. Offer validated bytes and their canonical hash after local commit. With a durable pool, call `link.offer_committed(queue, hash, now, mut scratch)?` with a reusable string. This checks the bound network, requires a committed row, skips repeated encoding for pending or known IDs and serializes Invoke and DeployAccount bodies. Keep original declaration bodies separately for responding to requests. A declaration or oversized Push item returns `.Announce`. Handle Announce, Request and Response with the network codec and a host-owned body store. Waiting and outstanding work share the configured limits.
- **Pacing.** Call `expire(now)` before `poll(now, mut wire)`. A Push holds up to 64 items and 262,144 wire bytes. A partial batch waits up to `linger_ms`. Integer token buckets regulate pushes, bytes and items. With the default Perseverance policy an entire Push can spend one full bucket, even when a configured burst is smaller than that Push. Set `strict_bursts: true` to cap each Push at the enabled item and byte bursts. Wire sizes include headers. A single item that cannot fit returns `.Announce`. Reuse the output vector once the transport has consumed it. `.WaitUntil` gives a monotonic millisecond deadline. Wake earlier on new work or a reply.
- **Completion.** Associate the returned ticket with the same link and transport request. Assign a new `LinkLimits.connection_id` to each connection, including reconnects. Route replies by `ticket.connection_id()`. A different connection ID rejects the completion even if its local sequence matches. Both routing IDs default to zero for a single instance. Pass the exact reply to `ack`, or use `refuse` for send failures. Only a valid, timely Ack populates the peer-known cache. Timeouts and refusals retry within the per-item attempt limit, with backoff from 50 ms to 2 seconds. Count dropped items and keep the local transaction. An Ack only indicates receipt by a peer.
- **Native admission.** `NativeNetwork` implements the separate `/pvid-tx/1` transport envelope and credit acknowledgement. The caller supplies the parent ID and already framed wallet records and validates their contents.

The outbound scheduler uses connection-scoped tickets and a single FIFO. It does not implement Perseverance's transport, peer scoring, local-priority displacement, worker pool or global fanout policy. Run network I/O and execution in the host.
