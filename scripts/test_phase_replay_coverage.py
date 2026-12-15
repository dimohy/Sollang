"""Reject partial phase evidence and commands from a different compiler, checkout or program."""
from pathlib import PureWindowsPath
from types import SimpleNamespace
import unittest

from phase_replay_coverage import ReplayCoverage, verify_cache_commands, wsl_path


class CacheCommandTests(unittest.TestCase):
    def setUp(self):
        self.root = PureWindowsPath('W:/project')
        self.out = self.root / 'artifacts/check'
        self.product = self.root / 'artifacts/stage2/compiler'
        self.files = [self.out / 'source' / s for s in ('main.slg', 'alpha.slg', 'beta.slg')]
        self.wrapper = [r'C:\tools\pwsh.EXE', '-NoProfile', '-File', r'W:\project\wsl-owned-tree.ps1']
        self.inputs = [r'C:\tools\pwsh.exe', self.wrapper[3], r'C:\tools\dotnet.exe']
        self.execution = self.wsl('/mnt/w/project/artifacts/check/source/program.exe')
        self.native = self.wsl(
            '/mnt/w/project/artifacts/stage2/compiler build /mnt/w/project/artifacts/check/source/main.slg '
            '/mnt/w/project/artifacts/check/source/alpha.slg /mnt/w/project/artifacts/check/source/beta.slg '
            '-o /mnt/w/project/artifacts/check/source/program.exe --target linux-x64 '
            '--stdlib /mnt/w/project/stdlib --jobs 1 -O0')
        self.managed = [self.inputs[2], str(self.product), 'build', *map(str, self.files),
                        '-o', str(self.out / 'source/program.exe'), '--target', 'linux-x64',
                        '--llvm', str(self.root / '.tools/llvm'), '--jobs', '1', '-O0']

    def wsl(self, command):
        return [*self.wrapper, '-ArgumentString', '-d Ubuntu --exec ' + command, '-OutputDirectory', str(self.out)]

    def check(self, command, side='selfhost'):
        verify_cache_commands(self.root, side, self.product, self.inputs, self.files,
                              command, self.execution, self.out)

    def test_pinned_windows_executables_allow_extension_case(self):
        self.check(self.native)
        self.check(self.managed, 'managed')

    def test_same_host_name_elsewhere_is_not_the_pinned_host(self):
        self.execution[0] = r'D:\tools\pwsh.exe'
        with self.assertRaisesRegex(ValueError, 'REPLAY_CACHE_WRAPPER'):
            self.check(self.native)

    def test_substituted_program(self):
        self.execution[5] = self.execution[5].replace('/check/', '/prior/')
        with self.assertRaisesRegex(ValueError, 'REPLAY_CACHE_PROGRAM'):
            self.check(self.managed, 'managed')

    def test_managed_compiler_and_target(self):
        for index, change in [(1, 'prior.dll'), (9, 'windows-x64'), (14, '-O2')]:
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, 'REPLAY_CACHE_MANAGED_COMMAND'):
                altered = self.managed.copy()
                altered[index] = change
                self.check(altered, 'managed')

    def test_native_compiler_sources_and_library(self):
        for token in ('/stage2/', '/alpha.slg', '/stdlib', '--target linux-x64', '-O0'):
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, 'REPLAY_CACHE_NATIVE_COMMAND'):
                altered = self.native.copy()
                altered[5] = altered[5].replace(token, 'other')
                self.check(altered)

    def test_reordered_probes(self):
        self.files.reverse()
        with self.assertRaisesRegex(ValueError, 'REPLAY_CACHE_COMMAND_FILES'):
            self.check(self.native)

    def test_wsl_needs_a_drive(self):
        with self.assertRaisesRegex(ValueError, 'REPLAY_CACHE_DRIVE'):
            wsl_path(PureWindowsPath('tool.exe'))


