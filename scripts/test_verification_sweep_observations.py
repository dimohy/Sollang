"""Cases that must keep the catalog side separate from the emitting product."""
from pathlib import Path
from types import SimpleNamespace
import unittest

from verification_sweep_observations import case_targets, verify_plan_inputs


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
