"""Focused file-backed controls for structural phase promotion; no compiler build."""

import copy
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from completed_artifact_plan import RETAINED_OUTPUT


SPEC = importlib.util.spec_from_file_location(
    "structural_detail", Path(__file__).with_name("verify-structural-parity-detail.py"))
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
UNIT_ONLY = False


def load_tests(loader, tests, pattern):
    """Keep the default full suite; explicitly select cheap controls when requested."""
    if not UNIT_ONLY:
        return tests
    def unit_cases(suite):
        for test in suite:
            if isinstance(test, unittest.TestSuite):
                yield from unit_cases(test)
            elif not test.id().endswith('.PhaseClosureTests.test_repository_declared_phase_closure_is_reproducible'):
                yield test
    return unittest.TestSuite(unit_cases(tests))


class PhaseClosureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sources = {"managed": "src/Sollang.Compiler/Parsing/Parser.cs",
                        "selfhost": "selfhost/syntax/parser.slg"}
        for side, path in self.sources.items():
            self.write(path, "source " + side)
        self.side_sources = {}
        for side, scopes in MODULE.PHASE_SCOPES["parsing"].items():
            paths = [self.sources[side]]
            for scope in scopes:
                path = scope if scope.endswith((".cs", ".slg")) else scope + "/InventorySource" + (".cs" if side == "managed" else ".slg")
                self.write(path, "canonical source " + path)
                paths.append(path)
            self.side_sources[side] = sorted(set(paths))
        self.hashes = {path: MODULE.file_hash(self.root / path)
                       for paths in self.side_sources.values() for path in paths}
        for path in MODULE.PARSING_SHARED_DEPENDENCIES:
            if not (self.root / path).exists():
                self.write(path, "canonical dependency " + path)
        import hashlib
        lexer = (self.root / "syntax/sollang.lexer").read_text()
        grammar = (self.root / "syntax/sollang.grammar").read_text()
        stamp = hashlib.sha256((lexer + "\n---grammar---\n" + grammar).encode()).hexdigest()
        self.write("syntax/generated/sollang_grammar.slg", "# Source SHA-256: " + stamp + "\n")
        self.shared_hashes = {path: MODULE.file_hash(self.root / path) for path in MODULE.PARSING_SHARED_DEPENDENCIES}
        generation_inputs = {path: self.shared_hashes[path] for path in
                             ["syntax/sollang.lexer", "syntax/sollang.grammar", *MODULE.PARSING_PRODUCERS]}
        outputs = []
        for index, (path, producer) in enumerate(MODULE.PARSING_DERIVED.items()):
            reproduced = "reproduced/" + str(index) + ".generated"
            self.write(reproduced, (self.root / path).read_text())
            outputs.append({"path": path, "sha256": self.shared_hashes[path], "producerPath": producer,
                            "reproducedFile": self.link(reproduced), "execution": {
                                "status": "passed", "exitCode": 0, "failureIds": [], "orphanProcessIds": [],
                                "canceled": False, "inputStable": True, "inputHashesStart": generation_inputs,
                                "inputHashesEnd": generation_inputs, "producerPath": producer,
                                "producerSha256": self.shared_hashes[producer], "producedFile": self.link(reproduced)}})
        self.write_record("records/generation.json", {"phase": "parsing", "status": "passed",
            "exitCode": 0, "failureIds": [], "orphanProcessIds": [], "canceled": False,
            "method": "current-producer-reproduction", "completed": 3, "total": 3,
            "inputStable": True, "inputHashesStart": generation_inputs, "inputHashesEnd": generation_inputs,
            "producerHashes": {path: self.shared_hashes[path] for path in MODULE.PARSING_PRODUCERS}, "outputs": outputs})
        decisions = [{"id": "parse-boundary", "status": "complete",
                      "structure": "declaration dispatch", "branches": "header success and failure",
                      "logic": "commit before expression fallback", "diagnostics": "exact location and text",
                      "managedSources": self.side_sources["managed"],
                      "selfhostSources": self.side_sources["selfhost"]}]
        self.binaries = {}
        for side in self.sources:
            binary = "build/" + side + ".bin"
            self.write(binary, "compiled " + side)
            value = {"path": binary, "sha256": MODULE.file_hash(self.root / binary)}
            build_path = "records/" + side + "-build.json"
            hashes = {**{path: self.hashes[path] for path in self.side_sources[side]}, **self.shared_hashes}
            self.write_record(build_path, {"phase": "parsing", "status": "passed",
                "exitCode": 0, "failureIds": [], "orphanProcessIds": [], "canceled": False,
                "completed": 1, "total": 1,
                "generationRecord": self.link("records/generation.json"),
                "inputStable": True, "compilerSide": side, "sourceHashesStart": hashes,
                "sourceHashesEnd": hashes, "binary": value})
            self.binaries[side] = {**value, "buildRecord": build_path,
                                   "buildRecordSha256": MODULE.file_hash(self.root / build_path)}
        managed_hashes = {**{path: self.hashes[path] for path in self.side_sources["managed"]}, **self.shared_hashes}
        self.write("runner.py", "controlled runner")
        expected_cases = []
        for case_id in ("positive-header", "negative-header"):
            fixture = "fixtures/" + case_id + ".slg"
            self.write(fixture, "fixture " + case_id)
            expected_stages = {"compile": {"exitCode": 0 if case_id == "positive-header" else 1,
                "stdout": "", "stderr": "" if case_id == "positive-header" else "invalid header\n"}}
            if case_id == "positive-header":
                expected_stages["run"] = {"exitCode": 0, "stdout": "ok\n", "stderr": ""}
            expected_cases.append({"id": case_id, "decisionIds": ["parse-boundary"],
                                   "fixture": self.link(fixture), "expectedStages": expected_stages})
        self.write_record("contract.json", {"schemaVersion": 1, "phase": "parsing",
                          "decisionIds": ["parse-boundary"], "cases": expected_cases})
        execution_inputs = {"runner": self.link("runner.py"), "contract": self.link("contract.json")}
        base = {"phase": "parsing", "status": "passed", "inputStable": True,
                "generationRecord": self.link("records/generation.json"),
                "executionInputs": execution_inputs,
                "exitCode": 0, "failureIds": [], "orphanProcessIds": [], "canceled": False,
                "decisionIds": ["parse-boundary"], "completed": 2, "total": 2}
        def cases(binaries):
            values = []
            for expected_case in expected_cases:
                case_id = expected_case["id"]
                fixture = "fixtures/" + case_id + ".slg"
                self.write(fixture, "fixture " + case_id)
                fixture_ref = self.link(fixture)
                inputs = {fixture: fixture_ref["sha256"], **{
                    ref["path"]: ref["sha256"] for ref in execution_inputs.values()}}
                outcomes = {}
                for side, binary in binaries.items():
                    stages = ["compile", "run"] if case_id == "positive-header" else ["compile"]
                    outcomes[side] = {}
                    output_binary = None
                    if "run" in stages:
                        output_path = f"build/{case_id}-{side}.exe"
                        self.write(output_path, "compiled fixture " + side)
                        output_binary = self.link(output_path)
                    for stage in stages:
                        path = f"records/{case_id}-{side}-{stage}.json"
                        exit_code = 1 if case_id == "negative-header" else 0
                        outcome = {"status": "passed", "compilerSide": side, "stage": stage,
                            "actualStdout": expected_case["expectedStages"][stage]["stdout"],
                            "actualStderr": expected_case["expectedStages"][stage]["stderr"],
                            "exitCode": exit_code, "expectedExitCode": exit_code, "failureIds": [],
                            "orphanProcessIds": [], "canceled": False,
                            "compilerBinary": {"path": binary["path"], "sha256": binary["sha256"]},
                            "inputHashesStart": dict(inputs), "inputHashesEnd": dict(inputs)}
                        if output_binary:
                            outcome["outputBinary" if stage == "compile" else "executableBinary"] = output_binary
                            if stage == "run":
                                for field in ("inputHashesStart", "inputHashesEnd"):
                                    outcome[field][output_binary["path"]] = output_binary["sha256"]
                        self.write_record(path, outcome)
                        outcomes[side][stage] = self.link(path)
                values.append({"id": case_id, "status": "passed", "exitCode": 0,
                     "failureIds": [], "orphanProcessIds": [], "canceled": False,
                     "decisionIds": ["parse-boundary"], "compilerBinaries": binaries,
                     "outcomes": outcomes, "fixture": fixture_ref})
            return values
        self.write_record("records/managed.json", {**base,
            "cases": cases({"managed": self.binaries["managed"]}),
            "sourceHashesStart": managed_hashes, "sourceHashesEnd": managed_hashes,
            "compilerBinaries": {"managed": self.binaries["managed"]}})
        self.write_record("records/comparison.json", {"phase": "parsing", "status": "compared",
            "sharedDependencyHashes": self.shared_hashes, "generationRecord": self.link("records/generation.json"),
            "sourceHashes": self.hashes, "decisions": decisions,
            "managedFirstRecord": self.link("records/managed.json")})
        self.write_record("records/paired.json", {**base, "mode": "phase-exhaustive",
            "cases": cases(self.binaries),
            "sourceHashesStart": {**self.hashes, **self.shared_hashes}, "sourceHashesEnd": {**self.hashes, **self.shared_hashes},
            "compilerBinaries": self.binaries,
            "sourceComparisonRecord": self.link("records/comparison.json")})
        requirements = {"decisionFields": ["structure", "branches", "logic", "diagnostics"],
                        "compiledProofMode": "phase-exhaustive",
                        "sourceExtensions": {"managed": ".cs", "selfhost": ".slg"}}
        self.detail = {"schemaVersion": 2, "promotionRequirements": requirements,
            "phaseClosure": {"completed": 1, "total": 7, "status": "partial"},
            "phaseProgress": [{"phase": "parsing", "status": "complete", "decisionInventory": {
                "status": "reviewed", "sourceScopes": copy.deepcopy(MODULE.PHASE_SCOPES["parsing"]),
                "sharedDependencies": MODULE.PARSING_SHARED_DEPENDENCIES[:], "generationRecord": "records/generation.json",
                "requiredDecisionIds": ["parse-boundary"], "decisions": decisions,
                "managedFirstRecord": "records/managed.json",
                "sourceComparisonRecord": "records/comparison.json", "pairedRecord": "records/paired.json"}}]}
        self.phases = [{"phase": "parsing", "aligned": "complete"}]
        for phase in list(MODULE.PHASE_SCOPES)[1:]:
            self.detail["phaseProgress"].append({"phase": phase, "status": "partial",
                "decisionInventory": {"status": "pending", "sourceScopes": MODULE.PHASE_SCOPES[phase],
                                      "requiredDecisionIds": [], "decisions": []}})
            self.phases.append({"phase": phase, "aligned": "partial-behavior"})

    def test_changed_source_rejects_before_expensive_scope_traversal(self):
        self.write(self.sources["selfhost"], "changed source")
        with patch.object(MODULE, "preflight_phase_record_inputs") as expensive:
            self.rejects("source comparison is stale")
        expensive.assert_not_called()

    def test_missing_source_rejects_before_expensive_scope_traversal(self):
        (self.root / self.sources["selfhost"]).unlink()
        with patch.object(MODULE, "preflight_phase_record_inputs") as expensive:
            self.rejects("missing file")
        expensive.assert_not_called()

    def test_current_source_cannot_skip_mandatory_scope_traversal(self):
        with patch.object(MODULE, "preflight_phase_record_inputs",
                          side_effect=MODULE.PhaseClosureError("mandatory scope traversal")) as expensive:
            self.rejects("mandatory scope traversal")
        expensive.assert_called_once()

    def test_comparison_hash_rejects_before_expensive_scope_traversal(self):
        self.change_record("records/comparison.json", sourceHashes={
            **self.hashes, self.sources["selfhost"]: "0" * 64})
        with patch.object(MODULE, "preflight_phase_record_inputs") as expensive:
            self.rejects("source comparison is stale")
        expensive.assert_not_called()

    def test_supporting_source_is_separate_from_owned_inventory(self):
        source = "src/Sollang.Compiler/CodeGen/Dependency.cs"
        self.write(source, "cross-phase dependency")
        decision = {"supportingSources": [source]}
        self.assertEqual(MODULE.supporting_decision_sources(
            decision, "managed", set(self.side_sources["managed"]), self.root, "parsing"), {source})
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "outside scope"):
            MODULE.validate_decision_source_scope([source], set(self.side_sources["managed"]))

    def test_supporting_source_cannot_hide_owned_source(self):
        source = self.sources["managed"]
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "cannot be reclassified"):
            MODULE.supporting_decision_sources({"supportingSources": [source]},
                "managed", set(self.side_sources["managed"]), self.root, "parsing")

    def test_supporting_source_rejects_wrong_side_and_path_escape(self):
        for source in ["selfhost/incorrect.cs", "../outside.cs",
                       "src/Sollang.Compiler/Parsing/../Parsing/Parser.cs"]:
            with self.subTest(source=source), self.assertRaises(MODULE.PhaseClosureError):
                MODULE.supporting_decision_sources({"supportingSources": [source]},
                    "managed", set(), self.root, "parsing")

    def test_supporting_source_rejects_duplicate_or_unknown_side(self):
        source = "src/Sollang.Compiler/CodeGen/Dependency.cs"
        self.write(source, "cross-phase dependency")
        for supporting in [[source, source], {"other": [source]}]:
            with self.subTest(supporting=supporting), self.assertRaises(MODULE.PhaseClosureError):
                MODULE.supporting_decision_sources({"supportingSources": supporting},
                    "managed", set(), self.root, "parsing")

    def test_phase_proof_must_include_supporting_source_hash(self):
        source = "src/Sollang.Compiler/CodeGen/Dependency.cs"
        self.write(source, "cross-phase dependency")
        decision = self.detail["phaseProgress"][0]["decisionInventory"]["decisions"][0]
        decision["supportingSources"] = [source]
        self.rejects("source comparison is stale")

    def test_compiled_proof_must_include_supporting_source_hash(self):
        source = "src/Sollang.Compiler/CodeGen/Dependency.cs"
        self.write(source, "cross-phase dependency")
        decisions = self.detail["phaseProgress"][0]["decisionInventory"]["decisions"]
        decisions[0]["supportingSources"] = [source]
        self.change_record("records/comparison.json", decisions=decisions,
                           sourceHashes={**self.hashes, source: MODULE.file_hash(self.root / source)})
        self.change_record("records/paired.json",
                           sourceComparisonRecord=self.link("records/comparison.json"))
        self.rejects("compiled proof does not cover current sources")

    def write(self, path, value):
        destination = self.root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(value, encoding="utf-8")

    def write_record(self, path, value):
        self.write(path, json.dumps(value, indent=2))

    def link(self, path):
        return {"path": path, "sha256": MODULE.file_hash(self.root / path)}

    def change_record(self, path, **changes):
        value = json.loads((self.root / path).read_text(encoding="utf-8"))
        value.update(changes)
        self.write_record(path, value)

    def validate(self):
        return MODULE.validate_phase_closure(self.detail, self.phases, self.root)

    def rejects(self, message):
        with self.assertRaisesRegex(MODULE.PhaseClosureError, message):
            self.validate()

    def install_side_oracles(self):
        contract = json.loads((self.root / "contract.json").read_text())
        for case in contract["cases"]:
            shared = case["expectedStages"]["compile"]
            case["expectedStages"]["compile"] = {"compilerSides": {
                side: {**shared, "stdout": "compiled " + side + "\n"}
                for side in ("managed", "selfhost")}}
        self.write_record("contract.json", contract)
        self.refresh_execution_links(update_actual=True)

    def install_build_telemetry(self, diagnostic=""):
        from verification_build_stdout import POLICY, validate_build_stdout
        helper = "scripts/verification_build_stdout.py"
        self.write(helper, Path(__file__).with_name("verification_build_stdout.py").read_text(encoding="utf-8"))
        contract = json.loads((self.root / "contract.json").read_text())
        contract["cases"][0]["expectedStages"]["compile"]["stdoutPolicy"] = "compiler-build-telemetry-with-diagnostics-v1" if diagnostic else POLICY
        contract["cases"][0]["expectedStages"]["compile"]["stderr"] = diagnostic
        self.write_record("contract.json", contract)
        for side in ("managed", "selfhost"):
            path = f"records/positive-header-{side}-compile.json"
            outcome = json.loads((self.root / path).read_text())
            binary = self.root / outcome["outputBinary"]["path"]
            cache = binary.parent / ".sollang-cache" / (binary.stem + ".windows-x64")
            if side == "managed":
                lines = [f"[frontend-cache] cold; rebuilt and published 1 sources; {cache}.sources",
                    f"[codegen-cache] cold; reused 0/1 units; {cache}.cgu",
                    f"[semantic-cache] cold; reused 0/1 functions; main rebuilt; mapped 0/1 functions, 0/1 call sites; {cache}.semantic",
                    f"[product-cache] rebuilt; linked and published; {cache}.product",
                    f"Wrote {binary} ({binary.stat().st_size:,} bytes)"]
            else:
                lines = [f"[semantic-cache] load-status 50; reused 0/1 sources; rejected 0; uncached 1; {cache}.semantic", f"Wrote {binary}"]
            raw = ("\r\n".join(lines)+"\r\n").encode()
            log = f"records/{side}-build.stdout.log"
            (self.root / log).write_bytes(raw)
            outcome["actualStdout"] = raw.decode()
            outcome["stdoutRecord"] = self.link(log)
            stderr_log = f"records/{side}-build.stderr.log"
            (self.root / stderr_log).write_bytes(diagnostic.encode("utf-8"))
            outcome["actualStderr"] = diagnostic
            outcome["stderrRecord"] = self.link(stderr_log)
            process_path = f"records/{side}-build.process.json"
            self.write_record(process_path, {"pid":1,"finishedAtUtc":"2026-10-19T00:00:00Z","exit":0,
                "failure":None,"processesStopped":True,"stdoutPath":str(self.root/log),"stderrPath":str(self.root/stderr_log),
                "command":[str(self.root/self.binaries[side]["path"]),"build",
                    str(self.root/contract["cases"][0]["fixture"]["path"]),"-o",str(binary)]})
            outcome["processRecord"] = self.link(process_path)
            outcome["stdoutComparison"] = validate_build_stdout(raw,binary,side)
            for field in ("inputHashesStart","inputHashesEnd"):
                outcome[field][helper] = self.link(helper)["sha256"]
            self.write_record(path,outcome)
        self.refresh_execution_links()

    def test_declared_build_telemetry_preserves_raw_and_passes(self):
        self.install_build_telemetry()
        self.validate()

    def test_build_telemetry_with_exact_declared_warning(self):
        self.install_build_telemetry("warning S002: declared\n")
        self.validate()

    def test_warning_policy_cannot_hide_negative_or_program_output(self):
        base = {"exitCode": 0, "stdout": "", "stderr": "warning S002: declared\n", "stdoutPolicy": "compiler-build-telemetry-with-diagnostics-v1"}
        for stage, changes in (("run", {}), ("grammar", {}), ("compile", {"exitCode": 1}), ("compile", {"stdout": "program output"})):
            with self.subTest(stage=stage, changes=changes), self.assertRaisesRegex(MODULE.PhaseClosureError, "BUILD_STDOUT_POLICY_SCOPE"):
                MODULE.expected_stage_outcome({stage: {**base, **changes}}, stage, "managed")

    def test_declared_build_warning_cannot_be_missing_or_changed(self):
        for actual in ("", "warning S002: changed\n", "warning S002: declared\nwarning S003: extra\n"):
            with self.subTest(actual=actual):
                self.install_build_telemetry("warning S002: declared\n")
                log = "records/managed-build.stderr.log"
                (self.root / log).write_bytes(actual.encode("utf-8"))
                self.change_record("records/positive-header-managed-compile.json", actualStderr=actual, stderrRecord=self.link(log))
                self.refresh_execution_links()
                self.rejects("case behavior or diagnostic differs")

    def test_build_telemetry_requires_pinned_helper(self):
        self.install_build_telemetry()
        self.write("scripts/verification_build_stdout.py", "changed")
        self.rejects("input changed|not pinned")

    def test_build_telemetry_rejects_fabricated_comparison(self):
        self.install_build_telemetry()
        self.change_record("records/positive-header-managed-compile.json", stdoutComparison={"semanticStdout":""})
        self.refresh_execution_links()
        self.rejects("comparison differs")

    def test_build_telemetry_rejects_other_product_command(self):
        self.install_build_telemetry()
        process_path = "records/managed-build.process.json"
        process = json.loads((self.root/process_path).read_text())
        process["command"][-1] = str(self.root/"build/other.exe")
        self.write_record(process_path,process)
        self.change_record("records/positive-header-managed-compile.json",processRecord=self.link(process_path))
        self.refresh_execution_links()
        self.rejects("product command differs")

    def test_build_telemetry_cannot_hide_raw_stderr(self):
        self.install_build_telemetry()
        self.write("records/managed-build.stderr.log", "warning: must not be hidden")
        self.rejects("stderr raw stream differs")

    def refresh_execution_links(self, update_actual=False):
        contract = json.loads((self.root / "contract.json").read_text())
        paired_cases = json.loads((self.root / "records/paired.json").read_text())["cases"]
        for expected in contract["cases"]:
            for side in ("managed", "selfhost"):
                for stage in expected["expectedStages"]:
                    paired_case = next(case for case in paired_cases if case["id"] == expected["id"])
                    path = paired_case["outcomes"][side][stage]["path"]
                    outcome = json.loads((self.root / path).read_text())
                    for field in ("inputHashesStart", "inputHashesEnd"):
                        outcome[field]["contract.json"] = self.link("contract.json")["sha256"]
                    if update_actual:
                        oracle = MODULE.expected_stage_outcome(expected["expectedStages"], stage, side)
                        outcome["actualStdout"], outcome["actualStderr"] = oracle["stdout"], oracle["stderr"]
                    self.write_record(path, outcome)
        for proof_path in ("records/managed.json", "records/paired.json"):
            proof = json.loads((self.root / proof_path).read_text())
            proof["executionInputs"]["contract"] = self.link("contract.json")
            for case in proof["cases"]:
                for stages in case["outcomes"].values():
                    for stage, ref in stages.items():
                        stages[stage] = self.link(ref["path"])
            self.write_record(proof_path, proof)
        comparison = json.loads((self.root / "records/comparison.json").read_text())
        comparison["managedFirstRecord"] = self.link("records/managed.json")
        self.write_record("records/comparison.json", comparison)
        paired = json.loads((self.root / "records/paired.json").read_text())
        paired["sourceComparisonRecord"] = self.link("records/comparison.json")
        self.write_record("records/paired.json", paired)

    def mutate_side_oracle(self, mutate):
        self.install_side_oracles()
        contract = json.loads((self.root / "contract.json").read_text())
        mutate(contract["cases"][0]["expectedStages"])
        self.write_record("contract.json", contract)
        self.refresh_execution_links()

    def install_grammar_rejection(self):
        """Isolated file-backed authority; never operational compiler evidence."""
        self.write("fixtures/predicate.lexer", "token End = end\n")
        contract = json.loads((self.root / "contract.json").read_text())
        case = contract["cases"][1]
        case["grammarCommand"] = {"lexer": self.link("fixtures/predicate.lexer"), "grammar": case["fixture"]}
        case["expectedStages"] = {"grammar": {"exitCode": 1, "stdout": "", "stderr": "invalid header\n"}}
        self.write_record("contract.json", contract)
        for side in ("managed", "selfhost"):
            path = f"records/negative-header-{side}.grammar.json"
            outcome = json.loads((self.root / f"records/negative-header-{side}-compile.json").read_text())
            outcome["stage"] = "grammar"
            for field in ("inputHashesStart", "inputHashesEnd"):
                outcome[field]["fixtures/predicate.lexer"] = self.link("fixtures/predicate.lexer")["sha256"]
            logs = {}
            for stream in ("stdout", "stderr"):
                log = f"records/{side}.{stream}.log"
                self.write(log, case["expectedStages"]["grammar"][stream])
                (self.root / log).write_bytes(case["expectedStages"]["grammar"][stream].encode("utf-8"))
                outcome[stream + "Record"] = self.link(log)
                logs[stream + "Path"] = str((self.root / log).resolve())
            process_path = f"records/{side}.grammar-process.json"
            output = str((self.root / path.replace(".grammar.json", ".generated.slg")).resolve())
            self.write_record(process_path, {"pid": 123, "finishedAtUtc": "test-only", "processesStopped": True,
                "failure": None, "exit": 1, **logs, "command": [str((self.root / self.binaries[side]["path"]).resolve()),
                "grammar", "build", str((self.root / "fixtures/predicate.lexer").resolve()),
                str((self.root / case["fixture"]["path"]).resolve()), "-o", output]})
            outcome["processRecord"] = self.link(process_path)
            self.write_record(path, outcome)
        for path in ("records/managed.json", "records/paired.json"):
            proof = json.loads((self.root / path).read_text())
            value = proof["cases"][1]
            for side in value["outcomes"]:
                value["outcomes"][side] = {"grammar": self.link(f"records/negative-header-{side}.grammar.json")}
            self.write_record(path, proof)
        self.refresh_execution_links()

    def test_grammar_rejection_closes_only_with_actual_command_linkage(self):
        self.install_grammar_rejection()
        self.assertEqual(self.validate(), 1)

    def test_grammar_rejection_rejects_substituted_command(self):
        self.install_grammar_rejection()
        process = json.loads((self.root / "records/managed.grammar-process.json").read_text())
        process["command"][1] = "build"
        self.write_record("records/managed.grammar-process.json", process)
        self.change_record("records/negative-header-managed.grammar.json", processRecord=self.link("records/managed.grammar-process.json"))
        self.refresh_execution_links()
        self.rejects("grammar command was substituted")

    def test_grammar_rejection_rejects_generated_output(self):
        self.install_grammar_rejection()
        self.write("records/negative-header-managed.generated.slg", "unexpected output")
        self.rejects("grammar rejection generated an output")

    def test_grammar_rejection_rejects_unpinned_lexer(self):
        self.install_grammar_rejection()
        path = "records/negative-header-managed.grammar.json"
        outcome = json.loads((self.root / path).read_text())
        for field in ("inputHashesStart", "inputHashesEnd"):
            del outcome[field]["fixtures/predicate.lexer"]
        self.write_record(path, outcome)
        self.refresh_execution_links()
        self.rejects("grammar command input not pinned")

    def test_grammar_rejection_rejects_fabricated_stdout(self):
        self.install_grammar_rejection()
        self.write("records/managed.stdout.log", "forged")
        self.change_record("records/negative-header-managed.grammar.json", stdoutRecord=self.link("records/managed.stdout.log"))
        self.refresh_execution_links()
        self.rejects("grammar command log differs from oracle")

    def test_distinct_compile_side_outputs_promote(self):
        self.install_side_oracles()
        self.validate()

    def test_wrong_compile_side_output_rejects(self):
        self.install_side_oracles()
        self.change_outcome("compile", actualStdout="compiled managed\n")
        self.rejects("behavior or diagnostic differs")

    def test_missing_compile_side_rejects_managed_first(self):
        self.mutate_side_oracle(lambda stages: stages["compile"]["compilerSides"].pop("selfhost"))
        self.rejects("both compiler side oracles required")

    def test_tampered_compile_oracle_rejects(self):
        self.mutate_side_oracle(lambda stages: stages["compile"]["compilerSides"]["managed"].update(stdout="tampered"))
        self.rejects("behavior or diagnostic differs")

    def test_swapped_compile_oracles_reject(self):
        def swap(stages):
            sides = stages["compile"]["compilerSides"]
            sides["managed"], sides["selfhost"] = sides["selfhost"], sides["managed"]
        self.mutate_side_oracle(swap)
        self.rejects("behavior or diagnostic differs")

    def test_stale_side_oracle_contract_hash_rejects(self):
        self.install_side_oracles()
        self.write("contract.json", (self.root / "contract.json").read_text() + " ")
        self.rejects("runner or contract changed")

    def test_compile_side_exits_cannot_diverge(self):
        self.mutate_side_oracle(lambda stages: stages["compile"]["compilerSides"]["selfhost"].update(exitCode=1))
        self.rejects("compiler side exits must match")

    def test_run_oracle_remains_shared(self):
        self.mutate_side_oracle(lambda stages: stages.update(run={"compilerSides": {
            side: {"exitCode": 0, "stdout": "ok\n", "stderr": ""} for side in ("managed", "selfhost")}}))
        self.rejects("compiler sides allowed only for compile")

    def test_compile_shared_and_side_fields_cannot_mix(self):
        self.mutate_side_oracle(lambda stages: stages["compile"].update(stdout=""))
        self.rejects("compiler sides allowed only for compile")

    def test_side_oracle_acceptance_contract_is_frozen(self):
        acceptance = json.loads((Path(__file__).parent / "contracts/native-exact-compile-side-oracle-acceptance.json").read_text())
        self.assertEqual(acceptance["status"], "frozen-before-implementation")
        self.assertEqual({case["id"] for case in acceptance["cases"]}, {
            "distinct-positive", "legacy-shared", "wrong-side", "missing-side",
            "tampered-oracle", "swapped-oracles", "stale-contract-hash", "unequal-exits",
            "side-specific-run", "mixed-shared-and-sided"})

    def retire_fixture_output(self, parent="artifacts"):
        import completed_artifact_plan as lifecycle
        old_path = "build/positive-header-selfhost.exe"
        new_path = parent + "/phase-fixture/probe.exe"
        self.write(new_path, (self.root / old_path).read_text())
        binary = self.link(new_path)
        output = self.root / parent / "phase-fixture"
        self.write(parent + "/input.slg", "fixture input")
        self.write_record(parent + "/phase-fixture/result.json", {
            "status": "passed", "completed": 1, "total": 1, "inputsStable": True,
            "inputHashes": {str(self.root / name): MODULE.file_hash(self.root / name)
                            for name in ("contract.json", parent + "/input.slg")},
            "processesStopped": True, "cases": [{"id": "fixture", "status": "passed",
                "passed": True, "buildExit": 0, "runExit": 0}],
            "generatedOutputHashes": {str(self.root / new_path): binary["sha256"]}})
        # A cleanup below RETAINED_OUTPUT was made in the former folder and moved with it.
        with patch.object(lifecycle, "touches_retained_output", return_value=False):
            plan = lifecycle.create_plan(self.root, self.root / parent, minimum_age_hours=0,
                                         selected_outputs={str(output)}, reusable_directories=[])
        plan_path = parent + "/phase-fixture/artifact-cleanup-plan.json"
        self.write_record(plan_path, plan)
        execution_path = plan_path + ".execution.json"
        self.write_record(execution_path, {"schemaVersion": 1, "status": "completed",
            "plannedFiles": plan["files"], "plannedDirectories": plan["directories"],
            "logicalBytes": plan["logicalBytes"], "completionDispositions": [{
                "output": str(output), "disposition": "verified-complete", "recordStatus": "passed"}]})
        cleanup = {"plan": self.link(plan_path), "execution": self.link(execution_path)}
        for stage in ("compile", "run"):
            path = f"records/positive-header-selfhost-{stage}.json"
            outcome = json.loads((self.root / path).read_text())
            outcome["outputBinary" if stage == "compile" else "executableBinary"] = binary
            outcome["artifactCleanupEvidence"] = cleanup
            for field in ("inputHashesStart", "inputHashesEnd"):
                outcome[field].pop(old_path, None)
                if stage == "run": outcome[field][new_path] = binary["sha256"]
            self.write_record(path, outcome)
        self.refresh_execution_links()
        (self.root / new_path).unlink()
        return binary, cleanup

    def test_verified_cleaned_fixture_output_keeps_execution_proof(self):
        self.retire_fixture_output()
        self.assertEqual(self.validate(), 1)

    def test_missing_fixture_output_without_cleanup_is_rejected(self):
        (self.root / "build/positive-header-selfhost.exe").unlink()
        with self.assertRaises((MODULE.PhaseClosureError, FileNotFoundError)):
            self.validate()

    def test_failed_cleanup_execution_cannot_prove_missing_output(self):
        binary, cleanup = self.retire_fixture_output()
        self.change_record(cleanup["execution"]["path"], status="failed")
        cleanup["execution"] = self.link(cleanup["execution"]["path"])
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "execution incomplete"):
            MODULE.validate_fixture_binary(self.root, binary, cleanup)

    def test_cleanup_recorded_in_a_former_output_folder_is_read_back(self):
        binary, cleanup = self.retire_fixture_output(RETAINED_OUTPUT)
        record = RETAINED_OUTPUT + "/phase-fixture/result.json"
        original = MODULE.file_hash(self.root / record).lower()
        for name in (record, cleanup["plan"]["path"], cleanup["execution"]["path"]):
            text = (self.root / name).read_text().replace(json.dumps(str(self.root / RETAINED_OUTPUT))[1:-1],
                                                          json.dumps("L:\\Artifacts\\Sollang")[1:-1])
            self.write(name, text.replace(original, MODULE.file_hash(self.root / record).lower()))
        cleanup = {kind: self.link(value["path"]) for kind, value in cleanup.items()}
        former = dict(binary, path="L:/Artifacts/Sollang/phase-fixture/probe.exe")
        MODULE.validate_fixture_binary(self.root, former, cleanup)
        self.write(RETAINED_OUTPUT + "/input.slg", "changed input")
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "ARTIFACT_CURRENT_INPUT_CHANGED"):
            MODULE.validate_fixture_binary(self.root, former, cleanup)

    def test_cleanup_under_an_earlier_policy_can_only_be_read_back(self):
        import completed_artifact_plan as lifecycle
        binary, cleanup = self.retire_fixture_output()
        policy = "scripts/contracts/artifact-lifecycle.json"
        earlier = "artifacts/verification/snapshots/earlier/artifact-lifecycle.json"
        self.write(policy, "present policy")
        self.write(earlier, "earlier policy")
        self.write_record("artifacts/verification/snapshots/readonly-consumer-origins.json", {
            "schemaVersion": 1, "tools": {**{name: [] for name in MODULE.READONLY_CONSUMERS},
                                          policy: [self.link(earlier)]}})
        execution = json.loads((self.root / cleanup["execution"]["path"]).read_text())

        def recorded(digest):
            self.change_record(cleanup["plan"]["path"], policySha256=digest.lower(),
                               protectedCompilerDirectories=["L:\\Artifacts\\Sollang\\compiler"])
            cleanup["plan"] = self.link(cleanup["plan"]["path"])
            return lifecycle.read_record(self.root / cleanup["plan"]["path"], self.root)

        plan = recorded(self.link(earlier)["sha256"])
        MODULE.validate_fixture_binary(self.root, binary, cleanup)
        with self.assertRaisesRegex(ValueError, "ARTIFACT_POLICY_CHANGED"):
            lifecycle.validate_plan(plan)
        target = Path(plan["targets"][0]["path"])
        target.write_bytes(b"remaining target")
        with self.assertRaisesRegex(ValueError, "REQUIRES_COMPLETED_CLEANUP"):
            lifecycle.validate_plan(plan, completed_execution=execution)
        target.unlink()
        recorded("0" * 64)
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "ARTIFACT_POLICY_CHANGED"):
            MODULE.validate_fixture_binary(self.root, binary, cleanup)

    def test_cleanup_target_hash_cannot_replace_executed_identity(self):
        binary, cleanup = self.retire_fixture_output()
        plan_path = cleanup["plan"]["path"]
        plan = json.loads((self.root / plan_path).read_text())
        plan["targets"][0]["sha256"] = "0" * 64
        self.write_record(plan_path, plan)
        cleanup["plan"] = self.link(plan_path)
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "differs from cleanup target"):
            MODULE.validate_fixture_binary(self.root, binary, cleanup)

    def test_cleanup_cannot_admit_failed_owner_record(self):
        binary, cleanup = self.retire_fixture_output()
        self.change_record("artifacts/phase-fixture/result.json", status="failed")
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "cleanup plan invalid"):
            MODULE.validate_fixture_binary(self.root, binary, cleanup)

    def test_cleanup_cannot_hide_missing_execution_source_input(self):
        self.retire_fixture_output()
        (self.root / "runner.py").unlink()
        with self.assertRaises(MODULE.PhaseClosureError):
            self.validate()

    def test_recreated_changed_binary_cannot_use_old_cleanup(self):
        binary, cleanup = self.retire_fixture_output()
        self.write(binary["path"], "different binary")
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "binary changed"):
            MODULE.validate_fixture_binary(self.root, binary, cleanup)

    def test_cleanup_evidence_path_escape_is_rejected(self):
        binary, cleanup = self.retire_fixture_output()
        cleanup["execution"]["path"] = "../outside.json"
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "linkage changed"):
            MODULE.validate_fixture_binary(self.root, binary, cleanup)

    def test_current_compiled_phase_promotes(self):
        self.assertEqual(self.validate(), 1)

    def test_empty_inventory_cannot_fake_complete(self):
        inventory = self.detail["phaseProgress"][0]["decisionInventory"]
        inventory.update(status="pending", decisions=[], requiredDecisionIds=[])
        self.rejects("no reviewed decision inventory")

    def test_source_drift_rejects_historical_proof(self):
        self.write(self.sources["selfhost"], "new source")
        self.rejects("comparison is stale")

    def test_binary_drift_rejects_historical_proof(self):
        self.write(self.binaries["selfhost"]["path"], "different binary")
        self.rejects("binary changed")

    def test_failed_paired_proof_rejects(self):
        self.change_record("records/paired.json", status="failed")
        self.rejects("status/phase mismatch")

    def test_unstable_proof_rejects(self):
        self.change_record("records/paired.json", inputStable=False)
        self.rejects("unstable or canceled")

    def test_focused_proof_cannot_close_phase(self):
        self.change_record("records/paired.json", mode="focused")
        self.rejects("focused proof cannot close")

    def test_incomplete_compiled_cases_reject(self):
        self.change_record("records/paired.json", completed=1)
        self.rejects("incomplete compiled proof")

    def test_unreviewed_source_file_rejects(self):
        self.write("selfhost/syntax/other.slg", "unreviewed source")
        self.rejects("unreviewed selfhost sources")

    def test_source_scope_cannot_be_narrowed(self):
        self.detail["phaseProgress"][0]["decisionInventory"]["sourceScopes"]["managed"] = [self.sources["managed"]]
        self.rejects("scope cannot be narrowed")

    def test_missing_diagnostic_decision_rejects(self):
        del self.detail["phaseProgress"][0]["decisionInventory"]["decisions"][0]["diagnostics"]
        self.rejects("missing decision comparison: diagnostics")

    def test_missing_required_decision_rejects(self):
        self.detail["phaseProgress"][0]["decisionInventory"]["requiredDecisionIds"].append("missing")
        self.rejects("required decision inventory differs")

    def test_build_source_linkage_rejects(self):
        self.change_record("records/selfhost-build.json", sourceHashesEnd={})
        self.rejects("not built from current phase sources")

    def test_tested_binary_must_be_build_output(self):
        self.change_record("records/selfhost-build.json", binary={"path": "wrong.bin", "sha256": "0" * 64})
        self.rejects("build output and tested compiler differ")

    def test_proof_source_linkage_rejects(self):
        self.change_record("records/paired.json", sourceHashesEnd={})
        self.rejects("does not cover current sources")

    def test_proof_record_linkage_rejects(self):
        self.change_record("records/paired.json", sourceComparisonRecord={"path": "records/comparison.json", "sha256": "0" * 64})
        self.rejects("record linkage mismatch")

    def test_lowercase_digest_metadata_preserves_phase_proof(self):
        def lowercase(value, field=""):
            if isinstance(value, dict):
                if field.endswith(("Hashes", "HashesStart", "HashesEnd")):
                    return {key: item.lower() for key, item in value.items()}
                return {key: lowercase(item, key) for key, item in value.items()}
            if isinstance(value, list):
                return [lowercase(item) for item in value]
            if (field == "sha256" or field.endswith("Sha256")) and isinstance(value, str):
                return value.lower()
            return value

        paired = json.loads((self.root / "records/paired.json").read_text())
        for case in paired["cases"]:
            for stages in case["outcomes"].values():
                for ref in stages.values():
                    outcome = json.loads((self.root / ref["path"]).read_text())
                    self.write_record(ref["path"], lowercase(outcome))
        self.refresh_execution_links()
        paired = json.loads((self.root / "records/paired.json").read_text())
        self.write_record("records/paired.json", lowercase(paired))
        self.assertEqual(self.validate(), 1)

    def test_digest_normalization_preserves_oracle_text_and_paths(self):
        digest = "ab" * 32
        value = {"sha256": digest, "stdout": digest, "path": digest,
                 "inputHashesStart": {"source": digest}}
        self.assertEqual(MODULE.normalize_phase_digest_fields(value),
                         {"sha256": digest.upper(), "stdout": digest, "path": digest,
                          "inputHashesStart": {"source": digest.upper()}})

    def test_partial_inventory_does_not_promote(self):
        self.detail["phaseProgress"][0]["status"] = "partial"
        self.detail["phaseProgress"][0]["decisionInventory"]["status"] = "pending"
        self.phases[0]["aligned"] = "partial-behavior"
        self.detail["phaseClosure"].update(completed=0, status="all-partial")
        self.assertEqual(self.validate(), 0)

    def test_repository_declared_phase_closure_is_reproducible(self):
        detail = MODULE.read("scripts/contracts/structural-parity-detail.json")
        phases = MODULE.read(detail["phaseSource"])["phaseMapping"]
        self.assertEqual(MODULE.validate_phase_closure(detail, phases, MODULE.ROOT),
                         detail["phaseClosure"]["completed"])

    def test_cannot_drop_unfinished_phases(self):
        self.detail["phaseProgress"] = self.detail["phaseProgress"][:1]
        self.phases = self.phases[:1]
        self.detail["phaseClosure"].update(total=1, status="complete")
        self.rejects("must retain all seven phases")

    def test_contradictory_paired_exit_cannot_promote(self):
        self.change_record("records/paired.json", completed=1, total=1, cases=[], exitCode=1,
                           failureIds=["PAIR_FAILED"], mode="phase-exhaustive")
        self.rejects("execution exit code")

    def test_contradictory_build_exit_cannot_promote(self):
        for side in ("managed", "selfhost"):
            self.change_record("records/" + side + "-build.json", exitCode=1, completed=0,
                               total=1, failureIds=["BUILD_FAILED"])
        self.rejects("execution exit code")

    def test_empty_actual_cases_cannot_promote(self):
        self.change_record("records/paired.json", cases=[])
        self.rejects("case inventory differs")

    def test_failed_actual_case_cannot_promote(self):
        path = "records/paired.json"
        value = json.loads((self.root / path).read_text())
        value["cases"][0]["exitCode"] = 1
        self.write_record(path, value)
        self.rejects("execution exit code")

    def test_orphaned_actual_case_cannot_promote(self):
        path = "records/paired.json"
        value = json.loads((self.root / path).read_text())
        value["cases"][0]["orphanProcessIds"] = [123]
        self.write_record(path, value)
        self.rejects("orphaned execution")

    def test_actual_case_cannot_use_other_binary(self):
        path = "records/paired.json"
        value = json.loads((self.root / path).read_text())
        value["cases"][0]["compilerBinaries"] = {}
        self.write_record(path, value)
        self.rejects("case used another compiler")

    def test_actual_cases_must_cover_decisions(self):
        path = "records/paired.json"
        value = json.loads((self.root / path).read_text())
        value["cases"][0]["decisionIds"] = []
        self.write_record(path, value)
        self.rejects("contracted fixture or decisions")

    def test_failed_build_with_zero_exit_cannot_promote(self):
        self.change_record("records/selfhost-build.json", failureIds=["BUILD_FAILED"])
        self.rejects("failed, canceled, or orphaned")

    def test_incomplete_build_with_zero_exit_cannot_promote(self):
        self.change_record("records/selfhost-build.json", completed=0)
        self.rejects("incomplete compiler build")

    def change_outcome(self, stage, **changes):
        path = "records/positive-header-selfhost-" + stage + ".json"
        self.change_record(path, **changes)
        paired_path = "records/paired.json"
        paired = json.loads((self.root / paired_path).read_text())
        paired["cases"][0]["outcomes"]["selfhost"][stage] = self.link(path)
        self.write_record(paired_path, paired)

    def test_execution_outcome_nonzero_unexpected_exit_rejects(self):
        self.change_outcome("run", exitCode=1)
        self.rejects("execution exit differs")

    def test_execution_outcome_failure_id_rejects(self):
        self.change_outcome("run", failureIds=["RUN_FAILED"])
        self.rejects("execution failed or was canceled")

    def test_execution_outcome_other_executable_rejects(self):
        self.change_outcome("run", executableBinary={"path": "other.exe", "sha256": "0" * 64})
        self.rejects("ran another executable")

    def test_execution_outcome_missing_fixture_linkage_rejects(self):
        self.change_outcome("compile", inputHashesStart={"runner.py": MODULE.file_hash(self.root / "runner.py")},
                            inputHashesEnd={"runner.py": MODULE.file_hash(self.root / "runner.py")})
        self.rejects("lacks runner, contract, or fixture linkage")

    def test_case_execution_record_hash_drift_rejects(self):
        self.change_record("records/positive-header-selfhost-run.json", exitCode=1)
        self.rejects("execution record changed")

    def test_runner_drift_rejects(self):
        self.write("runner.py", "changed runner")
        self.rejects("runner or contract changed")

    def test_boolean_completed_is_not_case_count(self):
        self.change_record("records/paired.json", completed=True, total=1)
        self.rejects("incomplete compiled proof")

    def test_wrong_behavior_with_valid_record_hash_rejects(self):
        self.change_outcome("run", actualStdout="wrong behavior", expectedStdout="correct behavior")
        self.rejects("behavior or diagnostic differs")

    def test_wrong_diagnostic_with_valid_record_hash_rejects(self):
        self.change_outcome("compile", actualStderr="wrong diagnostic", expectedStderr="correct diagnostic")
        self.rejects("behavior or diagnostic differs")

    def test_changed_expectation_cannot_override_execution_contract(self):
        self.change_outcome("compile", exitCode=1, expectedExitCode=1)
        self.rejects("expected exit differs from execution contract")

    def test_actual_case_id_must_be_contracted(self):
        path = "records/paired.json"
        value = json.loads((self.root / path).read_text())
        value["cases"][0]["id"] = "uncontracted-case"
        self.write_record(path, value)
        self.rejects("IDs differ from execution contract")

    def test_generator_manifest_input_cannot_be_omitted(self):
        self.detail["phaseProgress"][0]["decisionInventory"]["sharedDependencies"].remove(MODULE.PARSING_PRODUCERS[0])
        self.rejects("dependency manifest cannot be narrowed")

    def test_generator_source_drift_rejects(self):
        self.write(MODULE.PARSING_PRODUCERS[0], "changed generator implementation")
        # The producer is also a declared source input and must fail before
        # runtime traversal; unchanged inputs still require generation proof.
        self.rejects("source comparison is stale")

    def test_linked_type_name_policy_is_a_generation_dependency(self):
        policy = "src/Sollang.Compiler/Shared/Policies/TypeNamePolicy.cs"
        self.assertIn(policy, MODULE.PARSING_PRODUCERS)
        self.detail["phaseProgress"][0]["decisionInventory"]["sharedDependencies"].remove(policy)
        self.rejects("dependency manifest cannot be narrowed")

    def test_linked_type_name_policy_drift_rejects_old_generation(self):
        self.write("src/Sollang.Compiler/Shared/Policies/TypeNamePolicy.cs", "changed builtin or affine field policy")
        self.rejects("current producer and grammar inputs")

    def test_shared_lexer_input_drift_rejects(self):
        self.write("syntax/sollang.lexer", "new lexer contract")
        self.rejects("current producer and grammar inputs")

    def test_derived_managed_parser_drift_rejects(self):
        self.write(list(MODULE.PARSING_DERIVED)[0], "stale generated parser")
        self.rejects("derived output or producer is stale")

    def test_derived_managed_lexer_drift_rejects(self):
        self.write(list(MODULE.PARSING_DERIVED)[1], "stale generated lexer")
        self.rejects("derived output or producer is stale")

    def test_matching_historical_grammar_stamp_is_insufficient(self):
        self.detail["phaseProgress"][0]["decisionInventory"]["generationRecord"] = None
        self.rejects("missing proof record")

    def test_producer_stamp_must_cover_current_sources(self):
        self.change_record("records/generation.json", producerHashes={})
        self.rejects("producer stamp differs")

    def test_generation_preflight_uses_the_same_complete_authority(self):
        self.assertEqual(MODULE.validate_parsing_generation(self.root, "records/generation.json"),
                         self.shared_hashes)

    def test_generation_preflight_rejects_the_three_of_six_producer_view(self):
        self.change_record("records/generation.json", producerHashes={
            path: self.shared_hashes[path] for path in MODULE.PARSING_PRODUCERS[:3]})
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "producer stamp differs"):
            MODULE.validate_parsing_generation(self.root, "records/generation.json")

    def test_generation_preflight_cannot_use_a_canonical_file_as_reproduction(self):
        value = json.loads((self.root / "records/generation.json").read_text())
        output = value["outputs"][0]
        output["reproducedFile"] = {"path": output["path"], "sha256": output["sha256"]}
        self.write_record("records/generation.json", value)
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "lacks current producer reproduction"):
            MODULE.validate_parsing_generation(self.root, "records/generation.json")

    def test_reproduction_must_match_actual_generated_file(self):
        self.write("reproduced/0.generated", "different reproduced parser")
        self.rejects("lacks current producer reproduction")

    def test_comparison_must_track_shared_dependency_hashes(self):
        self.change_record("records/comparison.json", sharedDependencyHashes={})
        self.rejects("comparison shared dependencies differ")

    def test_paired_input_map_cannot_omit_generator_dependency(self):
        path = "records/paired.json"
        value = json.loads((self.root / path).read_text())
        for field in ("sourceHashesStart", "sourceHashesEnd"):
            del value[field]["src/Sollang.Compiler.Generators/Sollang.Compiler.Generators.csproj"]
        self.write_record(path, value)
        self.rejects("does not cover current sources")

    def test_build_input_map_cannot_omit_shared_lexer(self):
        path = "records/selfhost-build.json"
        value = json.loads((self.root / path).read_text())
        for field in ("sourceHashesStart", "sourceHashesEnd"):
            del value[field]["syntax/sollang.lexer"]
        self.write_record(path, value)
        self.rejects("not built from current phase sources")

    def test_failed_generation_execution_cannot_promote(self):
        path = "records/generation.json"
        value = json.loads((self.root / path).read_text())
        value["outputs"][0]["execution"]["exitCode"] = 1
        self.write_record(path, value)
        self.rejects("execution exit code")

    def test_stale_generated_grammar_stamp_rejects_even_with_reproduction(self):
        path = "records/generation.json"
        value = json.loads((self.root / path).read_text())
        derived = "syntax/generated/sollang_grammar.slg"
        self.write(derived, "# Source SHA-256: " + "0" * 64 + "\n")
        self.write("reproduced/2.generated", (self.root / derived).read_text())
        output = value["outputs"][2]
        output["sha256"] = MODULE.file_hash(self.root / derived)
        output["reproducedFile"] = self.link("reproduced/2.generated")
        output["execution"]["producedFile"] = output["reproducedFile"]
        self.write_record(path, value)
        self.rejects("grammar input stamp is stale")

    def test_reproduction_cannot_be_an_alias_of_original_output(self):
        import os
        path = self.root / "reproduced/0.generated"
        path.unlink()
        os.link(self.root / list(MODULE.PARSING_DERIVED)[0], path)
        self.rejects("lacks current producer reproduction")


