// Standalone comparison process. Nothing in the Blood SDK links to Rust.
use serde_json::Value;
use starknet_rust_core::{
    crypto::{HashFunction, compute_hash_on_elements, ecdsa_sign},
    types::{
        BroadcastedDeclareTransactionV3, BroadcastedDeployAccountTransactionV3,
        BroadcastedInvokeTransaction, Felt, ResourceBounds, ResourceBoundsMapping,
        contract::{CompiledClass, SierraClass},
    },
    utils::{
        cairo_short_string_to_felt, get_contract_address, get_selector_from_name,
        get_storage_var_address,
    },
};
use starknet_rust_crypto::{
    blake2s_hash_many, get_public_key, pedersen_hash, poseidon_hash, poseidon_hash_many, verify,
};
use std::{collections::HashSet, env, fs};

fn read(path: &str) -> String {
    fs::read_to_string(path).unwrap()
}

fn felt(hex: &str) -> Felt {
    Felt::from_hex(hex).unwrap()
}

fn text(value: &str) -> Felt {
    cairo_short_string_to_felt(value).unwrap()
}

fn output(row: &[Felt]) {
    println!(
        "{}",
        row.iter()
            .map(|v| format!("{v:#x}"))
            .collect::<Vec<_>>()
            .join(" ")
    );
}

fn prepare() {
    for line in read("signatures.txt").lines() {
        let (key, message) = line.split_once(' ').unwrap();
        let (key, message) = (felt(key), felt(message));
        let public = get_public_key(&key);
        let signature = ecdsa_sign(&key, &message).unwrap();
        let words = [public, message, signature.r, signature.s];
        output(&[
            public,
            signature.r,
            signature.s,
            poseidon_hash(public, message),
            poseidon_hash_many(&words),
            pedersen_hash(&public, &message),
            compute_hash_on_elements(&words),
            blake2s_hash_many(&words),
            get_contract_address(public, message, &words, Felt::ZERO),
            get_storage_var_address("balanceOf", &words).unwrap(),
            get_selector_from_name("transfer").unwrap(),
        ]);
    }
    for name in read("classes.txt").lines() {
        let class: SierraClass =
            serde_json::from_str(&read(&format!("{name}.sierra.json"))).unwrap();
        let casm: CompiledClass =
            serde_json::from_str(&read(&format!("{name}.casm.json"))).unwrap();
        let flat = class.flatten().unwrap();
        fs::write(
            format!("{name}.flat.json"),
            serde_json::to_vec(&flat).unwrap(),
        )
        .unwrap();
        output(&[
            flat.class_hash(),
            casm.class_hash_with_hash_function(HashFunction::poseidon())
                .unwrap(),
            casm.class_hash_with_hash_function(HashFunction::blake2s())
                .unwrap(),
        ]);
    }
}

fn resource(name: &[u8], bound: &ResourceBounds) -> Felt {
    let mut bytes = [0u8; 32];
    bytes[8 - name.len()..8].copy_from_slice(name);
    bytes[8..16].copy_from_slice(&bound.max_amount.to_be_bytes());
    bytes[16..].copy_from_slice(&bound.max_price_per_unit.to_be_bytes());
    Felt::from_bytes_be(&bytes)
}

fn hash_array(value: &Value) -> Felt {
    let words = value
        .as_array()
        .unwrap()
        .iter()
        .map(|v| felt(v.as_str().unwrap()))
        .collect::<Vec<_>>();
    poseidon_hash_many(&words)
}

// The upstream Raw*V3 methods hard-code empty paymaster data and L1
// availability. Rebuild the generic preimage here from the checked wire data.
fn check_transaction(tx: Value, expected: Felt) {
    let kind = tx["type"].as_str().unwrap();
    let bounds: ResourceBoundsMapping =
        serde_json::from_value(tx["resource_bounds"].clone()).unwrap();
    let fees = poseidon_hash_many(&[
        felt(tx["tip"].as_str().unwrap()),
        resource(b"L1_GAS", &bounds.l1_gas),
        resource(b"L2_GAS", &bounds.l2_gas),
        resource(b"L1_DATA", &bounds.l1_data_gas),
    ]);
    let mode = |v: &Value| u64::from(v == "L2");
    let da =
        (mode(&tx["nonce_data_availability_mode"]) << 32) | mode(&tx["fee_data_availability_mode"]);
    let mut words = vec![
        text(&kind.to_ascii_lowercase()),
        felt(tx["version"].as_str().unwrap()),
        Felt::ZERO,
        fees,
        hash_array(&tx["paymaster_data"]),
        text("SN_SEPOLIA"),
        felt(tx["nonce"].as_str().unwrap()),
        da.into(),
    ];
    let encoded = match kind {
        "INVOKE" => {
            let call: BroadcastedInvokeTransaction = serde_json::from_value(tx.clone()).unwrap();
            let t = &call.broadcasted_invoke_txn_v3;
            words[2] = t.sender_address;
            words.push(poseidon_hash_many(&t.account_deployment_data));
            words.push(poseidon_hash_many(&t.calldata));
            if let Some(facts) = t.proof_facts.as_ref().filter(|v| !v.is_empty()) {
                words.push(poseidon_hash_many(facts));
                assert_eq!(call.proof.as_deref(), Some("ASNFZ4mrze8="));
            }
            serde_json::to_value(call).unwrap()
        }
        "DECLARE" => {
            let t: BroadcastedDeclareTransactionV3 = serde_json::from_value(tx.clone()).unwrap();
            words[2] = t.sender_address;
            words.push(poseidon_hash_many(&t.account_deployment_data));
            words.push(t.contract_class.class_hash());
            words.push(t.compiled_class_hash);
            serde_json::to_value(t).unwrap()
        }
        "DEPLOY_ACCOUNT" => {
            let t: BroadcastedDeployAccountTransactionV3 =
                serde_json::from_value(tx.clone()).unwrap();
            words[2] = get_contract_address(
                t.contract_address_salt,
                t.class_hash,
                &t.constructor_calldata,
                Felt::ZERO,
            );
            words.push(poseidon_hash_many(&t.constructor_calldata));
            words.push(t.class_hash);
            words.push(t.contract_address_salt);
            serde_json::to_value(t).unwrap()
        }
        _ => panic!("unexpected transaction kind"),
    };
    assert_eq!(tx, encoded, "wire round trip for {kind}");
    let actual = poseidon_hash_many(&words);
    assert_eq!(expected, actual, "hash for {kind}");
    let pk = get_public_key(&Felt::ONE);
    let r = felt(tx["signature"][0].as_str().unwrap());
    let s = felt(tx["signature"][1].as_str().unwrap());
    assert!(verify(&pk, &actual, &r, &s).unwrap());
}

fn main() {
    match env::args().nth(1).as_deref() {
        Some("prepare") => prepare(),
        Some("verify") => {
            let mut seen = HashSet::new();
            for row in read("transactions.txt").lines() {
                let (hash, json) = row.split_once(' ').unwrap();
                assert!(seen.insert(felt(hash)));
                check_transaction(serde_json::from_str(json).unwrap(), felt(hash));
            }
            assert_eq!(seen.len(), 8);
        }
        _ => panic!("use prepare or verify"),
    }
}
