//! Prepare an ordered V1 archive payload before running the same per-offer
//! decision as the synthetic fixtures. The original order is authoritative.
use super::{LocalProfile, Ordered, Prepared, convert, ordered, prepare, proof_facts};
use crate::{Result, Run, payload};
use candidate_value::{self as cv, Frame};
use mp_chain_config::StarknetVersion;
use mp_convert::Felt;
use mp_transactions::{
    Transaction,
    validated::{TxTimestamp, ValidatedTransaction},
};
use std::{
    collections::HashSet,
    io::{self, Write},
};

include!("provable.rs");

fn candidate(tx: &cv::Transaction) -> Result<Prepared> {
    if !matches!(
        tx,
        cv::Transaction::InvokeV3(_) | cv::Transaction::DeployAccountV3(_)
    ) || !provable(tx)
        || proof_facts::carries(tx)
    {
        return Err("expected a supported V3 invoke or account deployment".into());
    }
    let node = convert::to_node(tx).ok_or("cannot convert archive transaction")?;
    let chain = Felt::from_bytes_be_slice(b"SN_MAIN");
    let hash = node.compute_hash(chain, StarknetVersion::V0_14_4, false);
    let contract_address = match &node {
        Transaction::Invoke(invoke) => *invoke.sender_address(),
        Transaction::DeployAccount(deploy) => deploy.calculate_contract_address(),
        _ => return Err("unexpected converted transaction".into()),
    };
    prepare(ValidatedTransaction {
        transaction: node,
        paid_fee_on_l1: None,
        contract_address,
        arrived_at: TxTimestamp::UNIX_EPOCH,
        declared_class: None,
        hash,
        charge_fee: true,
    })
}

fn inputs() -> Result<(Vec<cv::Transaction>, Vec<Prepared>)> {
    let frame = payload::read_input(payload::LIMITS.max_payload_bytes())?;
    let offered = cv::CandidatePayload::decode(&frame, &payload::LIMITS)?.transactions;
    drop(frame);
    let mut hashes = HashSet::with_capacity(offered.len());
    let mut prepared = Vec::with_capacity(offered.len());
    for tx in &offered {
        let item = candidate(tx)?;
        if !hashes.insert(item.hash) {
            return Err("repeated archive transaction".into());
        }
        prepared.push(item);
    }
    Ok((offered, prepared))
}

pub fn ids() -> Result<()> {
    let (_, prepared) = inputs()?;
    let mut out = io::BufWriter::new(io::stdout().lock());
    for item in prepared {
        out.write_all(&item.hash.to_bytes_be())?;
    }
    out.flush()?;
    Ok(())
}

pub fn measure(run: Run) -> Result<()> {
    let (offered, prepared) = inputs()?;
    let profile = LocalProfile {
        codec: payload::LIMITS,
    };
    ordered(run, &profile, &offered, &prepared, Ordered::Replay)
}
