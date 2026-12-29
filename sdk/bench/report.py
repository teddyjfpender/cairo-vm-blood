#!/usr/bin/env python3
"""Recompute the published tables from all samples and validate each load-test interval."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
from statistics import median

from compare import Case, PIN, cases, median_mad
from admission_chart import admission_chart

ROOT = Path(__file__).resolve().parents[1] / "results"
LABELS = {
    "admission": "Admission · accounts × depth",
    "gaps": "Reverse admission and duplicates · accounts × depth",
    "persist": "Encode · calldata words / tip",
    "restore": "Decode · calldata words / tip",
    "relay": "Packed relay · items × payload bytes",
    "relay-items": "Individual relay items · items × payload bytes",
    "seen": "Duplicate cache · entries / events",
    "disk": "Disk · rows × words, barrier interval",
}


def read(path, system):
    doc = json.loads(path.read_text())
    meta = doc["meta"]
    n = meta["pairs"]
    if (meta["system"] != system or meta["reference"] != PIN or n < 2 or n % 2
            or "finished" not in meta or not re.fullmatch("[0-9a-f]{40}", meta["revision"])):
        raise ValueError(f"invalid run metadata in {path}")
    required = [case for case in cases(True) if system != "Linux" or case.mode == "disk"]
    if [Case(**row["case"]) for row in doc["results"]] != required:
        raise ValueError(f"incomplete or reordered case list in {path}")
    rows = {}
    for case, row in zip(required, doc["results"]):
        samples = row["samples"]
        count, counter = row["repetitions"], row["counter"]
        units = count * case.unit_count
        if (len(samples) != n or row["units_per_cycle"] != case.unit_count or count <= 0
                or counter <= 0 or not re.fullmatch("[0-9a-f]{64}", row["verify_sha256"])):
            raise ValueError(f"invalid counts or digest for {case}")
        first = [p[0]["impl"] for p in samples]
        if any(a == b for a, b in zip(first, first[1:])):
            raise ValueError(f"missing AB/BA alternation for {case}")
        for pair in samples:
            if sorted(item["impl"] for item in pair) != ["blood", "rust"]:
                raise ValueError(f"invalid pair for {case}")
            for sample in pair:
                if (sample["ns"] <= 0 or sample["wall_ns"] < sample["ns"] or sample["rss_bytes"] <= 0
                        or sample["work"] != counter * count):
                    raise ValueError(f"invalid sample for {case}")
        for name in ("blood", "rust"):
            selected = [item for pair in samples for item in pair if item["impl"] == name]
            center, mad = median_mad([s["ns"] / units for s in selected])
            peak = median(s["rss_bytes"] for s in selected)
            if row["summary"][name] != dict(median_ns=center, mad_ns=mad, median_peak_bytes=peak):
                raise ValueError(f"inconsistent {name} summary for {case}")
        rows[case] = row
    return meta, rows


def soak(path, duration, width, disk=False):
    with path.open(newline="") as stream:
        rows = [{k: int(v) for k, v in line.items()} for line in csv.DictReader(stream)]
    last = rows[-1]
    if last["elapsed_ns"] < duration * 10**9 or len(rows) < duration // 60:
        raise ValueError(f"incomplete run in {path}")
    peak = 0
    maximum = 0
    previous_time = -1
    previous_count = -1
    for row in rows:
        count = row["rounds" if disk else "waves"]
        if row["elapsed_ns"] <= previous_time or count <= previous_count or row["transactions"] != width * count:
            raise ValueError(f"nonmonotonic or incorrect totals in {path}")
        if min(row["rss_bytes"], row["peak_bytes"]) <= 0 or row["peak_bytes"] < peak:
            raise ValueError(f"invalid RSS in {path}")
        peak = row["peak_bytes"]
        if disk:
            if row["max_log_bytes"] < maximum:
                raise ValueError(f"invalid log high water mark in {path}")
            maximum = row["max_log_bytes"]
            if (row["reopens"] != (count + 15) // 16 or row["sequence"] != 2 * count + row["reopens"]
                    or row["retried_items"] != (count - (count + 2) // 3) * 64):
                raise ValueError(f"wrong recovery or retry count in {path}")
        elif (max(row["byte_cache"], row["identity_cache"]) > 8192
                or row["active_ns"] > row["elapsed_ns"]):
            raise ValueError(f"invalid cache or elapsed time in {path}")
        previous_count, previous_time = count, row["elapsed_ns"]
    return last


def table(meta, rows, name):
    text = [f"## {name}", "",
            f"SDK commit `{meta['revision']}` · {meta['pairs']} pairs per case · "
            f"[raw samples]({meta['system'].lower()}.json)", ""]
    previous = ""
    for c, r in rows.items():
        if c.mode != previous:
            if previous:
                text.append("")
            text.extend([f"### {LABELS[c.mode]}", "",
                         "| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |",
                         "| --- | ---: | ---: | ---: | ---: | ---: |"])
            previous = c.mode
        b, rust = (r["summary"][k] for k in ("blood", "rust"))
        ratio = f"{rust['median_ns'] / b['median_ns']:.2f}×"
        desc = f"{c.a:,} × {c.b:,}"
        if c.mode in ("persist", "restore", "seen"):
            desc = f"{c.a:,} / {c.b:,}"
        if c.mode == "disk":
            desc += f", {c.barrier or 'buffered'}"
            if c.barrier and meta["system"] == "Darwin":
                ratio = "different syncs"

        def timing(s):
            return f"{s['median_ns']:,.1f} ± {s['mad_ns']:,.1f}"

        text.append(f"| {desc} | {timing(b)} | {timing(rust)} | {ratio} | "
                    f"{b['median_peak_bytes']/2**20:,.2f} | {rust['median_peak_bytes']/2**20:,.2f} |")
    text.append("")
    return text


def report(root):
    native, mac = read(root / "darwin.json", "Darwin")
    guest, linux = read(root / "linux.json", "Linux")
    if guest["revision"] != native["revision"]:
        raise ValueError("runs must use the same SDK revision")
    for c, row in linux.items():
        if row["verify_sha256"] != mac[c]["verify_sha256"]:
            raise ValueError(f"disk readback differs across systems for {c}")
    hot = soak(root / "soak-1.csv", 13560, 4096)
    small = soak(root / "recovery-128-1.csv", 11825, 256, True)
    large = soak(root / "recovery-512-1.csv", 9436, 1024, True)

    def journal_row(count, commit, log):
        return (f"| [{count} senders](recovery-{count}-1.csv) | {log['elapsed_ns']/1e9:,.0f} | `{commit}` | "
                f"{log['transactions']:,} | {log['retried_items']:,} | {log['reopens']:,} | "
                f"{log['max_log_bytes']:,} | {log['peak_bytes']/2**20:.2f} |")

    lines = [
        "# SDK measurements", "",
        "Generated with [report.py](../bench/report.py). Read the [methodology and scope](../BENCHMARKS.md) "
        "before comparing these components with a running node.", "",
        "Times are the median and median absolute deviation across fresh processes. Units are ns per "
        "input transaction for admission, per row for storage, per item for relay and per event for "
        "duplicate tracking. A ratio above 1 means less elapsed time in Blood. Memory is the median "
        "whole-process peak RSS in MiB. A zero barrier means no explicit sync during writes.", "",
        "## Sustained load", "",
        f"The [in-memory run](soak-1.csv) at `23571e55` processed **{hot['transactions']:,}** synthetic "
        f"transactions over {hot['waves']:,} waves in {hot['elapsed_ns']/1e9:,.0f} seconds. Peak RSS was {hot['peak_bytes']/2**20:.2f} MiB.", "",
        "| Journal | Seconds | Revision | Transactions | Retried items | Reopens | Max log bytes | Peak MiB |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
        journal_row(128, "7552d9ee", small),
        journal_row(512, "ab25505f", large), "",
        "A worker restart interrupted all three checks. Counts end at the last complete sample. "
        "The 512-sender run includes the reopen barriers and priority batch checks. The runs deliberately "
        "pause between waves, use separate revisions and overlap in time. They check sustained reuse, "
        "so these counts cannot be interpreted as maximum throughput.", "",
        *table(native, mac, "Apple silicon · macOS"),
        *table(guest, linux, "Linux arm64 guest · matched data sync cadence"),
    ]
    return {"README.md": "\n".join(lines), "admission.svg": admission_chart(native, mac)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    for name, text in report(args.root).items():
        path = args.root / name
        if args.check:
            if path.read_text() != text:
                raise SystemExit(f"{path} is stale, run python3 sdk/bench/report.py")
        else:
            path.write_text(text)
    if args.check:
        print("Verified SDK results and load-test samples")


if __name__ == "__main__":
    main()
