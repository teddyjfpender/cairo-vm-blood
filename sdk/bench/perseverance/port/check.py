#!/usr/bin/env python3
"""Offline V3 JSON and SN_MAIN identity comparison. No timing or submissions."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess

TAGS = {"invoke": "INVOKE", "deploy": "DEPLOY_ACCOUNT", "declare": "DECLARE"}
WIDE = hex(2**251 - 1)
# Tip / maximum amount, maximum price, number of call or extra program words.
WIDTHS = [
    (0, 0, 0),
    (1, 2**16, 1),
    (251, 2**64, 3),
    (2**32, 2**127, 7),
    (2**64 - 1, 2**128 - 1, 257),
]


def bound(amount, price):
    return {"max_amount": hex(amount), "max_price_per_unit": hex(price)}


def fixture(kind, index=1):
    """The input is constructed independently of both serializers."""
    amount, price, count = WIDTHS[index]
    tx = {
        "version": "0x3",
        "signature": ["0x17", WIDE],
        "nonce": "0x0" if kind == "deploy" else hex(41 + index),
        "resource_bounds": {
            "l1_gas": bound(amount, price),
            "l2_gas": bound(65537, 4),
            "l1_data_gas": bound(291, 2**32),
        },
        "tip": hex(amount),
        "paymaster_data": [],
        "nonce_data_availability_mode": "L1",
        "fee_data_availability_mode": "L1",
    }
    words = [WIDE if i % 7 == 1 else hex(i) for i in range(count)]
    if kind == "deploy":
        tx.update(class_hash="0x3456", contract_address_salt="0x77", constructor_calldata=words)
    else:
        tx.update(sender_address="0x1234", account_deployment_data=[])
        if kind == "invoke":
            tx["calldata"] = words
        else:
            # Synthetic, structurally typed Sierra. Never sent to a compiler.
            tx["compiled_class_hash"] = "0x5678"
            tx["contract_class"] = {
                "contract_class_version": "0.1.0",
                "sierra_program": ["0x1", "0x7", "0x0", "0x2", "0x1", "0x0", *words],
                "entry_points_by_type": {
                    "EXTERNAL": [{"selector": "0x51", "function_idx": 1}],
                    "CONSTRUCTOR": [{"selector": "0x13", "function_idx": 0}],
                    "L1_HANDLER": [],
                },
                "abi": '[{"type":"struct","name":"demo::Δ","members":[]}]' if index == 4 else "",
            }
    return tx


def variants(kind):
    base = fixture(kind)
    yield "base", base, True
    yield "tagged", dict(base, type=TAGS[kind]), True
    yield "other-signature", dict(base, signature=["0x38"]), True
    for i in range(len(WIDTHS)):
        if i != 1:
            yield f"width-{i}", fixture(kind, i), False
    if kind == "invoke":
        yield "new-calldata", dict(base, calldata=["0x1"]), False
        for proof, facts in [(None, None), ([], None), (None, []), ([], [])]:
            yield f"proof-{proof}-{facts}", dict(base, proof=proof, proof_facts=facts), True
    elif kind == "deploy":
        yield "new-salt", dict(base, contract_address_salt="0x78"), False
    else:
        yield "new-compiled-hash", dict(base, compiled_class_hash="0x5679"), False
        changed = deepcopy(base)
        changed["contract_class"]["sierra_program"][-1] = "0x19"
        yield "new-sierra-word", changed, False
        changed = deepcopy(base)
        changed["contract_class"]["abi"] = "[]"
        yield "new-abi", changed, False
        missing = deepcopy(base)
        del missing["contract_class"]["abi"]
        yield "absent-abi", missing, True
        null = deepcopy(base)
        null["contract_class"]["abi"] = None
        yield "null-abi", null, True


def encode(tx):
    return json.dumps(tx, sort_keys=True, indent=1).encode("ascii")


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key in emitted JSON")
    return result


def normalized(raw, kind, tagged=False):
    # The SDK emits an RPC type tag. The typed relay derives the type from
    # the item header. Keep every other field, including the signature.
    obj = json.loads(raw, object_pairs_hook=unique)
    if tagged or "type" in obj:
        if obj.pop("type", None) != TAGS[kind]:
            raise ValueError("wrong or missing transaction tag")
    if kind == "invoke":
        for name in ("proof", "proof_facts"):
            if obj.pop(name, None) not in (None, []):
                raise ValueError("unexpected nonempty proof field")
    if kind == "declare" and obj["contract_class"].get("abi") is None:
        obj["contract_class"]["abi"] = ""
    return obj


def run(binary, command, kind, payload, reject=False):
    result = subprocess.run(
        [binary, command, kind], input=payload, capture_output=True, timeout=30
    )
    if result.returncode != int(reject) or (reject and result.stdout):
        raise ValueError(
            f"{binary.name} {command} {kind} exit {result.returncode}, "
            f"expected {int(reject)}. {result.stderr[:300]!r}"
        )
    return result.stdout


def compare(rust, blood, kind, tx):
    original = encode(tx)
    port = run(rust, "canonical", kind, original)
    sdk = run(blood, "broadcast", kind, original)
    if not sdk.endswith(b"\n"):
        raise ValueError("SDK broadcast should end with a newline")
    if run(rust, "canonical", kind, port) != port:
        raise ValueError("unstable typed port JSON")
    if run(blood, "broadcast", kind, port) != sdk or run(blood, "broadcast", kind, sdk) != sdk:
        raise ValueError("unstable SDK JSON after cross-decoding")
    via_sdk = run(rust, "canonical", kind, sdk)
    expected = normalized(original, kind)
    for raw, requires_tag in ((port, False), (sdk, True), (via_sdk, False)):
        if normalized(raw, kind, tagged=requires_tag) != expected:
            raise ValueError("a field changed after encoding")
    # Empty proof arrays disappear from the SDK JSON and null ABI becomes
    # an empty string. All other typed Rust output must survive byte-for-byte.
    empty_proof = kind == "invoke" and (tx.get("proof") == [] or tx.get("proof_facts") == [])
    null_abi = kind == "declare" and tx["contract_class"].get("abi") is None
    if port != via_sdk and not (empty_proof or null_abi):
        raise ValueError("SDK serialization changed the typed port bytes")
    ids = {
        (peer, source): run(binary, "candidate", kind, raw)
        for peer, binary in (("rust", rust), ("blood", blood))
        for source, raw in (("input", original), ("port", port), ("SDK", sdk))
    }
    identity = ids["rust", "input"]
    if len(set(ids.values())) != 1 or not re.fullmatch(rb"0x(?:0|[1-9a-f][0-9a-f]*)\n", identity):
        raise ValueError(f"unexpected SN_MAIN IDs {ids}")
    return identity


def invalid(kind):
    base = fixture(kind)
    yield "wrong-version", encode(dict(base, version="0x4"))
    yield "bad-domain", encode(dict(base, fee_data_availability_mode="OTHER"))
    yield "truncated", encode(base)[:-1]
    missing = deepcopy(base)
    del missing["signature"]
    yield "missing-signature", encode(missing)
    specific = deepcopy(base)
    field = {"invoke": "calldata", "deploy": "constructor_calldata", "declare": "contract_class"}
    del specific[field[kind]]
    yield "missing-kind-field", encode(specific)
    overflow = deepcopy(base)
    overflow["resource_bounds"]["l1_data_gas"]["max_amount"] = hex(2**64)
    yield "amount-overflow", encode(overflow)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust", type=Path)
    parser.add_argument("blood", type=Path)
    args = parser.parse_args()
    rust, blood = args.rust.resolve(strict=True), args.blood.resolve(strict=True)
    accepted = rejected = 0
    for kind in TAGS:
        baseline = None
        for label, tx, same in variants(kind):
            try:
                current = compare(rust, blood, kind, tx)
                if baseline is None:
                    baseline = current
                if (current == baseline) != same:
                    raise ValueError("unexpected identity change or reuse")
                accepted += 1
            except ValueError as error:
                raise ValueError(f"{kind} {label}: {error}") from error

        for label, raw in invalid(kind):
            try:
                for binary, encode_cmd in [(rust, "canonical"), (blood, "broadcast")]:
                    run(binary, encode_cmd, kind, raw, reject=True)
                    run(binary, "candidate", kind, raw, reject=True)
                rejected += 1
            except ValueError as error:
                raise ValueError(f"{kind} {label}: {error}") from error

        # Query versions are typed port JSON, outside the comparison's
        # submission-only hash scope. Test that distinction explicitly.
        query = encode(dict(fixture(kind), version=hex(2**128 + 3)))
        typed = run(rust, "canonical", kind, query)
        if normalized(query, kind) != normalized(typed, kind):
            raise ValueError(f"{kind} query changed during typed serialization")
        for binary in (rust, blood):
            run(binary, "candidate", kind, query, reject=True)
        run(blood, "broadcast", kind, query, reject=True)

    print(
        f"V3 port checks passed for {accepted} JSON round trips and SN_MAIN IDs, "
        f"{rejected} shared rejections and {len(TAGS)} query cases"
    )


if __name__ == "__main__":
    main()
