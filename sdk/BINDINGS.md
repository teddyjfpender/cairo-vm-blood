# Typed contract bindings

`starknet-bindgen` turns a modern Starknet ABI into a Blood source file. It precomputes selectors and emits typed call builders, strict result decoders and view methods that use `starknet.AccountProvider`. The generated package depends only on `starknet`. Generation is offline and the CLI is a separate, optional workspace member.

## Generate a binding

From the repository root, use Blood 0.0.25 and the bundled [Vault ABI](tools/bindgen/fixtures/vault.json).

```sh
mkdir -p build
(cd sdk && blood build bindgen.main -o ../build/starknet-bindgen)
build/starknet-bindgen sdk/tools/bindgen/fixtures/vault.json consumer Vault \
    > build/vault.tmp && mv build/vault.tmp build/vault.blood
```

The arguments are the input path, the destination namespace and the contract type. Use `-` for stdin. The CLI accepts a standalone ABI array, a Sierra class with an `abi` array, a flattened class with an `abi` string or a JSON string containing the array. Diagnostics go to stderr. Generation errors return a nonzero exit code before the CLI writes source.

Copy `build/vault.blood` into a consumer package whose workspace includes the SDK. The consumer manifest can be as small as this.

```blood
Package {
    name: "consumer"
    caps: [.Clock, .Fs, .Net, .Random]
    deps: [Dep { name: "starknet", caps: [.Clock, .Fs, .Net, .Random] }]
}
```

Run `blood check` in the consumer workspace. Regenerate and review the source when the contract ABI changes. A build tool written in Blood can also call `bindgen.generate(json, "consumer", "Vault")?` directly. The function has no service requirements and reports a typed `bindgen.Error` with `.describe()`.

## Read a view or prepare a call

```blood
namespace consumer

pub fn balance(address: starknet.Felt, trader: starknet.Felt) -> starknet.U256
    needs { starknet.AccountProvider } fails { starknet.CodecError, starknet.RpcError } {
    let vault = Vault { address }
    vault.read_balance_of(.Latest, trader)?
}

pub fn replacement(address: starknet.Felt, trader: starknet.Felt)
    -> starknet.Call fails { starknet.CodecError } {
    let vault = Vault { address }
    let orders: Vec<VaultOrder> = [
        VaultOrder { trader, status: .Pending, delta: -3, memo: .None }
    ]
    vault.replace(orders, true)?
}
```

Supply `starknet.AccountProvider.Http(provider)` in a `provide` block or use a custom layer. The [consumer tests](tools/bindgen/fixtures/consumer.blood.in) show a deterministic provider and verify the method, block, address, calldata and selector. Pass the `starknet.Call` returned by `replacement` to the normal account or multicall flow. Building a call never signs or submits a transaction.

| Generated API | Purpose |
| --- | --- |
| `Vault.constructor_data(owner)?` | Encode deployment inputs in ABI order. |
| `vault.balance_of(trader)?` | Build a `starknet.Call` for batching, simulation or an explicit `starknet.Rpc.call`. |
| `VAULT_BALANCE_OF_SELECTOR` | Access the precomputed selector for the exact wire name `balanceOf`. |
| `Vault.decode_balance_of(words)?` | Decode a raw result, rejecting trailing or malformed words. |
| `vault.read_balance_of(block, trader)?` | Build a view call, dispatch it through the active provider and decode its result. |
| `Vault.decode_snapshot(words)?` | Decode multiple outputs as `VaultSnapshotResult` with named fields. |

View methods accept a block explicitly. External functions expose the call builder and decoder, leaving account selection, fee policy and signing to the caller.

## Type mapping

| Cairo | Blood |
| --- | --- |
| `felt252`, `ContractAddress`, `ClassHash`, `StorageAddress`, `EthAddress`, `bytes31` | `starknet.Felt` with canonicality and applicable width checks |
| `bool`, `u8` through `u64`, `i8` through `i64` | Corresponding Blood scalar |
| `u128`, `i128`, `u256` | `starknet.U128`, `starknet.I128`, `starknet.U256` |
| `ByteArray` | `[u8]` at the call boundary, owned `Vec<u8>` for fields and results |
| `Array<T>`, `Span<T>` | Borrowed `[T]` inputs, owned `Vec<T>` fields and results |
| `Option<T>` | `Option<T>` with Cairo tags 0 for Some and 1 for None |
| Named structs and enums | Contract-prefixed types such as `VaultOrder` and `VaultStatus`, with declaration order preserved |
| Tuples and multiple outputs | Generated structs with names from the ABI or positional fields `item_0`, `item_1`, … |
| `()` | Unit with zero encoded words |

Use lowercase ASCII namespace components and an uppercase-initial contract name such as `Vault`. Entrypoint names become snake case. If an ABI exports both `balance_of` and `balanceOf`, the latter becomes `balance_of_alias`. Selectors always use the original spelling. Reserved names receive a trailing underscore. Ambiguous generated names and duplicate JSON keys in parsed ABI objects produce errors.

## Boundaries

The generator handles callable functions, interfaces and constructors. It skips events, implementation metadata and L1 handlers. Legacy Cairo 0 pointer ABIs, recursive records, arrays of zero-width elements, arbitrary generic user types and unknown opaque types are unsupported. Referenced unsupported types fail generation. Verify that the ABI matches the deployed contract before using a binding.

Input is capped at 16 MiB, generated source at 8 MiB, ABI entries at 4,096, entrypoints and resolved types at 512 each, fields per list at 64 and type depth at 16. Layout limits bound repeated nested records. Generated calls and results allow at most 262,144 felts. Array decoding checks remaining words and a shared budget of 1,048,576 expanded element slots before allocating.

## Verify offline

```sh
sdk/tools/bindgen/check.sh
# Optional extra compile checks with an existing starknet-rust checkout
sdk/tools/bindgen/check.sh build/sdk-references/starknet-rust
```

The script builds the native CLI, runs generator tests and creates a fresh workspace containing the SDK and an independent consumer. It checks both file and stdin generation, verifies failure output, compiles all scalar codecs and a 64-argument call, then executes the consumer tests in release mode. The optional run adds five Cairo 1, 2 and 2.6 artifacts from [starknet-rust at 941f286b](https://github.com/software-mansion/starknet-rust/tree/941f286b34fc453c0de9d52fcb187281c9a2fa8f). The checks require a POSIX shell and Blood. Set `BLOOD` to override the executable.
