"""Verify the original scope and every source transition before admitting a replay.

The archive is evidence for its own revision. The current build and current
executions are checked separately, even for decisions with unchanged inputs.
"""
import hashlib
import re
import subprocess

from phase_expression_coverage import CORE, RECORDS
from phase_llvm_coverage import LlvmCoverage
from phase_requalified_coverage import RequalifiedCoverage
from phase_retained_coverage import RetainedCoverage
from phase_type_coverage import responsibility_partition
from source_phase_context import authority
from verification_observations import require
from verification_source_responsibilities import source_row, validate_source_only_inventory


COUNTS = {'type-commit': 49, 'expression-lowering': 24, 'ownership': 57, 'llvm-generation': 81}
DIMENSIONS = ('structure', 'branches', 'logic', 'diagnostics')


class ArchivedTypeCoverage(RequalifiedCoverage):
    """Resolve the old, reusable Linux report name by its original content hash."""

    def __init__(self, root, contract, archived_batch):
        super().__init__(root, contract)
        stage = super().linked(self.contract['currentBehavior']['linuxStage2'])
        self.batch = stage['exactBatch']
        require(archived_batch['sha256'] == self.batch['sha256'], 'REPLAY_LINUX_ARCHIVE_HASH')
        self.archived_batch = archived_batch

    def linked(self, ref, *, historical=False):
        if not historical and ref == self.batch:
            ref = self.archived_batch
        return super().linked(ref, historical=historical)

    def validate(self, inventory, paired):
        prior = self.contract
        scope, = [r for r in self.linked(prior['sourceDelta'])['scope'] if r['phase'] == self.phase]
        refs, _ = self.prior(scope, inventory)
        require(refs == paired['originalRecords'], 'REPLAY_TYPE_ORIGIN')
        self.current_behavior(paired['compilerBinaries'], paired['sourceHashesStart'])
        evidence = self.linked(prior['sourceOnlyEvidence'])
        contract = self.linked(evidence['contract'])
        decisions = {d['id']: d for d in inventory['decisions']}
        validate_source_only_inventory(inventory)
        rows = [source_row(r, decisions[r['decisionId']], paired['sourceHashesStart'], self.linked)
                for r in contract['rows']]
        require(rows == evidence['rows'] and len(rows) == 7, 'REPLAY_TYPE_DECLARATIONS')
        original = self.linked(refs['pairedRecord'], historical=True)
        inputs = self.linked(original['executionInputs']['contract'], historical=True)
        units = self.linked(inputs['bindingIndex'], historical=True)['units']
        responsibility_partition(inventory, [r['decisionId'] for r in rows], units)
        bindings = {c['id']: c['originalScopeBinding'] for c in original['cases']}
        for unit in units:
            binding = bindings[unit['decisionId']]
            require(binding['kind'] == 'original-runtime-or-compiled-observer'
                    and binding['evidence'] == unit['proof'] and binding['execution'] == unit['execution'],
                    'REPLAY_TYPE_RUNTIME_BINDING')
            self.linked(unit['proof'], historical=True)
            run = self.linked(unit['execution'], historical=True)
            require(run['status'] in ('passed', 'completed'), 'REPLAY_TYPE_ORIGINAL_RUN')


