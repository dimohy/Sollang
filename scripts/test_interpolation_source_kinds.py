"""Later interpolation roles must keep their own cases and compiler pair."""
from pathlib import Path
import tempfile
import unittest

from interpolation_source_kinds import ROOT, check_roles, checked_fixture
from phase_replay_coverage import ReplayCoverage
from verification_observations import InputSnapshot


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
