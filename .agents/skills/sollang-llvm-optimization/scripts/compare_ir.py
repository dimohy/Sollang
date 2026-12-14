"""Compare static LLVM instruction records for two same-target Sollang .ll files."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


def run_tool(tool, payload, *arguments):
    process = subprocess.run(
        [str(tool), "-", *arguments],
        input=payload, capture_output=True, timeout=180, check=False,
    )
    if process.returncode or process.stderr:
        error = process.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"{tool.name} (exit {process.returncode}): {error[:1500]}")
    return process.stdout


def target(ir):
    fields = {}
    declaration = rb'(?m)^[ \t]*target[ \t]+(triple|datalayout)[ \t]*=[ \t]*"([^"\r\n]+)"'
    for match in re.finditer(declaration, ir):
        key = match[1].decode()
        if key in fields:
            raise ValueError(f"duplicate target {key}")
        fields[key] = match[2].decode()
    if "triple" not in fields:
        raise ValueError("expected a Sollang module with an explicit target triple")
    return fields


def instruction_counts(report):
    """Use the verified function histogram, excluding metadata and constants."""
    blocks = re.split(r"(?m)^\s*Block ID #\d+ ", report)
    functions = [block for block in blocks if block.startswith("(FUNCTION_BLOCK):")]
    if len(functions) != 1:
        raise ValueError("expected one FUNCTION_BLOCK histogram with function definitions")
    block = functions[0]
    count = re.search(r"Num Instances:\s+(\d+)", block)
    total = re.search(r"(?:Tot/Avg Records|Num Records):\s+(\d+)", block)
    if not count or not total:
        raise ValueError("unsupported llvm-bcanalyzer summary")
    rows = {}
    header, marker, histogram = block.partition("Record Histogram:")
    if not marker or not header:
        raise ValueError("missing function histogram")
    for line in histogram.splitlines():
        columns = line.split()
        if not columns or not columns[0].isdigit():
            continue
        name = columns[-1]
        # LLVMBitCodes.h defines FUNC_CODE_INST_FREEZE = 58. LLVM 22's
        # analyzer omits its name. This ID is specific to FUNCTION_BLOCK.
        if name == "UnknownCode58":
            name = "INST_FREEZE"
        elif name.startswith("UnknownCode"):
            raise ValueError(f"unrecognized FUNCTION_BLOCK record {name}")
        if name in rows:
            raise ValueError(f"duplicate bitcode record {name}")
        rows[name] = int(columns[0])
    if rows.get("DECLAREBLOCKS") != int(count[1]) or sum(rows.values()) != int(total[1]):
        raise ValueError("incomplete function record histogram")
    instructions = {k: v for k, v in rows.items() if k.startswith("INST_")}
    if not instructions:
        raise ValueError("no instruction records in module")
    return {"functions": int(count[1]), **instructions}


def inspect(ir, assembler, analyzer):
    bitcode = run_tool(assembler, ir, "-o", "-")
    counts = instruction_counts(run_tool(analyzer, bitcode).decode())
    return {
        "sha256": hashlib.sha256(ir).hexdigest().upper(),
        "bytes": len(ir),
        "counts": counts,
    }


def compare(before, after, llvm_bin):
    suffix = ".exe" if os.name == "nt" else ""
    tools = [llvm_bin / (name + suffix) for name in ("llvm-as", "llvm-bcanalyzer")]
    for path in [before, after, *tools]:
        if not path.is_file():
            raise FileNotFoundError(path)
    modules = [before.read_bytes(), after.read_bytes()]
    baseline, candidate = map(target, modules)
    if baseline != candidate:
        raise ValueError(f"target mismatch: {baseline} vs {candidate}")
    first, last = [inspect(ir, *tools) for ir in modules]
    names = sorted(first["counts"].keys() | last["counts"].keys())
    delta = {name: last["counts"].get(name, 0) - first["counts"].get(name, 0) for name in names}
    return {
        "schemaVersion": 1,
        "metric": "static-bitcode-records",
        "target": baseline,
        "before": first,
        "after": last,
        "afterMinusBefore": delta,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--llvm-bin", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = compare(args.before, args.after, args.llvm_bin.resolve())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
