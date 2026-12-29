# Starknet RPC in Blood

Build a request once. Send it through the included HTTP client, or exchange its JSON through your own transport. The codec uses only Blood's standard library. Pure requests require no host services. For a Git dependency, grant the [package capabilities](README.md#install) at import time.

## Read a nonce

The block reference is part of the request. Choose `.Latest`, `.PreConfirmed`, `.L1Accepted`, `.Number(123)`, or `.Hash(hash)`. Storage proofs and block traces require a confirmed block.

```blood
namespace app

pub fn read_nonce(address: starknet.Felt) -> starknet.Felt
    needs { std.sys.Net, std.sys.Clock, std.sys.Poll } fails { starknet.RpcError } {
    let provider = starknet.HttpProvider.local(5050)
    let request = starknet.Rpc.get_nonce(.Latest, address)?
    provider.send(request)?.as_felt()?
}
```

Provide `std.sys.Host` at your application's entry point and grant the application `.Net` and `.Clock` capabilities. The SDK itself installs no host layer. Set `provider.path` to the route configured by your node. It defaults to `/`.

For a deterministic test or a different transport, encode a numeric request ID and check the same ID in the reply.

```blood
test "nonce from a recorded reply" {
    let request = starknet.Rpc.get_nonce(.Latest, starknet.felt(7))?
    let wire = request.encode(42)?
    assert wire == r#"{"jsonrpc":"2.0","id":42,"method":"starknet_getNonce","params":{"block_id":"latest","contract_address":"0x7"}}"#
    let reply = r#"{"jsonrpc":"2.0","id":42,"result":"0xa"}"#
    assert request.decode(42, reply)?.as_felt()? == starknet.felt(10)
}
```

## Choose a transport

| API | Behavior |
| --- | --- |
| `provider.send(request)?` | Opens a single HTTP connection and closes it on every exit. |
| `provider.send_batch(batch)?` | Sends one HTTP POST containing the batch. The results are in submission order. |
| `provider.connect()?` | Reuses a socket, readiness queue and buffers for successive requests and batches. |
| `request.encode(id)?` and `request.decode(id, json)?` | Works with recorded data, a TLS client, an IPC bridge, or your own message transport. |
| `request.result_bytes(id, bytes)?` | Returns a validated slice of the original buffer, with no copy of the result. |

Use `HttpProvider.local(port)` for loopback, or construct `HttpProvider { address: socket_address, path: "/rpc" }` with a numeric IPv4 or IPv6 `std.sys.SocketAddr`. The built-in client uses **cleartext HTTP/1.1** and targets local nodes or trusted networks. It supports Content-Length, ordinary chunked responses, and close-delimited bodies. It rejects conflicting framing, compressed bodies, chunk extensions and trailers. It does not implement DNS, TLS, redirects or authentication. For an HTTPS endpoint, pass the encoded request through your application's authenticated transport.

`timeout_ms` defaults to 30,000 and accepts 1 through 86,400,000. One-shot calls share a deadline across connection establishment, writes and reads. Persistent connections use a separate deadline per exchange. A connection is linear in Blood, so the compiler checks that every exit consumes it.

```blood
pub fn two_heights(provider: starknet.HttpProvider) -> (u64, u64)
    needs { std.sys.Net, std.sys.Clock, std.sys.Poll } fails { starknet.RpcError } {
    let connection = provider.connect()?
    defer starknet.HttpConnection.close(move connection)
    let request = starknet.Rpc.block_number()
    let first = connection.send(request)?.as_u64()?
    let second = connection.send(request)?.as_u64()?
    (first, second)
}
```

After a server requests closure, a timeout, or a malformed response, `connection.reusable()` returns false. The client never retries a write. A timeout can occur after the server accepted a transaction. Check its expected transaction hash before deciding whether to resubmit.

## Batch independent reads

