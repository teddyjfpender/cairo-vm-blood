# Provider checks

From `sdk/`, with Blood 0.0.25 on PATH, run the TCP fixture and the in-process codec benchmarks separately.

```sh
blood run --release rpcinterop.main
blood test bench/providers/bench.blood --release --guard
blood bench -k rpcinterop --samples 15 --warmup-ms 250 --min-ms 250
```

The fixture binds an ephemeral IPv4 loopback port. It compares each POST against an independently assembled HTTP request, serves a length-delimited response and a chunked batch in reverse ID order, and checks both the one-shot and persistent APIs. No external node or network service is needed. The pure decoder and simulated-I/O tests also run as part of `blood test`.

The batch measurements encode the same 64 chain ID queries per iteration. The fresh case constructs new output and batch buffers. The reuse case resets both between iterations. The call measurements decode an identical 64-word full-width result. The owned case retains a JSON result string and returns a new vector. The reuse case borrows the validated wire slice and appends into reserved capacity. Times are per batch or complete call response and exclude all transport costs.

The estimate measurements build the same fee request for an Invoke V3 with 64 full-width calldata words. Both begin with the same typed transaction, an empty signature, and validation skipped on the node. The direct case calls `tx.estimate_request`. The JSON case calls `tx.broadcast_json` and feeds the resulting string to `Rpc.estimate_fee`, which must validate the external JSON. The test checks byte-for-byte equivalence of both requests. Timing includes SDK validation and parameter construction. It excludes signing, envelope encoding, network traffic, and execution.

These measurements compare SDK usage patterns on the local machine. They provide no network throughput estimate or comparison with another language.
