import copy
import json
from pathlib import Path
import unittest

from phase_expression_coverage import (
    MODEL, SOURCE_IDS, RUNTIME_IDS, RUNTIME_KINDS, ExpressionCoverage,
    original_reader_command, responsibility_partition,
)
import test_phase_type_coverage as type_tests


class OriginalExpressionPartitionTests(unittest.TestCase):
    def setUp(self):
        self.inventory = {'requiredDecisionIds': sorted(SOURCE_IDS | RUNTIME_IDS)}
        self.units = [{'decisionId': name,
                       'kind': 'original-named-source-registration' if name in SOURCE_IDS
                               else RUNTIME_KINDS[name],
                       'completed': 1, 'total': 1, 'phaseCompletionCredit': 0}
                      for name in self.inventory['requiredDecisionIds']]

    def test_complete_original24(self):
        responsibility_partition(self.inventory, self.units)

    def test_missing_or_duplicate_cannot_replace_original_scope(self):
        for units in (self.units[:-1], self.units[:-1] + self.units[:1]):
            with self.assertRaisesRegex(ValueError, 'ORIGINAL_RESPONSIBILITY_SCOPE'):
                responsibility_partition(self.inventory, units)

    def test_runtime_reclassification_is_rejected(self):
        units = copy.deepcopy(self.units)
        next(u for u in units if u['decisionId'] in RUNTIME_IDS)['kind'] = 'original-named-source-registration'
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_RESPONSIBILITY_SCOPE'):
            responsibility_partition(self.inventory, units)

    def test_even_consistent_renaming_of_original_inventory_is_rejected(self):
        inventory, units = copy.deepcopy(self.inventory), copy.deepcopy(self.units)
        inventory['requiredDecisionIds'][0] = units[0]['decisionId'] = 'expression-lowering.unrelated'
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_RESPONSIBILITY_SCOPE'):
            responsibility_partition(inventory, units)

    def test_partial_boolean_and_premature_credit_are_rejected(self):
        for field, value in [('completed', 0), ('completed', True), ('total', 2),
                             ('phaseCompletionCredit', 1), ('compilerDefectClosureCredit', 1)]:
            units = copy.deepcopy(self.units)
            units[0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'RESPONSIBILITY_NOT_COMPLETE'):
                responsibility_partition(self.inventory, units)


class ExpressionClosedRefreshTests(type_tests.ClosedRefreshControls):
    """Apply the existing failed/unstable/log/oracle controls to expression."""
    def setUp(self):
        super().setUp()
        self.manifest['sourceContext'] = self.source
        self.manifest['sourceInventory'] = self.source
        self.manifest['totalResponsibilities'] = 24
        self.execution['completed'] = self.execution['total'] = 24
        self.original_command = {'executable': 'python',
            'args': ['-X', 'utf8', '-c', 'original reader', str(self.root/'original.json')],
            'cwd': str(self.root), 'label': 'original scope', 'timeoutMs': 1000}
        origin_plan = self.save('origin-plan.json', {'stages': [{'actions': [self.original_command]}]})
        origin_execution = self.save('origin-execution.json', {
            'status': 'passed', 'inputsStable': True, 'processesStopped': True,
            'inputHashes': {str(self.root/'origin-plan.json'): origin_plan['sha256']}})
        fresh_command = copy.deepcopy(self.original_command)
        fresh_command['args'][4] = str(self.root/'fresh.json')
        fresh_command['label'] = '기존 근거 재검증: original scope'
        self.manifest['jobs'][0].update({
            'projection': 'output-path-only', 'command': fresh_command,
            'origin': {'execution': origin_execution, 'workflow': origin_plan,
                       'stageAndCommand': [0, 'actions', 0]}})
        self.plan['stages'][0]['actions'] = [fresh_command]
        self.plan_ref = self.save('plan.json', self.plan)
        self.state['planSha256'] = self.plan_ref['sha256']
        self.save('state.json', self.state)
        self.execution['inputHashes'][str(self.root/'plan.json')] = self.plan_ref['sha256']

    def check(self):
        contract = {'schemaVersion': 1, 'phase': 'expression-lowering', 'executionEvidenceModel': MODEL,
                    'claimsGoalComplete': False, 'bindingIndex': self.index,
                    'sourceContext': self.source, 'sourceInventory': self.source,
                    'refreshManifest': self.save('manifest.json', self.manifest),
                    'refreshExecution': self.save('run/result.json', self.execution)}
        self.save('contract.json', contract)
        return ExpressionCoverage(self.root, 'contract.json').refresh(self.units)

    def test_substituted_compiler_or_runtime_command_is_rejected(self):
        job = self.manifest['jobs'][0]
        for field, value in [('executable', 'compiler.exe'),
                             ('args', ['run', 'unrelated.slg']), ('timeoutMs', 2000)]:
            command = copy.deepcopy(job['command'])
            command[field] = value
            changed = {**job, 'command': command}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'ORIGINAL_READER_CHANGED'):
                original_reader_command(self.original_command, changed)

    def test_unknown_projection_cannot_change_original_reader(self):
        job = {**self.manifest['jobs'][0], 'projection': 'relax-oracle'}
        with self.assertRaisesRegex(ValueError, 'READER_PROJECTION'):
            original_reader_command(self.original_command, job)

    def test_changed_input_is_rejected(self):
        self.execution['inputHashes'][str(self.root/'original.json')] = 'A'*64
        with self.assertRaisesRegex(ValueError, 'REFRESH_INPUT_CHANGED'):
            self.check()

    def test_unknown_model_or_phase_is_rejected(self):
        for field, value in [('executionEvidenceModel', 'positive-only'), ('phase', 'type-commit')]:
            contract = {'schemaVersion': 1, 'phase': 'expression-lowering',
                        'executionEvidenceModel': MODEL, 'claimsGoalComplete': False, field: value}
            self.save('unsupported.json', contract)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'UNKNOWN_MODEL'):
                ExpressionCoverage(self.root, 'unsupported.json')


if __name__ == '__main__':
    unittest.main()
