"""Read the original four type-registry responsibilities as one shared bundle.

Reuse existing observation consumers; never regenerate compilers or fixtures.
"""
import argparse
import json
from pathlib import Path

from verification_focused_proof import closed_processes, library_observations, observation_set, registry_observations
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require
from verification_phase_intake import PhaseIntake
from verification_runtime_responsibilities import case_binding, expected_managed_identity
from verification_source_responsibilities import FIELDS, observe as source_context

ROOT = Path(__file__).resolve().parent.parent
ALLOCATION = dict(first=2, reservation=True, duplicateShape=False, occupied=False,
                  allocated=[3, 4, 5, 7], reserved=6, repeated=6)


def allocation_observation(text, recorded):
    actual = json.loads(text)
    require(actual == recorded == ALLOCATION, 'TYPE_REGISTRY_ALLOCATION_ORACLE_CHANGED')
    return actual


def exporter_case_mapping(original, current, mapping):
    old = [c['id'] for c in original['cases']]
    new = [c['id'] for c in current['cases']]
    require(len(old) == len(set(old)) == 78 and len(new) == len(set(new)) == 91
            and mapping['originalNamedCases'] == old, 'TYPE_REGISTRY_EXPORTER_INVENTORY')
    migration = mapping['canonicalCaseMigration']
    require(migration['old'] == 'text-literal-escaped'
            and migration['current'] == 'text-quoted-literal-parses-exactly'
            and all((migration['current'] if name == migration['old'] else name) in new for name in old),
            'TYPE_REGISTRY_EXPORTER_CASE_OMITTED')
    require(all(c.get('passed') is True for c in current['cases']), 'TYPE_REGISTRY_EXPORTER_FAILED')
    return {'original': 78, 'unchanged': 77, 'explicitMigration': 1, 'current': 91}


def static_original_binding(root, plan, manifest, linked, hashes, context_contract):
    """Keep the original driver/oracle while versioning explicit compiler modules."""
    intake = PhaseIntake(root, root/'artifacts/verification/current/source-remaining/intake-contract.json')
    try:
        original = linked(plan['originalStaticContract'])
        original_path = plan['originalStaticContractInput']
        birth = linked(linked(context_contract['buildViews']['selfhost'])['actualBuildRecord'])
        production = plan['staticProductionDependencies']
        for name, digest in production.items():
            require(hashes.hash(root/name) == digest == birth['inputHashes'].get(str(root/name)),
                    'TYPE_REGISTRY_STATIC_DEPENDENCY_BIRTH')
        def pins(record):
            return {intake.store.relative(n): h for n, h in record['inputHashes'].items()
                    if any(n.replace('\\', '/').lower().startswith(p.rstrip('/').lower()+'/')
                           for p in intake.store.prefixes)}
        used = set()
        for item in manifest['records']:
            old = linked(plan['originalStaticRecords'][item['mode']])
            current = linked(item['record'])
            selected = linked(item['contract'])
            before, after = pins(old), pins(current)
            require(old['status'] == 'passed' and old['mode'] == item['mode']
                    and old['inputsStable'] is True and old['processesStopped'] is True
                    and old['completed'] == old['total'] == 1
                    and before.get(intake.store.relative(original_path)) == plan['originalStaticContract']['sha256'],
                    'TYPE_REGISTRY_ORIGINAL_STATIC_SCOPE')
            for record, contract, inputs in [(old, original, before), (current, selected, after)]:
                expected_managed_identity(record, contract, inputs, intake.store.relative)
            row = case_binding(original['cases'][0], selected['cases'][0], old, current, before, after,
                intake.store.relative, lambda n: hashes.hash(root/n), production=production)
            require(row['originalRecordedCaseBudgetSeconds'] == current['cases'][0]['wholeCaseBudgetSeconds'] == 180,
                    'TYPE_REGISTRY_STATIC_BUDGET_CHANGED')
            used.update(row['versionedProductionDependencies'])
        require(used == set(production), 'TYPE_REGISTRY_UNUSED_DEPENDENCY_PERMISSION')
        intake.store.finish()
    finally:
        intake.store.close()


