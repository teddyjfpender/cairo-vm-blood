#!/usr/bin/env python3
"""Install the committed SDK via Git, then run an independent frozen consumer."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public", action="store_true", help="fetch the published repository")
    parser.add_argument("--rev", help="full SDK commit to use, defaults to HEAD")
    args = parser.parse_args()
    url = ("https://github.com/teddyjfpender/cairo-vm-blood.git" if args.public
           else ROOT.as_uri())
    revision = args.rev or subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
    if not re.fullmatch("[a-f0-9]{40}", revision):
        parser.error("--rev must be a full commit ID")

    blood = os.environ.get("BLOOD", "blood")
    with tempfile.TemporaryDirectory(prefix="starknet-consumer-") as scratch:
        app = Path(scratch)
        for source in (ROOT / "sdk/examples").glob("*.blood"):
            if source.name != "package.blood":
                (app / source.name).write_bytes(source.read_bytes())
        (app / "workspace.blood").write_text(
            'Workspace { members: ["."], toolchain: "0.0.25" }\n')
        (app / "package.blood").write_text(f"""Package {{
    name: "quickstart"
    entry: "quickstart.main"
    caps: [.Stdio, .Env, .Clock, .Fs, .Net, .Random]
    deps: [
        Dep {{
            name: "starknet"
            source: .Git {{ url: "{url}", rev: "{revision}", path: "sdk" }}
            caps: [.Clock, .Fs, .Net, .Random]
        }}
    ]
}}
""")
        for command in (["pkg", "lock"], ["check", "--frozen"],
                        ["run", "--release", "--frozen", "quickstart.main"]):
            subprocess.run([blood, *command], cwd=app, check=True)
        if revision not in (app / "package.lock").read_text():
            raise ValueError("the consumer did not pin the requested commit")


if __name__ == "__main__":
    main()