class OwnershipSourceScopeTests(unittest.TestCase):
    def test_codegen_cache_authority_and_production_consumer_are_in_scope(self):
        root = Path(__file__).resolve().parent.parent
        row = next(item for item in MODULE.read("scripts/contracts/structural-parity-detail.json")["phaseProgress"]
                   if item["phase"] == "llvm-generation")
        self.assertEqual(row["decisionInventory"]["sourceScopes"], MODULE.PHASE_SCOPES["llvm-generation"])
        decision = next(item for item in row["decisionInventory"]["decisions"]
                        if item["id"] == "llvm-generation.codegen-unit-identity-and-publication")
        if decision["status"] == "complete":
            qualification = MODULE.read(decision["currentProductionQualification"])
            self.assertEqual(qualification["status"], "focused-qualified")
            self.assertFalse(qualification["claimsGoalComplete"])
        for side, required in {
            "managed": ["src/Sollang.Compiler/Shared/Policies/CodegenCachePolicy.cs",
                        "src/Sollang.Compiler/Cli/IncrementalCodegenCache.cs",
                        "src/Sollang.Compiler/Cli/SelfHostPolicyCompiler.cs",
                        "src/Sollang.Compiler/Cli/CompilerApp.cs"],
            "selfhost": ["selfhost/llvm/generated/codegen_cache_policy.slg",
                         "tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.slg"],
        }.items():
            sources = AUDIT.phase_source_files(root, "llvm-generation", row["decisionInventory"], side,
                                               ".cs" if side == "managed" else ".slg")
            self.assertTrue(set(required).issubset(sources))
            self.assertTrue(set(required).issubset(decision[side + "Sources"]))

    def test_production_driver_scope_exception_is_exact(self):
        driver = "tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.slg"
        self.assertTrue(MODULE.source_scope_belongs_to_compiler(driver, "llvm-generation", "selfhost"))
        self.assertFalse(MODULE.source_scope_belongs_to_compiler(driver, "ownership", "selfhost"))
        self.assertFalse(MODULE.source_scope_belongs_to_compiler(driver, "llvm-generation", "managed"))
        self.assertFalse(MODULE.source_scope_belongs_to_compiler(driver.replace("sollangc", "stage2"), "llvm-generation", "selfhost"))

    def test_shared_policy_and_exporter_are_in_every_semantic_scope(self):
        required = {"src/Sollang.Compiler/Shared/Policies/BorrowedTextReturnPolicy.cs",
                    "src/Sollang.Compiler/Shared/SelfHostPolicyAttribute.cs",
                    "src/Sollang.Compiler/Cli/SelfHostPolicyCompiler.cs"}
        root = Path(__file__).resolve().parent.parent
        for phase in ("semantic-analysis", "type-commit", "ownership"):
            sources = set()
            for scope in MODULE.PHASE_SCOPES[phase]["managed"]:
                path = root / scope
                sources.update([scope] if path.is_file() else
                               (item.relative_to(root).as_posix() for item in path.rglob("*.cs")))
            with self.subTest(phase=phase):
                self.assertTrue(required.issubset(sources))
                row = next(item for item in MODULE.read("scripts/contracts/structural-parity-detail.json")["phaseProgress"]
                           if item["phase"] == phase)
                self.assertEqual(row["decisionInventory"]["sourceScopes"], MODULE.PHASE_SCOPES[phase])

    def setUp(self):
        self.root = Path(__file__).resolve().parent.parent
        self.detail = MODULE.read("scripts/contracts/structural-parity-detail.json")
        self.row = next(row for row in self.detail["phaseProgress"] if row["phase"] == "ownership")
        self.phases = MODULE.read(self.detail["phaseSource"])["phaseMapping"]

    def test_actual_partial_field_emitter_decision_is_in_authoritative_scope(self):
        inventory = self.row["decisionInventory"]
        self.assertEqual(inventory["sourceScopes"], MODULE.PHASE_SCOPES["ownership"])
        decision = next(item for item in inventory["decisions"]
                        if item["id"] == "ownership.partial-field-literal-transfer-sibling")
        sources = set()
        for scope in inventory["sourceScopes"]["selfhost"]:
            path = self.root / scope
            sources.update([scope] if path.is_file() else
                           (item.relative_to(self.root).as_posix() for item in path.rglob("*.slg")))
        MODULE.validate_decision_source_scope(decision["selfhostSources"], sources)
        self.assertTrue((self.root / decision["selfhostSources"][0]).is_file())
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "outside scope"):
            MODULE.validate_decision_source_scope(["selfhost/llvm/text/platform_io.slg"], sources)

    def test_scope_addition_does_not_promote_partial_phases(self):
        # Isolate this ownership rejection from already qualified phases. The
        # repository's actual complete phases are checked by the dedicated test.
        for row, phase in zip(self.detail["phaseProgress"], self.phases):
            row["status"] = "partial"
            phase["aligned"] = "partial-behavior"
        self.row["decisionInventory"]["status"] = "pending"
        self.detail["phaseClosure"].update(completed=0, status="all-partial")
        self.assertEqual(MODULE.validate_phase_closure(self.detail, self.phases, self.root), 0)
        self.row["status"] = "complete"
        next(row for row in self.phases if row["phase"] == "ownership")["aligned"] = "complete"
        self.row["decisionInventory"]["managedFirstRecord"] = {"status": "passed", "completed": 1, "total": 1}
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "no reviewed decision inventory"):
            MODULE.validate_phase_closure(self.detail, self.phases, self.root)


