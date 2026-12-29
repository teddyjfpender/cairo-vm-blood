# Block builder

`block_builder` selects and encodes a candidate in execution order. It accepts [typed transactions](../proposal), validated [mempool rows](../../src/node/storage) and canonical entries. It writes directly into a single reusable payload and retains the included hashes and byte offsets. Use the [stream package](../stream) to publish committed entries early or split a sealed candidate.

## Offer one transaction

```blood
namespace app

pub fn offer_invoke(mut builder: block_builder.Builder, now: u64, reserved: starknet.Felt,
                    prepared: starknet.Felt, row: starknet.StoredTransaction)
    -> block_builder.Decision fails { block_builder.Error } {
    builder.offer(now, .Pool(reserved), prepared, .Stored(row, .None))?
}
```

Create a builder with `block_builder.Builder.new(writer_id, limits, deadline)?`. Use a distinct routing ID for each builder instance. Reuse an ID only after all delayed callbacks for its previous instance are impossible. Prefer `reset` between rounds. Pass the consensus codec limits and monotonic timestamps in the same units. The host supplies a validated transaction and its independently prepared hash. For a stored declaration, supply the original validated Sierra class as the second argument of `.Stored`.

1. Call `poll(now)?` before pulling work from an expensive source. End the loop on a stop reason. Submit consecutive L1 handlers first with `.Prefix`. A skipped handler ends that prefix. Start pool offers from a [candidate lease](../../guides/admission.md#select-transactions-for-a-proposal). Bound any speculative preparation ahead of execution.
2. On `.Execute(ticket)`, execute exactly that transaction against the host's candidate state. Return `resolve(ticket, outcome)?` before making another offer. Both success and a protocol-included revert use `.Included`. A rejected execution rolls back the staged bytes. Revert speculative state in the executor as well. `.BlockFull` ends the build. `.LocalFault` invalidates the entire candidate, including previously streamed progress.
3. On `.Skipped(reason)`, continue with later offers. An entry that cannot fit the remaining budget may be followed by a smaller one. A hash mismatch or duplicate is skipped. The builder refuses Invoke transactions with unverified proof facts in all three input forms. On `.Stopped(reason)`, stop pulling offers. `since(cursor)?` lends only complete, included entries starting at the given transaction index. Advance the cursor only after the downstream writer accepts them.
4. Call `seal()?` after the final decision. Borrow `bytes()?`, `payload_id()?` or `split()?`. Check the application result, class commitments, state root and consensus bindings separately. Release the lease and publish refusal feedback only if the build reached a valid root. `refused()?` retains up to the smaller of the transaction limit and 65,536 records. Check `omitted_refusals()?` for overflow. Never count a duplicate, a transient price or nonce rejection, a root-budget skip or a block-capacity stop as a permanent refusal.

Use `reset(deadline)?` between candidates to retain capacity. A stale ticket cannot resolve an offer in a new round. `with_capacity(writer_id, limits, deadline, count_hint, bytes_hint)?` accepts bounded initial capacities. The [guarded tests](builder_tests.blood) check publication boundaries, stale tickets, failures, cancellation and allocation-free reuse.

The [Perseverance reference](../../bench/proposal/reference) runs the upstream per-offer decision method with scripted outcomes. Neither the builder nor the benchmark supplies a consensus engine or executes Cairo.

## Stream without a second frame

Call `builder.flush(min_bytes)?` after resolving one or more offers. This freezes a range of the builder's own payload. It leaves room under the v2 batch ceiling for later commits. As soon as the candidate seals, flush once more to publish any remaining tail. The final flush ignores the threshold.

```blood
namespace app

pub fn forward_batches(mut b: block_builder.Builder, mut rx: proposal_stream.Receiver)
    fails { block_builder.Error, proposal_stream.StreamError } {
    while b.delivery()? is .Some(item) {
        rx.push(item.batch.index, item.batch.bytes)?
        let ticket = item.ticket
        b.acknowledge(ticket)?
    }
}
```

For a transport, use the same loop and acknowledge only after the write succeeds. While a batch is pending, the builder accepts additional transactions. A second flush reports `.Busy` until the outstanding batches are acknowledged. Each retry lends the same content. A ticket is bound to the builder ID, round and batch. After a reset, use a new stream identity and discard any prior partial result. `stream_summary()?` becomes available once the candidate is sealed and all committed bytes have been acknowledged.

## Bind the final stream to execution

Use the same stream position and exact input bytes sent in Init. Once the local executor has produced its canonical result and class frames, finish the stream. This requires a sealed builder and a completely acknowledged payload.

```blood
namespace app

pub fn close_proposal(b: block_builder.Builder, position: proposal_stream.StreamId,
                      inputs: [u8], result: [u8], classes: [u8]) -> block_builder.Closing
    fails { block_builder.Error, proposal.Error, proposal_stream.StreamError } {
    let frames = proposal.ExecutionFrames { inputs, result, classes }
    b.finish_stream(position, frames)?
}
```

The close checks the stream height, execution inputs, fee charging, result height, transaction count, class identity and payload commitment. It hashes the builder's canonical bytes directly. The fixed-size result retains the stream position, delivery summary and candidate ID. This lets the host reset the builder and retry the same Fin without retaining the old payload.

Use `closing.envelope(genesis, parent, manifest)` to build the value under the host's expected context. Authenticate using your consensus protocol. Supply the 64-byte authenticator to `closing.write_fin(authenticator, mut bytes)?`. Send it, then use `closing.write_end(mut bytes)?` in a fresh or cleared message buffer.

On receipt, wait for a complete stream. Validate the incoming payload with `proposal.inspect_candidate` before execution. With the locally reproduced result and classes, call the following function.

```blood
namespace app

pub fn match_execution(rx: proposal_stream.Assembler, result: [u8], classes: [u8],
                       limits: proposal.Limits) -> proposal.CandidateId
    fails { proposal.Error, proposal_stream.StreamError } {
    block_builder.check_stream(rx, result, classes, limits)?
}
```

This compares all 144 bytes of the advertised ID against the actual Init, received payload and local execution frames. Separately check the proposer, authenticator, network, profile, parent, value and consensus decision. [Guarded tests](closing_tests.blood) exercise the full exchange and enforce zero heap allocations for both linkage calls.
