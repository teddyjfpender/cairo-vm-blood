#!/usr/bin/env python3
"""Install the consensus packages from Git and run the documented Blood examples."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = "https://github.com/teddyjfpender/cairo-vm-blood.git"
PACKAGES = {
    "starknet": "sdk",
    "proposal": "sdk/consensus/proposal",
    "proposal_stream": "sdk/consensus/stream",
    "block_builder": "sdk/consensus/builder",
    "proposal_prepare": "sdk/consensus/prepare",
}

ROUND_TRIP = """
test "build and stream a Starknet proposal with shared SDK types" {
    let limits = proposal.Limits.v1(65536, 5767168, 2097152)
    let transactions: Vec<proposal.Transaction> = [
        .Invoke(proposal.InvokeV3 {
            sender_address: starknet.felt(123)
            calldata: [starknet.felt(1), starknet.felt(2)]
        })
    ]
    let slots = Vec.filled<proposal_prepare.HashResult>(transactions.len(), .Invalid(.Rejected))
    provide { std.tasks.PoolTasks } { prepare_ids(transactions, starknet.MAINNET, 2, mut slots)? }
    assert slots[0] == .Ready(transactions[0].hash(starknet.MAINNET)?)
    let (frame, id) = build(limits, transactions)?
    let stream = proposal_stream.Limits {
        max_txs: limits.max_txs
        max_payload_bytes: limits.max_payload_bytes
    }
    let received = transfer(frame, stream)?
    assert std.bytes.eq(frame, received)
    assert proposal.validate(received, limits)? == 1
    assert proposal.payload_id_of(received, limits)? == id
}
"""


def install(app: Path, url: str, revision: str):
    deps = []
    examples = []
    for name, path in PACKAGES.items():
        extra = ", .Scheduler" if name == "proposal_prepare" else ""
        deps.append(f"""        Dep {{
            name: "{name}"
            source: .Git {{ url: "{url}", rev: "{revision}", path: "{path}" }}
            caps: [.Clock, .Fs, .Net, .Random{extra}]
        }}""")
        if name == "starknet":
            continue
        guide = ROOT / path / "README.md"
        blocks = re.findall(r"^```blood\n(.*?)^```$", guide.read_text(), re.MULTILINE | re.DOTALL)
        if not blocks:
            raise ValueError(f"no Blood examples in {guide}")
        for block in blocks:
            examples.append(re.sub(r"\Anamespace \w+\n", "", block))

    (app / "workspace.blood").write_text('Workspace { members: ["."], toolchain: "0.0.25" }\n')
    (app / "package.blood").write_text(
        'Package {\n    name: "app"\n    caps: [.Clock, .Fs, .Net, .Random, .Scheduler]\n'
        '    deps: [\n' + ",\n".join(deps) + '\n    ]\n}\n')
    (app / "examples.blood").write_text("namespace app\n\n" + "\n".join(examples) + ROUND_TRIP)
    print(f"Testing {len(examples)} consensus examples against {revision}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public", action="store_true", help="fetch the published repository")
    parser.add_argument("--rev", help="full SDK commit to test with the current guides, defaults to HEAD")
    args = parser.parse_args()
    revision = args.rev or subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
    if not re.fullmatch("[a-f0-9]{40}", revision):
        parser.error("--rev must be a full commit ID")

    env = os.environ.copy()
    if args.public:
        env.pop("BLOOD_PKG_ALLOW_LOCAL", None)
    else:
        # The consensus packages resolve starknet transitively via the
        # fetched root workspace. Permit local sources only for this checkout.
        env["BLOOD_PKG_ALLOW_LOCAL"] = "1"
    blood = env.get("BLOOD", "blood")
    with tempfile.TemporaryDirectory(prefix="consensus-consumer-") as scratch:
        app = Path(scratch)
        install(app, PUBLIC if args.public else ROOT.as_uri(), revision)
        for command in (["pkg", "lock"], ["check", "--frozen"],
                        ["test", "--release", "--guard", "--frozen"]):
            subprocess.run([blood, *command], cwd=app, check=True, env=env)
        lock = (app / "package.lock").read_text()
        names = re.findall(r'^\s+name: "([^"]+)"', lock, re.MULTILINE)
        commits = re.findall(r'^\s+commit: "([^"]+)"', lock, re.MULTILINE)
        if sorted(names) != sorted(PACKAGES) or commits != [revision] * len(PACKAGES):
            raise ValueError("expected exactly one locked copy of each package at the requested commit")


if __name__ == "__main__":
    main()
