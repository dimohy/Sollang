"""Regression checks for a source review spanning more than one compiler build."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from phase_replay_history import ArchivedTypeCoverage, compare_revisions, intermediate_digest
from phase_requalified_coverage import MODEL, RequalifiedCoverage


def digest(data):
    return hashlib.sha256(data).hexdigest().upper()


class ReviewHistoryTests(unittest.TestCase):
    def save(self, name, data):
        path = self.root / name
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return {'path': name, 'sha256': digest(path.read_bytes())}

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.phase = 'type-commit'
        self.name = 'input.slg'
        self.initial = self.save('original', b'a\r\nb\n')
        self.reference = self.save('normalized', b'a\nb\n')
        self.old = {self.name: self.initial['sha256']}
        self.new = {self.name: digest(b'current')}
        self.mid = digest(b'middle')
        decision = dict(id='value', managedSources=[], selfhostSources=[self.name])
        self.inventory = {'decisions': [decision]}
        self.primary = {'managed': {}, 'selfhost': self.new}
        prior = dict(name=self.name, priorPin=self.old[self.name], current={'sha256': self.mid},
                     readback=self.reference, uses={self.phase: ['value']})
        index = self.save('index', [prior])
        hunks = self.save('hunks', [dict(index=0, relative=self.name, prior=self.old[self.name],
                                        current=self.mid, hunks=[[0, 1, 0, 1]])])
        records = {'sourceComparisonRecord': self.save('original-review', {})}
        common = dict(phase=self.phase, status='compared', structure='s', branches='b',
                      logic='l', diagnostics='d', changedFiles=1)
        previous = self.save('middle-review', dict(common, sourceHashes={self.name: self.mid},
            previousComparison=records['sourceComparisonRecord'], decisions=[decision],
            reviewInputs=dict(index=index, hunks=hunks, changed=[0])))
        proof = self.save('proof', dict(status='passed', completed=1, total=1,
                          sources=[dict(path=self.name, sha256=self.new[self.name])]))
        delta = {self.name: dict(before=self.mid, current=self.new[self.name], evidence=proof)}
        self.current = dict(common, sourceHashes=self.new, previousComparison=previous,
                            reviewInputs=dict(previousBindings=previous, delta=delta),
                            decisions=[dict(decision, currentPrimaryChanges=[self.name])])
        self.scope = dict(originalRecords=records, previous=previous, totalSources=1, changed=1,
                          affected=1, unchanged=0, changedScopes={'value': [self.name]})
        self.history = dict(phases={self.phase: self.scope}, reviewIndex=index, reviewHunks=hunks,
                            intermediateCommit='a'*40, intermediate={self.name: self.mid},
                            files=[dict(index=0, earlier=self.initial, name=self.name)])
        self.save('contract', dict(schemaVersion=1, phase=self.phase, executionEvidenceModel=MODEL))
        self.reader = RequalifiedCoverage(self.root, 'contract')

    def check(self, middle=b'middle'):
        self.scope['comparison'] = self.save('review', self.current)
        with patch('phase_replay_history.subprocess.check_output', return_value=middle), \
                patch('phase_replay_history.authority.supporting_decision_sources', return_value=set()):
            result = compare_revisions(self.reader, self.history, self.old, self.new, self.inventory, self.primary)
        self.reader.hashes.finish()
        return result

    def test_two_transitions_and_original_mixed_endings(self):
        self.assertEqual(self.check(), self.current)

    def test_normalization_cannot_replace_original_bytes(self):
        self.history['files'][0]['earlier'] = self.reference
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_DIFF_HASH'):
            self.check()

    def test_intermediate_git_content_must_match_the_review(self):
        with self.assertRaisesRegex(ValueError, 'LATEST_DIFF_HASH'):
            self.check(b'current')

    def managed_checkout(self, actual=None, binary=None, checkout=b'a\r\nb\r\n'):
        name = 'src/input.cs'
        data = b'a\nb\n'
        expected = digest(checkout)
        product = dict(path='bin/compiler.dll', sha256=digest(b'compiler'))
        build = self.save('build', dict(status='passed', completed=1, total=1, inputsStable=True,
            processesStopped=True, inputHashes={str(self.root / name): actual or expected},
            generatedOutputHashes={str(self.root / product['path']): binary or product['sha256']}))
        view = self.save('view', dict(phase=self.phase, compilerSide='managed', actualBuildRecord=build,
            status='passed', inputStable=True, completed=1, total=1, binary=product,
            sourceHashesStart={name: expected}, sourceHashesEnd={name: expected}))
        return dict(gitLfBlobs={name: digest(data)}), dict(builds=dict(managed=view)), name, data

    def test_managed_checkout_requires_explicit_git_pin(self):
        history, inputs, name, data = self.managed_checkout()
        self.assertEqual(intermediate_digest(self.reader, {}, inputs, name, data), digest(data))
        self.assertEqual(intermediate_digest(self.reader, history, inputs, name, data), digest(b'a\r\nb\r\n'))
        self.reader.hashes.finish()

    def test_pinned_checkout_rejects_git_edits_mixed_endings_and_unrelated_inputs(self):
        history, inputs, name, data = self.managed_checkout()
        with self.assertRaisesRegex(ValueError, 'GIT_LF_BLOB'):
            intermediate_digest(self.reader, history, inputs, name, b'a\nc\n')
        for source, blob in [(name, b'a\r\nb\n'), (name, b'a\0b\n'), (self.name, data)]:
            with self.subTest(source=source, blob=blob), self.assertRaisesRegex(ValueError, 'GIT_LF_BLOB'):
                intermediate_digest(self.reader, dict(gitLfBlobs={source: digest(blob)}), inputs, source, blob)

    def test_checkout_must_match_actual_build_inputs(self):
        with self.assertRaisesRegex(ValueError, 'MANAGED_CHECKOUT'):
            intermediate_digest(self.reader, *self.managed_checkout(actual=digest(b'a\nb\n')))

    def test_checkout_must_match_actual_compiler(self):
        with self.assertRaisesRegex(ValueError, 'MANAGED_CHECKOUT'):
            intermediate_digest(self.reader, *self.managed_checkout(binary=digest(b'other')))

    def test_mixed_checkout_requires_the_original_file_and_previous_build(self):
        raw = b'a\r\nb\n'
        history, inputs, name, data = self.managed_checkout(checkout=raw)
        with self.assertRaisesRegex(ValueError, 'MANAGED_CHECKOUT'):
            intermediate_digest(self.reader, history, inputs, name, data)
        history['mixedManagedCheckouts'] = {name: self.save('checkout', raw)}
        self.assertEqual(intermediate_digest(self.reader, history, inputs, name, data), digest(raw))
        self.reader.hashes.finish()

    def test_mixed_checkout_cannot_move_line_endings(self):
        history, inputs, name, data = self.managed_checkout(checkout=b'a\r\nb\n')
        history['mixedManagedCheckouts'] = {name: self.save('checkout', b'a\nb\r\n')}
        with self.assertRaisesRegex(ValueError, 'MANAGED_CHECKOUT'):
            intermediate_digest(self.reader, history, inputs, name, data)

    def test_mixed_checkout_cannot_change_git_text_or_replace_original(self):
        history, inputs, name, data = self.managed_checkout(checkout=b'a\r\nb\n')
        for i, raw in enumerate((b'a\r\nc\n', b'a\nb\n', b'a\r\nb\r\n', b'a\r\r\nb\n')):
            history['mixedManagedCheckouts'] = {name: self.save(str(i), raw)}
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, 'MIXED_CHECKOUT_CONTENT'):
                intermediate_digest(self.reader, history, inputs, name, data)

    def test_mixed_checkout_rejects_missing_git_pin_or_wrong_archive_digest(self):
        history, inputs, name, data = self.managed_checkout(checkout=b'a\r\nb\n')
        archive = self.save('checkout', b'a\r\nb\n')
        mixed = {name: dict(archive, sha256=digest(data))}
        with self.assertRaisesRegex(ValueError, 'MIXED_CHECKOUT_SCOPE'):
            intermediate_digest(self.reader, dict(mixedManagedCheckouts=mixed), inputs, name, data)
        history['mixedManagedCheckouts'] = mixed
        with self.assertRaisesRegex(ValueError, 'MIXED_CHECKOUT_PIN'):
            intermediate_digest(self.reader, history, inputs, name, data)

    def test_omitted_transition(self):
        self.current['reviewInputs']['delta'].clear()
        with self.assertRaisesRegex(ValueError, 'LATEST_DIFF_SCOPE'):
            self.check()

    def test_empty_decision_change_list(self):
        self.current['decisions'][0]['currentPrimaryChanges'] = []
        with self.assertRaisesRegex(ValueError, 'DECISION_REVIEW'):
            self.check()

    def test_dropped_responsibility(self):
        self.scope['changedScopes'].clear()
        with self.assertRaisesRegex(ValueError, 'CHANGED_SCOPE'):
            self.check()

    def test_archived_linux_batch_must_have_the_original_digest(self):
        batch = self.save('original-batch', {'passed': 405})
        current = self.save('reused-batch-name', {'passed': 1})
        old = dict(batch, path=current['path'])
        stage = self.save('stage', {'exactBatch': old})
        self.save('stage-contract', dict(schemaVersion=1, phase=self.phase,
                  executionEvidenceModel=MODEL, currentBehavior={'linuxStage2': stage}))
        check = ArchivedTypeCoverage(self.root, 'stage-contract', batch)
        self.assertEqual(check.linked(old), {'passed': 405})
        self.assertEqual(check.linked(current), {'passed': 1})
        with self.assertRaisesRegex(ValueError, 'LINUX_ARCHIVE_HASH'):
            ArchivedTypeCoverage(self.root, 'stage-contract', current)


if __name__ == '__main__':
    unittest.main()
