"""Canonical type coverage from complete original responsibility scopes.

Source-only obligations stay source-only. Runtime, negative, metadata and
helper obligations retain their original readers and execution contracts.
The closed refresh consumes those readers; its jobs are not new program runs.
"""
import argparse
import json
from pathlib import Path

from source_phase_context import authority, source_sets
from verification_focused_proof import closed_processes
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require
from verification_source_responsibilities import SOURCE_ONLY_TYPE_IDS, observe

MODEL = 'original-type-responsibility-scopes-v1'
CORE = ('sourceScopes', 'requiredDecisionIds', 'decisions')
RECORDS = ('managedFirstRecord', 'sourceComparisonRecord', 'pairedRecord')
ROOT = Path(__file__).resolve().parent.parent


def responsibility_partition(inventory, source_ids, units):
    """Reject gaps, duplicates and reclassification before reading receipts."""
    required = inventory['requiredDecisionIds']
    runtime = [row['decisionId'] for row in units]
    require(len(required) == len(set(required)) == 49
            and set(source_ids) == SOURCE_ONLY_TYPE_IDS
            and len(source_ids) == 7 and len(runtime) == len(set(runtime)) == 42
            and not set(source_ids).intersection(runtime)
            and set(required) == set(source_ids) | set(runtime),
            'TYPE_COVERAGE_ORIGINAL_RESPONSIBILITY_SCOPE')
    require(all(type(row.get('completed')) is int and row['completed'] == 1
                and type(row.get('total')) is int and row['total'] == 1
                and row.get('phaseCompletionCredit') == 0 for row in units),
            'TYPE_COVERAGE_RESPONSIBILITY_NOT_COMPLETE')


def equivalent_refresh(original, refreshed, name):
    # This one observer emits the time it re-read unchanged AS records. The
    # time is allowed to advance; every scope, row and result must still match.
    if Path(name).name == 'placement-existing-workflows-current-read-supervised.json':
        original = {k: v for k, v in original.items() if k != 'observedAtUtc'}
        refreshed = {k: v for k, v in refreshed.items() if k != 'observedAtUtc'}
    require(original == refreshed, 'TYPE_COVERAGE_REFRESH_RESULT_CHANGED')


