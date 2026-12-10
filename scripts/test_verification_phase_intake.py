"""Original case discovery keeps scope, hashes and failed producers distinct."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from verification_phase_intake import OriginalJsonStore, PhaseIntake, case_ids, contract_shape, json_links
from source_phase_context import authority


class IntakeControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.store = OriginalJsonStore(self.root, ['P:/historical/Sollang'])
        self.addCleanup(self.store.close)

    def save(self, name, value):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')
        return {'path': name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest().upper()}

    def attach(self, value, *, wrong_digest=False):
        data = json.dumps(value).encode()
        archive_path = self.root/'reference.zip'
        with zipfile.ZipFile(archive_path, 'w') as archive:
            archive.writestr('plan.json', data)
        original = {'path': 'plan.json', 'bytes': len(data),
                    'sha256': 'A'*64 if wrong_digest else hashlib.sha256(data).hexdigest()}
        manifest = self.root/'manifest.jsonl'
        manifest.write_text(json.dumps(original)+'\n')
        state = self.save('state.json', {'status': 'archive-verified',
            'source': str(self.root/'retired'), 'archiveBytes': archive_path.stat().st_size})
        self.store.attach_archive({'state': state, 'retiredRoot': 'retired', 'file': 'reference.zip',
            'manifest': {'path': 'manifest.jsonl', 'sha256': hashlib.sha256(manifest.read_bytes()).hexdigest().upper()}})

    def inspect(self, name):
        review = object.__new__(PhaseIntake)
        review.store = self.store
        review.records, review.unavailable, review.contracts = {}, {}, {}
        review.inspect(name)
        return review

    def test_alias_reads_same_logical_record(self):
        self.save('records/result.json', {'cases': []})
        self.assertEqual(self.store.get('records/result.json'),
                         self.store.get('P:/historical/Sollang/records/result.json'))
        self.assertEqual(len(self.store.cache), 1)

    def test_unknown_absolute_root_is_not_a_workspace_alias(self):
        with self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
            self.store.relative('Q:/other/result.json')

    def test_path_traversal_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
            self.store.relative('retired/../secret.json')

    def owned(self, value):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name).resolve()/'result.json'
        path.write_bytes(json.dumps(value).encode())
        return path

    def test_owned_external_json_retains_original_identity_and_digest(self):
        value = {'status': 'passed', 'consumerResult': 'original.json'}
        path = self.owned(value)
        def resolve(root, name):
            self.assertEqual(root, self.root)
            self.assertEqual(Path(name).resolve(), path)
            return path
        with patch.object(authority, 'phase_path', side_effect=resolve):
            result, reference = self.store.get(path.as_posix())
        self.assertEqual(result, value)
        self.assertEqual(reference['path'], path.as_posix())
        self.assertEqual(reference['sha256'], hashlib.sha256(path.read_bytes()).hexdigest().upper())
        self.store.finish()

    def test_owned_reference_still_requires_original_expected_hash(self):
        path = self.owned({})
        with patch.object(authority, 'phase_path', return_value=path):
            with self.assertRaisesRegex(ValueError, 'PIN_CHANGED'):
                self.store.get(path.as_posix(), 'A'*64)

    def test_owned_boundary_denial_cannot_fall_back_to_an_alias(self):
        path = self.owned({})
        with patch.object(authority, 'phase_path', side_effect=ValueError('outside or reparse')):
            with self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
                self.store.get(path.as_posix())
        self.assertEqual(self.store.cache, {})

    def test_owned_binary_or_source_cannot_be_discovered_as_json(self):
        path = self.owned({})
        for suffix in ('.exe', '.dll', '.slg', '.py'):
            with self.subTest(suffix=suffix), patch.object(authority, 'phase_path') as resolve:
                with self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
                    self.store.relative(path.with_suffix(suffix).as_posix())
                resolve.assert_not_called()

    def test_owned_path_traversal_is_rejected_before_resolving(self):
        path = self.owned({})
        with patch.object(authority, 'phase_path') as resolve:
            with self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
                self.store.relative(path.parent.as_posix()+'/../result.json')
            resolve.assert_not_called()

    def preserved(self):
        original = self.owned({'status': 'passed', 'cases': [{'id': 'original'}]})
        current = self.save('artifacts/verification/archives/owned/result.json',
                            json.loads(original.read_bytes()))
        manifest = {'schemaVersion': 1, 'files': [{'original': original.as_posix(), 'current': current}]}
        return original, current, manifest

    def test_preserved_json_is_read_without_following_original_junction(self):
        original, current, manifest = self.preserved()
        reference = self.save('preserved.json', manifest)
        with patch('completed_artifact_plan.allowed_roots', return_value=[original.parent]):
            self.store.attach_preserved_json(reference)
        original.unlink()
        resolve = authority.phase_path
        def no_live_owned_path(root, name):
            if Path(name) == original:
                raise AssertionError('original junction must not be followed')
            return resolve(root, name)
        with patch.object(authority, 'phase_path', side_effect=no_live_owned_path):
            value, proof = self.store.get(original.as_posix(), current['sha256'])
        self.assertEqual(value['cases'], [{'id': 'original'}])
        self.assertEqual(proof['path'], original.as_posix())
        self.assertEqual(proof['preservedAt'], current)
        self.store.finish()

    @unittest.skipUnless(os.name == 'nt' and os.environ.get('LOCALAPPDATA'), 'requires Windows artifact root')
    def test_preserved_json_admits_the_configured_logical_root(self):
        original, current, manifest = self.preserved()
        logical = Path(os.path.abspath(os.environ['LOCALAPPDATA'])) / 'Sollang' / 'historical' / original.name
        manifest['files'][0]['original'] = logical.as_posix()
        reference = self.save('preserved-logical.json', manifest)
        with patch('completed_artifact_plan.allowed_roots', return_value=[original.parent]):
            self.store.attach_preserved_json(reference)
        resolve = authority.phase_path

        def no_live_alias(root, name):
            self.assertNotEqual(Path(name), logical)
            return resolve(root, name)

        with patch.object(authority, 'phase_path', side_effect=no_live_alias):
            value, proof = self.store.get(logical.as_posix(), current['sha256'])
        self.assertEqual(value['cases'], [{'id': 'original'}])
        self.assertEqual(proof['preservedAt'], current)

    def test_preserved_json_still_checks_exact_bytes(self):
        original, current, manifest = self.preserved()
        (self.root/current['path']).write_bytes(b'changed')
        reference = self.save('preserved.json', manifest)
        with patch('completed_artifact_plan.allowed_roots', return_value=[original.parent]):
            with self.assertRaisesRegex(ValueError, 'PRESERVED_JSON_BYTES_CHANGED'):
                self.store.attach_preserved_json(reference)

    def test_preserved_json_requires_original_owned_scope(self):
        original, current, manifest = self.preserved()
        reference = self.save('preserved.json', manifest)
        with patch('completed_artifact_plan.allowed_roots', return_value=[self.root/'artifacts']):
            with self.assertRaisesRegex(ValueError, 'ORIGINAL_BOUNDARY'):
                self.store.attach_preserved_json(reference)

    def test_preserved_json_cannot_be_a_source_or_binary(self):
        original, current, manifest = self.preserved()
        for suffix in ['.py', '.slg', '.dll', '.exe']:
            manifest['files'][0]['original'] = original.with_suffix(suffix).as_posix()
            reference = self.save('preserved-'+suffix[1:]+'.json', manifest)
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, 'ORIGINAL_BOUNDARY'):
                self.store.attach_preserved_json(reference)

    def test_duplicate_preserved_identity_is_rejected(self):
        original, current, manifest = self.preserved()
        manifest['files'].append(manifest['files'][0])
        reference = self.save('preserved.json', manifest)
        with patch('completed_artifact_plan.allowed_roots', return_value=[original.parent]):
            with self.assertRaisesRegex(ValueError, 'DUPLICATE_PRESERVED_JSON'):
                self.store.attach_preserved_json(reference)

    def test_archived_contract_matches_original_manifest(self):
        value = {'cases': [{'id': 'a', 'source': 'a.slg', 'exit': 1, 'stderr': 'exact'}]}
        self.attach(value)
        result, reference = self.store.get('retired/plan.json')
        self.assertEqual(result, value)
        self.assertEqual(reference['entry'], 'plan.json')
        self.store.finish()

    def test_changed_archive_bytes_are_not_substituted(self):
        self.attach({'cases': []}, wrong_digest=True)
        with self.assertRaisesRegex(ValueError, 'ARCHIVED_BYTES_CHANGED'):
            self.store.get('retired/plan.json')

    def test_expected_digest_is_checked_even_on_cached_read(self):
        reference = self.save('plan.json', {'cases': []})
        self.store.get('plan.json', reference['sha256'])
        with self.assertRaisesRegex(ValueError, 'PIN_CHANGED'):
            self.store.get('plan.json', 'A'*64)

    def test_input_mutation_is_rejected_before_acceptance(self):
        self.save('plan.json', {'cases': []})
        self.store.get('plan.json')
        self.save('plan.json', {'cases': [{'id': 'a'}]})
        with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED_BEFORE_ACCEPTANCE'):
            self.store.finish()

    def test_failed_producer_can_reveal_original_contract_but_not_success(self):
        plan = self.save('plan.json', {'cases': [{'id': 'a', 'source': 'a.slg', 'exit': 1, 'stderr': 'exact'}]})
        self.save('result.json', {'status': 'failed', 'cases': [{'id': 'a'}],
                                 'inputHashes': {str(self.root/'plan.json'): plan['sha256']}})
        review = self.inspect('result.json')
        self.assertEqual(review.records['result.json']['producerStatus'], 'failed')
        self.assertEqual(review.records['result.json']['contracts'], ['plan.json'])
        self.assertFalse(review.contracts['plan.json']['claimsCurrentObservationsVerified'])

    def test_subset_cannot_replace_whole_ordered_contract(self):
        plan = self.save('plan.json', {'cases': [{'id': 'a'}, {'id': 'b'}]})
        self.save('result.json', {'status': 'passed', 'cases': [{'id': 'a'}],
                                 'inputHashes': {str(self.root/'plan.json'): plan['sha256']}})
        self.assertEqual(self.inspect('result.json').records['result.json']['contracts'], [])

    def test_changed_input_is_recorded_without_replacement(self):
        self.save('plan.json', {'cases': [{'id': 'a'}]})
        self.save('result.json', {'status': 'passed', 'cases': [{'id': 'a'}],
                                 'inputHashes': {str(self.root/'plan.json'): 'A'*64}})
        review = self.inspect('result.json')
        self.assertEqual(review.records['result.json']['contracts'], [])
        self.assertEqual(len(review.records['result.json']['unavailablePinnedJson']), 1)

    def test_traversal_in_pinned_input_is_not_mislabeled_external(self):
        self.save('result.json', {'status': 'passed', 'cases': [{'id': 'a'}],
                                 'inputHashes': {'../secret.json': 'A'*64}})
        with self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
            self.inspect('result.json')

    def test_old_link_is_only_historical_metadata(self):
        links = list(json_links({'previousQualification': 'artifacts/old.json',
                                 'current': {'evidence': 'scripts/contracts/new.json'}}))
        self.assertTrue(links[0]['historical'])
        self.assertFalse(links[1]['historical'])

    def test_unfamiliar_contract_has_no_generic_execution_claim(self):
        self.assertEqual(contract_shape({'cases': [{'id': 'a', 'expectedLayout': 8}]}),
                         'unclassified-pinned-case-contract')

    def test_duplicate_case_ids_are_not_a_whole_unique_inventory(self):
        self.assertIsNone(case_ids({'cases': [{'id': 'a'}, {'id': 'a'}]}))

    def test_original_bare_case_array_keeps_whole_scope(self):
        value = [{'id': 'a', 'source': 'a.slg', 'exit': 1, 'stderr': 'exact'},
                 {'id': 'b', 'source': 'b.slg', 'exit': 0, 'stderr': ''}]
        self.save('array.json', value)
        review = self.inspect('array.json')
        self.assertEqual(review.contracts['array.json']['orderedCaseIds'], ['a', 'b'])
        self.assertEqual(review.contracts['array.json']['schema'], 'bare-compile-run-case-array')
        self.assertEqual(self.store.get('array.json')[0], value)

    def test_non_case_array_is_not_a_contract(self):
        self.save('array.json', [1, 2, 3])
        review = self.inspect('array.json')
        self.assertEqual(review.records['array.json']['jsonKind'], 'list')
        self.assertEqual(review.contracts, {})


if __name__ == '__main__':
    unittest.main()
