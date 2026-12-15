"""Canonical consumers for explicitly bound immutable phase observations.

This adapter preserves original process records and supports only the positive
compile/run evidence admitted by SealedOrigin. Parsing keeps its own producer.
"""
from datetime import datetime, timezone
from pathlib import Path

from phase_observation_coverage import CoverageReview, MODEL
from verification_observations import SealedOrigin, read, require


def same_scope(inventory, contracted):
    for key in ('sourceScopes', 'requiredDecisionIds', 'decisions',
                'managedFirstRecord', 'pairedRecord', 'sourceComparisonRecord'):
        require(inventory.get(key) == contracted.get(key), 'CANONICAL_INVENTORY_CHANGED')


def paired_coverage(root, contract_path, origin_path, managed_path, native_path):
    check = CoverageReview(root, origin_path)
    contract = check.linked(check.reference(contract_path))
    managed = check.verify_coverage(contract_path, 'managed', managed_path)
    native = check.verify_coverage(contract_path, 'selfhost', native_path)
    comparison_ref = check.reference(contract['sourceComparisonRecord'])
    comparison = check.linked(comparison_ref)
    require(comparison['status'] == 'compared' and comparison['phase'] == contract['phase']
            and comparison['managedFirstRecord'] == check.reference(managed_path),
            'PAIRED_COMPARISON_CHANGED')
    inventory = check.linked(contract['reviewedInventory'])
    require(comparison['decisions'] == inventory['decisions']
            and comparison['sourceHashes'] == (managed['sourceHashesStart'] | native['sourceHashesStart']),
            'PAIRED_SOURCE_REVIEW_CHANGED')
    rows = []
    for mcase, ncase in zip(managed['cases'], native['cases']):
        require(mcase['id'] == ncase['id'] and mcase['fixture'] == ncase['fixture']
                and mcase['decisionIds'] == ncase['decisionIds'], 'PAIRED_CASE_SCOPE_CHANGED')
        row = dict(mcase)
        row.update(compilerBinaries=contract['compilerBinaries'],
                   outcomes=mcase['outcomes'] | ncase['outcomes'],
                   observationBinding={'managed': mcase['observationBinding'],
                                       'selfhost': ncase['observationBinding']})
        rows.append(row)
    result = {key: managed[key] for key in ('schemaVersion', 'status', 'phase', 'mode',
              'executionEvidenceModel', 'completed', 'total', 'exitCode', 'failureIds',
              'orphanProcessIds', 'canceled', 'inputStable', 'decisionIds', 'observationOrigin')}
    sources = managed['sourceHashesStart'] | native['sourceHashesStart']
    result.update(sourceHashesStart=sources, sourceHashesEnd=sources,
                  compilerBinaries=contract['compilerBinaries'], cases=rows,
                  executionInputs={'runner': check.reference(Path(__file__)),
                                   'contract': check.reference(contract_path)},
                  sideRecords={'managed': check.reference(managed_path), 'selfhost': check.reference(native_path)},
                  sourceComparisonRecord=comparison_ref,
                  wholeFixtureBatches={'managed': managed['wholeFixtureBatch'], 'selfhost': native['wholeFixtureBatch']},
                  phaseCompletionCredit=0, runtimeObservations=2 * len(rows),
                  observedAtUtc=datetime.now(timezone.utc).isoformat())
    check.hashes.finish()
    return result


def verify_paired(root, paired_path):
    proof = read(paired_path)
    require(proof.get('executionEvidenceModel') == MODEL, 'UNKNOWN_OBSERVATION_MODEL')
    check = CoverageReview(root, proof['observationOrigin']['path'])
    check.link_hash(proof['observationOrigin'])
    for ref in proof['executionInputs'].values():
        check.link_hash(ref)
    paths = {side: check.local(ref['path']) for side, ref in proof['sideRecords'].items()}
    require(set(paths) == {'managed', 'selfhost'}, 'PAIRED_SIDE_SCOPE')
    for ref in proof['sideRecords'].values():
        check.link_hash(ref)
    actual = paired_coverage(root, proof['executionInputs']['contract']['path'],
                             check.snapshot_path, paths['managed'], paths['selfhost'])
    require(all(proof.get(k) == v for k, v in actual.items() if k != 'observedAtUtc'),
            'PAIRED_COVERAGE_CHANGED_OR_INCOMPLETE')
    check.hashes.finish()
    return proof


