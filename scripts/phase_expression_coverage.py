"""Canonical expression coverage using the complete original responsibility set.

The sealed type-phase producer remains unchanged. This consumer preserves the
expression source/runtime partition and reuses its closed original readers;
it never starts a compiler, program, or artifact cleanup command.
"""
import argparse
import json
from pathlib import Path

from source_phase_context import source_sets, validate_build
from verification_focused_proof import closed_processes
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require

ROOT = Path(__file__).resolve().parent.parent
PHASE = 'expression-lowering'
MODEL = 'original-expression-responsibility-scopes-v1'
CORE = ('sourceScopes', 'requiredDecisionIds', 'decisions')
RECORDS = ('managedFirstRecord', 'sourceComparisonRecord', 'pairedRecord')
SOURCE_IDS = frozenset(PHASE + '.' + name for name in (
    'canonical-final-value-input-provider', 'ordinary-generic-call-and-result-provider',
    'declared-runtime-native-com-input-provider', 'module-output-consumer-boundary',
    'stream-plan-input-provider', 'module-type-recipe-input-provider',
    'library-signature-projection-boundary', 'platform-runtime-output-consumer-boundary',
    'platform-operation-value-and-owner-provider', 'backend-arena-text-value-consumer',
    'backend-runtime-callback-feature-provider', 'backend-instruction-storage-serializer-boundary'))
RUNTIME_IDS = frozenset(PHASE + '.' + name for name in (
    'ordinary-parameter-exact-name-admission', 'dyn-conversion-and-dispatch-facts',
    'checked-box-allocation-provider-consumer', 'dictionary-set-allocation-source-owner-provider',
    'shared-task-owner-value-index', 'collection-exchange-bitset-values',
    'deque-heap-capacity-readonly-canonical-values', 'canonical-borrowed-enum-payload',
    'terminal-owned-tap-binding-and-transfer', 'junction-intrinsic-input-and-result',
    'c385-exact-family-and-shared-materialization',
    'cooperative-coroutine-diagnostics-and-affine-payload'))
RUNTIME_KINDS = {identity: 'original-runtime-and-source-observer' for identity in RUNTIME_IDS}
RUNTIME_KINDS[PHASE + '.c385-exact-family-and-shared-materialization'] = 'original-runtime-source-and-observer'
RUNTIME_KINDS[PHASE + '.cooperative-coroutine-diagnostics-and-affine-payload'] = 'original-runtime-source-observer-and-allocation'


def responsibility_partition(inventory, units):
    required = inventory['requiredDecisionIds']
    ids = [u['decisionId'] for u in units]
    source = {u['decisionId'] for u in units if u['kind'] == 'original-named-source-registration'}
    runtime = {u['decisionId'] for u in units
               if u['decisionId'] in RUNTIME_KINDS and u['kind'] == RUNTIME_KINDS[u['decisionId']]}
    require(len(required) == len(set(required)) == len(ids) == len(set(ids)) == 24
            and set(required) == set(ids) == SOURCE_IDS | RUNTIME_IDS
            and source == SOURCE_IDS and runtime == RUNTIME_IDS,
            'EXPRESSION_COVERAGE_ORIGINAL_RESPONSIBILITY_SCOPE')
    require(all(type(u.get(k)) is int and u[k] == v for u in units
                for k, v in (('completed', 1), ('total', 1), ('phaseCompletionCredit', 0)))
            and all(u.get('compilerDefectClosureCredit', 0) == 0 for u in units),
            'EXPRESSION_COVERAGE_RESPONSIBILITY_NOT_COMPLETE')


def original_reader_command(original, job):
    """Only an output-path projection may change an authenticated reader."""
    expected = dict(original)
    expected['args'] = list(original['args'])
    require(expected['args'][:3] == ['-X', 'utf8', '-c'],
            'EXPRESSION_COVERAGE_ORIGINAL_READER_REQUIRED')
    if job['projection'] == 'output-path-only':
        require(len(expected['args']) == 5, 'EXPRESSION_COVERAGE_READER_PROJECTION')
        require(Path(expected['args'][4]).resolve()
                == (Path(original['cwd']) / job['expected']['path']).resolve(),
                'EXPRESSION_COVERAGE_ORIGINAL_OUTPUT_CHANGED')
        expected['args'][4] = str(Path(job['command']['cwd']) / job['refreshed'])
    else:
        require(job['projection'] == 'unchanged-read-only-reader',
                'EXPRESSION_COVERAGE_READER_PROJECTION')
    expected['label'] = '기존 근거 재검증: ' + original['label']
    require(expected == job['command'], 'EXPRESSION_COVERAGE_ORIGINAL_READER_CHANGED')


