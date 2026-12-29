# Optional Linux arm64 comparison environment

These scripts build both benchmark executables in a fresh Ubuntu container. The Linux build is useful when a macOS host would otherwise compare different synchronization calls. The container runs no node or service. It uses no bind mounts, shared volumes or forwarded host credentials.

## Start and build

Run from the repository root with Docker, Git, Python 3.11+ and a local arm64 `ubuntu:24.04` image. Use the [pinned Perseverance checkout](../README.md#build) for `ref`. The Docker engine must support the writable-layer size option and Linux overlayfs. The first build downloads Ubuntu packages, the checksum-verified rustup installer, Rust 1.96.1 and the public Cargo dependencies.

```sh
ref=/absolute/path/to/perseverance
linux_dir=sdk/bench/perseverance/linux
box=$(sh "$linux_dir/start.sh")
printf '%s\n' "$box"
python3 "$linux_dir/transfer.py" "$box" "$ref"
docker exec "$box" sh sdk/bench/perseverance/linux/build.sh
```

`start.sh` creates a uniquely named container from the local image, installs compiler packages as root inside it, then installs the Rust toolchain in the unprivileged Ubuntu user's home. Builds and tests run as UID 1000. Docker limits the container to five CPUs and 12 GiB memory with no additional swap. The script requests a 32 GiB writable layer. Some drivers report the whole backing store through `df`. The build also checks a 26 GiB home-directory budget between stages. Both Cargo builds use five jobs and the native CPU instruction set inside the guest.

`transfer.py` packs the pinned commit and its complete tree into a fresh shallow Git checkout. It copies an explicit list of benchmark sources and scripts. No host Git configuration, Cargo cache or working-tree changes from Perseverance are transferred. If only the Git transfer has completed, `--resume` reuses that checkout and still requires an empty destination for benchmark sources.

The build runs the [in-memory smoke tests](../check.py) and [small storage checks](../disk/check.py). Follow compiler output in `/home/ubuntu/build/cargo.log` and `/home/ubuntu/build/disk-cargo.log`. The same container remains available for repeat comparisons.

## Run the Blood peer in the same environment

Run the following from the repository root. The script exports the committed SDK directory, checks the Linux arm64 Blood archive against its pinned SHA-256, builds the executable and checks a fresh database. It creates a new directory per SDK commit. Use the already built executable for repeat measurements.

```sh
sh "$linux_dir/blood.sh" "$box"
rev=$(git rev-parse HEAD)
docker exec "$box" sh -ec '
    cd "blood/$1"
    peer=$HOME/build/target/release/perseverance-peer
    disk=$HOME/build/target/release/perseverance-disk-peer
    python3 sdk/bench/compare.py --blood ./sdkbench --peer "$peer" --disk "$disk" \
        --modes disk --pairs 10 --revision "$1" --out disk.json
' sh "$rev"
docker cp "$box:/home/ubuntu/blood/$rev/disk.json" build/linux-disk.json
```

Both executables run in the same guest directory with `TMPDIR=/tmp` on the guest’s writable Linux filesystem. For full samples use the [paired CLI protocol](../README.md#protocol) and the [disk workload](../disk/README.md#workload). Run the two peers sequentially once compilation finishes. Match row count, calldata, barrier cadence and verification output. Keep unsynchronized samples separate from explicit barriers.

## Measure proposal building

Use the same container after running `blood.sh` and before removing it. Start with the [pinned mainnet archive](../../../BENCHMARKS.md#mainnet-archive) and set `ORACLE` to the path ending in `tools/oracle`. The Make target builds the two proposal executables in the guest and checks them before taking samples. Pass the source revision explicitly because the archive contains no Git metadata.

```sh
docker cp "$ORACLE/fixtures/windows/20061000-20061999.json.gz" "$box:/home/ubuntu/blood/$rev/blocks.json.gz"
docker exec "$box" sh -ec '
    export PATH="$HOME/blood/toolchain:$HOME/.cargo/bin:$PATH"
    cd "blood/$1"
    make -C sdk proposal-compare PERSEVERANCE="$HOME/perseverance" \
        ORACLE="$PWD/blocks.json.gz" PROPOSAL_WORK="$HOME/build" SDK_REVISION="$1"
' sh "$rev"
for file in proposals preparation
do
    docker cp "$box:/home/ubuntu/blood/$rev/build/sdk/results/$file.json" "build/$file-linux.json"
done
```

Keep the [measurement protocols](../../proposal#what-one-operation-does) the same across systems. Run the disk and proposal comparisons one after the other. The CPU quota limits available execution time even if the reported processor count is higher.

## Check Linux barrier calls separately

This optional check traces only `fsync` and `fdatasync` on its own test processes. Run as the same unprivileged user in the fresh container. Ubuntu's package is unpacked in a dedicated scratch directory. If the container runtime prevents tracing, skip this diagnostic. It requires no elevated container permissions on the tested host.

```sh
docker exec "$box" sh -ec '
    mkdir sync-check
    cd sync-check
    apt-get -o Acquire::Retries=3 download strace
    dpkg-deb --extract strace_*_arm64.deb .
'
docker exec "$box" python3 sdk/bench/perseverance/linux/check_sync.py \
    build/target/release/perseverance-disk-peer \
    --blood "blood/$rev/sdkbench" --strace sync-check/usr/bin/strace
```

The check runs three rows, eight calldata words per row, with barriers 0, 1, 2 and 3. It compares all readback bytes and counts successful calls on each WAL or journal file. Against the zero-barrier run, it expects 3, 2 and 1 additional `fdatasync` calls respectively and unchanged file `fsync` counts. The trace covers the entire process including creation and reopen. Directory and metadata syncs are reported separately. Never use traced runs for timing.

Observed in the local arm64 container with strace 6.8, each row below is one complete process including setup, readback and teardown. All eight readbacks matched byte for byte.

| Peer | Barrier | Log fdatasync | Log fsync | Directory fsync | Other syncs |
| --- | ---: | ---: | ---: | ---: | ---: |
| mc-db | 0 | 1 | 0 | 8 | 41 |
| mc-db | 1 | 4 | 0 | 9 | 41 |
| mc-db | 2 | 3 | 0 | 9 | 41 |
| mc-db | 3 | 2 | 0 | 9 | 41 |
| Blood | 0 | 0 | 1 | 2 | 0 |
| Blood | 1 | 3 | 1 | 2 | 0 |
| Blood | 2 | 2 | 1 | 2 | 0 |
| Blood | 3 | 1 | 1 | 2 | 0 |

Both executables issued the same additional log data-sync calls at each cadence. mc-db also issued one additional directory sync on positive-barrier runs. The Blood journal synchronizes its header and parent directory at creation, and the directory again when reopening for readback. These operations are outside the timed writes. Total lifecycle counts can vary with engine defaults, platform and background work.

## Interpreting the disk result

The reference is the pinned mc-db mempool writer, including a WAL and indexed storage. The SDK journal appends rows and replays them. The same serialized transactions and requested barrier cadence let the test compare these particular writes. The storage implementations differ in indexing, metadata and maintenance.

With the default Linux options, RocksDB’s [SyncWAL](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/third_party/vendor/rust-rocksdb/librocksdb-sys/rocksdb/db/db_impl/db_impl.cc#L1535-L1610) uses [the file data-sync path](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/third_party/vendor/rust-rocksdb/librocksdb-sys/rocksdb/env/io_posix.cc#L1405-L1417), which calls `fdatasync`. The engine may additionally sync the directory when the WAL file first needs it. File sync in a virtualized filesystem and a normal reopen do not establish physical power-loss behavior.

The local run used Docker 29.8.2 on OrbStack, Linux aarch64 7.2.12, Ubuntu 24.04.5, GCC 13.3.0, clang 18.1.3, Python 3.12.3, rustup 1.29.4 and rustc 1.96.1. The local Ubuntu image ID was `sha256:73b999393d07f2bf65a40373778a44dc9a6d54ad7718d29247d8ff9413c4d6a8`. Record the image ID and compiler versions when comparing across hosts. Package feeds and mutable image tags can change.

## Finish

After copying the measurement files out, run `docker rm -f "$box"` on the dedicated test container created above. It has no persistent volumes.
