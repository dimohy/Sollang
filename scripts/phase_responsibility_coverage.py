"""Canonical admission of complete original responsibility scopes.

Reuses closed readers and source/build verification; it never runs a compiler.
The earlier expression/type consumers retain their immutable evidence models.
"""
import argparse
import json
from pathlib import Path

from phase_expression_coverage import ExpressionCoverage, CORE, RECORDS
from source_phase_context import authority, source_sets, validate_build
from verification_focused_proof import closed_processes
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require

ROOT = Path(__file__).resolve().parent.parent
MODEL = 'original-responsibility-scopes-v1'
SUPPORTED = {'control-flow': (22, 11)}
SOURCE_KIND = 'original-named-source-registration'
RUNTIME_KIND = 'original-runtime-and-source-observer'


def partition(inventory, units, source_ids, *, supported=SUPPORTED):
    phase = inventory.get('phase')
    require(phase in supported, 'RESPONSIBILITY_COVERAGE_UNSUPPORTED_PHASE')
    total, source_count = supported[phase]
    required = inventory['requiredDecisionIds']
    ids = [u['decisionId'] for u in units]
    require(len(required) == len(set(required)) == len(ids) == len(set(ids)) == total
            and set(ids) == set(required), 'RESPONSIBILITY_COVERAGE_ORIGINAL_SCOPE')
    source = {u['decisionId'] for u in units if u['kind'] == SOURCE_KIND}
    runtime = {u['decisionId'] for u in units if u['kind'] == RUNTIME_KIND}
    require(len(source) == source_count and source == set(source_ids)
            and source.isdisjoint(runtime) and source | runtime == set(required),
            'RESPONSIBILITY_COVERAGE_PARTITION')
    require(all(type(u.get(k)) is int and u[k] == v for u in units
                for k, v in (('completed', 1), ('total', 1), ('phaseCompletionCredit', 0)))
            and all(type(u.get('compilerDefectClosureCredit', 0)) is int
                    and u.get('compilerDefectClosureCredit', 0) == 0 for u in units),
            'RESPONSIBILITY_COVERAGE_INCOMPLETE_UNIT')
    return total, source_count


def reader_command(original, job):
    """An authenticated command may only project its explicit output argument."""
    expected = {**original, 'args': list(original['args'])}
    mode = job['projection']
    if mode == 'output-argument-only':
        args = expected['args']
        require(args.count('--output') == 1, 'RESPONSIBILITY_COVERAGE_OUTPUT_PROJECTION')
        offset = args.index('--output') + 1
        require(Path(args[offset]).resolve()
                == (Path(original['cwd']) / job['expected']['path']).resolve(),
                'RESPONSIBILITY_COVERAGE_ORIGINAL_OUTPUT')
        args[offset] = str(Path(original['cwd']) / job['refreshed'])
    else:
        require(mode == 'unchanged-read-only-reader', 'RESPONSIBILITY_COVERAGE_READER_MODE')
    expected['label'] = '기존 근거 재검증: ' + original['label']
    require(expected == job['command'], 'RESPONSIBILITY_COVERAGE_READER_CHANGED')


def complete_proof(proof, ids):
    observed = proof.get('decisionIds', [proof.get('decisionId')])
    require(set(observed) == set(ids) and len(observed) == len(ids)
            and proof.get('status', '').startswith('verified-')
            and all(type(proof.get(k)) is int and proof[k] == len(ids)
                    for k in ('completed', 'total'))
            and type(proof.get('phaseCompletionCredit')) is int
            and proof['phaseCompletionCredit'] == 0
            and type(proof.get('compilerDefectClosureCredit', 0)) is int
            and proof.get('compilerDefectClosureCredit', 0) == 0
            and proof.get('claimsGoalComplete') is False,
            'RESPONSIBILITY_COVERAGE_UNQUALIFIED_PROOF')


