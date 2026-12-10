"""Run the approved private session-start C contract on current SLG emission."""

import argparse
import hashlib
import json
import re
import time
from pathlib import Path

from completed_artifact_plan import assert_artifact_path, initialize_output
from verification_contract_lease import VerificationContractLease
from verification_execution import VerificationExecution

ROOT = Path(__file__).resolve().parent.parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def validate_source_closure(sources, canonical):
    if not sources or len(sources) != len(canonical) or sources[1:] != canonical[1:]:
        raise ValueError("ASYNC_START_CANONICAL_SOURCE_CLOSURE")


def check_source_projection(projection_path, sources, producer_pins):
    projection = read(assert_artifact_path(ROOT, projection_path))
    receipts = {}
    for name in ("originalEmission", "originalQualifiedBuild"):
        reference = projection[name]
        path = assert_artifact_path(ROOT, ROOT / reference["path"])
        if sha(path) != reference["sha256"]:
            raise ValueError("ASYNC_START_PROJECTED_BUILD_EVIDENCE_CHANGED")
        receipts[path] = read(path)
    emission, qualified = receipts.values()
    if (qualified.get("status") != "passed" or not qualified.get("inputsStable")
            or not qualified.get("processesStopped")):
        raise ValueError("ASYNC_START_PROJECTED_BUILD_NOT_QUALIFIED")
    rows = projection["sources"]
    original = [ROOT / row["identity"] for row in rows]
    if ([str(path) for path in original] != emission["sourcePaths"]
            or len(set(original)) != len(original)):
        raise ValueError("ASYNC_START_PROJECTED_SOURCE_ORDER_CHANGED")
    projected = [assert_artifact_path(ROOT, ROOT / row["path"]) for row in rows]
    validate_source_closure(sources, projected)
    if len(set(projected)) != len(projected):
        raise ValueError("ASYNC_START_PROJECTED_SOURCE_REUSED")
    for source, actual, row in zip(original, projected, rows):
        expected = row["sha256"]
        if (emission["inputHashes"][str(source)] != expected
                or qualified["inputHashes"][str(source)] != expected
                or producer_pins.get(str(actual)) != expected or sha(actual) != expected):
            raise ValueError("ASYNC_START_PROJECTED_SOURCE_CHANGED")
    return [projection_path, *receipts, *projected]


def remaining_case_seconds(start, now=None):
    remaining = 180 - ((time.monotonic() if now is None else now) - start)
    if remaining <= 0 or remaining > 180:
        raise ValueError("ASYNC_START_CASE_BUDGET_EXHAUSTED")
    return remaining


