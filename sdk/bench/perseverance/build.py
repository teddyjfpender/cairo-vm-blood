#!/usr/bin/env python3
"""Build a benchmark-only peer from a clean, pinned Perseverance checkout."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib

HERE = Path(__file__).resolve().parent
REVISION = "baafacf8c9a62832d825d9c4b7d08b05399e36e4"
DEFAULT_BUILD = HERE.parents[2] / "build" / "sdk" / "perseverance"


def write(path, text):
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def extract(source, start):
    """Complete top-level Rust item ending at the unindented closing brace."""
    offset = source.index("\n" + start) + 1
    return source[offset : source.index("\n}\n", offset) + 3]


def prepare(ref, project):
    src = project / "src"
    (src / "inner").mkdir(parents=True, exist_ok=True)
    for path in HERE.glob("*.rs"):
        write(src / path.name, path.read_text())

    # Local copies keep the private module tree intact. Only its service layer's
    # settlement result type is needed from outside that tree.
    pool = ref / "domains/admission/mc-mempool/src"
    for path in (pool / "inner").glob("*.rs"):
        write(src / "inner" / path.name, path.read_text())
    result = extract((pool / "reservation.rs").read_text(), "pub struct SettleOutcome {")
    write(src / "reservation.rs", "#[allow(dead_code)]\n" + result)

    # Only the rejection scope type crosses the submit service boundary.
    relay = ref / "domains/admission/mc-tx-relay/src"
    for name in ("seen.rs", "lru.rs"):
        write(src / name, (relay / name).read_text())
    errors = (ref / "domains/admission/mc-submit-tx/src/error.rs").read_text()
    scope = "#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]\npub enum RejectionScope {"
    write(src / "scope.rs", extract(errors, scope))

    codec = (ref / "domains/state/mc-db/src/rocksdb/mod.rs").read_text()
    functions = ("fn bincode_opts(", "fn serialize(", "fn deserialize<")
    write(src / "codec.rs", "\n".join(extract(codec, name) for name in functions))
    template = (HERE / "Cargo.toml.in").read_text()
    escaped_path = json.dumps(str(ref), ensure_ascii=False)[1:-1]
    write(project / "Cargo.toml", template.replace("@REF@", escaped_path))


def packages(lock):
    keys = ("name", "version", "source", "checksum")
    return {
        tuple(package.get(k) for k in keys)
        for package in tomllib.loads(lock.read_text())["package"]
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    ref, work = args.checkout.resolve(), args.out_dir.resolve()
    if not (ref / "apps/node/Cargo.lock").is_file():
        parser.error("expected a Perseverance checkout")
    if ref == work or ref in work.parents:
        parser.error("place --out-dir outside the Perseverance checkout")
    git = ["git", "--no-optional-locks", "-C", str(ref)]
    if subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip() != REVISION:
        parser.error(f"expected Perseverance revision {REVISION}")
    if subprocess.check_output(git + ["status", "--porcelain"]):
        parser.error("use a clean Perseverance checkout")
    if args.jobs < 1:
        parser.error("jobs must be positive")
    project = work / "project"
    project.mkdir(parents=True, exist_ok=True)
    # The reference repository requires a separate Cargo target per checkout.
    owner = project / ".checkout"
    if owner.exists() and owner.read_text() != str(ref):
        parser.error("choose another --out-dir for this checkout")
    write(owner, str(ref))
    prepare(ref, project)

    node = ref / "apps/node"
    version = tomllib.loads((node / "rust-toolchain.toml").read_text())["toolchain"]["channel"]
    env = dict(os.environ, RUSTUP_TOOLCHAIN=version, CARGO_TARGET_DIR=str(work / "target"))
    env["RUSTFLAGS"] = "-C target-cpu=native"
    env.pop("CARGO_ENCODED_RUSTFLAGS", None)
    if args.offline:
        env["CARGO_NET_OFFLINE"] = "true"
    manifest = ["--manifest-path", str(project / "Cargo.toml")]

    # Cargo must run from the checkout to pick up its local source routing.
    # The full node lockfile prunes down to just our dependency graph.
    lock = project / "Cargo.lock"
    write(lock, (node / "Cargo.lock").read_text())
    subprocess.run(
        ["cargo", "tree", "--quiet", *manifest, "-e", "normal,build"],
        cwd=ref, env=env, stdout=subprocess.DEVNULL, check=True,
    )
    resolved = packages(lock)
    added = resolved - packages(node / "Cargo.lock")
    if added != {("perseverance-peer", "0.1.0", None, None)}:
        sys.exit(f"unexpected dependencies outside the node lockfile: {added}")
    # Cargo 1.96.1 can reorder [[patch.unused]] across invocations, which
    # trips --locked. Build offline and compare the resolved packages again.
    log = work / "cargo.log"
    print(f"Building Perseverance {REVISION[:8]} with Rust {version}. See {log}", file=sys.stderr)
    with log.open("w") as output:
        result = subprocess.run(
            ["cargo", "build", *manifest, "--offline", "--release", "--jobs", str(args.jobs)],
            cwd=ref, env=env, stderr=output,
        )
    if result.returncode:
        print("\n".join(log.read_text().splitlines()[-50:]), file=sys.stderr)
        sys.exit(result.returncode)
    if resolved != packages(lock):
        sys.exit("the package set changed while building")
    print(work / "target" / "release" / "perseverance-peer")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