class ExpressionCoverage:
    def __init__(self, root, contract):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        self.path = self.local(contract)
        self.hashes.hash(self.path)
        self.contract = read(self.path)
        require(self.contract.get('schemaVersion') == 1
                and self.contract.get('phase') == PHASE
                and self.contract.get('executionEvidenceModel') == MODEL
                and self.contract.get('claimsGoalComplete') is False,
                'EXPRESSION_COVERAGE_UNKNOWN_MODEL')

    def local(self, name):
        path = (self.root / name).resolve()
        require(path.is_relative_to(self.root), 'EXPRESSION_COVERAGE_REFERENCE_BOUNDARY')
        return path

    def reference(self, name):
        path = self.local(name)
        return {'path': path.relative_to(self.root).as_posix(), 'sha256': self.hashes.hash(path)}

    def linked(self, reference):
        path = self.local(reference['path'])
        require(self.hashes.hash(path) == reference['sha256'].upper(),
                'EXPRESSION_COVERAGE_REFERENCE_CHANGED')
        return read(path)

    def refresh(self, index):
        manifest = self.linked(self.contract['refreshManifest'])
        execution = self.linked(self.contract['refreshExecution'])
        require(manifest['bindingIndex'] == self.contract['bindingIndex']
                and manifest['sourceContext'] == self.contract['sourceContext']
                and manifest['sourceInventory'] == self.contract['sourceInventory']
                and manifest['totalResponsibilities'] == 24
                and execution.get('status') == 'passed'
                and execution.get('completed') == execution.get('total') == 24
                and execution.get('refreshJobs') == manifest['totalJobs']
                and execution.get('inputsStable') is True
                and execution.get('processesStopped') is True
                and execution.get('newCompilerInvocations') == 0
                and execution.get('newRuntimeExecutions') == 0,
                'EXPRESSION_COVERAGE_REFRESH_NOT_CLOSED')
        for name, digest in execution['inputHashes'].items():
            path = Path(name).resolve()
            require(path.is_relative_to(self.root)
                    or path == (self.root.parent/'AgenticShaping/scripts/run-workflow.mjs').resolve(),
                    'EXPRESSION_COVERAGE_REFRESH_INPUT_BOUNDARY')
            require(self.hashes.hash(path) == digest.upper(),
                    'EXPRESSION_COVERAGE_REFRESH_INPUT_CHANGED')
        processes = closed_processes(execution,
            self.local(self.contract['refreshExecution']['path']), self.hashes)
        require(len(processes) == 1, 'EXPRESSION_COVERAGE_REFRESH_PROCESS_SCOPE')
        workflow = execution['workflow']
        plan_path, state_path = self.local(workflow['plan']), self.local(workflow['state'])
        plan, state = read(plan_path), read(state_path)
        require(state.get('status') == 'completed'
                and state.get('planSha256', '').upper() == self.hashes.hash(plan_path)
                and len(plan['stages']) == len(state['stages']) == 2
                and execution['processes'][0]['command'][-2:] == [str(plan_path), str(state_path)],
                'EXPRESSION_COVERAGE_WORKFLOW_NOT_CLOSED')
        self.hashes.hash(state_path)
        require(execution['inputHashes'].get(str(plan_path)) == self.hashes.hash(plan_path),
                'EXPRESSION_COVERAGE_REFRESH_COMMAND_CHANGED')
        for stage, row in zip(plan['stages'], state['stages']):
            require(stage['id'] == row['id'] and row['status'] == 'completed'
                    and len(row['attempts']) == 1, 'EXPRESSION_COVERAGE_WORKFLOW_STAGE')
            attempt = row['attempts'][0]
            require(attempt['status'] == 'passed'
                    and len(attempt['actions']) == len(stage['actions'])
                    and len(attempt['checks']) == len(stage['checks']) > 0,
                    'EXPRESSION_COVERAGE_WORKFLOW_STAGE')
            for actual in attempt['actions'] + attempt['checks']:
                require(actual['status'] == 'passed' and actual['exitCode'] == 0,
                        'EXPRESSION_COVERAGE_WORKFLOW_COMMAND')
                for stream in ('stdout', 'stderr'):
                    log = self.local(actual[stream + 'Path'])
                    require(log.is_relative_to(state_path.parent)
                            and self.hashes.hash(log) == actual[stream + 'Sha256'].upper(),
                            'EXPRESSION_COVERAGE_WORKFLOW_LOG_CHANGED')
        jobs = manifest['jobs']
        names = [job['expected']['path'] for job in jobs]
        require(len(names) == len(set(names)) == manifest['totalJobs']
                and len(jobs) == len(plan['stages'][0]['actions']),
                'EXPRESSION_COVERAGE_REFRESH_JOB_SCOPE')
        refreshed = {}
        for job, action in zip(jobs, plan['stages'][0]['actions']):
            require(action == job['command'], 'EXPRESSION_COVERAGE_REFRESH_ACTION_CHANGED')
            origin = self.linked(job['origin']['execution'])
            origin_plan = self.linked(job['origin']['workflow'])
            require(origin['status'] == 'passed' and origin['inputsStable'] is True
                    and origin['processesStopped'] is True
                    and origin['inputHashes'].get(str(self.local(job['origin']['workflow']['path'])))
                        == job['origin']['workflow']['sha256'],
                    'EXPRESSION_COVERAGE_ORIGINAL_READER_NOT_CLOSED')
            stage, kind, offset = job['origin']['stageAndCommand']
            command = origin_plan['stages'][stage][kind][offset]
            original_reader_command(command.get('command', command), job)
            original = self.linked(job['expected'])
            fresh = self.local(job['refreshed'])
            self.hashes.hash(fresh)
            require(read(fresh) == original, 'EXPRESSION_COVERAGE_REFRESH_RESULT_CHANGED')
            refreshed[job['expected']['path']] = job['expected']
        require(all(refreshed.get(u['proof']['path']) == u['proof'] for u in index['units']),
                'EXPRESSION_COVERAGE_UNREFRESHED_RESPONSIBILITY')
        return manifest

    def expected(self):
        inventory = self.contract['inventory']
        frozen = self.linked(self.contract['sourceInventory'])
        current = next(r['decisionInventory'] for r in read(
            self.root/'scripts/contracts/structural-parity-detail.json')['phaseProgress'] if r['phase'] == PHASE)
        require(all(current[k] == inventory[k] == frozen[k] for k in CORE),
                'EXPRESSION_COVERAGE_ORIGINAL_INVENTORY_CHANGED')
        index = self.linked(self.contract['bindingIndex'])
        responsibility_partition(inventory, index['units'])
        manifest = self.refresh(index)
        source = self.linked(manifest['sourceRegistrationEvidence'])
        require(set(source['decisionIds']) == SOURCE_IDS
                and source['completed'] == source['total'] == len(source['rows']) == 12
                and {r['decisionId'] for r in source['rows']} == SOURCE_IDS
                and source['newCompilerInvocations'] == source['newRuntimeExecutions'] == 0
                and source['phaseCompletionCredit'] == 0 and source['claimsGoalComplete'] is False
                and all(u['proof'] == manifest['sourceRegistrationEvidence']
                        for u in index['units'] if u['decisionId'] in SOURCE_IDS),
                'EXPRESSION_COVERAGE_SOURCE_REGISTRATION_SCOPE')
        context = self.linked(self.contract['sourceContext'])
        require(context['inventory'] == self.contract['sourceInventory']
                and source['currentSourceContext'] == self.contract['sourceContext'],
                'EXPRESSION_COVERAGE_SOURCE_CONTEXT_CHANGED')
        _, sources = source_sets(self.root, PHASE, inventory)
        for name, digest in (sources['managed'] | sources['selfhost']).items():
            require(self.hashes.hash(self.local(name)) == digest,
                    'EXPRESSION_COVERAGE_CURRENT_SOURCE_CHANGED')
        binaries = {}
        for side, reference in context['buildViews'].items():
            build = self.linked(reference)
            validate_build(self.root, PHASE, side, build, sources[side])
            self.hashes.hash(self.local(build['actualBuildRecord']['path']))
            require(self.hashes.hash(self.local(build['binary']['path'])) == build['binary']['sha256'],
                    'EXPRESSION_COVERAGE_CURRENT_BINARY_CHANGED')
            binaries[side] = {**build['binary'], 'buildRecord': reference['path'],
                              'buildRecordSha256': reference['sha256']}
        units = {u['decisionId']: u for u in index['units']}
        common = {'schemaVersion': 1, 'status': 'passed', 'phase': PHASE,
            'mode': 'phase-exhaustive', 'executionEvidenceModel': MODEL,
            'countingUnit': 'complete original responsibility scopes, not program executions',
            'completed': 24, 'total': 24, 'decisionIds': inventory['requiredDecisionIds'],
            'cases': [{'id': identity, 'decisionIds': [identity], 'status': 'passed',
                       'originalScopeBinding': units[identity]} for identity in inventory['requiredDecisionIds']],
            'inputStable': True, 'exitCode': 0, 'failureIds': [], 'orphanProcessIds': [], 'canceled': False,
            'executionInputs': {'runner': self.reference(Path(__file__)), 'contract': self.reference(self.path)},
            'originalRefresh': self.contract['refreshExecution'], 'newCompilerInvocations': 0,
            'phaseCompletionCredit': 0, 'claimsGoalComplete': False}
        managed = {**common, 'compilerBinaries': {'managed': binaries['managed']},
                   'sourceHashesStart': sources['managed'], 'sourceHashesEnd': sources['managed']}
        managed_ref = self.reference(inventory['managedFirstRecord']) if self.local(inventory['managedFirstRecord']).exists() else None
        comparison = {'schemaVersion': 1, 'status': 'compared', 'phase': PHASE,
            'managedFirstRecord': managed_ref, 'sourceHashes': sources['managed'] | sources['selfhost'],
            'decisions': inventory['decisions'], 'originalRefresh': self.contract['refreshExecution']}
        paired = {**common, 'compilerBinaries': binaries,
            'sourceHashesStart': comparison['sourceHashes'], 'sourceHashesEnd': comparison['sourceHashes'],
            'managedFirstRecord': managed_ref}
        return inventory, managed, comparison, paired

    def assemble(self):
        inventory, managed, _, _ = self.expected()
        require(not any(self.local(inventory[k]).exists() for k in RECORDS), 'EXPRESSION_COVERAGE_OUTPUT_EXISTS')
        write_json_atomic(self.local(inventory['managedFirstRecord']), managed)
        _, _, comparison, _ = self.expected()
        write_json_atomic(self.local(inventory['sourceComparisonRecord']), comparison)
        _, _, _, paired = self.expected()
        paired['sourceComparisonRecord'] = self.reference(inventory['sourceComparisonRecord'])
        write_json_atomic(self.local(inventory['pairedRecord']), paired)
        self.hashes.finish()
        return {'status': 'assembled-expression-original-coverage-not-canonical-acceptance', 'completed': 24, 'total': 24}


