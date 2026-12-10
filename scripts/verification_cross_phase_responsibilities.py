"""Reuse complete original expression scopes for reviewed downstream consumers.

Contract equality alone is insufficient. Both original evidence graphs must
cover the target, the full source responsibility must already be admitted, and
all current target sources retain complete review and direct build provenance.
"""
import argparse
import json
from pathlib import Path

from phase_expression_coverage import validate_canonical
from source_phase_context import source_sets, validate_build
from verification_json_records import write_json_atomic
from verification_named_source_registration import review_lineage
from verification_observations import InputSnapshot, read, require

ROOT = Path(__file__).resolve().parent.parent
CORE = ('sourceScopes', 'requiredDecisionIds', 'decisions')
FIELDS = ('structure', 'branches', 'logic', 'diagnostics')
PAIRS = {
    'junction-call-and-query-stage-order': 'junction-intrinsic-input-and-result',
    'dyn-indirect-dispatch-identity': 'dyn-conversion-and-dispatch-facts',
    'collection-exchange-bitset-values': 'collection-exchange-bitset-values',
    'deque-heap-capacity-readonly-canonical-values': 'deque-heap-capacity-readonly-canonical-values',
    'checked-box-allocation-provider-consumer': 'checked-box-allocation-provider-consumer',
    'dictionary-set-allocation-source-owner-provider': 'dictionary-set-allocation-source-owner-provider',
}
OWNERSHIP_PAIRS = {
    'shared-source-capture-value-classifier': 'shared-task-owner-value-index',
    'collection-exchange-bitset-values': 'collection-exchange-bitset-values',
    'deque-heap-capacity-readonly-canonical-values': 'deque-heap-capacity-readonly-canonical-values',
    'checked-box-allocation-provider-consumer': 'checked-box-allocation-provider-consumer',
    'dictionary-set-allocation-source-owner-provider': 'dictionary-set-allocation-source-owner-provider',
}
PHASE_PAIRS = {'control-flow': PAIRS, 'ownership': OWNERSHIP_PAIRS}
APPROVED_ROLE_SETS = {
    'ownership-type-four': ('type-commit', {
        'character-integer-static-array-lifetime': 'character-integer-static-array-lifetime',
        'compiled-shared-policy-projection-and-type-name-consumers': 'compiled-shared-policy-projection-and-type-name-consumers',
        'move-input-return-coverage': 'deferred-composite-call-result',
        'compiled-unit-value-abi-boundary': 'compiled-unit-value-abi-boundary',
    }),
    'ownership-dyn-one': ('expression-lowering', {
        'dyn-payload-owner-drop': 'dyn-conversion-and-dispatch-facts',
    }),
}


def approved_role_graph(target, source, source_phase, pairs, target_contracts, source_contracts):
    expected = pairs.get(target['id'].removeprefix('ownership.'))
    require(target['id'].startswith('ownership.') and expected is not None
            and source['id'] == source_phase + '.' + expected,
            'CROSS_PHASE_UNREVIEWED_ROLE_PAIR')
    require(bool(target['contractCandidates']) and all(set(target[k]).issubset(source[k])
            for k in ('directJson', 'linkedJson', 'contractCandidates')),
            'CROSS_PHASE_ORIGINAL_AUXILIARY_SCOPE_MISSING')
    require(all(target_contracts[n] == source_contracts[n] for n in target['contractCandidates']),
            'CROSS_PHASE_ORIGINAL_CONTRACT_OR_PROFILE_CHANGED')