def observe(plan_path, *, root=ROOT):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        p = (root / name).resolve()
        require(p.is_relative_to(root), 'TYPE_REGISTRY_REFERENCE_BOUNDARY')
        return p
    def linked(ref):
        p = local(ref['path'])
        require(hashes.hash(p) == ref['sha256'], 'TYPE_REGISTRY_REFERENCE_CHANGED')
        return read(p)
    def closed(ref):
        record = linked(ref)
        require(record['status'] == 'passed' and record['completed'] == record['total']
                and record['inputsStable'] is True and record['processesStopped'] is True,
                'TYPE_REGISTRY_RECORD_INCOMPLETE')
        from source_phase_context import authority
        for name, digest in record['inputHashes'].items():
            p = Path(name).resolve()
            if not p.is_file() and p.is_relative_to(root):
                p = authority.phase_input_file(root, name, digest)
            require(hashes.hash(p) == digest, 'TYPE_REGISTRY_INPUT_CHANGED')
        return record, list(closed_processes(record, local(ref['path']), hashes).values())
    plan_path = local(plan_path)
    hashes.hash(plan_path)
    plan = read(plan_path)
    context_contract = linked(plan['sourceContextContract'])
    context = source_context(local(plan['sourceContextContract']['path']), root=root)
    qualification = linked(plan['qualification'])
    scope = linked(qualification['originalScopeContract'])
    original = linked(scope['originalQualification'])
    require(scope['decisionIds'] == qualification['decisionIds'] == plan['decisionIds']
            and len(plan['decisionIds']) == 4 and scope['phaseCompletionCredit'] == 0
            and qualification['claimsGoalComplete'] is False,
            'TYPE_REGISTRY_ORIGINAL_SCOPE_CHANGED')
    require(scope['requiredFocusedObservations'] == dict(allocationManaged=1, registeredGraphManaged=1,
        staticManagedNative=2, nativeRegisteredGraphAndSelection=2, nativeStandaloneMissingRegistry=2)
        and original['focused']['completed'] == original['focused']['total'] == 8,
        'TYPE_REGISTRY_ORIGINAL_OBSERVATIONS_CHANGED')
    inventory = next(p['decisionInventory'] for p in linked(context_contract['sourceInventory'])['phaseProgress']
                     if p['phase'] == 'type-commit')
    decisions = [d for d in inventory['decisions'] if d['id'] in plan['decisionIds']]
    require([d['id'] for d in decisions] == plan['decisionIds'], 'TYPE_REGISTRY_DECISION_SCOPE')
    comparison = linked(qualification['currentSourceComparison'])
    reviewed = dict(comparison['sourceHashes'])
    for ref in plan.get('supplementalSourceComparisons', []):
        supplement = linked(ref)
        require(supplement['decisionIds'] == plan['decisionIds']
                and all(isinstance(supplement.get(k), str) and supplement[k].strip() for k in FIELDS),
                'TYPE_REGISTRY_SUPPLEMENTAL_REVIEW')
        for name, digest in supplement['sourceHashes'].items():
            require(name not in reviewed or reviewed[name] == digest, 'TYPE_REGISTRY_REVIEW_CONFLICT')
            reviewed[name] = digest
    required = {n for d in decisions for side in ('managed', 'selfhost') for n in d[side+'Sources']}
    require(required <= set(reviewed)
            and all(isinstance(comparison.get(k), str) and comparison[k].strip() for k in FIELDS),
            'TYPE_REGISTRY_SOURCE_REVIEW')
    for name, digest in reviewed.items():
        require(hashes.hash(local(name)) == digest, 'TYPE_REGISTRY_SOURCE_CHANGED')
    focused = linked(qualification['focused'])
    allocation, processes = closed(linked(focused['allocation'])['result'])
    runs = [p for p in processes if p['command'][-1] == 'type-allocation-vectors']
    require(len(runs) == 1 and all(p['exit'] == 0 for p in processes), 'TYPE_REGISTRY_ALLOCATION_PROCESS')
    allocation_observation(Path(runs[0]['stdoutPath']).read_text(encoding='utf-8-sig'), allocation['cases'][0]['actual'])
    registry = registry_observations(local(plan['registryQualification']['path']))
    registry_q = linked(plan['registryQualification'])
    require(registry['completed'] == registry['total'] == 3
            and all(registry_q[key] == focused['registry3'][other] for key, other in
                [('managedResult', 'managed'), ('sourceObserverBuild', 'producer'), ('nativeResult', 'native')]),
            'TYPE_REGISTRY_REGISTRY_SCOPE')
    static = linked(focused['static2'])
    require(observation_set(root, local(static['manifest']['path'])) == static and static['completed'] == 2,
            'TYPE_REGISTRY_STATIC_SCOPE')
    static_original_binding(root, plan, linked(static['manifest']), linked, hashes, context_contract)
    boundary, processes = closed(focused['boundary2'])
    contract = linked(focused['originalBoundaryContract'])
    old_boundary = linked(contract['originalRecord'])
    require(boundary['maximumCaseSeconds'] == contract['maximumCaseSeconds'] == 180
            and boundary['maximumAggregateSeconds'] == contract['maximumAggregateSeconds'] == 360
            and boundary['retryCount'] == 0 and len(processes) == len(contract['cases']) == 2,
            'TYPE_REGISTRY_BOUNDARY_BUDGET')
    emitter = linked(focused['registry3']['producer'])
    product = emitter['product']
    fixture = str(local('scripts/probes/codegen-prepared-registry/input.slg'))
    for process, case in zip(processes, contract['cases']):
        old_case = next(c for c in old_boundary['cases'] if c['id'] == case['id'])
        require(process['command'] == [product, case['mode'], str(local(case['stdlib'])),
                    'unused-cache', 'unused-staged', fixture]
                and process['exit'] == case['expectedExit']
                and Path(process['stdoutPath']).read_text(encoding='utf-8-sig').replace('\r\n', '\n') == case['stdout']
                and case['stdout'] == old_case['stdout'] and old_case['passed'] is True
                and not Path(process['stderrPath']).read_bytes(), 'TYPE_REGISTRY_BOUNDARY_ORACLE_CHANGED')
    library = linked(qualification['relatedLibraryAdmission'])
    require(library_observations(local(library['qualification']['path'])) == library
            and library['completed'] == 32, 'TYPE_REGISTRY_LIBRARY_SCOPE')
    policy_q = linked(plan['policyQualification'])
    require(qualification['relatedPolicy'] == policy_q['previousQualification']
            and policy_q['phaseCompletionCredit'] == 0, 'TYPE_REGISTRY_RELATED_POLICY_LINK')
    exporter, processes = closed(policy_q['sharedEvidence']['exporter']['reference'])
    require(all(p['exit'] == 0 for p in processes), 'TYPE_REGISTRY_EXPORTER_PROCESS')
    mapping = linked(plan['originalExporterMapping'])
    original_exporter = linked(mapping['originalRecord'])
    counts = exporter_case_mapping(original_exporter, exporter, mapping)
    tests = read(local(exporter['runtimeProbeContract']).parent/'policy-tests.json')
    require(tests['status'] == 'passed' and tests['completed'] == tests['total'] == 91
            and tests['cases'] == [c['id'] for c in exporter['cases']], 'TYPE_REGISTRY_EXPORTER_RAW_RESULT')
    runtime = linked(policy_q['runtimeAdmission'])
    require(observation_set(root, local(runtime['manifest']['path'])) == runtime
            and runtime['completed'] == 4, 'TYPE_REGISTRY_POLICY_RUNTIME_SCOPE')
    hashes.finish()
    return {'schemaVersion': 1, 'status': 'verified-four-original-registry-responsibilities-not-phase-admission',
        'decisionIds': plan['decisionIds'], 'completed': 4, 'total': 4, 'focusedObservations': 8,
        'registeredDefinitionsPerCompiler': registry['registeredDefinitionsPerCompiler'],
        'relatedLibraryObservations': 32, 'relatedExporter': counts, 'relatedPolicyRuntimeObservations': 4,
        'currentSourceContext': context['currentDecisionCoreSha256'],
        'plan': {'path': plan_path.relative_to(root).as_posix(), 'sha256': hashes.hash(plan_path)},
        'phaseCompletionCredit': 0, 'newCompilerInvocations': 0, 'claimsGoalComplete': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'TYPE_REGISTRY_OUTPUT_EXISTS')
    result = observe(args.plan)
    write_json_atomic(args.output, result)
    print(json.dumps(result))
