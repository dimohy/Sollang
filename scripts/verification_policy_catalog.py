"""Bind the six original policy catalogs to their shared current observations."""
import argparse
import hashlib
import json
from pathlib import Path

from source_phase_context import authority
from verification_focused_proof import closed_processes, observation_set
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require
from verification_phase_intake import PhaseIntake
from verification_policy_queries import query_projection
from verification_runtime_responsibilities import expected_managed_identity
from verification_source_responsibilities import observe as source_context
from verification_type_registry import observe as registry_responsibilities, static_original_binding

ROOT = Path(__file__).resolve().parent.parent


def observe_shared(plan_path, *, root=ROOT):
    """Reuse the admitted catalog bundle for the earlier shared-policy scope."""
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        path = (root/name).resolve()
        require(path.is_relative_to(root), 'SHARED_POLICY_REFERENCE_BOUNDARY')
        return path
    def linked(ref):
        path = local(ref['path'])
        require(hashes.hash(path) == ref['sha256'], 'SHARED_POLICY_REFERENCE_CHANGED')
        return read(path)
    plan_path = local(plan_path)
    hashes.hash(plan_path)
    plan = read(plan_path)
    catalog_plan = linked(plan['catalogPlan'])
    catalog = observe(local(plan['catalogPlan']['path']), root=root)
    require(catalog == linked(plan['catalogProof']), 'SHARED_POLICY_CATALOG_BUNDLE_CHANGED')
    qualification = linked(plan['qualification'])
    require(plan['decisionId'] == 'type-commit.compiled-shared-policy-projection-and-type-name-consumers'
            and any(d['phase'] == 'type-commit' and d['id'] == plan['decisionId'] for d in qualification['decisions'])
            and qualification['originalRequiredObservations'] == dict(completed=59, total=59,
                exporter57=57, runtimePrograms=2), 'SHARED_POLICY_ORIGINAL_SCOPE')
    admission = linked(qualification['sourceExporterAdmission'])
    decision = next(d['decision'] for d in admission['decisions'] if d['phase'] == 'type-commit')
    required = set(decision['managedSources']+decision['selfhostSources'])
    require(decision['id'] == plan['decisionId'] and required <= set(admission['sourceHashes']),
            'SHARED_POLICY_SOURCE_SCOPE')
    for name, digest in admission['sourceHashes'].items():
        require(hashes.hash(local(name)) == digest, 'SHARED_POLICY_SOURCE_CHANGED')
    comparison = linked(qualification['sourceComparison'])
    require(comparison['status'] == 'compared-before-slg-edit' and comparison['decisions'],
            'SHARED_POLICY_SOURCE_REVIEW')
    mapping = linked(admission['exporterMapping'])
    old_exporter = linked(plan['originalExporter'])
    current_q = linked(catalog_plan['qualification'])
    current_exporter = linked(current_q['sharedEvidence']['exporter']['reference'])
    before, after = [c['id'] for c in old_exporter['cases']], [c['id'] for c in current_exporter['cases']]
    require(len(before) == old_exporter['completed'] == old_exporter['total'] == 57
            and set(mapping['mapping']) == set(before) and set(mapping['mapping'].values()) <= set(after)
            and all(target == ('text-quoted-literal-parses-exactly' if source == 'text-literal-escaped'
                               else source) for source, target in mapping['mapping'].items()),
            'SHARED_POLICY_EXPORTER_SCOPE')
    runtime = linked(qualification['runtimeAdmission'])
    require(observation_set(root, local(runtime['manifest']['path'])) == runtime
            and runtime['completed'] == runtime['total'] == 2, 'SHARED_POLICY_RUNTIME_SCOPE')
    manifest = linked(runtime['manifest'])
    current_contract = linked(manifest['records'][0]['contract'])
    for item in manifest['records']:
        require(item['contract'] == catalog_plan['policyContract'], 'SHARED_POLICY_RUNTIME_CONTRACT')
    current_source = local(current_contract['cases'][0]['source'])
    hashes.hash(current_source)
    old = linked(plan['originalRuntimeRecord'])
    require(old['status'] == 'passed' and old['inputsStable'] is True and old['processesStopped'] is True,
            'SHARED_POLICY_ORIGINAL_RUNTIME')
    intake = PhaseIntake(root, root/'artifacts/verification/current/source-remaining/intake-contract.json')
    try:
        ref = plan['originalContract']
        contract, identity = intake.store.get(ref['logicalPath'], ref['sha256'])
        require(identity == ref, 'SHARED_POLICY_ORIGINAL_CONTRACT')
        name = contract['cases'][0]['source']
        old_inputs = {intake.store.relative(n): h for n, h in old['inputHashes'].items()
                      if any(n.replace('\\', '/').lower().startswith(p.rstrip('/').lower()+'/')
                             for p in intake.store.prefixes)}
        expected_managed_identity(old, contract, old_inputs, intake.store.relative)
        relative = intake.store.relative(name)
        require(relative.startswith(intake.store.retired+'/'), 'SHARED_POLICY_ARCHIVE_SCOPE')
        data = intake.store.archive.read(relative[len(intake.store.retired)+1:])
        require(hashlib.sha256(data).hexdigest().upper() == old_inputs[relative]
                and contract['cases'][0]['stdout'] == old['cases'][0]['runStdout'],
                'SHARED_POLICY_ORIGINAL_PROGRAM_CHANGED')
        queries = query_projection(data.decode('utf-8-sig'), current_source.read_text(encoding='utf-8-sig'),
            contract['cases'][0]['stdout'], current_contract['cases'][0]['stdout'],
            current_contract['currentOracleMigration'])
        coverage = linked(admission['queryCoverage'])
        require(queries['originalQueries'] == coverage['originalQueryCount'] == 544
                and queries['currentQueries'] == coverage['currentQueryCount'] == 1087
                and queries['valueChanges'] == coverage['valueChanges'], 'SHARED_POLICY_QUERY_COVERAGE')
        intake.store.finish()
        hashes.finish()
        return {'schemaVersion': 1, 'status': 'verified-original-shared-policy-responsibility-not-phase-admission',
            'decisionId': plan['decisionId'], 'completed': 1, 'total': 1, 'originalExporterCases': 57,
            'originalQueries': 544, 'currentQueries': 1087, 'runtimePrograms': 2,
            'queries': queries, 'otherPhaseCompletionCredit': 0, 'phaseCompletionCredit': 0,
            'plan': {'path': plan_path.relative_to(root).as_posix(), 'sha256': hashes.hash(plan_path)},
            'newCompilerInvocations': 0, 'claimsGoalComplete': False}
    finally:
        intake.store.close()


