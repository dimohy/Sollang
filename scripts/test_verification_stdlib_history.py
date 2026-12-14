"""Historical library inputs are data, never a replacement for the live tree."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from phase_original_observations import MODEL, OriginalScopeReview
from verification_coroutine_observations import CoroutineReview
from verification_original_projection import _cache_library_annotations
from verification_stdlib_history import library_pins, verify_library_transition


class LibraryHistory(unittest.TestCase):
    def file(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        path.write_bytes(data)
        return dict(path=str(path), sha256=hashlib.sha256(data).hexdigest().upper())

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / 'artifacts/scratch')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        stable = self.file('stdlib/a.slg', b'a')
        previous = self.file('archive/stdlib/b.slg', b'previous')
        changed = self.file('stdlib/b.slg', b'changed')
        extra = self.file('stdlib/nested/c.slg', b'new')
        self.old = dict(inputHashes={stable['path']: stable['sha256'], changed['path']: previous['sha256']})
        self.new = dict(inputHashes={x['path']: x['sha256'] for x in (stable, changed, extra)})
        self.saved = {changed['path']: previous}
        self.plan = dict(schemaVersion=1, historical=library_pins(self.root, self.old['inputHashes']),
                         current=library_pins(self.root, self.new['inputHashes']),
                         changed=['stdlib/b.slg'], added=['stdlib/nested/c.slg'],
                         preflight=self.file('preflight.json', self.new))
        views = {}
        for side in ('managed', 'selfhost'):
            build = dict(self.new, status='passed', processesStopped=True, inputsStable=True, side=side)
            self.plan[side] = self.file(side + '.json', build)
            views[side] = self.file(side + '-view.json', dict(actualBuildRecord=self.plan[side]))
        manifest = self.file('manifest.json', dict(schemaVersion=1, phase='semantic-analysis',
                             executionEvidenceModel=MODEL, claimsGoalComplete=False, buildViews=views))
        self.review = OriginalScopeReview(self.root, manifest['path'])

    def verify(self):
        archive = self.file('archive/sources.json', dict(inputs=self.saved))
        plan = self.file('plan.json', self.plan)
        with patch('verification_stdlib_source_preflight.validate') as check:
            result = verify_library_transition(self.review, self.old, self.new, plan, archive)
            check.assert_called_once_with(self.root, self.root / 'preflight.json')
        self.review.hashes.finish()
        return result

    def test_expansion_keeps_both_input_sets(self):
        self.assertEqual(self.verify(), (self.plan['historical'], self.plan['current']))

    def test_reject_missing_original(self):
        self.saved.clear()
        with self.assertRaisesRegex(ValueError, 'ARCHIVE_SCOPE'):
            self.verify()

    def test_reject_swapped_bytes_even_with_updated_archive_digest(self):
        self.saved[str(self.root / 'stdlib/b.slg')] = self.file('archive/stdlib/b.slg', b'changed')
        with self.assertRaisesRegex(ValueError, 'ARCHIVE_INPUT'):
            self.verify()

    def test_reject_same_bytes_at_an_unrelated_path(self):
        self.saved[str(self.root / 'stdlib/b.slg')] = self.file('elsewhere/b.slg', b'previous')
        with self.assertRaisesRegex(ValueError, 'ARCHIVE_INPUT'):
            self.verify()

    def test_reject_removal(self):
        (self.root / 'stdlib/a.slg').unlink()
        with self.assertRaisesRegex(ValueError, 'HISTORY_REMOVAL'):
            self.verify()

    def test_reject_unlisted_addition(self):
        self.plan['added'].clear()
        with self.assertRaisesRegex(ValueError, 'HISTORY_VERSION'):
            self.verify()

    def test_reject_omission_by_current_child(self):
        del self.new['inputHashes'][str(self.root / 'stdlib/nested/c.slg')]
        with self.assertRaisesRegex(ValueError, 'HISTORY_VERSION'):
            self.verify()

    def test_reject_swapped_compiler_build(self):
        self.plan['managed'] = self.plan['selfhost']
        with self.assertRaisesRegex(ValueError, 'HISTORY_BUILD'):
            self.verify()

    def test_reject_preflight_for_old_version(self):
        self.plan['preflight'] = self.file('previous.json', self.old)
        with self.assertRaisesRegex(ValueError, 'HISTORY_PREFLIGHT'):
            self.verify()

    def test_reject_path_alias_and_escape(self):
        for name in ['stdlib/a.slg', 'stdlib/../escape.slg']:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'HISTORY_PATH'):
                library_pins(self.root, {**self.old['inputHashes'], name: 'A' * 64})

    def test_coroutine_children_must_match_their_own_version(self):
        reader = CoroutineReview.__new__(CoroutineReview)
        reader.historical_stdlib = self.plan['historical']
        old = {'stdlib:' + k: v for k, v in self.plan['historical'].items()}
        new = {'stdlib:' + k: v for k, v in self.plan['current'].items()}
        reader.check_library_inputs(old)
        with self.assertRaisesRegex(ValueError, 'STDLIB_HISTORY_CHANGED'):
            reader.check_library_inputs(new)
        with self.assertRaisesRegex(ValueError, 'STDLIB_HISTORY_CHANGED'):
            reader.check_library_inputs({**old, 'stdlib:stdlib/b.slg': 'D' * 64})
        reader.historical_stdlib = None
        with patch('verification_coroutine_observations.ROOT', self.root):
            reader.check_library_inputs(new)
            with self.assertRaisesRegex(ValueError, 'STDLIB_SCOPE_CHANGED'):
                reader.check_library_inputs(old)

    def test_only_new_modules_can_supply_additional_facts(self):
        name = 'stdlib/b.slg'
        module = dict(sha256=self.plan['current'][name], annotations={'k': 'builtin:Int'})
        contract = self.file('scripts/contracts/cache-stdlib-annotations.json',
                             dict(schemaVersion=1, sources={name: module}))
        with self.assertRaisesRegex(ValueError, 'CACHE_FACTS'):
            _cache_library_annotations(self.review, contract, self.plan['historical'], self.plan['current'])


if __name__ == '__main__':
    unittest.main()