class GrammarSourceScopeTests(unittest.TestCase):
    def test_real_grammar_build_sources_use_parsing_admission(self):
        root = Path(__file__).resolve().parent.parent
        detail = MODULE.read("scripts/contracts/structural-parity-detail.json")
        row = next(row for row in detail["phaseProgress"] if row["phase"] == "parsing")
        self.assertEqual(row["decisionInventory"]["sourceScopes"], MODULE.PHASE_SCOPES["parsing"])
        for side, source in (("managed", "src/Sollang.Compiler/Cli/GrammarCompiler.cs"),
                             ("selfhost", "selfhost/cli_grammar.slg")):
            sources = set()
            for scope in row["decisionInventory"]["sourceScopes"][side]:
                path = root / scope
                extension = ".cs" if side == "managed" else ".slg"
                sources.update([scope] if path.is_file() else
                               (item.relative_to(root).as_posix() for item in path.rglob("*" + extension)))
            self.assertTrue((root / source).is_file())
            MODULE.validate_decision_source_scope([source], sources)
            with self.assertRaisesRegex(MODULE.PhaseClosureError, "outside scope"):
                MODULE.validate_decision_source_scope(["selfhost/llvm/text/platform_io.slg"], sources)
        phases = MODULE.read(detail["phaseSource"])["phaseMapping"]
        # This source-scope control need not replay the operational evidence;
        # the repository closure test separately checks every complete phase.
        row["status"] = "complete"
        phases[0]["aligned"] = "complete"
        # This control is about rejecting an unreviewed inventory, independent
        # of the current project's legitimate review progress.
        row["decisionInventory"]["status"] = "pending"
        row["decisionInventory"]["managedFirstRecord"] = {"status": "passed"}
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "no reviewed decision inventory"):
            MODULE.validate_phase_closure(detail, phases, root)


