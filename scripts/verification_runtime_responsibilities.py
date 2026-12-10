"""Bind immutable simple original programs to current paired observations.

Compiler version metadata is checked against each execution's own DLL input.
It is not a behavior oracle. Program bytes, static oracles, source order,
declared profiles and observed build arguments remain independent checks.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path

from source_phase_context import source_sets
from verification_focused_proof import observation_set
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require
from verification_original_projection import METADATA, PROFILES
from verification_phase_intake import PhaseIntake
from verification_source_responsibilities import FIELDS, SOURCE_ONLY_TYPE_IDS, observe as source_context

ROOT = Path(__file__).resolve().parent.parent
CASE_FIELDS = frozenset(('id', 'source', 'additionalSources', 'exit', 'stderr', 'stdout',
    'arguments', 'runStderr', 'expectedRuntimeExit', 'requireNoLlvm', 'expectedRawStdout', 'expectedAllocations',
    'warnings', 'expectedBuildExit'))


def observation_links(plan, qualification, manifest, linked):
    parts = plan.get('currentObservationParts')
    if parts is None:
        require(qualification['focused']['admission'] == plan['currentObservationProof'],
                'RUNTIME_RESPONSIBILITY_QUALIFICATION_LINK')
        return
    require(isinstance(parts, list) and len(parts) == 2
            and {p['qualificationField'] for p in parts}
                == {'focused.managedAdmission', 'focused.nativeAdmission'},
            'RUNTIME_RESPONSIBILITY_OBSERVATION_PART_SCOPE')
    records = []
    for part in parts:
        field = part['qualificationField'].split('.')[1]
        require(qualification['focused'][field] == part['proof'],
                'RUNTIME_RESPONSIBILITY_QUALIFICATION_LINK')
        proof = linked(part['proof'])
        require(proof['manifest'] == part['manifest'], 'RUNTIME_RESPONSIBILITY_MANIFEST_CHANGED')
        records.extend(linked(part['manifest'])['records'])
    require(manifest['records'] == records, 'RUNTIME_RESPONSIBILITY_OBSERVATION_PART_UNION')


def original_record_links(plan, qualification):
    fields = plan.get('originalRecordFields', {'managed': 'managed', 'paired': 'native'})
    require(set(fields) == set(plan['originalRecords']) == {'managed', 'paired'}
            and len(set(fields.values())) == 2,
            'RUNTIME_RESPONSIBILITY_ORIGINAL_PAIR_SCOPE')
    for mode, field in fields.items():
        value = qualification.get(field)
        reference = plan['originalRecords'][mode]
        require(value == reference or (isinstance(value, str) and value == reference['path']),
                'RUNTIME_RESPONSIBILITY_ORIGINAL_PAIR_SCOPE')


def expected_managed_identity(record, contract, inputs, normalize):
    dll = Path(record['managedCompiler']).with_suffix('.dll')
    digest = record.get('managedCompilerDllSha256')
    require(isinstance(digest, str) and inputs.get(normalize(dll)) == digest,
            'RUNTIME_RESPONSIBILITY_EXPECTED_COMPILER_IDENTITY')
    if contract.get('expectedManagedDllSha256') is not None:
        require(contract['expectedManagedDllSha256'] == digest,
                'RUNTIME_RESPONSIBILITY_EXPECTED_COMPILER_IDENTITY')
    return digest


def production_source(name):
    return name.endswith('.slg') and (name.startswith('selfhost/')
        or name == 'syntax/generated/sollang_grammar.slg')


def additional_bindings(before, after, old_pins, new_pins, normalize, live_hash, production):
    old_names, new_names = [normalize(p) for p in before], [normalize(p) for p in after]
    changed = []
    if production is None:
        require(len(before) == len(after), 'RUNTIME_RESPONSIBILITY_SOURCE_ORDER_CHANGED')
        pairs = zip(before, after)
    else:
        require(len(old_names) == len(set(old_names)) and len(new_names) == len(set(new_names))
                and set(old_names).issubset(new_names)
                and [n for n in new_names if n in old_names] == old_names,
                'RUNTIME_RESPONSIBILITY_PRODUCTION_SOURCE_ORDER_CHANGED')
        pairs = [(before[old_names.index(n)] if n in old_names else None, path)
                 for n, path in zip(new_names, after)]
    for original, selected in pairs:
        name = normalize(selected)
        current_hash = live_hash(selected)
        require(new_pins.get(name) == current_hash, 'RUNTIME_RESPONSIBILITY_SOURCE_CHANGED')
        original_hash = old_pins.get(normalize(original)) if original is not None else None
        require(original is None or isinstance(original_hash, str), 'RUNTIME_RESPONSIBILITY_SOURCE_CHANGED')
        if production is None:
            require(original_hash == current_hash, 'RUNTIME_RESPONSIBILITY_SOURCE_CHANGED')
        if original_hash == current_hash:
            continue
        require(production is not None and production_source(name) and production.get(name) == current_hash,
                'RUNTIME_RESPONSIBILITY_UNREVIEWED_PRODUCTION_SOURCE_CHANGE')
        require(original is None or normalize(original) == name,
                'RUNTIME_RESPONSIBILITY_PRODUCTION_SOURCE_RENAMED')
        changed.append(name)
    return changed


def case_binding(old_case, new_case, old, current, old_pins, new_pins, normalize, live_hash, *,
                 production=None, llvm_projection=None):
    require(set(old_case).issubset(CASE_FIELDS) and set(new_case).issubset(CASE_FIELDS),
            'RUNTIME_RESPONSIBILITY_UNKNOWN_CASE_ORACLE')
    for case in (old_case, new_case):
        build_exit = case.get('exit', case.get('expectedBuildExit'))
        require(type(build_exit) is int and case.get('expectedBuildExit', build_exit) == build_exit,
                'RUNTIME_RESPONSIBILITY_CONFLICTING_COMPILE_ORACLE')
        if 'warnings' in case:
            require(type(case['warnings']) is int and case['warnings'] >= 0
                    and case['warnings'] == sum(line.startswith('warning ') for line in case['stderr'].splitlines()),
                    'RUNTIME_RESPONSIBILITY_WARNING_ORACLE_CONFLICT')
    excluded = {'source', 'additionalSources'}
    require({k: v for k, v in old_case.items() if k not in excluded}
            == {k: v for k, v in new_case.items() if k not in excluded},
            'RUNTIME_RESPONSIBILITY_STATIC_ORACLE_CHANGED')
    sources = [old_case['source'], *old_case.get('additionalSources', [])]
    selected = [new_case['source'], *new_case.get('additionalSources', [])]
    for before, after in ((old_case['source'], new_case['source']),):
        digest = old_pins.get(normalize(before))
        require(isinstance(digest, str) and live_hash(after) == digest
                and new_pins.get(normalize(after)) == digest, 'RUNTIME_RESPONSIBILITY_SOURCE_CHANGED')
    versioned = additional_bindings(old_case.get('additionalSources', []), new_case.get('additionalSources', []),
        old_pins, new_pins, normalize, live_hash, production)
    def build(record, case, paths):
        matches = []
        for process in record['processes']:
            command = process['command']
            if 'build' not in command or '-o' not in command:
                continue
            output = Path(command[command.index('-o') + 1])
            if output.parent.name != case['id']:
                continue
            actual = command[command.index('build') + 1:command.index('-o')]
            if [normalize(p) for p in actual] == [normalize(p) for p in paths]:
                matches.append(process)
        require(len(matches) == 1, 'RUNTIME_RESPONSIBILITY_BUILD_PROCESS_SCOPE')
        process = matches[0]
        require(process.get('exit') == case.get('exit', case.get('expectedBuildExit'))
                and process.get('shutdownConfirmed') is True
                and process.get('naturalShutdownObservation', {}).get('outcome') == 'drained',
                'RUNTIME_RESPONSIBILITY_ORIGINAL_PROCESS_NOT_CLOSED')
        command = process['command']
        def option(flag):
            return command[command.index(flag) + 1] if flag in command else None
        return process, {'optimizationArguments': [a for a in command if a in ('-O0', '-O1', '-O2', '-O3')],
            'jobsArgument': option('--jobs'), 'targetArgument': option('--target'),
            'llvmArgument': normalize(option('--llvm')) if option('--llvm') else None,
            'stdlibArgument': normalize(option('--stdlib')) if option('--stdlib') else None}
    old_build, old_profile = build(old, old_case, sources)
    _, new_profile = build(current, new_case, selected)
    comparable = dict(old_profile)
    projected_tool = None
    if old_profile['llvmArgument'] != new_profile['llvmArgument'] and llvm_projection is not None:
        name, digest = llvm_projection['path'], llvm_projection['sha256']
        tool_name = normalize(name)
        require(old_profile['llvmArgument'] is None and new_profile['llvmArgument'] is not None
                and tool_name == new_profile['llvmArgument'].rstrip('/')+'/bin/clang.exe'
                and old_pins.get(tool_name) == new_pins.get(tool_name) == live_hash(name) == digest,
                'RUNTIME_RESPONSIBILITY_LLVM_PATH_PROJECTION_NOT_SAME_TOOL')
        comparable['llvmArgument'] = new_profile['llvmArgument']
        projected_tool = llvm_projection
    require(comparable == new_profile, 'RUNTIME_RESPONSIBILITY_OBSERVED_BUILD_PROFILE_CHANGED')
    old_rows = [row for row in old['cases'] if row['id'] == old_case['id']]
    require(len(old_rows) == 1, 'RUNTIME_RESPONSIBILITY_ORIGINAL_CASE_SCOPE')
    row = old_rows[0]
    require(row.get('status') == 'passed' and row.get('passed') is True
            and row.get('buildExit') == old_case.get('exit', old_case.get('expectedBuildExit'))
            and row.get('buildStderr') == old_case['stderr'],
            'RUNTIME_RESPONSIBILITY_ORIGINAL_COMPILE_ORACLE')
    if old_case.get('exit', old_case.get('expectedBuildExit')) == 0:
        require(row.get('runExit') == old_case.get('expectedRuntimeExit', 0)
                and row.get('runStdout') == old_case['stdout']
                and row.get('runStderr') == old_case.get('runStderr', ''),
                'RUNTIME_RESPONSIBILITY_ORIGINAL_RUNTIME_ORACLE')
    start, end = (datetime.fromisoformat(old_build[k]) for k in ('startedAtUtc', 'finishedAtUtc'))
    require(start.tzinfo is not None and end.tzinfo is not None and start <= end,
            'RUNTIME_RESPONSIBILITY_ORIGINAL_PROCESS_TIME')
    result = {'id': old_case['id'], 'status': 'verified-original-program-and-oracle-binding',
        'sourceHashes': [old_pins[normalize(p)] for p in sources], 'observedBuildProfile': old_profile,
        'versionedProductionDependencies': versioned,
        'originalRecordedCaseBudgetSeconds': row.get('wholeCaseBudgetSeconds')}
    if projected_tool is not None:
        result['explicitLlvmPathBoundToOriginalToolInput'] = projected_tool
    return result


def observe(plan_path, *, root=ROOT):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        path = (root / name).resolve()
        require(path.is_relative_to(root), 'RUNTIME_RESPONSIBILITY_REFERENCE_BOUNDARY')
        return path
    def linked(reference):
        path = local(reference['path'])
        require(hashes.hash(path) == reference['sha256'].upper(), 'RUNTIME_RESPONSIBILITY_REFERENCE_CHANGED')
        return read(path)
    plan_path = local(plan_path)
    hashes.hash(plan_path)
    plan = read(plan_path)
    require(plan.get('schemaVersion') == 1 and plan.get('phase') == 'type-commit'
            and plan.get('claimsGoalComplete') is False, 'RUNTIME_RESPONSIBILITY_PLAN')
    context_contract = linked(plan['sourceContextContract'])
    context = source_context(local(plan['sourceContextContract']['path']), root=root)
    inventory = next(p['decisionInventory'] for p in linked(context_contract['sourceInventory'])['phaseProgress']
                     if p['phase'] == 'type-commit')
    decision = next(d for d in inventory['decisions'] if d['id'] == plan['decisionId'])
    require(decision['id'] not in SOURCE_ONLY_TYPE_IDS, 'RUNTIME_RESPONSIBILITY_SOURCE_ONLY_DUPLICATE')
    _, sources = source_sets(root, 'type-commit', inventory)
    combined = sources['managed'] | sources['selfhost']
    current_qualification = linked(plan['currentQualification'])
    original_qualification = linked(plan['originalQualification'])
    declared = current_qualification.get('decisionIds', [current_qualification.get('decisionId')])
    require(current_qualification['originalQualification'] == plan['originalQualification']
            and plan['decisionId'] in declared
            and current_qualification['currentSourceComparison'] == plan['currentSourceComparison']
            and current_qualification.get('claimsGoalComplete') is False
            and current_qualification.get('phaseCompletionCredit') == 0
            and original_qualification.get('status') == 'passed'
            and original_qualification.get('claimsGoalComplete') is False,
            'RUNTIME_RESPONSIBILITY_QUALIFICATION_LINK')
    comparison = linked(plan['currentSourceComparison'])
    required = set(decision['managedSources']) | set(decision['selfhostSources'])
    model = plan.get('sourceComparisonModel', 'four-field-source-review')
    if model == 'four-field-source-review':
        review_complete = all(isinstance(comparison.get(k), str) and comparison[k].strip() for k in FIELDS)
    elif model == 'canonical-role-with-recorded-delta':
        review_complete = (all(isinstance(decision.get(k), str) and decision[k].strip() for k in FIELDS)
            and comparison.get('status') == 'compared-before-slg-edit'
            and bool(comparison.get('currentDelta')) and bool(comparison.get('sourceIntake'))
            and bool(comparison.get('originalComparison')))
        for field in ('currentDelta', 'sourceIntake', 'originalComparison'):
            reference = comparison[field]
            require(hashes.hash(local(reference['path'])) == reference['sha256'],
                    'RUNTIME_RESPONSIBILITY_SOURCE_REVIEW_LINEAGE_CHANGED')
    elif model == 'provider-map-with-boundary-review':
        review_complete = (all(isinstance(decision.get(k), str) and decision[k].strip() for k in FIELDS)
            and comparison.get('status') == 'compared-before-slg-edit'
            and all(isinstance(comparison.get(k), str) and comparison[k].strip()
                    for k in ('managed', 'selfhost', 'currentBoundaryReview'))
            and comparison.get('changedDirectProvider') in required
            and bool(comparison.get('currentInspectedRanges')))
        reference = comparison['previousSourceComparison']
        require(hashes.hash(local(reference['path'])) == reference['sha256'],
                'RUNTIME_RESPONSIBILITY_SOURCE_REVIEW_LINEAGE_CHANGED')
    else:
        raise ValueError('RUNTIME_RESPONSIBILITY_UNKNOWN_SOURCE_COMPARISON_MODEL')
    reviewed_hashes = dict(comparison['sourceHashes'])
    for reference in plan.get('supplementalSourceComparisons', []):
        supplement = linked(reference)
        require(supplement.get('decisionId') == plan['decisionId']
                and supplement.get('claimsGoalComplete') is False
                and supplement.get('phaseCompletionCredit') == 0
                and all(isinstance(supplement.get(k), str) and supplement[k].strip() for k in FIELDS)
                and bool(supplement.get('sourceHashes')),
                'RUNTIME_RESPONSIBILITY_SUPPLEMENTAL_SOURCE_REVIEW')
        for name, digest in supplement['sourceHashes'].items():
            require(name in required and (name not in reviewed_hashes or reviewed_hashes[name] == digest),
                    'RUNTIME_RESPONSIBILITY_SUPPLEMENTAL_SOURCE_SCOPE')
            reviewed_hashes[name] = digest
    require(required.issubset(reviewed_hashes)
            and all(combined.get(name) == digest for name, digest in reviewed_hashes.items())
            and review_complete,
            'RUNTIME_RESPONSIBILITY_CURRENT_SOURCE_COMPARISON')
    saved = linked(plan['currentObservationProof'])
    require(saved['manifest'] == plan['currentObservationManifest'], 'RUNTIME_RESPONSIBILITY_MANIFEST_CHANGED')
    manifest = linked(plan['currentObservationManifest'])
    observation_links(plan, current_qualification, manifest, linked)
    require(observation_set(root, local(plan['currentObservationManifest']['path'])) == saved,
            'RUNTIME_RESPONSIBILITY_CURRENT_OBSERVATIONS_CHANGED')
    current_contract = linked(plan['currentContract'])
    if plan['reviewedProfileAuthority']['field'] in (
            'focused.originalO0Jobs1And180SecondsPreserved',
            'focused.originalSourcesOraclesO0Jobs1And180SecondCasesPreserved'):
        require(current_contract.get('harnessBuildOptimization') == '-O0'
                and current_contract.get('harnessBuildJobs') == 1,
                'RUNTIME_RESPONSIBILITY_REVIEWED_PROFILE_CONFLICT')
    original_record_links(plan, original_qualification)
    required_budget = plan['requiredCurrentCaseBudgetSeconds']
    authority = plan['reviewedProfileAuthority']
    profile_fields = ('focused.originalDefaultO1AndWorkersAnd180SecondsPreserved',
                      'focused.originalO0Jobs1And180SecondsPreserved',
                      'focused.originalSourcesOraclesO0Jobs1And180SecondCasesPreserved')
    require(required_budget == 180 and authority['qualification'] == plan['currentQualification']
            and authority['field'] in profile_fields
            and authority['value'] is True
            and current_qualification['focused'][authority['field'].split('.')[1]] is True,
            'RUNTIME_RESPONSIBILITY_REQUIRED_PROFILE_AUTHORITY')
    archive = PhaseIntake(root, root/'artifacts/verification/current/source-remaining/intake-contract.json')
    try:
        reference = plan['originalContract']
        old_contract, identity = archive.store.get(reference.get('logicalPath', reference.get('path')), reference['sha256'])
        require(identity == reference, 'RUNTIME_RESPONSIBILITY_ORIGINAL_CONTRACT_CHANGED')
        profile_fields = set(PROFILES) - {'expectedManagedDllSha256'}
        require(all(old_contract.get(k) == current_contract.get(k) for k in profile_fields),
                'RUNTIME_RESPONSIBILITY_DECLARED_PROFILE_CHANGED')
        changed = {k for k in set(old_contract) | set(current_contract) if old_contract.get(k) != current_contract.get(k)}
        require(changed <= METADATA | {'scope', 'cases', 'formatCheckSources', 'runtimeInputFiles', 'expectedManagedDllSha256'},
                'RUNTIME_RESPONSIBILITY_UNKNOWN_CONTRACT_CHANGE')
        require([c['id'] for c in old_contract['cases']] == [c['id'] for c in current_contract['cases']],
                'RUNTIME_RESPONSIBILITY_COMPLETE_CASE_SET')
        def pins(record):
            values = {}
            for name, digest in record['inputHashes'].items():
                normalized = name.replace('\\', '/')
                if not any(normalized.lower().startswith(p.rstrip('/').lower() + '/') for p in archive.store.prefixes):
                    continue
                key = archive.store.relative(name)
                require(key not in values or values[key] == digest.upper(), 'RUNTIME_RESPONSIBILITY_ALIAS_CONFLICT')
                values[key] = digest.upper()
            return values
        rows, used_production = [], set()
        production_plan = plan.get('productionDependencyProjection')
        production = None
        if production_plan is not None:
            require(production_plan.get('kind') == 'current-compiler-production-dependency-closure'
                    and isinstance(production_plan.get('sourceHashes'), dict)
                    and bool(production_plan['sourceHashes']), 'RUNTIME_RESPONSIBILITY_PRODUCTION_MODEL')
            view = linked(context_contract['buildViews']['selfhost'])
            birth = linked(view['actualBuildRecord'])
            production = production_plan['sourceHashes']
            for name, digest in production.items():
                require(production_source(name) and hashes.hash(local(name)) == digest
                        == birth['inputHashes'].get(str(local(name))),
                        'RUNTIME_RESPONSIBILITY_PRODUCTION_NOT_IN_CURRENT_COMPILER_BIRTH')
        for mode in ('managed', 'paired'):
            old = linked(plan['originalRecords'][mode])
            require(old.get('status') == 'passed' and old.get('mode') == mode
                    and old.get('inputsStable') is True and old.get('processesStopped') is True
                    and type(old.get('completed')) is int and old['completed'] == old['total'] == len(old_contract['cases'])
                    and [c['id'] for c in old['cases']] == [c['id'] for c in old_contract['cases']],
                    'RUNTIME_RESPONSIBILITY_ORIGINAL_EXECUTION_SCOPE')
            matches = [item for item in manifest['records'] if item['mode'] == mode]
            require(len(matches) == 1 and matches[0]['contract'] == plan['currentContract'],
                    'RUNTIME_RESPONSIBILITY_CURRENT_PAIR_SCOPE')
            item = matches[0]
            require(item.get('caseIds', [c['id'] for c in current_contract['cases']])
                    == [c['id'] for c in old_contract['cases']],
                    'RUNTIME_RESPONSIBILITY_CURRENT_SELECTION_INCOMPLETE')
            current = linked(item['record'])
            side = 'managed' if mode == 'managed' else 'selfhost'
            view = linked(context_contract['buildViews'][side])
            birth = linked(view['actualBuildRecord'])
            compiler = local(item['compiler']['path'])
            primary = local(view['binary']['path'])
            require(compiler == primary or (side == 'managed' and compiler == primary.with_suffix('.exe')),
                    'RUNTIME_RESPONSIBILITY_CURRENT_COMPILER_SELECTION')
            require(hashes.hash(compiler) == item['compiler']['sha256']
                    == birth['generatedOutputHashes'].get(str(compiler)),
                    'RUNTIME_RESPONSIBILITY_CURRENT_COMPILER_BIRTH')
            managed_view = linked(context_contract['buildViews']['managed'])
            managed_birth = linked(managed_view['actualBuildRecord'])
            managed_dll = local(current['managedCompiler']).with_suffix('.dll')
            require(hashes.hash(managed_dll) == current['managedCompilerDllSha256']
                    == managed_birth['generatedOutputHashes'].get(str(managed_dll)),
                    'RUNTIME_RESPONSIBILITY_CURRENT_MANAGED_BIRTH')
            old_pins, current_pins = pins(old), pins(current)
            normalize = archive.store.relative
            require(old_pins.get(normalize(reference.get('logicalPath', reference.get('path')))) == reference['sha256'],
                    'RUNTIME_RESPONSIBILITY_ORIGINAL_CONTRACT_INPUT')
            for record, contract, inputs in ((old, old_contract, old_pins), (current, current_contract, current_pins)):
                expected_managed_identity(record, contract, inputs, normalize)
            for field in ('formatCheckSources', 'runtimeInputFiles'):
                before = [old_pins.get(normalize(name)) for name in old_contract.get(field, [])]
                after = [hashes.hash(local(name)) for name in current_contract.get(field, [])]
                require(None not in before and before == after, 'RUNTIME_RESPONSIBILITY_DEPENDENCY_SCOPE_CHANGED')
            for before, after in zip(old_contract['cases'], current_contract['cases']):
                binding = case_binding(before, after, old, current, old_pins, current_pins,
                                       normalize, lambda name: hashes.hash(local(name)), production=production)
                used_production.update(binding['versionedProductionDependencies'])
                current_row = next(r for r in current['cases'] if r['id'] == after['id'])
                require(current_row['wholeCaseBudgetSeconds'] == required_budget
                        and binding['originalRecordedCaseBudgetSeconds'] in (None, required_budget),
                        'RUNTIME_RESPONSIBILITY_CASE_BUDGET_CHANGED')
                rows.append({'mode': mode, **binding})
        require(used_production == set(production or {}), 'RUNTIME_RESPONSIBILITY_UNUSED_PRODUCTION_PERMISSION')
        archive.store.finish()
        hashes.finish()
        return {'schemaVersion': 1, 'status': 'verified-original-runtime-responsibility-not-phase-admission',
            'phase': 'type-commit', 'decisionId': plan['decisionId'], 'completed': 1, 'total': 1,
            'pairedObservations': len(rows), 'rows': rows, 'sourceContext': context['currentDecisionCoreSha256'],
            'currentRequiredCaseBudgetSeconds': required_budget, 'profileAuthority': authority,
            'compilerIdentityRotation': {'originalExpectedManagedDllSha256': old_contract['expectedManagedDllSha256'],
                                        'currentExpectedManagedDllSha256': current_contract['expectedManagedDllSha256']},
            'originalBudgetEvidenceMeaning': 'Missing legacy numeric case-budget fields remain unrecorded. The reviewed original profile supplies180; current raw records and the existing consumer enforce180.',
            'plan': {'path': plan_path.relative_to(root).as_posix(), 'sha256': hashes.hash(plan_path)},
            'scopeAdmissionCredit': 1, 'phaseCompletionCredit': 0, 'newCompilerInvocations': 0,
            'newRuntimeExecutions': 0, 'claimsGoalComplete': False}
    finally:
        archive.store.close()


def observe_callback(plan_path, *, root=ROOT):
    """Read explicit per-case historical provenance, including failed parents.

    A passed subcase can bind program/oracle provenance without promoting its
    failed parent batch. Only the current complete paired execution is credited.
    """
    from verification_focused_proof import closed_processes
    from source_phase_context import authority
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        path = (root/name).resolve()
        require(path.is_relative_to(root), 'CALLBACK_REFERENCE_BOUNDARY')
        return path
    def linked(ref):
        path = local(ref['path'])
        require(hashes.hash(path) == ref['sha256'], 'CALLBACK_REFERENCE_CHANGED')
        return read(path)
    plan_path = local(plan_path)
    hashes.hash(plan_path)
    plan = read(plan_path)
    require(plan['decisionId'] == 'type-commit.declared-callback-result-specialization'
            and plan['claimsGoalComplete'] is False, 'CALLBACK_PLAN_SCOPE')
    context_contract = linked(plan['sourceContextContract'])
    context = source_context(local(plan['sourceContextContract']['path']), root=root)
    current_q = linked(plan['currentQualification'])
    intake = linked(current_q['originalScope'])
    original_q = linked(intake['originalQualification'])
    contract = linked(intake['contract'])
    require(current_q['decisionId'] == plan['decisionId'] and current_q['claimsGoalComplete'] is False
            and original_q['pairedCasesComplete'] == original_q['pairedCasesTotal'] == intake['cases'] == 12
            and original_q['canonicalContract'] == intake['contract']['path']
            and [c['id'] for c in original_q['cases']] == [c['id'] for c in contract['cases']],
            'CALLBACK_ORIGINAL_CASE_SCOPE')
    comparison = linked(current_q['sourceComparison'])
    inventory = next(p['decisionInventory'] for p in linked(context_contract['sourceInventory'])['phaseProgress']
                     if p['phase'] == 'type-commit')
    decision = next(d for d in inventory['decisions'] if d['id'] == plan['decisionId'])
    require(set(decision['managedSources']+decision['selfhostSources']) <= set(comparison['sourceHashes'])
            and all(isinstance(comparison['decisions'].get(k), str) and comparison['decisions'][k].strip()
                    for k in FIELDS), 'CALLBACK_SOURCE_REVIEW')
    for name, digest in comparison['sourceHashes'].items():
        require(hashes.hash(local(name)) == digest, 'CALLBACK_SOURCE_CHANGED')
    saved = linked(current_q['admission'])
    manifest = linked(saved['manifest'])
    require(observation_set(root, local(saved['manifest']['path'])) == saved
            and saved['completed'] == saved['total'] == 24, 'CALLBACK_CURRENT_EXECUTION')
    archive = PhaseIntake(root, root/'artifacts/verification/current/source-remaining/intake-contract.json')
    try:
        def pins(record):
            return {archive.store.relative(n): h for n, h in record['inputHashes'].items()
                    if any(n.replace('\\', '/').lower().startswith(p.rstrip('/').lower()+'/')
                           for p in archive.store.prefixes)}
        rows, failed_parents = [], []
        require(len(manifest['records']) == 2 and {i['mode'] for i in manifest['records']} == {'managed', 'paired'},
                'CALLBACK_CURRENT_PAIR_SCOPE')
        for item in manifest['records']:
            mode, side = item['mode'], 'managed' if item['mode'] == 'managed' else 'selfhost'
            require(item['contract'] == intake['contract'], 'CALLBACK_CURRENT_CONTRACT')
            view = linked(context_contract['buildViews'][side])
            birth = linked(view['actualBuildRecord'])
            compiler, primary = local(item['compiler']['path']), local(view['binary']['path'])
            require((compiler == primary or (side == 'managed' and compiler == primary.with_suffix('.exe')))
                    and hashes.hash(compiler) == item['compiler']['sha256']
                        == birth['generatedOutputHashes'].get(str(compiler)), 'CALLBACK_CURRENT_COMPILER_BIRTH')
            current = linked(item['record'])
            for original_case, case in zip(original_q['cases'], contract['cases']):
                source = local(case['source'])
                require(hashes.hash(source) == original_case['sourceSha256'], 'CALLBACK_ORIGINAL_PROGRAM_CHANGED')
                provenance = original_case['proofs']['managed' if mode == 'managed' else 'native']
                record_path = local(provenance['result'])
                hashes.hash(record_path)
                old = read(record_path)
                require(provenance['casePassed'] is True and old['status'] == provenance['parentStatus']
                        and old['status'] in ('passed', 'failed') and old['inputsStable'] is True
                        and old['processesStopped'] is True and old['mode'] == mode,
                        'CALLBACK_ORIGINAL_CASE_PROVENANCE')
                old_pins, new_pins = pins(old), pins(current)
                expected_managed_identity(old, contract, old_pins, archive.store.relative)
                result = case_binding(case, case, old, current, old_pins, new_pins,
                    archive.store.relative, lambda n: hashes.hash(local(n)),
                    llvm_projection=plan['llvmPathProjection'])
                actual = next(c for c in current['cases'] if c['id'] == case['id'])
                require(actual['wholeCaseBudgetSeconds'] == 180
                        and result['originalRecordedCaseBudgetSeconds'] in (None, 180), 'CALLBACK_CURRENT_BUDGET')
                if old['status'] == 'failed':
                    failed_parents.append({'caseId': case['id'], 'record': provenance['result'],
                                           'parentCredit': 0, 'use': 'original-program-and-static-oracle-provenance-only'})
                rows.append({'id': case['id'], 'mode': mode, **result})
        preflight = linked(current_q['preflightAdmission'])
        require(preflight['completed'] == preflight['total'] == 5
                and preflight['originalSemantic']['path'] == original_q['sourceGate']
                and preflight['originalStdlib']['path'] == original_q['stdlibSourceGate']
                and preflight['currentNativeBirth'] == linked(context_contract['buildViews']['selfhost'])['actualBuildRecord'],
                'CALLBACK_ORIGINAL_PREFLIGHT_SCOPE')
        for field, total in [('currentSemantic', 4), ('currentStdlib', 1)]:
            record = linked(preflight[field])
            require(record['status'] == 'passed' and record['completed'] == record['total'] == total
                    and record['inputsStable'] is True and record['processesStopped'] is True,
                    'CALLBACK_PREFLIGHT_INCOMPLETE')
            closed_processes(record, local(preflight[field]['path']), hashes)
            for name, digest in record['inputHashes'].items():
                path = Path(name).resolve()
                if path.is_relative_to(root):
                    path = authority.phase_input_file(root, name, digest)
                require(hashes.hash(path) == digest, 'CALLBACK_PREFLIGHT_INPUT_CHANGED')
        archive.store.finish()
        hashes.finish()
        return {'schemaVersion': 1, 'status': 'verified-original-callback-responsibility-not-phase-admission',
            'decisionId': plan['decisionId'], 'completed': 1, 'total': 1, 'pairedObservations': len(rows),
            'preflightObservations': 5, 'currentSourceContext': context['currentDecisionCoreSha256'],
            'failedParentProvenance': failed_parents, 'failedParentCredit': 0,
            'legacyTimeoutEvidence': 'Legacy numeric per-case limits were not recorded; current180s is verified. No legacy numeric limit is invented.',
            'plan': {'path': plan_path.relative_to(root).as_posix(), 'sha256': hashes.hash(plan_path)},
            'rows': rows, 'phaseCompletionCredit': 0, 'newCompilerInvocations': 0, 'claimsGoalComplete': False}
    finally:
        archive.store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--callback', action='store_true')
    args = parser.parse_args()
    require(not args.output.exists(), 'RUNTIME_RESPONSIBILITY_OUTPUT_EXISTS')
    result = observe_callback(args.plan) if args.callback else observe(args.plan)
    write_json_atomic(args.output, result)
    print(json.dumps({k: v for k, v in result.items() if k != 'rows'}))
