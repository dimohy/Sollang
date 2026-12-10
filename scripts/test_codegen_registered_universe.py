"""Registration comparison must preserve layout meaning across arena renumbering."""
import copy
import hashlib
import json
import tempfile
import importlib.util
import unittest
from unittest.mock import patch
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    'registered_universe', Path(__file__).with_name('verify-codegen-type-universe.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
compare = module.compare_registered_universe


class RegisteredUniverseTests(unittest.TestCase):
    def setUp(self):
        self.observation = dict(typeNames={'2': 'Int'}, records={
            'Structs': [dict(Id=1024, Name='p.Node', ModuleName='p',
                             Fields=[dict(Index=0, Name='next', Type=1030)])],
            'Enums': [dict(Id=1025, Name='p.Choice', ModuleName='p', PayloadWords=1,
                           Variants=[dict(Tag=0, Name='None', PayloadType=None),
                                     dict(Tag=1, Name='Some', PayloadType=1024)])],
            'Boxes': [dict(Id=1026, ElementType=1024, Size=16, Alignment=8)],
            'References': [dict(Id=1030, ElementType=1024)],
            'DynTraits': [dict(Id=1031, TraitName='p.Value')],
            'StaticArrays': [dict(Id=1032, ElementType=1024, ElementSize=8,
                                  ElementAlignment=8, FixedLength=3)],
            'DynamicArrays': [dict(Id=1033, ElementType=1024, ElementSize=8, ElementAlignment=8)],
            'Dictionaries': [dict(Id=1034, KeyType=2, ValueType=1024, KeySize=4,
                                  KeyAlignment=4, ValueOffset=8, ValueSize=8,
                                  ValueAlignment=8, EntryStride=16)]})
        self.text = '''universe-hash:123
universe:8
record:struct:100:p.Node:p
record:field:0:next:103
record:enum:101:p.Choice:p:1
record:variant:0:None:-1
record:variant:1:Some:100
record:box:102:901:16:8
record:reference:103:100
record:dyn:104:p.Value
record:static-array:105:100:8:8:3
record:dynamic-array:106:100:8:8
record:dictionary:107:17:100:4:4:8:8:8:16
alias:901:100
name:17:Int
name:100:a display alias is not declaration identity
name-error:999
'''

    def test_all_categories_survive_renumbering_aliases_and_recursive_nominals(self):
        result = compare(self.observation, self.text)
        self.assertTrue(result['equal'])
        self.assertEqual((result['managedTotal'], result['nativeTotal']), (8, 8))

    def test_layout_and_member_changes_in_every_category_are_detected(self):
        mutations = [('next:103', 'next:100'), ('Some:100', 'Some:17'),
                     ('102:901:16:8', '102:901:24:8'), ('103:100', '103:17'),
                     ('104:p.Value', '104:p.Other'), ('105:100:8:8:3', '105:100:8:8:4'),
                     ('106:100:8:8', '106:100:8:4'),
                     ('107:17:100:4:4:8:8:8:16', '107:17:100:4:4:8:8:8:24'),
                     ('p.Node:p', 'p.Node:q'), ('Choice:p:1', 'Choice:p:2')]
        for before, after in mutations:
            with self.subTest(before=before):
                self.assertFalse(compare(self.observation, self.text.replace(before, after))['equal'])

    def test_unknown_selected_type_is_not_replaced_by_a_display_default(self):
        with self.assertRaisesRegex(AssertionError, 'UNRESOLVED_REGISTERED_TYPE'):
            compare(self.observation, self.text.replace('next:103', 'next:999'))

    def test_malformed_and_duplicate_records_are_rejected(self):
        for suffix in ('record:reference:103:100\n', 'capture-error:100\n', 'alias:901:100\n'):
            with self.subTest(suffix=suffix), self.assertRaises(AssertionError):
                compare(self.observation, self.text + suffix)
        with self.assertRaisesRegex(AssertionError, 'NATIVE_UNIVERSE_COUNT_MISMATCH'):
            compare(self.observation, self.text.replace('universe:8', 'universe:7'))

    def test_duplicate_layout_meanings_are_counted_instead_of_deduplicated(self):
        observation = copy.deepcopy(self.observation)
        observation['records']['Boxes'].append(dict(Id=2048, ElementType=1024, Size=16, Alignment=8))
        self.assertFalse(compare(observation, self.text)['equal'])


class PreparedRegistryAdmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            'prepared_registry', Path(__file__).with_name('verify-codegen-prepared-registry.py'))
        cls.consumer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.consumer)

    def test_closed_current_proof_and_rejection_before_execution(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'input.txt'
            source.write_bytes(b'original')
            record = dict(status='passed', completed=1, total=1, inputsStable=True,
                          processesStopped=True, cases=[dict(passed=True)],
                          processes=[dict(exit=0, shutdownConfirmed=True)],
                          inputHashes={str(source): hashlib.sha256(source.read_bytes()).hexdigest().upper()})
            path = Path(folder) / 'result.json'
            path.write_text(json.dumps(record))
            self.assertEqual('passed', self.consumer.admit_proof(path)['status'])
            for field, value, failure in [('status','failed','REGISTRY_PROOF_INCOMPLETE'),
                                           ('completed',0,'REGISTRY_PROOF_INCOMPLETE'),
                                           ('processes',[],'REGISTRY_PROCESS_NOT_CLOSED')]:
                changed = copy.deepcopy(record)
                changed[field] = value
                path.write_text(json.dumps(changed))
                with self.subTest(field=field), self.assertRaisesRegex(ValueError,failure):
                    self.consumer.admit_proof(path)
            path.write_text(json.dumps(record))
            source.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'REGISTRY_INPUT_DRIFT'):
                self.consumer.admit_proof(path)

    def test_selection_mode_cannot_pass_empty_or_duplicate_capture(self):
        normal = 'registry:4:2:3\ndeclarations:7\nused:9\n'
        self.consumer.validate_selection(normal)
        for invalid in ('', normal + 'used:9\n', normal.replace('declarations:7','declarations:0')):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError,'REGISTRY_SELECTION_CAPTURE_INVALID'):
                self.consumer.validate_selection(invalid)

    def test_observation_selection_preserves_default_and_original_case_budgets(self):
        modes = self.consumer.observation_modes
        self.assertEqual(modes('both'), (('universe', 'universe-windows'),
                                         ('selection', 'registry-windows')))
        self.assertEqual(modes('universe'), (('universe', 'universe-windows'),))
        self.assertEqual(modes('selection'), (('selection', 'registry-windows'),))
        with self.assertRaisesRegex(ValueError, 'REGISTRY_OBSERVATION_MODE_INVALID'):
            modes('fallback')

    def test_body_fixture_requires_matching_actual_managed_command_and_both_pins(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixture = root / 'body/input.slg'
            fixture.parent.mkdir()
            fixture.write_text('main {}')
            pins = {str(fixture.resolve()): self.consumer.sha(fixture)}
            managed = dict(inputHashes=pins, processes=[dict(command=[
                'dotnet', 'harness.dll', 'compiler.dll', str(fixture.parent.resolve()),
                'registered-type-universe-named-vectors'])])
            producer = dict(inputHashes=pins)
            self.assertEqual(fixture.resolve(), self.consumer.validate_fixture(
                root, fixture, managed, producer))
            changed = copy.deepcopy(managed)
            changed['processes'][0]['command'][-2] = str(root)
            with self.assertRaisesRegex(ValueError, 'REGISTRY_MANAGED_FIXTURE_COMMAND_MISMATCH'):
                self.consumer.validate_fixture(root, fixture, changed, producer)
            with self.assertRaisesRegex(ValueError, 'REGISTRY_FIXTURE_MISMATCH'):
                self.consumer.validate_fixture(root, fixture, managed, dict(inputHashes={}))
            for invalid in (root.parent / 'outside.slg', root / 'missing.slg', root):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(
                        ValueError, 'REGISTRY_FIXTURE_INVALID'):
                    self.consumer.validate_fixture(root, invalid, managed, producer)


class RegistryObserverProductTests(unittest.TestCase):
    def setUp(self):
        from verification_focused_proof import _registry_observer_product
        from source_phase_context import authority
        import hashlib
        self.verify = _registry_observer_product
        self.authority = authority
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent / 'artifacts/scratch')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.product = self.root / 'observer.exe'
        self.product.write_bytes(b'original-observer')
        self.digest = hashlib.sha256(self.product.read_bytes()).hexdigest().upper()
        self.producer = dict(product=str(self.product), productSha256=self.digest,
            generatedOutputHashes={str(self.product): self.digest})
        self.qualified = dict(sourceObserverProductSha256=self.digest, retiredGeneratedInputs=[])

    def retirement(self):
        return dict(path=str(self.product), sha256=self.digest, consumer='native',
                    plan=dict(path='cleanup.json', sha256='A'*64),
                    execution=dict(path='cleanup.json.execution.json', sha256='B'*64))

    def test_live_observer_is_verified_without_retirement_claim(self):
        self.assertEqual(self.verify(self.root, self.qualified, self.producer),
                         (self.product, self.digest))

    def test_live_observer_changed_bytes_are_rejected(self):
        self.product.write_bytes(b'changed')
        with self.assertRaisesRegex(self.authority.PhaseClosureError, 'compiled output binary changed'):
            self.verify(self.root, self.qualified, self.producer)

    def test_missing_observer_requires_completed_owned_cleanup(self):
        self.product.unlink()
        with self.assertRaisesRegex(ValueError, 'REGISTRY_RETIRED_INPUT_SCOPE'):
            self.verify(self.root, self.qualified, self.producer)

    def test_retired_observer_cannot_name_another_consumer(self):
        self.product.unlink()
        retired = self.retirement()
        retired['consumer'] = 'managed'
        self.qualified['retiredGeneratedInputs'] = [retired]
        with self.assertRaisesRegex(ValueError, 'REGISTRY_RETIRED_INPUT_SCOPE'):
            self.verify(self.root, self.qualified, self.producer)

    def test_live_observer_cannot_be_claimed_as_retired(self):
        self.qualified['retiredGeneratedInputs'] = [self.retirement()]
        with self.assertRaisesRegex(ValueError, 'REGISTRY_ACTIVE_INPUT_SCOPE'):
            self.verify(self.root, self.qualified, self.producer)

    def test_retired_observer_delegates_to_existing_cleanup_authority(self):
        self.product.unlink()
        retired = self.retirement()
        self.qualified['retiredGeneratedInputs'] = [retired]
        with patch.object(self.authority, 'validate_fixture_binary') as validate:
            self.verify(self.root, self.qualified, self.producer)
        validate.assert_called_once_with(self.root,
            dict(path=str(self.product), sha256=self.digest),
            {k: retired[k] for k in ('plan', 'execution')})

    def test_missing_observer_cannot_use_fabricated_cleanup(self):
        self.product.unlink()
        self.qualified['retiredGeneratedInputs'] = [self.retirement()]
        with self.assertRaisesRegex(self.authority.PhaseClosureError, 'fixture cleanup linkage changed'):
            self.verify(self.root, self.qualified, self.producer)

    def test_producer_output_identity_must_match_qualification(self):
        self.qualified['sourceObserverProductSha256'] = '0'*64
        with self.assertRaisesRegex(ValueError, 'REGISTRY_OBSERVER_IDENTITY_CHANGED'):
            self.verify(self.root, self.qualified, self.producer)


class RegistryReadOnlyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from verification_focused_proof import registry_observations
        cls.verify = staticmethod(registry_observations)
        cls.root = Path(__file__).resolve().parent.parent
        cls.qualification = cls.root / 'scripts/contracts/evidence/source13293/prepared-registry-current/qualification.json'
        cls.original = json.loads(cls.qualification.read_bytes())

    def changed_qualification(self, change):
        with tempfile.TemporaryDirectory(dir=self.root / 'artifacts/scratch') as folder:
            path = Path(folder) / 'qualification.json'
            value = copy.deepcopy(self.original)
            change(value)
            path.write_text(json.dumps(value))
            return self.verify(path)

    def test_actual_original_graph_after_cleanup_without_any_process_execution(self):
        import subprocess
        original_popen = subprocess.Popen
        def readonly_process_scan(command, *args, **kwargs):
            self.assertEqual(command[:3], ['pwsh', '-NoProfile', '-Command'])
            self.assertIn('Get-CimInstance Win32_Process', command[3])
            return original_popen(command, *args, **kwargs)
        with patch('subprocess.Popen', side_effect=readonly_process_scan):
            result = self.verify(self.qualification)
        self.assertEqual(result['registeredDefinitionsPerCompiler'], 1682)
        self.assertEqual(result['newObserverExecutions'], 0)
        self.assertEqual(result['phaseCompletionCredit'], 0)

    def test_changed_record_reference_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'REGISTRY_REFERENCE_CHANGED'):
            self.changed_qualification(lambda d: d['nativeResult'].update(sha256='0' * 64))

    def test_cleanup_cannot_authorize_another_product(self):
        with self.assertRaisesRegex(ValueError, 'REGISTRY_RETIRED_INPUT_SCOPE'):
            self.changed_qualification(lambda d: d['retiredGeneratedInputs'][0].update(
                path=str(self.root / 'selfhost/semantic/analysis.slg')))

    def test_changed_cleanup_reference_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'cleanup linkage changed'):
            self.changed_qualification(lambda d: d['retiredGeneratedInputs'][0]['plan'].update(sha256='0' * 64))

    def test_partial_graph_claim_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'REGISTRY_GRAPH_MISMATCH'):
            self.changed_qualification(lambda d: d['registeredComparison'].update(nativeTotal=1))

    def test_changed_raw_stream_hash_is_rejected(self):
        from verification_observations import InputSnapshot
        original_hash = InputSnapshot.hash
        def changed_hash(snapshot, path):
            if str(path).replace('\\', '/').endswith('/prepared-registry/managed/run.stdout'):
                return '0' * 64
            return original_hash(snapshot, path)
        with patch.object(InputSnapshot, 'hash', changed_hash):
            with self.assertRaisesRegex(ValueError, 'PROCESS_STREAM_CHANGED'):
                self.verify(self.qualification)


if __name__ == '__main__':
    unittest.main()