class ImplementationUnitCountTests(unittest.TestCase):
    def test_active_task_changes_do_not_change_durable_counts(self):
        progress = {"completedUnits": [{"id": "original497", "status": "complete"}],
                    "queuedUnits": [{"id": "next-unit", "status": "pending"}]}
        for task in (None, {"id": "original497", "status": "complete"},
                     {"id": "oracle-review", "status": "pending"}):
            progress["currentWork"] = task
            self.assertEqual(MODULE.known_implementation_unit_counts(progress), (1, 2))

    def test_duplicate_identity_across_completed_and_queue_is_rejected(self):
        progress = {"completedUnits": [{"id": "same", "status": "complete"}],
                    "queuedUnits": [{"id": "same", "status": "pending"}]}
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "counted twice"):
            MODULE.known_implementation_unit_counts(progress)

    def test_pending_unit_cannot_be_counted_as_complete(self):
        progress = {"completedUnits": [{"id": "pending", "status": "pending"}],
                    "queuedUnits": []}
        with self.assertRaisesRegex(MODULE.PhaseClosureError, "is incomplete"):
            MODULE.known_implementation_unit_counts(progress)


AUDIT_SPEC = importlib.util.spec_from_file_location(
    "source_connections", Path(__file__).with_name("audit-structural-source-connections.py"))
