#!/usr/bin/env python3
"""Compare production v1 payloads across Blood and Perseverance, outside timing.

From the repository root, set ref to the pinned checkout in reference/README.md.

    mkdir -p build
    (cd sdk && blood build proposalbench.main --release --opt 3 -o ../build/proposalbench)
    peer=$(python3 sdk/bench/proposal/reference/build.py "$ref")
    python3 sdk/bench/proposal/check_payload.py "$peer"

Python emits mixed frames independently. Both peers must preserve every accepted
byte and match hashlib's SHA3-384 identity. These are codec fixtures. Signatures,
declarations and handler fields carry opaque values without execution semantics.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import random
import subprocess

ROOT = Path(__file__).resolve().parents[3]
HEADER = b"SNCV/PAYLOAD\0\0\1"
FIRST_ENTRY = len(HEADER) + 4
DOMAIN = b"L1PQ/v1/payload\0"
MAX_FELT = (1 << 251) + (17 << 192)


def be(value, size=4):
    return value.to_bytes(size, "big")


class Fixtures:
    """Deterministic typed lists, flags, classes and transaction bodies."""

    def __init__(self, seed):
        self.rng = random.Random(seed)

    def felt(self):
        if self.rng.random() < 0.08:
            return be(MAX_FELT, 32)
        width = self.rng.choice([0, 1, 64, 100, 127, 251, 251])
        return be(self.rng.getrandbits(width), 32)

    def words(self, minimum=0):
        count = self.rng.randrange(minimum, 16)
        return be(count) + b"".join(self.felt() for _ in range(count))

    def flag(self):
        return be(self.rng.randrange(2), 1)

    def entry_points(self):
        count = self.rng.randrange(5)
        return be(count) + b"".join(self.felt() + self.rng.randbytes(8) for _ in range(count))

    def fees(self):
        # Two mandatory (u64, u128) bounds, optional L1 data gas, tip and paymaster data.
        present = self.flag()
        return (self.rng.randbytes(48) + present + self.rng.randbytes(24 * present[0])
                + self.rng.randbytes(8) + self.words())

    def account(self):
        return self.fees() + self.words() + self.flag() + self.flag()

    def invoke(self):
        facts = self.flag()
        return (self.felt() + self.words() + self.words() + self.felt() + self.account()
                + facts + (self.words(1) if facts[0] else b""))

    def declare(self):
        version = bytes(self.rng.randrange(128) for _ in range(self.rng.randrange(13)))
        abi = self.rng.choice(["", "[]", "漢字🧪", "v1\0x"]).encode()
        return (self.felt() + self.felt() + self.words() + self.felt() + self.felt()
                + self.account() + self.words() + be(len(version), 2) + version
                + self.entry_points() + self.entry_points() + self.entry_points()
                + be(len(abi)) + abi)

    def deploy(self):
        return (self.words() + self.felt() + self.felt() + self.words() + self.felt()
                + self.fees() + self.flag() + self.flag())

    def handler(self):
        return (self.felt() + self.rng.randbytes(8) + self.felt() + self.felt()
                + self.words() + self.rng.randbytes(16))

    def entry(self, tag):
        body = {1: self.invoke, 2: self.declare, 3: self.deploy, 16: self.handler}[tag]()
        return be(tag, 1) + be(len(body)) + body

    def frame(self):
        tags = [1, 2, 3, 16] * self.rng.randint(1, 3)
        self.rng.shuffle(tags)
        return HEADER + be(len(tags)) + b"".join(map(self.entry, tags))

    def variants(self, payload):
        # A changed byte can be valid. Compare the two decisions either way.
        at = self.rng.randrange(len(payload))
        byte = be(payload[at] ^ self.rng.randrange(1, 256), 1)
        yield f"changed byte {at}", payload[:at] + byte + payload[at + 1:], None
        yield "truncation", payload[:self.rng.randrange(len(payload))], False
        yield "trailing byte", payload + b"\0", False
        position = FIRST_ENTRY + 1
        yield "invalid body length", payload[:position] + be(0xffffffff) + payload[position + 4:], False


def check(peers, frame, expected, label):
    digest = hashlib.sha3_384(DOMAIN + frame).digest()
    for peer in peers:
        for mode, output in (("decode", frame), ("id", digest)):
            result = subprocess.run([peer, "wire", mode], input=frame, capture_output=True, timeout=30)
            accepted = result.returncode == 0
            if result.returncode not in (0, 1):
                raise ValueError(f"{label}, {peer} {mode} exited {result.returncode}")
            if expected is None:
                expected = accepted
            if accepted != expected:
                raise ValueError(f"{label}, {peer} {mode} expected accepted={expected}, got {accepted}")
            wanted = output if accepted else b""
            if result.stdout != wanted:
                raise ValueError(f"{label}, {peer} {mode} returned different bytes")
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("peer", type=Path, help="Perseverance proposal-reference binary")
    parser.add_argument("--blood", type=Path, default=ROOT / "build/proposalbench")
    parser.add_argument("--seed", type=int, default=20261229)
    parser.add_argument("--cases", type=int, default=40)
    args = parser.parse_args()
    peers = (args.peer.resolve(), args.blood.resolve())
    if peers[0].samefile(peers[1]):
        parser.error("provide distinct Blood and Rust binaries")
    if args.cases < 1:
        parser.error("--cases must be positive")

    fixtures = Fixtures(args.seed)
    changed = accepted = rejected = 0
    for i in range(args.cases):
        payload = fixtures.frame()
        label = f"seed {args.seed}, case {i}"
        check(peers, payload, True, label)
        for name, data, expected in fixtures.variants(payload):
            valid = check(peers, data, expected, f"{label}, {name}")
            if expected is None:
                changed += 1
                accepted += int(valid)
            else:
                rejected += 1
    print(f"Verified {args.cases} mixed frames, {changed} byte changes ({accepted} accepted) "
          f"and {rejected} required refusals with seed {args.seed}.")


if __name__ == "__main__":
    main()
