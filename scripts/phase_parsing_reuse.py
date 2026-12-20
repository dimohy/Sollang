"""Verify a parsing pair whose unchanged managed observations were reused."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import subprocess

from source_phase_context import authority
from verification_observations import InputSnapshot, read, require


MODEL = "parsing-revalidated-managed-observations-v1"


class ParsingReuse:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        reader_path = self.root / "scripts/verify-native-exact-phase-record.py"
        spec = spec_from_file_location("parsing_phase_reader", reader_path)
        self.reader = module_from_spec(spec)
        spec.loader.exec_module(self.reader)

    def local(self, name):
        return authority.phase_local_file(self.root, name)

    def linked(self, reference):
        path = self.local(reference["path"])
        require(self.hashes.hash(path) == reference["sha256"].upper(), "PARSING_REFERENCE_CHANGED")
        return path, read(path)

    def fixture_sources(self, fixture):
        expected = self.root / "examples/regression/expected"
        manifest = expected / f"{fixture}.sources.txt"
        if not manifest.is_file():
            return set()
        self.hashes.hash(manifest)
        return {str((self.root / line.strip()).resolve()).casefold()
                for line in manifest.read_text(encoding="utf-8-sig").splitlines()
                if line.strip()}

    def input_changes(self, pins):
        changed = {}
        for name, expected in pins.items():
            path = (self.root / name).resolve()
            digest = self.hashes.hash(path)
            if digest != expected.upper():
                changed[name] = (expected.upper(), digest)
        return changed

    def verify_managed_whole(self, original, reuse, plan, managed, changes):
        prior_path, prior = self.linked(original["wholeFixtureBatch"])
        require(prior["state"] == "passed" and prior["total"] == prior["passed"] == len(plan)
                and len(prior["results"]) == len(plan) == len(set(plan)) > 0
                and prior["phaseFixturePlan"] == plan and all(row["Success"] is True for row in prior["results"])
                and {row["Fixture"] for row in prior["results"]} == set(plan)
                and prior["compilerSha256"].upper() == managed["sha256"].upper(), "PARSING_PRIOR_BATCH")
        rows = reuse["cases"]
        require(reuse["status"] == "passed" and reuse["total"] == len(rows) == len(plan)
                and reuse["compilerSha256"].upper() == managed["sha256"].upper()
                and reuse["commonInputFingerprint"] == prior["commonInputFingerprint"]
                and {row["fixture"] for row in rows} == set(plan), "PARSING_REUSE_BATCH")
        touched = {str((self.root / name).resolve()).casefold() for name in changes}
        # A new self-host compiler can leave every managed input unchanged. In that
        # case every process must still belong to the original output directory.
        # Otherwise attribute each changed path to *all* fixtures that use it.
        affected, covered = set(), set()
        if touched:
            for fixture in plan:
                matches = self.fixture_sources(fixture) & touched
                if matches:
                    affected.add(fixture)
                    covered.update(matches)
        require(covered == touched, "PARSING_UNSCOPED_INPUT_CHANGE")
        require(type(reuse["fresh"]) is int and type(reuse["reused"]) is int
                and reuse["fresh"] == len(affected) and reuse["reused"] == len(plan) - len(affected)
                and all(row["reused"] is (row["fixture"] not in affected) for row in rows),
                "PARSING_REUSE_SCOPE")
        self.verify_fixture_processes(rows, affected, managed, prior_path.parent,
                                      prior["commonInputFingerprint"])
        return touched

    def verify_fixture_processes(self, rows, affected, managed, prior_output, common_fingerprint):
        compiler = (self.root / managed["path"]).resolve()
        require(self.hashes.hash(compiler) == managed["sha256"].upper(), "PARSING_MANAGED_COMPILER_CHANGED")
        for row in rows:
            path, process = self.linked({"path": row["process"], "sha256": row["processSha256"]})
            command = process["command"]
            fixture = row["fixture"]
            require(process["status"] == "passed" and process["exit"] == 0 and process["processesStopped"]
                    and process["finishedAtUtc"] and process["failure"] is None
                    and Path(command[command.index("-Compiler") + 1]).resolve() == compiler
                    and command[command.index("-Fixture") + 1] == fixture
                    and command[command.index("-CommonInputFingerprint") + 1] == common_fingerprint,
                    "PARSING_WHOLE_FIXTURE_PROCESS")
            output = Path(command[command.index("-OutputDirectory") + 1]).resolve()
            require(path.parent == output and ((fixture in affected) == (output != prior_output)),
                    "PARSING_WHOLE_OUTPUT_BOUNDARY")
            receipt = output / f"managed-exact-{fixture}.exe.inputs.sha256"
            self.hashes.hash(receipt)
            require(receipt.read_text(encoding="utf-8-sig").strip() == row["fingerprint"],
                    "PARSING_WHOLE_FIXTURE_FINGERPRINT")
            if fixture in affected:
                self.hashes.hash(output / "managed-batch-results.json")
                fresh = read(output / "managed-batch-results.json")
                require(fresh["state"] == "passed" and fresh["failed"] == 0
                        and fresh["compilerSha256"].upper() == managed["sha256"].upper()
                        and fresh["commonInputFingerprint"] == common_fingerprint
                        and any(r["Fixture"] == fixture and r["Success"] for r in fresh["results"]),
                        "PARSING_CHANGED_FIXTURE_NOT_RECHECKED")

    def verify_managed(self, original, contract, reuse, audit):
        authority.phase_terminal_success(original)
        require(original["mode"] == "phase-exhaustive" and original["inputStable"]
                and original["completed"] == original["total"] == len(original["cases"]) == len(contract["cases"])
                and original["decisionIds"] == contract["decisionIds"]
                and original["generationRecord"] == contract["generationRecord"],
                "PARSING_MANAGED_ORIGINAL_SCOPE")
        old_pins = original["wholeFixtureInputHashesEnd"]
        require(old_pins == original["wholeFixtureInputHashesStart"], "PARSING_MANAGED_INPUT_UNSTABLE")
        runtime = original["compilerRuntimeHashesEnd"]
        require(runtime == original["compilerRuntimeHashesStart"] and not self.input_changes(runtime),
                "PARSING_MANAGED_RUNTIME_CHANGED")
        changes = self.input_changes(old_pins)
        audited_changes = {row["input"]: (row["previousSha256"], row["currentSha256"])
                           for row in audit["aggregateOnlyChangedInput"]}
        require(changes == audited_changes, "PARSING_UNVERIFIED_INPUT_CHANGE")
        compiler = contract["compilerBinaries"]["managed"]
        require(original["compilerBinaries"] == {"managed": compiler}, "PARSING_MANAGED_COMPILER")
        touched = self.verify_managed_whole(original, reuse, contract["wholeFixturePlan"], compiler, changes)
        for case, row in zip(contract["cases"], original["cases"]):
            require(all(case[key] == row[key] for key in ("id", "fixture", "decisionIds"))
                    and set(case["expectedStages"]) == set(row["outcomes"]["managed"]),
                    "PARSING_MANAGED_CASE_SCOPE")
            authority.phase_terminal_success(row)
            compiled = None
            stages = row["outcomes"]["managed"]
            for stage in ("compile", "run", "grammar"):
                if stage not in stages:
                    continue
                ref = stages[stage]
                _, result = self.linked(ref)
                _, process = self.linked(result["processRecord"])
                compiled = self.verify_outcome(case, stage, result, process, compiler, old_pins,
                                               runtime, changes, touched, compiled)

    def verify_outcome(self, case, stage, outcome, process, compiler, old_pins,
                       runtime, changes, touched, compiled):
        require(outcome["status"] == "passed" and outcome["compilerSide"] == "managed"
                and outcome["stage"] == stage and outcome["compilerBinary"]["path"] == compiler["path"]
                and outcome["compilerBinary"]["sha256"].upper() == compiler["sha256"].upper()
                and outcome["inputHashesStart"] == outcome["inputHashesEnd"]
                and outcome["compilerRuntimeHashesStart"] == outcome["compilerRuntimeHashesEnd"] == runtime
                and all(outcome["inputHashesEnd"].get(name) == v for name, v in old_pins.items())
                and self.input_changes(outcome["inputHashesEnd"]) == changes, "PARSING_MANAGED_OUTCOME_INPUTS")
        oracle = authority.expected_stage_outcome(case["expectedStages"], stage, "managed")
        self.reader.oracle(oracle, outcome, process)
        streams = {}
        for stream in ("stdout", "stderr"):
            reference = outcome[stream + "Record"]
            path = self.local(reference["path"])
            require(self.hashes.hash(path) == reference["sha256"].upper()
                    and path == Path(process[stream + "Path"]).resolve()
                    and path.read_bytes().decode("utf-8") == outcome["actual" + stream.title()],
                    "PARSING_MANAGED_RAW_STREAM")
            streams[stream] = path
        command = process["command"]
        paths = {str(Path(arg).resolve()).casefold() for arg in command if Path(arg).is_absolute()}
        require(not (paths & touched), "PARSING_MANAGED_CASE_INPUT_CHANGED")
        if stage == "compile":
            require(command[2] == "build" and Path(command[1]).resolve() == (self.root / compiler["path"]).resolve()
                    and str(self.local(case["fixture"]["path"])).casefold() in paths, "PARSING_MANAGED_COMPILE_COMMAND")
            if oracle["exitCode"] == 0:
                compiled = outcome["outputBinary"]
                product = self.local(compiled["path"])
                require(self.hashes.hash(product) == compiled["sha256"].upper()
                        and command.count("-o") == 1
                        and Path(command[command.index("-o") + 1]).resolve() == product,
                        "PARSING_MANAGED_PRODUCT")
                if "stdoutPolicy" in oracle:
                    rendered = authority.validate_build_stdout(streams["stdout"].read_bytes(), product, "managed")
                    require(rendered["semanticStdout"] == oracle["stdout"], "PARSING_MANAGED_BUILD_STDOUT")
            else:
                require("outputBinary" not in outcome, "PARSING_MANAGED_NEGATIVE_PRODUCT")
        elif stage == "run":
            require(compiled and outcome["executableBinary"] == compiled
                    and Path(command[0]).resolve() == self.local(compiled["path"]), "PARSING_MANAGED_RUN_COMMAND")
        else:
            grammar = case["grammarCommand"]
            require(command[2:4] == ["grammar", "build"]
                    and Path(command[1]).resolve() == (self.root / compiler["path"]).resolve()
                    and Path(command[4]).resolve() == self.local(grammar["lexer"]["path"])
                    and Path(command[5]).resolve() == self.local(grammar["grammar"]["path"])
                    and "outputBinary" not in outcome, "PARSING_MANAGED_GRAMMAR_COMMAND")
        return compiled

    def verify_native(self, contract_path, original_path, original):
        runner = self.root / "scripts/verify-native-exact-phase-record.ps1"
        self.hashes.hash(runner)
        checked = subprocess.run(
            ["pwsh", "-NoProfile", "-File", str(runner), "-Contract", str(contract_path),
             "-CompilerSide", "selfhost", "-LiveInputsOnly"], cwd=self.root, capture_output=True,
            encoding="utf-8", timeout=180,
        )
        require(checked.returncode == 0, "PARSING_NATIVE_READER: " + checked.stderr.strip())
        result = json.loads(checked.stdout)
        require(result["status"] == "verified-read-only" and result["side"] == "selfhost"
                and result["completed"] == result["total"] == original["total"]
                and Path(result["record"]).resolve() == original_path
                and result["recordSha256"].upper() == self.hashes.hash(original_path),
                "PARSING_NATIVE_RECORD_CHANGED")


def same_contract(native, paired):
    """PowerShell and Python can spell the same SHA-256 digest in different cases."""
    normalize = authority.normalize_phase_digest_fields
    return normalize(native) == normalize(paired)


def validate_canonical(root, inventory, managed, paired):
    check = ParsingReuse(root)
    require(managed["phase"] == paired["phase"] == "parsing", "PARSING_PHASE_ONLY")
    for proof in (managed, paired):
        authority.phase_terminal_success(proof)
        require(proof["status"] == "passed" and proof["mode"] == "phase-exhaustive"
                and proof["inputStable"], "PARSING_COMPOSED_PROOF_INCOMPLETE")
    contract_path, contract = check.linked(paired["executionInputs"]["contract"])
    _, original = check.linked(managed["managedOrigin"])
    _, reuse = check.linked(managed["managedWholeFixtureReuse"])
    _, audit = check.linked(managed["managedReuseAudit"])
    native_path, native = check.linked(paired["nativeOrigin"])
    _, origin_contract = check.linked(original["executionInputs"]["contract"])
    require(same_contract(native["executionInputs"]["contract"], paired["executionInputs"]["contract"])
            and paired["compilerBinaries"] == contract["compilerBinaries"]
            and contract["decisionIds"] == inventory["requiredDecisionIds"]
            and all(origin_contract[key] == contract[key]
                    for key in ("phase", "cases", "decisionIds", "generationRecord", "wholeFixturePlan"))
            and len(contract["wholeFixturePlan"]) == len(set(contract["wholeFixturePlan"])) == 405,
            "PARSING_CURRENT_CONTRACT")
    require(all(paired[key] == managed[key] for key in
                ("managedOrigin", "managedWholeFixtureReuse", "managedReuseAudit", "executionInputs")),
            "PARSING_MANAGED_PAIR_CHANGED")
    for key, reference in (("originalPhaseRecord", managed["managedOrigin"]),
                           ("managedWholeCaseQualification", managed["managedWholeFixtureReuse"]),
                           ("currentNativeContract", paired["executionInputs"]["contract"])):
        require(check.local(audit[key]["path"]) == check.local(reference["path"])
                and audit[key]["sha256"].upper() == reference["sha256"].upper(), "PARSING_MANAGED_AUDIT_LINK")
    check.verify_managed(original, contract, reuse, audit)
    check.verify_native(contract_path, native_path, native)
    rows = [
        {**a, "compilerBinaries": contract["compilerBinaries"],
         "outcomes": a["outcomes"] | b["outcomes"]}
        for a, b in zip(original["cases"], native["cases"])
    ]
    require(managed["cases"] == original["cases"] and paired["cases"] == rows
            and managed["completed"] == managed["total"] == paired["completed"] == paired["total"] == len(rows)
            and managed["sourceHashesStart"] == original["sourceHashesStart"]
            and paired["sourceHashesStart"] == (original["sourceHashesStart"] | native["sourceHashesStart"]),
            "PARSING_COMPOSED_CASES")
    check.hashes.finish()
    return True
