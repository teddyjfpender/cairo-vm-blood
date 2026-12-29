#!/usr/bin/env python3
"""Build a standalone transaction port checker from the pinned node checkout."""

import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tomllib

HERE = Path(__file__).resolve().parent
TOOLS = runpy.run_path(str(HERE.parent / "build.py"))
REVISION = TOOLS["REVISION"]
extract = TOOLS["extract"]
write = TOOLS["write"]
packages = TOOLS["packages"]
NAME = "perseverance-port-check"


def prepare(ref, project):
    src = project / "src"
    src.mkdir(parents=True, exist_ok=True)
    manifest = (HERE / "Cargo.toml.in").read_text()
    escaped = json.dumps(str(ref), ensure_ascii=False)[1:-1]
    write(project / "Cargo.toml", manifest.replace("@REF@", escaped))
    write(src / "main.rs", (HERE / "main.rs").read_text())

    admission = ref / "domains/admission"
    identity = (admission / "mc-submit-tx/src/identity.rs").read_text()
    wire = extract(identity, "pub mod wire {")
    item = extract(identity, "#[derive(Clone, Debug, PartialEq, Eq)]\npub enum WireItem {")
    write(src / "aliases.rs", wire + "\n" + item)
    write(src / "item.rs", (admission / "mc-tx-relay/src/item.rs").read_text())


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
    project = work / "port-project"
    for name in ("project", "disk-project", "port-project"):
        marker = work / name / ".checkout"
        if marker.exists() and marker.read_text() != str(ref):
            parser.error("use a dedicated Cargo target for this checkout")
    prepare(ref, project)
    write(project / ".checkout", str(ref))

    node = ref / "apps/node"
    version = tomllib.loads((node / "rust-toolchain.toml").read_text())["toolchain"]["channel"]
    env = dict(os.environ, RUSTUP_TOOLCHAIN=version, CARGO_TARGET_DIR=str(work / "target"))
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

    log = work / "port-cargo.log"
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