def observe_approved_roles(contract, root, hashes, linked, local):
    require(contract.get('schemaVersion') == 1 and contract.get('phase') == 'ownership'
            and contract.get('claimsGoalComplete') is False
            and contract['roleSet'] in APPROVED_ROLE_SETS, 'CROSS_PHASE_UNSUPPORTED_MODEL')
    source_phase, pairs = APPROVED_ROLE_SETS[contract['roleSet']]
    require(contract['sourcePhase'] == source_phase, 'CROSS_PHASE_UNSUPPORTED_MODEL')
    base_path = local(contract['currentTargetValidation']['path'])
    base_contract = linked(contract['currentTargetValidation'])
    require('roleSet' not in base_contract and base_contract['phase'] == 'ownership',
            'CROSS_PHASE_RECURSIVE_SOURCE_VALIDATION')
    current = observe(base_path, root=root)
    require(current == linked(contract['currentTargetEvidence']), 'CROSS_PHASE_SOURCE_CONTEXT_CHANGED')
    detail_path = root/'scripts/contracts/structural-parity-detail.json'
    hashes.hash(detail_path)
    detail = read(detail_path)
    phase = next(x for x in detail['phaseProgress'] if x['phase'] == source_phase)
    require(phase['status'] == 'complete', 'CROSS_PHASE_SOURCE_PHASE_NOT_ADMITTED')
    if source_phase == 'type-commit':
        from phase_type_coverage import validate_canonical as validate_source
        expected_count = 49
    else:
        validate_source, expected_count = validate_canonical, 24
    require(validate_source(root, phase['decisionInventory'])['completed'] == expected_count,
            'CROSS_PHASE_SOURCE_PHASE_NOT_ADMITTED')
    paired = read(local(phase['decisionInventory']['pairedRecord']))
    source_contract = linked(paired['executionInputs']['contract'])
    require(source_contract['bindingIndex'] == contract['sourceBindings'],
            'CROSS_PHASE_SOURCE_PROOF_SUBSTITUTED')
    index = linked(contract['sourceBindings'])
    target_data, source_data = linked(contract['targetIntake']), linked(contract['sourceIntake'])
    require(target_data['sourceInventory'] == source_data['sourceInventory']
            and target_data['historicalRoutes'] == source_data['historicalRoutes'],
            'CROSS_PHASE_ORIGINAL_INVENTORY_CHANGED')
    get = lambda data, p: {x['id']: x for phase in data['phases'] if phase['phase'] == p
                          for x in phase['decisions']}
    targets, sources = get(target_data, 'ownership'), get(source_data, source_phase)
    ids = contract['decisionIds']
    require(len(ids) == len(set(ids)) == len(pairs)
            and set(ids) == {'ownership.' + key for key in pairs},
            'CROSS_PHASE_COMPLETE_REVIEWED_ROLE_SET_REQUIRED')
    units = {x['decisionId']: x for x in index['units']}
    context = linked(current['currentSourceContext'])
    inventory = linked(context['inventory'])
    rows = []
    for identity in ids:
        source_id = source_phase + '.' + pairs[identity.split('.', 1)[1]]
        approved_role_graph(targets[identity], sources[source_id], source_phase, pairs,
                            target_data['contractCandidates'], source_data['contractCandidates'])
        unit = units[source_id]
        require(all(type(unit.get(k)) is int and unit[k] == 1 for k in ('completed', 'total'))
                and unit['phaseCompletionCredit'] == 0, 'CROSS_PHASE_WHOLE_SOURCE_PROOF_REQUIRED')
        proof = linked(unit['proof'])
        require(source_id in proof.get('decisionIds', [proof.get('decisionId')])
                and proof['phaseCompletionCredit'] == 0 and proof['claimsGoalComplete'] is False,
                'CROSS_PHASE_WHOLE_SOURCE_PROOF_REQUIRED')
        decision = next(x for x in inventory['decisions'] if x['id'] == identity)
        rows.append({'decisionId': identity, 'sourceDecisionId': source_id,
            'completed': 1, 'total': 1, 'sourceProof': unit['proof'],
            'originalContractReferences': [target_data['contractCandidates'][n]['reference']
                                          for n in targets[identity]['contractCandidates']],
            'originalAuxiliaryGraphCovered': True,
            'sourceRole': {k: decision[k] for k in FIELDS}, 'phaseCompletionCredit': 0})
    hashes.finish()
    return {'schemaVersion': 1, 'phase': 'ownership',
        'status': 'verified-original-ownership-scopes-from-approved-source-phase',
        'decisionIds': ids, 'completed': len(rows), 'total': len(rows), 'rows': rows,
        'originalContracts': sum(len(row['originalContractReferences']) for row in rows),
        'sourceFiles': current['sourceFiles'],
        'sourcePhase': source_phase, 'sourceCanonicalContract': paired['executionInputs']['contract'],
        'currentSourceContext': current['currentSourceContext'],
        'currentTargetValidation': contract['currentTargetEvidence'],
        'newCompilerInvocations': 0, 'newRuntimeExecutions': 0,
        'phaseCompletionCredit': 0, 'compilerDefectClosureCredit': 0, 'claimsGoalComplete': False}


