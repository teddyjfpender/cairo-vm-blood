# Building a proposal

Start with a committed [admission pool](../guides/admission.md). Reserve an ordered list, prepare and execute each transaction, then publish the entries the block accepted. The application supplies the chain state, execution engine, consensus keys and publication transport.

| Package | Responsibility | Read next |
| --- | --- | --- |
| [`proposal`](proposal) | Canonical v1 transactions, class lists, inputs, results and candidate IDs | [Bind execution](proposal#bind-execution-and-result-frames) |
| [`proposal_prepare`](prepare) | Optional ordered transaction-ID computation on a worker pool | [Prepare a batch](prepare) |
| [`block_builder`](builder) | Execution tickets, byte and time limits, early publication, restarts and replay | [Finish a stream](builder#bind-the-final-stream-to-execution) |
| [`proposal_stream`](stream) | v2 wire messages, splitting and bounded out-of-order assembly | [Handle reordering](stream#handle-reordered-delivery) |

[Install the packages](stream#install-with-the-sdk) at one revision. The [Git consumer check](../bench/check_consensus.py) builds and runs the examples in a separate application.

## From the journal to the executor

This example handles a queue of prevalidated Invoke V3 transactions. `CandidateExecutor` is the application's service. Its implementation must execute against a single speculative state, roll back rejected changes and return `.LocalFault` if the whole attempt must be discarded. Include protocol reverts. The builder never publishes a pending offer.

```blood
namespace app

pub service CandidateExecutor {
    fn execute(ticket: block_builder.Ticket, row: starknet.StoredTransaction) -> block_builder.Outcome
}

pub fn build_invokes(mut pool: starknet.DurablePool, mut b: block_builder.Builder,
                     chain: starknet.Felt, height: u64, budget: u64)
    -> block_builder.Stop needs { CandidateExecutor }
    fails { starknet.JournalError, starknet.AdmissionError, starknet.AccountError, block_builder.Error } {
    let lease = pool.reserve_candidate(height, budget, budget)?
    defer pool.close_candidate(move lease)
    for i in 0u64..lease.len() {
        if b.poll(std.perf.now_ns())?.is_some() { break }
        let .Some(row) = pool.offer(lease, i)? else { fail starknet.AdmissionError.Missing }
        let .Invoke(tx) = row.payload else { fail starknet.AccountError.Rejected }
        let id = tx.hash(chain, false)?
        match b.offer(std.perf.now_ns(), .Pool(row.hash), id, .Stored(row, .None))? {
            .Execute(ticket) => b.resolve(ticket, CandidateExecutor.execute(ticket, row))?
            .Skipped(_) => {}
            .Stopped(_) => { break }
        }
    }
    b.seal()?
}
```

Use a unique builder ID and a monotonic nanosecond deadline. The lease is linear and closes on every exit. The stored rows remain in the journal until the canonical chain settles them. If the function fails, discard the attempt and its execution state. For a long-lived node, keep the lease open through any further work that still needs its reservation.

For mixed workloads, supply the original Sierra class on declarations and handle the L1 prefix before the pool. A host that already prepared and checked the ID against this exact row can reuse it. For decoded batches see [parallel preparation](prepare).

## Send and retain the same bytes

After a successful build, flush the tail. The following example delivers to a local receiver. A network sender should acknowledge only after successful transmission. If a write blocks, keep the delivery outstanding and retry it. For low latency, run the same loop during construction with the [driver's threshold and timer](builder#rebuild-or-replay-a-live-proposal).

```blood
namespace app

pub fn send_tail(mut b: block_builder.Builder, mut rx: proposal_stream.Receiver)
    fails { block_builder.Error, proposal_stream.StreamError } {
    let _ = b.flush(0)?
    while b.delivery()? is .Some(item) {
        rx.push(item.batch.index, item.batch.bytes)?
        let accepted = item.ticket
        b.retain_batch(accepted)?
    }
    rx.finish(b.stream_summary()?)?
}
```

The receiver now has a structurally complete payload. Before voting, check the execution profile, chain context and proposer, verify the authenticator and reproduce the actual state transition. Use [`finish_stream` and `check_stream`](builder#bind-the-final-stream-to-execution) to link the Init, payload, classes and execution result. A node that serves late subscribers can keep a [recording](builder#rebuild-or-replay-a-live-proposal) after releasing its build indexes.

See [measurement scope](../bench/proposal) for what the two-peer tests include and [continuous execution](../bench/proposal/EXECUTION.md) for the companion VM check.