class WholeSweepTests(unittest.TestCase):
    """An otherwise complete decision review cannot qualify an incomplete sweep."""

    def setUp(self):
        pair = dict(managed='m', native='n')
        products = dict(managed={'sha256': 'm'}, selfhost={'sha256': 'n'})
        unit = dict(status='passed', result='progress', plan='plan', observations='observations',
                    managed=products['managed'], native=products['selfhost'])
        self.progress = dict(status='passed', compilerPair=pair, batches=[None] * 216,
                             inputsStable=True, processesStopped=True, failed=[], unverified=[],
                             checked=2708, passed=2708, total=2708)
        data = dict(unit=unit, progress=self.progress, plan=dict(compilerPair=pair, batches=[None] * 216, total=2708),
                    observations=dict(status='passed', plan='plan', progress='progress'))
        self.reader = SimpleNamespace(phase='ownership', contract={'windows': 'unit'}, linked=data.__getitem__,
                                      reviewed_inputs=lambda: (None, None, products, None, None, None))

    def test_input_review_alone(self):
        self.reader.contract.update(windows=None)
        with self.assertRaisesRegex(ValueError, 'REPLAY_WINDOWS_EVIDENCE_REQUIRED'):
            ReplayCoverage.expected(self.reader)

    def test_platform_review_needs_linux(self):
        for phase in ('type-commit', 'llvm-generation'):
            with self.subTest(phase=phase), self.assertRaisesRegex(ValueError, 'REPLAY_LINUX_EVIDENCE_REQUIRED'):
                self.reader.phase = phase
                ReplayCoverage.expected(self.reader)

    def test_running_sweep(self):
        self.progress.update(status='running')
        with self.assertRaisesRegex(ValueError, 'SWEEP_TERMINAL_STATUS'):
            ReplayCoverage.expected(self.reader)

    def test_one_unverified_case(self):
        self.progress.update(unverified=['fixture-2708'], checked=2707, passed=2707)
        with self.assertRaisesRegex(ValueError, 'SWEEP_TERMINAL_STATUS'):
            ReplayCoverage.expected(self.reader)

    def test_previous_compiler_pair(self):
        self.progress['compilerPair'] = dict(managed='m', native='old')
        with self.assertRaisesRegex(ValueError, 'SWEEP_TERMINAL_STATUS'):
            ReplayCoverage.expected(self.reader)

    def test_children_still_running(self):
        self.progress.update(processesStopped=False)
        with self.assertRaisesRegex(ValueError, 'SWEEP_TERMINAL_STATUS'):
            ReplayCoverage.expected(self.reader)


class ReplayStageTests(unittest.TestCase):
    def setUp(self):
        names = ['1339-http-empty-request-body', '1341-http-persistent-pipeline']
        names += [f'case-{n}' for n in range(403)]
        self.products = dict(managed='managed', selfhost='native')
        self.batch = dict(label='linux-stage2', platform='linux', state='passed', phaseFixturePlan=names,
                          compilerSha256='stage2-hash', completed=405, passed=405, total=405, failed=0, missing=0,
                          results=[dict(Fixture=f, Success=True, Error=None) for f in names])
        shared = dict(compilerSha256='stage2-hash', exactResultSha256='batch-hash', status='passed')
        compiler = dict(path='stage2', sha256='stage2-hash')
        self.stage = dict(windowsComparison='full', status='verified-stage2-published', compiler=compiler,
                          sharedRuntime='shared', exactBatch=dict(sha256='batch-hash', path='exact'))
        self.platform = dict(native='native', managed='managed', status='passed',
                             observations={'posix': dict(native='n', managed='m')})
        posix = dict(status='passed', inputsStable=True, processesStopped=True, completed=3, total=3,
                     cases=[dict(id=f, passed=True, llvmAsExit=0, exactOriginalOutput=True,
                                 declarations=dict(close=1, poll=1, read=1, write=1))
                            for f in names[:2] + ['mouse-socket']])
        proof = dict(linuxStage2='stage', managed='managed', native='native', status='passed',
                     completed=1, total=1, platforms='platform')
        data = dict(linux=proof, stage=self.stage, exact=self.batch, shared=shared, platform=self.platform,
                    n=posix, m=posix)
        self.reader = SimpleNamespace(phase='type-commit', contract=dict(linux='linux', windows='full'),
                                      linked=lambda ref: data[ref['path'] if isinstance(ref, dict) else ref],
                                      reference=lambda path: compiler)

    def verify(self):
        return ReplayCoverage.current_linux(self.reader, self.products)

    def test_current_stage(self):
        self.assertEqual(405, self.verify()['exact'])

    def test_previous_windows_comparison(self):
        self.stage['windowsComparison'] = 'previous'
        with self.assertRaisesRegex(ValueError, 'REPLAY_LINUX_STAGE2'):
            self.verify()

    def test_another_linux_compiler(self):
        self.batch['compilerSha256'] = 'other'
        with self.assertRaisesRegex(ValueError, 'REPLAY_LINUX_STAGE2'):
            self.verify()

    def test_duplicate_success_cannot_hide_missing_case(self):
        self.batch['results'][-1] = self.batch['results'][0]
        with self.assertRaisesRegex(ValueError, 'REPLAY_LINUX_EXACT_SCOPE'):
            self.verify()

    def test_previous_platform_pair(self):
        self.platform['native'] = 'prior'
        with self.assertRaisesRegex(ValueError, 'REPLAY_LINUX_DECLARATION_PAIR'):
            self.verify()


if __name__ == '__main__':
    unittest.main()
