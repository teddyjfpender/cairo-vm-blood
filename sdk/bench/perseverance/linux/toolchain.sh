#!/bin/sh
# User installation only, inside a fresh arm64 container.
set -eu
test "$(id -u)" = 1000
test "$(uname -m)" = aarch64
base=https://static.rust-lang.org/rustup/dist/aarch64-unknown-linux-gnu
mkdir -p "$HOME/rust-bootstrap"
cd "$HOME/rust-bootstrap"
for artifact in rustup-init rustup-init.sha256; do
    curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 "$base/$artifact" -o "$artifact"
done
sha256sum -c rustup-init.sha256
chmod u+x rustup-init
./rustup-init -y --profile minimal --no-modify-path --default-toolchain 1.96.1
"$HOME/.cargo/bin/rustc" -Vv
