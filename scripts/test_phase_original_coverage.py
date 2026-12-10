"""Canonical coverage must be caused by the closed complete admission run."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from phase_original_coverage import ADMISSION_PRODUCERS, MODEL, OriginalCoverage
from verification_observations import InputSnapshot
from source_phase_context import authority


class ClosedAdmissionControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.hash = lambda p: hashlib.sha256(p.read_bytes()).hexdigest().upper()
        self.manifest_ref = self.save('manifest.json', {})
        self.manifest = {'reviewedInventory': {'path': 'inventory.json', 'sha256': 'A'*64},
                         'requiredOriginalScopeBindings': {'path': 'binding.json', 'sha256': 'B'*64},
                         'compilerBinaries': {'managed': {'path': 'compiler.dll', 'sha256': 'C'*64}}}
        self.sources = {'managed': {'source.cs': 'D'*64}, 'selfhost': {'source.slg': 'E'*64}}
        self.value = {'status': 'all-required-original-observations-admitted-not-canonical-phase-closure',
            'phase': 'semantic-analysis', 'executionEvidenceModel': MODEL, 'manifest': self.manifest_ref,
            'reviewedInventory': self.manifest['reviewedInventory'],
            'scopeBindings': self.manifest['requiredOriginalScopeBindings'], 'sourceHashes': self.sources,
            'compilerBinaries': self.manifest['compilerBinaries'], 'completedDecisionScopes': 2, 'totalDecisionScopes': 2}
        self.value_ref = self.save('admission.json', self.value)
        self.stdout = self.root/'run/stdout'; self.stdout.parent.mkdir()
        self.stderr = self.root/'run/stderr'; self.stderr.write_bytes(b'')
        self.stdout.write_text(json.dumps({k: v for k, v in self.value.items() if k != 'sourceHashes'}))
        pins = {}
        for name in ADMISSION_PRODUCERS:
            path = self.root/'scripts'/name; path.parent.mkdir(exist_ok=True)
            path.write_text('recorded producer source')
            pins[str(path)] = self.hash(path)
        pins[str(self.root/'manifest.json')] = self.manifest_ref['sha256']
        self.process = dict(exit=0, shutdownConfirmed=True, naturalShutdownObservation={'outcome': 'drained'},
            pid=123, startedAtUtc='2026-11-14T00:00:00+00:00', finishedAtUtc='2026-11-14T00:00:01+00:00',
            command=[sys.executable, str(self.root/'scripts/verification_focused_proof.py'),
                '--original-phase-manifest', str(self.root/'manifest.json'), '--all-original-observations',
                '--output', str(self.root/'admission.json')],
            stdoutPath=str(self.stdout), stderrPath=str(self.stderr), stdoutSha256=self.hash(self.stdout),
            stderrSha256=self.hash(self.stderr))
        self.run = dict(status='passed', completed=1, total=1, inputsStable=True, processesStopped=True,
                        newCompilerInvocations=0, processes=[self.process], inputHashes=pins, caseBudgetSeconds=360)

    def save(self, name, value):
        path = self.root/name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return {'path': name, 'sha256': self.hash(path)}

    def check(self, *, refresh=False):
        check = object.__new__(OriginalCoverage)
        check.root, check.hashes = self.root, InputSnapshot()
        check.manifest_path, check.manifest = self.root/'manifest.json', self.manifest
        check.contract = {'admissionRecord': self.value_ref,
                          'admissionExecution': self.save('run/result.json', self.run),
                          'observationManifest': self.manifest_ref}
        check.review = Mock()
        check.review.source_context.return_value = ({'requiredDecisionIds': ['one', 'two']}, {}, {}, self.sources, {})
        check.review.all_original_admission.return_value = copy.deepcopy(self.value)
        return check.admission(refresh=refresh)

    def test_complete_admission(self):
        self.assertEqual(self.check()[3], self.value)

    def test_current_refresh_keeps_full_scope(self):
        self.assertEqual(self.check(refresh=True)[3], self.value)

    def test_running_run_is_not_completed(self):
        self.run.update(status='running', completed=0)
        with self.assertRaisesRegex(ValueError, 'NOT_CLOSED'):
            self.check()

    def test_input_change_is_not_stable(self):
        self.run['inputsStable'] = False
        with self.assertRaisesRegex(ValueError, 'NOT_CLOSED'):
            self.check()

    def test_missing_producer_pins(self):
        self.run['inputHashes'].pop(str(self.root/'scripts/phase_native_producers.py'))
        with self.assertRaisesRegex(ValueError, 'PRODUCER_PINS_MISSING'):
            self.check()

    def test_non_drained_job_is_not_closed(self):
        self.process['naturalShutdownObservation']['outcome'] = 'live-descendant'
        with self.assertRaisesRegex(ValueError, 'ADMISSION_PROCESS'):
            self.check()

    def test_partial_command_is_not_full_admission(self):
        self.process['command'].remove('--all-original-observations')
        with self.assertRaisesRegex(ValueError, 'ADMISSION_COMMAND'):
            self.check()

    def test_changed_stdout(self):
        self.stdout.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'ADMISSION_STREAM'):
            self.check()

    def test_rehashed_stdout_cannot_change_admission(self):
        self.stdout.write_text('{}'); self.process['stdoutSha256'] = self.hash(self.stdout)
        with self.assertRaisesRegex(ValueError, 'OUTPUT_CHANGED'):
            self.check()

    def test_boolean_counter_is_not_completed_count(self):
        self.run['total'] = True
        with self.assertRaisesRegex(ValueError, 'NOT_CLOSED'):
            self.check()

    def test_physical_review_rejects_changed_source(self):
        check = object.__new__(OriginalCoverage)
        check.root, check.hashes = self.root, InputSnapshot()
        check.contract = {'currentSourceReview': self.save('physical.json', {
            'sourceFilesConfirmed': 2, 'sourceFilesTotal': 2,
            'sourceHashes': {'source.cs': 'D'*64, 'source.slg': 'F'*64}})}
        with self.assertRaisesRegex(ValueError, 'PHYSICAL_SOURCE_REVIEW_CHANGED'):
            check.physical_review(self.sources)

    def test_physical_review_rejects_incomplete_count(self):
        check = object.__new__(OriginalCoverage)
        check.root, check.hashes = self.root, InputSnapshot()
        check.contract = {'currentSourceReview': self.save('physical.json', {
            'sourceFilesConfirmed': 1, 'sourceFilesTotal': 2,
            'sourceHashes': self.sources['managed'] | self.sources['selfhost']})}
        with self.assertRaisesRegex(ValueError, 'PHYSICAL_SOURCE_REVIEW_CHANGED'):
            check.physical_review(self.sources)


class ModelDispatchControls(unittest.TestCase):
    def test_common_records_retain_canonical_build_links(self):
        check = object.__new__(OriginalCoverage)
        check.manifest = {'compilerBinaries': {'managed': {'path': 'compiler.dll', 'sha256': 'A'*64}},
            'buildViews': {'managed': {'path': 'build.json', 'sha256': 'B'*64}},
            'requiredOriginalScopeBindings': {}, 'reviewedInventory': {}}
        check.contract = {'admissionRecord': {}, 'admissionExecution': {}}
        check.contract_path = Path('contract.json')
        check.reference = Mock(return_value={})
        value = check.common({'requiredDecisionIds': ['one']}, {'rows': [{'decisionId': 'one'}]},
            {'managed': {'source.cs': 'C'*64}}, paired=False)
        self.assertEqual(value['compilerBinaries']['managed'], {
            'path': 'compiler.dll', 'sha256': 'A'*64,
            'buildRecord': 'build.json', 'buildRecordSha256': 'B'*64})

    def test_missing_build_link_is_rejected_before_runtime_review(self):
        with self.assertRaisesRegex(authority.PhaseClosureError, 'build linkage missing'):
            authority.preflight_original_scope_builds(
                {'compilerBinaries': {'managed': {'path': 'compiler.dll', 'sha256': 'A'*64}}},
                'semantic-analysis', Path('.'), ('managed',))

    def test_changed_build_record_is_rejected_before_runtime_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'build.json').write_text('{}')
            with self.assertRaisesRegex(authority.PhaseClosureError, 'build record changed'):
                authority.preflight_original_scope_builds({'compilerBinaries': {'managed': {
                    'path': 'compiler.dll', 'sha256': 'A'*64,
                    'buildRecord': 'build.json', 'buildRecordSha256': 'B'*64}}},
                    'semantic-analysis', root, ('managed',))

    def test_versioned_original_scope_uses_new_consumer(self):
        record = {'executionEvidenceModel': MODEL}
        with patch('phase_original_coverage.validate_canonical', return_value=True) as verify:
            self.assertTrue(authority.validate_phase_observation_model(Path('.'), {}, record, record))
            verify.assert_called_once_with(Path('.'), {})

    def test_legacy_records_keep_existing_consumer(self):
        with patch('verification_phase_observations.validate_canonical', return_value=False) as verify:
            self.assertFalse(authority.validate_phase_observation_model(Path('.'), {}, {}, {}))
            verify.assert_called_once_with(Path('.'), {})

    def test_mixed_models_are_rejected(self):
        with self.assertRaisesRegex(authority.PhaseClosureError, 'models differ'):
            authority.validate_phase_observation_model(Path('.'), {}, {}, {'executionEvidenceModel': MODEL})

    def test_unknown_model_stays_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record = {'executionEvidenceModel': 'unknown'}
            (root/'managed.json').write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, 'UNKNOWN_OBSERVATION_MODEL'):
                authority.validate_phase_observation_model(root,
                    {'managedFirstRecord': 'managed.json', 'pairedRecord': 'paired.json'}, record, record)


if __name__ == '__main__':
    unittest.main()