AUDIT = importlib.util.module_from_spec(AUDIT_SPEC)
AUDIT_SPEC.loader.exec_module(AUDIT)


class SourceConnectionAuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        scopes = {}
        rows = []
        for phase in MODULE.PHASE_SCOPES:
            names = {"managed": f"src/Sollang.Compiler/{phase}/Probe.cs",
                     "selfhost": f"selfhost/{phase}/probe.slg"}
            scopes[phase] = {side: [str(Path(name).parent).replace("\\", "/")]
                             for side, name in names.items()}
            for name in names.values():
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("source", encoding="utf-8")
            decision = {"id": phase + ".provider", "status": "complete",
                        **{field: field + " comparison" for field in ("structure", "branches", "logic", "diagnostics")},
                        **{side + "Sources": [name] for side, name in names.items()}}
            rows.append({"phase": phase, "status": "partial", "decisionInventory": {
                "status": "pending", "sourceScopes": copy.deepcopy(scopes[phase]),
                "requiredDecisionIds": [decision["id"]], "decisions": [decision]}})
        self.scopes = scopes
        self.detail = {"phaseProgress": rows, "promotionRequirements": {
            "sourceExtensions": {"managed": ".cs", "selfhost": ".slg"},
            "decisionFields": ["structure", "branches", "logic", "diagnostics"]}}
        self.inventory = rows[-1]["decisionInventory"]
        self.decision = self.inventory["decisions"][0]
        self.patcher = patch.object(AUDIT, "PHASE_SCOPES", scopes)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def audit(self):
        return AUDIT.audit_source_connections(self.detail, self.root)

    def test_all_connections_grant_no_phase_or_execution_credit(self):
        report = self.audit()
        self.assertEqual((report["completed"], report["total"]), (6, 6))
        self.assertEqual(report["compilerExecutions"], 0)
        self.assertFalse(report["claimsPhaseComplete"])
        self.assertFalse(report["claimsGoalComplete"])
        self.assertTrue(all(row["status"] == "partial" for row in self.detail["phaseProgress"]))

    def test_new_source_is_reported_missing_without_promoting_phase(self):
        path = self.root / self.scopes["llvm-generation"]["managed"][0] / "Missing.cs"
        path.write_text("unassociated source", encoding="utf-8")
        report = self.audit()
        self.assertEqual(report["completed"], 5)
        self.assertEqual(report["phases"][-1]["coverage"]["managed"]["missing"],
                         [path.relative_to(self.root).as_posix()])

    def test_pending_phase_cannot_hide_out_of_scope_source(self):
        self.decision["selfhostSources"] = ["selfhost/control-flow/probe.slg"]
        with self.assertRaisesRegex(AUDIT.DETAIL.PhaseClosureError, "outside scope"):
            self.audit()

    def test_scope_cannot_be_narrowed(self):
        self.inventory["sourceScopes"]["managed"] = self.decision["managedSources"]
        with self.assertRaisesRegex(AUDIT.DETAIL.PhaseClosureError, "cannot be narrowed"):
            self.audit()

    def test_duplicate_identity_is_rejected(self):
        self.inventory["decisions"].append(copy.deepcopy(self.decision))
        with self.assertRaisesRegex(AUDIT.DETAIL.PhaseClosureError, "duplicate decision identity"):
            self.audit()

    def test_missing_required_decision_is_rejected(self):
        self.inventory["requiredDecisionIds"].append("missing")
        with self.assertRaisesRegex(AUDIT.DETAIL.PhaseClosureError, "inventory differs"):
            self.audit()

    def test_missing_comparison_is_rejected(self):
        self.decision["logic"] = " "
        with self.assertRaisesRegex(AUDIT.DETAIL.PhaseClosureError, "missing decision comparison"):
            self.audit()

    def test_duplicate_source_is_rejected(self):
        self.decision["managedSources"] *= 2
        with self.assertRaisesRegex(AUDIT.DETAIL.PhaseClosureError, "duplicate decision source"):
            self.audit()


