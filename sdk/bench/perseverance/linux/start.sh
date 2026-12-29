#!/bin/sh
# Creates a new task-specific container from the local arm64 Ubuntu image.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
name="starknet-sdk-peers-$(python3 -c 'import secrets; print(secrets.token_hex(5))')"
docker create --name "$name" --pull never --platform linux/arm64 \
    --label task=starknet-blood-sdk-peers --memory=12g --memory-swap=12g \
    --cpus=5 --pids-limit=1024 --security-opt=no-new-privileges --storage-opt size=32G \
    --user ubuntu --workdir /home/ubuntu --env HOME=/home/ubuntu --env TMPDIR=/tmp \
    ubuntu:24.04 sleep infinity >&2
docker start "$name" >&2
docker exec "$name" sh -ec '
    test "$(id -u)" = 1000
    test "$(uname -m)" = aarch64
    test "$(stat -f -c %T /tmp)" = overlayfs
    mkdir -p blood perseverance sdk/bench/perseverance build
'
docker exec -i --user 0 --env HOME=/root "$name" sh -s < "$here/packages.sh" >&2
docker exec -i "$name" sh -s < "$here/toolchain.sh" >&2
printf '%s\n' "$name"
