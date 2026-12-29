#!/usr/bin/env python3
"""Measure equal proposal work in alternating, isolated child processes."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import platform
import re
import statistics
import struct
import subprocess
import sys
import tempfile

import replay

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compare import PIN, ROOT, digest, executable, executable_metadata, measure, median_mad, revision


@dataclass(frozen=True)
class Shape:
    mode: str
    count: int
    width: int
    cap: int | None = None
    first: bool = False
    archive: str | None = None

    def command(self, name, repetitions):
        mode = self.mode
        if name == "rust":
            mode = {"shape": "size", "publish-shared": "publish"}.get(mode, mode)
        args = [mode, str(repetitions)] if repetitions is not None else ["verify", mode]
        if self.archive:
            return args
        args += [str(self.count), str(self.width)]
        if self.cap is not None:
            args.append(str(self.cap))
        return args

    @property
    def label(self):
        if self.archive:
            return f"replay({self.archive})"
        cap = f", {self.cap}" if self.cap is not None else ""
        first = "first " if self.first else ""
        return f"{first}{self.mode}({self.count}, {self.width}{cap})"


def shapes(archive=False):
    common = [(1, 8), (128, 8), (4096, 8), (11793, 8), (5, 32768)]
    block = [*common[:2], (1024, 8), *common[2:4], (24751, 0), common[4], (1, 180216)]
    for first in [False, True]:
        for n, words in block:
            yield Shape("propose", n, words, first=first)
    for mode in ("publish", "publish-shared"):
        for n, words in block:
            yield Shape(mode, n, words)
    if archive:
        for label, n, length in zip(replay.LABELS, (1, 2, 72, 3161), (412, 768, 78267, 2555370)):
            yield Shape("replay", n, length, archive=label)
    for mode in ["reserve", "reserve-copy"]:
        for args in [(1, 1), (64, 8), (1024, 8), (1, 32768), (65536, 1, 64),
                     (65536, 1, 4096), (16384, 8)]:
            yield Shape(mode, *args)
    for mode in ["fill", "fill-mixed"]:
        for args in [*common, (4096, 8, 1048576), (11793, 8, 4194304)]:
            yield Shape(mode, *args)
    for mode in ["shape", "size", "encode", "decode", "id", "split", "assemble", "build", "bind"]:
        for args in common:
            yield Shape(mode, *args)


def parse_parts(data, size):
    offset = total = parts = 0
    while offset < len(data):
        length, = struct.unpack_from(">I", data, offset)
        offset += length + 4
        if not 1 <= length <= 1048576 or offset > len(data):
            raise ValueError("invalid batch boundary")
        total += length
        parts += 1
    if total != size - 19 or parts > 1024:
        raise ValueError("invalid total batch length")
    return parts


def work(case, data):
    """Derive the timed counter from actual verification bytes."""
    mode = case.mode
    size = 19 + case.count * (233 + 32 * case.width)
    if mode in ("reserve", "reserve-copy"):
        n = case.count * case.width
        take = n if case.cap is None else min(n, case.cap)
        order = sorted(range(case.count), key=lambda i: ((73 * i + 19) % 251, i), reverse=True)
        if len(data) != take * 8:
            raise ValueError("incorrect reservation length")
        for k, (value,) in enumerate(struct.iter_unpack("<Q", data)):
            if value != k // case.count * case.count + order[k % case.count] + 1:
                raise ValueError(f"incorrect reservation at {k}")
        return sum(v for v, in struct.iter_unpack("<Q", data))
    if mode in ("build", "bind", "propose"):
        return size + data[0] + parse_parts(data[48:], size)
    if mode in ("publish", "publish-shared"):
        return size + parse_parts(data, size)
    if mode == "split":
        return parse_parts(data, size)
    if mode == "id":
        if len(data) != 48:
            raise ValueError("invalid payload ID")
        return data[0]
    if mode in ("size", "shape"):
        entry = 233 + 32 * case.width
        if data != struct.pack(">I", entry) * case.count:
            raise ValueError("invalid entry lengths")
        return size - 19
    if not data.startswith(b"SNCV/PAYLOAD\0\0\1"):
        raise ValueError("invalid v1 frame")
    if mode in ("fill", "fill-mixed"):
        if not 19 <= len(data) <= (case.cap or size):
            raise ValueError("frame exceeds assigned budget")
        return len(data)
    if len(data) != size or struct.unpack_from(">I", data, 15)[0] != case.count:
        raise ValueError("unexpected frame dimensions")
    return case.count if mode == "decode" else size


def verify(case, binaries):
    expected, actual = [
        subprocess.check_output([binaries[name], *case.command(name, None)], timeout=300)
        for name in ("rust", "blood")
    ]
    if not expected or actual != expected:
        k = next((i for i, (a, b) in enumerate(zip(actual, expected)) if a != b),
                 min(len(actual), len(expected)))
        raise ValueError(f"{case.label} differs at byte {k}")
    return digest(expected), work(case, expected)


def calibrate(case, bins, counter, target_ms, source):
    # Stop growing a pair if either side already has a meaningful sample.
    # Large arrays may cost a full validation scan in only one implementation.
    loops = 1
    for _ in range(12):
        times = [measure(case, k, v, loops, counter, source)["ns"] for k, v in bins.items()]
        slow, fast = max(times), min(times)
        if fast >= 2_000_000 or slow >= 10_000_000:
            ns = target_ms * 1_000_000
            return max(1, round(min(ns * loops / fast, 3 * ns * loops / slow)))
        loops *= max(2, min(100, 10_000_000 // slow))
    raise RuntimeError(f"cannot calibrate {case.label}")


def summary(samples, loops):
    result = {}
    for key in ("blood", "rust"):
        rows = [s for pair in samples for s in pair if s["impl"] == key]
        times = sorted(s["ns"] / loops for s in rows)
        t, mad = median_mad(times)
        result[key] = dict(median_ns=t, mad_ns=mad, p95_ns=times[math.ceil(.95 * len(times)) - 1],
                           median_peak_bytes=statistics.median(s["rss_bytes"] for s in rows))
    return result


def record(case, bins, i, args, frames, temp):
    source = None
    extra = {}
    if case.archive:
        frame, ids = frames[case.archive]
        if len(frame) != case.width or len(ids) != case.count * 32:
            raise ValueError("unexpected archive dimensions")
        expected, counter = replay.expected(frame)
        for binary in bins.values():
            for command, want in [(["wire", "replay-ids"], ids), (["verify", "replay"], expected)]:
                if subprocess.check_output([binary, *command], input=frame, timeout=300) != want:
                    raise ValueError(f"{binary} failed {command} on {case.label}")
        sha = digest(expected)
        extra = dict(input_sha256=digest(frame), ids_sha256=digest(ids))
        source = Path(temp) / f"{case.archive}.bin"
        source.write_bytes(frame)
    else:
        sha, counter = verify(case, bins)
    loops = 1 if case.first else calibrate(case, bins, counter, args.target_ms, source)
    for name, binary in bins.items():
        measure(case, name, binary, loops, counter, source)
    pairs = []
    for j in range(args.first_pairs if case.first else args.pairs):
        order = ("blood", "rust") if (i + j) % 2 == 0 else ("rust", "blood")
        pairs.append([measure(case, name, bins[name], loops, counter, source) for name in order])
    stats = summary(pairs, loops)
    b, r = stats["blood"]["median_ns"], stats["rust"]["median_ns"]
    print(f"{case.label:<36} {b:>14,.0f} {r:>14,.0f} {r / b:>7.2f}x", flush=True)
    return dict(case=asdict(case), verify_sha256=sha, repetitions=loops, counter=counter,
                summary=stats, samples=pairs, **extra)


def now():
    return datetime.now(timezone.utc).isoformat()


def verify_peers(bins):
    """Refuse accidental A/A, swapped roles and stale reference builds."""
    metadata = executable_metadata(bins)
    identities = dict(blood="proposalbench blood", rust=f"proposal-reference {PIN}")
    for name, binary in bins.items():
        try:
            descriptor = subprocess.check_output(
                [binary, "--implementation"], text=True, timeout=10, stderr=subprocess.PIPE
            ).strip()
        except subprocess.SubprocessError as err:
            raise ValueError(f"cannot identify {name} executable {binary}, rebuild the benchmark") from err
        if descriptor != identities[name]:
            raise ValueError(f"expected {identities[name]}, got {descriptor!r}")
        metadata[name]["implementation"] = descriptor
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", type=Path, default=ROOT / "build/proposalbench")
    parser.add_argument("--peer", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=10)
    parser.add_argument("--first-pairs", type=int, default=40)
    parser.add_argument("--target-ms", type=int, default=100)
    parser.add_argument("--archive", type=Path, help="pinned cairo-vm-lean archive or oracle directory")
    parser.add_argument("--modes", help="restrict to a comma-separated list of modes")
    parser.add_argument("--revision", help="commit of an exported source archive without Git metadata")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if any(n < 2 or n % 2 for n in (args.pairs, args.first_pairs)) or not 1 <= args.target_ms <= 10000:
        parser.error("pair counts must be positive and even, target-ms must be in 1..10000")
    if args.revision and (not re.fullmatch("[0-9a-f]{40}", args.revision) or
                          (ROOT / ".git").exists() and args.revision != revision()):
        parser.error("invalid or mismatched revision")
    selected = list(shapes(args.archive is not None))
    if args.modes:
        wanted = set(args.modes.split(","))
        if wanted - {s.mode for s in selected}:
            parser.error("unknown mode")
        selected = [s for s in selected if s.mode in wanted]
    bins = dict(blood=executable(args.blood), rust=executable(args.peer))
    try:
        metadata = verify_peers(bins)
    except ValueError as err:
        parser.error(str(err))
    meta = dict(started=now(), revision=args.revision or revision(), reference=PIN,
                system=platform.system(), machine=platform.machine(), os_release=platform.release(),
                cpu_count=os.cpu_count(), pairs=args.pairs, first_pairs=args.first_pairs,
                target_ms=args.target_ms, executables=metadata)
    if sys.platform == "darwin":
        meta["cpu"] = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    frames = {}
    if any(c.archive for c in selected):
        frames = {k: (data, ids) for k, data, ids in replay.inputs(args.archive)}
        meta["archive_sha256"] = replay.SHA256
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(args.out.suffix + ".partial")
    results = []

    def save():
        tmp.write_text(json.dumps(dict(meta=meta, results=results), separators=(",", ":")) + "\n")

    print(f"{'Whole operation':<36} {'Blood ns':>14} {'Rust ns':>14} {'Rust/B':>8}", flush=True)
    with tempfile.TemporaryDirectory(prefix="proposal-inputs-") as temp:
        for i, case in enumerate(selected):
            results.append(record(case, bins, i, args, frames, temp))
            save()
    for name, binary in bins.items():
        if digest(binary.read_bytes()) != meta["executables"][name]["sha256"]:
            raise RuntimeError(f"{name} changed during measurement")
    meta["finished"] = now()
    save()
    tmp.replace(args.out)


if __name__ == "__main__":
    main()