```blood
test "a batch is ordered by its requests" {
    let batch = starknet.RpcBatch.new(10)
    assert batch.push(starknet.Rpc.chain_id())? == 10
    assert batch.push(starknet.Rpc.block_number())? == 11
    let wire = batch.encode()?
    assert wire.starts_with("[")
    let reply = r#"[{"id":11,"result":300,"jsonrpc":"2.0"},{"id":10,"result":"0x1","jsonrpc":"2.0"}]"#
    let results = batch.decode(reply)?
    assert results[0] is .Ok(chain) && chain.as_felt()? == starknet.felt(1)
    assert results[1] is .Ok(height) && height.as_u64()? == 300
}
```

Each slot is a `Result<RpcResult, RpcFault>`. A remote failure leaves the other slots available. A duplicate, missing or unexpected ID fails the entire batch. Server execution order is unspecified, so avoid putting dependent writes into the same batch. For a consistent read across endpoints, resolve a block hash once and use `.Hash(hash)` on each request that accepts a block ID.

## Request and response guide

The method names and fields follow the [starknet-rust JSON-RPC provider at 941f286b](https://github.com/software-mansion/starknet-rust/blob/941f286b/starknet-rust-providers/src/jsonrpc/mod.rs). The request builders cover its 31 ordinary method names. Builders taking arguments validate them and can fail with `RpcError`. Use the exact `RpcResult` accessor for the response you expect. Complex payloads remain available through `.cursor()` or `.json()`. Cursors borrow the reply, so keep the reply alive while reading.

| `starknet.Rpc` request | `RpcResult` accessors |
| --- | --- |
| `spec_version()`, `chain_id()`, `syncing()` | `.as_str()?`, `.as_felt()?`, `.sync_status()?` respectively |
| `block_number()`, `block_hash_and_number()` | `.as_u64()?`, `.block_hash_and_number()?` |
| `get_block_with_tx_hashes(block)` | `.block_header()?`, `.starknet_version()?`, `.transaction_hashes()?` |
| `get_block_with_txs(block, details)`, `get_block_with_receipts(block, details)` | `.block_header()?`, `.transactions()?` and `Transaction.from_cursor(row)?` or `Transaction.from_pair(row)?` |
| `get_block_transaction_count(block)` | `.as_u64()?` |
| `get_state_update(block)`, `get_state_update_for(block, addresses)` | `.state_roots()?`, `.state_diff()?` |
| `get_storage_at(address, key, block)`, `get_storage_with_metadata(address, key, block)` | `.storage()?` with an optional last-update height |
| `get_storage_proof(block, proof_request)`, `get_messages_status(l1_hash)` | `.storage_proof()?` or `.messages_status()?` |
| `get_transaction_status(hash)`, `get_transaction_receipt(hash)` | `.status()?`, `.receipt()?` |
| `get_transaction_by_hash(hash, details)`, `get_transaction_by_block_id_and_index(block, index, details)` | `.transaction()?` for the selected transaction version |
| `get_nonce(block, address)`, `get_class_hash_at(block, address)` | `.as_felt()?` |
| `get_class(block, class_hash)`, `get_class_at(block, address)` | `.cursor()` or `FlattenedSierraClass.from_json(result.json())?` for flattened Sierra |
| `call(call, block)` | `.as_felts()?` for ABI decoding |
| `get_events(filter, token, chunk_size)` | `.events()?` |
| `estimate_fee(requests, flags, block)`, `estimate_message_fee(message, block)` | `.fees()?` in FRI, `.message_fee()?` in WEI |
| `simulate_transactions(block, requests, flags)` | `.simulations()?`, `.simulation_fees()?`, `.initial_reads()?` |
| `trace_transaction(hash)`, `trace_block_transactions(block, details)` | `.trace()?` for one trace, `.traces()?` and `.initial_reads()?` for a block |
| `add_invoke_transaction(json)`, `add_declare_transaction(json)`, `add_deploy_account_transaction(json)` | `.submission()?` with the transaction hash and any class hash or contract address |

Transaction details accept `.Standard` or `.IncludeProofFacts`. Block traces accept `.Standard` or `.ReturnInitialReads`. The simulation and trace accessors recognize both plain arrays and responses containing initial reads. Typed projections check the fields they consume and leave other fields available in the original JSON. They do not validate a proof or execute a transaction.

### Read transactions, traces and proof nodes

`result.transaction()?` returns the transaction hash, version, signature and a `HistoricalTransaction` value. The reader distinguishes Invoke V0, V1 and V3, Declare V0 through V3, Deploy Account V1 and V3, Deploy V0, and L1 Handler V0. A missing V3 L1 data bound selects the older two-resource layout. The legacy maximum fee must fit in 128 bits. The read API keeps the reported hash and the decoded fields separate. Compare the two explicitly when checking a transaction against a known chain.

```blood
pub fn matches_chain(result: starknet.RpcResult, chain: starknet.Felt)
    -> bool fails { starknet.RpcError, starknet.AccountError } {
    let tx = result.transaction()?
    tx.content.hash(chain, false)? == tx.transaction_hash
}
```

Keep the result alive while borrowing a transaction array. A block with receipts stores its transaction hash in the receipt. `starknet.Transaction.from_pair(row)?` handles this form and rejects mismatched types or hashes.

```blood
pub fn first_receipt(result: starknet.RpcResult)
    -> Option<starknet.TransactionReceipt> fails { starknet.RpcError, std.json.Bad } {
    let rows = result.transactions()?
    let .Some(row) = rows.next_elem()? else { return .None }
    let (_, receipt) = starknet.Transaction.from_pair(row)?
    .Some(move receipt)
}
```

For a trace, use `result.trace()?` or `TransactionTrace.from_cursor(row)?` on a block trace or simulation row. `.validate()?`, `.execution()?` and `.fee_transfer()?` borrow only the selected invocation. Declarations have no execution call. A reverted execution can carry `.revert_reason()?`. Traverse children through `invocation.calls()?` and decode an individual child with `FunctionInvocation.from_cursor(child)?`. Calldata, output words, events and messages are decoded only on demand.

`result.storage_proof()?` checks node shapes and path widths, rejects duplicate hashes within each node map, and provides sorted hash lookup through `proof.classes_proof.lookup(hash)`, `proof.contracts_proof.nodes.lookup(hash)` and `proof.contracts_storage_proofs[i].lookup(hash)`. The outer storage array keeps the contract order. For verification, supply a `StateAnchor` from a block header you have independently authenticated.

### Verify a storage read

The [Starknet state commitment](https://docs.starknet.io/learn/protocol/state) ties the two global trie roots to the header. Use the current `STARKNET_STATE_V0` scheme. The SDK verifies paths in left/right order over 251 bits. This differs from the sorted pairs used in application Merkle proofs.

```blood
pub fn read_proven(proof: starknet.StorageProof, anchor: starknet.StateAnchor,
                   table: starknet.PedersenTable, address: starknet.Felt, key: starknet.Felt)
    -> starknet.Felt fails { starknet.StateProofError } {
    let .Some(contract) = proof.contract(anchor, table, address, 0)? else {
        fail .MissingLeaf
    }
    proof.storage_at(contract, table, 0, key)?
}
```

This example requests one contract and one storage proof. For larger requests pass the corresponding leaf and storage-proof indexes separately. Build `PedersenTable.new()` once and reuse the table and verified contract for many keys. A verified divergent edge establishes absence. A missing node, a mismatched root or an invalid edge fails the check. Existing contract leaves require an explicit storage root. `proof.check_class(anchor, class_hash, compiled_hash)` verifies class membership. Pass zero as the compiled hash to check absence.

The API assumes a trusted block hash and state root. Reading the claimed root from the same untrusted reply does not establish trust. Older state commitment rules and header consensus verification are outside this helper.

### Submit and simulate

For an `InvokeV3`, `DeclareV3`, or `DeployAccountV3`, build the request directly into one JSON buffer. Choose a signature for the version in the request.

| Typed request | Version |
| --- | --- |
| `tx.submission_request(signature)?` | Executable |
| `tx.estimate_request(block, signature, skip_validate)?` | Query |
| `tx.simulation_request(block, signature, flags)?` | Query |

The RPC layer checks field encodings. The account API handles signing and transaction hashes. If the account requires a signature for validation, sign the query hash for estimates and simulations, then sign the executable hash separately before submission. For a sequence, pass the ordered transaction JSON strings to `Rpc.simulate_transactions` or `Rpc.estimate_fee`. JSON request builders check the V3 discriminator, bounds and required fields and reject query-only submissions.

```blood
pub fn simulate(tx: starknet.InvokeV3, signature: [starknet.Felt])
    -> starknet.RpcRequest fails { starknet.AccountError, starknet.RpcError } {
    let flags = starknet.SimulationFlags { return_initial_reads: true }
    tx.simulation_request(.Latest, signature, flags)?
}
```

### Page through events

An empty address list matches all contracts. Each key position is a list of alternatives. An empty position is a wildcard. Keep the continuation token opaque. Advance the pager after processing a page successfully and save `pager.token()` alongside the application checkpoint. An immediately repeated token or too many pages returns an error.

```blood
pub fn count_events(provider: starknet.HttpProvider, address: starknet.Felt) -> u64
    needs { std.sys.Net, std.sys.Clock, std.sys.Poll } fails { starknet.RpcError } {
    let filter = starknet.EventFilter {
        from_block: .Some(.Number(100))
        to_block: .Some(.Number(200))
        addresses: [address]
    }
    let pager = starknet.EventPager.new(move filter, 128, 100)?
    let count = 0u64
    while pager.next_request()? is .Some(request) {
        let page = provider.send(request)?.events()?
        pager.accept(page)?
        count += page.events.len()
    }
    count
}
```

### Subscription messages

If your transport already exchanges complete WebSocket messages, use the JSON codecs directly. Use `subscribe_new_heads`, `subscribe_events`, `subscribe_transaction_status`, `subscribe_new_transactions`, or `subscribe_new_transaction_receipts`. Send the subscription request and its unsubscribe request on the same socket. For multiple streams, decode once via `RpcNotification.decode(json)?` and route using `subscription.matches(notice)`.

```blood
test "track one transaction subscription" {
    let request = starknet.Rpc.subscribe_transaction_status(starknet.felt(9))?
    let active = request.decode(4, r#"{"jsonrpc":"2.0","id":4,"result":"stream-a"}"#)?
    let notice = r#"{"jsonrpc":"2.0","method":"starknet_subscriptionTransactionStatus","params":{"subscription_id":"stream-a","result":{"transaction_hash":"0x9","status":{"finality_status":"RECEIVED"}}}}"#
    let (hash, status) = active.receive(notice)?.status()?
    assert hash == starknet.felt(9) && status.finality == .Received
    assert active.unsubscribe()?.method() == "starknet_unsubscribe"
}
```

Handle `.Reorg` before interpreting an ordinary notification. `notice.reorg()?` gives the first and last affected blocks. Use `.head()?`, `.event()?`, `.receipt()?`, `.status()?`, `.transaction()?`, or `.cursor()` for the remaining notification types.

### WebSocket framing over transport bytes

For a byte stream, `WebSocketClient` implements the client handshake and frame codec from [RFC 6455](https://www.rfc-editor.org/rfc/rfc6455.html). It uses the [registered close codes](https://www.iana.org/assignments/websocket/websocket.xhtml#close-code-number) and application ranges. Your application owns the socket, TLS, timeouts, reconnects, and replay. Never reuse an old subscription ID on a new connection.

1. Create `starknet.WebSocketClient.fresh("localhost:5050", "/ws", starknet.WebSocketLimits {})?` under `std.sys.Random`. Write the bytes of `client.request()` once. The peer must upgrade to HTTP 101 with a matching accept value. No extension or subprotocol is requested.
2. For each incoming byte slice, initialize `let at = 0u64` and loop over `client.receive(bytes, mut at)?` until it returns `.None`. One read may carry several frames or part of a handshake. Wait for `.Open` before sending data.
3. Wrap JSON with `client.text(json, starknet.WebSocketMask.fresh()?)?`. Write the returned bytes completely before sending the next frame. A mask is linear and consumed by one frame. If your transport supplies its own secure randomness, pass a fresh 16-byte nonce to `WebSocketClient.new` and a fresh four-byte mask to `WebSocketMask.from_bytes` for every frame.
4. Route `.Text(json)` to the matching subscription. Echo a `.Ping(bytes)` with `client.pong(bytes, starknet.WebSocketMask.fresh()?)?` as soon as possible. The codec permits control frames between data fragments and validates text as UTF-8 after reassembly.
5. On `.Close(info)`, if the state is `.PeerClosing`, send `client.close(info, starknet.WebSocketMask.fresh()?)?`. If you initiated the close, wait for the peer's reply. `client.eof()?` reports a truncated stream unless both close frames were exchanged. A framing or UTF-8 error is terminal. Discard the client and close the transport.

By default one message may contain up to 64 MiB in 4,096 fragments. Adjust `WebSocketLimits` within the supported bounds of 1 byte through 64 MiB and 1 through 65,536 fragments. Control payloads are limited to 125 bytes. For large outbound text, split at UTF-8 boundaries and call `.text_part(text, final, move mask)?` for each part. See the [local frame vectors](rpc_websocket_tests.blood) for fragmented messages, control frames and both close directions.

## Bounded decoding and reuse

The codec accepts JSON-RPC 2.0 replies with one matching unsigned integer ID and exactly one result or error. It rejects malformed UTF-8, unpaired surrogates, trailing documents and duplicate member names, including names spelled with different escapes. A single remote error is `RpcError.Remote(fault)`. The fault keeps its ID, signed code, message, and optional raw data, distinguishing an omitted field from JSON null.

| Limit | Value |
| --- | --- |
| Encoded request, including batch framing | 16 MiB |
| Response body | 64 MiB, lowerable via `provider.response_limit` |
| Requests per batch | 4,096 |
| JSON depth | 128 levels |
| Object members and raw key length | 1,024 names per object, 4,096 bytes per name |
| Typed array length | 262,144 items, with a shared word budget across event or receipt payloads |
| HTTP headers and chunk framing | 16 KiB and 1 MiB respectively |

`RpcBatch.reset(first_id)` retains the batch buffer. `request.encode_into(id, mut text)?` and `batch.encode_into(mut text)?` append to an existing string. Use `std.text.clear(mut text)` between independent messages. For repeated contract reads, reuse a `RpcDecoder` and a vector. A bad word rolls back the append.

```blood
test "decode a call without materializing its JSON result" {
    let decoder = starknet.RpcDecoder.new()
    let words: Vec<starknet.Felt> = Vec.with_capacity(8)
    let wire = r#"{"jsonrpc":"2.0","id":7,"result":["0x3","0x4"]}"#
    decoder.append_felts(7, wire, mut words)?
    assert words[1] == starknet.felt(4)
}
```

The [allocation-budget test](rpc_tests.blood) enforces zero heap allocations and zero buffer copies for a warmed two-request batch and an unescaped contract reply with preallocated output. Larger responses, long or escaped field names, error data and growing output buffers can allocate. The [transport tests](rpc_http_tests.blood) use Blood's simulated network, including partial I/O, timeouts, and persistent connection shutdown.

Run the [external TCP fixture and codec benchmarks](bench/providers/README.md) to check the public API on real loopback sockets and compare fresh versus reused buffers.