class PhaseArtifactPathTests(unittest.TestCase):
    def test_retained_binary_and_tampering(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / 'repo'
            binary = root / RETAINED_OUTPUT / 'verification' / 'compiler.exe'
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b'verified compiler')
            former = 'C:/Users/someone/AppData/Local/Sollang'
            reference = {'path': former + '/verification/compiler.exe', 'sha256': MODULE.file_hash(binary)}
            MODULE.validate_fixture_binary(root, reference)
            for path in (binary.parents[1] / 'escaped.exe', root.parent / 'escaped.exe'):
                path.write_bytes(b'verified compiler')
            for path in (former + '-other/verification/compiler.exe', former + '/../escaped.exe',
                         str(root.parent / 'escaped.exe')):
                with self.subTest(path=path), self.assertRaises(MODULE.PhaseClosureError):
                    MODULE.validate_fixture_binary(root, dict(reference, path=path))
            binary.write_bytes(b'changed')
            with self.assertRaisesRegex(MODULE.PhaseClosureError, 'binary changed'):
                MODULE.validate_fixture_binary(root, reference)


class RetiredFixtureLocationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.old = 'artifacts/scratch/retired-owner'
        self.original = self.old + '/invalid.slg'
        self.located = 'artifacts/verification/archives/retired/invalid.slg'
        target = self.root / self.located
        target.parent.mkdir(parents=True)
        target.write_bytes(b'\xff\n')
        self.entry = {'original': self.original, 'current': self.located,
                      'sha256': MODULE.file_hash(target), 'kind': 'source-fixture'}
        self.manifest = {'schemaVersion': 1, 'retiredRoots': [self.old], 'files': [self.entry]}

    def save(self):
        (self.root / 'artifacts/verification/archives/fixture-locations.json').write_text(
            json.dumps(self.manifest), encoding='utf-8')

    def test_existing_current_file_needs_no_relocation(self):
        target = self.root / 'current.slg'
        target.write_bytes(b'current')
        self.assertEqual(MODULE.phase_local_file(self.root, 'current.slg'), target)

    def test_archived_invalid_bytes_keep_original_recorded_identity(self):
        self.save()
        self.assertEqual(MODULE.phase_local_file(self.root, self.original).read_bytes(), b'\xff\n')
        self.assertEqual(MODULE.phase_path(self.root, self.original), self.root / self.original)
        self.assertFalse((self.root / self.old).exists())

    def test_diagnostic_bytes_are_not_normalized(self):
        self.entry.update(original=self.old + '/invalid.stderr.contains.txt', kind='expected-diagnostic')
        self.save()
        self.assertEqual(MODULE.phase_local_file(self.root, self.entry['original']).read_bytes(), b'\xff\n')

    def test_original_contract_and_stream_inputs_keep_exact_bytes(self):
        for suffix in ('.json', '.stdout', '.stderr'):
            with self.subTest(suffix=suffix):
                self.entry.update(original=self.old + '/input' + suffix, kind='verification-record')
                self.save()
                self.assertEqual(MODULE.phase_input_file(self.root, self.entry['original'], self.entry['sha256']).read_bytes(), b'\xff\n')
                with self.assertRaisesRegex(MODULE.PhaseClosureError, 'case execution input changed'):
                    MODULE.phase_input_file(self.root, self.entry['original'], '0' * 64)

    def test_record_kind_cannot_relocate_products_or_producers(self):
        for suffix in ('.exe', '.dll', '.ll', '.bc', '.py', '.ps1'):
            with self.subTest(suffix=suffix):
                self.entry.update(original=self.old + '/input' + suffix, kind='verification-record')
                self.save()
                with self.assertRaisesRegex(MODULE.PhaseClosureError, 'product or producer'):
                    MODULE.phase_local_file(self.root, self.entry['original'])

    def test_archive_content_drift_is_rejected(self):
        self.save()
        (self.root / self.located).write_bytes(b'changed')
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'content differs'):
            MODULE.phase_local_file(self.root, self.original)

    def test_unmapped_missing_fixture_is_rejected(self):
        self.save()
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'missing file'):
            MODULE.phase_local_file(self.root, self.old + '/unmapped.slg')

    def test_duplicate_original_identity_is_rejected(self):
        self.manifest['files'].append(dict(self.entry))
        self.save()
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'duplicate fixture'):
            MODULE.phase_local_file(self.root, self.original)

    def test_live_or_nonscratch_root_cannot_use_archive_location(self):
        for old in [self.old, 'src/retired']:
            with self.subTest(old=old):
                self.manifest['retiredRoots'] = [old]
                self.entry['original'] = old + '/invalid.slg'
                if old == self.old:
                    (self.root / old).mkdir(parents=True)
                self.save()
                with self.assertRaisesRegex(MODULE.PhaseClosureError, 'absent retired root'):
                    MODULE.phase_local_file(self.root, self.entry['original'])

    def test_products_producers_and_arbitrary_oracles_cannot_be_relocated(self):
        for name, kind in [('compiler.exe', 'source-fixture'), ('producer.py', 'source-fixture'),
                           ('expected.txt', 'expected-diagnostic')]:
            with self.subTest(name=name):
                self.entry.update(original=self.old + '/' + name, kind=kind)
                self.save()
                with self.assertRaisesRegex(MODULE.PhaseClosureError, 'product or producer'):
                    MODULE.phase_local_file(self.root, self.entry['original'])

    def test_destination_outside_archive_is_rejected(self):
        self.entry['current'] = 'current.slg'
        (self.root / 'current.slg').write_bytes(b'\xff\n')
        self.save()
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'invalid archived fixture'):
            MODULE.phase_local_file(self.root, self.original)

    def test_malformed_location_manifest_is_rejected(self):
        self.manifest.pop('files')
        self.save()
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'invalid fixture location manifest'):
            MODULE.phase_local_file(self.root, self.original)


