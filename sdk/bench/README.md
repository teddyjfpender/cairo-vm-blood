# SDK checks and benchmarks

Every executable in this directory is a client of the SDK or a separate test oracle. None is imported by the published Blood packages.

## Choose a check

Run from the repository root with Blood 0.0.25 and Python 3.11+. The first two commands need only this checkout.

| Check | Command or guide | What it exercises |
| --- | --- | --- |
| SDK workspace | `make sdk-check` | Guarded tests, seeded properties, offline examples, generated bindings, fixtures, reports |
| Git consumers | `make -C sdk package-check` | A frozen app with [starknet](check_consumer.py) and one with [the consensus packages](check_consensus.py), both from committed HEAD |
| Sanitizers | `make -C sdk sanitize` | Address and undefined behavior checks |
| Mainnet capture | [Offline replay](../BENCHMARKS.md#mainnet-archive) | 1,000 blocks, RPC reads, transaction IDs, relay and journal |
| Accounts | [Starknet Rust vectors](accounts) | Signatures, contract addresses, class hashes, storage proofs and signed transactions |
| Admission, persistence and relay | [Perseverance adapters](perseverance) | Selection traces, wire bytes, cache decisions, storage rows and disk writes |
| Proposal assembly | [Two-peer comparison](proposal) | Mempool reservations, inclusion decisions, payload encoding, publication, stream assembly and replay |
| Continuous execution | [Native VM integration](proposal/EXECUTION.md) | Execution from a single parent, receipts, net changes and proposal order |

The two installation scripts accept `--public --rev FULL_COMMIT` to fetch a specific commit from GitHub. The [proposal guide](../consensus) includes a journal-backed example with a host execution service.

## Run a proposal comparison

Start with the [pinned node checkout](perseverance#build) and [cairo-vm-lean archive](../BENCHMARKS.md#mainnet-archive). Set both paths to absolute paths. The Oracle path ends in `tools/oracle`.

```sh
make -C sdk proposal-compare PERSEVERANCE="$ref" ORACLE="$ORACLE"
```

This builds a standalone Rust reference and a pure Blood client, runs independent cross-checks and writes the two measured suites to `build/sdk/results/`. It leaves published samples untouched. For verification alone, use `proposal-interop`. If the reference is already built, pass `PROPOSAL_PEER=/absolute/path/to/proposal-reference`. Keep `PERSEVERANCE` set to include the upstream golden vectors. Use the [Linux instructions](perseverance/linux#measure-proposal-building) for the guest measurements.

The [measurement contract](proposal#what-one-operation-does) describes the ownership of inputs, timed work and exclusions. For admission and relay, read the [published tables](../results) and [measurement instructions](../BENCHMARKS.md).
