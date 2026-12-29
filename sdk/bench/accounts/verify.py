#!/usr/bin/env python3
"""Compare the pure Blood account package to a pinned starknet-rust checkout."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1]
BUILD = SDK.parent / "build" / "sdk-accounts"
REVISION = "941f286b34fc453c0de9d52fcb187281c9a2fa8f"


def run(command, cwd, *, capture=False):
    result = subprocess.run(command, cwd=cwd, text=True, check=True,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout


def compile_pair(reference, offline):
    revision = run(["git", "rev-parse", "HEAD"], reference, capture=True).strip()
    if revision != REVISION:
        raise SystemExit(f"expected starknet-rust at {REVISION}, found {revision}")
    run(["git", "diff", "--quiet", "HEAD"], reference)
    BUILD.mkdir(parents=True, exist_ok=True)
    blood = BUILD / "account-blood"
    run([os.environ.get("BLOOD", "blood"), "build", "acctinterop.main", "-o", blood], SDK)
    # Keep Rust's entire workspace, lockfile and target directory out of sdk/.
    rust = BUILD / "rust"
    rust.mkdir(exist_ok=True)
    deps = "\n".join(
        f"{name} = {{ path = {json.dumps(str(reference / name))}, default-features = false }}"
        for name in ("starknet-rust-core", "starknet-rust-crypto")
    )
    (rust / "Cargo.toml").write_text(f"""[workspace]
[package]
name = "account-reference"
version = "0.1.0"
edition = "2024"

[[bin]]
name = "account-reference"
path = "reference.rs"

[dependencies]
serde_json = "1"
{deps}
""")
    shutil.copyfile(HERE / "reference.rs", rust / "reference.rs")
    shutil.copyfile(reference / "Cargo.lock", rust / "Cargo.lock")
    run(["cargo", "build", "--quiet", "--target-dir", rust / "target"]
        + (["--offline"] if offline else []), rust)
    return blood, rust / "target" / "debug" / "account-reference"


def inputs(reference, work):
    crypto = reference / "starknet-rust-crypto" / "test-data"
    keys = json.loads((crypto / "keys_precomputed.json").read_text())
    signatures = [(key, hex(i)) for i, key in enumerate(keys)]
    for suffix in ("padded", "not_padded"):
        fixtures = json.loads((crypto / f"rfc6979_{suffix}.json").read_text())
        signatures.extend(("0x" + row["priv_key"], "0x" + row["msg_hash"]) for row in fixtures)
    (work / "signatures.txt").write_text("".join(f"{x} {m}\n" for x, m in signatures))

    contracts = reference / "starknet-rust-core" / "test-data" / "contracts"
    expected = []
    names = []
    for item in sorted(contracts.glob("cairo*/artifacts/*_compiled.txt")):
        stem = item.name.removesuffix("_compiled.txt")
        name = "trivial" if stem == "trivial" else f"artifact{len(names)}"
        names.append(name)
        shutil.copyfile(item, work / f"{name}.casm.json")
        shutil.copyfile(item.with_name(f"{stem}_sierra.txt"), work / f"{name}.sierra.json")
        hashes = json.loads(item.with_name(f"{stem}.hashes.json").read_text())
        expected.append([int(hashes[k], 16) for k in (
            "sierra_class_hash", "compiled_class_hash_poseidon", "compiled_class_hash_blake2s"
        )])
    (work / "classes.txt").write_text("\n".join(names) + "\n")
    if (len(keys), len(signatures), len(names)) != (30, 50, 6):
        raise SystemExit("incomplete signature or compiler fixtures")
    return keys, len(signatures), expected


def compare(reference, blood, rust, work):
    keys, n, hashes = inputs(reference, work)
    expected = run([rust, "prepare"], work, capture=True).splitlines()
    output = run([blood], work, capture=True).splitlines()
    actual = [line for line in output if not line.startswith("tx ")]
    if len(actual) != len(expected) or len(actual) != n + len(hashes):
        raise SystemExit("incomplete account comparison")
    for i, (want, got) in enumerate(zip(expected, actual)):
        if want != got:
            raise SystemExit(f"row {i + 1} differs\nRust  {want}\nBlood {got}")
    for key, row in zip(keys.values(), actual):
        if int(key, 16) != int(row.split()[0], 16):
            raise SystemExit("precomputed Stark public key mismatch")
    for golden, row in zip(hashes, actual[n:]):
        if golden != [int(v, 16) for v in row.split()]:
            raise SystemExit("compiler golden file mismatch")
    transactions = [line[3:] for line in output if line.startswith("tx ")]
    (work / "transactions.txt").write_text("\n".join(transactions) + "\n")
    run([rust, "verify"], work)
    print(f"Matched {n} signature/hash/address cases, {len(hashes)} Sierra/CASM pairs, "
          f"{len(transactions)} signed v3 envelopes and one storage multiproof at {REVISION[:8]}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path,
                        default=SDK.parent / "build" / "sdk-references" / "starknet-rust")
    parser.add_argument("--offline", action="store_true", help="require a populated Cargo cache")
    args = parser.parse_args()
    reference = args.reference.resolve()
    blood, rust = compile_pair(reference, args.offline)
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        compare(reference, blood, rust, Path(tmp))


if __name__ == "__main__":
    main()
