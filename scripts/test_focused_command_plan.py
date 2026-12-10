"""Keep the legacy focused plan's inputs, exit authority and budget explicit."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
SPEC = importlib.util.spec_from_file_location('focused_command_plan', ROOT / 'scripts/run-focused-command-plan.py')
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='focused-plan-contract-', dir=ROOT / 'artifacts/scratch')
        self.folder = Path(self.temp.name).resolve()
        self.assertTrue(self.folder.is_relative_to((ROOT / 'artifacts/scratch').resolve()))
        self.source = self.folder / 'input.slg'
        self.source.write_text('main {}', encoding='utf-8')
        self.exit_contract = self.folder / 'exit.json'
        self.exit_contract.write_text(json.dumps({'cases': [{'id': 'one', 'exit': 1}]}), encoding='utf-8')
        self.golden = self.folder / 'original.stderr'
        self.golden.write_text('expected error', encoding='utf-8')
        self.plan_path = self.folder / 'plan.json'
        self.plan = dict(schemaVersion=1, mode='paired', scope='test', total=1,
            totalBudgetSeconds=119, output=str(self.folder / 'output'), reusableDirectories=[],
            inputHashes={str(p): runner.sha(p) for p in [self.source, self.exit_contract, self.golden]},
            cases=[dict(case=dict(id='one', source=str(self.source), expectedBuildExit=1),
                        steps=[dict(kind='build', command=[sys.executable, '-c', 'raise SystemExit(1)'],
                                    expectedExit=1, originalLog=str(self.golden))])])

    def tearDown(self):
        self.assertTrue(self.folder.resolve().is_relative_to((ROOT / 'artifacts/scratch').resolve()))
        self.temp.cleanup()

    def check(self, plan=None):
        self.plan_path.write_text(json.dumps(self.plan if plan is None else plan), encoding='utf-8')
        with patch.object(runner.VerificationExecution, 'run') as child:
            try:
                return runner.validate_plan(self.plan_path)
            finally:
                child.assert_not_called()

    def test_valid_pinned_plan(self):
        _, pins = self.check()
        self.assertIn(str(self.exit_contract), pins)

    def test_input_drift_before_child(self):
        self.source.write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'INPUT_DRIFT'):
            self.check()

    def test_observed_exit_cannot_authorize_failure(self):
        self.exit_contract.write_text(json.dumps({'cases': [{'id': 'one', 'exit': 0}]}), encoding='utf-8')
        self.plan['inputHashes'][str(self.exit_contract)] = runner.sha(self.exit_contract)
        with self.assertRaisesRegex(ValueError, 'EXIT_AUTHORITY'):
            self.check()

    def test_missing_original_stream_before_child(self):
        self.plan['cases'][0]['steps'][0]['originalLog'] = str(self.folder / 'missing.stderr')
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_STREAM'):
            self.check()

    def test_output_boundary_before_child(self):
        self.plan['output'] = str(ROOT / 'src' / 'unowned-output')
        with self.assertRaisesRegex(ValueError, 'OUTPUT_BOUNDARY'):
            self.check()

    def test_approved_external_output_uses_existing_execution_guards(self):
        import completed_artifact_plan as artifacts
        from verification_focused_proof import command_plan_observations

        base = Path(tempfile.gettempdir()).resolve()
        with tempfile.TemporaryDirectory(prefix='focused-plan-external-', dir=base) as temporary:
            allowed = Path(temporary).resolve()
            self.assertTrue(allowed.is_relative_to(base))
            self.assertFalse(allowed.is_relative_to(ROOT / 'artifacts'))
            output = allowed / 'result'
            self.plan['output'] = str(output)
            step = self.plan['cases'][0]['steps'][0]
            step['command'] = [sys.executable, '-c', 'import sys; sys.stderr.write("expected error"); sys.exit(1)']
            self.plan_path.write_text(json.dumps(self.plan), encoding='utf-8')

            with patch.object(artifacts, 'external_artifact_root', return_value=allowed):
                self.assertEqual(runner.execute(self.plan_path), 0)
                result = json.loads((output / 'result.json').read_bytes())
                self.assertEqual(result['status'], 'passed')
                self.assertTrue(result['inputsStable'] and result['processesStopped'])
                with patch('subprocess.Popen', side_effect=AssertionError('READ_ONLY_MUST_NOT_EXECUTE')):
                    observed = command_plan_observations(output / 'result.json', self.plan_path)
                    self.assertEqual(observed['completed'], 1)
                    self.assertEqual(observed['record']['path'], (output / 'result.json').as_posix())
                    self.golden.write_text('changed oracle', encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, 'COMMAND_PLAN_INPUT_CHANGED'):
                        command_plan_observations(output / 'result.json', self.plan_path)
                with self.assertRaisesRegex(ValueError, 'OUTPUT_BOUNDARY'):
                    self.check()

    def test_duplicate_case_before_child(self):
        self.plan['cases'].append(copy.deepcopy(self.plan['cases'][0]))
        self.plan['total'] = 2
        with self.assertRaisesRegex(ValueError, 'CASE_IDS'):
            self.check()

    def test_unsupported_step_before_child(self):
        self.plan['cases'][0]['steps'][0]['kind'] = 'fallback'
        with self.assertRaisesRegex(ValueError, 'STEP'):
            self.check()

    def test_invalid_budget_before_child(self):
        for value in [0, -1, True, float('inf')]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'BUDGET'):
                self.check({**self.plan, 'totalBudgetSeconds': value})


class ClosedPlanObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import verification_focused_proof as consumer
        cls.consumer = consumer
        cls.plan = ROOT / 'artifacts/verification/current/source-semantic-analysis/recursive-layout-intake/native-negative7-plan.json'
        cls.record = ROOT / 'artifacts/verification/runs/0136fee7f156/recursive-layout/native-negative7/result.json'

    def test_original_seven_rejections_without_executing_a_process(self):
        with patch('subprocess.Popen', side_effect=AssertionError('READ_ONLY_MUST_NOT_EXECUTE')):
            result = self.consumer.command_plan_observations(self.record, self.plan)
        self.assertEqual(result['completed'], 7)
        self.assertEqual(result['aggregateBudgetSeconds'], 119)
        self.assertEqual(result['newCompilerInvocations'], 0)

    def test_changed_budget_is_rejected(self):
        original = self.consumer.read
        def changed(path):
            value = original(path)
            if Path(path) == self.plan:
                value['totalBudgetSeconds'] = 120
            return value
        with patch.object(self.consumer, 'read', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'COMMAND_PLAN_NOT_CLOSED'):
                self.consumer.command_plan_observations(self.record, self.plan)

    def test_changed_static_exit_is_rejected(self):
        original = self.consumer.read
        def changed(path):
            value = original(path)
            if Path(path) == self.plan:
                value['cases'][0]['steps'][0]['expectedExit'] = 0
            return value
        with patch.object(self.consumer, 'read', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'COMMAND_PLAN_STATIC_EXIT_CHANGED'):
                self.consumer.command_plan_observations(self.record, self.plan)

    def test_changed_command_is_rejected(self):
        original = self.consumer.closed_processes
        def changed(proof, path, hashes):
            value = copy.deepcopy(original(proof, path, hashes))
            next(iter(value.values()))['command'][-2] = '-O0'
            return value
        with patch.object(self.consumer, 'closed_processes', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'COMMAND_PLAN_COMMAND_OR_EXIT_CHANGED'):
                self.consumer.command_plan_observations(self.record, self.plan)

    def test_missing_process_is_rejected(self):
        original = self.consumer.closed_processes
        def changed(proof, path, hashes):
            value = original(proof, path, hashes)
            value.pop(next(iter(value)))
            return value
        with patch.object(self.consumer, 'closed_processes', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'COMMAND_PLAN_PROCESS_MISSING'):
                self.consumer.command_plan_observations(self.record, self.plan)


if __name__ == '__main__':
    unittest.main()
