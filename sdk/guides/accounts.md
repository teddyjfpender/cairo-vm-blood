# Starknet accounts in Blood

An account combines a Starknet address, a chain ID, and a call encoding. Preparing a request, approving its hash and submitting it are separate operations. The SDK never starts a network request while hashing, serializing or signing.

| I want to… | Start with |
| --- | --- |
| Invoke a contract | `Account.prepare_invoke` or `InvokeV3.from_calls` |
| Declare a Sierra class | `FlattenedSierraClass.from_json`, `CompiledClass.class_hash`, `Account.prepare_declare` |
| Deploy an account | `DeployAccountV3.prepare` and `DeployAccountV3.address` |
| Deploy through a UDC | `UdcDeployment.call` and `UdcDeployment.address` |
| Use a separate signer | `sign_request` for asynchronous approval or `sign_with` for a callback |
| Reuse work across transactions | `InvokeV3.template`, `InvokeV3.series` and `PedersenTable` |

## Prepare an ERC-20 transfer

Use a local or trusted node with [the HTTP provider](providers.md). Include `.Net` and `.Clock` in the application's package capabilities and provide `std.sys.Host` at its root. Set `account.chain_id` to the intended network, for example `starknet.short_string("SN_SEPOLIA")?`. Choose `.New` for modern accounts or `.Legacy` for Cairo 0 offset-based multicalls.

The example first checks the node's chain ID. It fetches a nonce and estimates the transfer on the pre-confirmed state. It rounds gas amounts up by 25% and prices by 10%, then checks both against caller-supplied limits for each resource. No transaction has been submitted when this function returns.

```blood
pub fn transfer_query(
    provider: starknet.HttpProvider,
    account: starknet.Account,
    token: starknet.Felt,
    recipient: starknet.Felt,
    amount: starknet.U256,
    limits: starknet.ResourceBoundsMapping,
) -> starknet.InvokeV3
    needs { std.sys.Net, std.sys.Clock, std.sys.Poll }
    fails { starknet.AccountError, starknet.RpcError, starknet.CodecError } {
    let data = starknet.Calldata.with_capacity(3)
    data.push(recipient)?
    data.push_u256(amount)
    let call = starknet.Call.new(token, "transfer", starknet.Calldata.finish(move data))?
    let options = starknet.PrepareOptions {
        fees: starknet.FeePolicy {
            amount_margin_bps: 2500,
            price_margin_bps: 1000,
            limits: .Some(limits.clone()),
        },
    }
    provide { starknet.AccountProvider.Http(provider) } {
        account.check_chain()?
        account.prepare_invoke([move call], options)?
    }
}
```

Append additional calls to the slice passed to `prepare_invoke` for an atomic multicall. `PrepareOptions.block` selects a different block. Supply `nonce: .Some(n)` when reserving nonces outside the SDK. Parallel nonce lookups can return the same value. Coordinate their allocation per account and chain before signing.

## Approve and submit

Use a signer under your own custody policy. The callback gets `SignRequest` with transaction kind, sender, chain ID, nonce, query flag, transaction hash and an optional class hash. It may inspect the original transaction to check fees and calldata. Return `.Some(signature_words)` to approve or `.None` to decline. Sign the supplied hash directly. A signature may contain more than two felts if the account ABI requires it.

```blood
pub fn approve_and_submit(
    account: starknet.Account,
    tx: starknet.InvokeV3,
    approve: starknet.SignRequest -> Option<Vec<starknet.Felt>>,
) -> starknet.Submission
    needs { starknet.AccountProvider }
    fails { starknet.AccountError, starknet.RpcError } {
    account.submit_invoke(tx, approve)?
}
```

Call this inside `provide { starknet.AccountProvider.Http(provider) } { … }` or implement the `AccountProvider` service for another transport. Account submission checks the sender against the selected account. All three submit methods compare the returned transaction hash with the locally signed hash. Deployments and declarations also check the returned address or class hash. A mismatch, lost HTTP reply or timeout can occur after acceptance. Check status by the locally computed hash before considering another submission.

For asynchronous approval, keep the prepared transaction immutable, obtain `tx.sign_request(chain_id, false)?` and pass its `transaction_hash` to the signer. Use `tx.submission_request(signature)?` to build an RPC request when the signer returns. `tx.sign_with(chain_id, false, approve)?` produces a local hash and JSON body without sending it. A query uses version `2^128 + 3` and requires its own signature.

## Fees and account deployment