class TypeCoverage:
    def __init__(self, root, contract):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        self.path = self.local(contract)
        self.hashes.hash(self.path)
        self.contract = read(self.path)
        require(self.contract.get('schemaVersion') == 1
                and self.contract.get('phase') == 'type-commit'
                and self.contract.get('executionEvidenceModel') == MODEL
                and self.contract.get('claimsGoalComplete') is False,
                'TYPE_COVERAGE_UNKNOWN_MODEL')

    def local(self, name):
        path = (self.root / name).resolve()
        require(path.is_relative_to(self.root), 'TYPE_COVERAGE_REFERENCE_BOUNDARY')
        return path

    def reference(self, name):
        path = self.local(name)
        return {'path': path.relative_to(self.root).as_posix(), 'sha256': self.hashes.hash(path)}

    def linked(self, reference):
        path = self.local(reference['path'])
        require(self.hashes.hash(path) == reference['sha256'].upper(),
                'TYPE_COVERAGE_REFERENCE_CHANGED')
        return read(path)

    def refresh(self, index):
        manifest = self.linked(self.contract['refreshManifest'])
        execution = self.linked(self.contract['refreshExecution'])
        require(manifest['bindingIndex'] == self.contract['bindingIndex']
                and manifest['sourceContract'] == self.contract['sourceContract']
                and manifest['totalResponsibilities'] == 49
                and execution.get('status') == 'passed'
                and execution.get('completed') == execution.get('total') == 49
                and execution.get('refreshJobs') == manifest['totalJobs']
                and execution.get('inputsStable') is True
                and execution.get('processesStopped') is True
                and execution.get('newCompilerInvocations') == 0
                and execution.get('newRuntimeExecutions') == 0,
                'TYPE_COVERAGE_REFRESH_NOT_CLOSED')
        for name, digest in execution['inputHashes'].items():
            # Preserve the bytes of a sealed producer when its later change is
            # the canonical dispatch integration itself. The existing registry
            # permits only the explicitly enumerated producer tools.
            path = Path(name).resolve()
            if path.is_relative_to(self.root):
                path = authority.phase_input_file(self.root, name, digest)
            require(self.hashes.hash(path) == digest.upper(),
                    'TYPE_COVERAGE_REFRESH_INPUT_CHANGED')
        processes = closed_processes(execution,
            self.local(self.contract['refreshExecution']['path']), self.hashes)
        require(len(processes) == 1, 'TYPE_COVERAGE_REFRESH_PROCESS_SCOPE')
        workflow = execution['workflow']
        plan_path, state_path = self.local(workflow['plan']), self.local(workflow['state'])
        plan, state = read(plan_path), read(state_path)
        require(state.get('status') == 'completed'
                and state.get('planSha256', '').upper() == self.hashes.hash(plan_path)
                and len(plan['stages']) == len(state['stages']) == 2,
                'TYPE_COVERAGE_WORKFLOW_NOT_CLOSED')
        self.hashes.hash(state_path)
        command = execution['processes'][0]['command']
        require(command[-2:] == [str(plan_path), str(state_path)]
                and execution['inputHashes'].get(str(plan_path)) == self.hashes.hash(plan_path),
                'TYPE_COVERAGE_REFRESH_COMMAND_CHANGED')
        for stage, row in zip(plan['stages'], state['stages']):
            require(stage['id'] == row['id'] and row['status'] == 'completed'
                    and len(row['attempts']) == 1, 'TYPE_COVERAGE_WORKFLOW_STAGE')
            attempt = row['attempts'][0]
            require(attempt['status'] == 'passed'
                    and len(attempt['actions']) == len(stage['actions'])
                    and len(attempt['checks']) == len(stage['checks']) > 0,
                    'TYPE_COVERAGE_WORKFLOW_STAGE')
            for actual in attempt['actions'] + attempt['checks']:
                require(actual['status'] == 'passed' and actual['exitCode'] == 0,
                        'TYPE_COVERAGE_WORKFLOW_COMMAND')
                for stream in ('stdout', 'stderr'):
                    log = self.local(actual[stream + 'Path'])
                    require(log.is_relative_to(state_path.parent)
                            and self.hashes.hash(log) == actual[stream + 'Sha256'].upper(),
                            'TYPE_COVERAGE_WORKFLOW_LOG_CHANGED')
        jobs = manifest['jobs']
        names = [job['expected']['path'] for job in jobs]
        require(len(names) == len(set(names)) == manifest['totalJobs']
                and len(jobs) == len(plan['stages'][0]['actions']),
                'TYPE_COVERAGE_REFRESH_JOB_SCOPE')
        refreshed = {}
        for job in jobs:
            original = self.linked(job['expected'])
            fresh = self.local(job['refreshed'])
            self.hashes.hash(fresh)
            equivalent_refresh(original, read(fresh), job['expected']['path'])
            refreshed[job['expected']['path']] = job['expected']
        for unit in index['units']:
            require(refreshed.get(unit['proof']['path']) == unit['proof'],
                    'TYPE_COVERAGE_UNREFRESHED_RESPONSIBILITY')
        return manifest, refreshed

    def expected(self):
        inventory = self.contract['inventory']
        source = observe(self.local(self.contract['sourceContract']['path']), root=self.root)
        require(source['contract'] == self.contract['sourceContract'],
                'TYPE_COVERAGE_SOURCE_CONTRACT_CHANGED')
        frozen = self.linked(self.linked(self.contract['sourceContract'])['sourceInventory'])
        original = next(row['decisionInventory'] for row in frozen['phaseProgress']
                        if row['phase'] == 'type-commit')
        require(all(inventory[k] == original[k] for k in CORE),
                'TYPE_COVERAGE_ORIGINAL_INVENTORY_CHANGED')
        index = self.linked(self.contract['bindingIndex'])
        responsibility_partition(inventory, [row['decisionId'] for row in source['rows']], index['units'])
        manifest, refreshed = self.refresh(index)
        require(refreshed.get(self.contract['sourceEvidence']['path']) == self.contract['sourceEvidence']
                and self.linked(self.contract['sourceEvidence']) == source,
                'TYPE_COVERAGE_SOURCE_EVIDENCE_CHANGED')
        _, sources = source_sets(self.root, 'type-commit', inventory)
        binaries = {}
        for side, reference in source['buildViews'].items():
            build = self.linked(reference)
            binaries[side] = {**build['binary'], 'buildRecord': reference['path'],
                              'buildRecordSha256': reference['sha256']}
        rows = {row['decisionId']: {'kind': 'original-source-only', 'evidence': self.contract['sourceEvidence']}
                for row in source['rows']}
        for unit in index['units']:
            rows[unit['decisionId']] = {'kind': 'original-runtime-or-compiled-observer',
                                       'evidence': unit['proof'], 'execution': unit['execution']}
        common = {'schemaVersion': 1, 'status': 'passed', 'phase': 'type-commit',
            'mode': 'phase-exhaustive', 'executionEvidenceModel': MODEL,
            'countingUnit': 'complete original responsibility scopes, not program executions',
            'completed': 49, 'total': 49, 'decisionIds': inventory['requiredDecisionIds'],
            'cases': [{'id': identity, 'decisionIds': [identity], 'status': 'passed',
                       'originalScopeBinding': rows[identity]} for identity in inventory['requiredDecisionIds']],
            'inputStable': True, 'exitCode': 0, 'failureIds': [], 'orphanProcessIds': [], 'canceled': False,
            'executionInputs': {'runner': self.reference(Path(__file__)), 'contract': self.reference(self.path)},
            'originalRefresh': self.contract['refreshExecution'], 'newCompilerInvocations': 0,
            'phaseCompletionCredit': 0, 'claimsGoalComplete': False}
        managed = {**common, 'compilerBinaries': {'managed': binaries['managed']},
                   'sourceHashesStart': sources['managed'], 'sourceHashesEnd': sources['managed']}
        managed_ref = self.reference(inventory['managedFirstRecord']) if self.local(inventory['managedFirstRecord']).exists() else None
        comparison = {'schemaVersion': 1, 'status': 'compared', 'phase': 'type-commit',
                      'managedFirstRecord': managed_ref,
                      'sourceHashes': sources['managed'] | sources['selfhost'],
                      'decisions': inventory['decisions'], 'originalRefresh': self.contract['refreshExecution']}
        paired = {**common, 'compilerBinaries': binaries,
                  'sourceHashesStart': comparison['sourceHashes'], 'sourceHashesEnd': comparison['sourceHashes'],
                  'managedFirstRecord': managed_ref}
        return inventory, managed, comparison, paired

    def assemble(self):
        inventory, managed, _, _ = self.expected()
        require(not any(self.local(inventory[k]).exists() for k in RECORDS), 'TYPE_COVERAGE_OUTPUT_EXISTS')
        write_json_atomic(self.local(inventory['managedFirstRecord']), managed)
        _, _, comparison, _ = self.expected()
        write_json_atomic(self.local(inventory['sourceComparisonRecord']), comparison)
        _, _, _, paired = self.expected()
        paired['sourceComparisonRecord'] = self.reference(inventory['sourceComparisonRecord'])
        write_json_atomic(self.local(inventory['pairedRecord']), paired)
        self.hashes.finish()
        return {'status': 'assembled-type-original-coverage-not-canonical-acceptance', 'completed': 49, 'total': 49}


