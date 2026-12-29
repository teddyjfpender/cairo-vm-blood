#!/bin/sh
# Run from anywhere. The consumer's only package dependency is starknet.
set -eu

tool=$(CDPATH='' cd "$(dirname "$0")" && pwd)
sdk=$(CDPATH='' cd "$tool/../.." && pwd)
blood=$(command -v "${BLOOD:-blood}")
case "$blood" in
    /*) ;;
    *) blood=$PWD/$blood ;;
esac
tmp=$(mktemp -d "${TMPDIR:-/tmp}/starknet-bindgen.XXXXXXXX")
trap 'rm -R "$tmp"' EXIT

(
    cd "$sdk"
    "$blood" test bindgen
    "$blood" build bindgen.main -o "$tmp/starknet-bindgen"
)
mkdir "$tmp/starknet" "$tmp/consumer"
for src in "$sdk"/*.blood; do
    case "$src" in
        */workspace.blood|*_tests.blood) continue ;;
    esac
    cp "$src" "$tmp/starknet/"
done
cat > "$tmp/workspace.blood" <<'BLOOD'
Workspace {
    members: ["starknet", "consumer"]
    toolchain: "0.0.25"
}
BLOOD
cat > "$tmp/consumer/package.blood" <<'BLOOD'
Package {
    name: "consumer"
    caps: [.Clock, .Fs, .Net, .Random]
    deps: [Dep { name: "starknet", caps: [.Clock, .Fs, .Net, .Random] }]
}
BLOOD

generator=$tmp/starknet-bindgen
"$generator" "$tool/fixtures/vault.json" consumer Vault > "$tmp/consumer/vault.blood"
"$generator" "$tool/fixtures/pulse.json" consumer Pulse > "$tmp/consumer/pulse.blood"
cp "$tool/fixtures/consumer.blood.in" "$tmp/consumer/bindings_tests.blood"
"$generator" - consumer Vault < "$tool/fixtures/vault.json" > "$tmp/stdin"
cmp "$tmp/stdin" "$tmp/consumer/vault.blood"
"$generator" --events-only - consumer Pulse < "$tool/fixtures/pulse.json" > "$tmp/only"
cmp "$tmp/only" "$tmp/consumer/pulse.blood"
if "$generator" - consumer Vault > "$tmp/invalid" 2> "$tmp/error" <<'BAD'
[{"type":"function","name":"oops","inputs":[],"outputs":[{"type":"undefined"}],"state_mutability":"view"}]
BAD
then
    echo 'Unexpected success on unsupported type' >&2
    exit 1
fi
test ! -s "$tmp/invalid"
grep -q 'unsupported Cairo type' "$tmp/error"

# Exercise both directions for each scalar codec and the argument limit.
# No generated test fixtures are required in the runtime SDK.
{
    printf '[{"type":"struct","name":"Scalars","members":['
    index=0
    for kind in core::integer::i8 core::integer::i16 core::integer::i32 \
        core::integer::i64 core::integer::i128 core::integer::u8 \
        core::integer::u16 core::integer::u32 core::integer::u64 \
        core::integer::u128 core::integer::u256 core::bool core::bytes_31::bytes31 \
        core::starknet::eth_address::EthAddress core::starknet::storage_access::StorageAddress \
        core::starknet::class_hash::ClassHash core::byte_array::ByteArray core::felt252 \
        'core::array::Array::<core::felt252>' 'core::option::Option::<()>' '()' \
        '[[core::integer::u8; 4]; 2]' '[core::byte_array::ByteArray; 2]' \
        'core::array::Array::<core::array::Array::<core::byte_array::ByteArray>>' \
        'core::option::Option::<core::array::Array::<core::option::Option::<core::felt252>>>'; do
        if [ "$index" -ne 0 ]; then printf ','; fi
        printf '{"name":"v%s","type":"%s"}' "$index" "$kind"
        index=$((index + 1))
    done
    printf ']},{"type":"function","name":"echo","state_mutability":"view",'
    printf '"inputs":[{"name":"values","type":"Scalars"}],"outputs":[{"type":"Scalars"}]},'
    printf '{"type":"function","name":"wide","state_mutability":"external","outputs":[],"inputs":['
    index=0
    while [ "$index" -lt 64 ]; do
        if [ "$index" -ne 0 ]; then printf ','; fi
        printf '{"name":"v%s","type":"core::integer::u8"}' "$index"
        index=$((index + 1))
    done
    printf ']}]'
} | "$generator" - consumer.limits Sample > "$tmp/consumer/scalars.blood"

# Optionally compile upstream Cairo class artifacts already available offline.
if [ "$#" -eq 1 ]; then
    fixtures=$1/starknet-rust-core/test-data/contracts
    for release in 1 2 2.6; do
        suffix=$(printf %s "$release" | tr -d .)
        "$generator" "$fixtures/cairo$release/artifacts/erc20_sierra.txt" consumer "Token$suffix" \
            > "$tmp/consumer/token$suffix.blood"
        if [ "$release" != 2.6 ]; then
            "$generator" "$fixtures/cairo$release/artifacts/abi_types_sierra.txt" consumer "Types$suffix" \
                > "$tmp/consumer/types$suffix.blood"
        fi
    done
    "$generator" --events-only "$fixtures/eth-account/artifacts/eth_account_sierra.txt" consumer EthAccount \
        > "$tmp/consumer/eth_account.blood"
    cp "$tool/fixtures/upstream_events.blood.in" "$tmp/consumer/upstream_events_tests.blood"
fi

cd "$tmp"
"$blood" check
"$blood" lint
"$blood" test consumer --release
