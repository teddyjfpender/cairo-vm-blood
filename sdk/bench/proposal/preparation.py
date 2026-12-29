#!/usr/bin/env python3
"""Measure only Blood's transaction-ID preparation on the pinned mainnet inputs."""

import argparse
import json
from pathlib import Path
import re
import subprocess

from run import ROOT, digest, executable, now, replay, revision


WORKERS = (1, 2, 4, 8, 16)
LOOPS = dict(zip(replay.LABELS, (2000, 80, 60, 2), strict=True))


def order():
    """Twice in every position, with the order also reversed."""
    for i in range(len(WORKERS)):
        row = WORKERS[i:] + WORKERS[:i]
        yield row
        yield row[::-1]


def run(binary, archive, commit):
    info = dict(started=now(), revision=commit, archive_sha256=replay.SHA256,
                sha256=digest(binary.read_bytes()))
    results = []
    for label, data, expected in replay.inputs(archive):
        count = LOOPS[label]
        samples = []
        for row in order():
            for workers in row:
                raw = subprocess.check_output(
                    [binary, "prepare", str(workers), str(count)], input=data, timeout=120
                )
                elapsed = int.from_bytes(raw[:8], "big")
                if elapsed == 0 or raw[8:] != expected:
                    raise ValueError(f"ID or timer mismatch for {label} at width {workers}")
                samples.append(dict(workers=workers, ns=elapsed))
        results.append(dict(archive=label, repetitions=count, input_sha256=digest(data),
                            ids_sha256=digest(expected), samples=samples))
        print(f"{label}  {len(expected)//32} IDs × {len(samples)} timed processes", flush=True)
    if digest(binary.read_bytes()) != info["sha256"]:
        raise RuntimeError("executable changed during measurement")
    info["finished"] = now()
    return dict(meta=info, results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="oracle directory or pinned fixture")
    parser.add_argument("--blood", type=Path, default=ROOT / "build/proposalbench")
    parser.add_argument("--revision", help="source revision for an exported source tree")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    commit = args.revision or revision()
    if not re.fullmatch("[0-9a-f]{40}", commit) or ((ROOT / ".git").exists() and commit != revision()):
        parser.error("invalid or mismatched revision")
    doc = run(executable(args.blood), args.archive, commit)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
