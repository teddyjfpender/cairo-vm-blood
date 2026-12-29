#!/usr/bin/env python3
"""Build an independent candidate payload, stream and reservation comparison peer."""

import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tomllib

HERE = Path(__file__).resolve().parent
PEERS = HERE.parents[1] / "perseverance"
TOOLS = runpy.run_path(str(PEERS / "build.py"))
REVISION = TOOLS["REVISION"]
extract = TOOLS["extract"]
packages = TOOLS["packages"]
write = TOOLS["write"]
NAME = "proposal-reference"


def prepare(ref, project):
    src = project / "src"
    (src / "inner").mkdir(parents=True, exist_ok=True)
    for path in HERE.glob("*.rs"):
        write(src / path.name, path.read_text())
    template = (HERE / "Cargo.toml.in").read_text()
    escaped = json.dumps(str(ref), ensure_ascii=False)[1:-1]
    write(project / "Cargo.toml", template.replace("@REF@", escaped))

    prepare_stream(ref, src)

    # InnerMempool and its reservation methods are private to the node crate.
    pool = ref / "domains/admission/mc-mempool/src"
    for path in (pool / "inner").glob("*.rs"):
        write(src / "inner" / path.name, path.read_text())
    outcome = extract((pool / "reservation.rs").read_text(), "pub struct SettleOutcome {")
    write(src / "reservation.rs", "#[allow(dead_code)]\n" + outcome)
    # Reuse exactly the admission benchmark's synthetic validated transactions.
    write(src / "fixture.rs", extract((PEERS / "pool.rs").read_text(), "fn fixture("))
    prepare_fill(ref, src)


def between(source, start, end):
    left = source.index(start)
    return source[left : source.index(end, left)]


def prepare_stream(ref, src):
    # Use the actual stream methods and owned message types. The adapter
    # supplies imports and an already-open emitter, excluding Init creation,
    # signature handling, the transport and the rest of the consensus engine.
    consensus = ref / "domains/consensus"
    stream = consensus / "stream/src"
    engine = ref / "third_party/vendor/malachite/code/crates/engine"
    write(src / "streaming.rs", (engine / "src/util/streaming.rs").read_text())
    write(src / "error.rs", (stream / "error.rs").read_text())
    types = (consensus / "context/src/types.rs").read_text()
    publish = (stream / "publish.rs").read_text()
    write(src / "stream_ops.rs", "\n".join((
        between(types, "/// One proposal part (wire", "impl<S: ConsensusScheme> mc::ProposalPart"),
        between(publish, "#[derive(Debug)]\npub(crate) struct Outgoing", "/// The stream of the candidate"),
        extract(publish, "pub(crate) fn payload_len("),
        extract(publish, "pub(crate) fn active("),
        extract(publish, "pub(crate) fn decoded("),
        extract((stream / "split.rs").read_text(), "pub const fn batch_count("),
        between((stream / "v2.rs").read_text(), "pub const MAX_BATCHES:", "/// The transactions of"),
    )))
    emit = (consensus / "application/src/driver/emit.rs").read_text()
    write(src / "emission.rs", between(
        emit, "pub(super) const FLUSH_BYTES:", "impl<A: ConsensusApplication",
    ))


