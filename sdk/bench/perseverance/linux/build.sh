#!/bin/sh
# Run inside the container as ubuntu.
set -eu
test "$(id -u)" = 1000
test "$(uname -m)" = aarch64
test "$(stat -f -c %T /tmp)" = overlayfs
export PATH="$HOME/.cargo/bin:$PATH"
export TMPDIR=/tmp
export CARGO_BUILD_JOBS=5
export RAYON_NUM_THREADS=5
export CARGO_NET_RETRY=5
cd "$HOME"
ref="$HOME/perseverance"
src="$HOME/sdk/bench/perseverance"
out="$HOME/build"

# Reserve headroom for the image, system packages and the Blood build.
budget() {
    used=$(du -sx -B1 "$HOME" | cut -f1)
    if [ "$used" -ge 27917287424 ]; then
        echo "Workspace reached its 26 GiB limit" >&2
        exit 1
    fi
}

budget
peer=$(python3 "$src/build.py" "$ref" --out-dir "$out" --jobs 5)
python3 "$src/check.py" "$peer"
budget
disk=$(python3 "$src/disk/build.py" "$ref" --out-dir "$out" --jobs 5)
python3 "$src/disk/check.py" "$disk" "$peer"
budget
printf 'Peer %s\nDisk peer %s\n' "$peer" "$disk"
