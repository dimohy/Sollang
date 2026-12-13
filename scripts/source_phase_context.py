"""Source-only preflight and support-aware context for new phase executions.

Legacy parsing records retain their original producer. New consumers use the
same strict decision authority, including cross-phase supporting sources.
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path


spec = importlib.util.spec_from_file_location(
    "phase_authority", Path(__file__).with_name("verify-structural-parity-detail.py"))
authority = importlib.util.module_from_spec(spec)
spec.loader.exec_module(authority)
require = authority.require


def read(path):
    if str(path) == "-":
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def hashes(root, names):
    return {name: authority.file_hash(authority.phase_path(root, name)).upper() for name in sorted(names)}


def source_sets(root, phase, inventory):
    root = root.resolve()
    require(phase != "parsing", "parsing must retain its generation-aware legacy producer")
    require(inventory["sourceScopes"] == authority.PHASE_SCOPES[phase], "phase source scope cannot be narrowed")
    decisions = inventory["decisions"]
    ids = [item["id"] for item in decisions]
    required = inventory["requiredDecisionIds"]
    require(bool(ids) and len(ids) == len(set(ids)) and ids == required,
            "required decision inventory differs")
    primary, expanded = {}, {}
    for side, extension in (("managed", ".cs"), ("selfhost", ".slg")):
        sources = set()
        for scope in inventory["sourceScopes"][side]:
            path = (root / scope).resolve()
            require(path.is_relative_to(root) and path.exists(), "invalid source scope")
            require(authority.source_scope_belongs_to_compiler(
                path.relative_to(root).as_posix(), phase, side), "source scope belongs to the wrong compiler")
            candidates = [path] if path.is_file() else path.rglob("*" + extension)
            for item in candidates:
                if item.is_file() and item.suffix == extension:
                    require(item.resolve().is_relative_to(root), "source escapes repository")
                    sources.add(item.relative_to(root).as_posix())
        require(bool(sources), "empty source scope")
        covered, supporting = set(), set()
        for decision in decisions:
            require(decision["status"] == "complete", "pending phase decision")
            for field in ("structure", "branches", "logic", "diagnostics"):
                require(isinstance(decision.get(field), str) and bool(decision[field].strip()),
                        "missing decision comparison: " + field)
            named = decision[side + "Sources"]
            authority.validate_decision_source_scope(named, sources)
            covered.update(named)
            supporting.update(authority.supporting_decision_sources(decision, side, sources, root, phase))
        require(covered == sources, "unreviewed " + side + " sources")
        primary[side] = hashes(root, sources)
        expanded[side] = hashes(root, sources | supporting)
    return primary, expanded


def build_evidence(root, reference):
    path = authority.phase_path(root, reference["path"])
    require(authority.file_hash(path).upper() == reference["sha256"], "build evidence drift")
    return path, read(path)


def build_input_hashes(root, side, binary, digest, birth_path, birth, evidence):
    require(birth.get("status") == "passed" and birth.get("inputsStable") is True,
            "actual build not successfully closed")
    if evidence is None:
        require(birth.get("processesStopped") is True, "actual build processes not closed")
        require(birth.get("generatedOutputHashes", {}).get(str(binary), "").upper() == digest,
                "binary absent from actual build products")
        return birth["inputHashes"], False

    require(isinstance(evidence, dict), "invalid build evidence")
    if evidence.get("kind") == "managed-msbuild" and side == "managed":
        require(set(evidence) == {"kind", "execution"}, "invalid managed build evidence")
        execution_path, execution = build_evidence(root, evidence["execution"])
        require(birth.get("processesStopped") is True and birth.get("exitCode") == 0
                and Path(birth["execution"]).resolve() == execution_path
                and execution.get("status") == "passed" and execution.get("exit") == 0
                and execution.get("processesStopped") is True
                and execution.get("command", [])[1:2] == ["build"], "managed build execution not closed")
        require(Path(birth["managedDll"]).resolve() == binary
                and birth["managedCompilerDllSha256"] == digest, "binary absent from managed build products")
        return birth["inputHashes"], True

    require(evidence.get("kind") == "focused-selfhost" and side == "selfhost"
            and set(evidence) == {"kind", "cleanupPlan", "cleanupExecution"}, "invalid focused build evidence")
    start = birth["inputHashesStart"]
    require(start == birth["inputHashesEnd"] and birth["inputFingerprint"] == birth["finalInputFingerprint"]
            and birth["failure"] is None and birth["failureId"] is None
            and birth["steps"] == dict.fromkeys(("semanticPreflight", "build", "llvmAs", "v004", "parallelCallbacks"), 0),
            "focused build inputs or steps differ")
    products = [row for row in birth["generatedArtifactHashes"] if Path(row["path"]).resolve() == binary]
    require(len(products) == 1 and products[0]["sha256"] == birth["compilerSha256"] == digest
            and products[0]["bytes"] == binary.stat().st_size, "binary absent from focused build products")
    plan_path, plan = build_evidence(root, evidence["cleanupPlan"])
    receipt_path, receipt = build_evidence(root, evidence["cleanupExecution"])
    require(plan_path == birth_path.parent / "artifact-cleanup-plan.json"
            and receipt_path == plan_path.with_suffix(".json.execution.json"), "focused build cleanup paths differ")
    records = [row for row in plan["completionRecords"] if Path(row["path"]).resolve() == birth_path]
    dispositions = [row for row in receipt["completionDispositions"] if Path(row["output"]).resolve() == binary.parent]
    require(len(records) == len(dispositions) == 1 and records[0]["sha256"].upper() == authority.file_hash(birth_path).upper()
            and Path(records[0]["output"]).resolve() == binary.parent and receipt["status"] == "completed"
            and records[0]["disposition"] == dispositions[0]["disposition"] == "verified-complete"
            and records[0]["recordStatus"] == dispositions[0]["recordStatus"] == "passed", "focused build shutdown not verified")
    return start, False


def validate_build(root, phase, side, build, expected, binary=None):
    build = authority.normalize_phase_digest_fields(build)
    require(build.get("status") == "passed" and build.get("phase") == phase
            and build.get("compilerSide") == side and build.get("inputStable") is True
            and build.get("exitCode") == 0 and build.get("canceled") is False
            and build.get("failureIds") == [] and build.get("orphanProcessIds") == []
            and build.get("completed") == build.get("total") == 1, "invalid phase build view")
    require(build.get("sourceHashesStart") == expected
            and build.get("sourceHashesEnd") == expected, "phase build source membership or hash differs")
    actual = build["binary"]
    path = authority.phase_path(root, actual["path"])
    require(path.is_file(), "invalid compiler path")
    require(authority.file_hash(path).upper() == actual["sha256"], "compiler binary drift")
    if binary is not None:
        require(actual == authority.normalize_phase_digest_fields(binary), "phase build binary differs")
    birth_ref = build["actualBuildRecord"]
    birth_path, birth = build_evidence(root, birth_ref)
    input_hashes, relative_keys = build_input_hashes(root, side, path, actual["sha256"], birth_path, birth,
                                                    build.get("birthEvidence"))
    provenance = build.get("sourceProvenance", {})
    require(set(provenance) == set(expected), "build provenance source membership differs")
    for name, digest in expected.items():
        item = provenance[name]
        require(item.get("method") == "direct-build-input" and item.get("record") == birth_ref,
                "source has no direct build provenance")
        input_key = name if relative_keys else str((root / name).resolve())
        require(item.get("inputKey") == input_key and input_hashes.get(input_key, "").upper() == digest,
                "source was not an actual build input")


def direct_build_view(root, phase, side, inventory, record_path, binary_path):
    """Project one supervised CLI build onto a phase, without granting execution credit."""
    root = root.resolve()
    require(inventory.get("phase") == phase and inventory.get("status") == "reviewed",
            "expected a reviewed inventory for the requested phase")
    _, expanded = source_sets(root, phase, inventory)
    expected = expanded[side]
    record_path = authority.phase_local_file(root, record_path)
    binary_path = authority.phase_local_file(root, binary_path)

    def reference(path):
        name = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
        return {"path": name, "sha256": authority.file_hash(path)}

    record = reference(record_path)
    _, actual = build_evidence(root, record)
    processes = actual.get("processes", [])
    require(actual.get("completed") == actual.get("total") == 1 and len(processes) == 1
            and not any(actual.get(key) for key in ("failure", "failureId", "failureIds", "orphanProcessIds",
                                                    "activeProcess", "canceled", "cancelled", "timedOut")),
            "expected one complete compiler build")
    process = processes[0]
    command = process.get("command", [])
    require(process.get("shutdownConfirmed") is True and process.get("exit") == 0
            and not process.get("orphanProcessIds") and len(command) >= 5
            and command[1:2] == ["build"] and command.count("-o") == 1
            and command.index("-o") + 1 < len(command), "invalid compiler build process")
    output = authority.phase_path(root, command[command.index("-o") + 1])
    if side == "managed":
        require(Path(command[0]).stem.lower() == "dotnet"
                and authority.phase_path(root, command[2]) == root / "src/Sollang.Compiler/Sollang.Compiler.csproj"
                and output / "Sollang.Compiler.dll" == binary_path, "managed compiler build target differs")
    else:
        driver = root / "tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.slg"
        require(authority.phase_path(root, command[2]) == driver and output == binary_path
                and actual.get("compilerSha256") == authority.file_hash(binary_path),
                "selfhost compiler build target differs")
    pins = actual.get("inputHashes", {})
    require(all(actual.get(key, pins) == pins for key in ("inputHashesStart", "inputHashesEnd")),
            "compiler build input snapshots differ")
    provenance = {name: {"method": "direct-build-input", "record": record,
                         "inputKey": str((root / name).resolve())} for name in expected}
    view = {"schemaVersion": 1, "phase": phase, "compilerSide": side, "status": actual.get("status"),
            "completed": actual["completed"], "total": actual["total"], "exitCode": process["exit"],
            "inputStable": actual.get("inputsStable"), "canceled": False, "failureIds": [],
            "orphanProcessIds": [], "binary": reference(binary_path), "actualBuildRecord": record,
            "sourceHashesStart": expected, "sourceHashesEnd": expected, "sourceProvenance": provenance}
    validate_build(root, phase, side, view, expected)
    return view


def runtime_inputs(root, inventory):
    references = inventory.get("runtimeInputs", [])
    require(isinstance(references, list), "runtime inputs must be a list")
    result = {}
    for reference in references:
        require(isinstance(reference, dict) and set(reference) == {"path", "sha256"}
                and isinstance(reference["path"], str) and isinstance(reference["sha256"], str),
                "invalid runtime input reference")
        path = authority.phase_path(root, reference["path"])
        require(path.is_relative_to(root.resolve()), "runtime input leaves repository")
        name = path.relative_to(root.resolve()).as_posix()
        require(name not in result, "duplicate runtime input")
        digest = authority.file_hash(path).upper()
        require(digest == reference["sha256"].upper(), "runtime input drift")
        result[name] = digest
    return result


def enrich(root, context, runner):
    root = root.resolve()
    phase, side = context["Contract"]["phase"], context["CompilerSide"]
    require(Path(context["Root"]).resolve() == root, "context repository differs")
    contract = context["Contract"]
    reference = contract["reviewedInventory"]
    require(authority.file_hash(root / reference["path"]).upper() == reference["sha256"].upper(),
            "reviewed inventory drift")
    inventory = read(root / reference["path"])
    require(inventory.get("status") == "reviewed" and inventory.get("phase") == phase,
            "unreviewed phase inventory")
    primary, expanded = source_sets(root, phase, inventory)
    base = authority.normalize_phase_digest_fields(context)
    require(base["SourceHashes"] == (primary["managed"] | primary["selfhost"])
            and base["SideSourceHashes"] == primary[side], "legacy context source scope differs")
    binary = contract["compilerBinaries"][side]
    build_path = root / binary["buildRecord"]
    require(authority.file_hash(build_path).upper() == binary["buildRecordSha256"].upper(),
            "phase build view drift")
    build = read(build_path)
    validate_build(root, phase, side, build, expanded[side], context["CompilerBinary"])
    combined = expanded["managed"] | expanded["selfhost"]
    if side == "selfhost":
        comparison_ref = context["SourceComparisonReference"]
        comparison_path = root / comparison_ref["path"]
        require(authority.file_hash(comparison_path).upper() == comparison_ref["sha256"].upper(),
                "source comparison drift")
        comparison = authority.normalize_phase_digest_fields(read(comparison_path))
        require(comparison.get("sourceHashes") == combined, "source comparison support coverage differs")
    runner = runner.resolve()
    require(runner.is_relative_to(root) and runner.is_file(), "invalid phase runner")
    standard_library = sorted((root / "stdlib").rglob("*.slg"))
    require(bool(standard_library), "selected standard library is missing or empty")
    pins = [Path(__file__), Path(authority.__file__),
            Path(__file__).with_name("context_suite_evidence.py"),
            Path(__file__).with_name("verification_build_stdout.py"),
            Path(__file__).with_name("verification_source_proof.py"),
            Path(__file__).with_name("completed_artifact_plan.py"), runner, *standard_library]
    inputs = dict(context["InputHashes"])
    for name, digest in (combined | runtime_inputs(root, inventory)).items():
        require(name not in inputs or inputs[name].upper() == digest, "source input drift")
        inputs[name] = digest
    for path in pins:
        inputs[path.resolve().relative_to(root).as_posix()] = authority.file_hash(path).upper()
    references = [build["actualBuildRecord"]]
    references.extend(reference for field, reference in build.get("birthEvidence", {}).items() if field != "kind")
    for reference in references:
        inputs[reference["path"]] = reference["sha256"]
    context.update(SourceHashes=combined, SideSourceHashes=expanded[side], InputHashes=inputs,
                   RunnerReference={"path": runner.relative_to(root).as_posix(),
                                    "sha256": authority.file_hash(runner).upper()})
    return context


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--enrich", action="store_true")
    parser.add_argument("--runner", type=Path)
    parser.add_argument("--phase", choices=authority.PHASE_SCOPES)
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--build-view", type=Path)
    parser.add_argument("--from-build", type=Path, help="Emit a source-only view of a supervised CLI build")
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--side", choices=("managed", "selfhost"))
    args = parser.parse_args()
    if args.from_build or args.binary:
        if args.enrich or args.build_view or not all((args.phase, args.inventory, args.side,
                                                     args.from_build, args.binary)):
            parser.error("--from-build requires --binary, --phase, --inventory and --side only")
        result = direct_build_view(args.root, args.phase, args.side, read(args.inventory),
                                   args.from_build, args.binary)
    elif args.enrich:
        require(args.runner is not None, "runner required")
        result = enrich(args.root, json.load(sys.stdin), args.runner)
    else:
        require(args.phase is not None and args.inventory is not None, "phase and inventory required")
        primary, expanded = source_sets(args.root, args.phase, read(args.inventory))
        if args.build_view:
            require(args.side is not None, "build side required")
            validate_build(args.root, args.phase, args.side, read(args.build_view), expanded[args.side])
        result = {"status": "source-scope-only", "phaseCompletionCredit": 0,
                  "primaryHashes": primary, "sourceHashes": expanded}
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
