"""Original process streams, contracts and budgets remain checked after cleanup."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import verification_checked_source_observations as consumer


def digest(data):
    return hashlib.sha256(data).hexdigest().upper()


class CheckedSourceControls(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.output = self.root/'run'
        self.output.mkdir()
        self.record_path = self.output/'result.json'
        self.contract_path = self.root/'contract.json'
        self.compiler = self.root/'compiler.exe'
        self.dll = self.root/'compiler.dll'
        self.bridge = self.root/'bridge.dll'
        for path in (self.compiler, self.dll, self.bridge, self.root/'producer.slg',
                     self.root/'support.slg', self.root/'positive.slg', self.root/'negative.slg'):
            path.write_bytes(path.name.encode())
        dll_digest = digest(self.dll.read_bytes())
        self.contract = {'schemaVersion': 1, 'harnessBuildOptimization': '-O0', 'harnessBuildJobs': 4,
            'expectedManagedDllSha256': dll_digest, 'windowsLinkBridge': {'bridge': 'bridge.dll'},
            'reusableCheckedProducer': {'id': 'producer', 'source': 'producer.slg',
                'additionalSources': ['support.slg'], 'stdlibSourceOrder': ['support.slg']},
            'cases': []}
        for name, emitted in (('positive', True), ('negative', False)):
            self.contract['cases'].append({'id': name, 'source': 'producer.slg',
                'additionalSources': ['support.slg'], 'programSource': name+'.slg',
                'observedSourceOrder': ['support.slg', name+'.slg'],
                'runArguments': [name+'.slg'], 'exit': 0, 'stderr': '',
                'stdout': '7' if emitted else 'error S047', 'emittedLlvm': emitted})
        self.executable = self.output/'_checked-producer/producer/probe.exe'
        self.policy = {'status': 'passed', 'compilerAssemblySha256': dll_digest, 'entryPoint': 'sollang_start'}
        self.link = {'status': 'passed', 'entryPoint': 'sollang_start',
            'compilerAssemblySha256': dll_digest, 'optimization': '-O1',
            'maximumWorkers': 1, 'resolvedWorkerLimit': 1}
        self.record = {'schemaVersion': 1, 'status': 'passed', 'mode': 'managed',
            'completed': 2, 'total': 2, 'inputsStable': True, 'processesStopped': True,
            'managedCompiler': str(self.compiler), 'managedCompilerDllSha256': dll_digest,
            'windowsEntryPolicy': self.policy, 'inputHashes': {}, 'processes': [], 'cases': [],
            'generatedOutputHashes': {str(self.executable): 'A'*64},
            'reusableCheckedProducer': {**self.contract['reusableCheckedProducer'],
                'status': 'built', 'buildCount': 1, 'buildExit': 0, 'buildStderr': '',
                'consumerStatus': 'passed', 'consumersCompleted': 2, 'consumersTotal': 2,
                'executable': str(self.executable), 'executableSha256': 'A'*64,
                'programHashes': {c['programSource']: digest((self.root/c['programSource']).read_bytes())
                                  for c in self.contract['cases']}}}
        self.process(self.output, 'windows-entry-policy',
            ['dotnet', str(self.bridge), 'policy', str(self.dll), dll_digest], json.dumps(self.policy).encode())
        self.process(self.executable.parent, 'build', [str(self.compiler), 'build',
            str(self.root/'producer.slg'), str(self.root/'support.slg'), '-o', str(self.executable),
            '--target', 'windows-x64', '--keep-temps', '-O0', '--jobs', '4',
            '--llvm', str(self.root/'.tools/llvm-22.1.8')])
        for i, case in enumerate(self.contract['cases']):
            folder = self.output/case['id']
            llvm = b'define void @sollang_start() { ret void }\n'
            self.process(folder, 'run', [str(self.executable), *case['runArguments']],
                llvm if case['emittedLlvm'] else b'error S047\n')
            row = {'id': case['id'], 'status': 'passed', 'passed': True, 'expectedBuildExit': 0,
                'buildExit': 0, 'buildStderr': '', 'producerId': 'producer', 'producerSha256': 'A'*64,
                'reusedProducer': i > 0, 'programSource': case['programSource'],
                'programSha256': digest((self.root/case['programSource']).read_bytes()),
                'observedSourceOrder': case['observedSourceOrder'], 'runArguments': case['runArguments'],
                'wholeCaseBudgetSeconds': 180, 'wholeCaseElapsedSeconds': 1,
                'runExit': 0, 'expectedRuntimeExit': 0, 'runStderr': ''}
            if case['emittedLlvm']:
                llvm_path = folder/'emitted.ll'
                self.record['generatedOutputHashes'][str(llvm_path)] = digest(llvm)
                row.update(emittedLlvmSha256=digest(llvm), emittedLlvmBytes=len(llvm),
                    emittedEntryPoint='sollang_start', assemblyExit=0, nativeLinkExit=0,
                    windowsLink=self.link, nativeRunExit=0, expectedEmittedRuntimeExit=0, nativeRunStdout='7')
                self.process(folder, 'assemble', [str(self.root/'.tools/llvm-22.1.8/bin/llvm-as.exe'),
                    str(llvm_path), '-o', str(folder/'emitted.bc')])
                self.process(folder, 'native-link', ['dotnet', str(self.bridge), 'link', str(self.dll),
                    dll_digest, str(self.root/'.tools/llvm-22.1.8'), str(llvm_path),
                    str(folder/'emitted.exe'), str(folder), '-O1', '1'], json.dumps(self.link).encode())
                self.process(folder, 'native-run', [str(folder/'emitted.exe')], b'7\n')
            else:
                row['runStdout'] = 'error S047'
            self.record['cases'].append(row)
        self.write_contract()
        for path in (self.compiler, self.dll, self.bridge, self.root/'producer.slg', self.root/'support.slg',
                     self.root/'positive.slg', self.root/'negative.slg'):
            self.record['inputHashes'][str(path)] = digest(path.read_bytes())

    def process(self, folder, name, command, stdout=b'', stderr=b''):
        folder.mkdir(parents=True, exist_ok=True)
        out, err = folder/(name+'.stdout'), folder/(name+'.stderr')
        out.write_bytes(stdout)
        err.write_bytes(stderr)
        self.record['processes'].append({'command': command, 'pid': 1, 'exit': 0,
            'shutdownConfirmed': True, 'naturalShutdownObservation': {'outcome': 'drained'},
            'stdoutPath': str(out), 'stderrPath': str(err), 'stdoutSha256': digest(stdout),
            'stderrSha256': digest(stderr), 'startedAtUtc': '2026-11-16T00:00:00+00:00',
            'finishedAtUtc': '2026-11-16T00:00:01+00:00'})

    def write_contract(self):
        self.contract_path.write_text(json.dumps(self.contract), encoding='utf-8')
        self.record['inputHashes'][str(self.contract_path)] = digest(self.contract_path.read_bytes())

    def observe(self, **options):
        self.record_path.write_text(json.dumps(self.record), encoding='utf-8')
        load = consumer.module
        validator = load('verify-checked-package-emitter.py')
        # Canonical producer rendering is exercised by actual-record integration;
        # these fixtures isolate the original process and oracle controls.
        with patch.object(validator, 'validate_reusable', return_value=1), patch.object(
                consumer, 'module', side_effect=lambda name: validator if name == 'verify-checked-package-emitter.py' else load(name)):
            return consumer.observe(self.record_path, self.contract_path, root=self.root, **options)

    def test_original_output_and_diagnostic_survive_generated_cleanup(self):
        self.assertFalse(self.executable.exists())
        result = self.observe()
        self.assertEqual((result['completed'], result['total']), (2, 2))
        self.assertEqual(result['emittedRuntimeObservations'], 1)
        self.assertEqual(result['staticDiagnosticObservations'], 1)
        self.assertEqual(result['newCompilerInvocations'], 0)

    def test_changed_program_input_rejected(self):
        (self.root/'positive.slg').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'case execution input changed'):
            self.observe()

    def test_archived_input_must_match_recorded_bytes(self):
        prior_path = self.root/'runner.py'
        archived_path = self.root/'runner-at-execution.py'
        recorded_bytes = b'original runner'
        prior_path.write_bytes(b'updated runner')
        archived_path.write_bytes(recorded_bytes)
        self.record['inputHashes'][str(prior_path)] = digest(recorded_bytes)

        def locate(name, _expected):
            return archived_path if Path(name) == prior_path else Path(name)

        self.assertEqual(self.observe(input_resolver=locate)['completed'], 2)
        archived_path.write_bytes(b'different runner')
        with self.assertRaisesRegex(ValueError, 'INPUT_DRIFT'):
            self.observe(input_resolver=locate)

    def test_original_contract_without_optional_expected_compiler_still_pins_actual_binary(self):
        del self.contract['expectedManagedDllSha256']
        self.write_contract()
        self.assertEqual(self.observe()['completed'], 2)

    def test_optional_expected_compiler_mismatch_rejected(self):
        self.contract['expectedManagedDllSha256'] = '0'*64
        self.write_contract()
        with self.assertRaisesRegex(ValueError, 'EXPECTED_COMPILER_CHANGED'):
            self.observe()

    def test_missing_optional_expectation_does_not_allow_changed_actual_compiler(self):
        del self.contract['expectedManagedDllSha256']
        self.write_contract()
        self.dll.write_bytes(b'different compiler')
        with self.assertRaisesRegex(ValueError, 'case execution input changed'):
            self.observe()

    def test_stream_tampering_rejected(self):
        (self.output/'positive/native-run.stdout').write_text('8')
        with self.assertRaisesRegex(ValueError, 'PROCESS_STREAM_CHANGED'):
            self.observe()

    def replace_stream(self, relative, data):
        path = self.output/relative
        path.write_bytes(data)
        for process in self.record['processes']:
            for stream in ('stdout', 'stderr'):
                if process[stream+'Path'] == str(path):
                    process[stream+'Sha256'] = digest(data)

    def test_multiline_diagnostic_matches_runner_text_newlines(self):
        diagnostic = 'warning S003 first\nwarning S003 second'
        self.contract['cases'][0]['runStderr'] = diagnostic
        self.record['cases'][0]['runStderr'] = diagnostic
        self.write_contract()
        self.replace_stream('positive/run.stderr', diagnostic.replace('\n', '\r\n').encode()+b'\r\n')
        self.assertEqual(self.observe()['completed'], 2)

    def test_multiline_runtime_and_checked_rejection_match_runner_text_newlines(self):
        for index, text in ((0, '7\n8'), (1, 'error S047\ndetail')):
            self.contract['cases'][index]['stdout'] = text
            field = 'nativeRunStdout' if index == 0 else 'runStdout'
            self.record['cases'][index][field] = text
        self.write_contract()
        self.replace_stream('positive/native-run.stdout', b'7\r\n8\r\n')
        self.replace_stream('negative/run.stdout', b'error S047\r\ndetail\r\n')
        self.assertEqual(self.observe()['completed'], 2)

    def test_text_newline_handling_keeps_diagnostic_and_raw_oracles_strict(self):
        self.contract['cases'][0]['runStderr'] = 'warning one\nwarning two'
        self.record['cases'][0]['runStderr'] = 'warning one\nwarning two'
        self.write_contract()
        self.replace_stream('positive/run.stderr', b'warning one\r\nchanged warning\r\n')
        with self.assertRaisesRegex(ValueError, 'DIAGNOSTIC_CHANGED'):
            self.observe()
        self.replace_stream('positive/run.stderr', b'warning one\r\nwarning two\r\n')
        self.contract['cases'][0]['expectedEmittedRawStdout'] = '7\n'
        self.write_contract()
        self.replace_stream('positive/native-run.stdout', b'7\r\n')
        with self.assertRaisesRegex(ValueError, 'RAW_RUNTIME_ORACLE'):
            self.observe()

    def test_absent_producer_digest_cannot_match_absent_generated_hash(self):
        self.record['reusableCheckedProducer']['executableSha256'] = None
        del self.record['generatedOutputHashes'][str(self.executable)]
        for row in self.record['cases']:
            row['producerSha256'] = None
        with self.assertRaisesRegex(ValueError, 'PRODUCER_CHANGED'):
            self.observe()

    def test_policy_keeps_its_original_thirty_second_budget(self):
        self.record['processes'][0]['finishedAtUtc'] = '2026-11-16T00:00:31+00:00'
        with self.assertRaisesRegex(ValueError, 'PROCESS_TIME'):
            self.observe()

    def test_wrong_actual_output_with_updated_stream_hash_rejected(self):
        (self.output/'positive/native-run.stdout').write_bytes(b'8\n')
        self.record['processes'][-2]['stdoutSha256'] = digest(b'8\n')
        with self.assertRaisesRegex(ValueError, 'RUNTIME_ORACLE'):
            self.observe()

    def test_changed_static_oracle_rejected(self):
        self.contract['cases'][1]['stdout'] = 'different error'
        self.write_contract()
        with self.assertRaisesRegex(ValueError, 'STATIC_DIAGNOSTIC_ORACLE'):
            self.observe()

    def test_unknown_case_oracle_not_silently_ignored(self):
        self.contract['cases'][0]['unknownOracle'] = 0
        self.write_contract()
        with self.assertRaisesRegex(ValueError, 'UNKNOWN_CASE_ORACLE'):
            self.observe()

    def allocation_receipts(self):
        case, row = self.contract['cases'][0], self.record['cases'][0]
        case['expectedAllocations'] = 0
        folder = self.output/'positive'
        llvm = b'define i32 @sollang_start() {\n  ret i32 0\n}\n'
        (folder/'run.stdout').write_bytes(llvm)
        self.record['processes'][2]['stdoutSha256'] = digest(llvm)
        row.update(emittedLlvmSha256=digest(llvm), emittedLlvmBytes=len(llvm))
        self.record['generatedOutputHashes'][str(folder/'emitted.ll')] = digest(llvm)
        runner = consumer.module('verify-c385-preir-call-numeric.py')
        audit = runner.instrument_owned_allocation_audit(llvm.decode()).replace('\n', os.linesep).encode()
        row.update(auditLlvmSha256=digest(audit), auditLinkExit=0, auditRunExit=0,
            auditRunStdout='7\nallocations=0,releases=0', expectedAllocations=0)
        self.record['generatedOutputHashes'][str(folder/'audit.ll')] = digest(audit)
        harness = self.root/'tests/native-interop/owned_array_audit.c'
        harness.parent.mkdir(parents=True)
        harness.write_bytes(b'original audit harness')
        self.record['inputHashes'][str(harness)] = digest(harness.read_bytes())
        self.process(folder, 'audit-link',
            [str(self.root/'.tools/llvm-22.1.8/bin/clang.exe'), '-Wno-override-module',
             str(folder/'audit.ll'), str(harness), '-DEXPECTED_ALLOCATIONS=0',
             '-O1', '-o', str(folder/'audit.exe'), *runner.WINDOWS_RUNTIME_LIBRARIES])
        self.process(folder, 'audit-run', [str(folder/'audit.exe')], b'7\nallocations=0,releases=0\n')
        self.write_contract()

    def test_exact_emitted_raw_stdout_survives_cleanup(self):
        self.contract['cases'][0]['expectedEmittedRawStdout'] = '7\n'
        self.write_contract()
        self.assertEqual(self.observe()['completed'], 2)

    def test_whitespace_change_with_updated_hash_cannot_pass_raw_oracle(self):
        self.contract['cases'][0]['expectedEmittedRawStdout'] = '7\n'
        self.write_contract()
        (self.output/'positive/native-run.stdout').write_bytes(b'7\n\n')
        self.record['processes'][5]['stdoutSha256'] = digest(b'7\n\n')
        with self.assertRaisesRegex(ValueError, 'RAW_RUNTIME_ORACLE'):
            self.observe()

    def test_invalid_raw_oracle_rejected(self):
        self.contract['cases'][0]['expectedEmittedRawStdout'] = 7
        self.write_contract()
        with self.assertRaisesRegex(ValueError, 'RAW_ORACLE_INVALID'):
            self.observe()

    def test_allocation_audit_reconstructed_after_cleanup(self):
        self.allocation_receipts()
        self.assertFalse((self.output/'positive/audit.ll').exists())
        self.assertEqual(self.observe()['completed'], 2)

    def test_changed_allocation_argument_rejected(self):
        self.allocation_receipts()
        self.record['processes'][-2]['command'][4] = '-DEXPECTED_ALLOCATIONS=1'
        with self.assertRaisesRegex(ValueError, 'COMMAND_OR_EXIT_CHANGED'):
            self.observe()

    def test_changed_allocation_output_with_updated_hash_rejected(self):
        self.allocation_receipts()
        data = b'7\nallocations=1,releases=1\n'
        (self.output/'positive/audit-run.stdout').write_bytes(data)
        self.record['processes'][-1]['stdoutSha256'] = digest(data)
        self.record['cases'][0]['auditRunStdout'] = data.decode().strip()
        with self.assertRaisesRegex(ValueError, 'ALLOCATION_RUNTIME_ORACLE'):
            self.observe()

    def test_changed_audit_ir_cannot_be_hidden_by_matching_record_hashes(self):
        self.allocation_receipts()
        self.record['cases'][0]['auditLlvmSha256'] = 'B'*64
        self.record['generatedOutputHashes'][str(self.output/'positive/audit.ll')] = 'B'*64
        with self.assertRaisesRegex(ValueError, 'ALLOCATION_IR_CHANGED'):
            self.observe()

    def test_boolean_allocation_expectation_rejected(self):
        self.contract['cases'][0]['expectedAllocations'] = True
        self.write_contract()
        with self.assertRaisesRegex(ValueError, 'ALLOCATION_ORACLE_INVALID'):
            self.observe()

    def test_changed_build_jobs_rejected(self):
        self.record['processes'][1]['command'][-3] = '8'
        with self.assertRaisesRegex(ValueError, 'COMMAND_OR_EXIT_CHANGED'):
            self.observe()

    def test_false_passed_flag_does_not_hide_link_failure(self):
        self.record['processes'][4]['exit'] = 1
        with self.assertRaisesRegex(ValueError, 'COMMAND_OR_EXIT_CHANGED'):
            self.observe()

    def test_wrong_run_arguments_rejected(self):
        self.record['processes'][2]['command'].append('different.slg')
        with self.assertRaisesRegex(ValueError, 'COMMAND_OR_EXIT_CHANGED'):
            self.observe()

    def test_source_order_change_rejected(self):
        self.record['cases'][0]['observedSourceOrder'] = ['positive.slg', 'support.slg']
        with self.assertRaisesRegex(ValueError, 'CASE_CHANGED'):
            self.observe()

    def test_declared_budget_change_rejected(self):
        self.record['cases'][0]['wholeCaseBudgetSeconds'] = 181
        with self.assertRaisesRegex(ValueError, 'CASE_BUDGET'):
            self.observe()

    def test_observed_budget_checked_beyond_recorded_elapsed(self):
        self.record['processes'][5]['startedAtUtc'] = '2026-11-16T00:02:00+00:00'
        self.record['processes'][5]['finishedAtUtc'] = '2026-11-16T00:03:01+00:00'
        with self.assertRaisesRegex(ValueError, 'OBSERVED_CASE_BUDGET'):
            self.observe()

    def test_unexplained_process_rejected(self):
        self.process(self.output/'extra', 'run', ['unexpected.exe'])
        with self.assertRaisesRegex(ValueError, 'UNEXPLAINED_PROCESS'):
            self.observe()

    def test_live_descendant_rejected(self):
        self.record['processes'][2]['naturalShutdownObservation']['outcome'] = 'live-descendant'
        with self.assertRaisesRegex(ValueError, 'PROCESS_NOT_CLOSED'):
            self.observe()

    def test_duplicate_process_rejected(self):
        self.record['processes'].append(copy.deepcopy(self.record['processes'][2]))
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_PROCESS_STREAM'):
            self.observe()


if __name__ == '__main__':
    unittest.main()
