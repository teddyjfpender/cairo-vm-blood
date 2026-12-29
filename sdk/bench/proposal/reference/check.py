#!/usr/bin/env python3
"""Check fixture bytes and counters independently of the two benchmark adapters."""

import argparse
import hashlib
import json
from pathlib import Path
import random
import subprocess


PART = 1 << 20
HEADER = b"SNCV/PAYLOAD\0\0\1"


def be(value, size=4):
    return value.to_bytes(size, "big")


def blob(data):
    return be(len(data)) + data


def invoke(i, words):
    bound = be(100, 8) + be(1000, 16)
    body = b"".join((
        be(i % 1024 + 1, 32),
        be(words), b"".join(be(i * 65537 + j + 1, 32) for j in range(words)),
        be(2), be(i + 11, 32), be(i + 17, 32),
        be(i // 1024, 32),
        bound, bound, b"\1", bound,
        be(i % 97, 8),
        bytes(11),  # two empty lists, two L1 modes, and no proof facts
    ))
    return b"\1" + blob(body)


def split(entries):
    # Fit a whole entry first. Start a fresh batch if it doesn't fit, using
    # consecutive full chunks for the prefix of a single oversized entry.
    parts = []
    for entry in entries:
        if parts and len(parts[-1]) + len(entry) <= PART:
            parts[-1].extend(entry)
        else:
            for i in range(0, len(entry), PART):
                parts.append(bytearray(entry[i:i + PART]))
    return b"".join(map(blob, parts)), len(parts)


def check(peer, args, expected, data=b""):
    result = subprocess.run([peer, *map(str, args)], input=data, capture_output=True, check=True)
    if result.stdout != expected:
        offset = next((i for i, (a, b) in enumerate(zip(expected, result.stdout)) if a != b),
                      min(len(expected), len(result.stdout)))
        raise ValueError(f"{args} differs at byte {offset}, lengths {len(result.stdout)}/{len(expected)}")


def reject(peer, args, data=b""):
    result = subprocess.run([peer, *map(str, args)], input=data, capture_output=True)
    if result.returncode != 1 or result.stdout:
        raise ValueError(f"{args} expected a clean refusal, got exit {result.returncode}")


def case(peer, mode, args, expected, counter):
    check(peer, ("verify", mode, *args), expected)
    # A short multi-cycle call checks the accumulated count. Discard time.
    result = subprocess.check_output([peer, mode, "2", *map(str, args)])
    _, total = map(int, result.split())
    if total != 2 * counter:
        raise ValueError(f"{mode} {args} returned {total}, expected {2 * counter}")


def payload(peer, count, words):
    entries = [invoke(i, words) for i in range(count)]
    frame = HEADER + be(count) + b"".join(entries)
    lengths = b"".join(be(len(e)) for e in entries)
    identifier = hashlib.sha3_384(b"L1PQ/v1/payload\0" + frame).digest()
    stream, n = split(entries)
    for mode, expected, counter in (
        ("size", lengths, len(frame) - 19),
        ("encode", frame, len(frame)),
        ("decode", frame, count),
        ("id", identifier, identifier[0]),
        ("split", stream, n),
        ("assemble", frame, len(frame)),
        ("build", identifier + stream, len(frame) + identifier[0] + n),
        ("bind", identifier + stream, len(frame) + identifier[0] + n),
    ):
        case(peer, mode, (count, words), expected, counter)
    check(peer, ("wire", "decode"), frame, frame)
    check(peer, ("wire", "id"), identifier, frame)
    check(peer, ("wire", "split"), stream, frame)
    check(peer, ("wire", "assemble"), frame, be(len(frame)) + be(count) + stream)


def selected(count, words):
    # A round exhausts at most one transaction from each account. The last
    # round can be sparse. Account scores remain those of the initial heads.
    heads = sorted(range(min(count, 1024)), key=lambda i: (i % 97, i), reverse=True)
    indices = [start + head for start in range(0, count, 1024)
               for head in heads if start + head < count]
    return [invoke(i, words) for i in indices]


def propose(peer, count, words):
    entries = selected(count, words)
    frame = HEADER + be(count) + b"".join(entries)
    identifier = hashlib.sha3_384(b"L1PQ/v1/payload\0" + frame).digest()
    stream, n = split(entries)
    case(peer, "propose", (count, words), identifier + stream, len(frame) + identifier[0] + n)


def publish(peer, count, words):
    # A flush completes the entry that crosses the threshold. Each flush
    # packs its own batches, so the next entry starts a new batch.
    stream = bytearray()
    pending = []
    frame_len, batches, size = 19, 0, 0
    for index, entry in enumerate(selected(count, words)):
        pending.append(entry)
        frame_len += len(entry)
        size += len(entry)
        if size >= 65536 or index + 1 == count:
            packed, n = split(pending)
            stream.extend(packed)
            batches += n
            pending.clear()
            size = 0
    case(peer, "publish", (count, words), stream, frame_len + batches)


def reservations(peer, accounts, depth, *budget):
    order = sorted(range(accounts), key=lambda i: ((73 * i + 19) % 251, i), reverse=True)
    rows = [j * accounts + i + 1 for j in range(depth) for i in order]
    if budget:
        rows = rows[:budget[0]]
    expected = b"".join(value.to_bytes(8, "little") for value in rows)
    for mode in ("reserve", "reserve-copy"):
        case(peer, mode, (accounts, depth, *budget), expected, sum(rows))


def fill(peer, count, words, *cap):
    limit = cap[0] if cap else 5767168
    for mixed, mode in ((False, "fill"), (True, "fill-mixed")):
        accepted = []
        room = limit - 19
        for i in range(count):
            width = words // 4 if mixed and i % 4 == 1 else words
            entry = invoke(i, width)
            if len(entry) > room:
                continue
            if mixed:
                if i == count - count // 8:
                    break
                if i % 8 in (2, 5):
                    continue
            accepted.append(entry)
            room -= len(entry)
        frame = HEADER + be(len(accepted)) + b"".join(accepted)
        case(peer, mode, (count, words, *cap), frame, len(frame))


def golden(peer, checkout):
    path = checkout / "protocol/commitments/candidate-value/tests/fixtures/candidate-value-v1.json"
    count = 0
    for item in json.loads(path.read_text())["positive"]:
        if item["label"] == "payload":
            frame = bytes.fromhex(item["hex"])
            check(peer, ("wire", "decode"), frame, frame)
            check(peer, ("wire", "id"), bytes.fromhex(item["id"]), frame)
            count += 1
    if count != 6:
        raise ValueError(f"expected six pinned payload vectors, found {count}")
    print(f"Checked {count} upstream payload and identity vectors.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer", type=Path)
    parser.add_argument("--checkout", type=Path, help="also check upstream vectors")
    parser.add_argument("--skip-fill", action="store_true", help="check a peer built without Fill")
    parser.add_argument("--skip-propose", action="store_true", help="omit combined proposal checks")
    parser.add_argument("--skip-publish", action="store_true", help="omit progress publication checks")
    parser.add_argument("--random-fill", type=int, default=0, metavar="N",
                        help="also exercise N reproducible random offer shapes")
    args = parser.parse_args()
    if args.random_fill < 0 or (args.skip_fill and args.random_fill):
        parser.error("--random-fill requires a nonnegative count and enabled Fill checks")
    peer = args.peer.resolve()
    shapes = [(0, 0), (1, 0), (1, 8), (128, 8), (4096, 8), (11793, 8),
              (2, 32760), (5, 32768), (1, 180216)]
    for shape in shapes:
        payload(peer, *shape)
    pools = [(1, 1), (1, 257), (3, 9), (3, 9, 0), (3, 9, 28),
             (1024, 8), (1024, 8, 63), (1024, 8, 1027), (256, 1, 251)]
    for pool in pools:
        reservations(peer, *pool)

    reject(peer, ("verify", "encode", 11794, 8))
    reject(peer, ("verify", "size", 1, 180217))
    reject(peer, ("verify", "reserve", 0, 2))
    entry = invoke(0, 4)
    frame = HEADER + be(1) + entry
    reject(peer, ("wire", "decode"), frame[:-1])
    reject(peer, ("wire", "id"), frame + b"\0")
    reject(peer, ("wire", "split"), HEADER + be(2) + entry)
    reject(peer, ("wire", "assemble"), be(len(frame)) + be(1) + blob(entry[:9]) + blob(entry[9:]))
    print(f"Checked {len(shapes)} payload shapes, {len(pools)} pool shapes and seven refusals.")
    if not args.skip_fill:
        offers = [(0, 0), (1, 8), (1, 8, 19), (1, 8, 507), (1, 8, 508),
                  (7, 1), (8, 8), (8, 8, 316), (17, 16, 2172),
                  # Offer 16 would close the mixed block. At 5800 it cannot
                  # fit, so the smaller offer 17 is still considered. At 5992
                  # offer 16 fits and the close takes precedence.
                  (18, 8, 5800), (18, 8, 5992), (128, 8, 12000),
                  (4096, 8), (11793, 8), (5, 32768, 2097152)]
        rng = random.Random(618509)
        for _ in range(args.random_fill):
            count, words = rng.randint(0, 257), rng.randint(0, 192)
            offers.append((count, words, rng.randint(19, 19 + count * (233 + 32 * words))))
        for shape in offers:
            fill(peer, *shape)
        reject(peer, ("verify", "fill", 1, 8, 18))
        reject(peer, ("verify", "fill-mixed", 1, 8, 5767169))
        print(f"Checked {len(offers)} offer shapes in both Fill modes and two invalid caps.")
        if not args.skip_propose:
            proposals = shapes + [(98, 8), (1024, 4), (1025, 4), (2049, 3), (24751, 0)]
            for shape in proposals:
                propose(peer, *shape)
            reject(peer, ("verify", "propose", 11794, 8))
            print(f"Checked {len(proposals)} proposal shapes and one invalid size.")
            if not args.skip_publish:
                # 134 ordinary entries fall ten bytes short. A single wide
                # entry can also land just below or above the flush threshold.
                streams = proposals + [(134, 8), (135, 8), (136, 8), (2, 2040), (2, 2041)]
                for shape in streams:
                    publish(peer, *shape)
                reject(peer, ("verify", "publish", 11794, 8))
                print(f"Checked {len(streams)} progress streams and one invalid size.")
    if args.checkout:
        golden(peer, args.checkout)


if __name__ == "__main__":
    main()
