"""Reject partial, reordered, drifting, or live-process focused receipts."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from verification_focused_proof import generic_proof, generic_observations, observation_set, reference_inventory, sha, closed_processes
from verification_observations import InputSnapshot


class FocusedProof(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source = self.root / 'source.slg'
        self.source.write_text('main {}')
        self.contract = self.root / 'contract.json'
        self.contract.write_text(json.dumps({'cases': [{'id': 'a'}, {'id': 'b'}]}))
        self.proof = {'status': 'passed', 'completed': 2, 'total': 2, 'mode': 'paired',
                      'inputsStable': True, 'processesStopped': True,
                      'cases': [{'id': 'a', 'passed': True}, {'id': 'b', 'passed': True}],
                      'inputHashes': {str(p.resolve()): sha(p) for p in (self.contract, self.source)}}
        self.path = self.root / 'proof.json'

    def verify(self):
        self.path.write_text(json.dumps(self.proof))
        return generic_proof(self.path, self.contract, 2, 'paired')

    def test_complete(self):
        self.assertEqual(self.verify()['completed'], 2)

    def test_partial(self):
        self.proof['completed'] = 1
        with self.assertRaisesRegex(ValueError, 'INCOMPLETE'):
            self.verify()

    def test_reordered(self):
        self.proof['cases'].reverse()
        with self.assertRaisesRegex(ValueError, 'CASE_COVERAGE'):
            self.verify()

    def test_source_drift(self):
        self.source.write_text('main { 1 -> println }')
        with self.assertRaisesRegex(ValueError, 'INPUT_DRIFT'):
            self.verify()

    def test_live_process(self):
        self.proof['processesStopped'] = False
        with self.assertRaisesRegex(ValueError, 'INCOMPLETE'):
            self.verify()


class OriginalObservations(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.source = self.root / 'source.slg'
        self.source.write_bytes(b'main {}')
        self.compiler = self.root / 'compiler.exe'
        self.compiler.write_bytes(b'compiler-identity')
        self.contract = self.root / 'contract.json'
        self.plan = {'cases': [{'id': 'a', 'source': 'source.slg', 'exit': 0,
                               'stderr': '', 'stdout': '7', 'additionalSources': []}],
                     'harnessBuildJobs': 1}
        self.contract.write_text(json.dumps(self.plan))
        self.path = self.root / 'result.json'
        folder = self.root / 'a'
        folder.mkdir()
        exe = folder / 'probe.exe'
        commands = [([str(self.compiler), 'build', str(self.source), '-o', str(exe),
                      '--target', 'windows-x64', '--keep-temps', '--jobs', '1',
                      '--llvm', str(self.root / '.tools/llvm-22.1.8')], 'build', b''),
                    ([str(exe)], 'run', b'7\r\n')]
        processes = []
        for command, name, output in commands:
            stdout, stderr = folder / (name + '.stdout'), folder / (name + '.stderr')
            stdout.write_bytes(output)
            stderr.write_bytes(b'')
            processes.append({'command': command, 'exit': 0, 'shutdownConfirmed': True,
                              'naturalShutdownObservation': {'outcome': 'drained'},
                              'startedAtUtc': '2026-11-14T00:00:00Z',
                              'finishedAtUtc': '2026-11-14T00:00:01Z',
                              'stdoutPath': str(stdout), 'stderrPath': str(stderr),
                              'stdoutSha256': sha(stdout), 'stderrSha256': sha(stderr)})
        self.proof = {'status': 'passed', 'completed': 1, 'total': 1, 'mode': 'managed',
                      'inputsStable': True, 'processesStopped': True,
                      'cases': [{'id': 'a', 'passed': True, 'buildExit': 0, 'buildStderr': '',
                                 'runExit': 0, 'runStdout': '7', 'runStderr': '',
                                 'wholeCaseBudgetSeconds': 180, 'wholeCaseElapsedSeconds': 2}],
                      'processes': processes,
                      'inputHashes': {str(p): sha(p) for p in (self.contract, self.source, self.compiler)}}
        self.compiler_hash = sha(self.compiler)

    def verify(self):
        self.path.write_text(json.dumps(self.proof))
        return generic_observations(self.path, self.contract, 'managed', self.compiler,
                                    self.compiler_hash, root=self.root)

    def test_positive_preserved_after_generated_binary_cleanup(self):
        self.assertFalse((self.root / 'a/probe.exe').exists())
        result = self.verify()
        self.assertEqual(result['completed'], 1)
        self.assertEqual(result['phaseCompletionCredit'], 0)

    def test_receipt_and_process_review_share_one_initial_input_snapshot(self):
        original_open = Path.open
        source_reads = []

        def counted_open(path, *args, **kwargs):
            if path.resolve() == self.source:
                source_reads.append(path)
            return original_open(path, *args, **kwargs)

        with patch.object(Path, 'open', counted_open):
            self.assertEqual(self.verify()['completed'], 1)
        # Preserve the authority resolver's hash, one initial snapshot read,
        # and the mandatory final content rehash.
        self.assertEqual(len(source_reads), 3)

    def test_changed_input_is_rejected_on_initial_snapshot_read(self):
        self.source.write_bytes(b'MAIN {}')
        with self.assertRaisesRegex(ValueError, 'case execution input changed'):
            self.verify()

    def test_final_content_rehash_rejects_drift_even_with_unchanged_signature(self):
        original_signature = InputSnapshot.signature
        source_signature = original_signature(self.source)

        def stable_signature(path):
            return (source_signature if Path(path).resolve() == self.source
                    else original_signature(path))

        def mutate_after_receipt(*args, **kwargs):
            result = closed_processes(*args, **kwargs)
            self.source.write_bytes(b'MAIN {}')
            return result

        with patch.object(InputSnapshot, 'signature', side_effect=stable_signature), \
             patch('verification_focused_proof.closed_processes', side_effect=mutate_after_receipt):
            with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED_BEFORE_ACCEPTANCE'):
                self.verify()

    def test_raw_stdout_is_checked_from_preserved_stream(self):
        self.plan['cases'][0]['expectedRawStdout'] = '7\n'
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        self.proof['cases'][0]['rawStdoutMatched'] = True
        self.assertEqual(self.verify()['completed'], 1)
        self.plan['cases'][0]['expectedRawStdout'] = '7'
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        with self.assertRaisesRegex(ValueError, 'RAW_STDOUT_ORACLE_CHANGED'):
            self.verify()

    def test_worker_observation_is_recomputed_from_pinned_llvm(self):
        from verification_async_workers import validate_workers
        text = ('define i1 @sollang_m1_s1_g2_async_worker(ptr %control) {\n'
                'switch i32 %async_resume_state, label %async_state_invalid [ i32 0, label %async_state_start i32 1, label %async_resume1 ]\n'
                'async_resume1:\n  call void @sollang_task_park_on(ptr %control, ptr null)\n  ret i1 true\n}\n')
        llvm = self.root / 'a/probe.exe.ll'
        llvm.write_text(text)
        contract = dict(sourceSymbol=1, copies=1, resumeStates=[1])
        self.plan['cases'][0]['nativeCoroutineWorkers'] = contract
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        self.proof['generatedOutputHashes'] = {str(llvm): sha(llvm)}
        row = self.proof['cases'][0]
        row.update(nativeCoroutineWorkers=validate_workers(text, contract), nativeCoroutineLlvmSha256=sha(llvm))
        self.assertEqual(self.verify()['completed'], 1)
        row['nativeCoroutineWorkers'][0]['parkCount'] = 0
        with self.assertRaisesRegex(ValueError, 'WORKER_OBSERVATION_CHANGED'):
            self.verify()
        llvm.write_text(text + '; tampered\n')
        with self.assertRaisesRegex(ValueError, 'WORKER_LLVM_CHANGED'):
            self.verify()

    def test_missing_process_despite_passed_flags(self):
        self.proof['processes'].pop()
        with self.assertRaisesRegex(ValueError, 'MISSING_OR_REUSED_PROCESS'):
            self.verify()

    def test_changed_raw_stream(self):
        Path(self.proof['processes'][1]['stdoutPath']).write_bytes(b'8')
        with self.assertRaisesRegex(ValueError, 'PROCESS_STREAM_CHANGED'):
            self.verify()

    def test_changed_static_oracle(self):
        self.plan['cases'][0]['stdout'] = '8'
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        with self.assertRaisesRegex(ValueError, 'STATIC_RUNTIME_ORACLE_CHANGED'):
            self.verify()

    def test_changed_compiler(self):
        with self.assertRaisesRegex(ValueError, 'COMPILER_CHANGED'):
            self.compiler_hash = '0' * 64
            self.verify()

    def test_changed_build_profile(self):
        self.proof['processes'][0]['command'][11] = '2'
        with self.assertRaisesRegex(ValueError, 'COMMAND_OR_EXIT_CHANGED'):
            self.verify()

    def test_unconfirmed_shutdown(self):
        self.proof['processes'][0]['shutdownConfirmed'] = False
        with self.assertRaisesRegex(ValueError, 'PROCESS_NOT_CLOSED'):
            self.verify()

    def test_duplicate_process(self):
        self.proof['processes'].append(dict(self.proof['processes'][0]))
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_PROCESS_STREAM'):
            self.verify()

    def test_changed_source_order(self):
        self.proof['processes'][0]['command'][2] = str(self.compiler)
        with self.assertRaisesRegex(ValueError, 'COMMAND_OR_EXIT_CHANGED'):
            self.verify()

    def test_increased_budget(self):
        self.proof['cases'][0]['wholeCaseBudgetSeconds'] = 1200
        with self.assertRaisesRegex(ValueError, 'CASE_BUDGET_CHANGED'):
            self.verify()

    def test_expected_runtime_error(self):
        self.plan['cases'][0]['expectedRuntimeExit'] = 7
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        self.proof['cases'][0]['runExit'] = 7
        self.proof['processes'][1]['exit'] = 7
        self.assertEqual(self.verify()['completed'], 1)

    def test_expected_compile_error(self):
        self.plan['cases'][0].update(exit=1, stderr='rejected')
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        self.proof['processes'] = self.proof['processes'][:1]
        process = self.proof['processes'][0]
        process['exit'] = 1
        stderr = Path(process['stderrPath'])
        stderr.write_bytes(b'rejected\r\n')
        process['stderrSha256'] = sha(stderr)
        self.proof['cases'][0].update(buildExit=1, buildStderr='rejected')
        self.assertEqual(self.verify()['completed'], 1)

    def test_unexplained_extra_process(self):
        extra = dict(self.proof['processes'][0])
        stdout, stderr = self.root / 'extra.stdout', self.root / 'extra.stderr'
        stdout.write_bytes(b'')
        stderr.write_bytes(b'')
        extra.update(stdoutPath=str(stdout), stderrPath=str(stderr),
                     stdoutSha256=sha(stdout), stderrSha256=sha(stderr))
        self.proof['processes'].append(extra)
        with self.assertRaisesRegex(ValueError, 'UNEXPLAINED_PROCESS'):
            self.verify()

    def test_pinned_set_and_changed_reference(self):
        self.verify()
        item = {'mode': 'managed', 'caseIds': ['a'], **{key: {'path': p.relative_to(self.root).as_posix(), 'sha256': sha(p)}
                for key, p in [('record', self.path), ('contract', self.contract), ('compiler', self.compiler)]}}
        manifest = self.root / 'set.json'
        manifest.write_text(json.dumps({'schemaVersion': 1, 'records': [item]}))
        self.assertEqual(observation_set(self.root, manifest)['completed'], 1)
        item['record']['sha256'] = '0' * 64
        manifest.write_text(json.dumps({'schemaVersion': 1, 'records': [item]}))
        with self.assertRaisesRegex(ValueError, 'OBSERVATION_SET_REFERENCE_CHANGED'):
            observation_set(self.root, manifest)

    def test_observation_set_rechecks_case_inputs_before_acceptance(self):
        self.verify()
        refs = {key: {'path': p.name, 'sha256': sha(p)} for key, p in
                [('record', self.path), ('contract', self.contract), ('compiler', self.compiler)]}
        manifest = self.root / 'set.json'
        manifest.write_text(json.dumps({'schemaVersion': 1, 'records': [{'mode': 'managed', **refs}]}))

        def consume_then_change(*args, **kwargs):
            result = generic_observations(*args, **kwargs)
            self.source.write_bytes(b'changed after case review')
            return result

        with patch('verification_focused_proof.generic_observations', side_effect=consume_then_change):
            with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED_BEFORE_ACCEPTANCE'):
                observation_set(self.root, manifest)

    def test_ordered_additional_sources(self):
        extra = self.root / 'extra.slg'
        extra.write_bytes(b'module Extra')
        self.plan['cases'][0]['additionalSources'] = ['extra.slg']
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        self.proof['inputHashes'][str(extra)] = sha(extra)
        self.proof['processes'][0]['command'].insert(3, str(extra))
        self.assertEqual(self.verify()['completed'], 1)

    def test_same_observation_cannot_be_counted_under_another_record(self):
        self.verify()
        copied = self.root / 'copied.json'
        copied.write_bytes(self.path.read_bytes())
        refs = lambda p: {'path': p.relative_to(self.root).as_posix(), 'sha256': sha(p)}
        common = {'mode': 'managed', 'contract': refs(self.contract), 'compiler': refs(self.compiler)}
        manifest = self.root / 'set.json'
        manifest.write_text(json.dumps({'schemaVersion': 1, 'records': [
            {**common, 'record': refs(self.path)}, {**common, 'record': refs(copied)}]}))
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_BUILD_OBSERVATION'):
            observation_set(self.root, manifest)

    def test_negative_cannot_hide_recorded_llvm(self):
        self.plan['cases'][0]['requireNoLlvm'] = True
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        self.proof['cases'][0].update(rejectedBeforeLlvm=True, unexpectedLlvmOutputs=[])
        self.proof['generatedOutputHashes'] = {str(self.root / 'a/probe.exe.ll'): '0' * 64}
        with self.assertRaisesRegex(ValueError, 'NEGATIVE_LLVM_OUTPUT_RECORDED'):
            self.verify()

    def test_selection_cannot_name_unobserved_or_duplicate_cases(self):
        self.verify()
        refs = lambda p: {'path': p.relative_to(self.root).as_posix(), 'sha256': sha(p)}
        common = {'mode': 'managed', 'record': refs(self.path),
                  'contract': refs(self.contract), 'compiler': refs(self.compiler)}
        manifest = self.root / 'set.json'
        for selected in ([], ['unobserved'], ['a', 'a']):
            with self.subTest(selected=selected):
                manifest.write_text(json.dumps({'schemaVersion': 1, 'records': [
                    {**common, 'caseIds': selected}]}))
                with self.assertRaisesRegex(ValueError, 'OBSERVATION_SELECTION_CHANGED'):
                    observation_set(self.root, manifest)

    def test_retired_source_uses_verified_archive_without_rewriting_commands(self):
        archive = self.root / 'artifacts/verification/archives'
        archive.mkdir(parents=True)
        physical = archive / 'source.slg'
        physical.write_bytes(self.source.read_bytes())
        old = 'artifacts/scratch/retired-owner'
        original = self.root / old / 'source.slg'
        entry = {'original': original.relative_to(self.root).as_posix(),
                 'current': physical.relative_to(self.root).as_posix(),
                 'sha256': sha(physical), 'kind': 'source-fixture'}
        (archive / 'fixture-locations.json').write_text(json.dumps(
            {'schemaVersion': 1, 'retiredRoots': [old], 'files': [entry]}))
        self.plan['cases'][0]['source'] = entry['original']
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        self.proof['inputHashes'][str(original)] = sha(physical)
        self.proof['processes'][0]['command'][2] = str(original)
        self.assertEqual(self.verify()['completed'], 1)
        self.assertFalse(original.exists())
        physical.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'content differs'):
            self.verify()

    def test_existing_external_tool_input_keeps_original_hash_requirement(self):
        with tempfile.TemporaryDirectory() as folder:
            sdk = Path(folder).resolve() / 'sdk.bin'
            sdk.write_bytes(b'installed-sdk')
            self.proof['inputHashes'][str(sdk)] = sha(sdk)
            self.assertEqual(self.verify()['completed'], 1)
            sdk.write_bytes(b'changed-sdk')
            with self.assertRaisesRegex(ValueError, 'INPUT_DRIFT'):
                self.verify()

    def test_exit_authority_contract_cannot_substitute_for_original_runner(self):
        self.plan['cases'][0].pop('source')
        self.contract.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError, 'SPECIAL_RUNNER_REQUIRES_CONSUMER'):
            self.verify()

    def test_required_formatter_is_verified_as_a_separate_process(self):
        self.plan['formatCheckSources'] = [str(self.source)]
        self.contract.write_text(json.dumps(self.plan))
        self.proof['inputHashes'][str(self.contract)] = sha(self.contract)
        self.proof['formatPreflight'] = {'exit': 0, 'sources': [str(self.source)],
                                         'compiler': str(self.compiler)}
        stdout, stderr = self.root / 'format-preflight.stdout', self.root / 'format-preflight.stderr'
        stdout.write_bytes(b'formatted\n')
        stderr.write_bytes(b'')
        process = dict(self.proof['processes'][0])
        process.update(command=[str(self.compiler), 'format', '--check', str(self.source)],
                       stdoutPath=str(stdout), stderrPath=str(stderr),
                       stdoutSha256=sha(stdout), stderrSha256=sha(stderr))
        self.proof['processes'].insert(0, process)
        self.assertEqual(self.verify()['completed'], 1)
        process['command'].pop()
        with self.assertRaisesRegex(ValueError, 'COMMAND_OR_EXIT_CHANGED'):
            self.verify()


class ReferenceInventoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.prefix = Path('artifacts/verification/runs/current')
        self.target = self.root / self.prefix / 'unit/result.json'
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b'{"status":"passed"}')
        self.provider = self.root / 'provider.json'
        self.intake = self.root / 'intake.json'
        self.intake.write_text(json.dumps({'qualificationProviders': {'provider.json': ['decision']}}))

    def verify(self, references):
        self.provider.write_text(json.dumps(references))
        return reference_inventory(self.intake, self.prefix, root=self.root)

    def test_windows_slashes_and_sdk_reference_shapes_are_one_identity(self):
        relative = self.target.relative_to(self.root).as_posix()
        digest = sha(self.target)
        result = self.verify([{'path': relative, 'sha256': digest},
                              {'path': relative.replace('/', '\\'), 'sha256': digest.lower()},
                              {'resultPath': str(self.target), 'sha256': digest},
                              {'result': relative, 'resultSha256': digest}])
        self.assertEqual(result['currentResultCount'], 1)
        self.assertEqual(len(result['records'][0]['declaredBy']), 4)
        self.assertFalse(result['claimsTransitiveClosure'])

    def test_conflicting_digests_are_rejected(self):
        relative = self.target.relative_to(self.root).as_posix()
        with self.assertRaisesRegex(ValueError, 'REFERENCE_CONFLICTING_DIGESTS'):
            self.verify([{'path': relative, 'sha256': sha(self.target)},
                         {'path': relative.replace('/', '\\'), 'sha256': '0' * 64}])

    def test_malformed_reference_cannot_disappear_from_inventory(self):
        for reference, failure in [({'path': 3, 'sha256': sha(self.target)}, 'REFERENCE_PATH_INVALID'),
                                   ({'path': str(self.target), 'sha256': 'invalid'}, 'REFERENCE_DIGEST_INVALID')]:
            with self.subTest(reference=reference), self.assertRaisesRegex(ValueError, failure):
                self.verify(reference)

    def test_prefix_must_stay_in_owned_runs(self):
        self.provider.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'REFERENCE_PREFIX_OUTSIDE_SCOPE'):
            reference_inventory(self.intake, 'src', root=self.root)

    def test_other_scope_is_not_promoted_to_current_coverage(self):
        result = self.verify({'path': 'artifacts/verification/runs/other/result.json', 'sha256': '0' * 64})
        self.assertEqual(result['currentResultCount'], 0)
        self.assertFalse(result['claimsTransitiveClosure'])


class LibraryWorkflowEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.items = [self.workflow('managed'), self.workflow('native')]

    def workflow(self, name):
        plan_path = self.root / (name + '-plan.json')
        state_path = self.root / (name + '-state.json')
        stdout, stderr = self.root / (name + '.stdout'), self.root / (name + '.stderr')
        stdout.write_text('verified')
        stderr.write_text('')
        command = {'status': 'passed', 'exitCode': 0, 'stdoutPath': str(stdout),
                   'stderrPath': str(stderr), 'stdoutSha256': sha(stdout), 'stderrSha256': sha(stderr)}
        plan = {'stages': [{'id': 'act', 'maxAttempts': 1,
                            'actions': [{'args': ['library-check.py', name]}],
                            'checks': [{'id': 'original-cases'}]}]}
        plan_path.write_text(json.dumps(plan))
        state = {'status': 'completed', 'planSha256': sha(plan_path).lower(),
                 'stages': [{'id': 'act', 'status': 'completed', 'attempts': [
                     {'status': 'passed', 'actions': [dict(command)],
                      'checks': [dict(command, id='original-cases')]}]}]}
        state_path.write_text(json.dumps(state))
        return {'workflow': {'path': plan_path.name, 'sha256': sha(plan_path)},
                'workflowState': {'path': state_path.name, 'sha256': sha(state_path)}}

    def linked(self, reference):
        path = self.root / reference['path']
        self.assertEqual(sha(path), reference['sha256'])
        return path, json.loads(path.read_bytes())

    def verify(self, value=None):
        from verification_focused_proof import _library_workflow_actions
        from verification_observations import InputSnapshot
        return _library_workflow_actions(
            value if value is not None else {'workflowEvidence': self.items},
            self.linked, InputSnapshot())

    def change_state(self, mutate):
        reference = self.items[1]['workflowState']
        path, state = self.linked(reference)
        mutate(state)
        path.write_text(json.dumps(state))
        reference['sha256'] = sha(path)

    def test_legacy_single_workflow_remains_supported(self):
        self.assertEqual(self.verify(self.items[0]), [['library-check.py', 'managed']])

    def test_separate_managed_and_native_execution_plans(self):
        self.assertEqual(self.verify(), [['library-check.py', 'managed'], ['library-check.py', 'native']])

    def test_unfinished_native_workflow_is_rejected(self):
        self.change_state(lambda state: state.update(status='blocked'))
        with self.assertRaisesRegex(ValueError, 'WORKFLOW_NOT_CLOSED'):
            self.verify()

    def test_missing_check_cannot_be_promoted_to_completion(self):
        self.change_state(lambda state: state['stages'][0]['attempts'][0].update(checks=[]))
        with self.assertRaisesRegex(ValueError, 'STAGE_NOT_VERIFIED'):
            self.verify()

    def test_changed_plan_is_rejected_even_with_updated_reference(self):
        reference = self.items[1]['workflow']
        path, plan = self.linked(reference)
        plan['scope'] = 'expanded'
        path.write_text(json.dumps(plan))
        reference['sha256'] = sha(path)
        with self.assertRaisesRegex(ValueError, 'PLAN_CHANGED'):
            self.verify()

    def test_changed_execution_log_is_rejected(self):
        (self.root / 'native.stdout').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'LOG_CHANGED'):
            self.verify()

    def test_ambiguous_format_does_not_fall_back_to_legacy(self):
        value = dict(self.items[0], workflowEvidence=self.items)
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_AMBIGUOUS'):
            self.verify(value)

    def test_closed_library_receipts_require_the_original_managed_predecessor(self):
        def save(name, value):
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(json.dumps(value), encoding='utf-8')
            return {'path': name, 'sha256': sha(path)}

        managed, native = self.root / 'managed.exe', self.root / 'native.exe'
        managed.write_bytes(b'managed')
        native.write_bytes(b'native')
        groups, refs = [], {}
        def group(mode, kind, pins, time):
            name = f'{mode}-{kind}/result.json'
            result = save(name, {'status': 'passed', 'completed': 8, 'total': 8,
                                 'inputsStable': True, 'processesStopped': True, 'inputHashes': pins,
                                 'processes': [{time[0]: time[1]}]})
            entry = {'mode': mode, 'kind': kind, 'result': result}
            refs[mode, kind] = result
            groups.append(entry)
            return entry

        pins = {str(managed): sha(managed)}
        group('managed', 0, pins, ('finishedAtUtc', '2026-12-02T00:00:00Z'))
        group('managed', 1, {**pins, str(self.root / refs['managed', 0]['path']): refs['managed', 0]['sha256']},
              ('finishedAtUtc', '2026-12-02T00:00:00Z'))
        comparison = save('compare.json', {'status': 'compared-before-slg-edit',
                          'observedAtUtc': '2026-12-02T00:01:00Z',
                          'csharpFirst': [{'result': refs['managed', i]} for i in (0, 1)]})
        for kind in (0, 1):
            native_pins = {**pins, str(native): sha(native), str(self.root / comparison['path']): comparison['sha256'],
                           str(self.root / refs['managed', kind]['path']): refs['managed', kind]['sha256']}
            if kind:
                previous = refs['native', 0]
                native_pins[str(self.root / previous['path'])] = previous['sha256']
            group('native', kind, native_pins, ('startedAtUtc', '2026-12-02T00:02:00Z'))
        value = {'groups': groups, 'receiptEvidence': {'sourceComparison': comparison,
                 'managedCompiler': {'path': managed.name, 'sha256': sha(managed)},
                 'nativeCompiler': {'path': native.name, 'sha256': sha(native)}}}
        with patch('verification_focused_proof.ROOT', self.root):
            actions = self.verify(value)
            self.assertEqual(len(actions), 4)
            self.assertIn(str(self.root / refs['managed', 1]['path']), actions[-1])
            path, bad = self.linked(refs['native', 1])
            bad['inputHashes'].pop(str(self.root / refs['managed', 1]['path']))
            groups[-1]['result'] = save(str(path.relative_to(self.root)), bad)
            with self.assertRaisesRegex(ValueError, 'RECEIPT_SOURCE_COMPARISON'):
                self.verify(value)


if __name__ == '__main__':
    unittest.main()
