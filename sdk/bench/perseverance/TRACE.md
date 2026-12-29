# Admission decision traces

Run `perseverance-peer trace < commands.txt` to exercise the same [Perseverance InnerMempool](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/admission/mc-mempool/src/inner) used in the timed peer. The trace is for equivalence testing. It records per-operation results and pool sizes, without timers or database access.

## Commands

Each input line is one command. Use unsigned decimal u64 fields separated by single spaces, with LF line endings. Begin with a reset. A reset at any later point starts another independent trace. Only 64-bit values are used to construct hashes, addresses and nonces. A hash identifies one sender and nonce within a trace. Use the same transaction fields when replaying a duplicate. Mixed fields for a given hash and different sender/nonce pairs are outside the validated transaction contract.

| Input | Operation |
| --- | --- |
| `0 MAX_TX MAX_DECLARE TTL_MS ORDER` | Reset to an empty reject-new pool. MAX_TX must be positive, MAX_DECLARE can be zero, TTL_MS zero disables expiry. ORDER 0 uses tips with a 12.5% replacement bump. ORDER 1 prioritizes earlier timestamps. |
| `1 HASH SENDER NONCE TIP ARRIVED_MS KIND ACCOUNT_NONCE NOW_MS` | Submit one synthetic validated transaction. KIND 0 is Invoke V3, 1 Declare V3, 2 DeployAccount V3, 3 L1Handler. Use zero tip for a handler. ACCOUNT_NONCE seeds a sender only when absent. |
| `2 HASH` | Remove the queued transaction by hash if present. |
| `3 SENDER NONCE` | Observe an executed nonce. It can only advance the stored account nonce, removing newly stale entries in ascending nonce order. |
| `4` | Pop the highest-priority ready head. The account nonce does not advance automatically. |
| `5 NOW_MS BUDGET` | Run a TTL sweep for up to BUDGET queued entries. |
| `6 SENDER NONCE` | Look up a queued transaction without changing the pool. |

## Replies

Every command, including a reset, produces a line of the following form.

```text
STATUS LEN ACCOUNTS READY N [HASH ...]
```

LEN is the queued transaction count. ACCOUNTS counts nonempty senders and READY counts senders with a ready head. All three are measured after the operation. N is the number of hashes following it on the same line. These are the replaced, removed, popped or expired transactions in returned order, or the matching transaction on lookup. Empty pops and misses succeed with N zero. An unsuccessful insertion also has N zero. Invalid commands terminate the driver with a nonzero exit status.

| Code | Result | Code | Result |
| --- | --- | --- | --- |
| 0 | Success | 6 | Tip bump too small |
| 1 | Duplicate | 7 | Maximum transactions |
| 2 | Stale nonce | 8 | Maximum declares |
| 3 | Pending declare | 9 | Reserved |
| 4 | Too old | 10 | Byte limit |
| 5 | Timestamp conflict | 11 | Invalid address |

For example, insert a future nonce, fill the gap, replace that head and then pop it.

```text
0 8 1 0 0
1 10 7 1 20 101 0 0 101
1 11 7 0 8 102 0 0 102
1 12 7 0 9 103 0 0 103
4
3 7 1
4
```

The complete reply is

```text
0 0 0 0 0
0 1 1 0 0
0 2 1 1 0
0 2 1 1 1 11
0 1 1 0 1 12
0 1 1 1 0
0 0 0 0 1 10
```

## Scope and boundaries

- The driver constructs transaction metadata directly. No class conversion, signature validation, chain reads or execution occur. A declare is a synthetic V3 transaction without an attached class. The byte cap is unlimited. There are no per-account limits, reservations or in-flight transactions.
- The Rust implementation rejects insertions with arrival at or before the saturating TTL cutoff. Its sweep removes arrivals strictly before the cutoff. Sweep ties use ascending arrival time, sender and nonce. Equal-score ready heads prefer the larger sender.
- The pinned Rust tip rule uses floating-point multiplication. A 12.5% bump is exactly representable for prior tips up to 2^49. Use this range for exact integer equivalence tests. Extreme tips can distinguish an exact integer rule from a rounded floating-point rule.
- A sender disappears as soon as its last transaction leaves. A subsequent insertion for that sender needs the caller’s current account nonce.
