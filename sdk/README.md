# starknet.blood

A Starknet SDK written in Blood. Read contracts, sign transactions and typed data, generate bindings, follow event streams and run a bounded admission queue. The `starknet` [package](package.blood) uses the Blood standard library and has no external dependencies, native bindings or background services.

**0.1.0 · preview · Blood 0.0.25**

[Install](#install) · [Source guide](#source-guide) · [Accounts](guides/accounts.md) · [RPC](guides/providers.md) · [Contracts](guides/bindings.md) · [Admission and relay](guides/admission.md) · [Build a proposal](consensus) · [Benchmarks](BENCHMARKS.md)

## Try it without a node

From this repository, run the [example application](examples). It uses a fixture provider and a public test key. It sends no transactions. Its temporary journal is removed on exit.

```sh
cd sdk
blood run --release quickstart.main
```

The example reads a balance at a pinned block, signs a synthetic transfer, commits it, compacts the journal and reads it back after reopening. It then queues one relay job and suppresses a duplicate.

## Performance

[![Admission throughput relative to Perseverance, from one to 1,048,576 transactions](results/admission.svg)](BENCHMARKS.md)

With 65,536 senders and 16 prevalidated transactions each, admission and drain took **766 ns per transaction** in Blood and **2,111 ns** in Perseverance. Median process peaks were 796 and 1,494 MiB. Several individual relay cases favored Rust. The [full tables](results/README.md) cover both outcomes, storage and duplicate tracking. These component timings exclude validation, execution and consensus.

## Install

Install [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25). In an application workspace, add the SDK as a Git dependency. This example pins the code used for verification.

```blood
Package {
    name: "app"
    caps: [.Clock, .Fs, .Net, .Random]
    deps: [
        Dep {
            name: "starknet"
            source: .Git {
                url: "https://github.com/teddyjfpender/cairo-vm-blood.git"
                rev: "87a6974959d31501a4b9071425e9282310df455c"
                path: "sdk"
            }
            caps: [.Clock, .Fs, .Net, .Random]
        }
    ]
}
```

Run `blood pkg lock` once and commit `package.lock`. Use `blood check --frozen` in CI. Blood checks the full imported package, including the journal, clock, HTTP and WebSocket helpers. Both the dependency grant and the application's capability ceiling must allow those four capabilities. Add application capabilities such as `.Stdio` as needed. A pure call builder performs no I/O. Operations that use services declare them in their signatures.

## Read a contract

Resolve the block once to keep related reads on the same state. An application supplies the `AccountProvider` service. The [offline example](examples/read.blood) supplies deterministic replies. The [provider guide](guides/providers.md) shows how to use a local RPC endpoint.

```blood
namespace app

pub fn balance(token: starknet.Felt, owner: starknet.Felt) -> starknet.U256
    needs { starknet.AccountProvider }
    fails { starknet.RpcError, starknet.AccountError, starknet.CodecError } {
    let block = starknet.Starknet.pin_latest()?
    let erc20 = starknet.Erc20 { address: token }
    erc20.balance_of(block, owner)?
}
```

`Erc20` uses snake_case entry points and raw token units. Use `U256.from_decimal` and `.decimal()` for lossless amounts. For any other ABI, generate typed methods with [starknet-bindgen](guides/bindings.md) or pass a `Call` to `block.call`.

## Prepare a transfer

```blood
pub fn transfer(account: starknet.Account, token: starknet.Felt,
                recipient: starknet.Felt, amount: starknet.U256,
                options: starknet.PrepareOptions) -> starknet.InvokeV3
    needs { starknet.AccountProvider }
    fails { starknet.AccountError, starknet.RpcError } {
    account.check_chain()?
    let erc20 = starknet.Erc20 { address: token }
    let call = erc20.transfer(recipient, amount)?
    account.prepare_invoke([move call], options)?
}
```

Preparation fetches a nonce unless supplied and estimates resources using a query with validation skipped. Set fee ceilings explicitly, coordinate nonces per account and use [signed queries](guides/accounts.md) when validation matters. Submission requires a separate action. `Starknet.confirmed` polls once. `Starknet.wait_for` limits attempts and polls only receipts. Check the returned execution status, since a confirmed transaction can revert.

**The built-in signer is unaudited.** Use an independently reviewed signer through `sign_request` or `sign_with` for live custody. The public API keeps the signing key linear and requires explicit disposal. No formal constant-time or end-to-end erasure guarantee is claimed.

## Source guide

The [workspace](workspace.blood) keeps one application import, `starknet`, across the [SDK source](src). The [consensus packages](consensus) can be used independently. A file named `*_tests.blood` exercises the code beside it.

| I want to work on | Start here |
| --- | --- |
| Field values, serialization and proofs | [Core](src/core) · [Merkle and state proofs](src/core/proofs) |
| Accounts and transactions | [Account API](src/accounts) · [Sierra and CASM](src/accounts/classes) · [Typed messages](src/accounts/typed_data) |
| Contracts and events | [ABI and messaging](src/contracts) · [Binding generator](tools/bindgen) |
| Signing and hashing | [Signing](src/crypto/signing) · [Hash functions](src/crypto/hash) |
| Requests and subscriptions | [RPC](src/providers/rpc) · [HTTP](src/providers/http) · [WebSocket](src/providers/websocket) |
| Transaction processing | [Admission and reservations](src/node/admission) · [Storage and recovery](src/node/storage) · [Relay](src/node/relay) |
| Consensus proposals | [Candidate values](consensus/proposal) · [Parallel preparation](consensus/prepare) · [Builder](consensus/builder) · [Streaming](consensus/stream) |
| Running and measuring code | [Examples](examples) · [Benchmarks](bench) · [Published results](results) |

Run focused tests from `sdk/` with `blood test src/node/admission --release --guard` or `blood test consensus/stream --release --guard`.

## Coverage

The compatibility reference is [starknet-rust at 941f286b](https://github.com/software-mansion/starknet-rust/tree/941f286b34fc453c0de9d52fcb187281c9a2fa8f). The SDK aims for wire and value compatibility. Its API uses Blood ownership, services and explicit errors.

| Area | Public entry points | Boundaries |
| --- | --- | --- |
| Values and ABI | `parse_felt`, `hex`, `decimal`, `Calldata`, `CairoReader`, `U256`, `eth_address`, `hash256` | Strict input, checked widths and complete-consumption checks |
| Hashing | `selector`, `storage_address`, `contract_address`, `PedersenTable`, `poseidon_hash_many`, `MsgFromL1.hash`, `MsgToL1.hash` | Message hashes retain all 256 bits |
| Typed messages | `typed_data_hash`, `TypedSchema`, `MerkleTree`, `verify_proof` | SNIP-12 revisions 0 and 1, bounded nesting |
| Accounts | `Account`, `InvokeV3`, `DeclareV3`, `DeployAccountV3`, `UdcDeployment` | Current V3 writes, legacy and current multicalls, historical ID helpers |
| Classes | `FlattenedSierraClass`, `CompiledClass`, `bindgen` | Sierra and segmented CASM hashes, generated calls and event decoders. No compiler or Cairo 0 declaration builder |
| RPC | `Starknet`, `Rpc`, `RpcBatch`, `EventPager`, `HttpProvider`, `HttpConnection` | Typed projections, raw result access and Patricia proof checks using a trusted V0 state commitment |
| Transport | HTTP/1.1, `WebSocketSession`, subscriptions | Numeric-address cleartext HTTP. Applications supply TLS, DNS, credentials, WebSocket transport and reconnect policy |
| Block proposals | [Build from the journal](consensus), [publish early](consensus/builder#stream-without-a-second-frame) and [replay](consensus/builder#rebuild-or-replay-a-live-proposal) | The optional packages share SDK types. The host supplies execution, state commitments and consensus authentication |
| Node integration | `AdmissionPool`, `DurablePool`, `Journal`, `RelayNetwork`, `RelayLink`, `ValidationQueue` | Validated transactions, single-writer state, bounded codecs and scheduling. The host owns consensus, execution, networking and reorg policy |

This preview does not cover every Rust API. In particular it omits the legacy sequencer gateway, encrypted keystores, hardware wallet drivers and a managed async subscription runtime.

## Check changes

From the repository root, `make sdk-check` checks and lints the workspace, runs guarded tests, exercises TCP loopback and the offline app, generates contract bindings and checks benchmark fixtures. `make -C sdk package-check` verifies the **committed** SDK through a locked Git dependency and compiles the examples in this guide and the account, provider and admission guides. `make -C sdk sanitize` runs the address and undefined-behaviour sanitizers separately.

The optional [mainnet archive check](BENCHMARKS.md#mainnet-archive) covers transaction IDs, receipts, events, relay messages and journal recovery across 1,000 pinned blocks.

The optional [account](bench/accounts/README.md) and [Perseverance](bench/perseverance/README.md) peers are separate reference programs used for testing and measurement. The SDK never starts or links them.

[Apache 2.0](../LICENSE) · [Provenance](../NOTICE.md)
