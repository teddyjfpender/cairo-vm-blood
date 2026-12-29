# Prepare transaction IDs in parallel

Install `proposal_prepare` alongside [the candidate codec](../proposal) using the [package guide](../stream#install-with-the-sdk). Grant `.Scheduler` to this optional dependency and the app.

Use `transaction_hashes` on a bounded slice of decoded transactions. Each result occupies the same position as its input, even if a declaration fails the class hash check. The output slice must have exactly the input length. Reuse it between batches. Workers borrow the original transactions and write disjoint ranges.

```blood
namespace app

pub fn prepare_ids(txs: [proposal.Transaction], chain: starknet.Felt,
                   workers: u64, mut slots: [proposal_prepare.HashResult])
    needs { std.tasks.Tasks } fails { starknet.AccountError } {
    proposal_prepare.transaction_hashes(txs, chain, workers, mut slots)?
}
```

Pass a vector initialized with `Vec.filled<proposal_prepare.HashResult>(txs.len(), .Invalid(.Rejected))`. At the application entry point, grant `.Scheduler` and use `provide { std.tasks.PoolTasks } { ... }`. Other SDK clients need no scheduler grant. Zero or one worker selects the inline path. For larger batches, start with a limit near the number of available performance cores. The runtime may schedule fewer workers. Each result is `.Ready(id)` or `.Invalid(error)`. Verify ready IDs against the corresponding reservations. A matching hash does not establish authorization or execution validity.