def validate_canonical(root, inventory):
    root = Path(root).resolve()
    paired_path = (root / inventory['pairedRecord']).resolve()
    require(paired_path.is_relative_to(root), 'EXPRESSION_COVERAGE_REFERENCE_BOUNDARY')
    paired = read(paired_path)
    check = ExpressionCoverage(root, paired['executionInputs']['contract']['path'])
    expected_inventory, managed, comparison, expected = check.expected()
    require(all(inventory[k] == expected_inventory[k] for k in CORE + RECORDS),
            'EXPRESSION_COVERAGE_CANONICAL_SCOPE_CHANGED')
    expected['sourceComparisonRecord'] = check.reference(inventory['sourceComparisonRecord'])
    require(check.linked(check.reference(inventory['managedFirstRecord'])) == managed
            and check.linked(check.reference(inventory['sourceComparisonRecord'])) == comparison
            and paired == expected, 'EXPRESSION_COVERAGE_CANONICAL_RECORD_CHANGED')
    check.hashes.finish()
    return {'status': 'verified-canonical-complete-original-expression-responsibilities',
            'completed': 24, 'total': 24, 'sourceOnly': 12, 'runtimeOrObserver': 12,
            'newCompilerInvocations': 0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--assemble', action='store_true')
    args = parser.parse_args()
    coverage = ExpressionCoverage(ROOT, args.contract)
    print(json.dumps(coverage.assemble() if args.assemble else validate_canonical(ROOT, coverage.contract['inventory'])))
