//! Untimed comparison against the pinned relay item codec and transaction IDs.
#![forbid(unsafe_code)]

// Keep the private mc-tx-relay module's import of the submit types intact.
extern crate self as mc_submit_tx;
include!("aliases.rs");
mod item;

use mp_chain_config::StarknetVersion;
use mp_class::verified::HashedSierra;
use mp_convert::Felt;
use mp_rpc::{v0_10_2, v0_9_0};
use mp_transactions::TransactionWithHash;
use std::{
    env,
    error::Error,
    io::{self, Read, Write},
    sync::Arc,
};
use tx_gossip_profile::{Item, TxKind, MAX_ITEM_BYTES};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
const USAGE: &str =
    "usage: perseverance-port-check canonical|candidate invoke|deploy|declare < item.json";

// Same hashing entry points as mc-submit-tx::identity::identify. No state,
// class compilation or validation. The hash memo ticket is never redeemed.
fn candidate(value: WireItem) -> Result<Felt> {
    let chain = Felt::from_bytes_be_slice(b"SN_MAIN");
    let version = StarknetVersion::V0_14_4;
    let (tx, _ticket) = match value {
        WireItem::Invoke(tx @ wire::InvokeItem::V3(_)) => {
            TransactionWithHash::from_broadcasted_v0_10_2_with_ticket(
                v0_10_2::BroadcastedTxn::Invoke(tx),
                chain,
                version,
                None,
            )?
        }
        WireItem::DeployAccount(tx @ wire::DeployAccountItem::V3(_)) => {
            TransactionWithHash::from_broadcasted_v0_9_with_ticket(
                v0_9_0::BroadcastedTxn::DeployAccount(tx),
                chain,
                version,
                None,
            )?
        }
        WireItem::Declare(tx) => {
            let wire::DeclareItem::V3(declare) = &tx else {
                return Err("expected a non-query V3 declaration".into());
            };
            let class = HashedSierra::new(Arc::new(declare.contract_class.clone().into()))?;
            TransactionWithHash::from_broadcasted_v0_9_with_ticket(
                v0_9_0::BroadcastedTxn::Declare(tx),
                chain,
                version,
                Some(class.class_hash()),
            )?
        }
        _ => return Err("expected a non-query V3 transaction".into()),
    };
    Ok(tx.hash)
}

fn main() -> Result<()> {
    let args = env::args().skip(1).collect::<Vec<_>>();
    let [mode, kind] = &args[..] else {
        return Err(USAGE.into());
    };
    let kind = match kind.as_str() {
        "invoke" => TxKind::Invoke,
        "declare" => TxKind::Declare,
        "deploy" => TxKind::DeployAccount,
        _ => return Err(USAGE.into()),
    };

    let mut raw = Vec::new();
    io::stdin()
        .lock()
        .take(MAX_ITEM_BYTES as u64 + 1)
        .read_to_end(&mut raw)?;
    let value = item::decode_item(&Item::new(kind, raw)?)?;
    match mode.as_str() {
        "canonical" => {
            let encoded = item::encode_item(&value)?;
            if encoded.kind() != kind || item::decode_item(&encoded)? != value {
                return Err("typed item changed after serialization".into());
            }
            io::stdout().lock().write_all(encoded.payload())?;
        }
        "candidate" => println!("{}", candidate(value)?.to_hex_string()),
        _ => return Err(USAGE.into()),
    }
    Ok(())
}