def original_scope_subset(target, source, contracts, census):
    phase, key = target['id'].split('.', 1)
    expected = PHASE_PAIRS.get(phase, {}).get(key)
    require(expected is not None and source['id'] == 'expression-lowering.' + expected,
            'CROSS_PHASE_UNREVIEWED_ROLE_PAIR')
    require(bool(target['contractCandidates'])
            and set(target['directJson']).issubset(source['directJson'])
            and set(target['linkedJson']).issubset(source['linkedJson'])
            and set(target['contractCandidates']).issubset(source['contractCandidates']),
            'CROSS_PHASE_ORIGINAL_AUXILIARY_SCOPE_MISSING')
    result = []
    for name in target['contractCandidates']:
        original, existing = contracts[name], census[name]
        require(source['id'] in existing['decisionIds']
                and original['reference']['sha256'].upper() == existing['reference']['sha256'].upper()
                and all(original[k] == existing[k] for k in (
                    'schema', 'orderedCaseIds', 'caseCount', 'caseFieldSets', 'profile')),
                'CROSS_PHASE_ORIGINAL_CONTRACT_OR_PROFILE_CHANGED')
        result.append({'contract': name, 'reference': original['reference'],
                       'orderedCaseIds': original['orderedCaseIds'], 'caseCount': original['caseCount']})
    return result


