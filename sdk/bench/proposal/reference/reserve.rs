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
    let inputs = (0..n).map(|i| Ok(fixture(i as u64, accounts as u64)));
    let pool = prefill(accounts, inputs)?;
    measure(run, pool, budget, |borrowed, out| {
        if copy {
            let owned = owned(borrowed);
            observe(black_box(&owned).iter(), out)
        } else {
            observe(black_box(&borrowed).iter().map(Arc::as_ref), out)
        }
    })
}

/// The owned conversion from CandidateReservations::select. Shared handles
/// are released before the caller handles the resulting transactions.
pub(super) fn owned(borrowed: Vec<Arc<ValidatedTransaction>>) -> Vec<ValidatedTransaction> {
    borrowed
        .iter()
        .map(|tx| ValidatedTransaction::clone(tx))
        .collect()
}

pub(super) fn prefill(
    accounts: usize,
    rows: impl ExactSizeIterator<Item = Result<Arc<ValidatedTransaction>>>,
) -> Result<InnerMempool> {
    let n = rows.len();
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
    for tx in rows {
        pool.insert_tx(now, tx?, Nonce(Felt::ZERO), &mut removed)?;
    }
    if pool.num_transactions() != n || pool.ready_accounts() != accounts || !removed.is_empty() {
        return Err("unexpected pool contents".into());
    }

    Ok(pool)
}

pub(super) fn measure(
    run: Run,
    mut pool: InnerMempool,
    budget: usize,
    mut consume: impl FnMut(Vec<Arc<ValidatedTransaction>>, Option<&mut dyn Write>) -> Result<u64>,
) -> Result<()> {
    let (n, accounts) = (pool.num_transactions(), pool.ready_accounts());
    run.measure(|out| {
        let pool = black_box(&mut pool);
        let owner = pool.open_reservation_owner(0);
        let borrowed = pool.borrow_on_branch(owner, budget, budget, true, &());
        if borrowed.len() != n.min(budget) {
            return Err("unexpected reservation count".into());
        }
        let result = consume(borrowed, out);
        if !pool.close_reservation_owner(owner) {
            return Err("failed to close owner".into());
        }
        result
    })?;
    if pool.num_transactions() != n
        || pool.ready_accounts() != accounts
        || pool.reservation_owners() != 0
    {
        return Err("reservation changed the pool".into());
    }
    Ok(())
}
