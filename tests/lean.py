"""Translate bounded CPU cases for the Lean dispatcher."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from lean_home import home

BASE = Path(__file__).resolve().parents[1]

LEAN_ERRORS = {
    "invalidInstruction": "invalid_instruction",
    "unsupportedExtension": "unsupported_extension",
    "missingCell": "missing_cell",
    "conflictingWrite": "conflicting_write",
    "invalidAddress": "invalid_address",
    "invalidOperand": "invalid_operand",
    "arithmeticError": "arithmetic",
    "assertionFailed": "assertion_failed",
}
RUST_ERRORS = {
    "InvalidOp1Reg": "invalid_instruction",
    "InvalidOpcodeExtension": "invalid_instruction",
    "InvalidInstructionEncoding": "invalid_instruction",
    "DiffAssertValues": "assertion_failed",
    "Memory.InconsistentMemory": "conflicting_write",
    "Math.QM31UnreducedError": "invalid_operand",
}


def bindings(memory):
    for segment, cells in enumerate(memory):
        for offset, value in enumerate(cells):
            if value is not None:
                if "felt" in value:
                    tagged = ["felt", str(value["felt"])]
                else:
                    tagged = ["ptr", list(map(str, value["ptr"]))]
                yield [[str(segment), str(offset)], tagged]


def project(memory, coords):
    table = {tuple(address): value for address, value in memory}
    return [[key, table[tuple(key)]] for key in (list(map(str, a)) for a in sorted(coords))]


def trace(scenario, registers, memory, initial=False):
    rows = [[[str(s), str(o)], str(ap), str(fp)] for s, o, ap, fp in registers]
    cells = list(bindings(memory))
    return ["cairo-vm-trace-v1", ["plain", [], scenario["extensions"]],
            [["0", "0"], scenario["program"]], rows, cells,
            project(cells, scenario.get("public_input", [])),
            [] if initial else project(cells, scenario.get("public_output", []))]


def request(scenario):
    start = [[0, scenario.get("pc", 0), scenario["ap"], scenario["fp"]]]
    image = [{"felt": w} for w in scenario["program"]]
    if "cost_ptr" in scenario:
        image.append({"ptr": scenario["cost_ptr"]})
    mem = [image] + scenario["data"]
    initial = trace(scenario, start, mem, initial=True) + [["executed"]]
    return {"initial": initial, "steps": scenario["steps"],
            "outputs": scenario.get("public_output", [])}


def oracle(cases, lean_bin):
    command = [lean_bin] if lean_bin else ["lake", "env", "lean"]
    with tempfile.TemporaryDirectory() as tmp:
        batch = Path(tmp) / "scenarios.jsonl"
        with batch.open("w") as f:
            for _, scenario, _ in cases:
                print(json.dumps(request(scenario)), file=f)
        program = BASE / "tools/lean_oracle.lean"
        proc = subprocess.run(command + ["--run", program, batch], cwd=home(), text=True,
                              stdout=subprocess.PIPE, check=False)
        if proc.returncode:
            sys.stderr.write(proc.stdout[-2000:])
            proc.check_returncode()
    results = [json.loads(line) for line in proc.stdout.splitlines()]
    if len(results) != len(cases):
        raise ValueError("Lean oracle returned a partial batch")
    return results


def expected_error(outcome):
    if outcome == ["executed"]:
        return None
    status, stage, name = outcome
    if name.startswith("CairoVM.StepError."):
        kind = LEAN_ERRORS[name.split()[0].split(".")[-1]]
    else:
        kind = RUST_ERRORS[name]
    if status != "rejected" or stage != ("decode" if kind == "invalid_instruction" else "step"):
        raise ValueError(f"unrecognized outcome {outcome}")
    return kind


def recurrence():
    """Run the compiled recurrence benchmark to completion and at cut points."""
    image = (BASE / "bench/real.words").read_text().split()
    words = [str(int(x, 16)) for x in image]
    for n in [0, 1, 8, 31]:
        stack = [{"felt": str(i)} for i in (n, 2, 3)] + [
            {"ptr": [1, 0]}, {"ptr": [0, len(words)]}]
        for steps in [8*n + 2, 8*n + 4]:
            yield f"recur/{n}/{steps}", dict(
                program=words, data=[stack], steps=steps, ap=5, fp=5,
                extensions=[False]*3, public_input=[[1, 0]], public_output=[]), None
