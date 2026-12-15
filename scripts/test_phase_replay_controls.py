"""Controls for missing observations and false positives in replayed phase receipts."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from phase_replay_controls import GROUPS, STEPS, direct_cases, groups, positive_cases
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
        return self.proof if ref['path'] == 'result.json' else {'cases': self.tests}

    def pin(self, name):
        path = self.local(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding='utf-8')
        ref = self.reference(name)
        self.proof['inputHashes'][str(path)] = ref['sha256']
        return ref


class StorageTests(unittest.TestCase):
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
            obs = dict(id=case, steps={}, status='passed',
                       selfhost=dict(allocations=1, releases=1, invalidReleases=0, stdout=case))
            reader.proof['cases'].append(obs)
            for stage in STEPS:
                name = f'{case}.selfhost.{stage}'
                obs['steps'][name] = dict(exit=0)
                reader.proof['processes'].append(dict(status='terminal', exitCode=0, step=name))
                out = {'run': case, 'audit-run': case + '\nallocations=1,releases=1'}.get(stage, '')
                reader.local(name + '.stdout').write_text(out, encoding='utf-8')
                reader.local(name + '.stderr').write_bytes(b'')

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
