"""Verify an exact union of original type cases using current saved observations.

Duplicate original cases are shared only when their entire case objects agree.
Historical diagnostic investigations are not execution requirements or successes.
"""
import argparse
import hashlib
import json
from pathlib import Path

from verification_focused_proof import closed_processes, observation_set
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require
from verification_original_projection import METADATA, PROFILES
from verification_phase_intake import PhaseIntake
from verification_runtime_responsibilities import case_binding, expected_managed_identity
from verification_source_responsibilities import FIELDS, observe as source_context

ROOT = Path(__file__).resolve().parent.parent


def exact_union(originals, current):
    cases = {}
    for original in originals:
        require(all(original.get(k) == current.get(k) for k in PROFILES
                    if k != 'expectedManagedDllSha256'), 'UNION_ORIGINAL_PROFILE_CHANGED')
        changed = {k for k in set(original) | set(current) if original.get(k) != current.get(k)}
        require(changed <= METADATA | {'scope', 'cases', 'formatCheckSources', 'runtimeInputFiles',
                                      'expectedManagedDllSha256'}, 'UNION_UNKNOWN_CONTRACT_CHANGE')
        for case in original['cases']:
            require(case['id'] not in cases or cases[case['id']] == case,
                    'UNION_CONFLICTING_DUPLICATE_CASE')
            cases[case['id']] = case
    require(len(current['cases']) == len(cases)
            and {c['id']: c for c in current['cases']} == cases, 'UNION_ORIGINAL_CASE_CHANGED_OR_OMITTED')
    return cases


