"""Consume original source-only responsibilities with current build provenance.

This is partial responsibility evidence. Runtime responsibilities are never
converted to source review, and this reader cannot approve a source phase.
"""
import argparse
import hashlib
import json
from pathlib import Path

from source_phase_context import source_sets, validate_build
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require

ROOT = Path(__file__).resolve().parent.parent
FIELDS = ('structure', 'branches', 'logic', 'diagnostics')
SOURCE_ONLY_TYPE_IDS = frozenset('type-commit.' + name for name in (
    'final-value-consumer-authority', 'constant-expansion-type-consumer',
    'owner-returning-container-result', 'advisory-diagnostics-after-type-commit',
    'borrow-origin-contract-consumer', 'resolved-call-and-effect-contract',
    'backend-function-symbol-rendering-boundary'))


def zero(value):
    return type(value) is int and value == 0


def validate_source_only_inventory(inventory):
    required = set(inventory['requiredDecisionIds'])
    flagged = {d['id'] for d in inventory['decisions']
               if d.get('currentSourceIntake', {}).get('sourceOnly') is True}
    require(SOURCE_ONLY_TYPE_IDS.issubset(required) and flagged.issubset(SOURCE_ONLY_TYPE_IDS),
            'SOURCE_RESPONSIBILITY_SOURCE_ONLY_INVENTORY_REVIEW_REQUIRED')


def source_row(binding, decision, combined, linked):
    identity = binding['decisionId']
    require(identity == decision['id'] and identity in SOURCE_ONLY_TYPE_IDS,
            'SOURCE_RESPONSIBILITY_RUNTIME_CANNOT_BECOME_SOURCE_ONLY')
    original = linked(binding['originalDeclaration'])
    registration = binding['kind'] == 'source-registration-with-supplemental-controls'
    if registration:
        require(identity == 'type-commit.backend-function-symbol-rendering-boundary'
                and original.get('status') == 'reviewed-scoped-provider-boundaries'
                and zero(original.get('compilerExecutions')), 'SOURCE_RESPONSIBILITY_ORIGINAL_SCOPE')
        declarations = [d for d in original['decisions'] if d['id'] == identity]
        require(len(declarations) == 1
                and declarations[0].get('currentSourceIntake', {}).get('sourceOnly') is True
                and zero(declarations[0]['currentSourceIntake'].get('compilerExecutions')),
                'SOURCE_RESPONSIBILITY_ORIGINAL_SCOPE')
        original = declarations[0]
    require(original.get('id', original.get('decision')) == identity
            and original.get('status') in ('source-compared-complete', 'compared', 'complete')
            and (registration or zero(original.get('newRuntimeExecutions')) or zero(original.get('runtimeCredit')))
            and all(isinstance(original.get(k), str) and original[k].strip() for k in FIELDS),
            'SOURCE_RESPONSIBILITY_ORIGINAL_SCOPE')
    qualification = linked(binding['currentQualification'])
    declared = qualification.get('decisionIds', [qualification.get('decisionId')])
    require(identity in declared and qualification.get('claimsGoalComplete') is False
            and zero(qualification.get('phaseCompletionCredit'))
            and (registration or (zero(qualification.get('newRuntimeExecutions'))
                                   and zero(qualification.get('newCompilerInvocations')))),
            'SOURCE_RESPONSIBILITY_QUALIFICATION_SCOPE')
    proof = linked(binding['sourceRecord'])
    if binding['kind'] == 'source-role-row':
        require(binding['sourceRecord'] == qualification['observations'],
                'SOURCE_RESPONSIBILITY_RECORD_SUBSTITUTED')
        rows = [r for r in proof['rows'] if r['decisionId'] == identity]
        require(len(rows) == 1, 'SOURCE_RESPONSIBILITY_ROW_SCOPE')
        row = rows[0]
        require(row['originalSourceComparison'] == binding['originalDeclaration'],
                'SOURCE_RESPONSIBILITY_ORIGINAL_SUBSTITUTED')
        require(all(isinstance(row['sourceRoles'].get(k), str) and row['sourceRoles'][k].strip()
                    for k in FIELDS), 'SOURCE_RESPONSIBILITY_COMPARISON_MISSING')
        sources = {s['source']: s['sha256'] for s in row['sources']}
    elif binding['kind'] == 'source-qualification':
        require(binding['sourceRecord'] == binding['currentQualification']
                and binding['originalDeclaration'] in qualification['originalSourceRecords'],
                'SOURCE_RESPONSIBILITY_RECORD_SUBSTITUTED')
        require(all(isinstance(decision.get(k), str) and decision[k].strip() for k in FIELDS),
                'SOURCE_RESPONSIBILITY_COMPARISON_MISSING')
        sources = {s['path']: s['sha256'] for s in proof['sources']}
    elif registration:
        require(binding['sourceRecord'] == qualification['sourceComparison']
                and binding['originalDeclaration'] in qualification['originalSourceRecords']
                and proof.get('status') == 'compared-before-slg-edit'
                and zero(proof.get('phaseCompletionCredit'))
                and proof.get('claimsGoalComplete') is False,
                'SOURCE_RESPONSIBILITY_RECORD_SUBSTITUTED')
        sources = proof['sourceHashes']
        require(sources == {s['path']: s['sha256'] for s in qualification['sources']},
                'SOURCE_RESPONSIBILITY_SOURCE_SCOPE_OR_HASH_CHANGED')
    else:
        raise ValueError('SOURCE_RESPONSIBILITY_UNKNOWN_MODEL')
    required = set(decision['managedSources']) | set(decision['selfhostSources'])
    require(bool(required) and required.issubset(sources)
            and all(combined.get(name) == digest for name, digest in sources.items()),
            'SOURCE_RESPONSIBILITY_SOURCE_SCOPE_OR_HASH_CHANGED')
    original_sources = set(original.get('managedSources', [])) | set(original.get('selfhostSources', []))
    original_sources.update(original.get('supportingSources', []))
    original_sources.update(original.get('sourceHashes', {}))
    require(original_sources.issubset(sources), 'SOURCE_RESPONSIBILITY_ORIGINAL_SOURCE_OMITTED')
    return {'decisionId': identity, 'status': 'verified-current-original-source-only-responsibility',
        'originalDeclaration': binding['originalDeclaration'],
        'currentQualification': binding['currentQualification'], 'sourceRecord': binding['sourceRecord'],
        'sourceHashes': sources, 'newCompilerInvocations': 0, 'newRuntimeExecutions': 0,
        'phaseCompletionCredit': 0}


