//! Drive the node's parallel per-offer decision with already prepared transactions.
//! The only execution is a deterministic outcome schedule. No VM is started.

use crate::{Run, convert, payload, reserve};
use candidate_value::{self as cv, Frame};
use consensus_profile::MAX_PAYLOAD_BYTES;
use mp_convert::Felt;
use mp_transactions::validated::{TxTimestamp, ValidatedTransaction};
use std::{
    hint::black_box,
    sync::Arc,
    time::{Duration, Instant},
};

#[allow(dead_code)] // No wall-clock tick during deterministic publication.
#[path = "publication.rs"]
mod publication;
#[path = "replay.rs"]
pub(super) mod replay;

#[allow(dead_code, unexpected_cfgs)]
mod executable {
    use blockifier::{
        bouncer::BouncerWeights,
        transaction::{
            account_transaction::{AccountTransaction, ExecutionFlags},
            transaction_execution::Transaction,
        },
    };
    use mp_chain_config::StarknetVersion;
    use mp_class::{ConvertedClass, SierraConvertedClass, verified::VerifiedSierra};
    use mp_convert::{Felt, ToFelt};
    use starknet_api::{
        contract_class::{
            ClassInfo as ApiClassInfo, ContractClass as ApiContractClass,
            compiled_class_hash::{HashVersion, HashableCompiledClass},
        },
        executable_transaction::{
            AccountTransaction as ApiAccountTransaction,
            DeclareTransaction as ApiDeclareTransaction,
        },
        transaction::TransactionVersion,
    };
    include!("executable.rs");
}

use executable::{CandidateExecutionError, CandidateTx, RejectionCause, TxOutcome};

/// Only the codec is read by the ready-offer path.
struct LocalProfile {
    codec: cv::Limits,
}

struct Prepared {
    tx: CandidateTx,
    hash: Felt,
}

fn validated(index: usize, tx: &cv::Transaction) -> crate::Result<ValidatedTransaction> {
    let cv::Transaction::InvokeV3(invoke) = tx else {
        return Err("expected an invoke fixture".into());
    };
    let hash = Felt::from(index as u64 + 1);
    Ok(ValidatedTransaction {
        transaction: convert::to_node(tx).ok_or("cannot prepare invoke")?,
        paid_fee_on_l1: None,
        contract_address: convert::felt(invoke.sender_address),
        arrived_at: TxTimestamp(index as u64 + 1),
        declared_class: None,
        hash,
        charge_fee: true,
    })
}

fn prepare(validated: ValidatedTransaction) -> crate::Result<Prepared> {
    let hash = validated.hash;
    let (blockifier, _, _) = validated.into_blockifier_for_sequencing()?;
    let tx = CandidateTx::verified(blockifier, None)?;
    if tx.hash() != hash || !tx.is_allowed() {
        return Err("unexpected executable transaction".into());
    }
    Ok(Prepared { tx, hash })
}

mod proof_facts {
    use super::cv;
    include!("proof_facts.rs");
}

#[allow(dead_code, unexpected_cfgs)]
mod decision {
    use super::ValidatedTransaction;
    use super::{
        CandidateExecutionError, CandidateTx, LocalProfile, Prepared, RejectionCause, TxOutcome, cv,
    };
    use blockifier::{
        bouncer::BouncerWeights, transaction::transaction_execution::Transaction as BTransaction,
    };
    use candidate_value::DecodeError;
    use mp_convert::Felt;
    use std::{collections::HashSet, time::Instant};
    use tokio::sync::mpsc;

    // Optional scheduler handles are always None. A ready offer never needs
    // serial preparation. Treat a request for it as a hard benchmark error.
    pub(super) struct Combined;
    pub(super) struct PrevalidationThreads;

    #[derive(Debug, thiserror::Error)]
    pub(super) enum CandidateError {
        #[error(transparent)]
        PeerInvalid(PeerInvalid),
        #[error(transparent)]
        Execution(CandidateExecutionError),
        #[error("unexpected serial preparation at index {0}")]
        NotPrepared(u32),
    }

    fn execution_error(error: CandidateExecutionError) -> CandidateError {
        CandidateError::Execution(error)
    }

    mod compile {
        use super::{CandidateError, Felt, HashSet, LocalProfile, Prepared, cv};

        pub(super) fn prepare_offered(
            _: &cv::Transaction,
            index: u32,
            _: &LocalProfile,
            _: &HashSet<Felt>,
        ) -> Result<Prepared, CandidateError> {
            Err(CandidateError::NotPrepared(index))
        }
    }

    include!("decision.rs");
}

use decision::{BuildClose, ExecuteOffer, Fill, Ready};

struct Script {
    index: usize,
    count: usize,
    mixed: bool,
}

impl ExecuteOffer for Script {
    fn execute(&mut self, _tx: &CandidateTx) -> Result<TxOutcome, CandidateExecutionError> {
        if !self.mixed {
            return Ok(TxOutcome::Included);
        }
        if self.index == self.count - self.count / 8 {
            return Ok(TxOutcome::BlockFull);
        }
        Ok(match self.index % 8 {
            2 => TxOutcome::Rejected {
                reason: "nonce".into(),
                cause: RejectionCause::Nonce,
            },
            5 => TxOutcome::Rejected {
                reason: "transaction".into(),
                cause: RejectionCause::Transaction,
            },
            _ => TxOutcome::Included,
        })
    }
}

