#!/usr/bin/env python3
"""Compare admission decisions with a small independent model and mc-mempool."""
from __future__ import annotations

import argparse
import collections
import random
import subprocess
from pathlib import Path


class Model:
    """Slow dictionary model. Deliberately uses no heaps, free lists or indexes."""

    def reset(self, limit, declarations, ttl, order):
        self.limit = limit
        self.declarations = declarations
        self.ttl = ttl
        self.order = order
        self.rows = {}     # (sender, nonce) -> (hash, arrival, tip, kind)
        self.nonce = {}    # observed nonce only while an account is queued

    def delete(self, key):
        sender, _ = key
        ident = self.rows.pop(key)[0]
        if all(k[0] != sender for k in self.rows):
            del self.nonce[sender]
        return ident

    def insert(self, ident, sender, nonce, tip, arrival, kind, seed, now):
        if self.ttl and arrival <= max(0, now - self.ttl):
            return 4, []
        current = self.nonce.get(sender, seed)
        if nonce < current:
            return 2, []
        if kind == 1 and nonce != current:
            return 3, []
        key = (sender, nonce)
        previous = self.rows.get(key)
        if previous and previous[0] == ident:
            return 1, []
        if kind == 1 and (not previous or previous[3] != 1):
            if sum(v[3] == 1 for v in self.rows.values()) >= self.declarations:
                return 8, []
        if previous:
            if self.order == 0 and tip * 8 < previous[2] * 9:
                return 6, []
            if self.order == 1 and arrival >= previous[1]:
                return 5, []
        elif len(self.rows) >= self.limit:
            return 7, []
        self.rows[key] = (ident, arrival, tip, kind)
        self.nonce[sender] = current
        return 0, [previous[0]] if previous else []

    def ready(self):
        return [(sender, nonce) for sender, nonce in self.nonce.items() if (sender, nonce) in self.rows]

    def score(self, key):
        _, arrival, tip, _ = self.rows[key]
        return (tip if self.order == 0 else -arrival, key[0])

    def step(self, command):
        operation, *args = command
        status, removed = 0, []
        if operation == 0:
            self.reset(*args)
        elif operation == 1:
            status, removed = self.insert(*args)
        elif operation == 2:
            hit = next((k for k, v in self.rows.items() if v[0] == args[0]), None)
            if hit is not None:
                removed.append(self.delete(hit))
        elif operation == 3:
            sender, new_nonce = args
            if sender in self.nonce and new_nonce > self.nonce[sender]:
                self.nonce[sender] = new_nonce
                for k in sorted(self.rows):
                    if k[0] == sender and k[1] < new_nonce:
                        removed.append(self.delete(k))
        elif operation == 4:
            ready = self.ready()
            if ready:
                removed.append(self.delete(max(ready, key=self.score)))
        elif operation == 5 and self.ttl:
            now, budget = args
            expired = sorted((v[1], k) for k, v in self.rows.items() if v[1] < now - self.ttl)
            removed.extend(self.delete(k) for _, k in expired[:budget])
        elif operation == 6:
            if tuple(args) in self.rows:
                removed.append(self.rows[tuple(args)][0])
        return (status, len(self.rows), len(self.nonce), len(self.ready()), len(removed), *removed)


def transitions(rng, steps):
    # Explicit boundaries exercise ties, replacement during saturation and
    # the strict expiry sweep versus inclusive rejection at insertion.
    yield (0, 6, 1, 10, 0)
    for i, (sender, nonce) in enumerate([(3, 1), (2, 0), (3, 0), (1, 2), (1, 1), (1, 0)]):
        yield (1, i + 1, sender, nonce, 8, 10, 0, 0, 11)
    yield (1, 7, 1, 0, 9, 10, 0, 0, 11)
    yield (1, 7, 1, 0, 9, 10, 0, 0, 20)
    yield (5, 20, 6)
    yield (5, 21, 3)
    yield (5, 21, 6)
    recent = []
    now = 100
    for i in range(steps):
        if i % 512 == 0:
            recent.clear()
            yield (0, rng.choice([1, 8, 64, 128]), rng.choice([0, 2, 32]),
                   rng.choice([0, 25, 50, 100]), rng.randrange(2))
        now += rng.randrange(2)
        sender = rng.randint(1, 12)
        nonce = rng.randrange(8)
        action = rng.randrange(100)
        if action < 46 or not recent:
            kind = rng.choices([0, 1, 2, 3], weights=[7, 1, 1, 1])[0]
            tip = 0 if kind == 3 else rng.choice([0, 1, 7, 8, 9, 10, rng.randrange(256)])
            arrival = now - rng.randrange(35)
            seed = rng.choice([0, 0, 0, 1, 2])
            item = (1, i + 1, sender, nonce, tip, arrival, kind, seed)
            recent.append(item)
            yield (*item, now)
        elif action < 60:
            yield (*rng.choice(recent[-24:]), now)
        elif action < 67:
            yield (2, rng.choice(recent[-64:])[1])
        elif action < 77:
            yield (3, sender, nonce)
        elif action < 88:
            yield (4,)
        elif action < 95:
            yield (5, now, rng.choice([0, 1, 8, 32]))
        else:
            _, _, sender, nonce, *_ = rng.choice(recent[-32:])
            yield (6, sender, nonce)
    # Verify there are no stale hash or ready-queue entries at the end.
    for item in recent:
        yield (2, item[1])


def check(commands, executables, seed, failure):
    model = Model()
    expected = [model.step(c) for c in commands]
    data = "".join(" ".join(map(str, c)) + "\n" for c in commands).encode("ascii")
    for executable in executables:
        result = subprocess.run([executable, "trace"], input=data, capture_output=True, timeout=300)
        lines = result.stdout.splitlines()
        if result.returncode or len(lines) != len(expected):
            failure.write_bytes(data)
            raise RuntimeError(f"{executable} seed {seed} exit {result.returncode} "
                               f"returned {len(lines)}/{len(expected)} lines. {result.stderr[:300]!r}")
        for i, (want, line) in enumerate(zip(expected, lines)):
            got = tuple(map(int, line.split()))
            if want != got:
                start = max(j for j in range(i + 1) if commands[j][0] == 0)
                failure.write_text("".join(" ".join(map(str, c)) + "\n" for c in commands[start:i + 1]))
                raise ValueError(f"{executable} seed {seed} step {i} {commands[i]} expected {want} "
                                 f"got {got}. Reproduce with trace < {failure}")
    return collections.Counter(r[0] for r in expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executables", type=Path, nargs="+", help="sdkbench and/or perseverance-peer")
    parser.add_argument("--seed", type=int, default=881)
    parser.add_argument("--seeds", type=int, default=8)
    parser.add_argument("--steps", type=int, default=12500)
    parser.add_argument("--failure", type=Path, default=Path("admission-failure.txt"))
    args = parser.parse_args()
    if not (1 <= args.steps <= 250000 and args.seeds >= 1):
        parser.error("expected 1..250000 steps and a positive number of seeds")
    bins = [x.resolve(strict=True) for x in args.executables]
    total = collections.Counter()
    for seed in range(args.seed, args.seed + args.seeds):
        commands = list(transitions(random.Random(seed), args.steps))
        total.update(check(commands, bins, seed, args.failure))
    print(f"{sum(total.values()):,} matching operations, {len(bins)} executables and dictionary model")
    print("Status counts", dict(sorted(total.items())))


if __name__ == "__main__":
    main()
