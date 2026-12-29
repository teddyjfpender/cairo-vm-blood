# Provenance

The Blood runtime implementation, original tests, SDK and validation
tools originate in [cairo-vm-c](https://github.com/teddyjfpender/cairo-vm-c/tree/547d6d993d099c0f5a9d3eacf9080e3231aff3bc),
licensed under Apache 2.0. The package files in `blood/*.blood` retain the
original contents. The standalone build, CI, SDK documentation, verifier
imports and paths have been adapted for this repository.

The additional upstream timing reports are from [the final comparison](https://github.com/teddyjfpender/cairo-vm-c/tree/3979b68/blood/results/stock-arm64).

The recurrence input, Lean oracle and selected Python scenario helpers
are from the same revision. The two headers in [reference](reference)
are data for local proof checks. The host SDK does not use them.
Raw aggregate measurements are included to allow offline recomputation
of the published comparisons. External oracle captures, compiler
distributions and peer implementations are not distributed here.

## starknet.blood

The SDK adapts [field arithmetic](blood/field.blood) and the [Poseidon schedule](blood/hash.blood)
to the `starknet` namespace. Its native APIs and tests use the
following compatibility references under Apache 2.0.

- [starknet-rust 941f286b](https://github.com/software-mansion/starknet-rust/tree/941f286b34fc453c0de9d52fcb187281c9a2fa8f)
  supplies reference algorithms, contract fixtures, message and typed data
  test vectors. The independent Rust verifier uses a separate checkout.
- [Perseverance baafacf8](https://github.com/starknet-innovation/perseverance/tree/baafacf8c9a62832d825d9c4b7d08b05399e36e4)
  supplies the admission policies, transaction formats and gossip profiles.
  The optional peer builders compile selected upstream modules, transaction
  types and the database writer from a user-supplied checkout.

The historical transaction tests use public mainnet inputs and outputs
from `resources/transaction_hash.json` in
[starknet_api 0.21.0-rc.1](https://crates.io/crates/starknet_api/0.21.0-rc.1).

The SDK's Blood source adapts these formats to explicit ownership, bounded
buffers and services. Source repositories, toolchains and external test
programs are separate from the installed package.
