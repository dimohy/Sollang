"""Admit immutable successful observations for another suite without executing them.

Phase membership is review metadata. Compiler identity, source/argument closure,
static expectations and the original closed processes remain execution criteria.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from verification_build_stdout import validate_build_stdout

PRODUCER_TOOLS = frozenset({
    "scripts/source_phase_context.py", "scripts/verify-source-phase.ps1",
    "scripts/verify-native-exact-phase-record.py", "scripts/verify-structural-parity-detail.py",
})


def require(condition, code):
    if not condition:
        raise ValueError("VERIFICATION_OBSERVATION_" + code)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


class InputSnapshot:
    """Hash each immutable input once, then rehash every input before acceptance."""
    def __init__(self):
        self.files = {}
        self.content_reads = 0

    @staticmethod
    def signature(path):
        stat = path.stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns

    def digest(self, path):
        self.content_reads += 1
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest().upper()

    def hash(self, path):
        path = Path(path).resolve()
        key = os.path.normcase(str(path))
        signature = self.signature(path)
        if key in self.files:
            old_path, old_signature, digest = self.files[key]
            require(signature == old_signature, "INPUT_CHANGED_DURING_REVIEW")
            return digest
        digest = self.digest(path)
        require(self.signature(path) == signature, "INPUT_CHANGED_WHILE_HASHING")
        self.files[key] = path, signature, digest
        return digest

    def finish(self):
        for path, signature, digest in self.files.values():
            require(self.signature(path) == signature and self.digest(path) == digest,
                    "INPUT_CHANGED_BEFORE_ACCEPTANCE")


class SealedOrigin:
    def __init__(self, root, snapshot_path, hashes=None):
        self.root = Path(root).resolve()
        self.hashes = hashes or InputSnapshot()
        self.snapshot_path = self.local(snapshot_path)
        self.hashes.hash(self.snapshot_path)
        self.snapshot = read(self.snapshot_path)
        require(self.snapshot.get("schemaVersion") == 1
                and self.snapshot.get("status") == "sealed-closed-producer-snapshot", "UNSEALED_ORIGIN")
        tools = self.snapshot.get("producerTools", {})
        require(set(tools).issubset(PRODUCER_TOOLS), "RUNTIME_INPUT_CANNOT_BE_ARCHIVED_AS_PRODUCER")
        for name, item in tools.items():
            require(self.link_hash(item["snapshot"]) == item["originalSha256"].upper(), "PRODUCER_SNAPSHOT_CHANGED")
        self.contract = self.linked(self.snapshot["contract"])
        self.records = {side: self.linked(ref) for side, ref in self.snapshot["records"].items()}
        require(set(self.records) == {"managed", "selfhost", "paired"}, "ORIGIN_SIDE_INVENTORY")
        count = len(self.contract["cases"])
        require(count > 0 and self.snapshot["runtimeExecutions"] == count * 2, "ORIGIN_TOTAL")
        for record in self.records.values():
            require(record.get("status") == "passed" and record.get("mode") == "phase-exhaustive"
                    and record.get("inputStable") is True
                    and record.get("completed") == record.get("total") == len(record.get("cases", [])) == count,
                    "ORIGIN_NOT_COMPLETE")
            contract_ref = record["executionInputs"]["contract"]
            require(self.local(contract_ref["path"]) == self.local(self.snapshot["contract"]["path"])
                    and self.link_hash(contract_ref) == self.snapshot["contract"]["sha256"].upper(),
                    "ORIGIN_CONTRACT_LINK")
        for field, must_complete in (("strictManagedWorkflow", False), ("strictNativeWorkflow", True)):
            workflow = self.linked(self.snapshot[field])
            if must_complete:
                require(workflow.get("status") == "completed", "ORIGIN_WORKFLOW_NOT_COMPLETE")
            checks = [check for stage in workflow["stages"] for attempt in stage["attempts"]
                      for check in attempt.get("checks", [])]
            require(any(x["id"] == "strict-record" and x["status"] == "passed" and x["exitCode"] == 0
                        for x in checks), "ORIGIN_STRICT_VALIDATION_MISSING")

    def local(self, name):
        path = (self.root / name).resolve()
        require(path.is_relative_to(self.root) and path.is_file(), "REFERENCE_OUTSIDE_REPOSITORY_OR_MISSING")
        return path

    def link_hash(self, ref):
        digest = self.hashes.hash(self.local(ref["path"]))
        require(digest == ref["sha256"].upper(), "REFERENCE_CHANGED")
        return digest

    def linked(self, ref):
        self.link_hash(ref)
        return read(self.local(ref["path"]))

    def check_inputs(self, pins):
        require(isinstance(pins, dict) and pins, "INPUTS_MISSING")
        for name, expected in pins.items():
            path = self.local(name)
            if self.hashes.hash(path) == expected.upper():
                continue
            relative = path.relative_to(self.root).as_posix()
            tool = self.snapshot.get("producerTools", {}).get(relative)
            require(relative in PRODUCER_TOOLS and tool is not None
                    and tool["originalSha256"].upper() == expected.upper()
                    and self.link_hash(tool["snapshot"]) == expected.upper(), "EXECUTION_INPUT_CHANGED")

    def review_consumer(self, contract):
        import source_phase_context as context
        inventory = self.linked(contract["reviewedInventory"])
        require(inventory.get("status") == "reviewed" and inventory.get("phase") == contract["phase"],
                "CONSUMER_SOURCE_REVIEW_MISSING")
        require(contract["decisionIds"] == inventory["requiredDecisionIds"]
                and set(contract["decisionIds"]) == {d for c in contract["cases"] for d in c["decisionIds"]},
                "CONSUMER_DECISION_COVERAGE")
        require(contract["wholeFixturePlan"] == self.contract["wholeFixturePlan"], "WHOLE_SCOPE_CHANGED")
        _, expanded = context.source_sets(self.root, contract["phase"], inventory)
        for side in ("managed", "selfhost"):
            binary = contract["compilerBinaries"][side]
            ref = {"path": binary["buildRecord"], "sha256": binary["buildRecordSha256"]}
            build = self.linked(ref)
            context.validate_build(self.root, contract["phase"], side, build, expanded[side],
                                   {k: binary[k] for k in ("path", "sha256")})
            self.link_hash(build["actualBuildRecord"])
            for name, expected in expanded[side].items():
                require(self.hashes.hash(self.local(name)) == expected.upper(), "CONSUMER_SOURCE_CHANGED")
        for name, expected in context.runtime_inputs(self.root, inventory).items():
            require(self.hashes.hash(self.local(name)) == expected.upper(), "CONSUMER_RUNTIME_CHANGED")
        return len(expanded["managed"] | expanded["selfhost"])

    def compile_recipe(self, case, side, binary, output, jobs, command):
        source = self.local(case["fixture"]["path"])
        manifest = self.root / "examples/regression/expected" / (source.stem + ".sources.txt")
        sources = [source]
        if manifest.is_file():
            self.hashes.hash(manifest)
            sources = [self.local(line.strip()) for line in manifest.read_text(encoding="utf-8-sig").splitlines()
                       if line.strip()]
            require(source in sources, "SOURCE_MANIFEST_OMITS_FIXTURE")
        prefix = []
        if side == "managed":
            require(Path(command[0]).is_file() and Path(command[0]).name.lower() == "dotnet.exe", "MANAGED_HOST_CHANGED")
            prefix = [command[0]]
        args = prefix + [str(self.local(binary["path"])), "build", *map(str, sources), "-o",
                         str(self.local(output["path"])), "--target", "windows-x64", "--llvm",
                         str(self.root / ".tools/llvm-22.1.8")]
        if side == "selfhost":
            args += ["--stdlib", str(self.root / "stdlib")]
        return args + ["--jobs", str(jobs), "-O1", "--keep-temps"]

    def admit_case(self, consumer_contract, case, side, jobs=1):
        require(side in ("managed", "selfhost"), "UNKNOWN_SIDE")
        old = [x for x in self.contract["cases"] if x["id"] == case["id"]]
        require(len(old) == 1, "CASE_NOT_IN_ORIGIN")
        signature = lambda x: {k: v for k, v in x.items() if k != "decisionIds"}
        require(signature(old[0]) == signature(case), "CASE_OR_EXPECTATIONS_CHANGED")
        binary = consumer_contract["compilerBinaries"][side]
        identity = {k: binary[k] for k in ("path", "sha256")}
        original_binary = self.records[side]["compilerBinaries"][side]
        require(all(original_binary[k] == identity[k] for k in identity), "COMPILER_CHANGED")
        self.link_hash(identity)
        row = next(x for x in self.records[side]["cases"] if x["id"] == case["id"])
        require(row.get("status") == "passed" and set(row["outcomes"]) == {side}, "ORIGIN_CASE_NOT_PASSED")
        return self.inspect_case(consumer_contract, case, side, row["outcomes"][side], jobs)

    def inspect_case(self, consumer_contract, case, side, outcomes, jobs=1):
        """Validate original stage records; never rewrite their execution inputs."""
        require(side in ("managed", "selfhost"), "UNKNOWN_SIDE")
        self.link_hash(case["fixture"])
        binary = consumer_contract["compilerBinaries"][side]
        identity = {k: binary[k] for k in ("path", "sha256")}
        self.link_hash(identity)
        require(set(case["expectedStages"]) == {"compile", "run"}, "REUSE_REQUIRES_POSITIVE_COMPILE_AND_RUN")
        require(set(outcomes) == set(case["expectedStages"]), "OBSERVATION_STAGE_SCOPE")
        compiled = None
        for stage in ("compile", "run"):
            value = self.linked(outcomes[stage])
            expected = case["expectedStages"][stage]
            if "managed" in expected or "selfhost" in expected:
                expected = expected[side]
            require(value.get("status") == "passed" and value.get("compilerSide") == side
                    and value.get("stage") == stage and value.get("compilerBinary") == identity
                    and value.get("processesStopped") is True and value.get("canceled") is False
                    and value.get("failureIds") == [] and value.get("orphanProcessIds") == [], "OUTCOME_NOT_CLOSED_SUCCESS")
            require(value["inputHashesStart"] == value["inputHashesEnd"], "UNSTABLE_INPUTS")
            self.check_inputs(value["inputHashesStart"])
            require(value["compilerRuntimeHashesStart"] == value["compilerRuntimeHashesEnd"], "UNSTABLE_COMPILER_RUNTIME")
            if value["compilerRuntimeHashesStart"]:
                self.check_inputs(value["compilerRuntimeHashesStart"])
            process = self.linked(value["processRecord"])
            require(expected["exitCode"] == value.get("expectedExitCode") == value.get("exitCode")
                    == process.get("exit") == 0 and process.get("processesStopped") is True
                    and process.get("failure") is None and process.get("finishedAtUtc")
                    and type(process.get("pid")) is int and process["pid"] > 0, "PROCESS_NOT_CONFIRMED")
            require(value["actualStderr"] == expected["stderr"], "DIAGNOSTIC_CHANGED")
            for stream in ("stdout", "stderr"):
                ref = value[stream + "Record"]
                path = self.local(ref["path"])
                self.link_hash(ref)
                require(Path(process[stream + "Path"]).resolve() == path
                        and path.read_bytes().decode("utf-8") == value["actual" + stream.title()], "RAW_STREAM_CHANGED")
            if "stdoutPolicy" in expected:
                compared = validate_build_stdout(value["actualStdout"].encode("utf-8"),
                                                self.local(value["outputBinary"]["path"]), side)
                require(compared["semanticStdout"] == expected["stdout"], "BUILD_STDOUT_CHANGED")
            else:
                require(value["actualStdout"] == expected["stdout"], "STDOUT_CHANGED")
            command = process["command"]
            if stage == "compile":
                compiled = value["outputBinary"]
                self.link_hash(compiled)
                require(command == self.compile_recipe(case, side, identity, compiled, jobs, command),
                        "FULL_COMPILE_RECIPE_CHANGED")
                offset = 1 if side == "managed" else 0
                require(Path(command[offset]).resolve() == self.local(identity["path"])
                        and command[offset + 1] == "build", "COMPILER_COMMAND_CHANGED")
                require(command.count("--jobs") == 1 and command[command.index("--jobs") + 1] == str(jobs)
                        and command.count("-O1") == 1 and command[command.index("--target") + 1] == "windows-x64",
                        "COMPILER_SETTINGS_CHANGED")
                require(str(self.local(case["fixture"]["path"])) in command
                        and Path(command[command.index("-o") + 1]).resolve() == self.local(compiled["path"]), "COMPILE_PRODUCT_CHANGED")
            else:
                args_path = self.root / "examples/regression/expected" / (Path(case["fixture"]["path"]).stem + ".args.txt")
                runtime_args = []
                if args_path.is_file():
                    self.hashes.hash(args_path)
                    runtime_args = args_path.read_text(encoding="utf-8-sig").splitlines()
                require(value["executableBinary"] == compiled
                        and command == [str(self.local(compiled["path"])), *runtime_args], "RAN_ANOTHER_EXECUTABLE_OR_ARGUMENTS")
        return {"id": case["id"], "side": side, "outcomes": outcomes,
                "originContract": self.snapshot["contract"], "newExecutions": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--origin", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    require(not args.output.exists() and args.output.resolve().is_relative_to(args.root.resolve() / "artifacts"), "FRESH_OWNED_OUTPUT_REQUIRED")
    origin = SealedOrigin(args.root, args.origin)
    contract = read(args.contract)
    contract_hash = origin.hashes.hash(args.contract)
    source_count = origin.review_consumer(contract)
    old_ids = {x["id"] for x in origin.contract["cases"]}
    cases = [x for x in contract["cases"] if x["id"] in old_ids]
    rows = [origin.admit_case(contract, case, side, args.jobs) for case in cases for side in ("managed", "selfhost")]
    origin_hash = origin.hashes.hash(origin.snapshot_path)
    review_tool_hash = origin.hashes.hash(Path(__file__))
    origin.hashes.finish()
    result = dict(schemaVersion=1, status="admitted-immutable-observations", cases=len(cases), outcomes=len(rows),
                  origin=str(args.origin), consumerContract=str(args.contract), rows=rows,
                  newExecutions=0, phaseCompletionCredit=0, uniqueInputs=len(origin.hashes.files),
                  contentReads=origin.hashes.content_reads, reviewedConsumerSources=source_count,
                  consumerContractSha256=contract_hash, originSha256=origin_hash,
                  reviewToolSha256=review_tool_hash)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes((json.dumps(result, indent=2) + "\n").encode())
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}))


if __name__ == "__main__":
    main()
