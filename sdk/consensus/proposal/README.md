# Perseverance candidate values

The optional Blood package `proposal` implements production layout v1 of [Perseverance candidate-value at baafacf8](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4/protocol/commitments/candidate-value). Its only package dependency is `starknet`. Codec operations need no services. The SDK workspace grants the dependency its existing package capabilities.

## Build and hand off a payload

Take `Limits.v1(max_txs, max_payload_bytes, max_class_bytes)` from the agreed execution profile. A node's local admission settings must never change which frames decode.

```blood
namespace example

pub fn build(limits: proposal.Limits, txs: [proposal.Transaction])
    -> (Vec<u8>, [u8; 48]) fails { proposal.Error } {
    let builder = proposal.PayloadBuilder.new(limits)?
    for tx in txs { builder.push(tx)? }
    let id = builder.id()
    (proposal.PayloadBuilder.finish(move builder), id)
}
```

Use `builder.bytes()` for a borrowed complete frame, or `builder.entries()` followed by `.next()` for complete tagged entries. Use `.reset()` to retain capacity. A failed append leaves count and frame unchanged. Save `builder.len()` before an append and use `builder.rollback_last(offset)?` to undo that single successful append in constant time. Earlier offsets and repeated undo are rejected. `.id()` hashes the already checked bytes directly. `proposal.payload_digest(frame)` performs the same hash without any validation, for known canonical frames only. `.commitment()` produces the separate 32-byte BLAKE2s commitment.

| Need | API |
| --- | --- |
| Measure one transaction including tag and length | `proposal.entry_len(tx, limits)?` |
| Measure an entire frame | `proposal.encoded_len(txs, limits)?` |
| Append into an existing transport buffer | `proposal.encode_into(mut out, txs, limits)?` or `proposal.encode_entry_into(mut out, tx, limits)?` |
| Append a checked SDK row | `builder.push_stored(row, class)?` with `.Some(original_sierra)` for Declare and `.None` otherwise |
| Append an untrusted encoded entry | `builder.push_entry(bytes)?` |
| Check a received frame without owning lists | `proposal.inspect(bytes, limits)?` for a borrowed view or `proposal.validate(bytes, limits)?` for the count |
| Decode into owned values | `proposal.decode(bytes, limits)?` or `proposal.decode_entry(bytes, limits)?` |
| Compute the 48-byte SHA3-384 identity of a received frame | `proposal.payload_id_of(bytes, limits)?` |

The wire format distinguishes an absent L1 data gas bound from a present zero bound. Present proof facts must be nonempty. Declarations carry the full Sierra program, ASCII version, ordered entry points and UTF-8 ABI. The stored-row adapter takes the original validated Sierra 0.1.0 class because converted class bytes do not encode that input. Callers are responsible for class hash agreement, signature checks, execution and admission policy. Raw proofs and developer storage payloads are unsupported. L1 handlers decode so validation can reject them at their transaction index.

Run `blood test consensus/proposal --release` from the SDK workspace. The tests check golden identities, exact lengths, typed and streamed round trips, stored rows, malformed words and tags, count bounds, rollback and byte mutations.
