import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from phase_type_coverage import MODEL, TypeCoverage, equivalent_refresh, responsibility_partition
from verification_source_responsibilities import SOURCE_ONLY_TYPE_IDS


class TypeResponsibilityCoverageTests(unittest.TestCase):
    def setUp(self):
        self.source = sorted(SOURCE_ONLY_TYPE_IDS)
        self.units = [{'decisionId': 'type-commit.runtime-' + str(i),
                       'completed': 1, 'total': 1, 'phaseCompletionCredit': 0}
                      for i in range(42)]
        self.inventory = {'requiredDecisionIds': self.source + [u['decisionId'] for u in self.units]}

    def check(self, inventory=None, source=None, units=None):
        responsibility_partition(self.inventory if inventory is None else inventory,
                                 self.source if source is None else source,
                                 self.units if units is None else units)

    def test_all_original_obligation_kinds_are_accepted(self):
        self.check()

    def test_missing_runtime_scope_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_RESPONSIBILITY_SCOPE'):
            self.check(units=self.units[:-1])

    def test_duplicate_cannot_replace_missing_scope(self):
        units = copy.deepcopy(self.units)
        units[-1] = units[0]
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_RESPONSIBILITY_SCOPE'):
            self.check(units=units)

    def test_runtime_cannot_be_reclassified_as_source_review(self):
        source = self.source[:-1] + [self.units[0]['decisionId']]
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_RESPONSIBILITY_SCOPE'):
            self.check(source=source)

    def test_changed_original_scope_is_rejected(self):
        inventory = copy.deepcopy(self.inventory)
        inventory['requiredDecisionIds'][-1] = 'type-commit.unrelated'
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_RESPONSIBILITY_SCOPE'):
            self.check(inventory=inventory)

    def test_partial_or_boolean_completion_is_rejected(self):
        for field, value in [('completed', 0), ('completed', True), ('total', 2), ('phaseCompletionCredit', 1)]:
            with self.subTest(field=field, value=value):
                units = copy.deepcopy(self.units)
                units[0][field] = value
                with self.assertRaisesRegex(ValueError, 'RESPONSIBILITY_NOT_COMPLETE'):
                    self.check(units=units)

    def test_refresh_cannot_change_original_oracle_or_limits(self):
        original = {'status': 'verified', 'negativeRejections': 12, 'limits': ['phase pending']}
        for field, value in [('status', 'partial'), ('negativeRejections', 0), ('limits', [])]:
            refreshed = {**original, field: value}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'REFRESH_RESULT_CHANGED'):
                equivalent_refresh(original, refreshed, 'original-proof.json')

    def test_only_named_workflow_observer_may_advance_its_read_time(self):
        old = {'status': 'passed', 'rows': [{'workflow': 'cache', 'status': 'completed'}], 'observedAtUtc': 'old'}
        new = {**old, 'observedAtUtc': 'new'}
        name = 'placement-existing-workflows-current-read-supervised.json'
        equivalent_refresh(old, new, name)
        with self.assertRaisesRegex(ValueError, 'REFRESH_RESULT_CHANGED'):
            equivalent_refresh(old, new, 'another-proof.json')
        with self.assertRaisesRegex(ValueError, 'REFRESH_RESULT_CHANGED'):
            equivalent_refresh(old, {**new, 'rows': []}, name)


class ClosedRefreshControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest().upper()
        self.original = self.save('original.json', {'status': 'verified', 'decisionIds': ['one']})
        self.save('fresh.json', {'status': 'verified', 'decisionIds': ['one']})
        self.source = self.save('source.json', {})
        self.index = self.save('index.json', {})
        self.manifest = {'bindingIndex': self.index, 'sourceContract': self.source,
                         'totalResponsibilities': 49, 'totalJobs': 1,
                         'jobs': [{'expected': self.original, 'refreshed': 'fresh.json'}]}
        self.plan = {'stages': [{'id': 'act', 'actions': [{}], 'checks': [{}]},
                                {'id': 'verify', 'actions': [], 'checks': [{}]}]}
        self.plan_ref = self.save('plan.json', self.plan)
        log = self.root / 'step.log'
        log.write_bytes(b'passed')
        command = {'status': 'passed', 'exitCode': 0, 'stdoutPath': str(log), 'stderrPath': str(log),
                   'stdoutSha256': self.digest(log), 'stderrSha256': self.digest(log)}
        self.state = {'status': 'completed', 'planSha256': self.plan_ref['sha256'],
                      'stages': [{'id': 'act', 'status': 'completed', 'attempts': [
                          {'status': 'passed', 'actions': [command], 'checks': [command]}]},
                          {'id': 'verify', 'status': 'completed', 'attempts': [
                          {'status': 'passed', 'actions': [], 'checks': [command]}]}]}
        self.save('state.json', self.state)
        stdout = self.root / 'run/command.stdout'
        stdout.parent.mkdir()
        stdout.write_bytes(b'passed')
        stderr = stdout.with_suffix('.stderr')
        stderr.write_bytes(b'')
        self.execution = {'status': 'passed', 'completed': 49, 'total': 49, 'refreshJobs': 1,
                          'inputsStable': True, 'processesStopped': True,
                          'newCompilerInvocations': 0, 'newRuntimeExecutions': 0,
                          'inputHashes': {str(self.root/'plan.json'): self.plan_ref['sha256']},
                          'workflow': {'plan': 'plan.json', 'state': 'state.json'},
                          'processes': [{'command': ['node', 'runner', str(self.root/'plan.json'), str(self.root/'state.json')],
                              'exit': 0, 'shutdownConfirmed': True,
                              'naturalShutdownObservation': {'outcome': 'drained'},
                              'startedAtUtc': '2026-11-17T00:00:00+00:00',
                              'finishedAtUtc': '2026-11-17T00:00:01+00:00',
                              'stdoutPath': str(stdout), 'stderrPath': str(stderr),
                              'stdoutSha256': self.digest(stdout), 'stderrSha256': self.digest(stderr)}]}
        self.units = {'units': [{'proof': self.original}]}

    def save(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(json.dumps(value).encode())
        return {'path': name, 'sha256': self.digest(path)}

    def check(self):
        contract = {'schemaVersion': 1, 'phase': 'type-commit', 'executionEvidenceModel': MODEL,
                    'claimsGoalComplete': False, 'bindingIndex': self.index, 'sourceContract': self.source,
                    'refreshManifest': self.save('manifest.json', self.manifest),
                    'refreshExecution': self.save('run/result.json', self.execution)}
        self.save('contract.json', contract)
        return TypeCoverage(self.root, 'contract.json').refresh(self.units)

    def test_closed_refresh_and_exact_original_output_pass(self):
        self.check()

    def test_failed_or_unstable_refresh_cannot_be_promoted(self):
        for key, value in [('status', 'failed'), ('inputsStable', False), ('processesStopped', False),
                           ('completed', 48), ('newCompilerInvocations', 1)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'REFRESH_NOT_CLOSED'):
                original = self.execution[key]
                self.execution[key] = value
                try:
                    self.check()
                finally:
                    self.execution[key] = original

    def test_changed_raw_process_log_is_rejected(self):
        (self.root/'run/command.stdout').write_bytes(b'forged')
        with self.assertRaisesRegex(ValueError, 'PROCESS_STREAM_CHANGED'):
            self.check()

    def test_changed_refreshed_oracle_is_rejected(self):
        self.save('fresh.json', {'status': 'verified', 'decisionIds': []})
        with self.assertRaisesRegex(ValueError, 'REFRESH_RESULT_CHANGED'):
            self.check()

    def test_missing_workflow_action_is_rejected(self):
        self.state['stages'][0]['attempts'][0]['actions'] = []
        self.save('state.json', self.state)
        with self.assertRaisesRegex(ValueError, 'WORKFLOW_STAGE'):
            self.check()

    def test_duplicate_refresh_job_is_rejected(self):
        self.manifest['jobs'].append(self.manifest['jobs'][0])
        with self.assertRaisesRegex(ValueError, 'REFRESH_JOB_SCOPE'):
            self.check()

    def test_unrefreshed_responsibility_cannot_be_added(self):
        self.units['units'].append({'proof': {'path': 'another.json', 'sha256': 'A'*64}})
        with self.assertRaisesRegex(ValueError, 'UNREFRESHED_RESPONSIBILITY'):
            self.check()


if __name__ == '__main__':
    unittest.main()
