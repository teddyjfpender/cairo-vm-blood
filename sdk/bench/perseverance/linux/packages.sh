#!/bin/sh
# Run only inside the new Ubuntu container, before the unprivileged build.
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 update
apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
    build-essential ca-certificates clang cmake curl file git libclang-dev \
    libssl-dev pkg-config python3 xz-utils zlib1g-dev
