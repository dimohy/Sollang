"""Regression controls for the immutable observation admission and phase coverage."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from verification_observations import InputSnapshot, SealedOrigin


class ObservationReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot = ROOT / 'artifacts/verification/snapshots/0136fee7f156-expression-lowering/producer-snapshot.json'
        cls.contract = json.loads((ROOT / 'artifacts/verification/current/source-control-flow/inputs/execution-contract.json').read_bytes())
        cls.origin = SealedOrigin(ROOT, cls.snapshot)
        cls.case = next(c for c in cls.contract['cases'] if c['id'] in {x['id'] for x in cls.origin.contract['cases']})

    def test_current_consumer_source_and_build_views(self):
        self.assertEqual(self.origin.review_consumer(self.contract), 111)

    def test_actual_closed_observation_both_sides(self):
        for side in ('managed', 'selfhost'):
            row = self.origin.admit_case(self.contract, self.case, side)
            self.assertEqual(row['newExecutions'], 0)
            self.assertEqual(row['id'], self.case['id'])
        self.origin.hashes.finish()

    def test_changed_expected_output_is_rejected(self):
        case = copy.deepcopy(self.case)
        case['expectedStages']['run']['stdout'] += 'changed'
        with self.assertRaisesRegex(ValueError, 'CASE_OR_EXPECTATIONS_CHANGED'):
            self.origin.admit_case(self.contract, case, 'managed')

    def test_changed_compiler_is_rejected(self):
        contract = copy.deepcopy(self.contract)
        contract['compilerBinaries']['managed']['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'COMPILER_CHANGED'):
            self.origin.admit_case(contract, self.case, 'managed')

    def test_changed_job_count_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'FULL_COMPILE_RECIPE_CHANGED'):
            self.origin.admit_case(self.contract, self.case, 'managed', jobs=2)

    def test_input_change_before_acceptance_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts/scratch") as folder:
            self.assertTrue(Path(folder).resolve().is_relative_to(ROOT / 'artifacts/scratch'))
            path = Path(folder) / 'input.txt'
            path.write_bytes(b'original')
            snapshot = InputSnapshot(); snapshot.hash(path)
            path.write_bytes(b'different')
            with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED_BEFORE_ACCEPTANCE'):
                snapshot.finish()

    def test_runtime_input_cannot_use_producer_archive_exception(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts/scratch") as folder:
            self.assertTrue(Path(folder).resolve().is_relative_to(ROOT / 'artifacts/scratch'))
            data = copy.deepcopy(self.origin.snapshot)
            data['producerTools']['stdlib/core.slg'] = {'originalSha256': '0' * 64}
            path = Path(folder) / 'invalid-snapshot.json'
            path.write_bytes(json.dumps(data).encode())
            with self.assertRaisesRegex(ValueError, 'RUNTIME_INPUT_CANNOT_BE_ARCHIVED_AS_PRODUCER'):
                SealedOrigin(ROOT, path)

    def test_consumer_cannot_drop_decision_coverage(self):
        contract = copy.deepcopy(self.contract)
        contract['decisionIds'].pop()
        with self.assertRaisesRegex(ValueError, 'CONSUMER_DECISION_COVERAGE'):
            self.origin.review_consumer(contract)




class CoverageProofTests(unittest.TestCase):
    def test_current_proof_and_changed_binding_or_missing_case(self):
        from phase_observation_coverage import CoverageReview
        snapshot = ROOT / 'artifacts/verification/snapshots/0136fee7f156-expression-lowering/producer-snapshot.json'
        contract = ROOT / 'artifacts/verification/current/source-control-flow/inputs/execution-contract.json'
        record = ROOT / 'artifacts/verification/runs/0136fee7f156/source-control-flow/managed-phase-execution.json'
        review = CoverageReview(ROOT, snapshot)
        proof = review.verify_coverage(contract, 'managed', record)
        self.assertEqual((proof['completed'], proof['reusedObservations'], proof['newExecutions']), (31, 19, 12))
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts/scratch') as folder:
            for mutation in ('binding', 'missing-case'):
                changed = copy.deepcopy(proof)
                if mutation == 'binding':
                    binding = changed['cases'][0]['observationBinding']
                    binding['kind'] = 'fresh' if binding['kind'] == 'imported' else 'imported'
                else:
                    changed['cases'].pop()
                path = Path(folder) / (mutation + '.json')
                path.write_text(json.dumps(changed), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'COVERAGE_RECORD_CHANGED_OR_INCOMPLETE'):
                    CoverageReview(ROOT, snapshot).verify_coverage(contract, 'managed', path)


class CanonicalObservationTests(unittest.TestCase):
    def test_missing_paired_side_and_unknown_model_are_rejected(self):
        from verification_phase_observations import verify_paired, verify_context_record
        paired = json.loads((ROOT / 'artifacts/verification/runs/0136fee7f156/source-control-flow/paired-phase-execution.json').read_bytes())
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts/scratch') as folder:
            path = Path(folder) / 'proof.json'
            changed = copy.deepcopy(paired)
            del changed['sideRecords']['selfhost']
            path.write_bytes(json.dumps(changed).encode('utf-8'))
            with self.assertRaisesRegex(ValueError, 'PAIRED_SIDE_SCOPE'):
                verify_paired(ROOT, path)
            changed['executionEvidenceModel'] = 'trust-unchecked-history'
            path.write_bytes(json.dumps(changed).encode('utf-8'))
            with self.assertRaisesRegex(ValueError, 'UNKNOWN_OBSERVATION_MODEL'):
                verify_context_record(ROOT, {}, path)

    def test_canonical_decision_inventory_cannot_be_narrowed(self):
        from verification_phase_observations import same_scope
        contract = json.loads((ROOT / 'artifacts/verification/current/source-control-flow/inputs/reviewed-inventory.json').read_bytes())
        same_scope(contract, contract)
        changed = copy.deepcopy(contract)
        changed['requiredDecisionIds'].pop()
        with self.assertRaisesRegex(ValueError, 'CANONICAL_INVENTORY_CHANGED'):
            same_scope(changed, contract)


class FreshObservationTests(unittest.TestCase):
    setUpClass = classmethod(ObservationReviewTests.setUpClass.__func__)
    def test_actual_fresh_managed_observation(self):
        case = next(c for c in self.contract['cases'] if c['id'] == 'c407-unit-valued-return-after-move')
        outcomes = {s: {'path': f"artifacts/verification/runs/0136fee7f156/source-control-flow/managed-{case['id']}.{s}.json", 'sha256': self.origin.hashes.hash(ROOT / f"artifacts/verification/runs/0136fee7f156/source-control-flow/managed-{case['id']}.{s}.json")} for s in ('compile', 'run')}
        self.origin.inspect_case(self.contract, case, 'managed', outcomes)
        with self.assertRaisesRegex(ValueError, 'OBSERVATION_STAGE_SCOPE'):
            self.origin.inspect_case(self.contract, case, 'managed', {'compile': outcomes['compile']})
        bad = copy.deepcopy(case)
        bad['fixture']['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'REFERENCE_CHANGED'):
            self.origin.inspect_case(self.contract, bad, 'managed', outcomes)


if __name__ == '__main__':
    unittest.main()