def validate_canonical(root, inventory):
    root = Path(root).resolve()
    paired_path = (root / inventory['pairedRecord']).resolve()
    require(paired_path.is_relative_to(root), 'TYPE_COVERAGE_REFERENCE_BOUNDARY')
    paired = read(paired_path)
    check = TypeCoverage(root, paired['executionInputs']['contract']['path'])
    expected_inventory, managed, comparison, expected = check.expected()
    require(all(inventory[k] == expected_inventory[k] for k in CORE + RECORDS),
            'TYPE_COVERAGE_CANONICAL_SCOPE_CHANGED')
    expected['sourceComparisonRecord'] = check.reference(inventory['sourceComparisonRecord'])
    require(check.linked(check.reference(inventory['managedFirstRecord'])) == managed
            and check.linked(check.reference(inventory['sourceComparisonRecord'])) == comparison
            and paired == expected, 'TYPE_COVERAGE_CANONICAL_RECORD_CHANGED')
    check.hashes.finish()
    return {'status': 'verified-canonical-complete-original-type-responsibilities',
            'completed': 49, 'total': 49, 'sourceOnly': 7, 'runtimeOrObserver': 42,
            'newCompilerInvocations': 0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--assemble', action='store_true')
    args = parser.parse_args()
    coverage = TypeCoverage(ROOT, args.contract)
    result = coverage.assemble() if args.assemble else validate_canonical(ROOT, coverage.contract['inventory'])
    print(json.dumps(result))
