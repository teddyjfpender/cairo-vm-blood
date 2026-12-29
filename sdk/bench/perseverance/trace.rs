//! Verification-only line driver for the upstream InnerMempool. See TRACE.md.
use crate::{
    inner::{
        limits::MempoolLimitReached, tx::ScoreFunction, InnerMempool, InnerMempoolConfig,
        TxInsertionError,
    },
    Result,
};
use mp_chain_config::MempoolFullPolicy;
use mp_convert::Felt;
use mp_transactions::{
    validated::{TxTimestamp, ValidatedTransaction},
    DeclareTransactionV3, DeployAccountTransactionV3, InvokeTransactionV3, L1HandlerTransaction,
};
use starknet_api::{
    core::{ContractAddress, Nonce},
    transaction::TransactionHash,
};
use std::{
    collections::HashMap,
    io::{self, BufRead, Write},
    time::Duration,
};

fn code(error: TxInsertionError) -> u8 {
    use MempoolLimitReached::*;
    use TxInsertionError::*;
    match error {
        DuplicateTxn => 1,
        NonceTooLow { .. } => 2,
        PendingDeclare => 3,
        TooOld { .. } => 4,
        NonceConflict => 5,
        MinTipBump { .. } => 6,
        Limit(MaxTransactions { .. }) => 7,
        Limit(MaxDeclareTransactions { .. }) => 8,
        Reserved => 9,
        Limit(MaxBytes { .. }) => 10,
        InvalidContractAddress => 11,
    }
}

fn transaction(
    id: u64,
    sender: u64,
    nonce: u64,
    tip: u64,
    arrived: u64,
    kind: u64,
) -> Result<ValidatedTransaction> {
    let sender_address = Felt::from(sender);
    let tx = match kind {
        0 => InvokeTransactionV3 {
            sender_address,
            nonce: nonce.into(),
            tip,
            ..Default::default()
        }
        .into(),
        1 => DeclareTransactionV3 {
            sender_address,
            nonce: nonce.into(),
            tip,
            ..Default::default()
        }
        .into(),
        2 => DeployAccountTransactionV3 {
            nonce: nonce.into(),
            tip,
            ..Default::default()
        }
        .into(),
        3 if tip == 0 => L1HandlerTransaction {
            contract_address: sender_address,
            nonce,
            ..Default::default()
        }
        .into(),
        _ => return Err("invalid transaction kind or nonzero handler tip".into()),
    };
    Ok(ValidatedTransaction {
        transaction: tx,
        paid_fee_on_l1: (kind == 3).then_some(0),
        contract_address: sender_address,
        arrived_at: TxTimestamp(arrived),
        declared_class: None,
        hash: id.into(),
        charge_fee: kind != 3,
    })
}

struct Trace {
    pool: InnerMempool,
    // Upstream assumes a validated hash can never be submitted for a different key.
    // Check the fixture precondition without making any admission decision here.
    keys: HashMap<u64, (u64, u64)>,
}

impl Trace {
    fn new(max_tx: u64, max_declare: u64, ttl: u64, order: u64) -> Result<Self> {
        if max_tx == 0 {
            return Err("MAX_TX must be positive".into());
        }
        let config = InnerMempoolConfig {
            score_function: match order {
                0 => ScoreFunction::Tip {
                    min_tip_bump: 0.125,
                },
                1 => ScoreFunction::Timestamp,
                _ => return Err("invalid admission order".into()),
            },
            full_policy: MempoolFullPolicy::RejectNew,
            max_transactions: max_tx.try_into()?,
            max_bytes: usize::MAX,
            max_declare_transactions: Some(max_declare.try_into()?),
            ttl: (ttl != 0).then(|| Duration::from_millis(ttl)),
        };
        Ok(Self {
            pool: InnerMempool::new(config),
            keys: HashMap::new(),
        })
    }

    fn apply(&mut self, fields: &[u64]) -> Result<(u8, Vec<Felt>)> {
        let pool = &mut self.pool;
        let mut removed = Vec::new();
        let mut status = 0;
        match *fields {
            [1, hash, sender, nonce, tip, arrived, kind, seed, now] => {
                let key = (sender, nonce);
                if *self.keys.entry(hash).or_insert(key) != key {
                    return Err("one hash was reused for a different sender or nonce".into());
                }
                let tx = transaction(hash, sender, nonce, tip, arrived, kind)?;
                if let Err(error) =
                    pool.insert_tx(TxTimestamp(now), tx, Nonce(seed.into()), &mut removed)
                {
                    status = code(error);
                }
            }
            [2, hash] => {
                pool.remove_transactions_by_hashes([TransactionHash(hash.into())], &mut removed)
            }
            [3, sender, nonce] => pool.observe_executed_nonce(
                &ContractAddress::from(sender),
                Nonce(nonce.into()),
                &mut removed,
            ),
            [4] => removed.extend(pool.pop_next_ready()),
            [5, now, budget] => {
                let mut expired = pool.ttl_expired(TxTimestamp(now));
                pool.remove_expired(&mut expired, budget.try_into()?, &mut removed);
            }
            [6, sender, nonce] => {
                let hit =
                    pool.get_transaction(&ContractAddress::from(sender), &Nonce(nonce.into()));
                return Ok((0, hit.into_iter().map(|tx| tx.hash).collect()));
            }
            _ => return Err("invalid trace command".into()),
        }
        Ok((status, removed.into_iter().map(|tx| tx.hash).collect()))
    }
}

pub fn run() -> Result<()> {
    let mut trace = None;
    let mut output = io::LineWriter::new(io::stdout().lock());
    for line in io::stdin().lock().lines() {
        let fields = line?
            .split_ascii_whitespace()
            .map(str::parse::<u64>)
            .collect::<std::result::Result<Vec<_>, _>>()?;
        let (status, hashes) = if let [0, max_tx, max_declare, ttl, order] = fields[..] {
            trace = Some(Trace::new(max_tx, max_declare, ttl, order)?);
            (0, Vec::new())
        } else {
            trace
                .as_mut()
                .ok_or("trace must start with reset")?
                .apply(&fields)?
        };
        let pool = &trace.as_ref().expect("reset checked").pool;
        write!(
            output,
            "{status} {} {} {} {}",
            pool.num_transactions(),
            pool.num_accounts(),
            pool.ready_accounts(),
            hashes.len()
        )?;
        for hash in hashes {
            let id = u64::try_from(hash).map_err(|_| "hash exceeds u64")?;
            write!(output, " {id}")?;
        }
        writeln!(output)?;
    }
    if trace.is_none() {
        return Err("empty trace".into());
    }
    output.flush()?;
    Ok(())
}