pub fn run(
    run: Run,
    count: usize,
    words: usize,
    cap: Option<u64>,
    mixed: bool,
) -> crate::Result<()> {
    let cap = cap.unwrap_or(MAX_PAYLOAD_BYTES);
    if !(cv::PAYLOAD_HEADER_BYTES as u64..=MAX_PAYLOAD_BYTES).contains(&cap) {
        return Err("CAP must be in 19..=5767168".into());
    }
    let profile = LocalProfile {
        codec: cv::Limits::v1(
            payload::LIMITS.max_transactions(),
            cap,
            payload::LIMITS.max_class_bytes() as u64,
        ),
    };
    let offered = payload::fixture(count, words, mixed)?.transactions;
    let prepared = offered
        .iter()
        .enumerate()
        .map(|(i, tx)| prepare(validated(i, tx)?))
        .collect::<crate::Result<Vec<_>>>()?;
    ordered(run, &profile, &offered, &prepared, Ordered::Fill { mixed })
}

enum Ordered {
    Fill { mixed: bool },
    Replay,
}

fn ordered(
    run: Run,
    profile: &LocalProfile,
    offered: &[cv::Transaction],
    prepared: &[Prepared],
    mode: Ordered,
) -> crate::Result<()> {
    let count = offered.len();
    let mixed = matches!(mode, Ordered::Fill { mixed: true });
    let deadline = Instant::now() + Duration::from_secs(3600);

    run.measure(|out| {
        let mut fill = Fill::new(
            profile,
            cv::CandidatePayload::default(),
            cv::PAYLOAD_HEADER_BYTES,
        );
        let mut executor = Script {
            index: 0,
            count,
            mixed,
        };
        let mut prefix_open = true;
        for (index, (tx, item)) in black_box(offered)
            .iter()
            .zip(black_box(prepared))
            .enumerate()
        {
            executor.index = index;
            let offer = (Some(item.hash), Some(tx.clone()));
            let ready = Ready {
                tx: &item.tx,
                hash: item.hash,
            };
            match fill.step(
                offer,
                Some(ready),
                &mut executor,
                deadline,
                &mut prefix_open,
            )? {
                None => {}
                Some(BuildClose::Bouncer) => break,
                Some(_) => return Err("unexpected early close".into()),
            }
        }
        black_box(&fill);
        if out.is_some() {
            if fill.included.len() != fill.payload.transactions.len() {
                return Err("mismatched included count".into());
            }
            // Every included executable must correspond to the next accepted
            // input, in the same order as its encoded transaction.
            let mut inputs = offered.iter().zip(prepared);
            for (tx, executable) in fill.payload.transactions.iter().zip(&fill.included) {
                let (_, item) = inputs
                    .find(|(candidate, _)| *candidate == tx)
                    .ok_or("payload is not an ordered subsequence")?;
                let id = blockifier::transaction::transaction_execution::Transaction::tx_hash(
                    executable,
                );
                if id.0 != item.hash {
                    return Err("wrong included executable".into());
                }
            }
        }
        if matches!(mode, Ordered::Replay) {
            if fill.included.len() != count {
                return Err("archive transaction skipped".into());
            }
            return payload::package(&fill.payload, true, out);
        }
        let frame = fill.payload.encode(&profile.codec)?;
        if let Some(writer) = out {
            writer.write_all(&frame)?;
        }
        Ok(black_box(&frame).len() as u64)
    })
}

/// The end-to-end in-memory path from a populated candidate pool to a
/// split or incrementally published payload. Executables are indexed by arrival.
pub fn propose<const PUBLISH: bool>(run: Run, count: usize, words: usize) -> crate::Result<()> {
    let profile = LocalProfile {
        codec: payload::LIMITS,
    };
    let offered = payload::fixture_rows(count, words, false)?;
    let mut prepared = Vec::with_capacity(count);
    let pool = reserve::prefill(
        count.min(1024),
        offered.enumerate().map(|(i, tx)| {
            let row = validated(i, &tx)?;
            prepared.push(prepare(row.clone())?);
            Ok(Arc::new(row))
        }),
    )?;
    let deadline = Instant::now() + Duration::from_secs(3600);
    reserve::measure(run, pool, count, |borrowed, out| {
        let rows = reserve::owned(borrowed);
        let mut fill = Fill::new(
            &profile,
            cv::CandidatePayload::default(),
            cv::PAYLOAD_HEADER_BYTES,
        );
        let mut publication = if PUBLISH {
            let (progress, stream) = publication::Publication::start();
            fill = fill.with_progress(Some(progress));
            Some(stream)
        } else {
            None
        };
        let mut executor = Script {
            index: 0,
            count,
            mixed: false,
        };
        let mut prefix_open = true;
        for row in black_box(&rows) {
            let index = row.arrived_at.0 as usize - 1;
            let item = &prepared[index];
            let (hash, tx) = decision::convert_offer(row);
            let ready = Ready {
                tx: &item.tx,
                hash: item.hash,
            };
            if fill
                .step(
                    (Some(hash), tx),
                    Some(ready),
                    &mut executor,
                    deadline,
                    &mut prefix_open,
                )?
                .is_some()
            {
                return Err("unexpected early close".into());
            }
            if let Some(stream) = &mut publication {
                stream.committed()?;
            }
        }
        if fill.included.len() != count || fill.payload.transactions.len() != count {
            return Err("proposer failed to include every offer".into());
        }
        if out.is_some() {
            for (row, tx) in rows.iter().zip(&fill.included) {
                let id = blockifier::transaction::transaction_execution::Transaction::tx_hash(tx);
                if id.0 != row.hash {
                    return Err("executable differs from reservation".into());
                }
            }
        }
        black_box(&fill);
        if let Some(stream) = publication {
            let frame = fill.payload.encode(&profile.codec)?;
            stream.finish(&frame, out)
        } else {
            payload::package(&fill.payload, true, out)
        }
    })
}
