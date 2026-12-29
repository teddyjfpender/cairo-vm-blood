# Proposal streams

`proposal_stream` implements Perseverance’s [stream v2 batching](https://github.com/starknet-innovation/perseverance/blob/baafacf8c9a62832d825d9c4b7d08b05399e36e4/domains/consensus/stream/src/v2.rs) in Blood. It uses the network’s 1 MiB batch size, 1,024-batch ceiling and 5.5 MiB maximum candidate size. Supply the actual manifest limits for your network.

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

An `Emitter` owns one growing candidate frame. Commit complete headerless entries with `push(entries)?`. A successful `flush(min_bytes)?` stages their batches and applies the upstream reserve for later entries. If it returns false, continue adding entries. Call `peek()` and `advance()?` as on a split. While a batch is waiting, another commit or flush returns `.Busy`. A build can `restart()` until its first acknowledged batch.

Use `seal()?` for an emitter-built frame or `seal_with(frame)?` to close against a separately built candidate. The latter checks the entire committed prefix, including unsent bytes. Drain the last batches, then obtain the Fin metadata from `finish()?`. Borrow `payload()?`, transfer ownership with `Emitter.into_payload(move emitter)?`, or call `reset()?` to reuse storage.

## Scope

These operations check stream framing. Transaction bodies remain opaque. Validate the reconstructed payload with the candidate codec and check consensus bindings before accepting it. Treat early entries as speculative. The default `Limits {}` checks the maximum physical payload size. Set `max_txs` and `max_payload_bytes` from the network profile. The development-only tag `0x20` is permitted only at entry zero with `allow_dev_storage: true` and payload version 2. Ordinary payloads use version 1 even on stream v2.

Run `blood test stream --release --guard` from the SDK workspace.
