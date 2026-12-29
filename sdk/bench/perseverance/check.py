#!/usr/bin/env python3
"""Exercise the independent Rust peer's fixture and counter contracts."""

import argparse
from collections import OrderedDict
from hashlib import sha256
from pathlib import Path
import random
import struct
import subprocess


def seen_model(capacity, events):
    """Simple LRU reference. Integer keys and deadlines are sufficient here."""
    bodies = OrderedDict()
    hashes = OrderedDict()
    codes = bytearray()

    def lookup(cache, key, now):
        item = cache.pop(key, None)
        if item is None or item[0] <= now:
            return 0
        cache[key] = item
        return item[1]

    def record(cache, key, value):
        cache.pop(key, None)
        if len(cache) == capacity:
            cache.popitem(last=False)
        cache[key] = value

    variants = (0, 0, 1, 0, 1, 1, 2, 2, 2, 1, 0, 0)
    for now in range(events):
        group, lane = divmod(now, 12)
        txn = group + 1
        if lane == 10:
            txn = max(1, txn - capacity // 2)
        elif lane == 11:
            txn = 1
        key = txn, variants[lane]
        codes.append(lookup(bodies, key, now) + lookup(hashes, txn, now))
        if lane in (0, 2, 5):
            record(bodies, key, (now + 3, 1))
        elif lane == 1:
            record(bodies, key, (now + 4096, 2))
            record(hashes, txn, (now + 4096, 4))
        elif lane == 6:
            record(bodies, key, (now + 4096, 1))
        elif lane == 7:
            bodies.pop(key, None)
    return bytes(codes), len(bodies), len(hashes)


def differential_seen(rust, blood):
    # Probe near the first long expiry and the sizes where lane 10 changes
    # from a hit to an expired look-up (12 ms per group, 4096 ms lifetime).
    caps = (1, 2, 3, 4, 63, 64, 65, 340, 341, 342, 681, 682, 683, 1_048_576)
    lengths = (1, 2, 7, 13, 4096, 4104, 12299)
    cases = [(cap, n) for cap in caps for n in lengths]
    rng = random.Random(0x996C95)
    cases.extend((rng.randint(1, 300), rng.randint(50, 12000)) for _ in range(80))
    for cap, n in cases:
        codes, bodies, hashes = seen_model(cap, n)
        expected = codes + struct.pack("<QQ", bodies, hashes)
        for peer in [rust, blood]:
            output = subprocess.check_output(
                [peer, "verify", "seen", str(cap), str(n)], timeout=30
            )
            if output != expected:
                offset = next(
                    (i for i, (a, b) in enumerate(zip(output, expected)) if a != b),
                    min(len(output), len(expected)),
                )
                raise ValueError(f"{peer} seen {cap} {n} differs at byte {offset}")
    print(f"Relay cache checks passed for {len(cases)} cases and {sum(n for _, n in cases)} events")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    parser.add_argument("--seen-blood", type=Path, help="compare relay caches with this SDK binary")
    args = parser.parse_args()
    peer = args.peer.resolve()

    def run(*args, data=None, reject=False):
        result = subprocess.run(
            [peer, *map(str, args)], input=data, capture_output=True, timeout=30
        )
        if result.returncode != int(reject) or (reject and result.stdout):
            raise RuntimeError(f"unexpected result for {args}: {result.stderr!r}")
        return result.stdout

    def sample(mode, a, b, size):
        elapsed, counter = map(int, run(mode, 2, a, b).split())
        if elapsed <= 0 or counter != 2 * size:
            raise ValueError(f"unexpected {mode} timer or counter")
        return run("verify", mode, a, b)

    # The winner is chosen afresh from the ready heads after each nonce advance.
    order = struct.pack("<12Q", 3, 6, 9, 2, 12, 5, 8, 11, 1, 4, 7, 10)
    for mode in ("admission", "gaps"):
        if sample(mode, 3, 4, 78) != order:
            raise ValueError(f"unexpected {mode} order")
        run("verify", mode, 0, 4, reject=True)

    # Independently packed rows. Include each varint width for the tip and
    # both a single-byte and a multi-byte calldata count.
    rows = [
        (0, 250, 256, "6c98137ebd8d7ae799c39cba641b961a64f6953066d2fe42604bc5754e6f0e4c"),
        (8, 251, 398, "2fb9f33eab08e5613b3a6c1d3e187b7f896450b3b07ea6908496225b84854dee"),
        (257, 65536, 4745, "b404b20473e96b4fd4fe513ef47a9b305c225fa59293cede7aac7e0c90466586"),
        (251, 2**32, 4643, "58167d4750604985626f49a87497108a9a7b70dee29eeb44eee1004460db2d1a"),
    ]
    for words, tip, size, digest in rows:
        for mode in ("persist", "restore"):
            row = sample(mode, words, tip, size)
            if len(row) != size or sha256(row).hexdigest() != digest:
                raise ValueError(f"unexpected {mode} row with {words} words")

    body = bytes.fromhex("0002 01 00000003 000102 01 00000003 010203")
    network = bytes([0x11]) * 48 + bytes([0x22]) * 32
    header = b"PVTX" + bytes([0, 1, 1, 0]) + network + len(body).to_bytes(4, "big")
    wire = header + body
    if sample("relay", 2, 3, len(wire)) != wire:
        raise ValueError("unexpected relay fixture")
    if run("wire", "request", data=wire) != wire:
        raise ValueError("request failed to round-trip")
    ack = b"PVTX" + bytes([0, 1, 5, 0]) + network + bytes(4)
    if run("wire", "response", data=ack) != ack:
        raise ValueError("response failed to round-trip")
    run("wire", "response", data=wire, reject=True)
    run("wire", "request", data=wire[:-1], reject=True)
    run("verify", "relay", 65, 3, reject=True)
    run("verify", "relay", 1, 262046, reject=True)
    # Exact expiry, lazy eviction, writes crossing the LRU cap and the hot
    # transaction losing both of its entries when its long lifetime ends.
    for cap, events in ((1, 301), (2, 24), (3, 12), (31, 4104), (1024, 24577)):
        codes, bodies, hashes = seen_model(cap, events)
        if events == 12 and list(codes) != [0, 1, 4, 6, 5, 4, 4, 5, 4, 4, 6, 6]:
            raise ValueError("unexpected first group in cache model")
        result = sample("seen", cap, events, sum(codes) + bodies + hashes)
        if result != codes + struct.pack("<QQ", bodies, hashes):
            raise ValueError(f"unexpected seen decisions for {cap} entries and {events} events")
    run("verify", "seen", 0, 1, reject=True)
    run("verify", "seen", 1, 1048577, reject=True)

    # Commands and expected replies are independent of the Rust adapter.
    # Cover both orders, gap closure, exact tip threshold and quota precedence.
    trace = [
        ("0 3 1 0 0", "0 0 0 0 0"),
        ("1 10 7 1 20 101 0 0 101", "0 1 1 0 0"),
        ("1 11 7 0 8 102 0 0 102", "0 2 1 1 0"),
        ("1 11 7 0 8 102 0 0 102", "1 2 1 1 0"),
        ("1 12 7 0 8 103 0 0 103", "6 2 1 1 0"),
        ("1 13 7 0 9 104 2 0 104", "0 2 1 1 1 11"),
        ("6 7 0", "0 2 1 1 1 13"),
        ("1 14 8 1 1 105 1 0 105", "3 2 1 1 0"),
        ("1 15 8 0 1 106 1 0 106", "0 3 2 2 0"),
        ("1 16 9 0 1 107 1 0 107", "8 3 2 2 0"),
        ("1 17 9 0 1 108 0 0 108", "7 3 2 2 0"),
        ("2 15", "0 2 1 1 1 15"),
        ("4", "0 1 1 0 1 13"),
        ("3 7 1", "0 1 1 1 0"),
        ("3 7 0", "0 1 1 1 0"),
        ("1 18 7 0 30 109 0 0 109", "2 1 1 1 0"),
        ("4", "0 0 0 0 1 10"),
        ("0 2 1 10 1", "0 0 0 0 0"),
        ("1 20 8 0 0 10 3 0 19", "0 1 1 1 0"),
        ("1 21 8 0 0 10 3 0 19", "5 1 1 1 0"),
        ("1 22 7 0 0 10 0 0 19", "0 2 2 2 0"),
        ("1 20 8 0 0 10 3 0 20", "4 2 2 2 0"),
        ("5 20 2", "0 2 2 2 0"),
        ("5 21 1", "0 1 1 1 1 22"),
        ("5 21 1", "0 0 0 0 1 20"),
    ]
    commands = "".join(cmd + "\n" for cmd, _ in trace).encode()
    replies = "".join(reply + "\n" for _, reply in trace).encode()
    if run("trace", data=commands) != replies:
        raise ValueError("admission trace differs from expected decisions")
    run("trace", data=b"4\n", reject=True)

    if args.seen_blood:
        differential_seen(peer, args.seen_blood.resolve())
    print("Perseverance peer checks passed")


if __name__ == "__main__":
    main()
