# Optional mc-db disk comparison

This standalone executable drives Perseverance’s actual mempool storage methods against a new temporary RocksDB. It never accepts a database path. It requires a separate build from the [in-memory peer](../README.md). The Blood SDK has no Rust or RocksDB dependency.

## Build and smoke test

Use the same clean Perseverance checkout and prerequisites as the in-memory peer. The disk build also needs a C++17 compiler, libclang and native build tools for the pinned RocksDB sources. The first build is substantial. The benchmark has no network dependency. The scripts below assume `ref` and `peer` are set as in the [peer setup](../README.md#build).

```sh
disk=$(python3 sdk/bench/perseverance/disk/build.py "$ref")
python3 sdk/bench/perseverance/disk/check.py "$disk" "$peer"
```

The builder reads the node lockfile and toolchain at the same pinned revision. It creates an isolated Cargo project under `build/sdk/disk`. Pass `--offline` for an already populated Cargo cache, `--jobs N` to change the four-job default, or `--out-dir DIR` to select scratch space for build artifacts. The production optimization settings match the in-memory peer. On macOS, set `SDKROOT` and `LIBCLANG_PATH` if the installed developer tools are not discovered automatically. The tested arm64 build used `SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk` and `LIBCLANG_PATH=/Library/Developer/CommandLineTools/usr/lib`.

## Workload

```sh
"$disk" disk 3 8 2
"$disk" verify disk 3 8 2 > recovered.bin
python3 sdk/bench/perseverance/disk/check.py "$disk" "$peer" --blood build/sdkbench
```

`disk ROWS WORDS BARRIER` prints elapsed nanoseconds and total **logical** key plus value bytes, separated by a space. Each process creates a new private temporary directory under the system temporary directory. Set `TMPDIR` to the same filesystem for both peers. The input is limited to 1–65,536 rows, 0–4,096 calldata words each and 16 MiB of encoded pairs, enforced before opening the database. Allow extra space for RocksDB engine metadata, WAL allocation and table files. The temporary store is removed before success is reported.

Each transaction is the Invoke V3 from `verify persist WORDS 251`. For row i, from 1 through ROWS, the last eight bytes of the transaction hash are replaced with big-endian u64 i. It occurs in both key and value. All encoded rows have the same length. The hash keys ascend in insertion order and entries share most bytes. This is a controlled write test with synthetic IDs and repetitive values.

1. Prepare the typed transactions and open an empty `RocksDBStorage` with `RocksDBConfig::default()` outside the timer.
2. Time one single-threaded `write_mempool_transaction` per row, including mc-db’s serialization, internal accounting, RocksDB memtable and WAL writes. When BARRIER is nonzero, include the explicit syncs described below.
3. Stop the timer before closing. Close normally, reopen, iterate all values via `get_mempool_transactions` and require exact transaction equality in key order with no missing or extra rows. This runs even for timed samples.
4. In `verify` mode, emit only complete concatenated key/value pairs from that readback. The public iterator returns decoded values. The verification bytes reconstruct the keys from their stored hashes and serialize both with mc-db’s own codec.

The measurement excludes node admission, application-service checks for already confirmed hashes, outbox writes, maintenance and block application. It also excludes database creation, clean shutdown, readback and cleanup. An append-only journal and a key-value database can have different indexing, compaction, concurrency and recovery costs. Report the specific operations on each side. A clean reopen checks content integrity. It provides no evidence about recovery from a crash or sudden loss of power.

## Write and synchronization boundaries

The pin is [baafacf8](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4). The validator uses [the default mempool configuration](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/apps/node/perseverance/src/validator/store.rs#L300). [mc-mempool](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/admission/mc-mempool/src/lib.rs#L442-L457) saves each new admission when enabled and logs a failed save. This driver treats any failed write as a failed sample.

[mc-db’s mempool column](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/state/mc-db/src/rocksdb/mempool.rs#L42-L47) uses a point-lookup column family and stores a bincode hash key and validated transaction. Its [accounted put](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/state/mc-db/src/rocksdb/write_accounting.rs#L913-L933) creates one write batch of **one row** and passes [default write options](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/third_party/vendor/rust-rocksdb/librocksdb-sys/rocksdb/include/rocksdb/options.h#L1767-L1792). WAL is on and per-write synchronous completion is off. The [512 KiB WAL writeback setting](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/state/mc-db/src/rocksdb/options.rs#L457-L469) smooths I/O and does not imply a per-row durability acknowledgement.

| BARRIER | Timed sync policy |
| --- | --- |
| 0 | Standard mempool write path. No extra sync requested by the driver. |
| 1 | One extra WAL sync request after each row. |
| K > 1 | One extra WAL sync request after every K rows and one for the last partial group, if any. |

Every positive barrier is an **experimental policy**. It calls [`MadaraStorageWrite::persist_canonical`](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/state/mc-db/src/rocksdb/storage_write.rs#L444-L447), which [synchronizes the active WAL](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/state/mc-db/src/rocksdb/mod.rs#L357-L364) with the default configuration. The driver still submits each row individually. No database batch spans multiple rows. These runs isolate the cost of requesting barriers at a specified cadence. They do not represent the validator’s block production schedule.
