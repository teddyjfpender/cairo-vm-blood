#!/usr/bin/env python3
"""Copy the pinned Git tree and allowlisted peer sources into an empty Linux workspace."""

import argparse
import io
from pathlib import Path
import runpy
import subprocess
import tarfile

PEER = Path(__file__).resolve().parent.parent
PIN = runpy.run_path(str(PEER / "build.py"))["REVISION"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("container")
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--resume", action="store_true", help="reuse an already transferred Git tree")
    args = parser.parse_args()
    label = subprocess.check_output(
        ["docker", "inspect", "--format", '{{ index .Config.Labels "task" }}', args.container],
        text=True,
    ).strip()
    if label != "starknet-blood-sdk-peers":
        parser.error("use the new container from start.sh")
    docker = ["docker", "exec", "-i", args.container]
    subprocess.run(
        [*docker, "sh", "-ec", 'test -z "$(ls -A sdk/bench/perseverance)"'],
        check=True,
    )
    git = ["git", "--no-optional-locks", "-C", str(args.checkout)]
    if subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() != PIN:
        parser.error(f"expected {PIN}")

    if args.resume:
        remote = subprocess.check_output([*docker, "git", "-C", "perseverance", "rev-parse", "HEAD"], text=True)
        if remote.strip() != PIN:
            parser.error("the existing container checkout must match the pin")
    else:
        subprocess.run([*docker, "sh", "-ec", 'test -z "$(ls -A perseverance)"'], check=True)
        # Pack one commit and its complete tree. Never copy .git/config, credentials,
        # hooks, host caches, remotes, ignored files or other branches.
        tree = subprocess.check_output([*git, "rev-parse", PIN + "^{tree}"])
        objects = subprocess.check_output([*git, "ls-tree", "-rt", "--format=%(objectname)", PIN])
        ids = PIN.encode() + b"\n" + tree + objects
        pack = subprocess.check_output([*git, "pack-objects", "--stdout", "--threads=2"], input=ids)
        subprocess.run([*docker, "git", "init", "-q", "perseverance"], check=True)
        subprocess.run(
            [*docker, "git", "-C", "perseverance", "index-pack", "--stdin"],
            input=pack, check=True,
        )
        subprocess.run(
            [*docker, "sh", "-ec", 'cd perseverance && echo "$1" > .git/shallow && git checkout -q --detach "$1"', "sh", PIN],
            check=True,
        )

    files = [
        "build.py", "check.py", "check_rows.py", "check_wire.py", "Cargo.toml.in",
        "cache.rs", "main.rs", "pool.rs", "rows.rs", "store.rs", "trace.rs", "wire.rs",
        "disk/build.py", "disk/check.py", "disk/Cargo.toml.in", "disk/main.rs",
        "linux/build.sh", "linux/check_sync.py",
    ]
    bundle = io.BytesIO()
    with tarfile.open(fileobj=bundle, mode="w") as archive:
        for name in files:
            file = PEER / name
            if not file.is_file() or file.is_symlink():
                parser.error(f"expected regular file {name}")
            archive.add(file, arcname=name, recursive=False)
    subprocess.run(
        [*docker, "tar", "-C", "sdk/bench/perseverance", "-xf", "-"],
        input=bundle.getvalue(), check=True,
    )


if __name__ == "__main__":
    main()
