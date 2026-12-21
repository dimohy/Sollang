"""Native build admission must consume the actual current CSharp proof."""
import copy
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest


admit = runpy.run_path(str(Path(__file__).with_name('build-focused-source-emitter.py')))[
    'managed_reference_inputs']
plans = runpy.run_path(str(Path(__file__).with_name('build-focused-source-emitter.py')))[
    'diagnostics_plans']
validate_link = runpy.run_path(str(Path(__file__).with_name('build-focused-source-emitter.py')))[
    'validate_link_output']


class SourceLinkOutputTests(unittest.TestCase):
    def observation(self, count, **changes):
        result = dict(status='passed', mode='link', optimization='-O2',
                      maximumWorkers=24, resolvedWorkerLimit=20,
                      compilerAssemblySha256='A' * 64)
        result.update(changes)
        lines = [f'[native {index}/{count}] optimized partition'
                 for index in range(1, count + 1)]
        return '\n'.join([*lines, json.dumps(result)])

    def test_numeric_emission_may_link_two_partitions_with_one_worker(self):
        output = self.observation(2, optimization='-O1', maximumWorkers=1, resolvedWorkerLimit=1)
        self.assertEqual(validate_link(output, 'A' * 64, '-O1', 1)['resolvedWorkerLimit'], 1)
        for changed in (output.replace('"maximumWorkers": 1', '"maximumWorkers": true'),
                        output.replace('"resolvedWorkerLimit": 1', '"resolvedWorkerLimit": 2'),
                        output.replace('[native 2/2]', '[native 1/2]')):
            with self.assertRaises(ValueError):
                validate_link(changed, 'A' * 64, '-O1', 1)

    def test_actual_partition_count_is_independent_of_requested_workers(self):
        for count in (0, 6, 20, 24, 32):
            with self.subTest(count=count):
                self.assertEqual(validate_link(self.observation(count), 'A' * 64, '-O2', 24)['status'], 'passed')

    def test_missing_duplicate_and_inconsistent_partition_lines_fail(self):
        original = self.observation(20)
        lines = original.splitlines()
        for changed in (lines[1:], [lines[0], *lines],
                        [line.replace('/20]', '/24]') for line in lines],
                        ['unrecognized link output', *lines]):
            with self.assertRaisesRegex(ValueError, 'PARTITION_OUTPUT_INVALID'):
                validate_link('\n'.join(changed), 'A' * 64, '-O2', 24)

    def test_link_result_retains_compiler_options_and_worker_checks(self):
        for change in (dict(status='failed'), dict(mode='probe'),
                       dict(optimization='-O1'), dict(maximumWorkers=20),
                       dict(compilerAssemblySha256='B' * 64),
                       dict(resolvedWorkerLimit=0), dict(resolvedWorkerLimit=25)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'RESULT_INVALID'):
                validate_link(self.observation(20, **change), 'A' * 64, '-O2', 24)


class SourceBuildDiagnosticsAdmissionTests(unittest.TestCase):
    def test_missing_plan_keeps_sampling_opt_in(self):
        self.assertEqual(plans(None, True, {}), {})

    def test_all_selected_phases_are_required_with_exact_deadlines(self):
        budget = dict(emissionTimeoutSeconds=180, linkTimeoutSeconds=240)
        phase = lambda name, timeout: dict(stage=name, softLimitSeconds=10,
            hardTimeoutSeconds=timeout, sampleIntervalSeconds=5, maxSamples=60)
        config = dict(schemaVersion=1, phases={key:phase(key, timeout)
            for key,timeout in [('emit',180),('grammar',30),('link',240)]})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'plans.json'
            path.write_text(json.dumps(config))
            self.assertEqual(set(plans(path, True, budget)), {'emit','grammar','link'})
            changed = copy.deepcopy(config)
            changed['phases']['link']['hardTimeoutSeconds'] = 1200
            path.write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, 'TIMEOUT_MISMATCH'):
                plans(path, True, budget)
            del config['phases']['emit']
            path.write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError, 'PHASES_INVALID'):
                plans(path, True, budget)

    def test_combined_plan_cannot_enable_separated_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'plans.json'
            config = dict(schemaVersion=1, phases=dict(build=dict(stage='build',
                softLimitSeconds=60, hardTimeoutSeconds=180, sampleIntervalSeconds=5, maxSamples=40)))
            path.write_text(json.dumps(config))
            self.assertEqual(set(plans(path, False, dict(timeoutSeconds=180))), {'build'})
            with self.assertRaisesRegex(ValueError, 'PHASES_INVALID'):
                plans(path, True, dict(emissionTimeoutSeconds=180, linkTimeoutSeconds=240))


class ManagedReferenceAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.producer = self.root / 'scripts/verify-managed-first-fixture.py'
        self.producer.parent.mkdir()
        self.producer.write_text('test producer identity', encoding='utf-8')
        self.contract = self.root / 'contract.json'
        source = 'main {\n    "one" -> println\n}\n'
        self.source = self.root / 'one.slg'
        self.source.write_bytes(source.encode())
        expected = dict(exitCode=0, stdout=source, stderr='')
        self.contract.write_text(json.dumps(dict(schemaVersion=1, cases=[dict(
            id='one', mode='format-stdin', source=source, expected=expected)])))
        pins = {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest().upper()
                for p in (self.producer, self.contract, self.source)}
        self.record = dict(status='passed', phase='managed-first', inputsStable=True,
                           contract=str(self.contract), inputHashesStart=pins,
                           inputHashesEnd=copy.deepcopy(pins), cases=[dict(
                               id='one', passed=True, observed=expected,
                               sourceSha256=pins[str(self.source.resolve())])])
        self.path = self.root / 'result.json'

    def check(self, record=None):
        self.path.write_text(json.dumps(record or self.record), encoding='utf-8')
        return admit(self.path, self.root)

    def test_legacy_formatter_proof_uses_actual_oracles_and_pins(self):
        record, inputs = self.check()
        self.assertEqual(record['cases'][0]['observed']['exitCode'], 0)
        self.assertIn(self.producer, inputs)

    def test_canonical_proof_remains_supported(self):
        record = dict(status='passed', inputsStable=True, processesStopped=True,
                      completed=1, total=1, inputHashes=self.record['inputHashesStart'])
        self.assertEqual(self.check(record)[0]['completed'], 1)
        for key, value in [('processesStopped', False), ('total', True), ('completed', 0)]:
            with self.subTest(key=key):
                changed = dict(record, **{key: value})
                with self.assertRaisesRegex(ValueError, 'INCOMPLETE'):
                    self.check(changed)

    def test_passed_flag_cannot_override_changed_oracle(self):
        self.record['cases'][0]['observed'] = dict(exitCode=0, stdout='wrong', stderr='')
        with self.assertRaisesRegex(ValueError, 'ORACLE_MISMATCH'):
            self.check()

    def test_stale_source_and_different_end_pins_are_rejected(self):
        self.source.write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED'):
            self.check()
        self.record['inputHashesEnd'] = {}
        with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED'):
            self.check()

    def test_missing_producer_is_not_a_fallback_to_unverified_results(self):
        for key in ('inputHashesStart', 'inputHashesEnd'):
            self.record[key].pop(str(self.producer.resolve()))
        with self.assertRaisesRegex(ValueError, 'PRODUCER_MISSING'):
            self.check()

    def test_contract_source_must_match_the_materialized_proof_input(self):
        contract = json.loads(self.contract.read_text())
        source = contract['cases'][0]['source'] + '# changed source\n'
        contract['cases'][0]['source'] = source
        self.contract.write_text(json.dumps(contract))
        for key in ('inputHashesStart', 'inputHashesEnd'):
            self.record[key][str(self.contract.resolve())] = hashlib.sha256(
                self.contract.read_bytes()).hexdigest().upper()
        self.record['cases'][0]['sourceSha256'] = hashlib.sha256(source.encode()).hexdigest().upper()
        with self.assertRaisesRegex(ValueError, 'ORACLE_MISMATCH'):
            self.check()

    def test_duplicate_or_incomplete_case_sets_are_rejected(self):
        self.record['cases'].append(copy.deepcopy(self.record['cases'][0]))
        with self.assertRaisesRegex(ValueError, 'CASES_INVALID'):
            self.check()

    def test_failed_or_unknown_producer_protocol_is_rejected(self):
        self.record['status'] = 'failed'
        with self.assertRaisesRegex(ValueError, 'PROOF_FAILED'):
            self.check()
        self.record.update(status='passed', phase='other')
        with self.assertRaisesRegex(ValueError, 'UNSUPPORTED'):
            self.check()


if __name__ == '__main__':
    unittest.main()
