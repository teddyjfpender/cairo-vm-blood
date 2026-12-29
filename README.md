# Cairo VM and Blockifier in Blood

An independent [Blood](https://github.com/anomalyco/blood) implementation
of Cairo execution and a Starknet transaction executor. Run the CLI,
link the static library from C, or call it in-process through the
[Rust SDK](blood/rust/README.md). Execution, validation, fee transfer,
ordered state changes and rollback run in Blood.

For Starknet applications, [starknet.blood](sdk/README.md) is a separate
pure-Blood SDK. It includes typed contract bindings, account and RPC APIs,
a persistent admission queue, transaction relay and [block proposal packages](sdk/consensus). Run
`make -C sdk demo` to try it locally without a node.

**0.2.0-alpha.3 is experimental.** The CPU implements the strict v4 base
instruction set. The continuous block driver accepts a bounded SN_MAIN
0.14.4 Invoke V3 profile. General mainnet execution remains incomplete.
Use authenticated inputs with process resource limits. Review the
[operating envelope](blood/WINDOW.md#operating-envelope) before embedding.

[![Blood and upstream C throughput relative to Perseverance (Rust) on 100 modern blocks with 1, 4 and 8 workers](docs/images/speed.svg)](BENCHMARKS.md#modern-execution-against-upstream-c)

On the first pass with one worker, Blood ran at **4.60× Rust throughput**
and took **5.7% longer than C**. These timings cover execution on prepared
inputs. See the [full results and methodology](BENCHMARKS.md) for repeated
runs, memory use and the separate optimized C comparison.

## Quick start

Install [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25)
on a native 64-bit host. The CLI needs no peer engine or Rust toolchain.
From the repository root, build the VM and run a single Cairo instruction
that adds the two stack inputs.

```sh
make
printf '0x48307ffe7fff8000\n' > build/add.words
build/blood-vm run build/add.words 1 3 2 2 fast 0x2 0x3
```

The first line gives fault code, completed steps, PC segment, PC offset,
AP and FP. The remaining lines are stack cells. The last cell is `0x5`.
Use `ref` to run the same program with the reference interpreter.

## Embed the executor

`make lib` builds `build/libcairo_blood.a` and `build/cairo_blood.h`.
For Rust, add the crate as an optional dependency.

```toml
[features]
blood = ["dep:cairo-vm-blood"]

[dependencies]
cairo-vm-blood = { git = "https://github.com/teddyjfpender/cairo-vm-blood", tag = "v0.2.0-alpha.3", optional = true }
```

The host provides authenticated class definitions, parent openings,
headers and history in a [portable document](blood/stack/modern/chain.py).
The SDK returns ordered receipts and net state changes. The caller owns
commitment verification, admission and persistence.

```rust
use cairo_vm_blood::{ExecutedBlock, Executor};

fn run(document: &[u8]) -> Result<Vec<ExecutedBlock>, cairo_vm_blood::Error> {
    Executor::with_workers(4)?.execute_document(document)
}
```

The default is serial. Up to eight workers can execute transaction bodies
with ordered conflict checks. The [embedding guide](blood/rust/README.md)
covers reusable registries, error handling and the C ABI. For a portable
document on disk, the example writes one JSON array per block.

```sh
cargo run --locked --release --manifest-path blood/rust/Cargo.toml \
    --example blocks -- input.json 4
```

## Verify

| Command | Checks |
| --- | --- |
| `make test` | Blood type checks, lint and native tests |
| `make check` | Blood tests, input validation, Z3 obligations, measurement checks and SDK tests |
| `make check-lean CAIRO_VM_LEAN=/path/to/cairo-vm-lean` | Both interpreters against the Lean dispatcher |
| `make check-host ORACLE=/path/to/oracle` | Portable encodings, receipts and state changes against pinned fixtures |
| `make verify-extended ORACLE=/path/to/oracle` | 1,000 independent snapshots, currently fails on incomplete coverage |

The full public check also needs Python 3.11+, Z3, Rust with Cargo,
rustfmt and Clippy. The optional Lean check needs Lake and the model's
dependencies. Archive tests require separately supplied fixtures.
Transaction inputs are excluded from the repository.

See the [measurements and verification results](BENCHMARKS.md),
[proof scope](blood/formal/README.md) and
[full list of incomplete heights](blood/results/extended-arm64.json).
The implementation has no external audit or whole-engine equivalence proof.

## Origin

The [initial Blood implementation](https://github.com/teddyjfpender/cairo-vm-c/pull/47)
and [combined integration and comparison work](https://github.com/teddyjfpender/cairo-vm-c/pull/49)
were developed in cairo-vm-c. The source is licensed under
[Apache 2.0](LICENSE). See [provenance](NOTICE.md) for the extraction
and independent test references.