- `PrepareOptions{}` defaults to a 50% margin on quantities and prices. `FeePolicy` uses basis points, rounds up with integer arithmetic and keeps both halves of every 128-bit price. Set `limits` to reject an excessive bound. Limits cover resource quantities and prices. The transaction tip is caller-controlled.
- Convenience preparation requests an unsigned estimate with `SKIP_VALIDATE`. Account validation can consume additional gas. To include it, start with `TxV3.draft(nonce, tip)?`, sign the query hash, build `invoke.estimate_request(block, signature, false)?` and apply the one-item response with `invoke.tx.apply_estimate(response, policy)?`. Review the adjusted bounds and sign the execution hash separately.
- If the nonce and resource bounds are already known, construct `TxV3` directly and call `account.invoke(move tx, calls)?`. The SDK makes no provider calls on this path. For custom paymaster data, deployment data, proof facts or DA modes, fill the typed fields before estimating or signing.
- `DeployAccountV3.prepare` defaults to nonce zero. It derives the sender from class hash, salt and constructor calldata. `UdcDeployment` builds a `deployContract` call instead. Choose `NEW_UDC`, `LEGACY_UDC` or your network's explicit UDC address. A unique deployment includes the deploying account in the salt calculation.
- `FlattenedSierraClass.from_json` accepts the flattened 0.1.0 RPC form with an ABI string. For a Sierra compiler artifact with a structured ABI, use `FlattenedSierraClass.from_artifact` to serialize it in schema order with Cairo’s Python-style separators. ABI bytes, including whitespace, affect its hash. `CompiledClass.from_json` reads hash-relevant fields of a CASM artifact and checks segment coverage during hashing. Select `.Poseidon` or `.Blake2s` for the target network. Supply the resulting compiled class hash to `prepare_declare`. These helpers neither compile Sierra nor establish that two artifacts came from the same build.

## Reuse expensive work

Use `append_broadcast_json(signature, query_only, mut out)?` for all three transaction kinds when batching into a caller-owned string. Reserve capacity once with `std.text.with_capacity`. Validation failures leave existing output unchanged. The proof encoder packs big-endian words into a fixed-size 768-byte scratch buffer.

`InvokeV3.template(chain_id, query_only)?` captures all hash inputs except nonce and calldata. Call `template.hash(nonce, calldata)?` for each new transaction. If only the nonce varies, use `InvokeV3.series(chain_id, query_only)?` then `series.hash(nonce)?`. Both snapshots store fixed-size digest state and retain no input buffers. Rebuild a snapshot after changing any captured field.

`PedersenTable.new()` builds about 1 MiB of immutable points for repeated public hashes. Keep it across a batch. `table.storage_addresses_into(name, keys, mut out)?` computes independent single-key slots using groups of up to 64 keys. The input and output lengths must match. `storage_address(name, keys)?` computes one slot for a nested map.

Use `parse_felt` for untrusted wire values. The low-level hash functions require canonical field inputs. The transaction APIs report malformed inputs through `AccountError`. `stark_verify` reports malformed signatures through `SignatureError` and returns `false` for a well-formed mismatch. Reuse `StarkVerifyingKey.from_x` for the same public key.

## Check historical transaction IDs

Use `HistoricalTransaction.hash(chain_id, query_only)?` or `hash_with_table(table, chain_id, query_only)?` for versioned Pedersen transaction IDs. Supported variants are Invoke v0/v1, Declare v0/v1/v2, DeployAccount v1, Deploy v0 and L1Handler v0. The read-only Invoke, Declare and DeployAccount v3 variants accept an explicit resource layout. Choose `.L1AndL2` for historical transactions without an L1 data gas bound and set that unused bound to zero. Choose `.All` for the current three-resource hash. Historical declarations take a class hash directly, so checking an archived ID does not require the full class. The oldest pre-version hash rules are outside this API.

## Native signing status

`StarkSigningKey.from_bytes(mut input)` imports a big-endian 32-byte scalar and wipes the source array, including on invalid input. Immediately register `defer starknet.StarkSigningKey.wipe(move key)` for the linear key. `key.sign(hash)?` uses deterministic Stark ECDSA with RFC 6979. `key.account_signature(request)` returns the conventional `[r, s]` layout.

The native signer and Blood toolchain are unaudited. Treat this as interoperability support. Use an independently reviewed signer for live custody. Source-array wiping and key disposal do not guarantee erasure of every temporary value, and the implementation carries no constant-time guarantee.

See [the differential checks and microbenchmarks](../bench/accounts/README.md) for reproducing the interoperability tests.
