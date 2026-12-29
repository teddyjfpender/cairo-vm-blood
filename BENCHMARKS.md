# Execution measurements and verification

These are measurements on a single Apple M5 Max with Blood 0.0.25,
native Clang and Rust builds. All three engines ran the same 100
SN_MAIN 0.14.4 blocks at heights 20,061,000–20,061,099, including
374 Invoke V3 transactions and 95 paid reverts. The tested Blood
worker is identical to the sources in this alpha.

## Modern execution against upstream C

The [upstream comparison](blood/results/stock-arm64) uses
[the C benchmark harness](https://github.com/teddyjfpender/cairo-vm-c/tree/3979b68/blood)
with the unmodified upstream C core at `e898199`. Times are median
milliseconds on prepared inputs. The last column is the median paired
difference in elapsed time, Blood minus C. The other C comparison
below ran at a different time. Host load varied across the trials, so
compare engines within each row.

| Workers | Pass | Blood | C | Perseverance | Blood wins vs C | Paired difference |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | First | 177.730 | 168.173 | 817.927 | 0/6 | +9.402 |
| 1 | Repeated | 166.639 | 151.715 | 874.030 | 0/2 | +14.925 |
| 4 | First | 178.750 | 151.883 | 700.137 | 1/6 | +21.226 |
| 4 | Repeated | 115.982 | 95.131 | 605.452 | 0/2 | +20.851 |
| 8 | First | 142.410 | 129.040 | 666.570 | 0/6 | +15.349 |
| 8 | Repeated | 167.074 | 153.063 | 886.479 | 0/2 | +14.011 |

The same suite exercised the upstream CPU alongside the additional
regular and compact C workers. Blood led upstream C in 83/96 cases,
the fastest available C configuration in 65/96 and Perseverance in
96/96. The strict comparison reports 56 slower medians, including
overlapping groups. The serial CLI used 136.38 MiB peak RSS compared
to 333.51 MiB in the original Blood worker.

## Modern execution against optimized C

The [raw trials](blood/results/merged-arm64) used the optimized C
comparison build containing upstream PRs #46 and #48 at
[`b385dfb`](https://github.com/teddyjfpender/cairo-vm-c/tree/b385dfb)
and Perseverance at `baafacf8c9a62832d825d9c4b7d08b05399e36e4`.
The table gives median milliseconds over the entire window. Blood
was faster than Perseverance. C led all six medians.

| Workers | Pass | Blood | C | Perseverance |
| ---: | --- | ---: | ---: | ---: |
| 1 | First | 170.577 | 160.883 | 779.086 |
| 1 | Repeated | 125.767 | 114.731 | 678.168 |
| 4 | First | 144.718 | 120.514 | 602.431 |
| 4 | Repeated | 99.780 | 80.616 | 539.766 |
| 8 | First | 144.521 | 128.223 | 658.279 |
| 8 | Repeated | 93.189 | 78.209 | 555.658 |

Execution includes account validation, contract calls, fees, state updates
and ordering. Classes and inputs are prepared in advance. JSON transport,
root validation and the independent read audit are outside the timers.
First-pass medians use six fresh processes with balanced engine order.
All six permutations of worker counts are represented. Two repeated
groups use opposite width orders, one warmup and five timed rounds
at each height. Warmups remain in the raw files. No trials were dropped.
The number of repeated groups and variability in machine load limit
conclusions about small differences.

In the serial first pass, the ten heights with the most VM steps took
69.96 ms in Blood and 60.37 ms in C. The other 90 took 100.71 ms and
100.51 ms. Historical execution averaged 125 guest steps per transaction
compared to about 11,000 here. The historical harness keeps C scratch
between heights after an earlier version overstated the speedup.

## Continuous replay and memory

Six process trials include startup, input, execution from one parent,
output and shutdown. All outputs were checked against the same digest.
Memory is Blood process peak RSS. These numbers compare versions of
Blood and cannot be used to infer C or Rust memory use.

| Blood worker | Wall time | Peak RSS |
| --- | ---: | ---: |
| Original at `ce53a76` | 343.61 ms | 333.59 MiB |
| 1 worker | 263.86 ms | 136.98 MiB |
| 2 workers | 266.04 ms | 197.59 MiB |
| 4 workers | 241.97 ms | 248.43 MiB |
| 8 workers | 243.16 ms | 340.62 MiB |

## Reproduce and check

```sh
make reports
python3 -B blood/score.py blood/results/merged-arm64 --require-rotation --require-parity
```

The [README chart](docs/images/speed.svg) divides the median Rust time by
each engine’s median time for the same pass and worker count in the upstream
comparison. Run `python3 -B tools/speed_chart.py` to regenerate it.
`make reports` checks it against the recorded measurements.

The `--require-parity` flag makes the command exit 1 when a measured
median misses parity. The report includes the complete CPU grid, large programs,
signed controls, and historical replay. In this run Blood beat Perseverance
in 96/96 CPU cases and the quickest regular or compact C configuration
in 66/96. The 46 slower comparisons include overlapping groups.
Use the [comparison harness](https://github.com/teddyjfpender/cairo-vm-c/blob/b385dfb/blood/bench-suite.sh)
with the pinned peer checkouts and independently supplied archives for
new measurements. The offline checks recompute the published medians.

Both CPU modes matched 2,128 C cases, 118 proof traces and 50 Lean
prefixes with 3,022 committed steps each. The Lean model used commit
`0b99be80f6269e858e9c9daa995c80235947ed3e`. Local Z3 checks cover
144 obligations and 19 mutations. The mainnet comparison independently
reconstructed 100 modern roots and 100 historical roots. The
[extended check](blood/WINDOW.md#extended-coverage) verified 921 of
1,000 independent snapshots. It does not authenticate continuous roots.
The implementation remains incomplete on that broader sample.
