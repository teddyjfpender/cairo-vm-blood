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


def install_guides(path: Path, url: str, revision: str):
    """Compile the documented Git manifest and every complete Blood example."""
    path.mkdir()
    snippets = []
    for name in ("README", "guides/accounts", "guides/providers", "guides/admission"):
        guide = (ROOT / "sdk" / f"{name}.md").read_text()
        blocks = re.findall(r"^```blood\n(.*?)^```$", guide, re.MULTILINE | re.DOTALL)
        if not blocks:
            raise ValueError(f"no examples found in {name}.md")
        snippets.extend(blocks)
    manifest = snippets.pop(0)
    if not manifest.startswith("Package {") or 'name: "app"' not in manifest:
        raise ValueError("missing installation example")
    manifest = re.sub(r'url: "[^"]+"', f'url: "{url}"', manifest, count=1)
    manifest = re.sub(r'rev: "[0-9a-f]{40}"', f'rev: "{revision}"', manifest, count=1)
    (path / "package.blood").write_text(manifest)
    examples = [s.removeprefix("namespace app\n") for s in snippets]
    (path / "guides.blood").write_text("namespace app\n\n" + "\n".join(examples))
    print(f"Checking installation and {len(examples)} Blood examples", flush=True)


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
        install_guides(app / "guides", url, revision)
        (app / "workspace.blood").write_text(
            'Workspace { members: [".", "guides"], toolchain: "0.0.25" }\n')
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
                        ["test", "--release", "--guard", "--frozen"],
                        ["run", "--release", "--frozen", "quickstart.main"]):
            subprocess.run([blood, *command], cwd=app, check=True)
        if revision not in (app / "package.lock").read_text():
            raise ValueError("the consumer did not pin the requested commit")


if __name__ == "__main__":
    main()