def verify_archive(reader, inventory, history, primary, sources):
    phase = reader.phase
    reference = history['phases'][phase]
    records = reference['originalRecords']
    managed, comparison, paired = (reader.linked(records[key]) for key in RECORDS)
    origin = reference['originalContract']
    old = reader.linked(origin)
    require(old['phase'] == phase and all(old['inventory'][key] == inventory[key] for key in CORE)
            and all(old['inventory'][k] == records[k]['path'] for k in RECORDS)
            and managed['executionInputs'] == paired['executionInputs']
            and paired['executionInputs']['contract'] == origin
            and comparison['decisions'] == inventory['decisions'] and comparison['status'] == 'compared'
            and comparison['managedFirstRecord'] == paired['managedFirstRecord'] == records['managedFirstRecord']
            and paired['sourceComparisonRecord'] == records['sourceComparisonRecord'],
            'REPLAY_ORIGINAL_SCOPE')
    runner = paired['executionInputs']['runner']
    require(reader.reference(runner['path']) == runner, 'REPLAY_ORIGINAL_RUNNER')
    ordered = inventory['requiredDecisionIds']
    for record in (managed, paired):
        authority.phase_terminal_success(record)
        require(record['phase'] == phase and record['mode'] == 'phase-exhaustive'
                and record['executionEvidenceModel'] == old['executionEvidenceModel']
                and record['status'] == 'passed' and record['inputStable'] is True
                and record['completed'] == record['total'] == len(record['cases']) == len(ordered) == COUNTS[phase]
                and record['sourceHashesStart'] == record['sourceHashesEnd']
                and record['decisionIds'] == [r['id'] for r in record['cases'] if r['status'] == 'passed'] == ordered,
                'REPLAY_ORIGINAL_CASES')
    original = comparison['sourceHashes']
    require(managed['cases'] == paired['cases'] and original == paired['sourceHashesStart']
            and original.keys() == sources['managed'].keys() | sources['selfhost'].keys()
            and managed['sourceHashesStart'] == {k: original[k] for k in sources['managed']},
            'REPLAY_ORIGINAL_SOURCE_SET')
    filename = reader.local(origin['path'])
    if phase == 'type-commit':
        check = ArchivedTypeCoverage(reader.root, filename, history['priorLinuxStageBatch'])
        check.validate(inventory, paired)
    elif phase == 'llvm-generation':
        check = LlvmCoverage(reader.root, filename)
        _, index = check.linked(old['bindingIndex'])
        units = check.original(index, ordered)
        check.current_sources(inventory, original, primary, units)
        require(all(c['originalScopeBinding'] == units[c['id']] for c in paired['cases']),
                'REPLAY_LLVM_ORIGINAL_BINDING')
    else:
        check = RetainedCoverage(reader.root, filename)
        units = check.original_records(inventory)
        historical = {side: {name: original[name] for name in group} for side, group in sources.items()}
        named = check.named_source_coverage(historical, units)
        report = check.linked(old['individualQualification'])
        if phase == 'expression-lowering':
            check.expression_observations(report, units, named, paired['compilerBinaries'])
        else:
            check.ownership_observations(report, units, named)
        require(all(c['originalScopeBinding'] == units[c['id']] for c in paired['cases']),
                'REPLAY_RETAINED_ORIGINAL_BINDING')
    check.hashes.finish()
    return original


def changed_scopes(root, phase, inventory, primary, changed):
    result = {}
    for decision in inventory['decisions']:
        names = set()
        for side in ('managed', 'selfhost'):
            names.update(decision[side + 'Sources'])
            names.update(authority.supporting_decision_sources(decision, side, set(primary[side]), root, phase))
        result[decision['id']] = sorted(changed & names)
    require({name for names in result.values() for name in names} == changed, 'REPLAY_UNUSED_SOURCE')
    return result


def intermediate_digest(reader, history, inputs, name, data):
    """Check a pinned LF Git blob against the C# checkout used by the previous build."""
    digest = hashlib.sha256(data).hexdigest().upper()
    blobs = history.get('gitLfBlobs', {})
    mixed = history.get('mixedManagedCheckouts', {})
    require(mixed.keys() <= blobs.keys(), 'REPLAY_MIXED_CHECKOUT_SCOPE')
    if name not in blobs:
        return digest
    require(name.endswith('.cs') and blobs[name] == digest and b'\n' in data
            and b'\r' not in data and b'\x00' not in data, 'REPLAY_GIT_LF_BLOB')
    view = reader.linked(inputs['builds']['managed'])
    build = reader.linked(view['actualBuildRecord'])
    if name in mixed:
        source = mixed[name]
        require(reader.reference(source['path']) == source, 'REPLAY_MIXED_CHECKOUT_PIN')
        raw = reader.local(source['path']).read_bytes()
        checkout = hashlib.sha256(raw).hexdigest().upper()
        require(checkout == source['sha256'] and 0 < raw.count(b'\r\n') < raw.count(b'\n')
                and raw.replace(b'\r\n', b'\n') == data, 'REPLAY_MIXED_CHECKOUT_CONTENT')
    else:
        checkout = hashlib.sha256(data.replace(b'\n', b'\r\n')).hexdigest().upper()
    require(view['phase'] == reader.phase and view['compilerSide'] == 'managed'
            and view['status'] == build['status'] == 'passed' and view['inputStable'] is True
            and build['inputsStable'] is True and build['processesStopped'] is True
            and view['completed'] == view['total'] == build['completed'] == build['total'] == 1
            and build['generatedOutputHashes'].get(str(reader.root / view['binary']['path'])) == view['binary']['sha256']
            and view['sourceHashesStart'].get(name) == view['sourceHashesEnd'].get(name)
            == build['inputHashes'].get(str(reader.root / name)) == checkout, 'REPLAY_MANAGED_CHECKOUT')
    return checkout


