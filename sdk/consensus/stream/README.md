# Proposal streams

`proposal_stream` implements Perseverance’s [stream v2 batching](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/consensus/stream/src/v2.rs) in Blood. It uses the network’s 1 MiB batch size, 1,024-batch ceiling and 5.5 MiB maximum candidate size. Supply the actual manifest limits for your network.

## Install with the SDK

Use the [SDK Git dependency](../../README.md#install) for each package you import. Keep the URL and full revision identical so Blood resolves a single copy of `starknet`. Revision `87a6974959d31501a4b9071425e9282310df455c` supports all five packages. Use the SDK’s four capability grants for all packages. Only `proposal_prepare` also needs `.Scheduler` in its dependency grant and in the app.

| Package name | Git path |
| --- | --- |
| `starknet` | `sdk` |
| [`proposal`](../proposal) | `sdk/consensus/proposal` |
| `proposal_stream` | `sdk/consensus/stream` |
| [`block_builder`](../builder) | `sdk/consensus/builder` |
| [`proposal_prepare`](../prepare) | `sdk/consensus/prepare` |

Run `blood pkg lock` and `blood check --frozen` in your application. In this checkout, `python3 sdk/bench/check_consensus.py` builds the guide examples in a separate app and verifies the reassembled proposal’s ID. See the [integration guide](../) for a journal-backed proposal and replay.

## Split a candidate and reassemble it

```blood
namespace app

pub fn transfer(frame: [u8], limits: proposal_stream.Limits)
    -> std.bytes.Bytes fails { proposal_stream.StreamError } {
    let split = proposal_stream.Split.new(frame, limits)?
    let receiver = proposal_stream.Receiver.with_capacity(limits, frame.len())?
    while split.peek() is .Some(batch) {
        receiver.push(batch.index, batch.bytes)?
        split.advance()?
    }
    receiver.finish(split.finish()?)?
    proposal_stream.Receiver.into_payload(move receiver)?
}
```

`Split.new` verifies the 19-byte candidate header and each length prefix before lending any bytes. It records at most twelve end offsets in fixed storage. `peek()` and `batch(index)` borrow the original frame. Call `advance()` only after a successful downstream write. The final `Summary` includes the original payload length, entry count and actual batch count.

`Receiver.new(limits)?` grows on demand. Use `with_capacity` for a trusted size hint and `reset()` for reuse. For early handling, call `offer(index, bytes)?`. If it returns `.Busy`, consume `ready()`, call `drain()` and retry the same batch. `push` instead combines unread groups. Each group exposes its first entry index, count and whole entry bytes. The receiver withholds an unfinished entry across full-size batches and rejects a short batch ending mid-entry.

## Publish while building

An `Emitter` owns one growing candidate frame. Commit complete headerless entries with `push(entries)?`. The emitter plans boundaries as entries arrive, so flushing and sealing need no second scan. A successful `flush(min_bytes)?` stages their batches and applies the upstream reserve for later entries. If it returns false, continue adding entries. Call `peek()` and `advance()?` as on a split. While a batch is waiting, another commit or flush returns `.Busy`. A build can `restart()` until its first acknowledged batch.

Use `seal()?` for an emitter-built frame or `seal_with(frame)?` to close against a separately built candidate. The latter compares the entire committed prefix, including unsent bytes, then validates only the new suffix and the final header. Drain the last batches, then obtain the Fin metadata from `finish()?`. Borrow `payload()?`, transfer ownership with `Emitter.into_payload(move emitter)?`, or call `reset()?` to reuse storage.

## Frame messages

A `StreamId { height, round }` writes a complete v2 message into a reusable `std.bytes.Bytes`. The writers append on success and leave the buffer untouched on error. The two nested framing versions stay at 1. The v2 part kinds and lengths follow the [consensus profile](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/protocol/profiles/consensus-profile/src/part.rs).

| Writer | Sequence | Fields |
| --- | --- | --- |
| `id.write_init(init, mut out)?` | 0 | 48-byte proposer and a 362- or 402-byte CandidateInputs frame |
| `id.write_batch(batch, mut out)?` | index + 1 | Zero-based index and 1 to 1,048,576 bytes |
| `id.write_fin(fin, mut out)?` | batches + 1 | Payload length, count, 144-byte candidate ID and 64 opaque authentication bytes |
| `id.write_end(batches, mut out)?` | batches + 2 | End marker |

For a vectored send, `id.write_batch_header(batch, mut out)?` appends just the 60-byte prefix. Transmit the prefix and `batch.bytes` as one logical message. Advance the producer only after both slices were accepted.

`message_size(prefix)?` returns the bounded total size or `.None` while waiting for the first 35 to 39 bytes. `Message.decode(bytes, limits)?` consumes exactly one frame and lends its contents. It checks the sequence slot, position, inner lengths, input field encodings and the height-dependent historical block record. The Fin parser checks widths, leaving authentication to the consensus layer.

## Handle reordered delivery

Create one `Assembler.new(id, expected_proposer, limits)?` per admitted publisher and stream. Pass each complete message to `assembler.offer(wire)?`. The assembler accepts Init, batches, Fin and End in any order. In-order batch bytes go directly to the final frame. Only batches beyond a gap require temporary storage. They share a reusable byte buffer and a table of at most 1,024 offsets.

| Progress | Next step |
| --- | --- |
| `.Accepted` | Wait for the next message. |
| `.Duplicate` | An identical message is already held. No additional space was consumed. |
| `.Busy` | Keep this message. Drain ready entries or supply the missing `next_index()` batch, then retry. |
| `.Complete` | Read `init()`, `fin()` and `payload()?` for application validation. |

`Assembler.with_window(id, expected_proposer, limits, window)?` sets local caps on live queued bytes and batch count. The gap buffer compacts in place when its length would exceed twice the configured window, including eight bytes of internal metadata per slot. Missing batches can still close a full window. Set `ahead_batches: 0` for ordered delivery only. `reserve_bytes` optionally reserves frame capacity from a local size hint. Set `read_ahead: true` only for a stream from its authenticated proposer. This exposes `ready()` after Init and applies backpressure until `drain()`.

A malformed or conflicting message invalidates the stream and any early results. An assembler in `.Failed` or `.Complete` rejects additional messages. Call `reset(id, expected_proposer)?` to reuse capacity. The [assembly tests](assemble_tests.blood) cover every ordering of a five-message stream, late and repeated parts, bounded gaps and allocation-free reuse across a 1,024-batch reverse delivery.

## Scope

These operations check stream framing. Transaction bodies remain opaque. Validate the reconstructed payload with the candidate codec and check consensus bindings before accepting it. Treat early entries as speculative. The default `Limits {}` checks the maximum physical payload size. Set `max_txs` and `max_payload_bytes` from the network profile. The development-only tag `0x20` is permitted only at entry zero with `allow_dev_storage: true` and payload version 2. Ordinary payloads use version 1 even on stream v2.

Run `blood test consensus/stream --release --guard` from the SDK workspace.
