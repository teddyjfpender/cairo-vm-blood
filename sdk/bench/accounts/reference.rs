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

// Derive independent roots for both directions of a storage fork. Keys
// 4 and 2^250 + 5 descend left and right, respectively.
fn storage_fixture() {
    let left = pedersen_hash(&felt("0x11"), &Felt::from(4u64)) + Felt::from(250u64);
    let right = pedersen_hash(&felt("0x22"), &Felt::from(5u64)) + Felt::from(250u64);
    let storage = pedersen_hash(&left, &right);
    let class_hash = felt("0x99");
    let address = felt("0x7777");
    let nonce = Felt::from(9u64);
    let contract = pedersen_hash(
        &pedersen_hash(&pedersen_hash(&class_hash, &storage), &nonce),
        &Felt::ZERO,
    );
    let contracts = pedersen_hash(&contract, &address) + Felt::from(251u64);
    let class_leaf = poseidon_hash(text("CONTRACT_CLASS_LEAF_V0"), felt("0xbeef"));
    let classes = poseidon_hash(class_leaf, class_hash) + Felt::from(251u64);
    let state = poseidon_hash_many(&[text("STARKNET_STATE_V0"), contracts, classes]);
    let proof = serde_json::json!({
        "global_roots": {
            "block_hash": "0x1234",
            "contracts_tree_root": contracts,
            "classes_tree_root": classes
        },
        "classes_proof": [
            {"node_hash": classes, "node": {"path": class_hash, "length": 251, "child": class_leaf}}
        ],
        "contracts_proof": {
            "nodes": [
                {"node_hash": contracts, "node": {"path": address, "length": 251, "child": contract}}
            ],
            "contract_leaves_data": [
                {"class_hash": class_hash, "nonce": nonce, "storage_root": storage}
            ]
        },
        "contracts_storage_proofs": [[
            {"node_hash": right, "node": {"path": "0x5", "length": 250, "child": "0x22"}},
            {"node_hash": storage, "node": {"left": left, "right": right}},
            {"node_hash": left, "node": {"path": "0x4", "length": 250, "child": "0x11"}}
        ]]
    });
    let packet = serde_json::json!({"jsonrpc": "2.0", "id": 1, "result": proof});
    fs::write("state.json", packet.to_string()).unwrap();
    fs::write("state_root.txt", format!("{state:#x}")).unwrap();
}

fn prepare() {
    storage_fixture();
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
