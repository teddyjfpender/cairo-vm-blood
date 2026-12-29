#!/usr/bin/env python3
"""Compare the reference and Blood /tx/1 codecs, without measuring time."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import random
import struct
import subprocess

REQUEST, RESPONSE = "request", "response"
PUSH, ANNOUNCE, REQUEST_HASHES, REPLY, ACK = range(1, 6)
NETWORK = bytes([0x11]) * 48 + bytes([0x22]) * 32
PRIME = 2**251 + 17 * 2**192 + 1
MAX_PUSH = 256 * 1024
MAX_ITEM = 4_089_446 + 64 * 1024


def frame(kind, body=b""):
    return struct.pack(">4sHBB80sI", b"PVTX", 1, kind, 0, NETWORK, len(body)) + body


def item(tag, payload):
    return struct.pack(">BI", tag, len(payload)) + payload


def items(kind, entries):
    return frame(kind, struct.pack(">H", len(entries)) + b"".join(entries))


def hashes(kind, values):
    raw = b"".join(x.to_bytes(32, "big") for x in values)
    return frame(kind, struct.pack(">H", len(values)) + raw)


def examples():
    invoke, deploy, declare = [item(k, b"opaque" + bytes([k])) for k in (1, 2, 3)]
    return [
        (REQUEST, items(PUSH, [invoke, deploy])),
        (REQUEST, hashes(ANNOUNCE, [0, 1, 2**64, PRIME - 1])),
        (REQUEST, hashes(REQUEST_HASHES, [1, 2**128, PRIME - 1])),
        (RESPONSE, items(REPLY, [declare, invoke, deploy])),
        (RESPONSE, frame(ACK)),
    ]


def vectors():
    """Explicit expected verdicts from the profile, including exact limits."""
    for direction, wire in examples():
        other = RESPONSE if direction == REQUEST else REQUEST
        label = f"kind-{wire[6]}"
        yield label, direction, wire, True
        yield label + "-direction", other, wire, False
        yield label + "-short", direction, wire[:-1], False
        yield label + "-trailing", direction, wire + b"x", False
        yield label + "-extra-body", direction, frame(wire[6], wire[92:] + b"x"), False

    wire = examples()[0][1]
    for offset in range(92):
        yield f"header-cut-{offset}", REQUEST, wire[:offset], False
    for offset in (0, 3, 4, 5, 6, 7, 8, 55, 56, 87, 88, 91):
        bad = bytearray(wire)
        bad[offset] ^= 0x80
        yield f"header-flip-{offset}", REQUEST, bytes(bad), False

    for kind, cap in [(ANNOUNCE, 256), (REQUEST_HASHES, 64)]:
        for label, values, valid in [
            ("one", [0], True),
            ("full", range(cap), True),
            ("empty", [], False),
            ("over", range(cap + 1), False),
            ("duplicate", [1, 1], False),
            ("descending", [2, 1], False),
            ("last-duplicate", [0, 1, 2, 2], False),
            ("prime-minus-one", [PRIME - 1], True),
            ("prime", [PRIME], False),
            ("prime-plus-one", [PRIME + 1], False),
            ("too-large", [2**256 - 1], False),
        ]:
            yield f"hash-{kind}-{label}", REQUEST, hashes(kind, values), valid
        yield f"hash-{kind}-short", REQUEST, frame(kind, b"\0\1" + bytes(31)), False

    for kind, direction in [(PUSH, REQUEST), (REPLY, RESPONSE)]:
        tiny = item(1, b"x")
        for count in (0, 1, 64, 65):
            valid = count <= 64 and (count > 0 or kind == REPLY)
            yield f"items-{kind}-{count}", direction, items(kind, [tiny] * count), valid
        for tag in (0, 1, 2, 3, 4, 255):
            valid = tag in (1, 2) or (tag == 3 and kind == REPLY)
            msg = items(kind, [tiny, item(tag, b"x")])
            yield f"items-{kind}-tag-{tag}", direction, msg, valid
        for label, body in [
            ("missing-count", b""),
            ("huge-count", b"\xff\xff"),
            ("zero-length", b"\0\1" + item(1, b"") + b"x"),
            ("bad-length", b"\0\1\1\xff\xff\xff\xffx"),
            ("truncated", b"\0\1" + item(1, b"xx")[:-1]),
        ]:
            yield f"items-{kind}-{label}", direction, frame(kind, body), False

    # 92 envelope bytes, count u16 and one item header (kind u8 + length u32).
    for kind, direction, tag, cap in [
        (PUSH, REQUEST, 1, MAX_PUSH - 99),
        (REPLY, RESPONSE, 3, MAX_ITEM),
    ]:
        for size in (cap - 1, cap, cap + 1):
            msg = items(kind, [item(tag, bytes([0xA5]) * size)])
            yield f"limit-{kind}-{size}", direction, msg, size <= cap
    yield "two-large-items", RESPONSE, items(
        REPLY, [item(3, bytes(MAX_ITEM - 5)), item(2, b"x")]
    ), False


def upstream(checkout):
    """Replay Perseverance's recorded envelopes on the driver's fixed test network."""
    if not checkout:
        return
    fixtures = checkout / "protocol/profiles/tx-gossip-profile/tests/fixtures/tx-gossip-v1.json"
    rows = json.loads(fixtures.read_text())
    binding = rows["network"]
    network = bytes.fromhex(binding["genesis_id"] + binding["chain_id"])
    for key, valid in (("positive", True), ("negative", False)):
        for row in rows[key]:
            if "hex" in row:
                wire = bytearray.fromhex(row["hex"])
                # Rebind just the network fields. XOR retains any flipped bits
                # in wrong-genesis and wrong-chain fixtures.
                for i in range(min(80, len(wire) - 8)):
                    wire[8 + i] ^= network[i] ^ NETWORK[i]
                wire = bytes(wire)
            else:
                wire = bytes(row["zeros"])
            yield "upstream-" + row["name"], row["direction"], wire, valid


def mutations(seed, count):
    """Mix arbitrary mutations with valid randomized frames of all five kinds."""
    rng = random.Random(seed)
    for i in range(count):
        kind = i % 5 + 1
        direction = REQUEST if kind < REPLY else RESPONSE
        if kind in (PUSH, REPLY):
            entries = [
                item(rng.randint(1, 2 if kind == PUSH else 3), rng.randbytes(rng.randint(1, 192)))
                for _ in range(rng.randint(int(kind == PUSH), 12))
            ]
            wire = items(kind, entries)
        elif kind == ACK:
            wire = frame(ACK)
        else:
            values = sorted({rng.randrange(PRIME) for _ in range(rng.randint(1, 32))})
            wire = hashes(kind, values)
        valid = True
        if i // 5 % 6:
            valid = None
            # Some edits to opaque bytes leave the wire valid. Use the reference verdict.
            pos = rng.randrange(92 if len(wire) > 92 and rng.randrange(2) else 0, len(wire))
            data = bytearray(wire)
            edit = i // 5 % 6
            if edit == 1:
                data[pos] ^= 1 << rng.randrange(8)
            elif edit == 2:
                del data[pos:]
            elif edit == 3:
                data[pos:pos] = rng.randbytes(rng.randint(1, 12))
            elif edit == 4:
                data[pos : pos + 8] = rng.randbytes(8)
            else:
                data[92:94] = rng.randbytes(2)
            if len(data) >= 92 and rng.randrange(2):
                data[88:92] = struct.pack(">I", len(data) - 92)
            wire = bytes(data)
        yield f"seed-{seed}-case-{i}", direction, wire, valid


def verdict(peer, label, direction, wire):
    result = subprocess.run(
        [peer, "wire", direction], input=wire, capture_output=True, timeout=30
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(f"{peer} {label} exited {result.returncode}: {result.stderr[:200]!r}")
    accepted = result.returncode == 0
    if result.stdout != (wire if accepted else b""):
        raise ValueError(f"{peer} {label} returned unexpected output bytes")
    return accepted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust", type=Path)
    parser.add_argument("blood", type=Path)
    parser.add_argument("--checkout", type=Path, help="also replay the upstream fixture JSON")
    parser.add_argument("--seed", type=lambda x: int(x, 0), default=0x50565458)
    parser.add_argument("--mutations", type=int, default=300)
    args = parser.parse_args()
    if args.mutations < 0:
        parser.error("--mutations must be nonnegative")
    total = accepted = explicit = 0
    for cases in (vectors(), upstream(args.checkout), mutations(args.seed, args.mutations)):
        for label, direction, wire, expected in cases:
            rust = verdict(args.rust.resolve(), label, direction, wire)
            blood = verdict(args.blood.resolve(), label, direction, wire)
            if rust != blood or (expected is not None and rust != expected):
                raise ValueError(
                    f"{label} {direction} sha256={sha256(wire).hexdigest()} "
                    f"expected={expected}, Rust={rust}, Blood={blood}"
                )
            total += 1
            accepted += int(rust)
            explicit += int(expected is not None)
    print(
        f"PVTX v1 passed {total} cases ({accepted} accepted, {total - accepted} rejected, "
        f"{explicit} with independent verdicts, seed {args.seed:#x})"
    )


if __name__ == "__main__":
    main()
