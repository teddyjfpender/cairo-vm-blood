#!/usr/bin/env python3
"""Cross-check Blood and Perseverance v2 proposal streams without timing them.

From the repository root, set ref to the clean baafacf8 Perseverance checkout
described in reference/README.md, then run

    mkdir -p build
    (cd sdk && blood build proposalbench.main --release --opt 3 -o ../build/proposalbench)
    peer=$(python3 sdk/bench/proposal/reference/build.py "$ref")
    python3 sdk/bench/proposal/check_stream.py "$peer"

The wire harness checks entry boundaries and payload framing. Only the Invoke
fixtures contain real transaction layouts. Other bodies exercise the transport
independently of transaction decoding.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import random
import subprocess

from reference.check import HEADER, PART, be, blob, check, invoke, reject, split

ROOT = Path(__file__).resolve().parents[3]
LIMIT = 5_767_168
PREFIX = len(HEADER) + 4
SPLIT = ("wire", "split")
ASSEMBLE = ("wire", "assemble")


def opaque(size):
    """An entry of the given total size, including its tag and body length."""
    return b"\1" + blob(bytes([size % 251]) * (size - 5))


def fixtures(rng):
    for count, words in ((0, 0), (1, 0), (1, 3), (2, 64), (12, 15), (101, 0),
                         (1024, 1), (2048, 8), (3001, 17), (4096, 34), (6144, 20), (16384, 0)):
        yield [invoke(i, words) for i in range(count)]
    for sizes in (
        [], [5], [5] * 65536, [129], [PART - 5, 5, 128], [PART - 5, 6, 129],
        [129, 2 * PART + 17, 5], [PART + 6, PART - 6], [PART], [PART + 1],
        [PART + 2], [PART + 3], [PART + 4], [PART - 1], [LIMIT - PREFIX],
        [PART // 2 + 1] * 10, [5, PART, 5, PART - 4, PART - 3, PART - 2, PART - 1, 5],
        [PART // 2 + 1] * 9 + [PART // 2 - 17], [5, 6, 7, 8], [5, 6, 7, 8, 9, 10],
        [5, PART - 5], [PART - 1, 129], [PART + 1, 6, 9, 17], [PART, 5], [5, LIMIT - PREFIX - 5],
    ):
        yield list(map(opaque, sizes))
    for _ in range(80):
        remaining = rng.choice([1024, 65536, 1_000_000, 2 * PART, LIMIT - PREFIX])
        entries = []
        while remaining >= 5:
            size = rng.choice([5, 6, 129, PART - 1, PART, PART + 1, 131072, rng.randrange(5, 2 * PART)])
            entries.append(opaque(min(remaining, size)))
            remaining -= len(entries[-1])
        yield entries


def frame(entries):
    return HEADER + be(len(entries)) + b"".join(entries)


def summary(payload):
    return be(len(payload)) + payload[PREFIX - 4:PREFIX]


def cross_check(peers, entries):
    payload = frame(entries)
    expected, _ = split(entries)
    for producer, consumer in (peers, peers[::-1]):
        stream = subprocess.check_output([producer, *SPLIT], input=payload)
        if stream != expected:
            raise ValueError(f"{producer} split differs for {len(entries)} entries in {len(payload)} bytes")
        check(consumer, ASSEMBLE, payload, summary(payload) + stream)
    return len(payload)


def live_streams(rng):
    # A full batch may end at any byte of the next entry's five-byte prefix.
    for cut in range(1, 6):
        payload = frame([opaque(PART - cut), opaque(132)])
        yield payload, [payload[PREFIX:PREFIX + PART], payload[PREFIX + PART:]]
    entries = [opaque(5)] * 1024
    yield frame(entries), entries
    for count in range(2, 40):
        entries = [opaque(rng.randint(5, 200)) for _ in range(count)]
        yield frame(entries), entries


def malformed():
    payload = frame([opaque(40), opaque(60)])
    for bad in (
        payload[:-1], payload[:PREFIX - 1], b"", HEADER[:-1] + b"\2" + payload[len(HEADER):],
        payload + b"\0", HEADER + be(0) + payload[PREFIX:],
        payload[:PREFIX + 1] + be(0xffffffff) + payload[PREFIX + 5:],
        frame([opaque(LIMIT - PREFIX + 1)]), payload[1:], b"?" + payload[1:],
    ):
        yield SPLIT, bad
    head = summary(payload)
    entries = payload[PREFIX:]
    for bad in (
        b"", head, head + blob(entries[:10]) + blob(entries[10:]),
        head + blob(entries[:61]) + blob(entries[61:]), head + blob(entries) + b"!",
        head + blob(b"") + blob(entries), head + blob(entries) + blob(b""),
        head + blob(entries)[:-1], head + blob(entries) + blob(opaque(5)),
        head + blob(opaque(100)), head + blob(entries[:41]) + blob(entries[41:]),
        be(PREFIX + PART + 1) + be(1) + blob(opaque(PART + 1)),
        be(PREFIX + 5 * 1025) + be(1025) + blob(opaque(5)) * 1025,
    ):
        yield ASSEMBLE, bad


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("peer", type=Path, help="Perseverance proposal-reference binary")
    parser.add_argument("--blood", type=Path, default=ROOT / "build/proposalbench")
    args = parser.parse_args()
    blood, rust = peers = args.blood.resolve(), args.peer.resolve()
    if blood.samefile(rust):
        parser.error("provide distinct Blood and Rust binaries")
    rng = random.Random(41317)
    lengths = [cross_check(peers, entries) for entries in fixtures(rng)]
    print(f"Cross-assembled {len(lengths)} payloads ({sum(lengths):,} bytes) in both directions.", flush=True)

    for live, (payload, batches) in enumerate(live_streams(rng), 1):
        data = summary(payload) + b"".join(map(blob, batches))
        for peer in peers:
            check(peer, ASSEMBLE, payload, data)
    for refused, (mode, data) in enumerate(malformed(), 1):
        for peer in peers:
            reject(peer, mode, data)

    # Upstream assemble delegates the final exhaustion check to the candidate
    # decoder. Blood checks it at finish, before exposing the assembled frame.
    complete = invoke(0, 0)
    partial = opaque(PART)[:PART - len(complete)]
    data = be(PREFIX + PART) + be(1) + blob(complete + partial)
    reject(blood, ASSEMBLE, data)
    trailing = subprocess.check_output([rust, *ASSEMBLE], input=data)
    reject(rust, SPLIT, trailing)
    reject(rust, ("wire", "decode"), trailing)

    # The benchmark client uses production v1 limits. Developer storage
    # requires an explicit opt-in in the Blood stream package.
    dev = HEADER[:-1] + b"\2" + be(1) + b"\x20" + blob(b"")
    reject(blood, SPLIT, dev)
    reject(blood, ASSEMBLE, summary(dev) + blob(dev[PREFIX:]))
    print(f"Verified {live} live streams, {refused} shared refusals, partial tails and developer limits.")


if __name__ == "__main__":
    main()
