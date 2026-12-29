#!/usr/bin/env python3
"""Build canonical proposal replay inputs from a pinned SN_MAIN capture."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys


ARCHIVE = "20061000-20061999.json.gz"
SHA256 = "8666383d4e7c04946d1100e4f91c218b0112c47b597c6756ec0769871d6434a7"
LABELS = ("20061001", "20061430", "20061595", "aggregate")
HEADER = b"SNCV/PAYLOAD\0\0\1"
MAX_PART = 1 << 20
MAX_FRAME = 11 << 19


def _number(value, size=4):
    if isinstance(value, str):
        value = int(value, 16)
    return value.to_bytes(size, "big")


def _list(values):
    return _number(len(values)) + b"".join(_number(x, 32) for x in values)


def _bound(value):
    return _number(value["max_amount"], 8) + _number(value["max_price_per_unit"], 16)


def _entry(tx):
    if (tx["version"] != "0x3" or tx["nonce_data_availability_mode"] != "L1"
            or tx["fee_data_availability_mode"] != "L1" or tx["paymaster_data"]
            or tx.get("account_deployment_data") or tx.get("proof_facts") or tx.get("proof")):
        raise ValueError("unsupported transaction fields in capture")
    limits = tx["resource_bounds"]
    bounds = _bound(limits["l1_gas"]) + _bound(limits["l2_gas"]) + b"\1" + _bound(limits["l1_data_gas"])
    signature = _list(tx["signature"])
    nonce = _number(tx["nonce"], 32)
    tip = _number(tx["tip"], 8)
    if tx["type"] == "INVOKE":
        tag = b"\1"
        body = b"".join((
            _number(tx["sender_address"], 32), _list(tx["calldata"]), signature, nonce,
            bounds, tip, _list(tx["paymaster_data"]), _list(tx["account_deployment_data"]),
            b"\0\0\0",  # two L1 modes and absent proof facts
        ))
    elif tx["type"] == "DEPLOY_ACCOUNT":
        tag = b"\3"
        body = b"".join((
            signature, nonce, _number(tx["contract_address_salt"], 32),
            _list(tx["constructor_calldata"]), _number(tx["class_hash"], 32),
            bounds, tip, _list(tx["paymaster_data"]), b"\0\0",
        ))
    else:
        raise ValueError(f"unsupported transaction type {tx['type']}")
    return tag + _number(len(body)) + body


def _blocks(archive):
    path = Path(archive)
    if path.is_dir():
        path = path / "fixtures" / "windows" / ARCHIVE
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("unexpected compressed archive digest")
    rows = json.loads(gzip.decompress(data))["blocks"]
    if len(rows) != 1000:
        raise ValueError("expected a 1,000-block capture")
    groups = {}
    for height, row in enumerate(rows, 20_061_000):
        block = row["block"]
        if block["block_number"] != height or block["starknet_version"] != "0.14.4":
            raise ValueError(f"unexpected header at {height}")
        entries = [_entry(pair["transaction"]) for pair in block["transactions"]]
        hashes = [pair["receipt"]["transaction_hash"] for pair in block["transactions"]]
        if len(hashes) != block["transaction_count"] or hashes != row["hashes"]["transactions"]:
            raise ValueError(f"receipt and transaction IDs differ at {height}")
        groups[height] = (entries, b"".join(_number(h, 32) for h in hashes))
    return groups


def inputs(archive):
    """Yield (label, V1 payload, concatenated 32-byte receipt IDs) in benchmark order."""
    groups = _blocks(archive)
    counts = {height: len(entries) for height, (entries, _) in groups.items()}
    median = statistics.median(n for n in counts.values() if n)
    single = next(h for h, n in counts.items() if n == 1)
    mixed = next(h for h, n in counts.items() if n == median and any(e[0] == 3 for e in groups[h][0]))
    largest = max(counts, key=counts.get)
    if tuple(map(str, (single, mixed, largest))) != LABELS[:3]:
        raise ValueError("unexpected benchmark heights")
    for height in (single, mixed, largest):
        entries, ids = groups[height]
        yield str(height), HEADER + _number(len(entries)) + b"".join(entries), ids

    entries = [e for group, _ in groups.values() for e in group]
    ids = b"".join(group_ids for _, group_ids in groups.values())
    frame = HEADER + _number(len(entries)) + b"".join(entries)
    if len(entries) != 3161 or sum(e[0] == 3 for e in entries) != 2 or len(frame) > MAX_FRAME:
        raise ValueError("unexpected aggregate transaction mix or size")
    yield "aggregate", frame, ids


def expected(frame):
    """Return the complete verification bytes and the expected counter for one loop."""
    if not frame.startswith(HEADER) or not 19 <= len(frame) <= MAX_FRAME:
        raise ValueError("expected a V1 payload")
    identifier = hashlib.sha3_384(b"L1PQ/v1/payload\0" + frame).digest()
    count = int.from_bytes(frame[15:19], "big")
    # Every captured entry fits one part, so the only split rule needed
    # here is whether appending the next whole entry would exceed one MiB.
    batches = []
    start = offset = 19
    for _ in range(count):
        end = offset + 5 + int.from_bytes(frame[offset + 1:offset + 5], "big")
        if end > len(frame) or end - offset > MAX_PART:
            raise ValueError("unexpected captured entry size")
        if end - start > MAX_PART:
            batches.append(frame[start:offset])
            start = offset
        offset = end
    if offset != len(frame):
        raise ValueError("entry count differs from frame")
    if start < offset:
        batches.append(frame[start:offset])
    output = identifier + b"".join(_number(len(part)) + part for part in batches)
    return output, len(frame) + identifier[0] + len(batches)


def check(peer, label, frame, ids):
    def call(*args):
        return subprocess.check_output([peer.resolve(), *args], input=frame, timeout=150)

    actual = call("wire", "replay-ids")
    if actual != ids:
        where = next((i for i, (a, b) in enumerate(zip(actual, ids)) if a != b),
                     min(len(actual), len(ids)))
        raise ValueError(f"{peer} {label} ID mismatch at index {where // 32}")
    output, counter = expected(frame)
    if call("verify", "replay") != output:
        raise ValueError(f"{peer} {label} payload identifier or batches differ")
    _, total = map(int, call("replay", "2").split())
    if total != 2 * counter:
        raise ValueError(f"{peer} {label} counter differs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="pinned .json.gz file or cairo-vm-lean/tools/oracle")
    parser.add_argument("peers", nargs="*", type=Path, help="Rust or Blood benchmark executable")
    parser.add_argument("--emit", choices=LABELS, help="write one raw payload to stdout")
    args = parser.parse_args()
    if bool(args.emit) == bool(args.peers):
        parser.error("supply one or more peers or use --emit LABEL")
    for label, frame, ids in inputs(args.archive):
        if args.emit:
            if args.emit == label:
                sys.stdout.buffer.write(frame)
                return
            continue
        for peer in args.peers:
            check(peer, label, frame, ids)
        print(f"{label}  transactions={len(ids) // 32}  bytes={len(frame)}  peers={len(args.peers)}  ok")


if __name__ == "__main__":
    main()
