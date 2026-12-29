"""Verify every paired proposal sample, preparation sweep and sustained interval."""

from __future__ import annotations

import csv
from dataclasses import replace
from datetime import datetime
import json
import re
from statistics import median

from preparation import LOOPS, WORKERS, order
from run import PIN, Shape, replay, shapes, summary


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha256(value):
    return bool(re.fullmatch("[0-9a-f]{64}", value))


def read_run(path):
    raw = json.loads(path.read_text())
    meta = raw["meta"]
    require(re.fullmatch("[0-9a-f]{40}", meta["revision"]), f"invalid revision in {path}")
    require(meta["archive_sha256"] == replay.SHA256, f"unexpected archive in {path}")
    require(datetime.fromisoformat(meta["started"]) < datetime.fromisoformat(meta["finished"]),
            f"incomplete run in {path}")
    return meta, raw["results"]


def identity(row):
    return row["verify_sha256"], row["counter"], row.get("input_sha256"), row.get("ids_sha256")


def equivalent(case):
    """Operations that must produce identical bytes and work counts."""
    if case.first:
        return replace(case, first=False)
    other = {"publish-shared": "publish", "reserve-copy": "reserve", "shape": "size",
             "assemble": "encode", "bind": "build"}
    if case.mode == "fill" and case.cap is None:
        return replace(case, mode="encode")
    return replace(case, mode=other.get(case.mode, case.mode))


def paired(path, system):
    meta, results = read_run(path)
    require(meta["reference"] == PIN and meta["system"] == system, f"wrong reference or system in {path}")
    for key in ("pairs", "first_pairs"):
        require(meta[key] >= 2 and meta[key] % 2 == 0, f"unbalanced pairs in {path}")
    require(1 <= meta["target_ms"] <= 10000, f"invalid calibration target in {path}")
    programs = meta["executables"]
    for key, label in (("rust", f"proposal-reference {PIN}"), ("blood", "proposalbench blood")):
        program = programs[key]
        require(program["size"] > 0 and sha256(program["sha256"]) and program["implementation"] == label,
                f"invalid {key} executable in {path}")
    require(programs["blood"]["sha256"] != programs["rust"]["sha256"], f"identical peers in {path}")
    expected = list(shapes(True))
    require([Shape(**r["case"]) for r in results] == expected, f"missing or reordered cases in {path}")
    data = dict(zip(expected, results, strict=True))
    for i, (case, row) in enumerate(data.items()):
        why = f"{path} {case.label}"
        loops = row["repetitions"]
        require(type(loops) is int and loops > 0 and (not case.first or loops == 1), f"bad repetitions in {why}")
        require(sha256(row["verify_sha256"]) and row["counter"] >= 0, f"bad verification in {why}")
        if case.archive:
            require(sha256(row["input_sha256"]) and sha256(row["ids_sha256"]), f"bad archive inputs in {why}")
        require(identity(row) == identity(data[equivalent(case)]), f"inconsistent outputs in {why}")
        if case.mode == "decode":
            other = data[replace(case, mode="encode")]
            require(row["counter"] == case.count and row["verify_sha256"] == other["verify_sha256"],
                    f"roundtrip differs in {why}")
        pairs = row["samples"]
        require(len(pairs) == meta["first_pairs" if case.first else "pairs"], f"bad pairs in {why}")
        for j, pair in enumerate(pairs):
            names = ["rust", "blood"] if (i + j) % 2 else ["blood", "rust"]
            require([s["impl"] for s in pair] == names, f"invalid AB/BA order in {why}")
            for item in pair:
                require(0 < item["ns"] <= item["wall_ns"] and item["rss_bytes"] > 0
                        and item["work"] == loops * row["counter"], f"invalid sample in {why}")
        require(row["summary"] == summary(pairs, loops), f"stale statistics in {why}")
    return meta, data


def preparation(path, meta, rows):
    info, results = read_run(path)
    require(info["revision"] == meta["revision"] and info["sha256"] == meta["executables"]["blood"]["sha256"],
            f"preparation from a different build in {path}")
    replays = [row for c, row in rows.items() if c.archive]
    sweep = [width for row in order() for width in row]
    medians = {}
    for label, result, original in zip(replay.LABELS, results, replays, strict=True):
        require(label == result["archive"] and LOOPS[label] == result["repetitions"]
                and result["ids_sha256"] == original["ids_sha256"]
                and result["input_sha256"] == original["input_sha256"], f"wrong preparation input for {label}")
        samples = result["samples"]
        require([s["workers"] for s in samples] == sweep and all(s["ns"] > 0 for s in samples),
                f"invalid worker sweep for {label}")
        medians[label] = [median(s["ns"] / LOOPS[label] for s in samples if s["workers"] == w)
                          for w in WORKERS]
    return medians


def sustained(path, seconds=5400):
    previous = dict(elapsed_ns=0, rounds=0, active_ns=0, peak_bytes=0)
    with path.open(newline="") as stream:
        for line in csv.DictReader(stream):
            row = {name: int(value) for name, value in line.items()}
            groups, remainder = divmod(row["rounds"], 4)
            require(remainder == 0 and row["transactions"] == 10240 * groups
                    and row["bytes"] == 5007436 * groups and row["batches"] == 79 * groups
                    and row["retries"] == 21 * groups, f"bad proposal totals in {path}")
            elapsed = row["elapsed_ns"] - previous["elapsed_ns"]
            require(0 < row["active_ns"] - previous["active_ns"] <= elapsed <= 65_000_000_000
                    and row["rounds"] > previous["rounds"] and row["rss_bytes"] > 0
                    and row["peak_bytes"] >= max(1, previous["peak_bytes"]), f"invalid interval in {path}")
            previous = row
    require(previous["elapsed_ns"] >= seconds * 10**9, f"incomplete sustained run in {path}")
    return previous
