#!/usr/bin/env python3
"""Rebuild the public proposal comparison and chart from checked raw samples."""

from __future__ import annotations

import argparse
from pathlib import Path

from chart import proposal_chart
from preparation import WORKERS
from run import Shape
from verify_results import identity, paired, preparation, require, sustained

ROOT = Path(__file__).resolve().parents[2] / "results"
TITLES = {
    "propose": "Build, identify and pack",
    "first": "First proposal in each fresh process",
    "publish": "Live publication with owned batches",
    "publish-shared": "Live publication with a shared Blood frame",
    "replay": "Mainnet replay in recorded order",
    "reserve": "Borrow by candidate",
    "reserve-copy": "Borrow and copy into owned rows",
    "fill": "Fill and encode",
    "fill-mixed": "Fill with rejections and block capacity stops",
    "shape": "Size of prevalidated transactions",
    "size": "Strict field checks in Blood versus typed lengths in Rust",
    "encode": "Encode",
    "decode": "Decode",
    "id": "Check payload and compute its ID",
    "split": "Plan batch boundaries",
    "assemble": "Reassemble",
    "build": "Encode, identify trusted output and pack",
    "bind": "Encode, validate, identify and pack",
}


def ratio(value):
    return f"{value:.4f}×" if value < .01 else f"{value:.2f}×"


def description(case):
    if case.archive:
        return f"{case.archive} · {case.count:,} tx · {case.width:,} B"
    s = f"{case.count:,} × {case.width:,}"
    if case.cap is not None:
        s += f" / {case.cap:,}"
    return s


def metrics(rows):
    lines = []
    previous = None
    for c, row in rows.items():
        mode = "first" if c.first else c.mode
        unit = "ns" if mode in ("size", "shape") else "µs"
        if previous != mode:
            previous = mode
            statistic = "median / p95" if c.first else "median ± MAD"
            label = "Tx × words"
            if mode.startswith("reserve"):
                label = "Accounts × depth / budget"
            elif mode.startswith("fill"):
                label += " / byte cap"
            elif c.archive:
                label = "Height · count · frame"
            lines.extend([
                "", f"### {TITLES[mode]}", "",
                f"| {label} | Blood {unit}, {statistic} | Rust {unit}, {statistic} | Rust / Blood | Blood MiB | Rust MiB |",
                "| --- | ---: | ---: | ---: | ---: | ---: |",
            ])

        def time(ns):
            if unit == "ns":
                return f"{ns:,.1f}"
            value = ns / 1000
            return f"{value:,.3f}" if value < 10 else f"{value:,.2f}"

        def summary(data):
            mid = time(data["median_ns"])
            if c.first:
                return f"{mid} / {time(data['p95_ns'])}"
            return f"{mid} ± {time(data['mad_ns'])}"

        b, r = row["summary"]["blood"], row["summary"]["rust"]
        speed = ratio(r["median_ns"] / b["median_ns"])
        lines.append(f"| {description(c)} | {summary(b)} | {summary(r)} | {speed} | "
                     f"{b['median_peak_bytes']/2**20:,.2f} | {r['median_peak_bytes']/2**20:,.2f} |")
    return lines


def workers(times, path):
    columns = " | ".join(f"{n} worker{'s' if n > 1 else ''}" for n in WORKERS)
    lines = [
        "", "### Ordered ID preparation in Blood", "",
        f"[Raw measurements]({path}) of the same signed mainnet inputs, in **µs per complete list**. "
        "These are medians of ten processes at each worker limit. Worker counts are upper bounds. "
        "For one transaction the call always runs inline. The large aggregate concatenates 1,000 blocks.", "",
        f"| Input | {columns} |", "| --- |" + " ---: |" * len(WORKERS),
    ]
    for name, values in times.items():
        lines.append(f"| {name} | " + " | ".join(f"{ns/1000:,.2f}" for ns in values) + " |")
    return lines


def host(title, meta, rows, times, suffix):
    name = f"proposals{suffix}.json"
    return [
        "", f"## {title}", "",
        f"[All {len(rows)} cases and samples]({name}) · {meta['pairs']} pairs per repeated case · "
        f"{meta['first_pairs']} pairs per first call · {meta['target_ms']} ms calibration target",
        *workers(times, f"preparation{suffix}.json"),
        *metrics(rows),
    ]


