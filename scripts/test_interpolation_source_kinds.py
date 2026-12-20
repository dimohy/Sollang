"""Later interpolation roles must keep their own cases and compiler pair."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from interpolation_source_kinds import ROOT, check_roles, checked_fixture, sweep_reader
from phase_replay_coverage import ReplayCoverage
from verification_observations import InputSnapshot


class SweepReaderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=ROOT / 'artifacts/scratch')
        self.addCleanup(folder.cleanup)
        reader = self.reader = ReplayCoverage.__new__(ReplayCoverage)
        reader.root = Path(folder.name).resolve()
        reader.hashes = InputSnapshot()

        def write(name, text):
            path = reader.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
            return reader.reference(name)

        source = 'selfhost/main.slg'
        manifest = 'tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.sources.txt'
        inputs = [write(manifest, source), write(source, 'main {}'), write('stdlib/std/test.slg', 'namespace std.test')]
        pins = {str(reader.local(ref['path'])): ref['sha256'] for ref in inputs}
        product = write('compiler.exe', 'current')
        build = dict(status='passed', inputsStable=True, processesStopped=True, exit=0, completed=1, total=1,
                     compilerSha256=product['sha256'],
                     generatedOutputHashes={str(reader.local('compiler.exe')): product['sha256']},
                     inputHashes=pins, inputHashesStart=pins, inputHashesEnd=pins,
                     inputFingerprint='same', finalInputFingerprint='same')
        self.sweep = dict(native=product, build=write('build.json', json.dumps(build)))
        view = dict(binary=product, actualBuildRecord=self.sweep['build'])
        reader.contract = dict(buildViews=dict(selfhost=write('view.json', json.dumps(view))))
        self.guard = write('scripts/phase_compiler_preflight.py', '# reader')
        reader.hashes = InputSnapshot()

    def test_current_build_needs_no_archived_check(self):
        self.assertIs(sweep_reader(self.reader, self.sweep), self.reader)
        self.reader.hashes.finish()

    def test_current_build_rejects_source_drift(self):
        self.reader.local('selfhost/main.slg').write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'SOURCE_INPUT_DRIFT'):
            sweep_reader(self.reader, self.sweep)

    def test_another_build_record_cannot_replace_the_reviewed_producer(self):
        self.sweep['build'] = self.guard
        with self.assertRaisesRegex(ValueError, 'KINDS_BUILD'):
            sweep_reader(self.reader, self.sweep)

    def test_current_build_must_be_complete_and_name_the_executable(self):
        reader = self.reader
        original = reader.linked(self.sweep['build'])
        for field, value in [('generatedOutputHashes', {}), ('completed', 0), ('processesStopped', False),
                             ('inputHashes', {}), ('exit', 1), ('exit', False)]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'KINDS_CURRENT_BUILD'):
                reader.hashes = InputSnapshot()
                reader.local('build.json').write_text(json.dumps({**original, field: value}), encoding='utf-8')
                self.sweep['build'] = reader.reference('build.json')
                view = dict(binary=self.sweep['native'], actualBuildRecord=self.sweep['build'])
                reader.local('view.json').write_text(json.dumps(view), encoding='utf-8')
                reader.contract['buildViews']['selfhost'] = reader.reference('view.json')
                sweep_reader(reader, self.sweep)

    def test_partial_archive_declaration_cannot_select_current_or_archived_inputs(self):
        for field, error in [('preflightReader', 'KINDS_PREFLIGHT_MISSING'),
                             ('compilerPreflight', 'KINDS_PREFLIGHT_READER')]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, error):
                self.reader.contract[field] = self.guard
                sweep_reader(self.reader, self.sweep)
            del self.reader.contract[field]

    def test_archive_rejection_never_retries_with_live_files(self):
        self.reader.contract.update(compilerPreflight=self.sweep['build'], preflightReader=self.guard)
        with patch('interpolation_source_kinds.CompilerPreflight') as check:
            self.assertIs(sweep_reader(self.reader, self.sweep), check.return_value.sweep_reader.return_value)
            check.return_value.sweep_reader.assert_called_once_with(self.reader)
            check.side_effect = ValueError('COMPILER_PREFLIGHT_REVISION')
            with self.assertRaisesRegex(ValueError, 'COMPILER_PREFLIGHT_REVISION'):
                sweep_reader(self.reader, self.sweep)


class SourceKindTests(unittest.TestCase):
    def setUp(self):
        catalog = [dict(id=k, role='field-metadata' if k == 13 else 'expression',
                        qualification='current-pair-verified') for k in range(18)]
        self.contract = dict(status='current-source-paired-verified', sourceKindCatalog=catalog,
                             semanticOwnedKinds=list(range(12)), additionalSourceKindsQualification=dict(
                                 status='current-pair-verified', ids=list(range(12, 18))))
        contextual = ['2042-interpolated-contextual-struct-dictionary-key',
                      '2046-interpolated-contextual-struct-dictionary-key-value']
        nominal = ['2100-struct-literal-field-interpolation', '2107-struct-literal-text-field-interpolation',
                   '2112-interpolation-imported-struct-literal-field']
        enum = ['diagnostic/2068-interpolated-generic-option-none', 'diagnostic/2070-interpolated-generic-option-missing',
                'diagnostic/2072-interpolated-generic-option-local-type',
                'diagnostic/2121-interpolation-spaced-generic-enum-variant', 'enum-read', 'enum-move']
        array = ['enum-read', 'enum-move', 'dynamic', 'fixed-slice', 'dynamic-slice']
        cases = [contextual, contextual + nominal, nominal, enum, array, ['scope']]
        self.unit = dict(status='passed', total=6, completed=6, passed=6, steps=[
            dict(id=f'kind-{k}', status='complete', kind=k, role=catalog[k]['role'], cases=rows)
            for k, rows in enumerate(cases, 12)])

    def test_complete_roles_keep_the_original_twelve_unchanged(self):
        check_roles(self.contract, self.unit)

    def test_field_label_cannot_be_credited_as_an_expression(self):
        self.contract['sourceKindCatalog'][13]['role'] = self.unit['steps'][1]['role'] = 'expression'
        with self.assertRaisesRegex(ValueError, 'KINDS_ROLE'):
            check_roles(self.contract, self.unit)

    def test_inventory_does_not_establish_runtime_qualification(self):
        self.contract['sourceKindCatalog'][17]['qualification'] = 'source-inventory-only'
        with self.assertRaisesRegex(ValueError, 'KINDS_ROLE'):
            check_roles(self.contract, self.unit)

    def test_negative_control_is_required_even_if_counts_are_unchanged(self):
        self.unit['steps'][3]['cases'][-1] = 'enum-read'
        with self.assertRaisesRegex(ValueError, 'KINDS_ROLE'):
            check_roles(self.contract, self.unit)

    def test_frozen_copy_permits_line_endings_but_rechecks_imports_and_oracles(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts/scratch') as folder:
            reader = ReplayCoverage.__new__(ReplayCoverage)
            reader.root = Path(folder).resolve()
            frozen = reader.root / 'frozen'
            pins = {}
            for name, text in [('sample.slg', 'main {}'), ('expected/sample.stdout.txt', 'value=2'),
                               ('expected/sample.sources.txt', 'examples/regression/import.slg'),
                               ('import.slg', 'namespace example')]:
                for root, ending in [(reader.root, b'\r\n'), (frozen, b'\n')]:
                    path = root / 'examples/regression' / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(text.encode() + ending)
                pins[str(path)] = InputSnapshot().hash(path)
            oracle = frozen / 'examples/regression/expected/sample.stdout.txt'
            reader.hashes = InputSnapshot()
            checked_fixture(reader, pins, oracle, 'sample')
            reader.hashes.finish()
            for name in ('sample.slg', 'import.slg', 'expected/sample.stdout.txt'):
                current = reader.root / 'examples/regression' / name
                original = current.read_bytes()
                current.write_bytes(b'changed')
                reader.hashes = InputSnapshot()
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'KINDS_SOURCE_DRIFT'):
                    checked_fixture(reader, pins, oracle, 'sample')
                current.write_bytes(original)
