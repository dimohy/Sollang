"""Cases that must keep the catalog side separate from the emitting product."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from verification_sweep_observations import case_targets, verify_fixture_scope, verify_plan_inputs


DLL = Path('current/compiler.dll')
DRIVER = Path('frozen/compiler.exe')


def compile_with(product=DLL, target='windows-x64'):
    return {'role': 'compile', 'case': 'example',
            'command': ['dotnet', str(product), 'build', 'file.slg', '--target', target]}


def check(processes, shared=False, generated=None):
    case = {'id': 'example', 'requiresSelfHostCompiler': shared}
    return case_targets(case, processes, DLL, DRIVER, generated)


def local_emitter():
    build = dict(compile_with(), exit=0)
    build['command'].extend(['-o', 'probe.exe'])
    emit = dict(case='example', role='emit', command=['probe.exe'], commandInputHashes={'probe.exe': 'A'})
    return build, emit


class PlanInputsTests(unittest.TestCase):
    def setUp(self):
        self.unit = {key: {'path': key, 'sha256': 'digest-' + key}
                     for key in ('configuration', 'runner', 'managed', 'native', 'review')}
        self.config = {key: 'file-' + key for key in (
            'host', 'runner', 'managedInput', 'nativeInput', 'nativeBuild', 'managedBuild',
            'history', 'catalog', 'support', 'format', 'oracleAdjustments')}
        protected = {path: 'digest-' + path for path in self.config.values()}
        self.config.update(managed='managed', native='native', review='review', nativeProof='driver')
        proof = str(Path('driver') / 'result.json')
        protected[proof] = 'driver-proof'
        protected[str(Path('driver') / 'compiler.exe')] = 'digest-native'
        protected['review'] = 'digest-review'
        self.config['protected'] = protected
        self.files = protected | {v['path']: v['sha256'] for v in self.unit.values()}
        self.plan = {'fixtureAdmission': self.config['nativeInput'], 'driverQualification': proof,
                     'inputHashes': self.files.copy()}
        self.reader = SimpleNamespace(local=Path, hashes=SimpleNamespace(hash=self.files.get))

    def check(self):
        verify_plan_inputs(self.reader, self.unit, self.plan, self.config)

    def test_growth_bound_to_configuration(self):
        self.check()
        self.config['protected']['extra'] = self.files['extra'] = self.plan['inputHashes']['extra'] = 'new'
        self.check()

    def test_unlisted_extra_input(self):
        self.plan['inputHashes']['extra'] = 'new'
        with self.assertRaisesRegex(ValueError, 'SWEEP_PLAN_SCOPE'):
            self.check()

    def test_same_size_replacement(self):
        pins = self.plan['inputHashes']
        pins['different'] = pins.pop(self.config['catalog'])
        with self.assertRaisesRegex(ValueError, 'SWEEP_PLAN_SCOPE'):
            self.check()

    def test_missing_from_both_manifests(self):
        for pins in (self.config['protected'], self.plan['inputHashes']):
            del pins[self.config['format']]
        with self.assertRaisesRegex(ValueError, 'SWEEP_REQUIRED_INPUTS'):
            self.check()

    def test_changed_file(self):
        self.files[self.config['support']] = 'changed'
        with self.assertRaisesRegex(ValueError, 'SWEEP_PLAN_INPUTS'):
            self.check()

    def test_substituted_native(self):
        self.config['native'] = 'managed'
        with self.assertRaisesRegex(ValueError, 'SWEEP_PLAN_PRODUCT'):
            self.check()

    def test_wrong_admission(self):
        self.plan['fixtureAdmission'] = self.config['managedInput']
        with self.assertRaisesRegex(ValueError, 'SWEEP_REQUIRED_INPUTS'):
            self.check()


class DiagnosticCorrectionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        before, after = root / 'prior', root / 'next'
        source = Path('examples/regression/search.slg')
        diagnostic = source.parent / 'expected/search.compiler.stderr.exact.txt'
        self.stale = after / diagnostic
        warning = 'warning S003 in module'
        (before / diagnostic).parent.mkdir(parents=True)
        (before / diagnostic).write_text(warning, encoding='utf-8')

        def reference(path):
            return dict(path=str(path), sha256='stale' if path == before / diagnostic else 'fixed')

        old = {str(before / source): 'fixed', str(before / diagnostic): 'stale',
               **{f'external-{i}': 'tool' for i in range(8670)}}
        self.current = {k: v for k, v in old.items() if v == 'tool'}
        self.current[str(after / source)] = 'fixed'
        self.support = {str(after / str(i)): 'support' for i in range(80)}
        self.plan = dict(compilerPair='pair', batches=['search'], environment={}, inputHashes={'fix': 'pin'})
        self.config = dict(root=str(after))
        ref = dict(path='fix', sha256='pin')
        self.review = dict(diagnosticCorrection=ref)
        self.fix = dict(status='passed', failedReview='failure', case='search',
                        removed=diagnostic.as_posix(), priorDiagnostic=reference(before / diagnostic),
                        currentSource=reference(after / source), paired='paired')
        self.progress = dict(status='failed', failed=['search'], unverified=[], passed=2707, checked=2708,
                             total=2708, inputsStable=True, processesStopped=True, compilerPair='pair')
        failure = dict(plan='prior', result='result', configuration='config')
        results = dict(growable=dict(stdout='1', expectedOutput='1', diagnostics=warning,
                                     expectedDiagnostics=warning),
                       fixed=dict(stdout='1', expectedOutput='1', diagnostics='', expectedDiagnostics=''))
        self.pair = dict(status='passed', compilerPair='pair', previousFailedReview='failure',
                         sources=dict(fixed=reference(after / source)), completed=4, total=4,
                         results=dict(managed=results, native=results.copy()))
        records = {
            'failure': dict(failure, status='passed', observations='observed'),
            'config': dict(root=str(before), nativeInput='admission', support='support'),
            'prior': dict(self.plan, fixtureAdmission='admission'), 'result': self.progress,
            'observed': dict(failure, frozenAdmission=dict(path='admission'), support=dict(path='support'),
                             failedSource=reference(before / source), failedExpectation=reference(before / diagnostic)),
            'admission': dict(fixtureInputHashes=old),
            'support': {str(before / str(i)): 'support' for i in range(80)},
            'paired': self.pair, 'fix': self.fix,
        }
        self.reader = SimpleNamespace(local=Path, reference=reference,
                                      linked=lambda r: records[r['path'] if isinstance(r, dict) else r])

    def check(self):
        verify_fixture_scope(self.reader, self.plan, self.config, self.review, self.current, self.support)

    def test_only_the_reviewed_warning_can_be_retired(self):
        self.check()
        self.fix['removed'] = 'examples/regression/search.slg'
        with self.assertRaisesRegex(ValueError, 'SWEEP_CORRECTION_INPUT'):
            self.check()

    def test_original_size_remains_required_without_review(self):
        self.review.clear()
        with self.assertRaisesRegex(ValueError, 'SWEEP_PLAN_INPUTS'):
            self.check()
        self.current['original'] = 'present'
        self.check()

    def test_review_must_be_pinned(self):
        self.plan['inputHashes'].clear()
        with self.assertRaisesRegex(ValueError, 'SWEEP_UNPINNED_CORRECTION'):
            self.check()

    def test_stale_file_omitted_from_manifest_is_still_rejected(self):
        self.stale.parent.mkdir(parents=True)
        self.stale.touch()
        with self.assertRaisesRegex(ValueError, 'SWEEP_CORRECTION_INPUT'):
            self.check()

    def test_missing_extra_replaced_or_changed_inputs(self):
        saved = self.current.copy()
        for operation in ('remove', 'insert', 'replace', 'change', 'support'):
            with self.subTest(operation=operation):
                self.current = saved.copy()
                if operation in ('remove', 'replace'):
                    del self.current['external-0']
                if operation in ('insert', 'replace'):
                    self.current['unknown'] = 'tool'
                if operation == 'change':
                    self.current[next(k for k in saved if k.endswith('.slg'))] = 'modified'
                if operation == 'support':
                    self.support[next(iter(self.support))] = 'modified'
                with self.assertRaisesRegex(ValueError, 'SWEEP_FIXTURE_TRANSITION'):
                    self.check()

    def test_unverified_or_unrelated_prior_failure(self):
        for update in (dict(failed=['other']), dict(unverified=['case']), dict(processesStopped=False),
                       dict(compilerPair='other')):
            with self.subTest(update=update), self.assertRaisesRegex(ValueError, 'SWEEP_CORRECTION_BASE'):
                previous = self.progress.copy()
                try:
                    self.progress.update(update)
                    self.check()
                finally:
                    self.progress.update(previous)

    def test_lost_warning_on_original_source(self):
        self.pair['results']['managed']['growable'].update(diagnostics='', expectedDiagnostics='')
        with self.assertRaisesRegex(ValueError, 'SWEEP_CORRECTION_CONTROL'):
            self.check()

    def test_unexpected_diagnostic_on_only_one_compiler(self):
        fixed = self.pair['results']['native']['fixed']
        self.pair['results']['native']['fixed'] = dict(fixed, diagnostics='warning')
        with self.assertRaisesRegex(ValueError, 'SWEEP_CORRECTION_CONTROL'):
            self.check()


class SweepTests(unittest.TestCase):
    def test_two_targets_one_case(self):
        self.assertEqual(check([compile_with(), compile_with(target='wasm32-browser')]),
                         ('direct', ['wasm32-browser', 'windows-x64']))

    def test_duplicate_target(self):
        with self.assertRaisesRegex(ValueError, 'SWEEP_DIRECT_PROGRAM'):
            check([compile_with(), compile_with()])

    def test_substituted_compiler(self):
        with self.assertRaisesRegex(ValueError, 'SWEEP_WRONG_COMPILER'):
            check([compile_with(Path('retired/compiler.dll'))])

    def test_substituted_driver(self):
        with self.assertRaisesRegex(ValueError, 'SWEEP_WRONG_DRIVER'):
            check([dict(role='emit', case='example', command=['other/compiler.exe'])], True)

    def test_same_driver_for_both_labels(self):
        self.assertEqual(check([dict(role='emit', case='example', command=[str(DRIVER)])], True),
                         ('shared', ['emit']))

    def test_shared_execution_is_not_a_direct_compile(self):
        with self.assertRaisesRegex(ValueError, 'SWEEP_DIRECT_PROGRAM'):
            check([dict(role='run', case='example', command=[str(DRIVER)])])

    def test_different_case(self):
        with self.assertRaisesRegex(ValueError, 'SWEEP_WRONG_CASE'):
            check([dict(compile_with(), case='other')])

    def test_missing_driver_invocation(self):
        with self.assertRaisesRegex(ValueError, 'SWEEP_SHARED_PROGRAM'):
            check([compile_with()], True)

    def test_local_emitter_built_by_the_case(self):
        self.assertEqual(check(local_emitter(), generated={'probe.exe': 'A'}), ('direct', ['windows-x64']))

    def test_local_emitter_changed_before_cleanup(self):
        with self.assertRaisesRegex(ValueError, 'SWEEP_WRONG_LOCAL_EMITTER'):
            check(local_emitter(), generated={'probe.exe': 'B'})

    def test_local_emitter_needs_prior_successful_build(self):
        build, emit = local_emitter()
        for processes in ([emit, build], [dict(build, exit=1), emit], [compile_with(), emit]):
            with self.assertRaisesRegex(ValueError, 'SWEEP_WRONG_LOCAL_EMITTER'):
                check(processes, generated={'probe.exe': 'A'})


if __name__ == '__main__':
    unittest.main()