def instrument_start_allocator(body):
    calls = re.findall(r'\bcall ptr @(malloc|sollang_alloc)\(', body)
    if len(calls) != 1:
        raise ValueError("ASYNC_START_ALLOCATOR_HOOK_SHAPE")
    return body.replace('@' + calls[0] + '(', '@diagnostic_test_alloc(')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", type=Path,
                        default=ROOT / "scripts/contracts/async-diagnostic-session-start.json")
    parser.add_argument("--producer-proof", type=Path, required=True)
    parser.add_argument("--source-projection", type=Path,
                        help="Verify the archived build receipts for a frozen source projection.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reusable-directory", type=Path, action="append", required=True)
    args = parser.parse_args()
    contract_path, proof_path = args.contract.resolve(), args.producer_proof.resolve()
    contract, proof = read(contract_path), read(proof_path)
    if (contract.get("schemaVersion") != 1 or contract.get("status") != "approved"
            or contract.get("sessionBytes") != 48 or contract.get("controlCount") != 9
            or contract.get("caseTimeoutSeconds") != 180
            or contract.get("linkOptimization") != "-O0"
            or contract.get("expectedStdout") != "diagnostic-start-boundaries=9\n"
            or len(set(contract.get("controls", []))) != 9):
        raise ValueError("ASYNC_START_APPROVED_LAYOUT_CONTRACT_REQUIRED")
    fixture = (ROOT / contract["fixture"]).resolve()
    if not fixture.is_relative_to(ROOT) or sha(fixture) != contract["fixtureSha256"]:
        raise ValueError("ASYNC_START_FIXTURE_CHANGED")
    if (proof.get("status") != "passed" or not proof.get("inputsStable")
            or not proof.get("processesStopped") or proof.get("activeProcess")):
        raise ValueError("ASYNC_START_CURRENT_PRODUCER_REQUIRED")
    builds = [p["command"] for p in proof["processes"]
              if len(p["command"]) > 2 and p["command"][1] == "build" and "-o" in p["command"]]
    if len(builds) != 1:
        raise ValueError("ASYNC_START_PRODUCER_BUILD_IDENTITY")
    build = builds[0]
    producer = Path(build[build.index("-o") + 1]).resolve()
    module = Path(str(producer) + ".ll")
    with module.open(encoding="utf-8-sig") as source:
        target = next((line.strip() for line in source if line.startswith("target triple =")), None)
    if target != 'target triple = "x86_64-pc-windows-msvc"':
        raise ValueError("ASYNC_START_WINDOWS_X64_PRODUCER_REQUIRED")
    manifest = ROOT / "tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.sources.txt"
    sources = [Path(p).resolve() for p in build[2:build.index("-o")]]
    if args.source_projection:
        source_evidence = check_source_projection(args.source_projection.resolve(), sources, proof["inputHashes"])
    else:
        canonical = [(ROOT / line.strip()).resolve() for line in
                     manifest.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        validate_source_closure(sources, canonical)
        source_evidence = [manifest]
    generated = proof["generatedOutputHashes"]
    for path in (producer, module):
        if generated.get(str(path)) != sha(path):
            raise ValueError("ASYNC_START_PRODUCER_OUTPUT_CHANGED")
    llvm_as = ROOT / ".tools/llvm-22.1.8/bin/llvm-as.exe"
    clang = ROOT / ".tools/llvm-22.1.8/bin/clang.exe"
    pins = dict(proof["inputHashes"])
    for path in (contract_path, proof_path, fixture, producer, module,
                 Path(__file__).resolve(), llvm_as, clang, *source_evidence):
        pins[str(path)] = sha(path)
    stable = lambda: all(Path(p).is_file() and sha(p) == value for p, value in pins.items())
    with VerificationContractLease(list(map(Path, pins))):
        if not stable():
            raise ValueError("ASYNC_START_INPUT_CHANGED_BEFORE_EXECUTION")
        output = args.output.resolve()
        initialize_output(ROOT, output, reusable_directories=args.reusable_directory)
        output.mkdir(exist_ok=False)
        record = dict(schemaVersion=1, status="running", completed=0, total=9,
                      inputHashes=pins, cases=[], approvedContract=str(contract_path),
                      producerBuilds=0, sessionBytes=48, claimsOriginal40ProbePassed=False,
                      compilerSourceChanged=False, claimsGoalComplete=False)
        execution = VerificationExecution(ROOT, output, record, stable, sha)
        error = None
        try:
            case_start = time.monotonic()
            emitted = execution.run([str(producer), "x" * 21], output / "runtime-source",
                                    timeout=remaining_case_seconds(case_start))
            if emitted.returncode != 0 or emitted.stderr:
                raise ValueError("ASYNC_START_CURRENT_SOURCE_EMISSION_FAILED")
            text = (output / "runtime-source.stdout").read_text(encoding="utf-8-sig")
            start = text.index("define internal { ptr, i32 } @sollang_diagnostic_start(")
            end = text.index("\n}", start) + 2
            body = text[start:end]
            body = instrument_start_allocator(body)
            global_line = next(line for line in text.splitlines()
                               if line.startswith("@sollang_diagnostic_next_session_id ="))
            headers = [line for line in module.read_text(encoding="utf-8-sig").splitlines()
                       if line.startswith("target ") or re.match(r"^%[^ ]+ = type ", line)]
            # Only the original allocator-failure hook and C ABI accessors are added.
            # The actual production start body and session-ID global remain visible.
            glue = """
declare ptr @diagnostic_test_alloc(i64)
define ptr @diagnostic_start_probe(i32 %capacity, ptr %error) {
entry:
  %pair = call { ptr, i32 } @sollang_diagnostic_start(i32 %capacity)
  %session = extractvalue { ptr, i32 } %pair, 0
  %status = extractvalue { ptr, i32 } %pair, 1
  store i32 %status, ptr %error, align 4
  ret ptr %session
}
define void @diagnostic_set_next_id(i64 %id) {
entry:
  store i64 %id, ptr @sollang_diagnostic_next_session_id, align 8
  ret void
}
define i64 @diagnostic_get_next_id() {
entry:
  %id = load i64, ptr @sollang_diagnostic_next_session_id, align 8
  ret i64 %id
}
"""
            llvm = output / "runtime.ll"
            llvm.write_text("\n".join(headers) + "\n" + global_line + "\n" + body + "\n" + glue,
                            encoding="utf-8")
            record["productionRuntimeSha256"] = sha(output / "runtime-source.stdout")
            record["derivedRuntimeSha256"] = sha(llvm)
            execution.save()
            commands = [
                ("assemble", [str(llvm_as), str(llvm), "-o", str(output / "runtime.bc")]),
                ("link", [str(clang), str(llvm), str(fixture), "-O0", "-Wno-override-module",
                          "-o", str(output / "runtime.exe")]),
                ("run", [str(output / "runtime.exe")]),
            ]
            for name, command in commands:
                result = execution.run(command, output / name,
                                       timeout=remaining_case_seconds(case_start))
                if result.returncode != 0 or result.stderr:
                    raise ValueError("ASYNC_START_" + name.upper() + "_FAILED")
            actual = (output / "run.stdout").read_bytes().replace(b"\r\n", b"\n")
            if actual != contract["expectedStdout"].encode("utf-8"):
                raise ValueError("ASYNC_START_ORIGINAL_CONTROL_OUTPUT_CHANGED")
            elapsed = 180 - remaining_case_seconds(case_start)
            record["wholeCaseElapsedMilliseconds"] = round(elapsed * 1000, 3)
            record["maximumCaseMilliseconds"] = 180000
            record.update(status="passed", completed=9,
                          cases=[dict(id=name, status="passed", passed=True)
                                 for name in contract["controls"]])
        except BaseException as caught:
            error = caught
        finally:
            execution.finalize(error, cleanup=False)
        print(json.dumps({key: record.get(key) for key in
                          ("status", "completed", "total", "inputsStable", "processesStopped", "failure")}))
        return 0 if record["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