def observe(plan_path, *, root=ROOT):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        p = (root / name).resolve()
        require(p.is_relative_to(root), 'UNION_REFERENCE_BOUNDARY')
        return p
    def linked(ref):
        p = local(ref['path'])
        require(hashes.hash(p) == ref['sha256'], 'UNION_REFERENCE_CHANGED')
        return read(p)
    plan_path = local(plan_path)
    hashes.hash(plan_path)
    plan = read(plan_path)
    require(plan.get('schemaVersion') == 1 and plan.get('phase') == 'type-commit'
            and plan.get('claimsGoalComplete') is False, 'UNION_PLAN')
    context_plan = linked(plan['sourceContextContract'])
    context = source_context(local(plan['sourceContextContract']['path']), root=root)
    inventory = next(p['decisionInventory'] for p in linked(context_plan['sourceInventory'])['phaseProgress']
                     if p['phase'] == 'type-commit')
    decisions = [d for d in inventory['decisions'] if d['id'] in plan['decisionIds']]
    require([d['id'] for d in decisions] == plan['decisionIds'], 'UNION_DECISION_SCOPE')
    census = linked(plan['originalContractCensus'])
    expected = {name for row in census['rows'] if row['decisionId'] in plan['decisionIds']
                for name in row['originalContractCandidates']}
    require(expected == {c['contract']['logicalPath'] for c in plan['cohorts']},
            'UNION_ORIGINAL_COHORT_SCOPE')
    current_q = linked(plan['currentQualification'])
    require(set(plan['decisionIds']) <= set(current_q['decisionIds'])
            and current_q['claimsGoalComplete'] is False and current_q['phaseCompletionCredit'] == 0
            and current_q['runtime']['admission'] == plan['currentObservationProof']
            and current_q['sourceComparison'] == plan['sourceComparison'], 'UNION_QUALIFICATION_LINK')
    comparison = linked(plan['sourceComparison'])
    require(comparison['status'] == 'compared-before-slg-edit'
            and comparison.get('decisions') and all(isinstance(s, str) and s.strip() for s in comparison['decisions'])
            and all(all(d.get(k) for k in FIELDS) for d in decisions), 'UNION_SOURCE_REVIEW')
    reviewed = dict(comparison['sourceHashes'])
    for ref in plan.get('supplementalSourceComparisons', []):
        supplement = linked(ref)
        require(set(supplement['decisionIds']) <= set(plan['decisionIds'])
                and all(isinstance(supplement.get(k), str) and supplement[k].strip() for k in FIELDS),
                'UNION_SUPPLEMENTAL_SOURCE_REVIEW')
        for name, digest in supplement['sourceHashes'].items():
            require(name not in reviewed or reviewed[name] == digest, 'UNION_SOURCE_REVIEW_CONFLICT')
            reviewed[name] = digest
    required = {n for d in decisions for side in ('managed', 'selfhost') for n in d[side+'Sources']}
    require(required <= set(reviewed), 'UNION_SOURCE_REVIEW_MISSING')
    births = {}
    for side in ('managed', 'selfhost'):
        view = linked(context_plan['buildViews'][side])
        births[side] = linked(view['actualBuildRecord'])
    for name, digest in reviewed.items():
        require(hashes.hash(local(name)) == digest
                and any(b['inputHashes'].get(str(local(name))) == digest for b in births.values()),
                'UNION_SOURCE_NOT_IN_CURRENT_BUILD')
    proof = linked(plan['currentObservationProof'])
    require(proof['manifest'] == plan['currentObservationManifest']
            and observation_set(root, local(plan['currentObservationManifest']['path'])) == proof,
            'UNION_CURRENT_OBSERVATIONS_CHANGED')
    manifest = linked(plan['currentObservationManifest'])
    require(len(manifest['records']) == 2 and {r['mode'] for r in manifest['records']} == {'managed', 'paired'},
            'UNION_CURRENT_PAIR_SCOPE')
    current_contract = linked(plan['currentContract'])
    currents = []
    for item in manifest['records']:
        require(item['contract'] == plan['currentContract'] and 'caseIds' not in item, 'UNION_CURRENT_CASE_SCOPE')
        record = linked(item['record'])
        side = 'managed' if item['mode'] == 'managed' else 'selfhost'
        compiler = local(item['compiler']['path'])
        require(hashes.hash(compiler) == item['compiler']['sha256']
                == births[side]['generatedOutputHashes'].get(str(compiler)), 'UNION_CURRENT_COMPILER_BIRTH')
        currents.append(record)
    intake = PhaseIntake(root, root/'artifacts/verification/current/source-remaining/intake-contract.json')
    try:
        def archived(ref):
            d, identity = intake.store.get(ref.get('logicalPath', ref.get('path')), ref['sha256'])
            require(identity == ref, 'UNION_ORIGINAL_REFERENCE_CHANGED')
            return d
        def pins(record):
            result = {}
            for name, digest in record['inputHashes'].items():
                normalized = name.replace('\\', '/')
                if not any(normalized.lower().startswith(p.rstrip('/').lower() + '/')
                           for p in intake.store.prefixes):
                    continue
                key = intake.store.relative(name)
                require(key not in result or result[key] == digest, 'UNION_INPUT_ALIAS_CONFLICT')
                result[key] = digest
            return result
        originals = [archived(c['contract']) for c in plan['cohorts']]
        union = exact_union(originals, current_contract)
        supplemental_count = 0
        for item in plan.get('supplementalObservations', []):
            require(item['kind'] == 'exact-original-single-process-streams', 'UNION_SUPPLEMENTAL_MODEL')
            old = archived(item['original'])
            current = linked(item['current'])
            require(old['status'] == current['status'] == 'passed'
                    and old['inputsStable'] is True and current['inputsStable'] is True
                    and old['processesStopped'] is True and current['processesStopped'] is True
                    and old['completed'] == old['total'] == current['completed'] == current['total']
                    and len(old['processes']) == len(current['processes']) == 1, 'UNION_SUPPLEMENTAL_SCOPE')
            closed_processes(current, local(item['current']['path']), hashes)
            before, after = old['processes'][0], current['processes'][0]
            require(before['command'][1:] == after['command'][1:]
                    and before['exit'] == after['exit'] == 0
                    and before.get('shutdownConfirmed') is True
                    and before.get('naturalShutdownObservation', {}).get('outcome') == 'drained',
                    'UNION_SUPPLEMENTAL_COMMAND_CHANGED')
            compiler = Path(after['command'][0])
            require(hashes.hash(compiler) == births['selfhost']['generatedOutputHashes'].get(str(compiler)),
                    'UNION_SUPPLEMENTAL_COMPILER_BIRTH')
            old_pins = pins(old)
            for name in after['command'][2:]:
                require(hashes.hash(local(name)) == old_pins.get(intake.store.relative(name)),
                        'UNION_SUPPLEMENTAL_SOURCE_CHANGED')
            for name, digest in current['inputHashes'].items():
                require(hashes.hash(Path(name)) == digest, 'UNION_SUPPLEMENTAL_INPUT_CHANGED')
            for stream in ('stdout', 'stderr'):
                relative = intake.store.relative(before[stream+'Path'])
                require(relative.startswith(intake.store.retired + '/'), 'UNION_SUPPLEMENTAL_ARCHIVE_SCOPE')
                data = intake.store.archive.read(relative[len(intake.store.retired)+1:])
                require(hashlib.sha256(data).hexdigest().upper() == before[stream+'Sha256']
                        == after[stream+'Sha256'], 'UNION_SUPPLEMENTAL_STREAM_CHANGED')
            supplemental_count += current['completed']
        bindings = []
        for cohort, original in zip(plan['cohorts'], originals):
            require(set(cohort['executions']) == {'managed', 'paired'}, 'UNION_ORIGINAL_PAIR_SCOPE')
            for current in currents:
                old = archived(cohort['executions'][current['mode']])
                require(old['status'] == 'passed' and old['mode'] == current['mode']
                        and old['inputsStable'] is True and old['processesStopped'] is True
                        and old['completed'] == old['total'] == len(original['cases']), 'UNION_ORIGINAL_EXECUTION')
                old_pins = pins(old)
                require(old_pins.get(intake.store.relative(cohort['contract']['logicalPath']))
                        == cohort['contract']['sha256'], 'UNION_ORIGINAL_CONTRACT_INPUT')
                expected_managed_identity(old, original, old_pins, intake.store.relative)
                current_pins = pins(current)
                expected_managed_identity(current, current_contract, current_pins, intake.store.relative)
                for field in ('formatCheckSources', 'runtimeInputFiles'):
                    require(set(original.get(field, [])) <= set(current_contract.get(field, [])),
                            'UNION_ORIGINAL_DEPENDENCY_OMITTED')
                    for name in original.get(field, []):
                        digest = old_pins.get(intake.store.relative(name))
                        require(isinstance(digest, str) and hashes.hash(local(name)) == digest
                                == current_pins.get(intake.store.relative(name)), 'UNION_ORIGINAL_DEPENDENCY_CHANGED')
                for case in original['cases']:
                    binding = case_binding(case, union[case['id']], old, current, old_pins, current_pins,
                        intake.store.relative, lambda n: hashes.hash(local(n)))
                    row = next(r for r in current['cases'] if r['id'] == case['id'])
                    require(binding['originalRecordedCaseBudgetSeconds'] == row['wholeCaseBudgetSeconds'] == 180,
                            'UNION_ORIGINAL_CASE_BUDGET_CHANGED')
                    bindings.append({'mode': current['mode'], 'caseId': case['id']})
        intake.store.finish()
        hashes.finish()
        return {'schemaVersion': 1, 'status': 'verified-original-responsibility-union-not-phase-admission',
            'decisionIds': plan['decisionIds'], 'completed': len(decisions), 'total': len(decisions),
            'originalContractCount': len(originals), 'originalCaseOccurrences': sum(len(c['cases']) for c in originals),
            'uniquePrograms': len(union), 'pairedObservations': len(union)*2,
            'supplementalOriginalAssertions': supplemental_count,
            'originalToCurrentBindings': len(bindings), 'currentSourceContext': context['currentDecisionCoreSha256'],
            'plan': {'path': plan_path.relative_to(root).as_posix(), 'sha256': hashes.hash(plan_path)},
            'phaseCompletionCredit': 0, 'newCompilerInvocations': 0, 'claimsGoalComplete': False}
    finally:
        intake.store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'UNION_OUTPUT_EXISTS')
    result = observe(args.plan)
    write_json_atomic(args.output, result)
    print(json.dumps(result))
