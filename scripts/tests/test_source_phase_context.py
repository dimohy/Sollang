import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import source_phase_context as module
from completed_artifact_plan import RETAINED_OUTPUT


class SourcePhaseContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.phase = "semantic-analysis"
        self.scopes = {"managed": ["src/Sollang.Compiler/Semantics"],
                       "selfhost": ["selfhost/semantic"]}
        self.files = ["src/Sollang.Compiler/Semantics/Core.cs", "selfhost/semantic/core.slg",
                      "src/Sollang.Compiler/Cli/Aux.cs", "selfhost/llvm/aux.slg"]
        standard_library = self.root / "stdlib/sys/text.slg"
        standard_library.parent.mkdir(parents=True)
        standard_library.write_text("namespace sys.text")
        for name in self.files:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding="utf-8")
        self.inventory = {"sourceScopes": self.scopes, "requiredDecisionIds": ["one"],
                          "decisions": [{"id": "one", "status": "complete",
                              "managedSources": [self.files[0]], "selfhostSources": [self.files[1]],
                              "supportingSources": self.files[2:],
                              **{key: "reviewed" for key in ("structure", "branches", "logic", "diagnostics")}}]}
        patcher = patch.dict(module.authority.PHASE_SCOPES, {self.phase: self.scopes})
        patcher.start()
        self.addCleanup(patcher.stop)

    def sources(self):
        return module.source_sets(self.root, self.phase, self.inventory)

    def build(self, side="selfhost", artifact_root=None):
        artifact_root = self.root if artifact_root is None else artifact_root
        binary = artifact_root / ("compiler.exe" if side == "selfhost" else "compiler.dll")
        binary.write_bytes(b"compiler")
        expected = self.sources()[1][side]
        birth_path = artifact_root / "birth.json"
        birth_path.write_text(json.dumps({"status": "passed", "inputsStable": True, "processesStopped": True,
            "inputHashes": {str(self.root / name): digest for name, digest in expected.items()},
            "generatedOutputHashes": {str(binary): module.authority.file_hash(binary)}}))
        def evidence_path(path):
            return path.name if artifact_root == self.root else str(path)

        birth = {"path": evidence_path(birth_path), "sha256": module.authority.file_hash(birth_path)}
        return {"status": "passed", "phase": self.phase, "compilerSide": side,
                "inputStable": True, "exitCode": 0, "canceled": False,
                "failureIds": [], "orphanProcessIds": [], "completed": 1, "total": 1,
                "sourceHashesStart": expected, "sourceHashesEnd": expected,
                "actualBuildRecord": birth,
                "sourceProvenance": {name: {"method": "direct-build-input", "record": birth,
                    "inputKey": str(self.root / name)} for name in expected},
                "binary": {"path": evidence_path(binary), "sha256": module.authority.file_hash(binary)}}

    def test_primary_and_supporting_sources_are_both_pinned(self):
        primary, expanded = self.sources()
        for side in self.scopes:
            self.assertEqual(len(primary[side]), 1)
            self.assertEqual(len(expanded[side]), 2)
            module.validate_build(self.root, self.phase, side, self.build(side), expanded[side])

    def direct_record(self, side):
        self.inventory.update(phase=self.phase, status="reviewed")
        binary = self.root / ("Sollang.Compiler.dll" if side == "managed" else "compiler.exe")
        binary.write_bytes(b"compiler")
        command = (["dotnet", "build", "src/Sollang.Compiler/Sollang.Compiler.csproj", "-o", str(self.root)]
                   if side == "managed" else
                   ["Sollang.Compiler.exe", "build", "tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.slg",
                    "-o", str(binary)])
        pins = {str(self.root / name): digest for name, digest in self.sources()[1][side].items()}
        digest = module.authority.file_hash(binary)
        return binary, {"status": "passed", "completed": 1, "total": 1,
                        "inputsStable": True, "processesStopped": True, "inputHashes": pins,
                        "generatedOutputHashes": {str(binary): digest}, "compilerSha256": digest,
                        "processes": [{"command": command, "shutdownConfirmed": True, "exit": 0}]}

    def project(self, side, binary, record):
        path = self.root / "build.json"
        path.write_text(json.dumps(record), encoding="utf-8")
        return module.direct_build_view(self.root, self.phase, side, self.inventory, path, binary)

    def test_project_direct_build_then_revalidate_after_input_changes(self):
        for side in self.scopes:
            binary, record = self.direct_record(side)
            view = self.project(side, binary, record)
            expected = self.sources()[1][side]
            module.validate_build(self.root, self.phase, side, view, expected)
            self.assertEqual(set(expected), set(view["sourceProvenance"]))
            source = self.root / next(iter(expected))
            source.write_bytes(b"modified")
            with self.assertRaises(module.authority.PhaseClosureError):
                module.validate_build(self.root, self.phase, side, view, self.sources()[1][side])
            with self.assertRaises(module.authority.PhaseClosureError):
                self.project(side, binary, record)

    def test_direct_build_rejects_unproven_inputs_or_process(self):
        for side in self.scopes:
            binary, record = self.direct_record(side)
            for change in ({"inputHashes": {}}, {"inputHashesEnd": {}}, {"generatedOutputHashes": {}},
                           {"completed": 0}, {"orphanProcessIds": [1]}, {"processesStopped": False},
                           {"inputsStable": False}, {"status": "failed"}):
                with self.subTest(side=side, change=change), self.assertRaises(module.authority.PhaseClosureError):
                    self.project(side, binary, record | change)
            command = record["processes"][0]["command"]
            for change in ({"exit": 1}, {"shutdownConfirmed": False},
                           {"command": command[:2] + ["other"] + command[3:]},
                           {"command": command[:-1] + ["other"]}):
                changed = record | {"processes": [record["processes"][0] | change]}
                with self.subTest(side=side, change=change), self.assertRaises(module.authority.PhaseClosureError):
                    self.project(side, binary, changed)

    def check_parsing_build(self, side, *, change_build=None, change_documents=None):
        authority = module.authority
        binary, actual = self.direct_record(side)

        def pin(path):
            return {"path": str(path), "sha256": authority.file_hash(path)}

        def record(name, data):
            path = self.root / name
            path.write_text(json.dumps(data), encoding="utf-8")
            return pin(path)

        direct = self.sources()[0][side]
        shared = {}
        for name in authority.PARSING_SHARED_DEPENDENCIES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding="utf-8")
            shared[name] = authority.file_hash(path)
        generation = record("generation.json", {"phase": "parsing"})
        view = {"compilerSide": side, "buildMethod": "supervised-cli",
                "directlyPinnedCompiledSources": direct, "actualManagedGenerationRecord": generation}
        if side == "managed":
            names = ["syntax/sollang.lexer", "syntax/sollang.grammar", *authority.PARSING_PRODUCERS]
            assemblies = []
            for assembly in (binary, self.root / "Sollang.Compiler.Generators.dll"):
                if assembly != binary:
                    assembly.write_bytes(b"generator")
                pdb = assembly.with_suffix(".pdb")
                pdb.write_bytes(assembly.name.encode())
                actual["generatedOutputHashes"][str(assembly)] = authority.file_hash(assembly)
                actual["generatedOutputHashes"][str(pdb)] = authority.file_hash(pdb)
                assemblies.append({**pin(assembly), "pdbPath": str(pdb), "pdbSha256": authority.file_hash(pdb),
                                   "identityMatches": True})
            documents = {str(self.root / name): digest for name, digest in (direct | shared).items()
                         if name.endswith(".cs")}
            evidence = {"status": "passed", "inputStable": True,
                        "evidenceMode": "portable-pdb-document-checksums",
                        "completed": len(documents), "total": len(documents),
                        "sourceHashesAttested": documents, "binaries": assemblies}
            if change_documents:
                change_documents(evidence)
            view["managedDocumentRecord"] = record("documents.json", evidence)
        else:
            names = ["syntax/generated/sollang_grammar.slg"]
            actual["processes"][0]["command"][3:3] = [*direct, *names]
        actual["inputHashes"].update({str(self.root / name): shared[name] for name in names})
        if change_build:
            change_build(actual)
        view["actualBuildRecord"] = record("original.json", actual)
        authority.validate_retained_parsing_build(self.root, view, pin(binary), direct, shared, generation["path"])

    def test_direct_parsing_build_retains_both_generation_links(self):
        for side in ("managed", "selfhost"):
            self.check_parsing_build(side)

    def test_managed_parsing_rejects_missing_or_stale_documents(self):
        for change in (
            lambda data: data.update(inputStable=False),
            lambda data: data["sourceHashesAttested"].popitem(),
            lambda data: data["binaries"].pop(),
            lambda data: data["binaries"][0].update(identityMatches=False),
            lambda data: data["binaries"][1].update(pdbSha256="0" * 64),
            lambda data: data.update(binaries=[data["binaries"][0]] * 2),
        ):
            with self.subTest(change=change), self.assertRaises(module.authority.PhaseClosureError):
                self.check_parsing_build("managed", change_documents=change)

    def test_direct_parsing_build_rejects_missing_inputs_and_failed_processes(self):
        for side, required in (("managed", "syntax/sollang.grammar"),
                               ("selfhost", "syntax/generated/sollang_grammar.slg")):
            for change in (
                lambda data: data["inputHashes"].pop(str(self.root / required)),
                lambda data: data.update(generatedOutputHashes={}),
                lambda data: data.update(inputHashesEnd={}),
                lambda data: data.update(completed=True),
                lambda data: data["processes"][0].update(exit=False),
                lambda data: data["processes"][0].update(shutdownConfirmed=False),
                lambda data: data["processes"][0].update(exit=1),
            ):
                with self.subTest(side=side, change=change), self.assertRaises(module.authority.PhaseClosureError):
                    self.check_parsing_build(side, change_build=change)
        with self.assertRaisesRegex(module.authority.PhaseClosureError, "native parsing command"):
            self.check_parsing_build("selfhost", change_build=lambda data:
                                     data["processes"][0]["command"].remove("syntax/generated/sollang_grammar.slg"))

    def test_missing_support_rejected(self):
        (self.root / self.files[2]).unlink()
        with self.assertRaises(module.authority.PhaseClosureError):
            self.sources()

    def test_foreign_support_rejected(self):
        path = self.root / "docs/foreign.cs"
        path.parent.mkdir()
        path.write_text("foreign")
        self.inventory["decisions"][0]["supportingSources"].append("docs/foreign.cs")
        with self.assertRaises(module.authority.PhaseClosureError):
            self.sources()

    def test_primary_cannot_be_relabelled_support(self):
        self.inventory["decisions"][0]["supportingSources"].append(self.files[0])
        with self.assertRaises(module.authority.PhaseClosureError):
            self.sources()

    def test_unreviewed_primary_rejected(self):
        (self.root / "src/Sollang.Compiler/Semantics/New.cs").write_text("new")
        with self.assertRaises(module.authority.PhaseClosureError):
            self.sources()

    def test_narrowed_scope_rejected(self):
        self.inventory["sourceScopes"] = {"managed": [self.files[0]], "selfhost": [self.files[1]]}
        with self.assertRaises(module.authority.PhaseClosureError):
            self.sources()

    def test_duplicate_decision_rejected(self):
        self.inventory["decisions"] *= 2
        with self.assertRaises(module.authority.PhaseClosureError):
            self.sources()

    def test_primary_only_build_view_rejected(self):
        build = self.build()
        build["sourceHashesStart"] = self.sources()[0]["selfhost"]
        with self.assertRaises(module.authority.PhaseClosureError):
            module.validate_build(self.root, self.phase, "selfhost", build, self.sources()[1]["selfhost"])

    def test_changed_support_rejected(self):
        build = self.build()
        (self.root / self.files[3]).write_text("changed")
        with self.assertRaises(module.authority.PhaseClosureError):
            module.validate_build(self.root, self.phase, "selfhost", build, self.sources()[1]["selfhost"])

    def test_changed_binary_rejected(self):
        build = self.build()
        (self.root / "compiler.exe").write_bytes(b"different")
        with self.assertRaises(module.authority.PhaseClosureError):
            module.validate_build(self.root, self.phase, "selfhost", build, self.sources()[1]["selfhost"])

    def test_compiler_outside_the_repository_rejected(self):
        with tempfile.TemporaryDirectory() as other:
            unowned = self.build("managed", Path(other).resolve())
            with self.assertRaisesRegex(module.authority.PhaseClosureError, "outside|leaves"):
                module.validate_build(self.root, self.phase, "managed", unowned, self.sources()[1]["managed"])

    def test_kept_build_keeps_the_names_of_its_former_folder(self):
        kept = self.root / RETAINED_OUTPUT
        (kept / "build").mkdir(parents=True)
        view = self.build("managed", kept / "build")
        birth = kept / "build/birth.json"

        def recorded(text):
            return text.replace(json.dumps(str(kept))[1:-1], json.dumps("L:\\Artifacts\\Sollang")[1:-1])

        original = module.authority.file_hash(birth)
        birth.write_text(recorded(birth.read_text()))
        view = json.loads(recorded(json.dumps(view)).replace(original, module.authority.file_hash(birth)))
        self.assertEqual(view["binary"]["path"], "L:\\Artifacts\\Sollang\\build\\compiler.dll")
        module.validate_build(self.root, self.phase, "managed", view, self.sources()[1]["managed"])

    def test_wrong_build_phase_or_side_rejected(self):
        for field, value in (("phase", "ownership"), ("compilerSide", "managed")):
            build = self.build()
            build[field] = value
            with self.assertRaises(module.authority.PhaseClosureError):
                module.validate_build(self.root, self.phase, "selfhost", build, self.sources()[1]["selfhost"])

    def test_enrich_preserves_native_empty_runtime_and_rejects_base_drift(self):
        primary, expanded = self.sources()
        build = self.build()
        inventory = dict(self.inventory, status="reviewed", phase=self.phase)
        catalog = self.root / "catalog.json"
        catalog.write_text("runtime catalog")
        inventory["runtimeInputs"] = [{"path": "catalog.json", "sha256": module.authority.file_hash(catalog)}]
        for name, value in (("inventory.json", inventory), ("build.json", build),
                            ("comparison.json", {"sourceHashes": expanded["managed"] | expanded["selfhost"]})):
            (self.root / name).write_text(json.dumps(value))
        def reference(name):
            return {"path": name, "sha256": module.authority.file_hash(self.root / name)}
        runner = self.root / "runner.ps1"
        runner.write_text("runner")
        context = {"Root": str(self.root), "CompilerSide": "selfhost",
                   "SourceHashes": primary["managed"] | primary["selfhost"],
                   "SideSourceHashes": primary["selfhost"], "InputHashes": {},
                   "CompilerBinary": build["binary"], "CompilerRuntimeHashes": {},
                   "SourceComparisonReference": reference("comparison.json"),
                   "Contract": {"phase": self.phase, "reviewedInventory": reference("inventory.json"),
                       "compilerBinaries": {"selfhost": dict(build["binary"], buildRecord="build.json",
                           buildRecordSha256=reference("build.json")["sha256"])}}}
        for name in ("source_phase_context.py", "verify-structural-parity-detail.py",
                     "context_suite_evidence.py", "verification_build_stdout.py",
                     "verification_source_proof.py", "completed_artifact_plan.py"):
            (self.root / name).write_text("test tool " + name)
        with patch.object(module, "__file__", str(self.root / "source_phase_context.py")), \
             patch.object(module.authority, "__file__", str(self.root / "verify-structural-parity-detail.py")):
            enriched = module.enrich(self.root, copy.deepcopy(context), runner)
        self.assertEqual(enriched["CompilerRuntimeHashes"], {})
        self.assertEqual(enriched["SideSourceHashes"], expanded["selfhost"])
        self.assertEqual(enriched["SourceHashes"], expanded["managed"] | expanded["selfhost"])
        self.assertIn("birth.json", enriched["InputHashes"])
        self.assertEqual(enriched["InputHashes"]["catalog.json"], module.authority.file_hash(catalog).upper())
        self.assertIn("stdlib/sys/text.slg", enriched["InputHashes"])
        context["SourceHashes"]["extra"] = "0" * 64
        with self.assertRaisesRegex(module.authority.PhaseClosureError, "legacy context source scope differs"):
            module.enrich(self.root, context, runner)
        self.assertEqual(context["CompilerRuntimeHashes"], {})

    def test_invented_build_provenance_rejected(self):
        build = self.build()
        del build["sourceProvenance"][self.files[3]]
        with self.assertRaises(module.authority.PhaseClosureError):
            module.validate_build(self.root, self.phase, "selfhost", build, self.sources()[1]["selfhost"])

    def write_evidence(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return {"path": name, "sha256": module.authority.file_hash(path)}

    def test_managed_msbuild_receipt_requires_closed_original_execution(self):
        build = self.build("managed")
        expected = self.sources()[1]["managed"]
        execution = {"status": "passed", "exit": 0, "command": ["dotnet", "build"], "processesStopped": True}
        build["birthEvidence"] = {"kind": "managed-msbuild", "execution": self.write_evidence("capture.json", execution)}
        birth = {"status": "passed", "inputsStable": True, "processesStopped": True, "exitCode": 0,
                 "inputHashes": expected, "execution": str(self.root / "capture.json"),
                 "managedDll": str(self.root / "compiler.dll"), "managedCompilerDllSha256": build["binary"]["sha256"]}
        birth_ref = self.write_evidence("birth.json", birth)
        build["actualBuildRecord"] = birth_ref
        build["sourceProvenance"] = {name: {"method": "direct-build-input", "record": birth_ref, "inputKey": name}
                                     for name in expected}
        module.validate_build(self.root, self.phase, "managed", build, expected)

        execution["processesStopped"] = False
        build["birthEvidence"]["execution"] = self.write_evidence("capture.json", execution)
        with self.assertRaisesRegex(module.authority.PhaseClosureError, "execution not closed"):
            module.validate_build(self.root, self.phase, "managed", build, expected)

    def test_focused_selfhost_receipt_requires_matching_shutdown_evidence(self):
        build = self.build()
        expected = self.sources()[1]["selfhost"]
        binary = self.root / "compiler.exe"
        hashes = {str(self.root / name): digest for name, digest in expected.items()}
        birth = {"status": "passed", "inputsStable": True, "inputHashesStart": hashes, "inputHashesEnd": hashes,
                 "inputFingerprint": "same", "finalInputFingerprint": "same", "failure": None, "failureId": None,
                 "steps": dict.fromkeys(("semanticPreflight", "build", "llvmAs", "v004", "parallelCallbacks"), 0),
                 "compilerSha256": build["binary"]["sha256"],
                 "generatedArtifactHashes": [{"path": str(binary), "sha256": build["binary"]["sha256"],
                                              "bytes": binary.stat().st_size}]}
        birth_ref = self.write_evidence("birth.json", birth)
        build["actualBuildRecord"] = birth_ref
        for item in build["sourceProvenance"].values():
            item["record"] = birth_ref
        disposition = {"output": str(self.root), "disposition": "verified-complete", "recordStatus": "passed"}
        plan = {"completionRecords": [{**disposition, "path": str(self.root / "birth.json"), "sha256": birth_ref["sha256"]}]}
        receipt = {"status": "completed", "completionDispositions": [disposition]}
        build["birthEvidence"] = {"kind": "focused-selfhost",
                                  "cleanupPlan": self.write_evidence("artifact-cleanup-plan.json", plan),
                                  "cleanupExecution": self.write_evidence("artifact-cleanup-plan.json.execution.json", receipt)}
        module.validate_build(self.root, self.phase, "selfhost", build, expected)

        plan["completionRecords"][0]["sha256"] = "0" * 64
        build["birthEvidence"]["cleanupPlan"] = self.write_evidence("artifact-cleanup-plan.json", plan)
        with self.assertRaisesRegex(module.authority.PhaseClosureError, "shutdown not verified"):
            module.validate_build(self.root, self.phase, "selfhost", build, expected)

    def test_runtime_fixture_is_pinned_and_changed_content_rejected(self):
        path = self.root / "catalog.json"
        path.write_text("original")
        inventory = {"runtimeInputs": [{"path": "catalog.json", "sha256": module.authority.file_hash(path)}]}
        self.assertEqual(module.runtime_inputs(self.root, inventory),
                         {"catalog.json": module.authority.file_hash(path).upper()})
        path.write_text("changed")
        with self.assertRaisesRegex(module.authority.PhaseClosureError, "runtime input drift"):
            module.runtime_inputs(self.root, inventory)

    def test_missing_runtime_fixture_rejected(self):
        with self.assertRaises((module.authority.PhaseClosureError, FileNotFoundError)):
            module.runtime_inputs(self.root, {"runtimeInputs": [{"path": "missing.json", "sha256": "0" * 64}]})

    def test_existing_outside_runtime_fixture_rejected(self):
        with tempfile.TemporaryDirectory() as other:
            path = Path(other).resolve() / "outside.json"
            path.write_text("outside")
            with self.assertRaises(module.authority.PhaseClosureError):
                module.runtime_inputs(self.root, {"runtimeInputs": [{"path": str(path),
                    "sha256": module.authority.file_hash(path)}]})

    def test_duplicate_runtime_fixture_rejected(self):
        path = self.root / "catalog.json"
        path.write_text("catalog")
        reference = {"path": "catalog.json", "sha256": module.authority.file_hash(path)}
        with self.assertRaisesRegex(module.authority.PhaseClosureError, "duplicate runtime input"):
            module.runtime_inputs(self.root, {"runtimeInputs": [reference, reference]})


if __name__ == "__main__":
    unittest.main()
