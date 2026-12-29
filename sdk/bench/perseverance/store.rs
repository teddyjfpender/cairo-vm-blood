//! The same hash key, transaction value and codec as mc-db's mempool column.
use crate::{Result as PeerResult, Run};
use bincode::Options;
use mp_convert::Felt;
use mp_transactions::{
    validated::{TxTimestamp, ValidatedTransaction},
    InvokeTransactionV3, ResourceBounds, ResourceBoundsMapping,
};
use std::hint::black_box;

// build.py extracts these private functions verbatim from mc-db.
include!("codec.rs");

#[path = "rows.rs"]
pub mod rows;

fn fixture(words: usize, tip: u64) -> ValidatedTransaction {
    let contract_address = Felt::from_bytes_be(&[1; 32]);
    let bound = ResourceBounds {
        max_amount: 100,
        max_price_per_unit: 1000,
    };
    let calldata = (0..words as u64)
        .map(|i| {
            let mut bytes = [if i % 2 == 0 { 0 } else { 5 }; 32];
            bytes[24..].copy_from_slice(&i.to_be_bytes());
            Felt::from_bytes_be(&bytes)
        })
        .collect::<Vec<_>>();
    ValidatedTransaction {
        transaction: InvokeTransactionV3 {
            sender_address: contract_address,
            calldata: calldata.into(),
            signature: vec![Felt::from_bytes_be(&[3; 32]), Felt::from_bytes_be(&[4; 32])].into(),
            nonce: Felt::from(7u8),
            resource_bounds: ResourceBoundsMapping {
                l1_gas: bound.clone(),
                l2_gas: bound.clone(),
                l1_data_gas: Some(bound),
            },
            tip,
            ..Default::default()
        }
        .into(),
        paid_fee_on_l1: None,
        contract_address,
        arrived_at: TxTimestamp(1_700_000_000_000),
        declared_class: None,
        hash: Felt::from_bytes_be(&[2; 32]),
        charge_fee: true,
    }
}

fn encode(tx: &ValidatedTransaction) -> PeerResult<(Vec<u8>, Vec<u8>)> {
    Ok((serialize(&tx.hash)?, serialize(&tx)?))
}

pub fn run(run: Run, words: usize, tip: u64, restore: bool) -> PeerResult<()> {
    if words > 1_048_576 {
        return Err("WORDS exceeds 1048576".into());
    }
    let tx = fixture(words, tip);
    if restore {
        let (key, value) = encode(&tx)?;
        run.measure(|out| {
            let hash = black_box(deserialize::<Felt>(black_box(&key))?);
            let decoded = black_box(deserialize::<ValidatedTransaction>(black_box(&value))?);
            if run.verify {
                if hash != decoded.hash || decoded != tx {
                    return Err("decoded row does not match the fixture".into());
                }
                out.write_all(&serialize(&hash)?)?;
                out.write_all(&serialize(&decoded)?)?;
            }
            Ok((key.len() + value.len()) as u64)
        })
    } else {
        run.measure(|out| {
            let (key, value) = black_box(encode(black_box(&tx))?);
            if run.verify {
                out.write_all(&key)?;
                out.write_all(&value)?;
            }
            Ok((key.len() + value.len()) as u64)
        })
    }
}
