"""The writer and reader must agree on which inputs a focused compiler pair covers."""

import unittest
from unittest.mock import patch

from interpolation_current_source import ROOT, sha, source_identity, validate_result_build
from phase_replay_coverage import MODEL
import test_phase_compiler_preflight as preflight


class InterpolationSourceIdentityTests(unittest.TestCase):
    def test_each_document_has_its_own_digest_without_a_compiler_receipt(self):
        for name in ("docs/AI_SLG_BEST_PRACTICES.md", "docs/SPEC.md"):
            with self.subTest(name=name):
                self.assertEqual(source_identity(name, {}, {}),
                                 {"path": name, "kind": "document", "sha256": sha(ROOT / name)})

    def test_document_pin_is_enforced_when_present(self):
        name = "docs/SPEC.md"
        key = str(ROOT / name)
        for left, right in (({}, {key: "bad"}), ({key: "bad"}, {})):
            with self.assertRaisesRegex(ValueError, "CURRENT_SOURCE_NOT_BOUND_TO_PAIR"):
                source_identity(name, left, right)

    def test_csharp_and_slg_inputs_require_both_receipts(self):
        for name in ("src/Sollang.Compiler/Semantics/SemanticCompiler.cs", "selfhost/ir/interpolation.slg"):
            key = str(ROOT / name)
            good = {key: sha(ROOT / name)}
            self.assertEqual(source_identity(name, good, good)["kind"], "paired-source")
            for bad in ({}, {key: "bad"}):
                for left, right in ((good, bad), (bad, good)):
                    with self.subTest(name=name, left=left, right=right):
                        with self.assertRaisesRegex(ValueError, "CURRENT_SOURCE_NOT_BOUND_TO_PAIR"):
                            source_identity(name, left, right)

    def test_unsupported_input_cannot_use_document_policy(self):
        for name in ("docs/STDLIB_EVOLUTION.md", "docs/../docs/SPEC.md", "scripts/interpolation_current_source.py"):
            pins = {str((ROOT / name).resolve()): sha(ROOT / name)}
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "CURRENT_SOURCE_(KIND|PATH)_INVALID"):
                    source_identity(name, pins, pins)


class InterpolationResultBuildTests(unittest.TestCase):
    def setUp(self):
        fixture = preflight.CompilerPreflightTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.f = fixture
        self.enterContext(patch('interpolation_current_source.ROOT', fixture.root))
        contract = fixture.save('replay.json', dict(
            schemaVersion=1, phase='llvm-generation', executionEvidenceModel=MODEL,
            preflightReader=fixture.file('scripts/phase_compiler_preflight.py', 'resolver'),
            compilerPreflight=fixture.ref,
            windows=fixture.save('windows.json', dict(native=fixture.native, build=fixture.build))))
        paired = fixture.save('paired.json', dict(executionInputs=dict(contract=contract)))
        fixture.save('scripts/contracts/structural-parity-detail.json', dict(phaseProgress=[dict(
            phase='llvm-generation', decisionInventory=dict(pairedRecord=paired['path']))]))
        pins = {str(fixture.root / p['path']): p['sha256']
                for p in (fixture.build, fixture.native, fixture.before, fixture.fixture)}
        self.proof = dict(status='passed', mode='paired', inputsStable=True, processesStopped=True,
                          completed=12, total=12, inputHashes=pins, processes=[])
        for i in range(12):
            out, err = (fixture.file(f'{i}.{ext}', '') for ext in ('stdout', 'stderr'))
            self.proof['processes'].append(dict(
                command=[str(fixture.root / fixture.native['path']), 'build', str(i)], exit=0,
                shutdownConfirmed=True, naturalShutdownObservation=dict(outcome='drained'),
                startedAtUtc='start', finishedAtUtc='end', stdoutPath=str(fixture.root / out['path']),
                stderrPath=str(fixture.root / err['path']), stdoutSha256=out['sha256'], stderrSha256=err['sha256']))

    def check(self):
        runtime = self.f.save('runtime.json', self.proof)
        validate_result_build(self.f.root / runtime['path'], runtime['sha256'], self.f.root / self.f.build['path'])

    def test_build_only_preflight_permits_the_unchanged_paired_run(self):
        self.check()

    def test_preflight_used_as_a_runner_is_rejected(self):
        self.proof['processes'][7]['command'].append(self.f.name)
        with self.assertRaisesRegex(ValueError, 'EXECUTED_PREFLIGHT'):
            self.check()

    def test_unrelated_changed_input_cannot_be_archived(self):
        self.f.file(self.f.fixture['path'], 'other fixture')
        with self.assertRaisesRegex(ValueError, 'PREFLIGHT_RECHECK|PAIRED_INPUT'):
            self.check()

    def test_managed_run_cannot_inherit_a_native_check(self):
        self.proof['mode'] = 'managed'
        with self.assertRaisesRegex(ValueError, 'RESULT_BUILD_PREFLIGHT'):
            self.check()

    def test_current_path_retains_strict_input_verification(self):
        self.f.file(self.f.name, 'prior checks')
        self.check()
        self.f.file(self.f.fixture['path'], 'unrelated change')
        with self.assertRaisesRegex(ValueError, 'RESULT_CURRENT_INPUT'):
            self.check()
