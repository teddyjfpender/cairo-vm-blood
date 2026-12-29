#!/usr/bin/env python3
"""Paired, process-isolated comparisons. Refuse to time unequal results."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import statistics
import struct
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic_ns

ROOT = Path(__file__).resolve().parents[2]
PIN = "baafacf8c9a62832d825d9c4b7d08b05399e36e4"


@dataclass(frozen=True)
class Case:
    mode: str
    a: int
    b: int
    barrier: int = 0

    def command(self, name: str, repetitions: int | None) -> list[str]:
        mode = "relay" if self.mode == "relay-items" and name == "rust" else self.mode
        start = ["verify", mode] if repetitions is None else [mode]
        if self.mode == "disk":
            return [*start, str(self.a), str(self.b), str(self.barrier)]
        if repetitions is not None:
            start.append(str(repetitions))
        return [*start, str(self.a), str(self.b)]

    @property
    def unit_count(self) -> int:
        if self.mode in ("admission", "gaps"):
            return self.a * self.b
        if self.mode == "seen":
            return self.b
        if self.mode.startswith("relay") or self.mode == "disk":
            return self.a
        return 1

    @property
    def label(self) -> str:
        label = f"{self.mode}({self.a}, {self.b}"
        if self.mode == "disk":
            label += f", {self.barrier}"
        return label + ")"


def cases(extended: bool) -> list[Case]:
    result = []
    for mode in ("admission", "gaps"):
        sizes = [(1, 1), (64, 8), (1024, 8), (16384, 8)]
        if extended:
            sizes.extend([(1, 32768), (65536, 1), (65536, 16)])
        result.extend(Case(mode, a, b) for a, b in sizes)
    for mode in ("persist", "restore"):
        sizes = [(0, 250), (8, 251), (256, 65536), (4096, 2**32)]
        if extended:
            sizes.extend([(65536, 2**64 - 1), (524288, 0)])
        result.extend(Case(mode, a, b) for a, b in sizes)
    for mode in ("relay", "relay-items"):
        sizes = [(1, 512), (8, 512), (64, 512), (64, 2048)]
        if extended:
            sizes.extend([(1, 262045), (64, 4089)])
        result.extend(Case(mode, a, b) for a, b in sizes)
    result.extend([Case("seen", 1, 12), Case("seen", 64, 8192), Case("seen", 4096, 131072)])
    if extended:
        result.append(Case("seen", 32768, 1048576))
    for rows, words in [(128, 8), (4096, 32)]:
        for barrier in (0, 64):
            result.append(Case("disk", rows, words, barrier))
    result.append(Case("disk", 64, 8, 1))
    return result


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check(case: Case, binaries: dict[str, Path]) -> tuple[str, int]:
    def run(name: str) -> bytes:
        return subprocess.check_output(
            [binaries[name], *case.command(name, None)], timeout=300
        )

    expected, actual = run("rust"), run("blood")
    if not expected or actual != expected:
        offset = next((i for i, pair in enumerate(zip(actual, expected)) if pair[0] != pair[1]),
                      min(len(expected), len(actual)))
        raise ValueError(f"{case.label} disagrees at byte {offset}, sizes {len(expected)}/{len(actual)}")
    counter = len(expected)
    if case.mode in ("admission", "gaps"):
        n = case.unit_count
        if len(expected) != n * 8:
            raise ValueError(f"{case.label} did not drain all entries")
        counter = n * (n + 1) // 2
    if case.mode == "seen":
        if len(expected) != case.b + 16:
            raise ValueError(f"{case.label} wrong event count")
        counter = sum(expected[:-16]) + sum(struct.unpack("<QQ", expected[-16:]))
    return digest(expected), counter


def measure(case: Case, name: str, binary: Path, repetitions: int, counter: int,
            source: Path | None = None) -> dict:
    # wait4 gives this child's high water mark. RUSAGE_CHILDREN would retain
    # the largest earlier process and bias smaller/later samples.
    argv = [str(binary), *case.command(name, repetitions)]
    with tempfile.TemporaryFile() as output:
        actions = [(os.POSIX_SPAWN_DUP2, output.fileno(), 1)]
        if source is not None:
            actions.append((os.POSIX_SPAWN_OPEN, 0, str(source), os.O_RDONLY, 0))
        start = monotonic_ns()
        pid = os.posix_spawn(argv[0], argv, os.environ, file_actions=actions)
        _, status, usage = os.wait4(pid, 0)
        wall = monotonic_ns() - start
        output.seek(0)
        raw = output.read()
    if os.waitstatus_to_exitcode(status) != 0:
        raise RuntimeError(f"{name} failed on {case.label} ({status})")
    ns, work = map(int, raw.split())
    if ns <= 0 or work != repetitions * counter:
        raise ValueError(f"{name} {case.label} invalid time or work count {raw!r}")
    rss = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    return dict(impl=name, ns=ns, work=work, rss_bytes=rss, wall_ns=wall)


def calibrate(case: Case, binaries: dict[str, Path], counter: int, target_ms: int) -> int:
    if case.mode == "disk":
        return 1
    count = 1
    # Time the same repetition count in both processes. Only use calibration
    # to reach a minimum sample duration on the faster side.
    for _ in range(9):
        fast = min(measure(case, name, binary, count, counter)["ns"]
                   for name, binary in binaries.items())
        if fast >= 5_000_000:
            return max(1, round(count * target_ms * 1_000_000 / fast))
        count *= min(1000, max(2, 6_000_000 // fast))
    raise RuntimeError(f"unable to calibrate {case.label}")


def median_mad(xs: list[float]) -> tuple[float, float]:
    center = statistics.median(xs)
    return center, statistics.median(abs(v - center) for v in xs)


def compare(case: Case, executables: dict[str, Path], args, first: int) -> dict:
    binaries = dict(blood=executable(args.blood),
                    rust=executables["disk" if case.mode == "disk" else "rust"])
    sha, counter = check(case, binaries)
    count = calibrate(case, binaries, counter, args.target_ms)
    for name, binary in binaries.items():
        measure(case, name, binary, count, counter)
    samples = []
    for pair in range(args.pairs):
        names = ("blood", "rust") if (pair + first) % 2 == 0 else ("rust", "blood")
        samples.append([measure(case, name, binaries[name], count, counter) for name in names])
    stats = {}
    for name in binaries:
        rows = [s for pair in samples for s in pair if s["impl"] == name]
        times = [s["ns"] / (count * case.unit_count) for s in rows]
        t, mad = median_mad(times)
        stats[name] = dict(median_ns=t, mad_ns=mad,
                           median_peak_bytes=statistics.median(s["rss_bytes"] for s in rows))
    ratio = stats["rust"]["median_ns"] / stats["blood"]["median_ns"]
    # A direct speed ratio would compare different durability primitives.
    comparison = "syncs differ" if sys.platform == "darwin" and case.barrier else f"{ratio:.2f}x"
    print(f"{case.label:<32} {stats['blood']['median_ns']:>12,.1f} {stats['rust']['median_ns']:>12,.1f}"
          f" {comparison:>8}", flush=True)
    return dict(case=asdict(case), verify_sha256=sha, repetitions=count, counter=counter,
                units_per_cycle=case.unit_count, summary=stats, samples=samples)


def executable(path: Path) -> Path:
    p = path.resolve(strict=True)
    if not p.is_file() or not os.access(p, os.X_OK):
        raise ValueError(f"not an executable file: {p}")
    return p


def executable_metadata(binaries: dict[str, Path]) -> dict:
    result = {}
    seen = set()
    for name, binary in binaries.items():
        sha = digest(binary.read_bytes())
        if sha in seen:
            raise ValueError("comparison requires distinct executables")
        seen.add(sha)
        result[name] = dict(sha256=sha, size=binary.stat().st_size)
    return result


def revision() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--blood", type=Path, default=ROOT / "build/sdkbench")
    p.add_argument("--peer", type=Path, required=True)
    p.add_argument("--disk", type=Path, help="include the optional mc-db process")
    p.add_argument("--modes", help="comma-separated list, e.g. admission,gaps")
    p.add_argument("--pairs", type=int, default=8)
    p.add_argument("--target-ms", type=int, default=150)
    p.add_argument("--extended", action="store_true", help="up to 1,048,576 transactions, several GiB of RAM")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--revision", help="full SDK commit for exported source trees without Git metadata")
    args = p.parse_args()
    if args.pairs < 2 or args.pairs % 2 or not 1 <= args.target_ms <= 10000:
        p.error("pairs must be positive and even, target-ms must be 1..10000")
    if args.revision is not None:
        if not re.fullmatch("[0-9a-f]{40}", args.revision):
            p.error("--revision must be a full lowercase commit ID")
        if (ROOT / ".git").exists() and args.revision != revision():
            p.error("--revision disagrees with the checkout")
    binaries = dict(blood=executable(args.blood), rust=executable(args.peer))
    if args.disk:
        binaries["disk"] = executable(args.disk)
    selected = cases(args.extended)
    if not args.disk:
        selected = [c for c in selected if c.mode != "disk"]
    if args.modes:
        modes = set(args.modes.split(","))
        unknown = modes - {c.mode for c in selected}
        if unknown:
            p.error(f"unavailable modes {sorted(unknown)}")
        selected = [c for c in selected if c.mode in modes]
    if not any(c.mode == "disk" for c in selected):
        binaries.pop("disk", None)
    if all(c.mode == "disk" for c in selected):
        binaries.pop("rust", None)
    meta = dict(started=datetime.now(timezone.utc).isoformat(), revision=args.revision or revision(),
                reference=PIN, system=platform.system(), machine=platform.machine(),
                os_release=platform.release(), cpu_count=os.cpu_count(),
                pairs=args.pairs, target_ms=args.target_ms, extended=args.extended,
                executables=executable_metadata(binaries))
    if sys.platform == "darwin":
        meta["cpu"] = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    results = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    print(f"{'Case':<32} {'Blood ns/op':>12} {'Rust ns/op':>12} {'Rust/B':>8}", flush=True)
    for i, case in enumerate(selected):
        results.append(compare(case, binaries, args, i))
        tmp = args.out.with_suffix(args.out.suffix + ".partial")
        tmp.write_text(json.dumps(dict(meta=meta, results=results), indent=2) + "\n")
    for name, binary in binaries.items():
        if digest(binary.read_bytes()) != meta["executables"][name]["sha256"]:
            raise RuntimeError(f"{name} changed during the run")
    meta["finished"] = datetime.now(timezone.utc).isoformat()
    tmp.write_text(json.dumps(dict(meta=meta, results=results), indent=2) + "\n")
    tmp.replace(args.out)


if __name__ == "__main__":
    main()
