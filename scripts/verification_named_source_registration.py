"""Reuse original zero-execution source registrations without runtime credit.

Candidate discovery only selects records. Every selected original declaration
must independently retain its zero-execution scope and four comparison fields.
Current complete-file reviews, changed hunks and actual build inputs are checked.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from source_phase_context import source_sets, validate_build
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require
from verification_phase_intake import PhaseIntake

ROOT = Path(__file__).resolve().parent.parent
FIELDS = ('structure', 'branches', 'logic', 'diagnostics')
CORE = ('sourceScopes', 'requiredDecisionIds', 'decisions')
EXECUTION_COUNTS = ('compilerExecutionsThisIntake',
                    'additionalExecutionsForSourceRegistration', 'compilerExecutions')


def original_registration(decision, original, combined):
    key = decision['id'].split('.', 1)[1]
    if key == 'canonical-final-value-input-provider':
        key = 'canonical-final-value-provider'
    require(('decisions' in original) != ('decision' in original),
            'NAMED_SOURCE_ORIGINAL_DECLARATION_SCHEMA')
    rows = original['decisions'] if 'decisions' in original else [original['decision']]
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows),
            'NAMED_SOURCE_ORIGINAL_DECLARATION_SCHEMA')
    matches = [row for row in rows if row['id'] in (decision['id'], key)]
    require(len(matches) == 1 and all(isinstance(decision.get(k), str)
            and decision[k].strip() and decision[k] == matches[0].get(k) for k in FIELDS),
            'NAMED_SOURCE_ORIGINAL_COMPARISON_CHANGED')
    counts = [original[k] for k in EXECUTION_COUNTS if k in original]
    require(bool(counts) and all(type(n) is int and n == 0 for n in counts),
            'NAMED_SOURCE_ORIGINAL_EXECUTION_SCOPE_NOT_ZERO')
    names = set(decision['managedSources']) | set(decision['selfhostSources'])
    names.update(decision.get('supportingSources', []))
    require(bool(names) and names.issubset(original['sourceHashes'])
            and names.issubset(combined), 'NAMED_SOURCE_ORIGINAL_SOURCE_OMITTED')
    return matches[0]['id'], {name: combined[name] for name in sorted(names)}


def review_detail_hashes(name, details):
    """Read the three existing, explicitly identified complete-review schemas."""
    if 'before' in details or 'after' in details:
        before, after = details.get('before'), details.get('after')
    elif 'baselineSourceSha256' in details or 'currentSourceSha256' in details:
        before, after = details.get('baselineSourceSha256'), details.get('currentSourceSha256')
        require(details.get('source') == name and details.get('sourceHashes') == {name: after},
                'NAMED_SOURCE_REVIEW_SOURCE_CHANGED')
    else:
        before, after = details.get('baseline'), details.get('current')
    require(isinstance(before, str) and isinstance(after, str),
            'NAMED_SOURCE_UNKNOWN_REVIEW_SCHEMA')
    return before, after


def review_lineage(name, current, baseline, review, linked, hashes, local):
    old = baseline['sourceHashes'][name]
    if current == old:
        return None
    lineage = review['completeReviewLineages'][name]
    details = lineage['details']
    before, after = review_detail_hashes(name, details)
    require(lineage['baseline'] == before == old
            and lineage['current'] == after == current
            and details['allChangedHunksReviewed'] is True,
            'NAMED_SOURCE_CURRENT_DELTA_REVIEW_INCOMPLETE')
    linked(lineage['deltaReview'])
    if 'reviewedDiff' in details:
        require(hashes.hash(local(details['baseline']['path'])) == details['baseline']['sha256'] == old
                and hashes.hash(local(details['reviewedDiff']['path'])) == details['reviewedDiff']['sha256'],
                'NAMED_SOURCE_REVIEWED_DIFF_CHANGED')
    else:
        actual = subprocess.run(['git', 'diff', '--no-ext-diff', '--unified=5',
            details['baselineGitCommit'], '--', name], cwd=local('.'),
            check=True, capture_output=True).stdout
        digests = [details[k] for k in ('diffSha256', 'reviewedDiffSha256') if k in details]
        require(bool(digests) and all(hashlib.sha256(actual).hexdigest().upper() == d for d in digests),
                'NAMED_SOURCE_REVIEWED_DIFF_CHANGED')
    return lineage


def qualified_provider_rows(references, inventory, linked):
    """Read explicitly source-only scopes; linked runtime history is not credit."""
    decisions = {d['id']: d for d in inventory['decisions']}
    rows = {}
    for reference in references:
        provider = linked(reference)
        require(provider.get('schemaVersion') == 1 and provider.get('phase') == inventory['phase']
                and provider.get('status') == 'current-original-source-scopes-qualified-pending-phase-admission'
                and provider.get('sourceOnly') is True and provider.get('claimsGoalComplete') is False
                and all(type(provider.get(k)) is int and provider[k] == 0 for k in (
                    'originalRuntimeExecutionsRequired', 'newCompilerInvocations',
                    'newRuntimeExecutions', 'phaseCompletionCredit')),
                'NAMED_SOURCE_PROVIDER_NOT_SOURCE_ONLY')
        ids = provider['decisionIds']
        comparison = linked(provider['currentSourceComparison'])
        require(all(type(v.get(k)) is int for v in (provider, comparison) for k in ('completed', 'total'))
                and len(ids) == len(set(ids)) == provider['completed'] == provider['total']
                == comparison['completed'] == comparison['total'] == len(comparison['rows']),
                'NAMED_SOURCE_PROVIDER_SCOPE')
        require(comparison.get('claimsGoalComplete') is False
                and all(type(comparison.get(k)) is int and comparison[k] == 0 for k in (
                    'newCompilerInvocations', 'newRuntimeExecutions', 'phaseCompletionCredit')),
                'NAMED_SOURCE_PROVIDER_COMPARISON_CREDIT')
        for row in comparison['rows']:
            identity = row['id']
            require(identity in ids and identity in decisions and identity not in rows,
                    'NAMED_SOURCE_PROVIDER_DUPLICATE_OR_UNKNOWN')
            require(all(row['decision'].get(k) == decisions[identity].get(k)
                        for k in ('id', 'managedSources', 'selfhostSources', *FIELDS)),
                    'NAMED_SOURCE_PROVIDER_COMPARISON_CHANGED')
            counters = [v for k, v in row.items() if k in (
                'originalExecutionRequirement', 'originalCompilerExecutions',
                'originalAdditionalCompilerExecutions')]
            require(bool(counters) and all(type(v) is int and v == 0 for v in counters)
                    and type(row.get('newRuntimeCredit', 0)) is int
                    and row.get('newRuntimeCredit', 0) == 0,
                    'NAMED_SOURCE_PROVIDER_EXECUTION_SCOPE')
            rows[identity] = row
        require(set(ids).issubset(rows), 'NAMED_SOURCE_PROVIDER_MISSING_ROW')
    return rows


def observe(contract_path, *, root=ROOT):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        path = (root/name).resolve()
        require(path.is_relative_to(root), 'NAMED_SOURCE_REFERENCE_BOUNDARY')
        return path
    def linked(reference):
        path = local(reference['path'])
        require(hashes.hash(path) == reference['sha256'].upper(), 'NAMED_SOURCE_REFERENCE_CHANGED')
        return read(path)
    contract_path = local(contract_path)
    hashes.hash(contract_path)
    contract = read(contract_path)
    require(contract.get('schemaVersion') == 1 and contract.get('claimsGoalComplete') is False,
            'NAMED_SOURCE_CONTRACT')
    phase = contract['phase']
    context = linked(contract['sourceContext'])
    inventory = linked(context['inventory'])
    current_path = root/'scripts/contracts/structural-parity-detail.json'
    hashes.hash(current_path)
    live = next(row['decisionInventory'] for row in read(current_path)
                ['phaseProgress'] if row['phase'] == phase)
    require(context['phase'] == phase and all(live[k] == inventory[k] for k in CORE),
            'NAMED_SOURCE_CURRENT_INVENTORY_CHANGED')
    intake = linked(contract['candidateIntake'])
    candidates = next(row for row in intake['phases'] if row['phase'] == phase)
    ids = contract['requiredSourceDecisionIds']
    deferred = contract.get('deferredCandidateDecisionIds', [])
    require(isinstance(deferred, list) and len(deferred) == len(set(deferred))
            and set(ids).isdisjoint(deferred), 'NAMED_SOURCE_DEFERRED_CANDIDATES')
    providers = None
    if contract.get('registrationSource') == 'qualified-original-source-providers-v1':
        providers = qualified_provider_rows(contract['qualificationProviders'], inventory, linked)
        require(not deferred and set(ids) == set(providers), 'NAMED_SOURCE_PROVIDER_SET_CHANGED')
    else:
        require('registrationSource' not in contract
                and set(ids) | set(deferred) == {d['id'] for d in candidates['decisions'] if not d['contractCandidates']},
                'NAMED_SOURCE_REGISTRATION_SET_CHANGED')
    require(bool(ids) and len(ids) == len(set(ids))
            and candidates['requiredDecisionIds'] == inventory['requiredDecisionIds'],
            'NAMED_SOURCE_REGISTRATION_SET_CHANGED')
    _, sources = source_sets(root, phase, inventory)
    combined = sources['managed'] | sources['selfhost']
    for side in ('managed', 'selfhost'):
        build = linked(context['buildViews'][side])
        validate_build(root, phase, side, build, sources[side])
        hashes.hash(local(build['actualBuildRecord']['path']))
        require(hashes.hash(local(build['binary']['path'])) == build['binary']['sha256'],
                'NAMED_SOURCE_CURRENT_BINARY_CHANGED')
        for name, digest in sources[side].items():
            require(hashes.hash(local(name)) == digest, 'NAMED_SOURCE_CURRENT_SOURCE_CHANGED')
    baseline = linked(contract['baselineCompleteReview'])
    review = linked(contract['currentDeltaReviewAuthority'])
    registered_sources = {name for decision in inventory['decisions'] if decision['id'] in ids
                          for name in decision['managedSources'] + decision['selfhostSources']
                                      + decision.get('supportingSources', [])}
    changed = {}
    for name in sorted(registered_sources):
        lineage = review_lineage(name, combined[name], baseline, review, linked, hashes, local)
        if lineage is not None:
            changed[name] = lineage
    linked(contract['originalIntakeContract'])
    archive = PhaseIntake(root, local(contract['originalIntakeContract']['path']))
    rows = []
    try:
        frozen = next(row['decisionInventory'] for row in archive.inventory['phaseProgress']
                      if row['phase'] == phase)
        require(all(frozen[k] == inventory[k] for k in CORE)
                and intake['sourceInventory'] == archive.contract['sourceInventory']
                and intake['historicalRoutes'] == archive.contract['historicalRoutes'],
                'NAMED_SOURCE_ORIGINAL_INVENTORY_CHANGED')
        for decision in inventory['decisions']:
            if decision['id'] not in ids:
                continue
            original, reference = archive.store.get(decision['sourceComparisonRecord'])
            supplemental = None
            if providers is not None:
                require(providers[decision['id']]['originalSourceOnlyContract'] == reference,
                        'NAMED_SOURCE_PROVIDER_ORIGINAL_CHANGED')
                names = set(decision['managedSources'] + decision['selfhostSources']
                            + decision.get('supportingSources', []))
                missing = names - set(original['sourceHashes'])
                if missing:
                    declared = decision.get('currentCanonicalValueProviderIntake', {})
                    require(declared.get('sourceOnly') is True
                            and type(declared.get('newRuntimeExecutionCredit')) is int
                            and declared['newRuntimeExecutionCredit'] == 0
                            and declared.get('claimsWholePhaseComplete') is False,
                            'NAMED_SOURCE_UNDECLARED_SUPPLEMENT')
                    extra, supplemental = archive.store.get(declared['evidence'])
                    require(missing.issubset(extra['sourceHashes']), 'NAMED_SOURCE_SUPPLEMENT_OMITTED')
                    original = {**original, 'sourceHashes': {**original['sourceHashes'],
                        **{name: extra['sourceHashes'][name] for name in missing}}}
            original_id, current = original_registration(decision, original, combined)
            rows.append({'decisionId': decision['id'],
                'status': 'verified-current-original-named-source-registration',
                'originalDeclaration': reference, 'originalDeclarationRow': original_id,
                'sourceHashes': current, 'originalRegistrationCompilerExecutions': 0,
                'scope': 'Original named source registration only; no runtime or whole-phase credit.'})
            if supplemental is not None:
                rows[-1]['explicitOriginalSupplement'] = supplemental
        require(len(rows) == len(ids), 'NAMED_SOURCE_REGISTRATION_MISSING')
        archive.store.finish()
        hashes.finish()
    finally:
        archive.store.close()
    return {'schemaVersion': 1, 'phase': phase,
        'status': 'verified-original-named-source-registrations-not-phase-admission',
        'decisionIds': [r['decisionId'] for r in rows], 'completed': len(rows), 'total': len(ids),
        'totalPhaseResponsibilities': len(inventory['requiredDecisionIds']),
        'remainingRuntimeOrObserverResponsibilities': len(inventory['requiredDecisionIds']) - len(rows),
        'sourceFiles': len(registered_sources),
        'unchangedCompleteReviewSources': len(registered_sources) - len(changed),
        'currentDeltaReviews': changed, 'currentSourceContext': contract['sourceContext'],
        'baselineCompleteReview': contract['baselineCompleteReview'],
        'currentDeltaReviewAuthority': contract['currentDeltaReviewAuthority'], 'rows': rows,
        'newCompilerInvocations': 0, 'newRuntimeExecutions': 0,
        'phaseCompletionCredit': 0, 'claimsGoalComplete': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'NAMED_SOURCE_OUTPUT_EXISTS')
    result = observe(args.contract)
    write_json_atomic(args.output, result)
    print(json.dumps({k: result[k] for k in ('status', 'completed', 'total', 'sourceFiles',
        'unchangedCompleteReviewSources', 'remainingRuntimeOrObserverResponsibilities')}))