def verify_sealed(root, origin_ref, inventory, record_paths):
    check = SealedOrigin(root, origin_ref['path'])
    check.link_hash(origin_ref)
    same_scope(inventory, check.linked(check.contract['reviewedInventory']))
    check.review_consumer(check.contract)
    for side, path in record_paths.items():
        require(check.local(path) == check.local(check.snapshot['records'][side]['path']),
                'SEALED_RECORD_SUBSTITUTED')
        check.link_hash(check.snapshot['records'][side])
    sides = {'managed', 'selfhost'} if 'paired' in record_paths else set(record_paths)
    for side in sorted(sides):
        for case in check.contract['cases']:
            check.admit_case(check.contract, case, side)
    check.hashes.finish()
    return len(check.contract['cases'])


def validate_canonical(root, inventory):
    managed_path = root / inventory['managedFirstRecord']
    paired_path = root / inventory['pairedRecord']
    managed = read(managed_path)
    if managed.get('executionEvidenceModel') == 'parsing-revalidated-managed-observations-v1':
        from phase_parsing_reuse import validate_canonical as validate_parsing_reuse
        return validate_parsing_reuse(root, inventory, managed, read(paired_path))
    if managed.get('executionEvidenceModel') == 'replayed-original-phase-observations-v1':
        from phase_replay_coverage import validate_canonical as validate_replay
        return validate_replay(root, inventory)
    if managed.get('executionEvidenceModel') == MODEL:
        paired = verify_paired(root, paired_path)
        check = CoverageReview(root, paired['observationOrigin']['path'])
        contract = check.linked(paired['executionInputs']['contract'])
        same_scope(inventory, check.linked(contract['reviewedInventory']))
        require(paired['sideRecords']['managed'] == check.reference(managed_path),
                'CANONICAL_MANAGED_SUBSTITUTED')
        check.hashes.finish()
        return True
    if 'sealedObservationOrigin' in inventory:
        verify_sealed(root, inventory['sealedObservationOrigin'], inventory,
                      {'managed': managed_path, 'paired': paired_path})
        return True
    require('executionEvidenceModel' not in managed, 'UNKNOWN_OBSERVATION_MODEL')
    return False


def verify_context_record(root, context, record_path):
    """Return None for legacy records; never silently accept an unknown model."""
    proof = read(record_path)
    if 'executionEvidenceModel' not in proof:
        return None
    require(proof['executionEvidenceModel'] == MODEL, 'UNKNOWN_OBSERVATION_MODEL')
    side = context['CompilerSide']
    check = CoverageReview(root, proof['observationOrigin']['path'])
    check.link_hash(proof['observationOrigin'])
    require(check.link_hash(context['ContractReference']) == check.link_hash(proof['executionInputs']['contract']),
            'CONTEXT_CONTRACT_CHANGED')
    check.verify_coverage(context['ContractReference']['path'], side, record_path)
    require(proof['sourceHashesStart'] == context['SideSourceHashes']
            and proof['compilerBinaries'][side]['sha256'].upper() == context['CompilerBinary']['sha256'].upper(),
            'CONTEXT_SOURCE_OR_COMPILER_CHANGED')
    check.hashes.finish()
    return {'status': 'verified-read-only', 'side': side, 'completed': proof['completed'],
            'total': proof['total'], 'wholeFixtures': 405, 'record': str(record_path),
            'recordSha256': check.hashes.hash(record_path)}
