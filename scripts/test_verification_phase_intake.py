"""Original case discovery keeps scope, hashes and failed producers distinct."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from completed_artifact_plan import RETAINED_OUTPUT
from verification_phase_intake import OriginalJsonStore, PhaseIntake, case_ids, contract_shape, json_links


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
        """Save JSON of a former output folder where it is kept now, return its recorded name."""
        self.save(RETAINED_OUTPUT+'/run/result.json', value)
        return 'C:/Users/someone/AppData/Local/Sollang/run/result.json'

    def test_former_output_json_is_read_where_it_is_kept(self):
        value = {'status': 'passed', 'consumerResult': 'original.json'}
        name = self.owned(value)
        result, reference = self.store.get(name)
        self.assertEqual(result, value)
        self.assertEqual(reference['path'], RETAINED_OUTPUT+'/run/result.json')
        self.assertEqual(reference['sha256'],
                         hashlib.sha256((self.root/reference['path']).read_bytes()).hexdigest().upper())
        self.assertEqual(self.store.get('L:\\Artifacts\\Sollang\\run\\result.json'), (result, reference))
        self.assertEqual(len(self.store.cache), 1)
        self.store.finish()

    def test_owned_reference_still_requires_original_expected_hash(self):
        name = self.owned({})
        with self.assertRaisesRegex(ValueError, 'PIN_CHANGED'):
            self.store.get(name, 'A'*64)

    def test_unowned_absolute_json_cannot_fall_back_to_an_alias(self):
        name = self.owned({})
        for other in (name.replace('/Sollang/', '/Sollang-other/'), (self.root.parent/'result.json').as_posix()):
            with self.subTest(name=other), self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
                self.store.get(other)
        self.assertEqual(self.store.cache, {})

    def test_owned_binary_or_source_cannot_be_discovered_as_json(self):
        name = self.owned({})
        for suffix in ('.exe', '.dll', '.slg', '.py'):
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
                self.store.relative(name.replace('.json', suffix))

    def test_owned_path_traversal_is_rejected_before_resolving(self):
        name = self.owned({})
        with self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
            self.store.relative(name.replace('/run/', '/run/../run/'))

    def preserved(self):
        value = {'status': 'passed', 'cases': [{'id': 'original'}]}
        original = self.owned(value)
        current = self.save('artifacts/verification/archives/owned/result.json', value)
        manifest = {'schemaVersion': 1, 'files': [{'original': original, 'current': current}]}
        return original, current, manifest

    def test_preserved_json_replaces_its_former_place(self):
        original, current, manifest = self.preserved()
        self.store.attach_preserved_json(self.save('preserved.json', manifest))
        (self.root/RETAINED_OUTPUT/'run/result.json').unlink()
        value, proof = self.store.get(original, current['sha256'])
        self.assertEqual(value['cases'], [{'id': 'original'}])
        self.assertEqual(proof['path'], original)
        self.assertEqual(proof['preservedAt'], current)
        self.store.finish()

    def test_preserved_json_still_checks_exact_bytes(self):
        original, current, manifest = self.preserved()
        (self.root/current['path']).write_bytes(b'changed')
        reference = self.save('preserved.json', manifest)
        with self.assertRaisesRegex(ValueError, 'PRESERVED_JSON_BYTES_CHANGED'):
            self.store.attach_preserved_json(reference)

    def test_preserved_json_requires_original_owned_scope(self):
        original, current, manifest = self.preserved()
        for name in (original.replace('/Sollang/', '/Sollang-other/'), (self.root/'artifacts/result.json').as_posix()):
            manifest['files'][0]['original'] = name
            reference = self.save('preserved.json', manifest)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'ORIGINAL_BOUNDARY'):
                OriginalJsonStore(self.root).attach_preserved_json(reference)

    def test_preserved_json_cannot_be_a_source_or_binary(self):
        original, current, manifest = self.preserved()
        for suffix in ['.py', '.slg', '.dll', '.exe']:
            manifest['files'][0]['original'] = original.replace('.json', suffix)
            reference = self.save('preserved-'+suffix[1:]+'.json', manifest)
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, 'ORIGINAL_BOUNDARY'):
                self.store.attach_preserved_json(reference)

    def test_duplicate_preserved_identity_is_rejected(self):
        original, current, manifest = self.preserved()
        manifest['files'].append(manifest['files'][0])
        reference = self.save('preserved.json', manifest)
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
