"""Verify a completed compiler ledger without losing the sweep's original input."""
from copy import deepcopy
import json

from verification_observations import read, require


LEDGER = 'scripts/contracts/compiler-defects.json'
RELEASE_RUNS = ('Stage2', 'Stage3', 'Stage2Linux', 'Stage3Linux', 'Incremental', 'BrowserStage2')


def closure_path(plan):
    return f"scripts/contracts/evidence/compiler-closure-{plan['sha256'].lower()}.json"


def project_closed_ledger(original, path):
    """Keep all earlier evidence, including partial evidence already on candidates."""
    result = deepcopy(original)
    ids = set()
    for row in result['defects']:
        key = row['id']
        require(key and key not in ids and row['state'] in ('candidate-fixed', 'closed'),
                'CLOSURE_LEDGER_STATE')
        ids.add(key)
        if row['state'] == 'closed':
            continue
        row['state'] = 'closed'
        row.pop('remaining', None)
        prior = row.get('closedEvidence')
        require(prior is None or isinstance(prior, list), 'CLOSURE_PRIOR_EVIDENCE')
        row['closedEvidence'] = [*(prior or []), f'Current-source closure evidence: {path}#/closures/{key}']
    return result


def closure_rows(original, review):
    rows = {row['id']: row for row in original['defects'] if row['state'] == 'candidate-fixed'}
    result = {}
    require(review['status'] == 'passed' and review['knownOpen'] == review['queuedUnits'] == 0
            and len(rows) == review['reviewedCandidates'] > 0, 'CLOSURE_CANDIDATES')
    for step in review['steps']:
        require(step['status'] == 'complete' and step['count'] == len(step['candidateIds']),
                'CLOSURE_GROUP')
        for key in step['candidateIds']:
            require(key in rows and key not in result, 'CLOSURE_DUPLICATE_OR_UNKNOWN')
            row = rows[key]
            result[key] = {'group': step['id'], 'focusedFixture': row['focusedFixture'],
                           'closureGate': row['closureGate'], 'previouslyRemaining': row.get('remaining')}
    require(rows.keys() == result.keys(), 'CLOSURE_MISSING_CANDIDATE')
    return result


def verify_closed_ledger(reader, unit, digest):
    """Allow a later replay only for an exact, fully evidenced candidate-to-closed transition."""
    frozen = unit['candidateLedger']
    review = reader.linked(unit['review'])
    require(frozen['sha256'] == digest and review['ledger'] == {'path': LEDGER, 'sha256': digest},
            'CLOSURE_BASELINE')
    original = reader.linked(frozen)
    path = closure_path(unit['plan'])
    release = reader.linked(reader.reference(path))
    current = reader.reference(LEDGER)
    rows = closure_rows(original, review)
    require(release['status'] == 'passed' and release['before'] == frozen
            and release['after'] == current and release['plan'] == unit['plan']
            and release['comparison'] == unit['result']
            and release['review'] == unit['review']
            and release['completed'] == release['total'] == len(rows)
            and release['closures'] == rows, 'CLOSURE_SCOPE')
    expected = json.dumps(project_closed_ledger(original, path), sort_keys=True)
    require(json.dumps(read(reader.local(LEDGER)), sort_keys=True) == expected, 'CLOSURE_LEDGER_DELTA')
    require(set(release['runs']) == set(RELEASE_RUNS), 'CLOSURE_RUN_SCOPE')
    for name in RELEASE_RUNS:
        run = reader.linked(release['runs'][name])
        require(run['verification'] == name and run['status'] == 'passed' and run['exitCode'] == 0
                and run['failureIds'] == [] and run['orphanProcessIds'] == [], 'CLOSURE_RUN')


def verify_frozen_inputs(reader, unit, pins):
    changed = {path for path, digest in pins.items() if reader.hashes.hash(path) != digest}
    if 'candidateLedger' not in unit:
        require(not changed, 'SWEEP_PLAN_INPUTS')
        return
    ledger = str(reader.local(LEDGER))
    snapshot = unit['candidateLedger']
    require(ledger in pins and pins[ledger] == snapshot['sha256']
            and reader.reference(snapshot['path']) == snapshot, 'CLOSURE_FROZEN_LEDGER')
    if changed:
        require(changed == {ledger}, 'SWEEP_PLAN_INPUTS')
        verify_closed_ledger(reader, unit, pins[ledger])
