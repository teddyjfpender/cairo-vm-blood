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
priv layer Included: CandidateExecutor {
    fn execute(ticket: block_builder.Ticket, row: starknet.StoredTransaction) -> block_builder.Outcome {
        assert ticket.hash == row.hash
        .Included
    }
}

test "reserve a committed row, execute through the application service, publish and retain" {
    provide { std.sim.SimDisk, std.sys.SimFs, Included } {
        let chain = starknet.SEPOLIA
        let net = starknet.RelayNetwork { genesis: [1u8; 48], chain: starknet.felt_bytes(chain) }
        let limits = starknet.PoolLimits { pool_id: 48, max_transactions: 8, max_bytes: 1048576 }
        let q = starknet.DurablePool.open("/app", net, limits, .Strict)?
        defer q.discard()
        let sender = starknet.felt(20)
        let tx = starknet.InvokeV3 {
            sender_address: sender, calldata: [starknet.felt(42)],
            tx: starknet.TxV3.draft(starknet.felt(0), 7)?
        }
        let hash = tx.hash(chain, false)?
        let row = starknet.StoredTransaction {
            contract_address: sender, hash, arrived_at: 2, payload: .Invoke(move tx)
        }
        let _ = q.stage(move row, starknet.felt(0), 2)?
        let _ = q.commit()?
        let codec = proposal.Limits.v1(8, 1048576, 1024)
        let b = block_builder.Builder.new(1, codec, std.u64.MAX)?
        assert build_invokes(mut q, mut b, chain, 1, 8)? == .Exhausted
        assert q.len()? == 1 && b.count() == 1 && b.position(hash) == .Some(0)
        let rx = proposal_stream.Receiver.new(proposal_stream.Limits {})?
        send_tail(mut b, mut rx)?
        let record = block_builder.Builder.into_recording(move b)?
        assert std.bytes.eq(record.bytes(), rx.payload()?)
        assert record.batch(0) is .Some(batch) && std.bytes.eq(batch.bytes, rx.payload()?[19..])
        let txs = proposal.decode(rx.payload()?, codec)?
        assert txs.len() == 1 && txs[0].hash(chain)? == hash
    }
}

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

    overview = ROOT / "sdk/consensus/README.md"
    for block in re.findall(r"^```blood\n(.*?)^```$", overview.read_text(), re.MULTILINE | re.DOTALL):
        examples.append(block.removeprefix("namespace app\n"))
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