def observe(contract_path, *, root=ROOT):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        path = (root/name).resolve()
        require(path.is_relative_to(root), 'CROSS_PHASE_REFERENCE_BOUNDARY')
        return path
    def linked(ref):
        path = local(ref['path'])
        require(hashes.hash(path) == ref['sha256'].upper(), 'CROSS_PHASE_REFERENCE_CHANGED')
        return read(path)
    contract_path = local(contract_path)
    hashes.hash(contract_path)
    contract = read(contract_path)
    if 'roleSet' in contract:
        return observe_approved_roles(contract, root, hashes, linked, local)
    phase = contract.get('phase')
    require(contract.get('schemaVersion') == 1 and phase in PHASE_PAIRS
            and contract.get('sourcePhase') == 'expression-lowering'
            and contract.get('claimsGoalComplete') is False, 'CROSS_PHASE_UNSUPPORTED_MODEL')
    context = linked(contract['sourceContext'])
    inventory = linked(context['inventory'])
    detail_path = root/'scripts/contracts/structural-parity-detail.json'
    hashes.hash(detail_path)
    detail = read(detail_path)
    target_inventory = next(r['decisionInventory'] for r in detail['phaseProgress'] if r['phase'] == phase)
    source_phase = next(r for r in detail['phaseProgress'] if r['phase'] == 'expression-lowering')
    require(all(inventory[k] == target_inventory[k] for k in CORE)
            and source_phase['status'] == 'complete', 'CROSS_PHASE_CURRENT_INVENTORY_CHANGED')
    source_index = linked(contract['expressionBindings'])
    require(validate_canonical(root, source_phase['decisionInventory'])['completed'] == 24,
            'CROSS_PHASE_SOURCE_PHASE_NOT_ADMITTED')
    source_pair = read(local(source_phase['decisionInventory']['pairedRecord']))
    source_contract = linked(source_pair['executionInputs']['contract'])
    require(contract['expressionBindings'] == source_contract['bindingIndex']
            and contract['expressionIntake'] == source_index['scopeCandidates'],
            'CROSS_PHASE_SOURCE_PROOF_SUBSTITUTED')
    target_intake = linked(contract['controlIntake' if phase == 'control-flow' else 'ownershipIntake'])
    source_intake = linked(contract['expressionIntake'])
    target_candidates = next(r for r in target_intake['phases'] if r['phase'] == phase)
    source_candidates = next(r for r in source_intake['phases'] if r['phase'] == 'expression-lowering')
    require(target_candidates['requiredDecisionIds'] == inventory['requiredDecisionIds']
            and source_candidates['requiredDecisionIds'] == source_phase['decisionInventory']['requiredDecisionIds'],
            'CROSS_PHASE_ORIGINAL_DECISION_SET_CHANGED')
    census = linked(contract['expressionCensus'])
    require(census['sourceIntake'] == contract['expressionIntake'],
            'CROSS_PHASE_ORIGINAL_CENSUS_SUBSTITUTED')
    original_contracts = {r['contract']: r for r in census['rows']}
    _, sources = source_sets(root, phase, inventory)
    combined = sources['managed'] | sources['selfhost']
    for side in ('managed', 'selfhost'):
        build = linked(context['buildViews'][side])
        validate_build(root, phase, side, build, sources[side])
        hashes.hash(local(build['actualBuildRecord']['path']))
        require(hashes.hash(local(build['binary']['path'])) == build['binary']['sha256'],
                'CROSS_PHASE_CURRENT_BINARY_CHANGED')
        for name, digest in sources[side].items():
            require(hashes.hash(local(name)) == digest, 'CROSS_PHASE_CURRENT_SOURCE_CHANGED')
    baseline = linked(contract['baselineCompleteReview'])
    review = linked(contract['currentDeltaReviewAuthority'])
    changed = {}
    for name, digest in combined.items():
        lineage = review_lineage(name, digest, baseline, review, linked, hashes, local)
        if lineage is not None:
            changed[name] = lineage
    target_by_id = {r['id']: r for r in target_candidates['decisions']}
    source_by_id = {r['id']: r for r in source_candidates['decisions']}
    units = {r['decisionId']: r for r in source_index['units']}
    ids = contract['decisionIds']
    pairs = PHASE_PAIRS[phase]
    require(len(ids) == len(set(ids)) == len(pairs)
            and set(ids) == {phase + '.' + key for key in pairs},
            'CROSS_PHASE_COMPLETE_REVIEWED_ROLE_SET_REQUIRED')
    rows = []
    for identity in ids:
        source_id = 'expression-lowering.' + pairs[identity.split('.', 1)[1]]
        original = original_scope_subset(target_by_id[identity], source_by_id[source_id],
                                         target_intake['contractCandidates'], original_contracts)
        unit = units[source_id]
        require(unit['kind'] == 'original-runtime-and-source-observer'
                and unit['completed'] == unit['total'] == 1 and unit['phaseCompletionCredit'] == 0,
                'CROSS_PHASE_RUNTIME_CANNOT_BECOME_SOURCE_ONLY')
        proof = linked(unit['proof'])
        require(source_id in proof.get('decisionIds', [proof.get('decisionId')]) and proof['phaseCompletionCredit'] == 0
                and proof['claimsGoalComplete'] is False, 'CROSS_PHASE_WHOLE_SOURCE_PROOF_REQUIRED')
        decision = next(d for d in inventory['decisions'] if d['id'] == identity)
        require(all(isinstance(decision.get(k), str) and decision[k].strip() for k in FIELDS),
                'CROSS_PHASE_SOURCE_ROLE_COMPARISON_MISSING')
        names = set(decision['managedSources']) | set(decision['selfhostSources'])
        names.update(decision.get('supportingSources', []))
        rows.append({'decisionId': identity, 'expressionDecisionId': source_id,
            'completed': 1, 'total': 1, 'originalContracts': original,
            'originalAuxiliaryGraphCovered': True, 'sourceProof': unit['proof'],
            ('controlSourceRole' if phase == 'control-flow' else 'ownershipSourceRole'): {k: decision[k] for k in FIELDS},
            'sourceHashes': {n: combined[n] for n in sorted(names)},
            'inheritedScopeLimits': proof.get('limits', []),
            'original209OraclePassed': proof.get('original209OraclePassed'),
            'phaseCompletionCredit': 0, 'compilerDefectClosureCredit': 0})
    hashes.finish()
    return {'schemaVersion': 1, 'phase': phase,
        'status': ('verified-six-original-control-responsibilities-from-complete-current-expression-scopes'
                   if phase == 'control-flow' else 'verified-five-original-ownership-responsibilities-from-complete-current-expression-scopes'),
        'completed': len(pairs), 'total': len(pairs), 'decisionIds': ids, 'originalContracts': sum(len(r['originalContracts']) for r in rows),
        'currentSourceContext': contract['sourceContext'], 'sourceFiles': len(combined),
        'unchangedCompleteReviewSources': len(combined) - len(changed), 'currentDeltaReviews': changed,
        'rows': rows, 'newCompilerInvocations': 0, 'newRuntimeExecutions': 0,
        'phaseCompletionCredit': 0, 'compilerDefectClosureCredit': 0, 'claimsGoalComplete': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'CROSS_PHASE_OUTPUT_EXISTS')
    result = observe(args.contract)
    write_json_atomic(args.output, result)
    print(json.dumps({k: result[k] for k in ('status', 'completed', 'total', 'originalContracts', 'sourceFiles')}))
