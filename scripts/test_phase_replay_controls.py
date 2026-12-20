"""Controls for missing observations and false positives in replayed phase receipts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from phase_replay_controls import (GROUPS, STEPS, direct_cases, groups, managed_contract,
                                   ownership_cases, positive_cases)
from phase_requalified_coverage import RequalifiedCoverage
from verification_observations import InputSnapshot


def plan_and_receipt():
    rows = [{'group': k, 'phase': phase, 'caseIds': list(range(size))}
            for phase, sizes in GROUPS.items() for k, size in sizes.items() if k not in ('positive', 'direct')]
    return {'groups': rows}, {'groups': [dict(row, managed={}) for row in rows], 'total': 67, 'completed': 67}


class ManagedScopeTests(unittest.TestCase):
    def test_original_scope(self):
        self.assertEqual(len(groups(*plan_and_receipt())), 14)

    def test_duplicate(self):
        plan, record = plan_and_receipt()
        record['groups'][0]['caseIds'][1] = 0
        with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_SCOPE'):
            groups(plan, record)

    def test_omitted_group(self):
        plan, record = plan_and_receipt()
        plan['groups'].pop()
        record['groups'].pop()
        with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_SCOPE'):
            groups(plan, record)


class Fixture(RequalifiedCoverage):
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        self.tests = []
        self.proof = {'inputHashes': {}}

    def linked(self, ref):
        if ref['path'] == 'admission.json':
            return super().linked(ref)
        return self.proof if ref['path'] == 'result.json' else {'cases': self.tests}

    def pin(self, name):
        path = self.local(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding='utf-8')
        ref = self.reference(name)
        self.proof['inputHashes'][str(path)] = ref['sha256']
        return ref


class ManagedTransitionTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        reader = self.reader = Fixture(folder.name)
        self.old = reader.pin('before.dll')
        self.new = reader.pin('after.dll')
        self.ref = reader.pin('previous.json')
        self.before = dict(contract=self.ref, managed=reader.pin('result.json'))
        self.earlier = dict(contract=self.ref, managedFirst=self.before['managed'])
        self.record = dict(contract=reader.pin('current.json'), managed=reader.pin('new-result.json'))
        self.original = dict(expectedManagedDllSha256=self.old['sha256'], arguments=['-O1'],
                             cases=[dict(id='example', stdout='ok', exit=1)])
        self.current = dict(self.original, expectedManagedDllSha256=self.new['sha256'])
        reader.proof.update(status='passed', mode='managed', managedCompilerDllSha256=self.old['sha256'],
                            managedCompiler=str(reader.local('before.exe')), inputsStable=True,
                            processesStopped=True, completed=1, total=1, cases=[dict(id='example', passed=True)])
        reader.linked = lambda ref: {self.ref['path']: self.original,
                                      self.before['managed']['path']: reader.proof}[ref['path']]

    def check(self):
        managed_contract(self.reader, self.old, self.new, self.before, self.earlier, self.record, self.current)

    def test_only_compiler_identity_changes(self):
        self.check()
        self.reader.hashes.finish()

    def parallel_transition(self):
        source = 'artifacts/wr/c892-llvm-bounded-owned-drop/inputs/compute-runtime-inputs/329-parallel-active-workers.slg'
        pin = self.reader.pin(source)
        warning = ("warning S003 in module '' at 12:99: growable array 'values' has a fixed length of 24; "
                   "use a fixed array value")
        case = dict(id='compute-active', source=source, exit=0, stdout='pool-active=true, results=24',
                    stderr=warning, runStderr='')
        self.original['cases'].append(case)
        self.current['cases'] = [dict(self.original['cases'][0]), dict(case, stderr='')]
        proof = self.reader.proof
        proof.update(total=2, completed=2)
        proof['cases'].append(dict(id=case['id'], passed=True, buildExit=0, buildStderr=warning,
                                   runExit=0, runStdout=case['stdout'], runStderr=''))
        self.before['native'] = self.reader.pin('native.json')
        self.native = json.loads(json.dumps(dict(proof, mode='paired')))
        linked = self.reader.linked
        self.reader.linked = lambda ref: self.native if ref == self.before['native'] else linked(ref)
        return patch('phase_replay_controls.PARALLEL_SOURCE_SHA256', pin['sha256'])

    def check_windows(self):
        managed_contract(self.reader, self.old, self.new, self.before, self.earlier, self.record,
                         self.current, group='windows')

    def test_replay_required_growable_source(self):
        with self.parallel_transition():
            self.check_windows()
            self.assertIn('S003', self.original['cases'][1]['stderr'])
            with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_CONTRACT'):
                self.check()
            for edit in (dict(exit=False), dict(stdout='changed'), dict(stderr='warning S003'),
                         dict(runStderr='other'), dict(source='new.slg')):
                with self.subTest(edit=edit), patch.dict(self.current['cases'][1], edit):
                    with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_CONTRACT'):
                        self.check_windows()
            with patch.dict(self.current['cases'][0], dict(exit=0)):
                with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_CONTRACT'):
                    self.check_windows()

    def test_reject_missing_or_unrelated_warning_history(self):
        with self.parallel_transition():
            with patch.dict(self.original['cases'][1], dict(stderr='warning S003 on another value')):
                with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_CONTRACT'):
                    self.check_windows()
            for proof in (self.reader.proof, self.native):
                for edit in (dict(buildStderr='other'), dict(runExit=1), dict(buildExit=False), dict(passed=False)):
                    with self.subTest(edit=edit), patch.dict(proof['cases'][1], edit):
                        with self.assertRaisesRegex(ValueError, 'REPLAY_'):
                            self.check_windows()
            for edit in (dict(inputsStable=False), dict(managedCompilerDllSha256=self.new['sha256'])):
                with self.subTest(edit=edit), patch.dict(self.native, edit):
                    with self.assertRaisesRegex(ValueError, 'REPLAY_'):
                        self.check_windows()
            with patch.dict(self.native['inputHashes'], {}, clear=True):
                with self.assertRaisesRegex(ValueError, 'REPLAY_'):
                    self.check_windows()
        with self.assertRaisesRegex(ValueError, 'REPLAY_'):
            self.check_windows()

    def test_same_dll_keeps_original_contract(self):
        self.new = self.old
        self.current = self.original
        with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_CONTRACT'):
            self.check()
        self.record['contract'] = self.ref
        self.check()

    def test_reject_changed_expectations_and_options(self):
        for edit in [dict(exit=True), dict(stdout='other'), dict(id='another')]:
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_CONTRACT'):
                self.current['cases'] = [dict(self.original['cases'][0], **edit)]
                self.check()
        self.current.update(cases=self.original['cases'], arguments=[])
        with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_CONTRACT'):
            self.check()

    def test_reject_stale_dll_and_receipt(self):
        self.current['expectedManagedDllSha256'] = self.old['sha256']
        with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_CONTRACT'):
            self.check()
        self.current['expectedManagedDllSha256'] = self.new['sha256']
        self.record['managed'] = self.before['managed']
        with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_HISTORY'):
            self.check()

    def test_reject_wrong_old_pins(self):
        for ref in (self.ref, self.old):
            key = str(self.reader.local(ref['path']))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_HISTORY'):
                self.reader.proof['inputHashes'][key] = self.new['sha256']
                self.check()
            self.reader.proof['inputHashes'][key] = ref['sha256']
        self.earlier['managedFirst'] = self.record['managed']
        with self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_HISTORY'):
            self.check()

    def test_reject_unfinished_or_unrelated_original_run(self):
        for edit in [dict(inputsStable=False), dict(processesStopped=False), dict(completed=0),
                     dict(managedCompiler='unrelated.exe'), dict(cases=[dict(id='other', passed=True)]),
                     dict(cases=[dict(id='example', passed=False)])]:
            saved = self.reader.proof
            self.reader.proof = dict(saved, **edit)
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, 'REPLAY_MANAGED_HISTORY'):
                self.check()
            self.reader.proof = saved

    def test_reject_unnecessary_ownership_replacement(self):
        with self.assertRaisesRegex(ValueError, 'REPLAY_OWNERSHIP_LINK'):
            ownership_cases(self.reader, 'positive', self.record, self.before, self.old,
                            {'managed': self.old}, {})

    def test_ownership_stale_receipt_not_reusable_across_compilers(self):
        with self.assertRaisesRegex(ValueError, 'REPLAY_OWNERSHIP_LINK'):
            ownership_cases(self.reader, 'direct', self.before, self.before, self.old,
                            {'managed': self.new}, {})


class StorageFixture(unittest.TestCase):
    side = 'selfhost'

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        reader = self.reader = Fixture(folder.name)
        self.compiler = reader.pin('compiler.exe')
        reader.pin('scripts/verify-fixed-storage-ownership.py')
        self.contract = reader.pin('test.json')
        self.ref = {'path': 'result.json'}
        reader.proof.update(status='passed', inputStable=True, processShutdownConfirmed=True,
                            orphanProcessIds=[], outputOwner=str(reader.root), total=10, completed=10,
                            cases=[], processes=[])
        for i in range(10):
            case = str(i)
            source = reader.pin(case + '.slg')
            reader.tests.append(dict(id=case, source=source['path'], stdout=case, allocations=1))
            obs = dict(id=case, steps={}, status='passed')
            obs[self.side] = dict(allocations=1, releases=1, invalidReleases=0, stdout=case)
            reader.proof['cases'].append(obs)
            for stage in STEPS:
                name = f'{case}.{self.side}.{stage}'
                obs['steps'][name] = dict(exit=0)
                reader.proof['processes'].append(dict(status='terminal', exitCode=0, step=name))
                out = {'run': case, 'audit-run': case + '\nallocations=1,releases=1'}.get(stage, '')
                reader.local(name + '.stdout').write_text(out, encoding='utf-8')
                reader.local(name + '.stderr').write_bytes(b'')


class PriorStorageTests(StorageFixture):
    side = 'managed'

    def setUp(self):
        super().setUp()
        reader = self.reader
        pin = reader.pin('stdlib/std/algorithm.slg')
        self.live = reader.local(pin['path'])
        self.frozen = reader.local('artifacts/original') / pin['path']
        self.frozen.parent.mkdir(parents=True)
        self.frozen.write_bytes(self.live.read_bytes())
        self.live.write_bytes(b'current library')
        self.admission = dict(status='validated', completed=0, inputsStable=True, processesStopped=True,
                              compiler=self.compiler['path'], compilerSha256=self.compiler['sha256'],
                              fixtureInputHashes={str(self.frozen): pin['sha256']})
        reader.hashes = InputSnapshot()

    def check(self, *, side='managed', root='artifacts/original', prior=True):
        self.reader.local('admission.json').write_text(json.dumps(self.admission), encoding='utf-8')
        providers = dict(admission=self.reader.reference('admission.json'), root=root)
        return positive_cases(self.reader, self.ref, self.compiler, side, self.contract,
                              prior_providers=providers if prior else None)

    def test_previous_compiler_uses_exact_archived_library(self):
        original = self.reader.proof['inputHashes'].copy()
        self.assertEqual(self.check(), list(map(str, range(10))))
        self.assertEqual(self.reader.proof['inputHashes'], original)
        self.reader.hashes.finish()

    def test_current_managed_run_needs_live_library(self):
        with self.assertRaisesRegex(ValueError, 'REPLAY_REQUIRED_INPUTS'):
            self.check(prior=False)

    def test_current_ownership_control_cannot_use_prior_providers(self):
        controls = dict(positiveContract=self.contract, priorManagedProviders={})
        with self.assertRaisesRegex(ValueError, 'REPLAY_REQUIRED_INPUTS'):
            ownership_cases(self.reader, 'positive', {'managed': self.ref}, {'managed': {}},
                            {'sha256': '0' * 64}, {'managed': self.compiler}, controls)

    def test_fixture_in_library_tree_is_still_a_fixture(self):
        self.reader.tests[0]['source'] = 'stdlib/std/algorithm.slg'
        with self.assertRaisesRegex(ValueError, 'REPLAY_REQUIRED_INPUTS'):
            self.check()

    def test_native_may_not_use_archive(self):
        with self.assertRaisesRegex(ValueError, 'REPLAY_STORAGE_ADMISSION'):
            self.check(side='selfhost')

    def test_prior_compiler_must_match_admission(self):
        self.admission['compilerSha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'REPLAY_STORAGE_ADMISSION'):
            self.check()

    def test_reject_unregistered_archive(self):
        self.admission['fixtureInputHashes'].clear()
        with self.assertRaisesRegex(ValueError, 'REPLAY_STORAGE_PROVIDER'):
            self.check()

    def test_reject_source_tree_as_archive(self):
        with self.assertRaisesRegex(ValueError, 'REPLAY_STORAGE_ADMISSION'):
            self.check(root='stdlib')

    def test_rehash_previous_provider(self):
        self.frozen.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'REPLAY_REQUIRED_INPUTS'):
            self.check()

    def test_old_fixture_cannot_replace_current_source(self):
        source = self.reader.local('2.slg')
        saved = self.reader.local('artifacts/original/2.slg')
        saved.write_bytes(source.read_bytes())
        self.admission['fixtureInputHashes'][str(saved)] = self.reader.proof['inputHashes'][str(source)]
        source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'REPLAY_REQUIRED_INPUTS'):
            self.check()


class StorageTests(StorageFixture):
    def check(self):
        return positive_cases(self.reader, self.ref, self.compiler, 'selfhost', self.contract)

    def test_complete(self):
        self.assertEqual(self.check(), list(map(str, range(10))))
        self.reader.hashes.finish()

    def test_bad_count_in_stream(self):
        self.reader.local('1.selfhost.audit-run.stdout').write_text('1\nallocations=1,releases=0', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'REPLAY_STORAGE_ALLOCATIONS'):
            self.check()

    def test_omitted_audit(self):
        self.reader.proof['processes'].pop()
        with self.assertRaisesRegex(ValueError, 'REPLAY_STORAGE_PROCESSES'):
            self.check()

    def test_diagnostic(self):
        self.reader.local('2.selfhost.build.stderr').write_text('unexpected', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'REPLAY_STORAGE_STDERR'):
            self.check()

    def test_missing_compiler_pin(self):
        del self.reader.proof['inputHashes'][str(self.reader.local('compiler.exe'))]
        with self.assertRaisesRegex(ValueError, 'REPLAY_REQUIRED_INPUTS'):
            self.check()

    def test_negative_must_not_emit_llvm(self):
        ref = self.reader.pin('scripts/contracts/direct-owned-field-binding.json')
        test = dict(id='N', source=ref['path'], kind='negative', expectedBuildExit=1)
        self.reader.tests = [test] * 20
        obs = dict(id='N', passed=True, failure=None, warningNoteFree=True, sourceSha256=ref['sha256'],
                   compileExit=1, llvmProduced=True)
        proof = dict(runStatus='passed', completionStatus='complete', completed=20, total=20,
                     cases=[obs] * 20, failureIds=[], compilerSha256=self.compiler['sha256'])
        with self.assertRaisesRegex(ValueError, 'REPLAY_DIRECT_RESULT'):
            direct_cases(self.reader, proof, self.compiler)


if __name__ == '__main__':
    unittest.main()
