#!/usr/bin/env python3
"""Run the standalone SDK consumer on 1,000 pinned cairo-vm-lean blocks."""

import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import subprocess

SHA256 = "8666383d4e7c04946d1100e4f91c218b0112c47b597c6756ec0769871d6434a7"
START = 20_061_000
COUNT = 1000


def unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("duplicate JSON field")
    return result


def felt(s):
    return hex(int(s, 16))


def words(values):
    return " ".join([str(len(values)), *map(felt, values)])


def calls(row):
    for i, key in enumerate(("block", "hashes", "traces", "update"), 1):
        yield json.dumps({"jsonrpc": "2.0", "id": i, "result": row[key]}, separators=(",", ":"))


def expected(rows, counts):
    txs = 0
    for row in rows:
        block = row["block"]
        h = block["block_number"]
        yield f"H {h} {felt(block['block_hash'])} {felt(block['parent_hash'])} " \
              f"{felt(block['new_root'])} {felt(row['update']['old_root'])}"
        for pair in block["transactions"]:
            receipt = pair["receipt"]
            status = receipt["execution_status"]
            n = len(receipt["events"])
            amount = felt(receipt["actual_fee"]["amount"])
            counts[pair["transaction"]["type"]] += 1
            counts[status] += 1
            counts["events"] += n
            txs += 1
            resources = receipt["execution_resources"]
            gas = " ".join(str(resources[k]) for k in ("l1_gas", "l1_data_gas", "l2_gas"))
            signature = words(pair["transaction"]["signature"])
            yield f"T {felt(receipt['transaction_hash'])} {status} {n} {amount} {gas} {signature}"
            for event in receipt["events"]:
                yield f"E {felt(event['from_address'])} {words(event['keys'])} {words(event['data'])}"
    yield f"R {txs}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("oracle", type=Path, help="cairo-vm-lean/tools/oracle")
    args = parser.parse_args()
    data = (args.oracle / "fixtures/windows/20061000-20061999.json.gz").read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("unexpected compressed archive digest")
    blocks = json.loads(gzip.decompress(data), object_pairs_hook=unique)["blocks"]
    if len(blocks) != COUNT:
        raise ValueError("unexpected block count")
    for i, row in enumerate(blocks):
        block = row["block"]
        if block["block_number"] != START+i:
            raise ValueError("height mismatch")
        if i:
            parent = blocks[i-1]["block"]
            if (block["parent_hash"], row["update"]["old_root"]) != (parent["block_hash"], parent["new_root"]):
                raise ValueError(f"discontinuity at {START+i}")
    counts = Counter()
    for start in range(0, COUNT, 25):
        chunk = blocks[start:start+25]
        payload = "\n".join(call for block in chunk for call in calls(block)).encode()
        result = subprocess.run([args.binary.resolve()], input=payload, stdout=subprocess.PIPE, timeout=150)
        actual = result.stdout.decode().splitlines()
        reference = list(expected(chunk, counts))
        if result.returncode or actual != reference:
            i = next((i for i, pair in enumerate(zip(actual, reference)) if pair[0] != pair[1]),
                     min(len(actual), len(reference)))
            raise ValueError(f"chunk at {START+start}, line {i+1}, exit {result.returncode}, "
                             f"expected {reference[i:i+1]}, received {actual[i:i+1]}")
    print(f"Checked {COUNT} blocks, {counts['INVOKE']} Invoke and {counts['DEPLOY_ACCOUNT']} DeployAccount "
          f"IDs, {counts['SUCCEEDED']} succeeded, {counts['REVERTED']} reverted, {counts['events']} events. "
          "All relay conversions and journal readbacks matched.")


if __name__ == "__main__":
    main()