def prepare_fill(ref, src):
    # Candidate preparation is a setup task. Use the same transaction forms
    # that the parallel builder passes by reference into its decision step.
    production = ref / "domains/block-production/mc-block-production/src/candidate"
    execution = ref / "domains/execution/mc-exec/src"
    write(src / "convert.rs", (production / "convert.rs").read_text())
    context = (execution / "production_context.rs").read_text()
    errors = (execution / "candidate/error.rs").read_text()
    execute = (execution / "candidate/execute.rs").read_text()
    rejection = (execution / "candidate/rejection.rs").read_text()
    write(src / "executable.rs", "\n".join((
        extract(context, "#[derive(Clone, Copy, Debug, PartialEq, Eq, thiserror::Error)]\n"
                         "pub enum ExecutionInputsMismatch {"),
        errors[errors.index("/// Why a candidate could not be executed."):],
        extract(rejection, "#[derive(Clone, Debug, PartialEq)]\npub enum RejectionCause {"),
        between(execute, "const CANDIDATE_FLAGS:", "impl TxOutcome {"),
    )))

    # Preserve complete method bodies. Omit BuildJob and fill_block, whose
    # service and scheduling dependencies the ready-offer path does not use.
    build = (production / "build.rs").read_text()
    compile_source = (production / "compile.rs").read_text()
    write(src / "provable.rs", extract(compile_source, "fn provable("))
    facts = (production / "proof_facts.rs").read_text()
    write(src / "proof_facts.rs", extract(facts, "pub(super) fn carries("))
    errors = (production / "error.rs").read_text()
    progress = (production / "progress.rs").read_text()
    refused = (production / "refused.rs").read_text()
    timing = (production / "timing.rs").read_text()
    write(src / "decision.rs", "\n".join((
        between(errors, "/// An execution input that failed a bound.", "impl PeerInvalid {"),
        between(progress, "/// One report of a running build.", "impl<D: ParallelRootStorage>"),
        extract(timing, "#[derive(Debug, Clone, Copy, PartialEq, Eq)]\npub(crate) enum BuildClose {"),
        extract(build, "pub(super) fn convert_offer("),
        extract(build, "pub(super) trait ExecuteOffer {"),
        between(build, "#[derive(Clone, Copy)]\npub(super) struct Ready", "    /// This fill under a block capacity"),
        build[build.index("    /// Decide one offer in a parallel build"):],
        between(refused, "const WHY_CHARS:", "impl<D: ParallelRootStorage>"),
    )))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--out-dir", type=Path, default=TOOLS["DEFAULT_BUILD"])
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    ref, work = args.checkout.resolve(), args.out_dir.resolve()
    if ref == work or ref in work.parents or args.jobs < 1:
        parser.error("choose positive jobs and an output directory outside Perseverance")
    git = ["git", "--no-optional-locks", "-C", str(ref)]
    if subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip() != REVISION:
        parser.error(f"expected Perseverance revision {REVISION}")
    if subprocess.check_output(git + ["status", "--porcelain"]):
        parser.error("use a clean Perseverance checkout")

    project = work / "proposal-project"
    for marker in work.glob("*/.checkout"):
        if marker.read_text() != str(ref):
            parser.error("use a dedicated Cargo target for this checkout")
    prepare(ref, project)
    write(project / ".checkout", str(ref))

    node = ref / "apps/node"
    version = tomllib.loads((node / "rust-toolchain.toml").read_text())["toolchain"]["channel"]
    env = dict(os.environ, RUSTUP_TOOLCHAIN=version, CARGO_TARGET_DIR=str(work / "target"))
    env["PERSEVERANCE_REVISION"] = REVISION
    env["RUSTFLAGS"] = "-C target-cpu=native"
    env.pop("CARGO_ENCODED_RUSTFLAGS", None)
    if args.offline:
        env["CARGO_NET_OFFLINE"] = "true"

    lock = project / "Cargo.lock"
    write(lock, (node / "Cargo.lock").read_text())
    manifest = ["--manifest-path", str(project / "Cargo.toml")]
    subprocess.run(
        ["cargo", "tree", "--quiet", *manifest, "-e", "normal,build"],
        cwd=ref, env=env, stdout=subprocess.DEVNULL, check=True,
    )
    resolved = packages(lock)
    added = resolved - packages(node / "Cargo.lock")
    if added != {(NAME, "0.1.0", None, None)}:
        sys.exit(f"unexpected packages outside the node lockfile: {added}")

    log = work / "proposal-cargo.log"
    print(f"Building {NAME} at {REVISION[:8]} with Rust {version}. See {log}", file=sys.stderr)
    with log.open("w") as output:
        result = subprocess.run(
            ["cargo", "build", *manifest, "--release", "--offline", "--jobs", str(args.jobs)],
            cwd=ref, env=env, stderr=output,
        )
    if result.returncode:
        print("\n".join(log.read_text().splitlines()[-50:]), file=sys.stderr)
        sys.exit(result.returncode)
    if resolved != packages(lock):
        sys.exit("the package set changed while building")
    print(work / "target" / "release" / NAME)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
