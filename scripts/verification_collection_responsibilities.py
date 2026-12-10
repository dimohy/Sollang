"""Bind collection/generic scopes to one paired runtime and two source producers."""
import argparse
import json
from pathlib import Path

from source_phase_context import authority
from verification_checked_source_observations import observe as checked_source
from verification_focused_proof import closed_processes, observation_set
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require
from verification_phase_intake import PhaseIntake
from verification_runtime_responsibilities import case_binding, expected_managed_identity
from verification_source_responsibilities import FIELDS, observe as source_context

ROOT = Path(__file__).resolve().parent.parent


def observe(plan_path, *, root=ROOT):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        path = (root/name).resolve()
        require(path.is_relative_to(root), 'COLLECTION_REFERENCE_BOUNDARY')
        return path
    def linked(ref):
        path = local(ref['path'])
        require(hashes.hash(path) == ref['sha256'], 'COLLECTION_REFERENCE_CHANGED')
        return read(path)
    def closed(ref):
        record = linked(ref)
        require(record['status'] == 'passed' and record['inputsStable'] is True
                and record['processesStopped'] is True, 'COLLECTION_RECORD_NOT_CLOSED')
        for name, digest in record['inputHashes'].items():
            path = Path(name).resolve()
            if not path.is_file() and path.is_relative_to(root):
                path = authority.phase_input_file(root, name, digest)
            require(hashes.hash(path) == digest, 'COLLECTION_INPUT_CHANGED')
        return record, list(closed_processes(record, local(ref['path']), hashes).values())
    plan_path = local(plan_path)
    hashes.hash(plan_path)
    plan = read(plan_path)
    require(plan['schemaVersion'] == 1 and plan['claimsGoalComplete'] is False, 'COLLECTION_PLAN')
    context_contract = linked(plan['sourceContextContract'])
    context = source_context(local(plan['sourceContextContract']['path']), root=root)
    inventory = next(p['decisionInventory'] for p in linked(context_contract['sourceInventory'])['phaseProgress']
                     if p['phase'] == 'type-commit')
    qualifications = [linked(ref) for ref in plan['qualifications']]
    require([q['decisionId'] for q in qualifications] == plan['decisionIds'] and len(qualifications) == 3,
            'COLLECTION_DECISION_SCOPE')
    decisions = [d for d in inventory['decisions'] if d['id'] in plan['decisionIds']]
    require({d['id'] for d in decisions} == set(plan['decisionIds']), 'COLLECTION_UNKNOWN_DECISION')
    comparison = linked(qualifications[0]['sourceComparison'])
    require(all(q['sourceComparison'] == qualifications[0]['sourceComparison']
                and q['claimsGoalComplete'] is False and q['phaseCompletionCredit'] == 0 for q in qualifications)
            and comparison['status'] == 'compared-before-slg-edit' and comparison['decisions'],
            'COLLECTION_SOURCE_COMPARISON')
    reviewed = dict(comparison['sourceHashes'])
    supplement = linked(plan['supplementalSourceComparison'])
    require(supplement['decisionIds'] == plan['decisionIds']
            and all(isinstance(supplement.get(k), str) and supplement[k].strip() for k in FIELDS),
            'COLLECTION_SUPPLEMENTAL_SOURCE_REVIEW')
    reviewed.update(supplement['sourceHashes'])
    require({n for d in decisions for side in ('managed', 'selfhost') for n in d[side+'Sources']}
            <= set(reviewed), 'COLLECTION_MISSING_SOURCE_REVIEW')
    for name, digest in reviewed.items():
        require(hashes.hash(local(name)) == digest, 'COLLECTION_SOURCE_CHANGED')
    bindings = linked(plan['runtimeBindings'])
    manifest = linked(bindings['currentManifest'])
    runtime_qualification = linked(qualifications[0]['runtime']['fullSharedAdmission'])
    runtime_proof = linked(plan['runtimeReadOnlyProof'])
    require(all(q['runtime']['fullSharedAdmission'] == qualifications[0]['runtime']['fullSharedAdmission']
                for q in qualifications) and runtime_proof['manifest'] == bindings['currentManifest']
            and runtime_qualification['manifest'] == runtime_proof['manifest']
            and runtime_qualification['status'] == 'current-original-shared-runtime128-qualified'
            and runtime_qualification['completed'] == runtime_qualification['total'] == 128
            and observation_set(root, local(runtime_proof['manifest']['path'])) == runtime_proof
            and runtime_proof['completed'] == runtime_proof['total'] == 128,
            'COLLECTION_CURRENT_RUNTIME_SCOPE')
    current_contract = linked(bindings['currentContract'])
    by_id = {c['id']: c for c in current_contract['cases']}
    require(len(by_id) == len(current_contract['cases']) == 64, 'COLLECTION_RUNTIME_CASE_INVENTORY')
    current_records = {}
    for item in manifest['records']:
        side = 'managed' if item['mode'] == 'managed' else 'selfhost'
        view = linked(context_contract['buildViews'][side])
        birth = linked(view['actualBuildRecord'])
        compiler, primary = local(item['compiler']['path']), local(view['binary']['path'])
        require((compiler == primary or (side == 'managed' and compiler == primary.with_suffix('.exe')))
                and hashes.hash(compiler) == item['compiler']['sha256']
                    == birth['generatedOutputHashes'].get(str(compiler)), 'COLLECTION_CURRENT_COMPILER_BIRTH')
        current_records[item['mode']] = linked(item['record'])
    require(set(current_records) == {'managed', 'paired'}, 'COLLECTION_RUNTIME_PAIR')
    intake = PhaseIntake(root, root/'artifacts/verification/current/source-remaining/intake-contract.json')
    try:
        def original(ref):
            value, identity = intake.store.get(ref.get('logicalPath', ref.get('path')), ref['sha256'])
            require(identity == {k: v for k, v in ref.items() if k != 'orderedCaseIds'},
                    'COLLECTION_ORIGINAL_REFERENCE_CHANGED')
            return value
        def pins(record):
            return {intake.store.relative(n): h for n, h in record['inputHashes'].items()
                    if any(n.replace('\\', '/').lower().startswith(p.rstrip('/').lower()+'/')
                           for p in intake.store.prefixes)}
        leaves = []
        def expand(ref, selection=None):
            contract = original(ref)
            if 'originalContracts' in contract:
                for child in contract['originalContracts']:
                    expand(child, child.get('orderedCaseIds'))
            else:
                cases = contract['cases'] if selection is None else [
                    next(c for c in contract['cases'] if c['id'] == name) for name in selection]
                leaves.extend(({k: v for k, v in ref.items() if k != 'orderedCaseIds'}, contract, case)
                              for case in cases)
        for ref in current_contract['originalContracts']:
            expand(ref)
        require(len(leaves) == 64 and [c['id'] for _, _, c in leaves] == list(by_id)
                and [r['caseId'] for r in bindings['rows']] == list(by_id) and not bindings['failures'],
                'COLLECTION_ORIGINAL_CASE_OMITTED')
        for (ref, contract, case), row in zip(leaves, bindings['rows']):
            require(row['originalContract'] == ref and set(row['originalRecords']) == {'managed', 'paired'},
                    'COLLECTION_ORIGINAL_RECORD_SCOPE')
            for mode in ('managed', 'paired'):
                old = original(row['originalRecords'][mode])
                before, after = pins(old), pins(current_records[mode])
                require(old['status'] == 'passed' and old['mode'] == mode
                        and old['inputsStable'] is True and old['processesStopped'] is True
                        and ref['sha256'] in before.values(), 'COLLECTION_ORIGINAL_EXECUTION')
                expected_managed_identity(old, contract, before, intake.store.relative)
                result = case_binding(case, by_id[case['id']], old, current_records[mode], before, after,
                    intake.store.relative, lambda name: hashes.hash(local(name)))
                actual = next(c for c in current_records[mode]['cases'] if c['id'] == case['id'])
                require(result['originalRecordedCaseBudgetSeconds'] == actual['wholeCaseBudgetSeconds'] == 180,
                        'COLLECTION_ORIGINAL_BUDGET_CHANGED')
        checked_total = 0
        for item in plan['checkedSources']:
            saved = linked(item['proof'])
            require(checked_source(local(saved['record']['path']), local(saved['contract']['path']), root=root) == saved,
                    'COLLECTION_CHECKED_SOURCE_CHANGED')
            old = linked(item['originalRecord'])
            current = linked(saved['record'])
            require(old['status'] == 'passed' and old['completed'] == old['total'] == saved['total'],
                    'COLLECTION_ORIGINAL_CHECKED_SCOPE')
            keys = ('id', 'producerId', 'programSource', 'programSha256', 'runArguments',
                'expectedBuildExit', 'buildExit', 'buildStderr', 'runExit', 'runStderr', 'expectedRuntimeExit',
                'emittedEntryPoint', 'assemblyExit', 'nativeLinkExit', 'nativeRunExit', 'nativeRunStdout',
                'expectedEmittedRuntimeExit', 'observedSourceOrder', 'wholeCaseBudgetSeconds')
            require([{k: row.get(k) for k in keys} for row in old['cases']]
                    == [{k: row.get(k) for k in keys} for row in current['cases']],
                    'COLLECTION_ORIGINAL_CHECKED_ORACLE_CHANGED')
            checked_total += saved['total']
        require(checked_total == 14, 'COLLECTION_CHECKED_SCOPE_OMITTED')
        metadata = linked(qualifications[2]['functionMetadata']['admission'])
        contract = linked(metadata['contract'])
        current, processes = closed(metadata['record'])
        old = linked(contract['originalRecord'])
        require(current['completed'] == current['total'] == 2 and current['maximumBuilds'] == 1
                and len(processes) == 3, 'COLLECTION_METADATA_SCOPE')
        original_driver = local(contract['sourceApiAdaptation']['originalDriver'])
        require(hashes.hash(original_driver) == old['inputHashes'][str(original_driver)],
                'COLLECTION_ORIGINAL_METADATA_DRIVER_CHANGED')
        previous = original_driver.read_text(encoding='utf-8-sig')
        before = 'typeRegistration.collect(resolved!, ir!, semantic!.types, plans, declarations.ids)'
        after = contract['sourceApiAdaptation']['changedCall']
        require(previous.count(before) == 1 and previous.replace(before, after)
                == local(contract['driver']['path']).read_text(encoding='utf-8-sig'),
                'COLLECTION_METADATA_API_ADAPTATION_CHANGED')
        for current_process, old_process, case in zip(processes[1:], old['processes'][-2:], contract['observations']):
            text = Path(current_process['stdoutPath']).read_text(encoding='utf-8-sig')
            require(current_process['exit'] == case['expectedExit'] == 0
                    and current_process['command'][-1] == case['id']
                    and current_process['stdoutSha256'] == old_process['stdoutSha256']
                    and current_process['stderrSha256'] == old_process['stderrSha256']
                    and not Path(current_process['stderrPath']).read_bytes(), 'COLLECTION_METADATA_ORACLE_CHANGED')
            if 'stdoutRequiredLine' in case:
                require(case['stdoutRequiredLine'] in text.splitlines(), 'COLLECTION_METADATA_PREDICATE')
            else:
                require(any(s.startswith(case['stdoutRequiredLinePrefix']) for s in text.splitlines()),
                        'COLLECTION_METADATA_PREDICATE')
        intake.store.finish()
        hashes.finish()
        return {'schemaVersion': 1, 'status': 'verified-three-original-collection-generic-responsibilities-not-phase-admission',
            'decisionIds': plan['decisionIds'], 'completed': 3, 'total': 3,
            'uniqueRuntimePrograms': 64, 'pairedRuntimeObservations': 128, 'checkedSourceObservations': 14,
            'metadataObservations': 2, 'currentSourceContext': context['currentDecisionCoreSha256'],
            'plan': {'path': plan_path.relative_to(root).as_posix(), 'sha256': hashes.hash(plan_path)},
            'phaseCompletionCredit': 0, 'newCompilerInvocations': 0, 'claimsGoalComplete': False}
    finally:
        intake.store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'COLLECTION_OUTPUT_EXISTS')
    result = observe(args.plan)
    write_json_atomic(args.output, result)
    print(json.dumps(result))
