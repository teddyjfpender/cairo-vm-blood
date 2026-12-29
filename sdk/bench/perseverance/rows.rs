//! Untimed, structurally valid mc-db row fixtures. No transaction execution.
use super::{deserialize, encode};
use crate::Result;
use mp_class::{
    CompiledSierra, ConvertedClass, EntryPointsByType, FlattenedSierraClass, SierraClassInfo,
    SierraConvertedClass, SierraEntryPoint,
};
use mp_convert::Felt;
use mp_transactions::{
    validated::{TxTimestamp, ValidatedTransaction},
    DataAvailabilityMode::{L1, L2},
    DeclareTransactionV3, DeployAccountTransactionV3, InvokeTransactionV3, L1HandlerTransaction,
    ResourceBounds, ResourceBoundsMapping, Transaction,
};
use std::io::{self, Write};

// Exercise the actual nested serializer for converted classes. These tiny
// synthetic program and CASM fields are only intended for codec checks.
fn converted(seed: u64, class_hash: Felt, compiled_hash: Felt) -> ConvertedClass {
    let class = FlattenedSierraClass {
        sierra_program: vec![Felt::ZERO, seed.into(), compiled_hash],
        contract_class_version: "0.1.0".into(),
        entry_points_by_type: EntryPointsByType {
            constructor: vec![],
            external: vec![SierraEntryPoint {
                selector: 123u64.into(),
                function_idx: seed,
            }],
            l1_handler: vec![],
        },
        abi: "[]".into(),
    };
    ConvertedClass::Sierra(SierraConvertedClass {
        class_hash,
        info: SierraClassInfo {
            contract_class: class.into(),
            compiled_class_hash: (seed & 1 == 0).then_some(compiled_hash),
            compiled_class_hash_v2: (seed & 1 != 0).then_some(compiled_hash),
        },
        compiled: CompiledSierra(format!(r#"{{"bytecode":["0x{seed:x}"]}}"#)).into(),
    })
}

fn fixture(kind: &str, seed: u64) -> Result<ValidatedTransaction> {
    let wide = Felt::from_bytes_be(&std::array::from_fn(|i| i as u8 + 1));
    let contract_address = Felt::from(0x1234u64);
    let nonce = Felt::from(seed);
    let class_hash = Felt::from(0x3456u64);
    let signature = if seed % 3 == 0 {
        vec![]
    } else {
        vec![wide, (seed ^ 0xab).into()]
    };
    let length: u64 = [0, 3, 250, 251][seed as usize % 4];
    let calldata = (0..length)
        .map(|i| if i % 7 == 0 { wide } else { i.into() })
        .collect::<Vec<_>>();
    let resource_bounds = ResourceBoundsMapping {
        l1_gas: ResourceBounds {
            max_amount: seed,
            max_price_per_unit: if seed & 1 == 0 { 0 } else { u128::MAX },
        },
        l2_gas: ResourceBounds {
            max_amount: 256,
            max_price_per_unit: 251,
        },
        l1_data_gas: Some(ResourceBounds {
            max_amount: u64::MAX,
            max_price_per_unit: (u128::from(seed) << 64) | 17,
        }),
    };
    let paymaster_data = if seed & 2 == 0 {
        vec![]
    } else {
        vec![Felt::ZERO, wide]
    };
    let account_deployment_data = if seed & 4 == 0 {
        vec![]
    } else {
        vec![43u64.into(), nonce]
    };
    let nonce_data_availability_mode = if seed & 1 == 0 { L1 } else { L2 };
    let fee_data_availability_mode = if seed & 2 == 0 { L1 } else { L2 };
    let mut declared_class = None;
    let mut paid_fee_on_l1 = None;

    let transaction: Transaction = match kind {
        "invoke" => InvokeTransactionV3 {
            sender_address: contract_address,
            calldata: calldata.into(),
            signature: signature.into(),
            nonce,
            resource_bounds,
            tip: seed,
            paymaster_data,
            account_deployment_data,
            nonce_data_availability_mode,
            fee_data_availability_mode,
            proof_facts: (seed & 1 != 0).then(|| vec![5u64.into(), nonce]),
        }
        .into(),
        "deploy" => DeployAccountTransactionV3 {
            signature: signature.into(),
            nonce,
            contract_address_salt: 0x4567u64.into(),
            constructor_calldata: calldata,
            class_hash,
            resource_bounds,
            tip: seed,
            paymaster_data,
            nonce_data_availability_mode,
            fee_data_availability_mode,
        }
        .into(),
        "declare" | "declare-class" => {
            if kind == "declare-class" {
                declared_class = Some(converted(seed, class_hash, wide));
            }
            DeclareTransactionV3 {
                sender_address: contract_address,
                compiled_class_hash: wide,
                signature: signature.into(),
                nonce,
                class_hash,
                resource_bounds,
                tip: seed,
                paymaster_data,
                account_deployment_data,
                nonce_data_availability_mode,
                fee_data_availability_mode,
            }
            .into()
        }
        "handler" => {
            let high = if seed & 1 == 0 { 0 } else { seed };
            paid_fee_on_l1 = Some((u128::from(high) << 64) | u128::from(seed));
            L1HandlerTransaction {
                version: Felt::ZERO,
                nonce: seed,
                contract_address,
                entry_point_selector: 0x6789u64.into(),
                calldata: calldata.into(),
            }
            .into()
        }
        _ => return Err("unknown row kind".into()),
    };
    Ok(ValidatedTransaction {
        transaction,
        paid_fee_on_l1,
        contract_address,
        arrived_at: TxTimestamp(seed ^ 1),
        declared_class,
        hash: if seed & 1 == 0 { nonce } else { wide },
        charge_fee: seed & 4 != 0,
    })
}

pub fn run(kind: &str, seed: u64) -> Result<()> {
    let tx = fixture(kind, seed)?;
    let (key, value) = encode(&tx)?;
    if deserialize::<Felt>(&key)? != tx.hash || deserialize::<ValidatedTransaction>(&value)? != tx {
        return Err("canonical row failed to round-trip".into());
    }
    let mut out = io::stdout().lock();
    out.write_all(&key)?;
    out.write_all(&value)?;
    Ok(())
}
