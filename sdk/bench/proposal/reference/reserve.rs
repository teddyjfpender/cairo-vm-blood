//! Candidate reservations over a prefilled pool, following candidate/set.rs.
use crate::{
    Result, Run,
    inner::{InnerMempool, InnerMempoolConfig, tx::ScoreFunction},
};
use mp_chain_config::MempoolFullPolicy;
use mp_convert::Felt;
use mp_transactions::{
    InvokeTransactionV3,
    validated::{TxTimestamp, ValidatedTransaction},
};
use starknet_api::core::Nonce;
use std::{hint::black_box, io::Write, sync::Arc};

include!("fixture.rs");

const MAX_N: usize = 1 << 20;

fn observe<'a>(
    batch: impl Iterator<Item = &'a ValidatedTransaction>,
    mut out: Option<&mut dyn Write>,
) -> Result<u64> {
    let mut sum = 0;
    for tx in batch {
        sum += tx.arrived_at.0;
        if let Some(writer) = &mut out {
            writer.write_all(&tx.arrived_at.0.to_le_bytes())?;
        }
    }
    Ok(sum)
}

pub fn run(
    run: Run,
    accounts: usize,
    depth: usize,
    budget: Option<usize>,
    copy: bool,
) -> Result<()> {
    let n = accounts
        .checked_mul(depth)
        .filter(|&n| (1..=MAX_N).contains(&n))
        .ok_or("ACCOUNTS * DEPTH must be in 1..=1048576")?;
    let budget = budget.unwrap_or(n);
    if budget > MAX_N {
        return Err("BUDGET exceeds 1048576".into());
    }
    let mut pool = InnerMempool::new(InnerMempoolConfig {
        score_function: ScoreFunction::Tip {
            min_tip_bump: 0.125,
        },
        full_policy: MempoolFullPolicy::RejectNew,
        max_transactions: n,
        max_bytes: usize::MAX,
        max_declare_transactions: None,
        ttl: None,
    });
    let now = TxTimestamp(n as u64);
    let mut removed = Vec::new();
    for i in 0..n {
        pool.insert_tx(
            now,
            fixture(i as u64, accounts as u64),
            Nonce(Felt::ZERO),
            &mut removed,
        )?;
    }
    if pool.num_transactions() != n || pool.ready_accounts() != accounts || !removed.is_empty() {
        return Err("unexpected pool contents".into());
    }

    run.measure(|out| {
        let pool = black_box(&mut pool);
        let owner = pool.open_reservation_owner(0);
        let borrowed = pool.borrow_on_branch(owner, budget, budget, true, &());
        if borrowed.len() != n.min(budget) {
            return Err("unexpected reservation count".into());
        }
        let sum = if copy {
            // Same owned result conversion as CandidateReservations::select.
            let owned: Vec<_> = borrowed
                .iter()
                .map(|tx| ValidatedTransaction::clone(tx))
                .collect();
            drop(borrowed);
            observe(black_box(&owned).iter(), out)?
        } else {
            observe(black_box(&borrowed).iter().map(Arc::as_ref), out)?
        };
        if !pool.close_reservation_owner(owner) {
            return Err("failed to close owner".into());
        }
        Ok(sum)
    })?;
    if pool.num_transactions() != n
        || pool.ready_accounts() != accounts
        || pool.reservation_owners() != 0
    {
        return Err("reservation changed the pool".into());
    }
    Ok(())
}