class SealedProducerInputTests(unittest.TestCase):
    def setUp(self):
        from verification_observations import PRODUCER_TOOLS
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.name = 'scripts/verify-structural-parity-detail.py'
        self.current = self.root / self.name
        self.current.parent.mkdir()
        self.current.write_bytes(b'current consumer')
        self.original = self.root / 'artifacts/verification/snapshots/test/verify-structural-parity-detail.py'
        self.original.parent.mkdir(parents=True)
        self.original.write_bytes(b'original producer')
        self.expected = MODULE.file_hash(self.original)
        self.registry = {'schemaVersion': 1, 'tools': {name: [] for name in PRODUCER_TOOLS}}
        self.registry['tools'][self.name] = [{'sha256': self.expected,
            'path': self.original.relative_to(self.root).as_posix()}]

    def save(self):
        (self.root / 'artifacts/verification/snapshots/producer-origins.json').write_text(
            json.dumps(self.registry), encoding='utf-8')

    def test_unchanged_current_input_requires_no_snapshot(self):
        self.assertEqual(MODULE.phase_input_file(self.root, self.name,
                         MODULE.file_hash(self.current)), self.current)

    def test_original_producer_requires_its_frozen_byte_identity(self):
        self.save()
        self.assertEqual(MODULE.phase_input_file(self.root, self.name, self.expected), self.original)
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'identity missing'):
            MODULE.phase_input_file(self.root, self.name, '0' * 64)

    def test_changed_original_snapshot_is_rejected(self):
        self.save()
        self.original.write_bytes(b'tampered')
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'original producer bytes changed'):
            MODULE.phase_input_file(self.root, self.name, self.expected)

    def test_build_preflight_is_not_a_case_runner(self):
        name = 'scripts/verify-selfhost-compiler-contracts.ps1'
        current = self.root / name
        current.write_bytes(b'new assertions')
        original = self.original.with_name(current.name)
        original.write_bytes(b'build assertions')
        expected = MODULE.file_hash(original)
        self.registry['tools'][name] = [{'sha256': expected, 'path': original.relative_to(self.root).as_posix()}]
        self.save()
        self.assertEqual(MODULE.phase_input_file(self.root, name, expected), original)
        self.assertEqual(MODULE.phase_input_file(self.root, name, MODULE.file_hash(current)), current)
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'case execution input changed'):
            MODULE.phase_input_file(self.root, name, expected, phase='parsing')
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'identity missing'):
            MODULE.phase_input_file(self.root, name, 'A' * 64)
        original.write_bytes(b'changed after build')
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'original producer bytes changed'):
            MODULE.phase_input_file(self.root, name, expected)

    def test_source_or_oracle_cannot_use_a_producer_snapshot(self):
        self.save()
        for name in ['source.slg', 'expected.txt', 'producer.py']:
            with self.subTest(name=name):
                (self.root / name).write_bytes(b'changed')
                with self.assertRaisesRegex(MODULE.PhaseClosureError, 'case execution input changed'):
                    MODULE.phase_input_file(self.root, name, self.expected)

    def test_legacy_batch_runner_is_reusable_only_for_consumers_of_the_shared_batch(self):
        name = 'scripts/verify-native-exact-fixture-batch.ps1'
        current = self.root / name
        current.write_bytes(b'current batch runner')
        original = self.original.with_name(current.name)
        original.write_bytes(b'original batch runner')
        expected = MODULE.file_hash(original)
        self.registry['tools'][name] = [{'sha256': expected,
            'path': original.relative_to(self.root).as_posix()}]
        self.save()
        self.assertEqual(MODULE.phase_input_file(self.root, name, expected, phase='parsing'), original)
        self.assertEqual(MODULE.phase_input_file(self.root, name, expected, phase='control-flow'), original)
        other = self.root / 'scripts/verify-native-exact-fixture.ps1'
        other.write_bytes(b'current fixture runner')
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'case execution input changed'):
            MODULE.phase_input_file(self.root, other, expected, phase='control-flow')
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'case execution input changed'):
            MODULE.phase_input_file(self.root, name, expected, phase='ownership')

    def test_registry_cannot_expand_the_four_producer_paths(self):
        self.registry['tools']['source.slg'] = []
        self.save()
        with self.assertRaisesRegex(MODULE.PhaseClosureError, 'producer origin scope differs'):
            MODULE.phase_input_file(self.root, self.name, self.expected)


if __name__ == "__main__":
    if '--unit-only' in sys.argv:
        sys.argv.remove('--unit-only')
        UNIT_ONLY = True
        print('[unit-only] Repository closure is selected separately: '
              'python scripts/verify-structural-parity-detail.py --phase-closure-only', file=sys.stderr)
    unittest.main()
