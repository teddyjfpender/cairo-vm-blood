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
| Measure a previously validated transaction without scanning felt lists | `proposal.entry_size(tx, limits)?` or `proposal.stored_entry_size(row, class, limits)?` |
| Measure an entire frame | `proposal.encoded_len(txs, limits)?` |
| Append into an existing transport buffer | `proposal.encode_into(mut out, txs, limits)?` or `proposal.encode_entry_into(mut out, tx, limits)?` |
| Append a checked SDK row | `builder.push_stored(row, class)?` with `.Some(original_sierra)` for Declare and `.None` otherwise |
| Append an untrusted encoded entry | `builder.push_entry(bytes)?` |
| Check a received frame without owning lists | `proposal.inspect(bytes, limits)?` for a borrowed view or `proposal.validate(bytes, limits)?` for the count |
| Decode into owned values | `proposal.decode(bytes, limits)?` or `proposal.decode_entry(bytes, limits)?` |
| Compute the 48-byte SHA3-384 identity of a received frame | `proposal.payload_id_of(bytes, limits)?` |

For Perseverance, use `inspect_candidate(bytes, limits)?` before execution or `validate_candidate_entry(bytes, limits)?` for a single early entry. Both reject [unverified Invoke proof facts](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/block-production/mc-block-production/src/candidate/proof_facts.rs) while scanning the frame. General codec operations preserve this optional field for interoperability.

For untrusted values use `entry_len` and `stored_entry_len`. These check every field element. The structural size helpers assume canonical field elements and can return a size even if one is out of range. They still enforce length, class version, proof-fact presence and profile constraints. Every encoding path rechecks field elements, including after structural sizing. Batch encoding measures the frame before reserving its destination once. Incremental building reserves each entry as it arrives.

Use `tx.hash(chain_id)?` to recompute a non-query Starknet transaction ID on a decoded `Transaction`. This checks the Sierra 0.1.0 class hash for declarations. The V3 paths lend calldata, deployment data and paymaster data directly to the SDK's account hashing routines. Check authorization and execution separately. The 32-byte transaction ID is distinct from the 48-byte payload identity.

The wire format distinguishes an absent L1 data gas bound from a present zero bound. Present proof facts must be nonempty. Declarations carry the full Sierra program, ASCII version, ordered entry points and UTF-8 ABI. The stored-row adapter takes the original validated Sierra 0.1.0 class because converted class bytes do not encode that input. Callers are responsible for class hash agreement, signature checks, execution and admission policy. Raw proofs and developer storage payloads are unsupported. L1 handlers decode so validation can reject them at their transaction index.

## Prepare transaction IDs in parallel

Use `transaction_hashes` on a bounded slice of decoded transactions. Each result occupies the same position as its input, even if a declaration fails the class hash check. The output slice must have exactly the input length. Reuse it between batches. Workers borrow the original transactions and write disjoint ranges.

```blood
namespace app

pub fn prepare_ids(txs: [proposal.Transaction], chain: starknet.Felt,
                   workers: u64, mut slots: [proposal.HashResult])
    needs { std.tasks.Tasks } fails { starknet.AccountError } {
    proposal.transaction_hashes(txs, chain, workers, mut slots)?
}
```

Pass a vector initialized with `Vec.filled<proposal.HashResult>(txs.len(), .Invalid(.Rejected))`. At the application entry point, grant `.Scheduler` and use `provide { std.tasks.PoolTasks } { ... }`. Other SDK clients need no scheduler grant. Zero or one worker selects the inline path. For larger batches, start with a limit near the number of available performance cores. The runtime may schedule fewer workers. Each result is `.Ready(id)` or `.Invalid(error)`. Verify ready IDs against the corresponding reservations. A matching hash does not establish authorization or execution validity.

## Bind execution and result frames

`CandidateInputs` encodes gas prices, the exact fixed-point L1 quote, execution profile, protocol version and block context. Heights start at one. Include `block_hash_n_minus_10` exactly when the height reaches ten, with the matching block number. The only supported class runtime is the VM. The codec accepts both fee modes. Production validation enforces charging.

`ClassesFrame` stores disjoint declared and migrated lists, each strictly ascending by class hash. The declared list is bounded by `limits.max_txs` and the migrated list by 65,536 entries. The fixed 416-byte `ResultFrame` contains `classes_id`, the 32-byte payload commitment and the commitments and weights returned by execution.

```blood
namespace example

pub fn identify(builder: proposal.PayloadBuilder, inputs: proposal.CandidateInputs,
                result: proposal.ResultFrame) -> proposal.CandidateId fails { proposal.Error } {
    proposal.CandidateId { payload: builder.id(), inputs: inputs.id()?, result: result.id()? }
}
```

Use `.encode()?`, `.encode_into(mut out)?` and `.decode(bytes)?` for inputs and result. For classes, add `limits` as the final argument, including for `classes.id(limits)?`. The `proposal.inputs_id_of`, `proposal.result_id_of` and `proposal.classes_id_of` functions validate the received frame and hash its exact bytes. `proposal.execution_profile_id(profile, execution_code_id)?` accepts a production v1 profile header and treats the remaining profile body as opaque. `CandidateId.to_bytes()` and `CandidateId.from_bytes(bytes)` convert the three 48-byte IDs to and from a 144-byte store key in payload, inputs, result order.

### Check received frames together

```blood
namespace example

pub fn check(value: [u8], payload: [u8], inputs: [u8], result: [u8], classes: [u8],
             limits: proposal.Limits) -> [u8; 48] fails { proposal.Error } {
    let envelope = proposal.ValueEnvelope.decode(value)?
    let frames = proposal.CandidateFrames { payload, inputs, result, classes }
    envelope.check_frames(frames, limits)?
    envelope.id()?
}
```

`frames.id(limits)?` checks all four frame layouts, input and result heights, transaction count, classes ID and payload commitment. `envelope.check_frames(frames, limits)?` also checks the 304-byte value envelope's height and three IDs. Use `proposal.value_id_of(value)?` for the envelope identity alone. Check the chain context, execution profile, transaction validity, reproduced execution and consensus decision separately. The codec has no access to that state.

`error.code()` gives a stable category for diagnostics, with `error.limit()` naming the exceeded limit when applicable.

Run `blood test consensus/proposal --release` from the SDK workspace. The tests check all 16 upstream v1 frame identities, the profile and value envelope IDs, frame linkage, exact lengths, typed and streamed round trips, stored rows, malformed words and tags, count bounds, rollback and byte mutations.
