# Account interoperability checks

The SDK and its account consumer build in Blood. An optional, separate Rust executable checks the consumer's public outputs using [starknet-rust at 941f286b](https://github.com/software-mansion/starknet-rust/tree/941f286b34fc453c0de9d52fcb187281c9a2fa8f). Both binaries, compiler fixtures, Cargo metadata, and Rust artifacts stay under `build/sdk-accounts/`. No node, private wallet or transaction broadcast is involved.

## Run from the repository root

Use Blood 0.0.25 on PATH or set `BLOOD` to its executable. The differential test also needs Python 3.9+, Git and a Rust toolchain supporting edition 2024.

```sh
git clone https://github.com/software-mansion/starknet-rust build/sdk-references/starknet-rust
git -C build/sdk-references/starknet-rust checkout --detach 941f286b34fc453c0de9d52fcb187281c9a2fa8f
python3 sdk/bench/accounts/verify.py
```

Use `--reference PATH` for a pre-existing checkout and `--offline` when Cargo dependencies are already cached. The script checks the commit and rejects modifications to tracked reference files.

| Cases | Comparison |
| ---: | --- |
| 50 | Stark public keys and deterministic signatures, Poseidon, Pedersen, BLAKE2s, selector, contract and storage addresses |
| 6 | Byte-for-byte ABI flattening and Sierra hash checks, plus CASM artifacts hashed with both Poseidon and BLAKE2s against upstream golden hashes |
| 1 | Independent contract and class roots with a two-branch storage trie, high-bit key and missing-key reads |
| 8 | Signed Invoke, DeployAccount and Declare payloads in execution and query forms, including invokes with proof facts |

The 50 signing cases pair the 30 public key fixtures with small messages and reuse the 20 RFC 6979 test key/message pairs without their optional seeds. Separate Blood tests exercise seeded generation. The Rust helper decodes and reserializes the signed JSON with upstream types, independently assembles the transaction preimage from wire fields and checks the signature. Its generic preimage calculation covers nonempty paymaster data and DA modes that the high-level Rust account builders currently fix to defaults.

## Measure Blood operations

```sh
cd sdk
blood bench -k acctinterop --samples 15 --warmup-ms 250 --min-ms 250
```

One invoke iteration hashes a single seven-word ERC-20 transfer with a new nonce. The template case reuses the common transaction prefix. The series case also reuses the calldata hash. The Pedersen cases follow a dependent chain of input pairs. A storage iteration produces 64 independent slots. The verifier case reuses a validated public key.

Setup is outside the timed loops. The Pedersen table uses about 1 MiB and must be built once before the cached paths are useful. Peak RSS includes this setup. Compare only the same workload and measurement units. The Rust helper is a correctness reference and supplies no timing baseline.