def highlights(rows):
    def compare(mode):
        stats = rows[Shape(mode, 4096, 8)]["summary"]
        b, r = stats["blood"]["median_ns"], stats["rust"]["median_ns"]
        return f"{b/1e6:.2f} ms in Blood and {r/1e6:.2f} ms in Rust ({ratio(r/b)})"

    return ("For **4,096 transactions with eight calldata words each** on macOS, selection through "
            f"payload identification and packing took {compare('propose')}. "
            f"The separate live publication test with owned batches took {compare('publish')}. "
            "These two paths overlap, so their times cannot be added.")


def report(root):
    native, mac = paired(root / "proposals.json", "Darwin")
    guest, linux = paired(root / "proposals-linux.json", "Linux")
    for key in ("revision", "reference", "archive_sha256", "first_pairs", "pairs", "target_ms"):
        require(guest[key] == native[key], f"run metadata differs for {key}")
    for case, row in mac.items():
        require(identity(row) == identity(linux[case]), f"cross-platform disagreement for {case.label}")
    timings = [preparation(root / f"preparation{suffix}.json", meta, cases)
               for suffix, meta, cases in [("", native, mac), ("-linux", guest, linux)]]
    load = sustained(root / "proposal-soak.csv")
    lines = [
        "# Block proposal measurements", "",
        "[What each operation includes](../bench/proposal) · [Rust adapter](../bench/proposal/reference) · "
        "[Continuous VM check](../bench/proposal/EXECUTION.md) · [Admission and relay](README.md)", "",
        f"SDK `{native['revision']}` · Perseverance `{native['reference']}`", "",
        highlights(mac), "",
        "![Relative throughput for construction and live publication](proposals.svg)", "",
        "### How to read these results", "",
        "- The inputs are prevalidated. Both peers use scripted outcomes. The timings omit VM execution, "
        "state roots, signing, network transmission, voting and finality. They measure work inside the node.",
        "- Times are per whole operation. Repeated calls show median and median absolute deviation across "
        "independent process averages. First calls show median and nearest-rank p95 of individual calls. "
        "Ratios divide the Rust median by the Blood median. Values below 1 favor Rust.",
        "- Memory is the median **whole-process peak RSS**. It includes setup and prepared data. "
        "Rust retains executable Blockifier structures. Blood retains typed transactions or rows and IDs. "
        "This cannot isolate the memory of the builder itself.",
        "- Compare like-for-like sizes using the prevalidated rows. Strict sizing in Blood checks each field "
        "element while the Rust type already guarantees canonical fields. Assembly may also differ because "
        "Blood checks entry tags and limits during receipt.",
        "- The first three archive inputs are real mainnet blocks. The aggregate tests list size. "
        "Every recomputed ID matches the recorded receipt, including reverts. The separate worker sweep "
        "includes ID preparation, which is outside the replay timing.",
        "", "### Sustained reuse", "",
        f"A [paced 90-minute run](proposal-soak.csv) at SDK `d3918220` completed **{load['rounds']:,}** "
        f"proposal rounds, {load['transactions']:,} synthetic transaction inclusions, "
        f"{load['batches']:,} batches and {load['retries']:,} retried deliveries. "
        f"Peak process RSS was {load['peak_bytes']/2**20:.2f} MiB. The writer held two candidate leases, "
        "checked each assembled payload and paused for 25 ms every four rounds. This tests reuse under "
        "load and cannot measure maximum throughput.",
        *host(f"{native['cpu']} · macOS", native, mac, timings[0], ""),
        *host("Linux arm64 guest · same host, five-CPU quota", guest, linux, timings[1], "-linux"),
        "",
    ]
    return {"proposals.md": "\n".join(lines), "proposals.svg": proposal_chart(native, mac)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    for name, text in report(args.root).items():
        path = args.root / name
        if args.check:
            if path.read_text() != text:
                raise SystemExit(f"{path} is stale, run python3 sdk/bench/proposal/report.py")
        else:
            path.write_text(text)
    print("Checked proposal samples, cross-platform outputs, worker sweeps and sustained delivery")


if __name__ == "__main__":
    main()
