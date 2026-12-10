"""Reject historical, changed, and incomplete native compiler source proofs."""

import hashlib
import copy
import json
import tempfile
import unittest
from pathlib import Path

from verification_source_proof import current_build_inputs


class SourceProofTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "selfhost/compiler.slg"
        self.manifest = self.root / "tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.sources.txt"
        self.stdlib = self.root / "stdlib/std/test.slg"
        for path, text in [(self.source, "source"), (self.stdlib, "library"), (self.manifest, "selfhost/compiler.slg\n")]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        pins = {str(path): hashlib.sha256(path.read_bytes()).hexdigest().upper()
                for path in [self.source, self.stdlib, self.manifest]}
        self.record = {"status": "passed", "inputsStable": True, "inputHashesStart": pins,
                       "inputHashesEnd": dict(pins), "inputFingerprint": "same", "finalInputFingerprint": "same"}

    def test_current_canonical_sources_pass(self):
        self.assertIn(self.source, current_build_inputs(self.root, self.record))

    def test_changed_source_cannot_reuse_passed_build(self):
        self.source.write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "PAIRED_COMPILER_SOURCE_INPUT_DRIFT"):
            current_build_inputs(self.root, self.record)

    def test_new_stdlib_source_requires_rebuild(self):
        self.stdlib.with_name("new.slg").write_text("new", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "PAIRED_COMPILER_SOURCE_CLOSURE_INCOMPLETE"):
            current_build_inputs(self.root, self.record)

    def test_changed_build_inputs_do_not_count_as_stable(self):
        self.record["inputHashesEnd"] = {}
        with self.assertRaisesRegex(ValueError, "PAIRED_COMPILER_SOURCE_PROOF_INCOMPLETE"):
            current_build_inputs(self.root, self.record)

    def test_missing_canonical_manifest_is_rejected(self):
        del self.record["inputHashesStart"][str(self.manifest)]
        self.record["inputHashesEnd"] = dict(self.record["inputHashesStart"])
        with self.assertRaisesRegex(ValueError, "PAIRED_COMPILER_CANONICAL_MANIFEST_MISSING"):
            current_build_inputs(self.root, self.record)

    def historical_controller(self):
        controller = self.root / 'scripts/verify-c385-preir-call-numeric.py'
        snapshot = self.root / 'artifacts/verification/controller-old.py'
        dll = self.root / 'compiler.dll'
        specification = self.root / 'artifacts/emission-inputs.json'
        for path, content in [(controller, b'old controller'), (snapshot, b'old controller'),
                              (dll, b'producing compiler')]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest().upper()
        declared = {str(p): sha(p) for p in [self.source, self.stdlib]}
        specification.write_text(json.dumps({'schemaVersion': 1,
            'sourcePaths': [str(self.source)], 'inputHashes': declared}))
        self.record['inputHashesStart'].update({str(p): sha(p)
            for p in [controller, dll, specification]})
        self.record['inputHashesEnd'] = dict(self.record['inputHashesStart'])
        assembly_hash = sha(dll)
        self.record['emission'] = dict(status='passed', mode='emit', sourceCount=1,
            declaredInputCount=2, compilerAssemblySha256=assembly_hash)
        self.record['link'] = dict(status='passed', mode='link', compilerAssemblySha256=assembly_hash)
        llvm = str(self.root / 'artifacts/program.ll')
        commands = [
            ['dotnet', 'bridge.dll', 'emit', str(dll), assembly_hash, str(specification), llvm],
            ['llvm-as.exe', llvm, '-o', 'program.bc'],
            ['dotnet', 'bridge.dll', 'link', str(dll), assembly_hash, 'llvm-tools', llvm,
             'compiler.exe', 'temporary', '-O2', '24']]
        self.record['processes'] = [dict(command=command, exit=0, shutdownConfirmed=True,
            naturalShutdownObservation={'outcome': 'drained'}) for command in commands]
        controller.write_bytes(b'current controller')
        return {'path': snapshot.relative_to(self.root).as_posix(), 'sha256': sha(snapshot)}

    def historical_worker(self, reference):
        source = self.root / 'scripts/verification_async_workers.py'
        snapshot = self.root / 'artifacts/verification/workers-old.py'
        source.write_bytes(b'old workers')
        snapshot.write_bytes(source.read_bytes())
        digest = hashlib.sha256(source.read_bytes()).hexdigest().upper()
        self.record['inputHashesStart'][str(source)] = digest
        self.record['inputHashesEnd'] = dict(self.record['inputHashesStart'])
        source.write_bytes(b'current workers')
        reference['dependencies'] = [{'source': 'scripts/verification_async_workers.py',
            'path': snapshot.relative_to(self.root).as_posix(), 'sha256': digest}]
        return source, snapshot

    def test_explicit_worker_version_requires_exact_preserved_snapshot(self):
        reference = self.historical_controller()
        source, snapshot = self.historical_worker(reference)
        paths = current_build_inputs(self.root, self.record, historical_controller=reference)
        self.assertIn(source, paths)
        self.assertIn(snapshot, paths)
        snapshot.write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
            current_build_inputs(self.root, self.record, historical_controller=reference)

    def test_worker_drift_without_explicit_dependency_is_rejected(self):
        reference = self.historical_controller()
        self.historical_worker(reference)
        reference.pop('dependencies')
        with self.assertRaisesRegex(ValueError, 'SOURCE_INPUT_DRIFT'):
            current_build_inputs(self.root, self.record, historical_controller=reference)

    def test_historical_dependency_cannot_expand_to_arbitrary_tools(self):
        reference = self.historical_controller()
        self.historical_worker(reference)
        reference['dependencies'][0]['source'] = 'scripts/arbitrary.py'
        with self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
            current_build_inputs(self.root, self.record, historical_controller=reference)

    def test_duplicate_or_consumed_historical_worker_is_rejected(self):
        reference = self.historical_controller()
        source, snapshot = self.historical_worker(reference)
        reference['dependencies'] *= 2
        with self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
            current_build_inputs(self.root, self.record, historical_controller=reference)
        reference['dependencies'].pop()
        self.record['processes'][0]['command'][1] = str(source)
        self.record['processes'][2]['command'][1] = str(source)
        with self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
            current_build_inputs(self.root, self.record, historical_controller=reference)

    def test_controller_drift_is_still_rejected_by_default(self):
        self.historical_controller()
        with self.assertRaisesRegex(ValueError, 'PAIRED_COMPILER_SOURCE_INPUT_DRIFT'):
            current_build_inputs(self.root, self.record)

    def test_explicit_exact_controller_snapshot_preserves_birth_record(self):
        reference = self.historical_controller()
        original = copy.deepcopy(self.record)
        paths = current_build_inputs(self.root, self.record, historical_controller=reference)
        self.assertIn(self.root / reference['path'], paths)
        self.assertIn(self.source, paths)
        self.assertEqual(self.record, original)

    def test_historical_controller_cannot_allow_changed_compiler_or_stdlib(self):
        reference = self.historical_controller()
        for path in [self.source, self.stdlib, self.root / 'compiler.dll']:
            original = path.read_bytes()
            path.write_bytes(b'changed actual input')
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'SOURCE_INPUT_DRIFT'):
                current_build_inputs(self.root, self.record, historical_controller=reference)
            path.write_bytes(original)

    def test_historical_controller_cannot_allow_another_changed_python_tool(self):
        reference = self.historical_controller()
        tool = self.root / 'other.py'
        tool.write_bytes(b'original')
        self.record['inputHashesStart'][str(tool)] = hashlib.sha256(tool.read_bytes()).hexdigest()
        self.record['inputHashesEnd'] = dict(self.record['inputHashesStart'])
        tool.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'SOURCE_INPUT_DRIFT'):
            current_build_inputs(self.root, self.record, historical_controller=reference)

    def test_snapshot_tampering_is_rejected(self):
        reference = self.historical_controller()
        (self.root / reference['path']).write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
            current_build_inputs(self.root, self.record, historical_controller=reference)

    def test_snapshot_outside_verification_evidence_is_rejected(self):
        reference = self.historical_controller()
        other = self.root / 'outside.py'
        other.write_bytes((self.root / reference['path']).read_bytes())
        reference['path'] = 'outside.py'
        with self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
            current_build_inputs(self.root, self.record, historical_controller=reference)

    def test_unphased_or_unstopped_build_cannot_use_snapshot(self):
        reference = self.historical_controller()
        for field in ['emission', 'link', 'processes']:
            changed = copy.deepcopy(self.record)
            changed.pop(field)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
                current_build_inputs(self.root, changed, historical_controller=reference)
        self.record['processes'][0]['shutdownConfirmed'] = False
        with self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
            current_build_inputs(self.root, self.record, historical_controller=reference)

    def test_controller_consumed_by_a_process_cannot_be_exempted(self):
        reference = self.historical_controller()
        self.record['processes'][0]['command'][1] = str(
            self.root / 'scripts/verify-c385-preir-call-numeric.py')
        with self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
            current_build_inputs(self.root, self.record, historical_controller=reference)

    def test_controller_in_emission_inputs_cannot_be_exempted(self):
        reference = self.historical_controller()
        specification = self.root / 'artifacts/emission-inputs.json'
        declared = json.loads(specification.read_text())
        controller = self.root / 'scripts/verify-c385-preir-call-numeric.py'
        declared['inputHashes'][str(controller)] = self.record['inputHashesStart'][str(controller)]
        specification.write_text(json.dumps(declared))
        self.record['inputHashesStart'][str(specification)] = hashlib.sha256(specification.read_bytes()).hexdigest()
        self.record['inputHashesEnd'] = dict(self.record['inputHashesStart'])
        with self.assertRaisesRegex(ValueError, 'HISTORICAL_CONTROLLER_INVALID'):
            current_build_inputs(self.root, self.record, historical_controller=reference)


if __name__ == "__main__":
    unittest.main()
