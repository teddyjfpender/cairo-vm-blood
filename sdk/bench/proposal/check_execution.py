#!/usr/bin/env python3
"""Cross-check the first 100 pinned SN_MAIN blocks against native execution.

From the repository root, set ORACLE to cairo-vm-lean/tools/oracle and run

    python3 -B sdk/bench/proposal/check_execution.py "$ORACLE" --peer "$peer"

Use the proposal benchmark's pinned Rust peer, build/proposalbench and
build/blood-vm. The VM executes the chain independently from one parent.
Both proposal peers get the captured ordered transactions, including reverts.
They check identities and payload assembly with precomputed execution outcomes.
This is an untimed integration check. It does not recompute Patricia roots.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = ROOT / "build" / "execution-check"
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "blood" / "stack" / "modern"))

import chain
import extended
import reference
import replay
import window_check
from prepare import HEIGHTS, load, same, unique
from run import verify_peers


def corpus(oracle):
    """The 100-height execution capture must equal the proposal window prefix."""
    fixtures = oracle / "fixtures"
    same(extended.PINS[replay.ARCHIVE], replay.SHA256, "archive pin")
    window = extended.pinned(fixtures / "windows", replay.ARCHIVE)["blocks"]
    same(len(window), 1000, "proposal capture size")
    archive = load(fixtures, "modern")
    anchor = load(fixtures, "execution")
    root = anchor["root"]
    for height, captured in zip(HEIGHTS, window[:len(HEIGHTS)], strict=True):
        record = archive[f"{height}.json"]
        if record != captured:
            raise ValueError(f"capture mismatch at height {height}")
        block, update = record["block"], record["update"]
        same(update["old_root"], root, f"parent root at {height}")
        same(update["block_hash"], block["block_hash"], f"block hash at {height}")
        same(update["new_root"], block["new_root"], f"recorded root at {height}")
        root = block["new_root"]
    return archive, chain.inputs(archive, anchor)


def execute(vm, image, mode):
    raw = subprocess.check_output([vm, "chain", image, mode], timeout=300)
    lines = raw.splitlines()
    same(len(lines), len(HEIGHTS), f"{mode} execution height count")
    return [json.loads(line, object_pairs_hook=unique, parse_constant=chain.reject_constant)
            for line in lines]


def effects(height, rows, transactions, state, expected):
    """Compare net changes, retaining only the VM's writes for the next height."""
    changes = {}
    for row, tx in zip(rows, transactions, strict=True):
        for address, key, value in row["writes"]:
            changes["S", address, key] = value
        for address, class_hash in row["deployed"]:
            changes["H", address, "0x0"] = class_hash
        changes["N", tx["sender_address"], "0x0"] = hex(row["nonce"])
    aliases = rows[-1]["aliases"]
    same(len(dict(aliases)), len(aliases), f"unique alias keys at {height}")
    for key, value in aliases:
        changes["S", "0x2", key] = value

    # The delayed block-hash contract writes to one fresh slot per height.
    missing = changes.keys() - state.keys()
    if missing - {("S", "0x1", hex(height - 10))}:
        raise ValueError(f"missing initial openings at {height}")
    net = {key: value for key, value in changes.items() if state.get(key, "0x0") != value}
    if net != reference.normalized(expected):
        raise ValueError(f"VM net changes differ from the state update at {height}")
    state.update(changes)
    return len(net)


def check_receipts(record, rows, transactions, delayed, counts):
    height = record["block"]["block_number"]
    same(len(rows), len(transactions), f"receipt count at {height}")
    if not rows:
        raise ValueError("the continuous VM image supports nonempty blocks only")
    ids = bytearray()
    for index, row in enumerate(rows):
        try:
            want = window_check.expected(record, index, delayed if index == 0 else None)
            window_check.verify(row, want, last=index == len(rows) - 1)
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"receipt mismatch at {height}, index {index}: {exc}") from exc
        ids.extend(window_check.felt(row["hash"]).to_bytes(32, "big"))
        counts["reverted" if row["reverted"] else "succeeded"] += 1
        counts["events"] += len(row["events"])
        counts["messages"] += len(row.get("messages", []))
        counts["calls"] += len(row["calls"])
        counts["deployments"] += len(row["deployed"])
        counts["aliases"] += len(row.get("aliases", []))
        for name in window_check.COUNTERS:
            counts[name] += row[name]
    return bytes(ids)


def check_proposal(height, transactions, ids, peers):
    entries = b"".join(replay._entry(tx) for tx in transactions)
    frame = replay.HEADER + len(transactions).to_bytes(4, "big") + entries
    expected, _ = replay.expected(frame)
    for peer in peers:
        actual = subprocess.check_output([peer, "wire", "replay-ids"], input=frame, timeout=150)
        if actual != ids:
            offset = next((i for i, (a, b) in enumerate(zip(actual, ids)) if a != b),
                          min(len(actual), len(ids)))
            raise ValueError(f"{peer.name} transaction ID mismatch at {height}, index {offset // 32}")
        result = subprocess.check_output([peer, "verify", "replay"], input=frame, timeout=150)
        if result != expected:
            raise ValueError(f"{peer.name} payload ID or packed entries differ at {height}")


def fingerprints(*programs):
    digests = []
    for program in programs:
        with program.open("rb") as stream:
            digests.append(hashlib.file_digest(stream, "sha256").hexdigest())
    return digests


def check(oracle, vm, blood, rust):
    verify_peers(dict(blood=blood, rust=rust))
    binaries = fingerprints(vm, blood, rust)
    archive, inputs = corpus(oracle)
    WORK.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="chain-", dir=WORK) as directory:
        image = Path(directory) / "chain.words"
        chain.write_image(inputs, image)
        fast = execute(vm, image, "fast")
        control = execute(vm, image, "ref")

    counts = Counter()
    parent = inputs["parent"]
    state = {(k, a, slot): value for k, a, slot, value in parent["reads"]}
    history = {int(h): value for h, value in parent["history"].items()}
    for height, block, rows, other in zip(HEIGHTS, inputs["blocks"], fast, control, strict=True):
        if json.dumps(rows, sort_keys=True) != json.dumps(other, sort_keys=True):
            raise ValueError(f"native fast and ref modes disagree at height {height}")
        record = archive[f"{height}.json"]
        transactions = block["transactions"]
        ids = check_receipts(record, rows, transactions, history[height - 10], counts)
        counts["changes"] += effects(height, rows, transactions, state, record["update"]["state_diff"])
        try:
            check_proposal(height, transactions, ids, (blood, rust))
        except subprocess.SubprocessError as exc:
            raise ValueError(f"proposal command failed at height {height}: {exc}") from exc
        history[height] = block["block_hash"]
        counts["blocks"] += 1

    same(fingerprints(vm, blood, rust), binaries, "executables changed during the check")
    same(counts["blocks"], 100, "pinned block count")
    same((counts["succeeded"], counts["reverted"]), (279, 95), "pinned outcomes")
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("oracle", type=Path, help="cairo-vm-lean/tools/oracle")
    parser.add_argument("--peer", type=Path, required=True, help="pinned Rust proposal reference")
    parser.add_argument("--blood", type=Path, default=ROOT / "build" / "proposalbench")
    parser.add_argument("--vm", type=Path, default=ROOT / "build" / "blood-vm")
    args = parser.parse_args()
    counts = check(args.oracle, args.vm.resolve(), args.blood.resolve(), args.peer.resolve())
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    main()
