#!/usr/bin/env python3
"""Exercise the independent Rust peer's fixture and counter contracts."""

import argparse
from hashlib import sha256
from pathlib import Path
import struct
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    peer = parser.parse_args().peer.resolve()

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
    print("Perseverance peer checks passed")


if __name__ == "__main__":
    main()