def compare_revisions(reader, history, before, after, inventory, primary):
    phase = reader.phase
    row = history['phases'][phase]
    current = reader.linked(row['comparison'])
    previous = reader.linked(row['previous'])
    middle = previous['sourceHashes']
    inputs = previous['reviewInputs']
    require(before.keys() == middle.keys() == after.keys() and len(after) == row['totalSources']
            and current['sourceHashes'] == after and current['phase'] == previous['phase'] == phase
            and current['previousComparison'] == current['reviewInputs']['previousBindings'] == row['previous']
            and previous['previousComparison'] == row['originalRecords']['sourceComparisonRecord']
            and previous['decisions'] == inventory['decisions']
            and all(review['status'] == 'compared' and all(review[k].strip() for k in DIMENSIONS)
                    for review in (previous, current)), 'REPLAY_REVIEW_CHAIN')
    require(history['reviewIndex'] == inputs['index'] and history['reviewHunks'] == inputs['hunks'],
            'REPLAY_REVIEW_INPUTS')
    index, hunks = reader.linked(inputs['index']), reader.linked(inputs['hunks'])
    changed = {name for name in before if before[name] != middle[name]}
    selection = [i for i, t in enumerate(index) if phase in t['uses']]
    require(len(index) == len(hunks) == len(history['files']) and selection == inputs['changed']
            and len(selection) == previous['changedFiles'] == len(changed)
            and {index[i]['name'] for i in selection} == changed, 'REPLAY_ORIGINAL_DIFF_SCOPE')
    for i in selection:
        item, hunk, archived = index[i], hunks[i], history['files'][i]
        name = item['name']
        earlier = archived['earlier']
        require(archived['index'] == hunk['index'] == i and hunk['relative'] == name == archived['name']
                and before[name] == hunk['prior'] == item['priorPin'] == earlier['sha256']
                and reader.reference(earlier['path']) == earlier
                and reader.reference(item['readback']['path']) == item['readback']
                and middle[name] == hunk['current'] == item['current']['sha256'] and hunk['hunks'],
                'REPLAY_ORIGINAL_DIFF_HASH')
        if item['readback'] != earlier:
            initial = reader.local(earlier['path']).read_bytes()
            reviewed = reader.local(item['readback']['path']).read_bytes()
            require(initial.replace(b'\r\n', b'\n') == reviewed.replace(b'\r\n', b'\n'),
                    'REPLAY_ARCHIVE_CONTENT')
    delta = current['reviewInputs']['delta']
    revision = history['intermediateCommit']
    require(re.fullmatch('[a-f0-9]{40}', revision) and current['changedFiles'] == len(delta)
            and history.get('gitLfBlobs', {}).keys() <= history['intermediate'].keys()
            and delta.keys() == {n for n in middle if middle[n] != after[n]}, 'REPLAY_LATEST_DIFF_SCOPE')
    for name, item in delta.items():
        data = subprocess.check_output(['git', 'show', revision + ':' + name], cwd=reader.root)
        proof = reader.linked(item['evidence'])
        require(intermediate_digest(reader, history, inputs, name, data) == history['intermediate'][name]
                == item['before'] == middle[name] and item['current'] == after[name]
                and proof['status'] == 'passed' and proof['completed'] == proof['total'] > 0
                and {'path': name, 'sha256': after[name]} in proof['sources'], 'REPLAY_LATEST_DIFF_HASH')
    decisions = current['decisions']
    require(len(decisions) == len(inventory['decisions']), 'REPLAY_DECISION_COUNT')
    for decision, reviewed in zip(inventory['decisions'], decisions, strict=True):
        names = decision['managedSources'] + decision['selfhostSources']
        require(all(reviewed[k] == v for k, v in decision.items())
                and reviewed['currentPrimaryChanges'] == [name for name in names if name in delta],
                'REPLAY_DECISION_REVIEW')
    changed = {k for k in before if before[k] != after[k]}
    affected = changed_scopes(reader.root, phase, inventory, primary, changed)
    require(row['changed'] == len(changed) and affected == row['changedScopes']
            and row['affected'] == sum(bool(s) for s in affected.values())
            and row['unchanged'] + row['affected'] == len(affected), 'REPLAY_CHANGED_SCOPE')
    return current