class ResponsibilityCoverage(ExpressionCoverage):
    phase_counts = SUPPORTED
    engine_path = Path(__file__)

    def __init__(self, root, contract):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        self.path = self.local(contract)
        self.hashes.hash(self.path)
        self.contract = read(self.path)
        self.phase = self.contract.get('phase')
        require(self.contract.get('schemaVersion') == 1 and self.phase in self.phase_counts
                and self.contract.get('executionEvidenceModel') == MODEL
                and self.contract.get('claimsGoalComplete') is False,
                'RESPONSIBILITY_COVERAGE_UNKNOWN_MODEL')

    def refresh(self, index):
        manifest = self.linked(self.contract['refreshManifest'])
        execution = self.linked(self.contract['refreshExecution'])
        total = self.phase_counts[self.phase][0]
        require(manifest['bindingIndex'] == self.contract['bindingIndex']
                and manifest['sourceContext'] == self.contract['sourceContext']
                and manifest['sourceInventory'] == self.contract['sourceInventory']
                and manifest['totalResponsibilities'] == total
                and execution.get('status') == 'passed'
                and execution.get('completed') == execution.get('total') == total
                and execution.get('inputsStable') is True
                and execution.get('processesStopped') is True
                and all(type(execution.get(k)) is int and execution[k] == 0
                        for k in ('newCompilerInvocations', 'newRuntimeExecutions')),
                'RESPONSIBILITY_COVERAGE_REFRESH_NOT_CLOSED')
        for name, digest in execution['inputHashes'].items():
            path = Path(name).resolve()
            require(path.is_relative_to(self.root)
                    or path == (self.root.parent/'AgenticShaping/scripts/run-workflow.mjs').resolve(),
                    'RESPONSIBILITY_COVERAGE_REFRESH_BOUNDARY')
            require(self.hashes.hash(path) == digest.upper(), 'RESPONSIBILITY_COVERAGE_REFRESH_INPUT')
        ep = self.local(self.contract['refreshExecution']['path'])
        processes = closed_processes(execution, ep, self.hashes)
        require(len(processes) == 1, 'RESPONSIBILITY_COVERAGE_REFRESH_PROCESS')
        plan_path, state_path = [self.local(execution['workflow'][k]) for k in ('plan', 'state')]
        plan, state = read(plan_path), read(state_path)
        require(state.get('status') == 'completed'
                and state.get('planSha256', '').upper() == self.hashes.hash(plan_path)
                and execution['inputHashes'].get(str(plan_path)) == self.hashes.hash(plan_path)
                and execution['processes'][0]['command'][-2:] == [str(plan_path), str(state_path)]
                and len(plan['stages']) == len(state['stages']) == 2,
                'RESPONSIBILITY_COVERAGE_REFRESH_WORKFLOW')
        self.hashes.hash(state_path)
        for planned, actual in zip(plan['stages'], state['stages']):
            require(planned['id'] == actual['id'] and actual['status'] == 'completed'
                    and len(actual['attempts']) == 1, 'RESPONSIBILITY_COVERAGE_STAGE')
            attempt = actual['attempts'][0]
            require(attempt['status'] == 'passed'
                    and len(attempt['actions']) == len(planned['actions'])
                    and len(attempt['checks']) == len(planned['checks']) > 0,
                    'RESPONSIBILITY_COVERAGE_STAGE_COMMANDS')
            for result in attempt['actions'] + attempt['checks']:
                require(result['status'] == 'passed' and result['exitCode'] == 0,
                        'RESPONSIBILITY_COVERAGE_REFRESH_COMMAND_FAILED')
                for stream in ('stdout', 'stderr'):
                    p = self.local(result[stream+'Path'])
                    require(p.is_relative_to(state_path.parent)
                            and self.hashes.hash(p) == result[stream+'Sha256'].upper(),
                            'RESPONSIBILITY_COVERAGE_REFRESH_LOG')
        jobs = manifest['jobs']
        require(len(jobs) == manifest['totalJobs'] == execution['refreshJobs']
                == len(plan['stages'][0]['actions']), 'RESPONSIBILITY_COVERAGE_JOB_COUNT')
        units = {u['decisionId']: u for u in index['units']}
        covered = []
        for job, action in zip(jobs, plan['stages'][0]['actions']):
            require(action == job['command'], 'RESPONSIBILITY_COVERAGE_JOB_ACTION')
            origin = self.linked(job['origin']['execution'])
            origin_path = self.local(job['origin']['execution']['path'])
            require(origin.get('status') == 'passed' and origin.get('inputsStable') is True
                    and origin.get('processesStopped') is True, 'RESPONSIBILITY_COVERAGE_ORIGIN')
            closed_processes(origin, origin_path, self.hashes)
            original_plan = self.linked(job['origin']['workflow'])
            pp = self.local(job['origin']['workflow']['path'])
            require(origin['inputHashes'].get(str(pp)) == self.hashes.hash(pp),
                    'RESPONSIBILITY_COVERAGE_ORIGIN_PLAN')
            stage, kind, offset = job['origin']['stageAndCommand']
            require(kind == 'actions', 'RESPONSIBILITY_COVERAGE_ORIGINAL_ACTION_REQUIRED')
            reader_command(original_plan['stages'][stage][kind][offset], job)
            proof = self.linked(job['expected'])
            fresh = self.local(job['refreshed'])
            require(read(fresh) == proof, 'RESPONSIBILITY_COVERAGE_CHANGED_REFRESHED_PROOF')
            self.hashes.hash(fresh)
            ids = job['decisionIds']
            if ids:
                complete_proof(proof, ids)
                require(all(units[i]['proof'] == job['expected'] for i in ids),
                        'RESPONSIBILITY_COVERAGE_UNIT_PROOF')
                covered.extend(ids)
            else:
                owner = units.get(job.get('dependencyOwner'))
                require(owner is not None
                        and self.linked(owner['proof']).get(job.get('dependencyField')) == job['expected'],
                        'RESPONSIBILITY_COVERAGE_UNBOUND_EXTRA_READER')
        require(len(covered) == len(set(covered)) == total and set(covered) == set(units),
                'RESPONSIBILITY_COVERAGE_MISSING_REFRESHED_UNIT')
        return manifest

    def expected(self):
        inventory = self.contract['inventory']
        frozen = self.linked(self.contract['sourceInventory'])
        current = next(row['decisionInventory'] for row in read(
            self.root/'scripts/contracts/structural-parity-detail.json')['phaseProgress']
            if row['phase'] == self.phase)
        require(all(current[k] == inventory[k] == frozen[k] for k in CORE),
                'RESPONSIBILITY_COVERAGE_ORIGINAL_INVENTORY')
        index = self.linked(self.contract['bindingIndex'])
        total, source_count = partition(inventory, index['units'], self.contract['sourceDecisionIds'],
                                        supported=self.phase_counts)
        manifest = self.refresh(index)
        source = self.linked(manifest['sourceRegistrationEvidence'])
        require(set(source['decisionIds']) == set(self.contract['sourceDecisionIds'])
                and source['completed'] == source['total'] == len(source['rows']) == source_count
                and source['phaseCompletionCredit'] == 0
                and source['newCompilerInvocations'] == source['newRuntimeExecutions'] == 0
                and source['currentSourceContext'] == self.contract['sourceContext'],
                'RESPONSIBILITY_COVERAGE_SOURCE_REGISTRATION')
        context = self.linked(self.contract['sourceContext'])
        require(context['inventory'] == self.contract['sourceInventory'],
                'RESPONSIBILITY_COVERAGE_SOURCE_CONTEXT')
        _, sources = source_sets(self.root, self.phase, inventory)
        for name, digest in (sources['managed'] | sources['selfhost']).items():
            require(self.hashes.hash(self.local(name)) == digest, 'RESPONSIBILITY_COVERAGE_SOURCE_CHANGED')
        binaries = {}
        for side, reference in context['buildViews'].items():
            build = self.linked(reference)
            validate_build(self.root, self.phase, side, build, sources[side])
            require(self.hashes.hash(self.local(build['binary']['path'])) == build['binary']['sha256'],
                    'RESPONSIBILITY_COVERAGE_BINARY_CHANGED')
            binaries[side] = {**build['binary'], 'buildRecord': reference['path'],
                              'buildRecordSha256': reference['sha256']}
        units = {u['decisionId']: u for u in index['units']}
        common = {'schemaVersion': 1, 'status': 'passed', 'phase': self.phase,
            'mode': 'phase-exhaustive', 'executionEvidenceModel': MODEL,
            'countingUnit': 'complete original responsibility scopes, not program executions',
            'completed': total, 'total': total, 'decisionIds': inventory['requiredDecisionIds'],
            'cases': [{'id': i, 'decisionIds': [i], 'status': 'passed', 'originalScopeBinding': units[i]}
                      for i in inventory['requiredDecisionIds']],
            'inputStable': True, 'exitCode': 0, 'failureIds': [], 'orphanProcessIds': [], 'canceled': False,
            'executionInputs': {'runner': self.engine_reference(inventory), 'contract': self.reference(self.path)},
            'originalRefresh': self.contract['refreshExecution'], 'newCompilerInvocations': 0,
            'phaseCompletionCredit': 0, 'claimsGoalComplete': False}
        managed = {**common, 'compilerBinaries': {'managed': binaries['managed']},
                   'sourceHashesStart': sources['managed'], 'sourceHashesEnd': sources['managed']}
        managed_ref = (self.reference(inventory['managedFirstRecord'])
                       if self.local(inventory['managedFirstRecord']).exists() else None)
        comparison = {'schemaVersion': 1, 'status': 'compared', 'phase': self.phase,
            'managedFirstRecord': managed_ref, 'sourceHashes': sources['managed'] | sources['selfhost'],
            'decisions': inventory['decisions'], 'originalRefresh': self.contract['refreshExecution']}
        paired = {**common, 'compilerBinaries': binaries, 'managedFirstRecord': managed_ref,
                  'sourceHashesStart': comparison['sourceHashes'], 'sourceHashesEnd': comparison['sourceHashes']}
        return inventory, managed, comparison, paired

    def engine_reference(self, inventory):
        """Keep the actual immutable producer identity when verifying old records."""
        paired = self.local(inventory['pairedRecord'])
        if not paired.exists():
            return self.reference(self.engine_path)
        reference = read(paired)['executionInputs']['runner']
        require(reference['path'] == self.engine_path.resolve().relative_to(self.root).as_posix(),
                'RESPONSIBILITY_COVERAGE_ENGINE_CHANGED')
        original = authority.phase_input_file(self.root, reference['path'], reference['sha256'])
        require(self.hashes.hash(original) == reference['sha256'].upper(),
                'RESPONSIBILITY_COVERAGE_ENGINE_CHANGED')
        return reference

    def assemble(self):
        inventory, managed, _, _ = self.expected()
        require(not any(self.local(inventory[k]).exists() for k in RECORDS),
                'RESPONSIBILITY_COVERAGE_OUTPUT_EXISTS')
        write_json_atomic(self.local(inventory['managedFirstRecord']), managed)
        _, _, comparison, _ = self.expected()
        write_json_atomic(self.local(inventory['sourceComparisonRecord']), comparison)
        _, _, _, paired = self.expected()
        paired['sourceComparisonRecord'] = self.reference(inventory['sourceComparisonRecord'])
        write_json_atomic(self.local(inventory['pairedRecord']), paired)
        self.hashes.finish()
        total = self.phase_counts[self.phase][0]
        return {'status': 'assembled-original-coverage-not-canonical-acceptance',
                'completed': total, 'total': total}


