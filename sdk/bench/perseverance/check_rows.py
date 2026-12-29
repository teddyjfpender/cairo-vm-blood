#!/usr/bin/env python3
"""Compare canonical mc-db rows with independently constructed SDK values."""

import argparse
from hashlib import sha256
from pathlib import Path
import random
import subprocess

KINDS = {"invoke": 0, "handler": 1, "declare": 2, "declare-class": 2, "deploy": 3}
SEEDS = (
    0, 1, 2, 3, 4, 5, 6, 7, 249, 250, 251, 252, 255, 256,
    65535, 65536, 2**32 - 1, 2**32, 2**64 - 2, 2**64 - 1,
)


# Fingerprints from packing the integer tags, felts, limits, lists and fee
# fields independently in Python. Each kind uses a different width boundary.
FINGERPRINTS = {
    ("invoke", 1): "0ae1cbdf4b4c2f23f29319d6c2afcf2a5501a9d0054769fdf141164552c049f6",
    ("deploy", 251): "2a421c8e80da80fedae8c4db8fe672d10358943b646853951622fa062ad13c10",
    ("handler", 2**64 - 1): "91f94556fbf048b4f21a1e7f7f844c55e5c599dc517da8e4ae3da94a2c7c8879",
    ("declare", 65536): "ff85cd44d7554704c496af1d371cc10d157c167c1bb2224beeeb7c7b61e8a23d",
}


def split_pair(raw, tag, seed):
    # Compact key, variant, repeated transaction hash and charge-fee flag.
    compact = seed.to_bytes(8, "big").lstrip(b"\0") or b"\0"
    expected = bytes(range(1, 33)) if seed & 1 else compact
    key = bytes([len(expected)]) + expected
    if not raw.startswith(key + bytes([tag])) or not raw.endswith(key + bytes([bool(seed & 4)])):
        raise ValueError(f"unexpected key, tag or suffix for variant {tag} seed {seed}")
    return key, raw[len(key):]


def check_class_pair(plain, opaque, seed):
    # A declared class is unframed. The actual ConvertedClass serializer
    # inserts its bytes between the option tag and the key/boolean suffix.
    key_len = plain[0] + 1
    pos = len(plain) - key_len - 2
    if (
        len(opaque) <= len(plain)
        or plain[pos] != 0
        or opaque[pos] != 1
        or plain[:pos] != opaque[:pos]
        or not opaque.endswith(plain[pos + 1:])
    ):
        raise ValueError(f"declare class framing mismatch for seed {seed}")


def check_invalid(blood, key, value, kind):
    # SDK decoder only, without comparing against the expected fixture.
    malformed = {
        "mismatched hash": key[:-1] + bytes([key[-1] ^ 1]) + value,
        "truncated fee flag": key + value[:-1],
        "trailing byte": key + value + b"\x00",
        "invalid fee flag": key + value[:-1] + b"\x02",
        "unknown payload": key + b"\x04" + value[1:],
        "noncanonical key": bytes([len(key)]) + b"\x00" + key[1:] + value,
    }
    for label, raw in malformed.items():
        result = subprocess.run(
            [blood, "row", "recode", "0"], input=raw, capture_output=True, timeout=30
        )
        if result.returncode != 1 or result.stdout:
            raise ValueError(f"{kind} {label} should be rejected with no output")
    return len(malformed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    parser.add_argument("blood", type=Path)
    parser.add_argument("--random-seeds", type=int, default=12)
    args = parser.parse_args()
    if args.random_seeds < 0:
        parser.error("--random-seeds must be nonnegative")
    rust, blood = args.peer.resolve(), args.blood.resolve()
    rng = random.Random(0x6D632D6462)
    seeds = [*SEEDS, *(rng.getrandbits(64) for _ in range(args.random_seeds))]
    rejections = 0
    for seed in seeds:
        fixtures = {}
        for kind, tag in KINDS.items():
            command = ["row", kind, str(seed)]
            raw = subprocess.check_output([rust, *command], timeout=30)
            key, value = split_pair(raw, tag, seed)
            fingerprint = FINGERPRINTS.get((kind, seed))
            if fingerprint and sha256(raw).hexdigest() != fingerprint:
                raise ValueError(f"independent fingerprint mismatch for {kind} {seed}")
            result = subprocess.run(
                [blood, *command], input=raw, capture_output=True, timeout=30
            )
            if result.returncode or result.stdout != raw:
                raise ValueError(
                    f"row {kind} {seed} mismatch, exit {result.returncode}, "
                    f"Rust/Blood sizes {len(raw)}/{len(result.stdout)}, {result.stderr[:200]!r}"
                )
            if seed == 2:
                rejections += check_invalid(blood, key, value, kind)
            fixtures[kind] = raw
        check_class_pair(fixtures["declare"], fixtures["declare-class"], seed)

    print(
        f"Passed {len(seeds) * len(KINDS)} byte-identical rows across all payloads "
        f"and {rejections} SDK rejection checks"
    )


if __name__ == "__main__":
    main()
