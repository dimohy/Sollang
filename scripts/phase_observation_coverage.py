"""Assemble exhaustive phase coverage from immutable imported and fresh runs.

Source review and compiler birth provenance are checked now. Original runtime
inputs, commands, output hashes and processes remain in their untouched records.
An exhaustive observation set does not grant canonical phase promotion by itself.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from verification_observations import SealedOrigin, read, require
from verification_json_records import write_json_atomic

MODEL = 'immutable-observation-set-v1'


class CoverageReview(SealedOrigin):
    def reference(self, path):
        path = self.local(path)
        return {'path': path.relative_to(self.root).as_posix(), 'sha256': self.hashes.hash(path)}

    def coverage(self, contract_path, side):
        require(side in ('managed', 'selfhost'), 'UNKNOWN_SIDE')
        contract_ref = self.reference(contract_path)
        contract = self.linked(contract_ref)
        source_count = self.review_consumer(contract)
        inventory = self.linked(contract['reviewedInventory'])
        origin_ids = {c['id'] for c in self.contract['cases']}
        rows, imported, fresh = [], [], []
        binary = contract['compilerBinaries'][side]
        for case in contract['cases']:
            if case['id'] in origin_ids:
                observed = self.admit_case(contract, case, side)
                imported.append(case['id'])
                binding = {'kind': 'imported', 'originContract': self.snapshot['contract']}
            else:
                refs = {stage: self.reference(Path(contract['evidenceDirectory']) /
                        f'{side}-{case["id"]}.{stage}.json') for stage in case['expectedStages']}
                for ref in refs.values():
                    value = self.linked(ref)
                    require(value['phase'] == contract['phase'], 'FRESH_PHASE_CHANGED')
                    pins = value['inputHashesStart']
                    require(pins.get(contract_ref['path'], '').upper() == contract_ref['sha256'],
                            'FRESH_CONTRACT_NOT_PINNED')
                    runner = 'scripts/verify-source-phase.ps1'
                    expected_runner = self.snapshot['producerTools'][runner]['originalSha256']
                    require(pins.get(runner, '').upper() == expected_runner.upper(), 'FRESH_PRODUCER_NOT_PINNED')
                observed = self.inspect_case(contract, case, side, refs)
                fresh.append(case['id'])
                binding = {'kind': 'fresh', 'originContract': contract_ref}
            rows.append({'id': case['id'], 'fixture': case['fixture'], 'decisionIds': case['decisionIds'],
                         'status': 'passed', 'exitCode': 0, 'failureIds': [], 'orphanProcessIds': [],
                         'canceled': False, 'compilerBinaries': {side: binary},
                         'outcomes': {side: observed['outcomes']}, 'observationBinding': binding})
        require(len(rows) == len({r['id'] for r in rows}) == len(contract['cases']), 'COVERAGE_INCOMPLETE')
        batch_ref = self.records[side]['wholeFixtureBatch']
        require(self.local(batch_ref['path']) == self.local(contract['batchReports'][side]), 'WHOLE_BATCH_CHANGED')
        batch = self.linked(batch_ref)
        require(batch['state'] == 'passed' and batch['completed'] == batch['passed'] == batch['total'] == 405
                and batch['failed'] == batch['missing'] == 0 and all(c['Success'] for c in batch['results'])
                and batch['compilerSha256'].upper() == binary['sha256'].upper()
                and batch['phaseFixturePlan'] == contract['wholeFixturePlan'], 'WHOLE_BATCH_NOT_PASSED')
        import source_phase_context as context
        _, sources = context.source_sets(self.root, contract['phase'], inventory)
        record = {'schemaVersion': 1, 'status': 'passed', 'phase': contract['phase'],
                  'mode': 'phase-exhaustive', 'executionEvidenceModel': MODEL,
                  'completed': len(rows), 'total': len(rows), 'exitCode': 0, 'failureIds': [],
                  'orphanProcessIds': [], 'canceled': False, 'inputStable': True,
                  'sourceHashesStart': sources[side], 'sourceHashesEnd': sources[side],
                  'decisionIds': contract['decisionIds'], 'compilerBinaries': {side: binary},
                  'executionInputs': {'runner': self.reference(Path(__file__)), 'contract': contract_ref},
                  'observationOrigin': self.reference(self.snapshot_path), 'wholeFixtureBatch': batch_ref,
                  'cases': rows, 'reusedObservations': len(imported), 'newExecutions': len(fresh),
                  'importedCaseIds': imported, 'freshCaseIds': fresh, 'reviewedSourceCount': source_count,
                  'phaseCompletionCredit': 0, 'sourceReviewMeaning': 'Current source and compiler-birth review; runtime input snapshots remain in each original stage record.',
                  'observedAtUtc': datetime.now(timezone.utc).isoformat()}
        self.reference(Path(__file__).with_name('verification_observations.py'))
        self.hashes.finish()
        return record

    def verify_coverage(self, contract_path, side, record_path):
        record = self.linked(self.reference(record_path))
        actual = self.coverage(contract_path, side)
        fields = set(actual) - {'observedAtUtc'}
        require(all(record.get(k) == actual[k] for k in fields), 'COVERAGE_RECORD_CHANGED_OR_INCOMPLETE')
        return record


def assemble_managed(root, contract_path, origin_path, review_path):
    check = CoverageReview(root, origin_path)
    contract = check.linked(check.reference(contract_path))
    inventory = check.linked(contract['reviewedInventory'])
    review = check.linked(check.reference(review_path))
    output = root / inventory['managedFirstRecord']
    comparison_output = root / contract['sourceComparisonRecord']
    require(not output.exists() and not comparison_output.exists(), 'FRESH_COVERAGE_OUTPUT_REQUIRED')
    record = check.coverage(contract_path, 'managed')
    require(review['phase'] == contract['phase'] and review['decisions'] == inventory['decisions'],
            'SOURCE_COMPARISON_DECISIONS_CHANGED')
    import source_phase_context as context
    _, sources = context.source_sets(root, contract['phase'], inventory)
    require(review['sourceHashes'] == (sources['managed'] | sources['selfhost']), 'SOURCE_COMPARISON_CHANGED')
    dependencies = review['sharedDependencyHashes']
    require(isinstance(dependencies, dict), 'SOURCE_COMPARISON_DEPENDENCIES_MISSING')
    for name, expected in dependencies.items():
        check.link_hash({'path': name, 'sha256': expected})
    check.hashes.finish()
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(output, record)
    verified = CoverageReview(root, origin_path)
    verified.verify_coverage(contract_path, 'managed', output)
    comparison = dict(review)
    comparison.update(status='compared', managedFirstRecord=verified.reference(output),
                      observationCoverageModel=MODEL, observedAtUtc=datetime.now(timezone.utc).isoformat())
    verified.hashes.finish()
    write_json_atomic(comparison_output, comparison)
    return {'status': 'managed-observation-coverage-verified', 'completed': record['completed'],
            'total': record['total'], 'reusedObservations': record['reusedObservations'],
            'newExecutions': record['newExecutions'], 'phaseCompletionCredit': 0,
            'managedRecord': str(output), 'sourceComparison': str(comparison_output)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--origin', type=Path, required=True)
    parser.add_argument('--source-review', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(assemble_managed(args.root.resolve(), args.contract, args.origin, args.source_review)))


if __name__ == '__main__':
    main()
