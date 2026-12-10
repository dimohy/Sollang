"""Register retained LLVM responsibility evidence against the current source pair."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from phase_expression_coverage import CORE, RECORDS
from source_phase_context import authority, source_sets, validate_build
from verification_focused_proof import closed_processes
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require


ROOT = Path(__file__).resolve().parent.parent
PHASE = 'llvm-generation'
MODEL = 'original-llvm-responsibility-scopes-v1'
LEGACY_IDS = {
    'c892-original-complete-generic-bindings-verified': 'llvm.codegen-cache-complete-generic-bindings',
    'c892-original-cooperative-coroutine-diagnostics-and-affine-payload-verified':
        'llvm-generation.cooperative-coroutine-diagnostics-and-affine-payload',
}
JOIN = 'llvm-generation.shared-concurrent-stream-join-runtime'


class LlvmCoverage:
    def __init__(self, root, contract):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        self.path = self.local(contract)
        self.hashes.hash(self.path)
        self.contract = read(self.path)
        require(self.contract['schemaVersion'] == 1 and self.contract['phase'] == PHASE
                and self.contract['executionEvidenceModel'] == MODEL, 'LLVM_COVERAGE_CONTRACT')

    def local(self, name):
        path = (self.root / name).resolve()
        require(path.is_relative_to(self.root), 'LLVM_COVERAGE_REFERENCE_BOUNDARY')
        return path

    def ref(self, name):
        path = self.local(name)
        return {'path': path.relative_to(self.root).as_posix(), 'sha256': self.hashes.hash(path)}

    def linked(self, reference, *, roots=()):
        path = (self.root / reference['path']).resolve()
        require(path.is_relative_to(self.root) or any(path.is_relative_to(base) for base in roots),
                'LLVM_COVERAGE_REFERENCE_BOUNDARY')
        require(self.hashes.hash(path) == reference['sha256'].upper(), 'LLVM_COVERAGE_REFERENCE_CHANGED')
        return path, read(path)

    def record(self, path, data):
        if data['status'] == 'completed':
            require(bool(data['stages']), 'LLVM_COVERAGE_EMPTY_WORKFLOW')
            for stage in data['stages']:
                attempt = stage['attempts'][-1]
                require(stage['status'] == 'completed' and attempt['status'] == 'passed'
                        and bool(attempt['actions'] or attempt['checks']), 'LLVM_COVERAGE_WORKFLOW')
                for command in attempt['actions'] + attempt['checks']:
                    require(command['status'] == 'passed' and command['exitCode'] == 0,
                            'LLVM_COVERAGE_WORKFLOW_COMMAND')
                    for stream in ('stdout', 'stderr'):
                        log = Path(command[stream + 'Path']).resolve()
                        require(log.is_relative_to(path.with_suffix('.json.logs'))
                                and self.hashes.hash(log) == command[stream + 'Sha256'].upper(),
                                'LLVM_COVERAGE_WORKFLOW_STREAM')
            return
        require(data['inputsStable'] is True and data['processesStopped'] is True,
                'LLVM_COVERAGE_RECORD_NOT_CLOSED')
        if closed_processes(data, path, self.hashes):
            return
        # The memcpy provider records individual build journals instead of one common process list.
        require(data['completed'] == data['total'] == len(data['cases']) and not data['errors'],
                'LLVM_COVERAGE_CHILD_BUILD_SCOPE')
        for case in data['cases']:
            child_path, child = self.linked({'path': case['record'], 'sha256': case['recordSha256']})
            require(child_path.is_relative_to(path.parent) and case['passed'] is True
                    and case['buildExit'] == 0 and child['status'] == 'passed'
                    and child['processesStopped'] is True,
                    'LLVM_COVERAGE_CHILD_BUILD_NOT_CLOSED')
            if case['side'] == 'managed':
                require(child['exit'] == 0, 'LLVM_COVERAGE_MANAGED_CHILD_BUILD')
            else:
                require(case['side'] == 'native' and child['inputsStable'] is True
                        and child['llvmSha256'] == case['llvmSha256']
                        and {'emit-checked', 'link-external'} <= {step['id'] for step in child['steps']}
                        and all(step['exitCode'] == 0 for step in child['steps']),
                        'LLVM_COVERAGE_NATIVE_CHILD_BUILD')

    def original(self, index, required):
        units = index['units']
        ids = [unit['decisionId'] for unit in units]
        require(len(ids) == len(set(ids)) == len(required) == index['completed'] == index['total'] == 81
                and set(ids) == set(required) and index['pendingDecisionIds'] == [],
                'LLVM_COVERAGE_ORIGINAL_SCOPE')
        proofs, executions = defaultdict(set), defaultdict(set)
        for unit in units:
            require(unit['completed'] == unit['total'] == 1 and unit['phaseCompletionCredit'] == 0
                    and unit['compilerDefectClosureCredit'] == 0, 'LLVM_COVERAGE_UNIT')
            for field, value in unit.items():
                if isinstance(value, dict) and 'sha256' in value:
                    bucket = proofs if field == 'proof' else executions
                    bucket[(value['path'], value['sha256'])].add(unit['decisionId'])
        rejected_join = None
        for (name, digest), decisions in executions.items():
            path, data = self.linked({'path': name, 'sha256': digest})
            if data['status'] == 'failed':
                require(rejected_join is None and decisions == {JOIN} and data['mode'] == 'managed',
                        'LLVM_COVERAGE_FAILED_PRIOR_RUN')
                rejected_join = (name, digest, data)
            else:
                require(data['status'] in ('passed', 'completed'), 'LLVM_COVERAGE_PENDING_RUN')
            self.record(path, data)
        for (name, digest), decisions in proofs.items():
            _, proof = self.linked({'path': name, 'sha256': digest})
            scope = proof.get('decisionIds', [proof.get('decisionId', LEGACY_IDS.get(proof['status']))])
            require(set(scope) == decisions and len(scope) == len(decisions)
                    and proof['completed'] == proof['total'] == len(decisions)
                    and proof.get('claimsGoalComplete', False) is False, 'LLVM_COVERAGE_ORIGINAL_PROOF')
            if decisions == {JOIN}:
                self.recovered_join(proof, rejected_join)
        return {unit['decisionId']: unit for unit in units}

    def recovered_join(self, proof, rejected):
        name, digest, prior = rejected
        require(proof['managed'] == {'path': name, 'sha256': digest}
                and proof['originalManagedHarnessFailurePreserved'] is True,
                'LLVM_COVERAGE_STREAM_JOIN_PROVENANCE')
        path, fixed = self.linked(proof['managedStrategyRemainder'])
        failed = [case['id'] for case in prior['cases'] if case['passed'] is not True]
        require(failed == ['compiled-concurrent-strategy']
                and prior['completed'] == 8 and prior['total'] == 9
                and fixed['status'] == 'passed' and fixed['completed'] == fixed['total'] == 1
                and [case['id'] for case in fixed['cases'] if case['passed'] is True] == failed,
                'LLVM_COVERAGE_STREAM_JOIN_REMAINDER')
        self.record(path, fixed)

    def current_sources(self, inventory, source_hashes, primary, units):
        _, qualified = self.linked(self.contract['qualification'])
        _, audit = self.linked(qualified['currentSourceRoleAudit'])
        _, progress = self.linked(qualified['changedRolesQualification'])
        _, clock = self.linked(self.contract['clockRequalification'])
        require(qualified['c892OriginalScope'] == audit['originalIndex'] == self.contract['bindingIndex']
                and clock['priorOriginalRoleAudit'] == progress['currentRoleAudit'] == qualified['currentSourceRoleAudit']
                and clock['priorIndividualQualification'] == self.contract['qualification']
                and qualified['completed'] == qualified['total'] == len(units), 'LLVM_COVERAGE_ROLE_LINEAGE')
        decisions = inventory['requiredDecisionIds']
        qrows = {row['decisionId']: row for row in qualified['rows']}
        rows = {row['decisionId']: row for row in audit['rows']}
        require(list(qrows) == list(rows) == decisions and len(audit['rows']) == len(qualified['rows']) == len(rows),
                'LLVM_COVERAGE_ROLE_SCOPE')
        changed = {row['decisionId']: row for row in clock['changedDecisionScopes']}
        offsets = {name: group['ids'] for name, group in progress['evidence'].items()}
        verified = set(progress['verifiedChangedRoleIds'])
        require(set(audit['changedRoleIds']) == verified == {i for group in offsets.values() for i in group}
                and len(verified) == 23 and progress['remainingChangedRoleIds'] == []
                and set(clock['unchangedDecisionScopes']) == set(decisions) - changed.keys()
                and len(changed) == 2, 'LLVM_COVERAGE_ROLE_PARTITION')
        replaced = set()
        for decision in inventory['decisions']:
            identity = decision['id']
            row = rows[identity]
            require(row['originalEvidence'] == qrows[identity]['originalEvidence'] == units[identity]['proof']
                    and row['originalExecution'] == units[identity]['execution'], 'LLVM_COVERAGE_ROLE_PRODUCER')
            original_delta = qrows[identity]['currentDeltaBindings']
            require(set(original_delta) == {name for name, ids in offsets.items() if identity in ids},
                    'LLVM_COVERAGE_ROLE_DELTA_SCOPE')
            expected = set()
            for side in ('managed', 'selfhost'):
                expected.update(decision[side + 'Sources'])
                expected.update(authority.supporting_decision_sources(
                    decision, side, set(primary[side]), self.root, PHASE))
            roles = row['currentSourceRoles']
            require(set(roles) == expected, 'LLVM_COVERAGE_ROLE_SOURCE_MEMBERSHIP')
            for name, role in roles.items():
                digest = source_hashes[name]
                if digest == role['currentSha256']:
                    continue
                delta = changed.get(identity)
                require(delta and delta['currentSource'] == {'path': name, 'sha256': digest}
                        and delta['priorSource']['sha256'] == role['currentSha256']
                        and delta['originalEvidence'] == row['originalEvidence']
                        and delta['functionBodiesChanged'] == 0
                        and self.ref(delta['priorSource']['path']) == delta['priorSource'],
                        'LLVM_COVERAGE_UNPROVED_SOURCE_CHANGE')
                replaced.add(identity)
        require(replaced == changed.keys(), 'LLVM_COVERAGE_UNUSED_SOURCE_DELTA')
        self.delta_executions(progress, clock)

    def delta_executions(self, progress, clock):
        # Four retained short-path Windows runs live outside the checkout by design.
        windows = Path.home() / 'AppData/Local/Sollang'
        roots = tuple((windows / f'v05-resume-llvm-{kind}-{side}').resolve()
                      for kind in ('cache', 'library') for side in ('managed', 'native'))
        verified = set()
        for group in progress['evidence'].values():
            for name in ('managedFirst', 'native', 'linuxTargetExecution', 'wasmTargetExecution',
                         'wasmUnsupportedFile', 'deduplicatedLinuxRuntimePrograms'):
                if name not in group:
                    continue
                path, record = self.linked(group[name], roots=roots)
                require(record['status'] == 'passed' and record['completed'] == record['total']
                        and record['total'] > 0, 'LLVM_COVERAGE_DELTA_EXECUTION')
                if path not in verified:
                    self.record(path, record)
                    verified.add(path)
            if 'sourceComparison' in group:
                _, compared = self.linked(group['sourceComparison'])
                require(compared['status'] == 'compared-before-slg-edit', 'LLVM_COVERAGE_DELTA_COMPARISON')
        linux = (Path('L:/Artifacts/Sollang/v05-linux-clock-cache-cross-host-20261208').resolve(),)
        _, recovery = self.linked(clock['latestLinuxCacheCases'], roots=linux)
        require(recovery['status'] == 'passed' and recovery['inputsStable'] is True
                and recovery['processesStopped'] is True and recovery['completed'] == recovery['total'] == 4
                and {(c['side'], c['case']) for c in recovery['cases']}
                == {(s, k) for s in ('managed', 'selfhost') for k in ('cold', 'warm')},
                'LLVM_COVERAGE_CLOCK_CASES')
        for case in recovery['cases']:
            require(case['reusedUnits'] == (case['totalUnits'] if case['case'] == 'warm' else 0),
                    'LLVM_COVERAGE_CLOCK_CACHE_RESULT')
            for label in ('buildRecord', 'runRecord'):
                path = Path(case[label]).resolve()
                require(path.is_relative_to(linux[0]), 'LLVM_COVERAGE_CLOCK_RECORD_BOUNDARY')
                self.hashes.hash(path)
                journal = read(path)
                require(journal['status'] == 'passed' and journal['exit'] == 0
                        and journal['processesStopped'] is True, 'LLVM_COVERAGE_CLOCK_RECORD')

    def expected(self):
        inventory = self.contract['inventory']
        registry = read(self.root / 'scripts/contracts/structural-parity-detail.json')
        current = next(r['decisionInventory'] for r in registry['phaseProgress'] if r['phase'] == PHASE)
        require(all(current[k] == inventory[k] for k in CORE), 'LLVM_COVERAGE_INVENTORY_CHANGED')
        _, index = self.linked(self.contract['bindingIndex'])
        units = self.original(index, inventory['requiredDecisionIds'])
        primary, sources = source_sets(self.root, PHASE, inventory)
        combined = sources['managed'] | sources['selfhost']
        for name, digest in combined.items():
            require(self.hashes.hash(self.local(name)) == digest, 'LLVM_COVERAGE_SOURCE_CHANGED')
        self.current_sources(inventory, combined, primary, units)
        binaries = {}
        require(set(self.contract['buildViews']) == set(sources), 'LLVM_COVERAGE_BUILD_SIDES')
        for side, ref in self.contract['buildViews'].items():
            _, build = self.linked(ref)
            validate_build(self.root, PHASE, side, build, sources[side])
            self.linked(build['actualBuildRecord'])
            binaries[side] = {**build['binary'], 'buildRecord': ref['path'], 'buildRecordSha256': ref['sha256']}
        ids = inventory['requiredDecisionIds']
        common = {'schemaVersion': 1, 'status': 'passed', 'phase': PHASE, 'mode': 'phase-exhaustive',
                  'executionEvidenceModel': MODEL, 'completed': len(ids), 'total': len(ids), 'decisionIds': ids,
                  'cases': [{'id': i, 'decisionIds': [i], 'status': 'passed', 'originalScopeBinding': units[i]} for i in ids],
                  'inputStable': True, 'exitCode': 0, 'failureIds': [], 'orphanProcessIds': [], 'canceled': False,
                  'executionInputs': {'runner': self.ref(__file__), 'contract': self.ref(self.path)},
                  'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}
        managed = {**common, 'compilerBinaries': {'managed': binaries['managed']},
                   'sourceHashesStart': sources['managed'], 'sourceHashesEnd': sources['managed']}
        comparison = {'schemaVersion': 1, 'status': 'compared', 'phase': PHASE,
                      'sourceHashes': combined, 'decisions': inventory['decisions']}
        paired = {**common, 'compilerBinaries': binaries,
                  'sourceHashesStart': combined, 'sourceHashesEnd': combined}
        return inventory, managed, comparison, paired

    def register(self, *, assemble):
        inventory, managed, comparison, paired = self.expected()
        managed_path, comparison_path, paired_path = [self.local(inventory[k]) for k in RECORDS]
        if assemble:
            require(not any(path.exists() for path in (managed_path, comparison_path, paired_path)),
                    'LLVM_COVERAGE_OUTPUT_EXISTS')
            self.hashes.finish()
            write_json_atomic(managed_path, managed)
            comparison['managedFirstRecord'] = self.ref(managed_path)
            write_json_atomic(comparison_path, comparison)
            paired['managedFirstRecord'] = comparison['managedFirstRecord']
            paired['sourceComparisonRecord'] = self.ref(comparison_path)
            write_json_atomic(paired_path, paired)
        else:
            comparison['managedFirstRecord'] = self.ref(managed_path)
            paired['managedFirstRecord'] = comparison['managedFirstRecord']
            paired['sourceComparisonRecord'] = self.ref(comparison_path)
            require(all(read(path) == record for path, record in
                        zip((managed_path, comparison_path, paired_path), (managed, comparison, paired))),
                    'LLVM_COVERAGE_CANONICAL_RECORD_CHANGED')
            self.hashes.finish()
        return {'status': 'assembled' if assemble else 'verified', 'completed': paired['completed'],
                'total': paired['total'], 'newCompilerInvocations': 0}


def validate_canonical(root, inventory):
    paired = read(root / inventory['pairedRecord'])
    check = LlvmCoverage(root, paired['executionInputs']['contract']['path'])
    require(all(inventory[k] == check.contract['inventory'][k] for k in CORE + RECORDS),
            'LLVM_COVERAGE_CANONICAL_SCOPE_CHANGED')
    return check.register(assemble=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--assemble', action='store_true')
    args = parser.parse_args()
    print(json.dumps(LlvmCoverage(ROOT, args.contract).register(assemble=args.assemble)))