def validate_canonical(root, inventory, *, coverage_type=ResponsibilityCoverage):
    root = Path(root).resolve()
    paired = read(root/inventory['pairedRecord'])
    check = coverage_type(root, paired['executionInputs']['contract']['path'])
    expected_inventory, managed, comparison, expected = check.expected()
    require(all(inventory[k] == expected_inventory[k] for k in CORE + RECORDS),
            'RESPONSIBILITY_COVERAGE_CANONICAL_SCOPE')
    expected['sourceComparisonRecord'] = check.reference(inventory['sourceComparisonRecord'])
    require(read(root/inventory['managedFirstRecord']) == managed
            and read(root/inventory['sourceComparisonRecord']) == comparison and paired == expected,
            'RESPONSIBILITY_COVERAGE_CANONICAL_RECORD')
    check.hashes.finish()
    total, count = check.phase_counts[check.phase]
    return {'status': 'verified-canonical-complete-original-responsibilities',
            'completed': total, 'total': total, 'sourceOnly': count,
            'runtimeOrObserver': total-count, 'newCompilerInvocations': 0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--assemble', action='store_true')
    args = parser.parse_args()
    coverage = ResponsibilityCoverage(ROOT, args.contract)
    print(json.dumps(coverage.assemble() if args.assemble
                     else validate_canonical(ROOT, coverage.contract['inventory'])))

