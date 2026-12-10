import argparse
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile


def exact_entry(archive, suffix):
    with ZipFile(archive) as bundle:
        name, = (name for name in bundle.namelist() if name.endswith(suffix))
        return bundle.read(name)


def sha(content):
    return hashlib.sha256(content).hexdigest().upper()


def allocation_blocks(module):
    function, block = "", ""
    slots = {}
    for line in module.splitlines():
        declaration = re.match(r"^define .* @([^ (]+)\(", line)
        label = re.match(r"^([\w.]+):", line)
        slot = re.match(r"^  %\w+_environment_slot = alloca ", line)
        if declaration:
            function = declaration.group(1)
            block = ""
        elif label:
            block = label.group(1)
        elif slot:
            if function in slots or not block:
                raise ValueError(f"unexpected allocation count in {function}")
            slots[function] = block
    if set(slots) != {"sollang_m144_s3", "main"}:
        raise ValueError("the original main and ordinary function were not both observed")
    return slots


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("observations", type=Path)
    parser.add_argument("emissions", type=Path)
    parser.add_argument("phase", choices=("before", "after"))
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    suffixes = {"before": "scratch20779-source1/result.json", "after": "scratch20791-source2/result.json"}
    raw_record = exact_entry(args.observations, suffixes[args.phase])
    record = json.loads(raw_record.decode("utf-8-sig"))
    case, = (row for row in record["cases"] if row["id"] == "environment-loop-owners")
    if not record["inputsStable"] or not record["processesStopped"] or not case["passed"]:
        raise ValueError("the archived program observation is incomplete")
    if case["programSha256"] != sha(args.fixture.read_bytes()) or case["nativeRunExit"] != 0:
        raise ValueError("the archive does not contain the original fixture and successful runtime")
    if case["nativeRunStdout"] != "missing\nmissing\nmissing\nmissing":
        raise ValueError("the archived program did not report four missing environment values")
    module_bytes = exact_entry(args.emissions, f"source-sdk-{args.phase}.ll")
    if sha(module_bytes) != case["emittedLlvmSha256"]:
        raise ValueError("the archived LLVM bytes differ from the original result")
    blocks = allocation_blocks(module_bytes.decode("utf-8-sig"))
    passed = all(block == "entry" for block in blocks.values())
    if not passed and not all(re.fullmatch(r"environment\d+_prepare", block) for block in blocks.values()):
        raise ValueError("unexpected non-entry placement")
    print(json.dumps({
        "fixtureSha256": case["programSha256"],
        "emittedLlvmSha256": sha(module_bytes),
        "archivedResultSha256": sha(raw_record),
        "slotBlocks": blocks,
        "nativeRuntimeStdout": case["nativeRunStdout"],
        "runtimeExit": case["nativeRunExit"],
    }))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
