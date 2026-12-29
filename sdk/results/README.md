# SDK measurements

[Proposal checkpoint](../BENCHMARKS.md#proposing-a-block) · [Proposal methodology](../bench/proposal)

Generated with [report.py](../bench/report.py). Read the [methodology and scope](../BENCHMARKS.md) before comparing these components with a running node.

Times are the median and median absolute deviation across fresh processes. Units are ns per input transaction for admission, per row for storage, per item for relay and per event for duplicate tracking. A ratio above 1 means less elapsed time in Blood. Memory is the median whole-process peak RSS in MiB. The Linux peak may include memory inherited from the runner and should be treated as an upper bound. A zero barrier means no explicit sync during writes.

## Sustained load

Across [segment 1](soak-1.csv) and [segment 2](soak-2.csv), the in-memory writer at `23571e55` processed **501,006,336** synthetic transactions over 122,316 waves in 19,560 seconds. Peak RSS was 7.34 MiB.

The [larger in-memory run](soak-large.csv) at `87a69749` processed **166,723,584** transactions over 1,272 waves of 131,072. In 2,281 seconds, peak RSS was 67.88 MiB.

| Journal senders · logs | Seconds | Revision | Transactions | Retried items | Reopens | Max log bytes | Peak MiB |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 128 · [1](recovery-128-1.csv), [2](recovery-128-2.csv) | 17,825 | `7552d9ee` | 4,427,776 | 737,920 | 1,081 | 685,448 | 5.08 |
| 512 · [1](recovery-512-1.csv), [2](recovery-512-2.csv) | 15,447 | `ab25505f` | 15,237,120 | 634,880 | 930 | 2,755,658 | 9.22 |
| 1,024 · [one run](recovery-1024.csv) | 2,297 | `87a69749` | 1,867,776 | 38,912 | 57 | 5,527,114 | 16.64 |

Only completed intervals count. A host restart split the first three workloads. Each two-part result adds the elapsed time and counts through the last complete sample of separate processes running the same binary. Maxima take the larger value. The journal started fresh in the second process. The larger in-memory and 1,024-sender runs each used one continuous process. The runs deliberately pause between waves, use separate revisions and overlap in time. They check sustained reuse, so these counts cannot be interpreted as maximum throughput.

## Apple silicon · macOS

SDK commit `876ad337fdf759ad487390565c4dbe2a159774e3` · 8 pairs per case · [raw samples](darwin.json)

### Admission · accounts × depth

| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 × 1 | 243.9 ± 12.7 | 612.5 ± 27.2 | 2.51× | 2.27 | 7.02 |
| 64 × 8 | 203.7 ± 10.8 | 762.0 ± 31.8 | 3.74× | 3.21 | 8.33 |
| 1,024 × 8 | 338.2 ± 6.1 | 1,479.1 ± 62.9 | 4.37× | 11.54 | 23.32 |
| 16,384 × 8 | 581.8 ± 74.4 | 1,856.1 ± 153.1 | 3.19× | 118.28 | 202.62 |
| 1 × 32,768 | 299.5 ± 3.7 | 938.7 ± 21.0 | 3.13× | 30.17 | 53.90 |
| 65,536 × 1 | 577.7 ± 22.0 | 2,090.9 ± 96.8 | 3.62× | 81.80 | 179.85 |
| 65,536 × 16 | 765.5 ± 18.1 | 2,110.6 ± 11.6 | 2.76× | 796.00 | 1,494.07 |

### Reverse admission and duplicates · accounts × depth

| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 × 1 | 249.0 ± 1.3 | 643.9 ± 8.3 | 2.59× | 2.27 | 7.02 |
| 64 × 8 | 206.5 ± 0.4 | 695.5 ± 1.0 | 3.37× | 3.02 | 7.99 |
| 1,024 × 8 | 285.8 ± 1.2 | 1,013.9 ± 6.6 | 3.55× | 9.19 | 18.77 |
| 16,384 × 8 | 507.3 ± 2.4 | 1,500.4 ± 4.9 | 2.96× | 116.42 | 204.20 |
| 1 × 32,768 | 360.7 ± 3.1 | 823.0 ± 28.8 | 2.28× | 29.78 | 51.58 |
| 65,536 × 1 | 477.0 ± 5.7 | 1,798.3 ± 22.5 | 3.77× | 81.80 | 179.85 |
| 65,536 × 16 | 754.4 ± 35.0 | 1,735.1 ± 22.3 | 2.30× | 793.16 | 1,500.83 |

### Encode · calldata words / tip

| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 / 250 | 142.6 ± 2.1 | 227.8 ± 1.4 | 1.60× | 2.23 | 6.84 |
| 8 / 251 | 182.1 ± 5.3 | 381.7 ± 5.0 | 2.10× | 2.23 | 6.83 |
| 256 / 65,536 | 1,413.5 ± 59.0 | 4,688.9 ± 95.8 | 3.32× | 2.27 | 6.84 |
| 4,096 / 4,294,967,296 | 28,874.7 ± 2,220.0 | 70,892.5 ± 1,259.3 | 2.46× | 2.50 | 7.03 |
| 65,536 / 18,446,744,073,709,551,615 | 414,489.2 ± 11,572.5 | 1,117,057.9 ± 4,997.4 | 2.70× | 5.45 | 9.97 |
| 524,288 / 0 | 3,230,443.4 ± 74,379.6 | 9,483,957.7 ± 56,447.3 | 2.94× | 27.55 | 32.08 |

### Decode · calldata words / tip

| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0 / 250 | 139.6 ± 1.2 | 396.6 ± 2.3 | 2.84× | 2.28 | 6.88 |
| 8 / 251 | 177.9 ± 8.0 | 531.4 ± 20.7 | 2.99× | 2.28 | 6.92 |
| 256 / 65,536 | 1,190.7 ± 125.2 | 4,856.1 ± 534.9 | 4.08× | 2.31 | 6.91 |
| 4,096 / 4,294,967,296 | 13,724.8 ± 1,298.5 | 57,206.5 ± 2,101.4 | 4.17× | 3.00 | 7.50 |
| 65,536 / 18,446,744,073,709,551,615 | 209,452.9 ± 803.5 | 871,206.8 ± 5,698.1 | 4.16× | 7.53 | 15.05 |
| 524,288 / 0 | 1,960,519.4 ± 68,385.1 | 8,344,842.0 ± 373,589.4 | 4.26× | 43.62 | 967.08 |

### Packed relay · items × payload bytes

| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 × 512 | 87.0 ± 7.5 | 115.0 ± 7.8 | 1.32× | 2.27 | 6.84 |
| 8 × 512 | 38.6 ± 1.2 | 48.1 ± 2.6 | 1.25× | 2.20 | 6.86 |
| 64 × 512 | 33.8 ± 0.1 | 50.3 ± 0.9 | 1.49× | 2.41 | 6.97 |
| 64 × 2,048 | 114.6 ± 1.2 | 135.1 ± 0.5 | 1.18× | 2.80 | 7.38 |
| 1 × 262,045 | 11,668.8 ± 327.2 | 11,083.4 ± 407.6 | 0.95× | 3.08 | 7.58 |
| 64 × 4,089 | 246.3 ± 0.3 | 270.3 ± 6.8 | 1.10× | 3.30 | 7.58 |

### Individual relay items · items × payload bytes

| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 × 512 | 75.8 ± 1.7 | 102.6 ± 1.3 | 1.35× | 2.25 | 6.84 |
| 8 × 512 | 45.1 ± 0.7 | 49.2 ± 2.3 | 1.09× | 2.20 | 6.86 |
| 64 × 512 | 56.7 ± 0.6 | 48.7 ± 0.4 | 0.86× | 2.36 | 6.96 |
| 64 × 2,048 | 154.9 ± 0.7 | 135.3 ± 0.6 | 0.87× | 2.66 | 7.25 |
| 1 × 262,045 | 11,273.1 ± 293.2 | 11,039.3 ± 810.7 | 0.98× | 3.06 | 7.58 |
| 64 × 4,089 | 282.4 ± 0.8 | 266.1 ± 2.8 | 0.94× | 3.08 | 7.81 |

### Duplicate cache · entries / events

| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 / 12 | 17.6 ± 0.3 | 114.6 ± 0.2 | 6.52× | 2.12 | 6.88 |
| 64 / 8,192 | 25.4 ± 0.1 | 174.5 ± 0.1 | 6.88× | 2.89 | 7.78 |
| 4,096 / 131,072 | 23.2 ± 0.2 | 204.5 ± 7.6 | 8.83× | 12.21 | 20.91 |
| 32,768 / 1,048,576 | 26.2 ± 1.7 | 221.8 ± 16.4 | 8.47× | 82.23 | 105.30 |

### Disk · rows × words, barrier interval

| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 128 × 8, buffered | 4,365.7 ± 447.3 | 5,117.7 ± 266.9 | 1.17× | 2.58 | 43.46 |
| 128 × 8, 64 | 62,343.9 ± 664.9 | 5,804.4 ± 147.1 | different syncs | 2.58 | 43.44 |
| 4,096 × 32, buffered | 3,366.0 ± 53.3 | 4,690.5 ± 45.0 | 1.39× | 9.70 | 51.88 |
| 4,096 × 32, 64 | 63,367.5 ± 600.5 | 5,963.9 ± 256.4 | different syncs | 9.70 | 51.98 |
| 64 × 8, 1 | 3,413,349.0 ± 132,458.7 | 42,406.6 ± 9,186.2 | different syncs | 2.52 | 43.52 |

## Linux arm64 guest · matched data sync cadence

SDK commit `876ad337fdf759ad487390565c4dbe2a159774e3` · 10 pairs per case · [raw samples](linux.json)

### Disk · rows × words, barrier interval

| Input | Blood ns ± MAD | Rust ns ± MAD | Rust / Blood | Blood MiB | Rust MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 128 × 8, buffered | 1,991.4 ± 234.9 | 4,215.2 ± 369.1 | 2.12× | 39.23 | 39.23 |
| 128 × 8, 64 | 30,499.3 ± 5,562.1 | 35,190.3 ± 3,992.1 | 1.15× | 39.23 | 39.23 |
| 4,096 × 32, buffered | 1,697.0 ± 59.9 | 3,721.1 ± 141.2 | 2.19× | 39.23 | 43.96 |
| 4,096 × 32, 64 | 30,255.2 ± 4,503.6 | 31,211.5 ± 4,404.1 | 1.03× | 39.23 | 43.89 |
| 64 × 8, 1 | 1,101,435.6 ± 198,343.1 | 1,123,367.8 ± 176,721.8 | 1.02× | 39.23 | 39.23 |
