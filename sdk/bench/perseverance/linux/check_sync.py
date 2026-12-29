#!/usr/bin/env python3
"""Verify additional journal/WAL data-sync calls in fresh three-row Linux runs."""

import argparse
from collections import Counter
import os
from pathlib import Path
import re
import subprocess
import tempfile

CALL = re.compile(r"^(fdatasync|fsync)\(\d+<(.+)>\)\s+= 0$")


def sample(executable, barrier, tracer):
    with tempfile.TemporaryDirectory(prefix="sdk-sync-", dir="/tmp") as directory:
        root = Path(directory)
        # One trace per child thread prevents interleaved unfinished syscalls.
        result = subprocess.run(
            [
                tracer, "-ff", "-qq", "-y", "-e", "trace=fsync,fdatasync",
                "-o", str(root / "calls"), str(executable.resolve()),
                "verify", "disk", "3", "8", str(barrier),
            ],
            env=dict(os.environ, TMPDIR=directory),
            capture_output=True, check=True, timeout=90,
        )
        if not result.stdout:
            raise ValueError("missing readback bytes")
        counts = Counter()
        for trace in root.glob("calls.*"):
            for line in trace.read_text().splitlines():
                if not line.startswith(("fdatasync(", "fsync(")):
                    continue
                match = CALL.fullmatch(line)
                if not match:
                    raise ValueError(f"failed or unrecognized sync call: {line}")
                name, path = match.groups()
                if path.endswith(".log"):
                    group = "data"
                elif path.endswith("/db") or Path(path).name.lstrip(".").startswith("starknet-bench-"):
                    group = "directory"
                else:
                    group = "other"
                counts[(group, name)] += 1
        if not counts:
            raise ValueError("no sync calls recorded")
        return result.stdout, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("disk", type=Path)
    parser.add_argument("--blood", type=Path)
    parser.add_argument("--strace", default="strace")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("run as the unprivileged build user")
    expected = None
    for peer in [args.disk] + ([args.blood] if args.blood else []):
        baseline = None
        for barrier, extra in [(0, 0), (1, 3), (2, 2), (3, 1)]:
            output, calls = sample(peer, barrier, args.strace)
            if expected is None:
                expected = output
            if expected != output:
                raise ValueError(f"{peer} returned different rows with barrier {barrier}")
            if baseline is None:
                baseline = calls
            print(
                f"{peer.name} barrier={barrier} "
                f"log fdatasync={calls['data', 'fdatasync']} "
                f"log fsync={calls['data', 'fsync']} "
                f"directory fsync={calls['directory', 'fsync']} "
                f"other syncs={sum(n for (group, _), n in calls.items() if group == 'other')}"
            )
            delta = calls["data", "fdatasync"] - baseline["data", "fdatasync"]
            if delta != extra or calls["data", "fsync"] != baseline["data", "fsync"]:
                raise ValueError(f"expected {extra} extra fdatasync calls on the log")
    print("Linux log barrier checks passed")


if __name__ == "__main__":
    main()
