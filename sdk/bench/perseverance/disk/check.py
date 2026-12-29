#!/usr/bin/env python3
"""Check tiny temporary databases and all byte outputs without ranking performance."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("disk", type=Path)
    parser.add_argument("memory", type=Path)
    parser.add_argument("--blood", type=Path)
    args = parser.parse_args()
    peers = [args.disk]
    if args.blood:
        peers.append(args.blood)
    with tempfile.TemporaryDirectory(prefix="check-mempool-") as scratch:
        env = dict(os.environ, TMPDIR=scratch)

        def run(executable, *command, reject=False):
            result = subprocess.run(
                [executable.resolve(), *map(str, command)],
                capture_output=True, env=env, timeout=90,
            )
            if result.returncode != int(reject) or (reject and result.stdout):
                raise RuntimeError(f"{executable} {command} failed: {result.stderr[:500]!r}")
            if any(Path(scratch).iterdir()):
                raise RuntimeError(f"{executable} left scratch files")
            return result.stdout

        for rows, words, barrier in [(1, 0, 0), (2, 8, 1), (3, 32, 2)]:
            pair = run(args.memory, "verify", "persist", words, 251)
            key = bytes([32]) + bytes([2]) * 32
            if not pair.startswith(key) or not pair.endswith(key + bytes([1])):
                raise ValueError("fixture no longer has fixed-width hash fields")
            expected = bytearray()
            for i in range(1, rows + 1):
                new_key = key[:-8] + i.to_bytes(8, "big")
                expected += new_key + pair[len(key) : -len(key) - 1] + new_key + bytes([1])
            for peer in peers:
                got = run(peer, "verify", "disk", rows, words, barrier)
                if got != expected:
                    raise ValueError(f"{peer} returned different rows at barrier {barrier}")
        for rows, words in [(0, 0), (65_537, 0), (1, 4097), (65_536, 4096)]:
            run(args.disk, "verify", "disk", rows, words, 0, reject=True)
    print("Temporary disk peer checks passed")


if __name__ == "__main__":
    main()