def observe(contract_path, *, root=ROOT):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        path = (root/name).resolve()
        require(path.is_relative_to(root), 'SOURCE_RESPONSIBILITY_REFERENCE_BOUNDARY')
        return path
    def linked(reference):
        path = local(reference['path'])
        require(hashes.hash(path) == reference['sha256'].upper(), 'SOURCE_RESPONSIBILITY_REFERENCE_CHANGED')
        return read(path)
    contract_path = local(contract_path)
    hashes.hash(contract_path)
    contract = read(contract_path)
    require(contract.get('schemaVersion') == 1 and contract.get('phase') == 'type-commit'
            and contract.get('claimsGoalComplete') is False, 'SOURCE_RESPONSIBILITY_CONTRACT')
    frozen = linked(contract['sourceInventory'])
    inventory = next(r['decisionInventory'] for r in frozen['phaseProgress'] if r['phase'] == 'type-commit')
    validate_source_only_inventory(inventory)
    current_path = root/'scripts/contracts/structural-parity-detail.json'
    hashes.hash(current_path)
    current = next(r['decisionInventory'] for r in read(current_path)['phaseProgress'] if r['phase'] == 'type-commit')
    # Bind the immutable decision core, not unrelated mutable phase statuses.
    keys = ('sourceScopes', 'requiredDecisionIds', 'decisions')
    require(all(current[k] == inventory[k] for k in keys), 'SOURCE_RESPONSIBILITY_CURRENT_INVENTORY_CHANGED')
    _, sources = source_sets(root, 'type-commit', inventory)
    for side in ('managed', 'selfhost'):
        build = linked(contract['buildViews'][side])
        validate_build(root, 'type-commit', side, build, sources[side])
        for name, digest in sources[side].items():
            require(hashes.hash(local(name)) == digest, 'SOURCE_RESPONSIBILITY_CURRENT_SOURCE_CHANGED')
    bindings = contract['rows']
    ids = [r['decisionId'] for r in bindings]
    require(len(ids) == len(set(ids)) and set(ids) == SOURCE_ONLY_TYPE_IDS,
            'SOURCE_RESPONSIBILITY_COMPLETE_SOURCE_ONLY_SET_REQUIRED')
    decisions = {d['id']: d for d in inventory['decisions']}
    rows = [source_row(r, decisions[r['decisionId']], sources['managed'] | sources['selfhost'], linked)
            for r in bindings]
    hashes.finish()
    core = {k: inventory[k] for k in keys}
    return {'schemaVersion': 1, 'status': 'verified-original-source-only-responsibilities-not-phase-admission',
        'phase': 'type-commit', 'completed': len(rows), 'total': len(SOURCE_ONLY_TYPE_IDS),
        'totalPhaseResponsibilities': len(inventory['requiredDecisionIds']),
        'remainingRuntimeOrCompiledObserverResponsibilities': len(inventory['requiredDecisionIds']) - len(rows),
        'currentDecisionCoreSha256': hashlib.sha256(json.dumps(core, sort_keys=True,
            separators=(',', ':'), ensure_ascii=False).encode()).hexdigest().upper(),
        'sourceCounts': {side: len(value) for side, value in sources.items()}, 'rows': rows,
        'contract': {'path': contract_path.relative_to(root).as_posix(), 'sha256': hashes.hash(contract_path)},
        'buildViews': contract['buildViews'], 'newCompilerInvocations': 0,
        'newRuntimeExecutions': 0, 'phaseCompletionCredit': 0, 'claimsGoalComplete': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'SOURCE_RESPONSIBILITY_OUTPUT_EXISTS')
    result = observe(args.contract)
    write_json_atomic(args.output, result)
    print(json.dumps({k: v for k, v in result.items() if k != 'rows'}))
