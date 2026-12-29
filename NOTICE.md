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
