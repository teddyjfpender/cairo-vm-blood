//! Drive the in-memory pool directly, without a node, database, validation or notifications.
use crate::{
    inner::{tx::ScoreFunction, InnerMempool, InnerMempoolConfig, TxInsertionError},
    Result, Run,
};
use mp_chain_config::MempoolFullPolicy;
use mp_convert::Felt;
use mp_transactions::{
    validated::{TxTimestamp, ValidatedTransaction},
    InvokeTransactionV3,
};
use starknet_api::core::{ContractAddress, Nonce};
use std::{hint::black_box, sync::Arc};

fn fixture(i: u64, accounts: u64) -> Arc<ValidatedTransaction> {
    let contract_address = Felt::from(i % accounts + 1);
    Arc::new(ValidatedTransaction {
        transaction: InvokeTransactionV3 {
            sender_address: contract_address,
            nonce: Felt::from(i / accounts),
            tip: (i * 73 + 19) % 251,
            resource_bounds: mp_transactions::ResourceBoundsMapping {
                l1_data_gas: Some(Default::default()),
                ..Default::default()
            },
            ..Default::default()
        }
        .into(),
        paid_fee_on_l1: None,
        contract_address,
        arrived_at: TxTimestamp(i + 1),
        declared_class: None,
        hash: Felt::from(i + 1),
        charge_fee: true,
    })
}

pub fn run(run: Run, accounts: usize, depth: usize, gaps: bool) -> Result<()> {
    let n = accounts
        .checked_mul(depth)
        .filter(|&n| (1..=1_048_576).contains(&n))
        .ok_or("ACCOUNTS * DEPTH must be in 1..=1048576")?;
    let mut input = (0..n)
        .map(|i| fixture(i as u64, accounts as u64))
        .collect::<Vec<_>>();
    if gaps {
        input.reverse();
    }
    let config = InnerMempoolConfig {
        score_function: ScoreFunction::Tip {
            min_tip_bump: 0.125,
        },
        full_policy: MempoolFullPolicy::RejectNew,
        max_transactions: n,
        max_bytes: usize::MAX,
        max_declare_transactions: None,
        ttl: None,
    };
    let now = TxTimestamp(n as u64);
    run.measure(|out| {
        let mut pool = InnerMempool::new(config.clone());
        let mut removed = Vec::new();
        for tx in black_box(&input) {
            pool.insert_tx(now, Arc::clone(tx), Nonce(Felt::ZERO), &mut removed)?;
            if gaps {
                let duplicate =
                    pool.insert_tx(now, Arc::clone(tx), Nonce(Felt::ZERO), &mut removed);
                if !matches!(duplicate, Err(TxInsertionError::DuplicateTxn)) {
                    return Err("unexpected duplicate verdict".into());
                }
            }
        }

        if pool.num_transactions() != n || pool.ready_accounts() != accounts {
            return Err("wrong number of transactions or ready accounts".into());
        }
        let mut sum = 0;
        while let Some(tx) = pool.pop_next_ready() {
            let address = ContractAddress::try_from(tx.contract_address)?;
            let next = Nonce(tx.transaction.nonce() + Felt::ONE);
            pool.update_account_nonce(&address, &next, &mut removed);
            sum += tx.arrived_at.0;
            if run.verify {
                out.write_all(&tx.arrived_at.0.to_le_bytes())?;
            }
        }
        if !pool.is_empty() || !removed.is_empty() {
            return Err("pool failed to drain cleanly".into());
        }
        Ok(sum)
    })
}
