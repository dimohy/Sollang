"""A release may account for one precise change in a frozen comparison."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from phase_requalified_coverage import RequalifiedCoverage
from verification_compiler_closure import (
    LEDGER, RELEASE_RUNS, closure_path, closure_rows, project_closed_ledger, verify_frozen_inputs,
)
from verification_observations import InputSnapshot


class LedgerTransitionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.prior = {'defects': [
            {'id': 'earlier', 'state': 'closed', 'closedEvidence': ['original']},
            {'id': 'a', 'state': 'candidate-fixed', 'focusedFixture': 'first',
             'closureGate': 'paired', 'remaining': ['stage'], 'closedEvidence': ['first test']},
            {'id': 'b', 'state': 'candidate-fixed', 'focusedFixture': 'second',
             'closureGate': 'all', 'closedEvidence': None},
        ], 'completionPolicy': {'maximumKnownOpenDefects': 0}}
        self.review = {'status': 'passed', 'knownOpen': 0, 'queuedUnits': 0, 'reviewedCandidates': 2,
                       'ledger': self.write(LEDGER, self.prior),
                       'steps': [{'status': 'complete', 'id': 'fixtures', 'count': 2, 'candidateIds': ['a', 'b']}]}
        self.unit = {'candidateLedger': self.write('original.json', self.prior),
                     'plan': self.write('plan.json', {}), 'review': self.write('review.json', self.review),
                     'result': self.write('result.json', {'status': 'passed'})}
        self.pins = {str(self.root / LEDGER): self.review['ledger']['sha256'],
                     str(self.root / 'source'): self.write('source', 'unchanged')['sha256']}
        self.path = closure_path(self.unit['plan'])
        self.current = project_closed_ledger(self.prior, self.path)
        self.proof = {'before': self.unit['candidateLedger'], 'total': 2, 'completed': 2, 'status': 'passed',
                      'plan': self.unit['plan'], 'review': self.unit['review'], 'comparison': self.unit['result'],
                      'closures': closure_rows(self.prior, self.review),
                      'runs': {key: self.run_ref(key) for key in RELEASE_RUNS}}

    def write(self, path, data):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(data).encode()
        dest.write_bytes(raw)
        return {'path': path, 'sha256': hashlib.sha256(raw).hexdigest().upper()}

    def run_ref(self, name, **changes):
        base = dict(verification=name, status='passed', exitCode=0, failureIds=[], orphanProcessIds=[])
        return self.write(name + '.json', base | changes)

    def check(self, *, release=True):
        if release:
            self.proof['after'] = self.write(LEDGER, self.current)
            self.write(self.path, self.proof)
        reader = RequalifiedCoverage.__new__(RequalifiedCoverage)
        reader.root = self.root
        reader.hashes = InputSnapshot()
        verify_frozen_inputs(reader, self.unit, self.pins)
        reader.hashes.finish()

    def test_unchanged(self):
        self.check(release=False)

    def test_exact_promotion(self):
        self.check()
        earlier, first, second = self.current['defects']
        self.assertEqual(earlier, self.prior['defects'][0])
        self.assertEqual(first['closedEvidence'][0], 'first test')
        self.assertNotIn('remaining', first)
        self.assertEqual(self.proof['closures']['a']['previouslyRemaining'], ['stage'])
        self.assertEqual(second['closedEvidence'], [f'Current-source closure evidence: {self.path}#/closures/b'])

    def test_no_snapshot(self):
        del self.unit['candidateLedger']
        with self.assertRaisesRegex(ValueError, 'SWEEP_PLAN_INPUTS'):
            self.check()

    def test_changed_snapshot_even_before_promotion(self):
        self.write('original.json', {})
        with self.assertRaisesRegex(ValueError, 'CLOSURE_FROZEN_LEDGER'):
            self.check(release=False)

    def test_changed_compiler_input(self):
        self.write('source', 'different')
        with self.assertRaisesRegex(ValueError, 'SWEEP_PLAN_INPUTS'):
            self.check()

    def test_unrelated_policy_change(self):
        self.current['completionPolicy']['maximumKnownOpenDefects'] = False
        with self.assertRaisesRegex(ValueError, 'CLOSURE_LEDGER_DELTA'):
            self.check()

    def test_lost_evidence(self):
        self.current['defects'][1]['closedEvidence'].pop(0)
        with self.assertRaisesRegex(ValueError, 'CLOSURE_LEDGER_DELTA'):
            self.check()

    def test_incomplete_group(self):
        self.review['steps'][0]['candidateIds'] = ['a', 'a']
        with self.assertRaisesRegex(ValueError, 'CLOSURE_DUPLICATE_OR_UNKNOWN'):
            closure_rows(self.prior, self.review)

    def test_partial_promotion(self):
        self.current['defects'][2] = self.prior['defects'][2]
        with self.assertRaisesRegex(ValueError, 'CLOSURE_LEDGER_DELTA'):
            self.check()

    def test_missing_fixture(self):
        del self.proof['closures']['b']
        with self.assertRaisesRegex(ValueError, 'CLOSURE_SCOPE'):
            self.check()

    def test_other_plan(self):
        self.proof['plan'] = self.write('other.json', {})
        with self.assertRaisesRegex(ValueError, 'CLOSURE_SCOPE'):
            self.check()

    def test_missing_linux_stage(self):
        del self.proof['runs']['Stage3Linux']
        with self.assertRaisesRegex(ValueError, 'CLOSURE_RUN_SCOPE'):
            self.check()

    def test_wrong_stage(self):
        self.proof['runs']['Stage3Linux'] = self.proof['runs']['Stage3']
        with self.assertRaisesRegex(ValueError, 'CLOSURE_RUN'):
            self.check()

    def test_unclean_exit(self):
        self.proof['runs']['Incremental'] = self.run_ref('Incremental', orphanProcessIds=[1])
        with self.assertRaisesRegex(ValueError, 'CLOSURE_RUN'):
            self.check()
