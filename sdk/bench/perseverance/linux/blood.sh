#!/bin/sh
# Run from the host checkout. Export only committed SDK files, never the
# host working tree, Git settings, Cargo cache or local toolchain.
set -eu
box=${1:?provide the container ID printed by start.sh}
test "$(docker inspect --format '{{ index .Config.Labels "task" }}' "$box")" = starknet-blood-sdk-peers
rev=$(git rev-parse HEAD)
docker exec "$box" sh -ec '
    test "$(id -u)" = 1000
    test "$(uname -m)" = aarch64
    cd blood
    if test ! -x toolchain/blood; then
        curl --proto "=https" --proto-redir "=https" -fsSL --retry 3 \
            -o blood.tar.gz https://github.com/anomalyco/blood/releases/download/v0.0.25/blood-0.0.25-linux-arm64.tar.gz
        echo "68a0dd09f4386ee8a39c4120857e015fc94afa1830ca98341bb7a0fb294b2249  blood.tar.gz" | sha256sum -c -
        mkdir toolchain
        tar -xzf blood.tar.gz -C toolchain
    fi
    mkdir "$1"
' sh "$rev"
git archive "$rev" sdk | docker exec -i "$box" tar -xf - -C "blood/$rev"
docker exec "$box" sh -ec '
    export PATH="$HOME/blood/toolchain:$PATH"
    cd "blood/$1/sdk"
    blood check
    blood test --release --guard --timeout 120
    blood build sdkbench.main --release --opt 3 -o ../sdkbench
    peer="$HOME/build/target/release/perseverance-peer"
    disk="$HOME/build/target/release/perseverance-disk-peer"
    python3 bench/perseverance/disk/check.py "$disk" "$peer" --blood ../sdkbench
' sh "$rev"
printf 'Build directory: /home/ubuntu/blood/%s\n' "$rev"
