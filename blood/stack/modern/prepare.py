"""Pinned data and input checks for SN_MAIN 0.14.4."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "blood"))
from stack.prepare import PRIME, class_words

DIGESTS = {
    "modern": "b3fad33878181f949c7ead5799ddb420bee7831aecffd5b6620a0f2943665ac0",
    "execution": "4b20af9c74d04c52fe3cc40aaab3e0af9d5d36cab135aa7478713f4ae9e5a41d",
}
HEIGHTS = range(20_061_000, 20_061_100)
STRK = "0x4718f5a0fc34cc1af16a1cdee98ffb20c31f5cd61d6ab07201858f4287c938d"
GAS = ("l1_gas", "l2_gas", "l1_data_gas")


def same(got, wanted, label):
    if got != wanted:
        raise ValueError(f"{label}: {got!r} != {wanted!r}")


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def load(directory, name):
    data = (directory / f"{name}.json.gz").read_bytes()
    same(hashlib.sha256(data).hexdigest(), DIGESTS[name], name + " digest")
    return json.loads(gzip.decompress(data), object_pairs_hook=unique)