def paired_contract_records(manifest, contract):
    records = [r for r in manifest['records'] if r['contract'] == contract]
    require(len(records) == 2 and {r['mode'] for r in records} == {'managed', 'paired'},
            'POLICY_CATALOG_CONTRACT_PAIR_SCOPE')
    return records


def observe(plan_path, *, root=ROOT):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        p = (root / name).resolve()
        require(p.is_relative_to(root), 'POLICY_CATALOG_REFERENCE_BOUNDARY')
        return p
    def linked(ref):
        p = local(ref['path'])
        require(hashes.hash(p) == ref['sha256'], 'POLICY_CATALOG_REFERENCE_CHANGED')
        return read(p)
    def closed(ref):
        d = linked(ref)
        require(d['status'] == 'passed' and d['inputsStable'] is True and d['processesStopped'] is True
                and d['completed'] == d['total'], 'POLICY_CATALOG_RECORD_INCOMPLETE')
        for name, digest in d['inputHashes'].items():
            p = Path(name).resolve()
            if not p.is_file() and p.is_relative_to(root):
                p = authority.phase_input_file(root, name, digest)
            require(hashes.hash(p) == digest, 'POLICY_CATALOG_INPUT_CHANGED')
        processes = list(closed_processes(d, local(ref['path']), hashes).values())
        return d, processes
    plan_path = local(plan_path)
    hashes.hash(plan_path)
    plan = read(plan_path)
    require(plan['schemaVersion'] == 1 and plan['claimsGoalComplete'] is False, 'POLICY_CATALOG_PLAN')
    qualification = linked(plan['qualification'])
    require([d['id'] for d in qualification['decisions']] == plan['decisionIds']
            and len(plan['decisionIds']) == 6 and qualification['phaseCompletionCredit'] == 0,
            'POLICY_CATALOG_DECISION_SCOPE')
    context_plan = linked(plan['sourceContextContract'])
    context = source_context(local(plan['sourceContextContract']['path']), root=root)
    inventory = next(p['decisionInventory'] for p in linked(context_plan['sourceInventory'])['phaseProgress']
                     if p['phase'] == 'type-commit')
    decisions = [d for d in inventory['decisions'] if d['id'] in plan['decisionIds']]
    require(set(d['id'] for d in decisions) == set(plan['decisionIds']), 'POLICY_CATALOG_UNKNOWN_DECISION')
    comparison = linked(qualification['sourceComparison'])
    required = {n for d in decisions for side in ('managed', 'selfhost') for n in d[side+'Sources']}
    require(required <= set(comparison['sourceHashes']) and comparison['status'] == 'compared-before-slg-edit'
            and all(isinstance(s, str) and s.strip() for s in comparison['decisions']),
            'POLICY_CATALOG_SOURCE_REVIEW')
    for name, digest in comparison['sourceHashes'].items():
        require(hashes.hash(local(name)) == digest, 'POLICY_CATALOG_SOURCE_CHANGED')
    # The four registry responsibilities consume the identical shared exporter,
    # registered graph, library calls and runtime records. Do not rebuild them.
    registry = registry_responsibilities(local(plan['registryResponsibilitiesPlan']['path']), root=root)
    require(registry == linked(plan['registryResponsibilitiesProof']), 'POLICY_CATALOG_SHARED_BUNDLE_CHANGED')
    registry_plan = linked(plan['registryResponsibilitiesPlan'])
    require(registry_plan['policyQualification'] == plan['qualification'], 'POLICY_CATALOG_SHARED_QUALIFICATION')
    runtime_proof = linked(qualification['runtimeAdmission'])
    manifest = linked(runtime_proof['manifest'])
    require(observation_set(root, local(runtime_proof['manifest']['path'])) == runtime_proof,
            'POLICY_CATALOG_RUNTIME_OBSERVATIONS_CHANGED')
    for item in manifest['records']:
        side = 'managed' if item['mode'] == 'managed' else 'selfhost'
        view = linked(context_plan['buildViews'][side])
        birth = linked(view['actualBuildRecord'])
        compiler, primary = local(item['compiler']['path']), local(view['binary']['path'])
        raw = linked(item['record'])
        require((compiler == primary or (side == 'managed' and compiler == primary.with_suffix('.exe')))
                and hashes.hash(compiler) == item['compiler']['sha256']
                    == birth['generatedOutputHashes'].get(str(compiler))
                and raw['inputHashes'].get(str(compiler)) == item['compiler']['sha256'],
                'POLICY_CATALOG_CURRENT_COMPILER_BIRTH')
    storage_items = paired_contract_records(manifest, plan['storageContract'])
    original_storage_q = linked(plan['originalStorageQualification'])
    require(original_storage_q['completed'] == original_storage_q['total'] == 3
            and original_storage_q['claimsGoalComplete'] is False, 'POLICY_CATALOG_STORAGE_ORIGINAL_SCOPE')
    static_original_binding(root, plan['storageOriginalBinding'], {'records': storage_items},
                            linked, hashes, context_plan)
    policy_items = paired_contract_records(manifest, plan['policyContract'])
    current_contract = linked(policy_items[0]['contract'])
    require(all(r['contract'] == policy_items[0]['contract'] for r in policy_items),
            'POLICY_CATALOG_RUNTIME_CONTRACT_CHANGED')
    current_source = local(current_contract['cases'][0]['source'])
    current_source_bytes = current_source.read_bytes()
    current_source_hash = hashes.hash(current_source)
    for item in policy_items:
        raw = linked(item['record'])
        require(raw['inputHashes'].get(str(current_source)) == current_source_hash,
                'POLICY_CATALOG_RUNTIME_SOURCE_CHANGED')
    migration = current_contract['currentOracleMigration']
    compiled_oracle = linked(migration['canonicalCurrentCompiledOracle'])
    lines = compiled_oracle['cases'][0]['stdout'].splitlines()
    require(lines.count(migration['label']) == 1
            and lines[lines.index(migration['label'])+1] == migration['after']
            and migration['migrationNotClaimedAsOriginalByteOraclePass'] is True,
            'POLICY_CATALOG_MIGRATION_AUTHORITY')
    mappings = linked(qualification['exporterMapping'])
    coverage = linked(qualification['runtimeQueryCoverage'])
    current_exporter = linked(qualification['sharedEvidence']['exporter']['reference'])
    intake = PhaseIntake(root, root/'artifacts/verification/current/source-remaining/intake-contract.json')
    try:
        def original_bytes(name, digest):
            relative = intake.store.relative(name)
            require(relative.startswith(intake.store.retired+'/'), 'POLICY_CATALOG_ARCHIVE_SCOPE')
            data = intake.store.archive.read(relative[len(intake.store.retired)+1:])
            require(hashlib.sha256(data).hexdigest().upper() == digest, 'POLICY_CATALOG_ORIGINAL_SOURCE_CHANGED')
            return data
        query_groups = []
        for group in plan['originalCatalogs']:
            original_q = linked(group['qualification'])
            old = linked(group['runtimeRecord'])
            contract = linked(group['runtimeContract'])
            require(original_q['claimsGoalComplete'] is False and old['status'] == 'passed'
                    and old['inputsStable'] is True and old['processesStopped'] is True
                    and old['completed'] == old['total'] == 1, 'POLICY_CATALOG_ORIGINAL_RUNTIME')
            old_inputs = {intake.store.relative(n): digest for n, digest in old['inputHashes'].items()
                          if any(n.replace('\\', '/').lower().startswith(p.rstrip('/').lower()+'/')
                                 for p in intake.store.prefixes)}
            expected_managed_identity(old, contract, old_inputs, intake.store.relative)
            source_name = contract['cases'][0]['source']
            data = original_bytes(source_name, old_inputs[intake.store.relative(source_name)])
            require(old['cases'][0]['runStdout'] == contract['cases'][0]['stdout'],
                    'POLICY_CATALOG_ORIGINAL_OUTPUT_CHANGED')
            result = query_projection(data.decode('utf-8-sig'), current_source_bytes.decode('utf-8-sig'),
                contract['cases'][0]['stdout'], current_contract['cases'][0]['stdout'], migration)
            expected = next(g for g in coverage['groups'] if g['original'] == group['name'])
            require(all(result[k] == expected[k] for k in ('originalQueries', 'currentQueries', 'missing',
                        'queryChanges', 'valueChanges'))
                    and result['originalQueries'] == original_q['labelledRuntimeObservations'],
                    'POLICY_CATALOG_ORIGINAL_QUERY_COVERAGE')
            old_exporter = linked(group['exporter'])
            mapping = next(m for m in mappings if m['original'] == group['name'])
            before = [c['id'] for c in old_exporter['cases']]
            after = [c['id'] for c in current_exporter['cases']]
            require(old_exporter['status'] == 'passed'
                    and len(before) == old_exporter['completed'] == old_exporter['total'] == mapping['originalCases']
                    and set(mapping['mapping']) == set(before)
                    and set(mapping['mapping'].values()) <= set(after)
                    and all(target == ('text-quoted-literal-parses-exactly' if source == 'text-literal-escaped'
                                      else source) for source, target in mapping['mapping'].items()),
                    'POLICY_CATALOG_EXPORTER_MAPPING_CHANGED')
            query_groups.append({'original': group['name'], **result})
        require(len(query_groups) == 5, 'POLICY_CATALOG_ORIGINAL_GROUP_OMITTED')
        capture, processes = closed(qualification['sharedEvidence']['sourceStorageCapture']['reference'])
        old_capture = linked(plan['originalStorageCapture'])
        require(capture['cases'] == old_capture['cases'] and len(capture['cases']) == 1,
                'POLICY_CATALOG_STORAGE_CAPTURE_CHANGED')
        runs = [p for p in processes if p['exit'] == 0 and Path(p['stdoutPath']).read_text(
                encoding='utf-8-sig').replace('\r\n', '\n') == capture['cases'][0]['stdout']]
        require(len(runs) == 1, 'POLICY_CATALOG_STORAGE_CAPTURE_STREAM')
        formatting, processes = closed(qualification['sharedEvidence']['format']['reference'])
        old_format = linked(plan['originalFormatControls'])
        require([p['exit'] for p in processes] == [1, 0, 1]
                and formatting['codegenInvoked'] is False
                and [p['command'][1:3] for p in processes[:2]] == [['format', '--check']]*2,
                'POLICY_CATALOG_FORMAT_SCOPE_CHANGED')
        for before, after in zip(old_format['processes'], processes[:2]):
            old_source = before['command'][-1]
            old_digest = old_format['inputHashes'][old_source]
            require(hashes.hash(local(after['command'][-1])) == old_digest,
                    'POLICY_CATALOG_FORMAT_SOURCE_CHANGED')
        inner = read(local(formatting['enumInnerResult']))
        hashes.hash(local(formatting['enumInnerResult']))
        require(inner['status'] == 'failed' and inner['completed'] == 0
                and not any('build' in p.get('command', []) for p in inner.get('processes', [])),
                'POLICY_CATALOG_FORMAT_LATE_FAILURE')
        intake.store.finish()
        hashes.finish()
        return {'schemaVersion': 1, 'status': 'verified-six-original-policy-catalog-responsibilities-not-phase-admission',
            'decisionIds': plan['decisionIds'], 'completed': 6, 'total': 6, 'originalQueryGroups': query_groups,
            'uniqueCurrentQueries': 1087, 'runtimePrograms': 2, 'exporterTests': 91,
            'storageCapture': 1, 'formatControls': 3, 'currentSourceContext': context['currentDecisionCoreSha256'],
            'plan': {'path': plan_path.relative_to(root).as_posix(), 'sha256': hashes.hash(plan_path)},
            'phaseCompletionCredit': 0, 'newCompilerInvocations': 0, 'claimsGoalComplete': False}
    finally:
        intake.store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--shared', action='store_true')
    args = parser.parse_args()
    require(not args.output.exists(), 'POLICY_CATALOG_OUTPUT_EXISTS')
    result = observe_shared(args.plan) if args.shared else observe(args.plan)
    write_json_atomic(args.output, result)
    print(json.dumps(result))
