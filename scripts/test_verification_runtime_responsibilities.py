"""Legacy compiler rotation never changes program or observation requirements."""
import copy
from pathlib import Path
import unittest

from verification_runtime_responsibilities import (case_binding, expected_managed_identity,
    observation_links, original_record_links)


class RuntimeResponsibilityControls(unittest.TestCase):
    def setUp(self):
        self.before = {'id': 'sample', 'source': 'old.slg', 'exit': 0, 'stderr': '', 'stdout': '7'}
        self.after = {**self.before, 'source': 'current.slg'}
        self.old_pins = {'old.slg': 'A'*64}
        self.new_pins = {'current.slg': 'A'*64}
        self.live = dict(self.new_pins)
        self.old = self.record(self.before)
        self.current = self.record(self.after)

    def record(self, case):
        output = Path('run')/case['id']/'probe.exe'
        return {'cases': [{'id': case['id'], 'status': 'passed', 'passed': True,
            'buildExit': 0, 'buildStderr': '', 'runExit': 0, 'runStdout': '7', 'runStderr': ''}],
            'processes': [{'command': ['compiler.exe', 'build', case['source'], '-o', str(output),
                '--target', 'windows-x64', '-O1', '--jobs', '1', '--llvm', '.tools/llvm-22.1.8'],
                'exit': 0, 'shutdownConfirmed': True, 'naturalShutdownObservation': {'outcome': 'drained'},
                'startedAtUtc': '2026-11-16T00:00:00+00:00', 'finishedAtUtc': '2026-11-16T00:00:01+00:00'}]}

    @staticmethod
    def normalize(name):
        return str(name).replace('\\', '/')

    def verify(self):
        return case_binding(self.before, self.after, self.old, self.current,
            self.old_pins, self.new_pins, self.normalize, lambda name: self.live[name])

    def test_relocated_exact_program_keeps_static_oracle_and_profile(self):
        result = self.verify()
        self.assertEqual(result['sourceHashes'], ['A'*64])
        self.assertEqual(result['observedBuildProfile']['optimizationArguments'], ['-O1'])
        self.assertIsNone(result['originalRecordedCaseBudgetSeconds'])

    def test_changed_expected_output_rejected(self):
        self.after['stdout'] = '8'
        with self.assertRaisesRegex(ValueError, 'STATIC_ORACLE_CHANGED'):
            self.verify()

    def test_redundant_warning_count_agrees_with_exact_stderr(self):
        self.before['warnings'] = self.after['warnings'] = 0
        self.verify()

    def test_original_explicit_expected_build_exit_spelling(self):
        for case in (self.before, self.after):
            case['expectedBuildExit'] = case.pop('exit')
        self.verify()

    def test_conflicting_build_exit_spellings_are_rejected(self):
        self.before['expectedBuildExit'] = self.after['expectedBuildExit'] = 1
        with self.assertRaisesRegex(ValueError, 'CONFLICTING_COMPILE_ORACLE'):
            self.verify()

    def tool_projection(self):
        command = self.old['processes'][0]['command']
        i = command.index('--llvm')
        del command[i:i+2]
        name = '.tools/llvm-22.1.8/bin/clang.exe'
        self.old_pins[name] = self.new_pins[name] = self.live[name] = 'F'*64
        return {'path': name, 'sha256': 'F'*64}

    def test_explicit_llvm_path_requires_original_actual_tool_image_pin(self):
        projection = self.tool_projection()
        result = case_binding(self.before, self.after, self.old, self.current,
            self.old_pins, self.new_pins, self.normalize, lambda n: self.live[n], llvm_projection=projection)
        self.assertIsNone(result['observedBuildProfile']['llvmArgument'])
        self.assertEqual(result['explicitLlvmPathBoundToOriginalToolInput'], projection)

    def test_unknown_original_tool_cannot_be_invented_from_current_path(self):
        projection = self.tool_projection()
        del self.old_pins[projection['path']]
        with self.assertRaisesRegex(ValueError, 'LLVM_PATH_PROJECTION_NOT_SAME_TOOL'):
            case_binding(self.before, self.after, self.old, self.current,
                self.old_pins, self.new_pins, self.normalize, lambda n: self.live[n], llvm_projection=projection)

    def test_changed_llvm_binary_cannot_be_exempted_as_a_path_change(self):
        projection = self.tool_projection()
        self.old_pins[projection['path']] = 'E'*64
        with self.assertRaisesRegex(ValueError, 'LLVM_PATH_PROJECTION_NOT_SAME_TOOL'):
            case_binding(self.before, self.after, self.old, self.current,
                self.old_pins, self.new_pins, self.normalize, lambda n: self.live[n], llvm_projection=projection)

    def test_warning_count_cannot_contradict_exact_stderr(self):
        self.before['warnings'] = self.after['warnings'] = 1
        with self.assertRaisesRegex(ValueError, 'WARNING_ORACLE_CONFLICT'):
            self.verify()

    def test_boolean_warning_count_is_not_an_integer_contract(self):
        self.before['warnings'] = self.after['warnings'] = False
        with self.assertRaisesRegex(ValueError, 'WARNING_ORACLE_CONFLICT'):
            self.verify()

    def test_original_string_refs_keep_explicit_hash_refs(self):
        plan = {'originalRecords': {'managed': {'path': 'a', 'sha256': 'A'},
                                   'paired': {'path': 'b', 'sha256': 'B'}},
                'originalRecordFields': {'managed': 'managedFirst', 'paired': 'paired'}}
        original_record_links(plan, {'managedFirst': 'a', 'paired': 'b'})
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_PAIR_SCOPE'):
            original_record_links(plan, {'managedFirst': 'b', 'paired': 'a'})

    def test_parts_require_exact_qualification_and_manifest_union(self):
        parts = [{'qualificationField': 'focused.' + field, 'proof': {'path': 'p'+str(i)},
                  'manifest': {'path': 'm'+str(i)}}
                 for i, field in enumerate(('managedAdmission', 'nativeAdmission'))]
        plan = {'currentObservationParts': parts}
        qualification = {'focused': {p['qualificationField'].split('.')[1]: p['proof'] for p in parts}}
        records = {}
        for i, part in enumerate(parts):
            records[part['proof']['path']] = {'manifest': part['manifest']}
            records[part['manifest']['path']] = {'records': [i]}
        linked = lambda ref: records[ref['path']]
        observation_links(plan, qualification, {'records': [0, 1]}, linked)
        with self.assertRaisesRegex(ValueError, 'OBSERVATION_PART_UNION'):
            observation_links(plan, qualification, {'records': [0]}, linked)
        qualification['focused']['nativeAdmission'] = {'path': 'different'}
        with self.assertRaisesRegex(ValueError, 'QUALIFICATION_LINK'):
            observation_links(plan, qualification, {'records': [0, 1]}, linked)

    def test_changed_program_rejected(self):
        self.live['current.slg'] = self.new_pins['current.slg'] = 'B'*64
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
            self.verify()

    def test_changed_runtime_arguments_rejected(self):
        self.after['arguments'] = ['different']
        with self.assertRaisesRegex(ValueError, 'STATIC_ORACLE_CHANGED'):
            self.verify()

    def test_changed_optimization_rejected(self):
        command = self.current['processes'][0]['command']
        command[command.index('-O1')] = '-O2'
        with self.assertRaisesRegex(ValueError, 'OBSERVED_BUILD_PROFILE_CHANGED'):
            self.verify()

    def test_changed_build_jobs_rejected(self):
        command = self.current['processes'][0]['command']
        command[command.index('--jobs') + 1] = '4'
        with self.assertRaisesRegex(ValueError, 'OBSERVED_BUILD_PROFILE_CHANGED'):
            self.verify()

    def test_absent_build_flags_remain_absent_without_invented_defaults(self):
        for record in (self.old, self.current):
            command = record['processes'][0]['command']
            command.remove('-O1')
            index = command.index('--jobs')
            del command[index:index+2]
        result = self.verify()
        self.assertEqual(result['observedBuildProfile']['optimizationArguments'], [])
        self.assertIsNone(result['observedBuildProfile']['jobsArgument'])

    def test_additional_source_order_rejected(self):
        self.before['additionalSources'] = ['a.slg', 'b.slg']
        self.after['additionalSources'] = ['b-copy.slg', 'a-copy.slg']
        self.old_pins.update({'a.slg': 'B'*64, 'b.slg': 'C'*64})
        self.new_pins.update({'b-copy.slg': 'C'*64, 'a-copy.slg': 'B'*64})
        self.live.update(self.new_pins)
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
            self.verify()

    def test_unknown_oracle_not_silently_ignored(self):
        self.before['unhandledAssertion'] = self.after['unhandledAssertion'] = True
        with self.assertRaisesRegex(ValueError, 'UNKNOWN_CASE_ORACLE'):
            self.verify()

    def test_recorded_original_output_must_match_original_static_oracle(self):
        self.old['cases'][0]['runStdout'] = '8'
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_RUNTIME_ORACLE'):
            self.verify()

    def test_unclosed_original_process_rejected(self):
        self.old['processes'][0]['shutdownConfirmed'] = False
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_PROCESS_NOT_CLOSED'):
            self.verify()

    def test_duplicated_original_build_process_rejected(self):
        self.old['processes'].append(copy.deepcopy(self.old['processes'][0]))
        with self.assertRaisesRegex(ValueError, 'BUILD_PROCESS_SCOPE'):
            self.verify()

    def test_original_and_current_dll_metadata_check_their_own_inputs(self):
        for name, digest in (('old.exe', 'A'*64), ('current.exe', 'B'*64)):
            record = {'managedCompiler': name, 'managedCompilerDllSha256': digest}
            contract = {'expectedManagedDllSha256': digest}
            inputs = {str(Path(name).with_suffix('.dll')): digest}
            self.assertEqual(expected_managed_identity(record, contract, inputs, self.normalize), digest)

    def test_old_expectation_cannot_cover_a_different_current_dll(self):
        record = {'managedCompiler': 'current.exe', 'managedCompilerDllSha256': 'B'*64}
        with self.assertRaisesRegex(ValueError, 'EXPECTED_COMPILER_IDENTITY'):
            expected_managed_identity(record, {'expectedManagedDllSha256': 'A'*64},
                                      {'current.dll': 'B'*64}, self.normalize)

    def test_metadata_without_matching_actual_input_pin_rejected(self):
        record = {'managedCompiler': 'current.exe', 'managedCompilerDllSha256': 'B'*64}
        with self.assertRaisesRegex(ValueError, 'EXPECTED_COMPILER_IDENTITY'):
            expected_managed_identity(record, {}, {}, self.normalize)

    def production_fixture(self, *, add=False):
        self.before['additionalSources'] = ['selfhost/a.slg']
        self.after['additionalSources'] = ['selfhost/a.slg'] + (['selfhost/b.slg'] if add else [])
        self.old_pins['selfhost/a.slg'] = 'B'*64
        self.new_pins['selfhost/a.slg'] = self.live['selfhost/a.slg'] = 'C'*64
        if add:
            self.new_pins['selfhost/b.slg'] = self.live['selfhost/b.slg'] = 'D'*64
        for record, case in ((self.old, self.before), (self.current, self.after)):
            command = record['processes'][0]['command']
            command[2:3] = [case['source'], *case['additionalSources']]

    def verify_production(self, permission):
        return case_binding(self.before, self.after, self.old, self.current,
            self.old_pins, self.new_pins, self.normalize, lambda name: self.live[name], production=permission)

    def test_declared_current_production_implementation_keeps_original_program(self):
        self.production_fixture()
        result = self.verify_production({'selfhost/a.slg': 'C'*64})
        self.assertEqual(result['versionedProductionDependencies'], ['selfhost/a.slg'])
        self.assertEqual(result['sourceHashes'][0], 'A'*64)

    def test_new_declared_compiler_module_preserves_original_module_order(self):
        self.production_fixture(add=True)
        result = self.verify_production({'selfhost/a.slg': 'C'*64, 'selfhost/b.slg': 'D'*64})
        self.assertEqual(result['versionedProductionDependencies'], ['selfhost/a.slg', 'selfhost/b.slg'])

    def test_production_versioning_never_changes_primary_program(self):
        self.production_fixture()
        self.live['current.slg'] = self.new_pins['current.slg'] = 'E'*64
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
            self.verify_production({'selfhost/a.slg': 'C'*64, 'current.slg': 'E'*64})

    def test_changed_production_module_requires_exact_explicit_permission(self):
        self.production_fixture()
        with self.assertRaisesRegex(ValueError, 'UNREVIEWED_PRODUCTION_SOURCE_CHANGE'):
            self.verify_production({})

    def test_fixture_cannot_be_disguised_as_production_implementation(self):
        self.production_fixture()
        self.after['additionalSources'].append('examples/injected.slg')
        self.live['examples/injected.slg'] = self.new_pins['examples/injected.slg'] = 'E'*64
        with self.assertRaisesRegex(ValueError, 'UNREVIEWED_PRODUCTION_SOURCE_CHANGE'):
            self.verify_production({'selfhost/a.slg': 'C'*64, 'examples/injected.slg': 'E'*64})

    def test_original_production_dependency_cannot_be_removed(self):
        self.production_fixture()
        self.after['additionalSources'] = []
        with self.assertRaisesRegex(ValueError, 'PRODUCTION_SOURCE_ORDER_CHANGED'):
            self.verify_production({'selfhost/a.slg': 'C'*64})

    def test_original_relative_production_order_cannot_be_changed(self):
        self.production_fixture(add=True)
        self.before['additionalSources'].append('selfhost/b.slg')
        self.old_pins['selfhost/b.slg'] = 'D'*64
        self.after['additionalSources'].reverse()
        with self.assertRaisesRegex(ValueError, 'PRODUCTION_SOURCE_ORDER_CHANGED'):
            self.verify_production({'selfhost/a.slg': 'C'*64})


if __name__ == '__main__':
    unittest.main()
