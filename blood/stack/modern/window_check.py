"""Check receipts and failure reports without executing a peer VM."""
from contextlib import contextmanager
import json
import subprocess

from prepare import PRIME, same, unique
import reference as window

COUNTERS = ("steps", "ec_op", "holes", "syscalls")
FAILED = hex(int.from_bytes(b"ENTRYPOINT_FAILED", "big"))


def felt(word):
    n = int(word, 16)
    if hex(n) != word or not 0 <= n < PRIME:
        raise ValueError("noncanonical result felt")
    return n


def panic_word(word):
    # The pinned transactions use Cairo short strings and scalar values.
    n = felt(word)
    data = n.to_bytes((n.bit_length() + 7) // 8, "big").rstrip(b"\0")
    if all(32 <= c < 127 or c in b"\t\n\f\r" for c in data):
        return f"{word} ('{data.decode('ascii')}')"
    return word


BYTE_ARRAY = "0x46a6158a16a947e5916b2a2ca68501a45e93d7110e81aa2d6438b1c57c879a3"


def panic_items(words):
    """Render complete Cairo ByteArrays and preserve malformed words as scalars."""
    i = 0
    while i < len(words):
        if words[i] == BYTE_ARRAY and i + 4 <= len(words):
            count = felt(words[i + 1])
            end = i + 4 + count
            if end <= len(words):
                pending = felt(words[end - 1])
                if pending <= 31:
                    try:
                        raw = b"".join(felt(w).to_bytes(31, "big") for w in words[i + 2:end - 2])
                        raw += felt(words[end - 2]).to_bytes(pending, "big")
                    except OverflowError:
                        pass
                    else:
                        text = "".join(chr(c) if 32 <= c < 127 or c in b"\t\n\f\r"
                                       else r"\0" if c == 0 else f"\\x{c:02x}" for c in raw)
                        yield '"' + text + '"'
                        i = end
                        continue
        yield panic_word(words[i])
        i += 1


def location(frame):
    a, h, s, _ = frame
    return (f" (contract address: {felt(a):#066x}, class hash: {felt(h):#066x}, "
            f"selector: {felt(s):#066x}):\n")


def panic(frames):
    """Render the observed failure chain, following examples/revert_text.c."""
    if not frames:
        raise ValueError("missing failure stack")
    # A parent can handle or replace an inner panic. Validate even
    # those inner frames omitted from the user-visible reason.
    for address, class_hash, selector, data in frames:
        for word in (address, class_hash, selector, *data):
            felt(word)
    root = frames[0]
    text = ("Transaction execution has failed:\n0: Error in the called contract" +
            location(root) + "Execution failed. Failure reason:\n")
    for i, frame in enumerate(frames):
        words = frame[3]
        if not words or words[-1] != FAILED:
            text += "".join("Error in contract" + location(f) for f in frames[:i + 1])
            break
        if i + 1 == len(frames) or words[:-1] != frames[i + 1][3]:
            # No matching child. Retain the outer panic data in full.
            words = root[3]
            break
    items = list(panic_items(words))
    reason = items[0] if len(items) == 1 else "(" + ", ".join(items) + ")"
    return text + reason + ".\n"


def collect(call, calls, events, messages):
    same(call["is_reverted"], False, "returned call")
    for message in call["messages"]:
        messages.append((message["order"], [call["contract_address"], message["to_address"], message["payload"]]))
    calls.append([call["contract_address"], call["entry_point_selector"], call["result"]])
    for event in call["events"]:
        events.append((event["order"], [call["contract_address"], event["keys"], event["data"]]))
    for child in call["calls"]:
        collect(child, calls, events, messages)


def expected(record, index, delayed=None):
    block = record["block"]
    height = block["block_number"]
    item = block["transactions"][index]
    tx, receipt = item["transaction"], item["receipt"]
    trace = record["traces"][index]
    root = trace["trace_root"]
    tx_hash = receipt["transaction_hash"]
    same(tx_hash, record["hashes"]["transactions"][index], "block transaction hash")
    same(tx_hash, trace["transaction_hash"], "trace transaction hash")
    same((root["type"], receipt["type"]), ("INVOKE", "INVOKE"), "transaction type")
    same(receipt["finality_status"], block["status"], "finality")
    resources = receipt["execution_resources"]
    same(resources, root["execution_resources"], "trace resources")
    l1 = resources["l1_gas"]
    l2, data = resources["l2_gas"], resources["l1_data_gas"]
    fee = (l1 * int(block["l1_gas_price"]["price_in_fri"], 16)
           + l2 * (int(block["l2_gas_price"]["price_in_fri"], 16) + int(tx["tip"], 16))
           + data * int(block["l1_data_gas_price"]["price_in_fri"], 16))
    same(receipt["actual_fee"], {"unit": "FRI", "amount": hex(fee)}, "fee")
    reverted = "revert_reason" in receipt
    same(receipt["execution_status"], "REVERTED" if reverted else "SUCCEEDED", "status")
    calls, events, messages = [], [], []
    for phase in ("validate", "execute", "fee_transfer"):
        invocation = root[phase + "_invocation"]
        if reverted and phase == "execute":
            same(invocation["revert_reason"], receipt["revert_reason"], "failure text")
            continue
        ordered = []
        sent = []
        collect(invocation, calls, ordered, sent)
        for i, (order, message) in enumerate(sorted(sent)):
            same(order, i, phase + " message index")
            messages.append(message)
        for i, (order, event) in enumerate(sorted(ordered)):
            same(order, i, phase + " event index")
            events.append(event)
    same(messages, [[m["from_address"], m["to_address"], m["payload"]] for m in receipt["messages_sent"]],
         "ordered messages")
    same(events, [[e["from_address"], e["keys"], e["data"]] for e in receipt["events"]],
         "ordered events")
    if reverted:
        calls = []  # The worker reports the failure stack instead of results on rollback.
    nonce = int(tx["nonce"], 16) + 1
    changes = window.normalized(root["state_diff"])
    same(changes.pop(("N", tx["sender_address"], "0x0")), hex(nonce), "nonce")
    writes, deployed = [], []
    for (kind, addr, key), value in changes.items():
        if kind == "H":
            deployed.append([addr, value])
        else:
            same(kind, "S", "storage change")
            writes.append([addr, key, value])
    if delayed is not None:
        writes.append(["0x1", hex(height - 10), delayed])
    return dict(**(dict(messages=messages, l1=l1) if messages or l1 else {}),
                height=height, hash=tx_hash, nonce=nonce, fee=fee, l2=l2, data=data,
                reverted=reverted, events=events, calls=calls, writes=sorted(writes),
                deployed=sorted(deployed), reason=receipt.get("revert_reason"))


def verify(row, want, *, last=False):
    names = (set(want) - {"reason"}) | {"failure", *COUNTERS}
    if last or "aliases" in row:
        names.add("aliases")
    same(set(row), names, "transaction fields")
    if not last:
        same(row.get("aliases", []), [], "aliases before block finalization")
    for key in COUNTERS:
        if type(row[key]) is not int or row[key] < 0:
            raise ValueError("invalid counter " + key)
    if row["reverted"]:
        reason = panic(row["failure"])
    else:
        same(row["failure"], [], "unexpected failure stack")
        reason = None
    actual = dict(row, writes=sorted(row["writes"]), deployed=sorted(row["deployed"]), reason=reason)
    errors = []
    for key, value in want.items():
        if json.dumps(actual[key]) != json.dumps(value):
            errors.append(f"{key}={str(actual[key])[:150]} expected {str(value)[:150]}")
    if errors:
        raise ValueError(" / ".join(errors))


@contextmanager
def worker(binary, image, rounds, mode, workers=1):
    command = [binary, "window-sync", image, str(rounds), mode]
    if workers > 1:
        command.append(str(workers))
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        def run(index, size):
            proc.stdin.write(bytes([index]))
            proc.stdin.flush()
            rows = []
            for i in range(size):
                line = proc.stdout.readline()
                if not line:
                    raise ValueError(f"worker ended at batch {index}, transaction {i}")
                row = json.loads(line, object_pairs_hook=unique)
                if "fault" in row:
                    same(row["tx"], i, "failing index")
                    return rows, [], row
                rows.append(row)
            samples = [int(proc.stdout.readline()) for _ in range(rounds)]
            if min(samples) <= 0:
                raise ValueError("invalid timing")
            return rows, samples, None
        try:
            yield run
            proc.stdin.close()
            same(proc.stdout.read(), b"", "unexpected worker output")
            same(proc.wait(), 0, "worker exit")
        finally:
            if proc.poll() is None:
                proc.kill()
