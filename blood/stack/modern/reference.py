"""Validate and normalize the expected state diff from a reference block."""


def check(ok, message):
    if not ok:
        raise ValueError(message)


def normalized(diff):
    data = {}
    for group in diff["storage_diffs"]:
        for row in group["storage_entries"]:
            data["S", group["address"], row["key"]] = row["value"]
    for row in diff["nonces"]:
        data["N", row["contract_address"], "0x0"] = row["nonce"]
    for row in diff["deployed_contracts"]:
        data["H", row["address"], "0x0"] = row["class_hash"]
    count = (sum(len(group["storage_entries"]) for group in diff["storage_diffs"]) +
             len(diff["nonces"]) + len(diff["deployed_contracts"]))
    check(len(data) == count, "duplicate expected change")
    check(not any(rows for k, rows in diff.items()
                  if k not in ("storage_diffs", "nonces", "deployed_contracts")), "class updates")
    return data
