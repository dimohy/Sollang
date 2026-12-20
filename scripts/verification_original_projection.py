"""Bind immutable original cases to independently verified current executions.

This is a reader, never a compiler runner or a phase-completion authority.
Fixture programs stay fixed except for the explicit labelled-call projection.
Production dependencies can advance with a verified source and build record.
"""
import hashlib
import json
from pathlib import Path
import re

from verification_observations import require


MANAGED_COMPILER_PIN = 'expectedManagedDllSha256'
PROFILES = ('schemaVersion', 'harnessBuildOptimization',
            'harnessBuildJobs', 'caseBudgetSeconds', 'nativeBuildTimeoutAuthority',
            'reusableCheckedProducer', 'windowsLinkBridge', 'observedSourceOrder')
METADATA = frozenset('''scope semanticPreflightProof stdlibSourcePreflightProof
originalContract originalContractSha256 originalContracts previousContract
previousCurrentContract previousCurrentContractSha256 currentRequalificationReason
currentRequalificationScope currentReadmissionScope sourceLocationProvenance
sourcePathRelocationOnly archivedSourceLocations frozenSourceRecovery oracleProvenance
originalOracleFiles originalProjection policyModules policySourceProjections budget
dependencyBoundary dependencyClosureMaintenance expectationReconciliation
formatScopeProvenance preparationCorrection currentFixtureExpectationAuthority parentOriginalCohort
retainedAdditionalSourceAudit retainedAdditionalOriginalContract'''.split())


def _same_reference(a, b):
    return a['path'] == b['path'] and a['sha256'].upper() == b['sha256'].upper()


def _verify_managed_epoch(review, original, current, old_contract, current_contract, *, retained_frozen=False):
    old_pin = old_contract.get(MANAGED_COMPILER_PIN)
    new_pin = current_contract.get(MANAGED_COMPILER_PIN)
    if old_pin == new_pin:
        return
    selected = review.manifest.get('compilerBinaries', {}).get('managed', {})
    require(isinstance(new_pin, str) and selected.get('sha256', '').upper() == new_pin.upper(),
            'ORIGINAL_PHASE_PROJECTION_MANAGED_EPOCH')
    for record, digest in ((original, old_pin), (current, new_pin)):
        if retained_frozen and record is current:
            # The observation-set reader verifies the frozen batch's DLL and raw
            # process. The diagnostic-only wrapper has no apphost of its own.
            require(record.get('qualificationModel') == 'frozen-managed-exact-diagnostics-using-same-compiler-dll',
                    'ORIGINAL_PHASE_PROJECTION_MANAGED_EPOCH')
            continue
        require(isinstance(digest, str) and re.fullmatch(r'[A-Fa-f0-9]{64}', digest)
                and record.get('managedCompilerDllSha256', '').upper() == digest.upper(),
                'ORIGINAL_PHASE_PROJECTION_MANAGED_EPOCH')
        apphost = review.local(record['managedCompiler'])
        require(record.get('inputHashes', {}).get(str(apphost.with_suffix('.dll')), '').upper() == digest.upper(),
                'ORIGINAL_PHASE_PROJECTION_MANAGED_EPOCH')
    review.runtime_compiler_pin(current, 'managed')


def _old_file(review, original, name):
    from source_phase_context import authority
    expected = original['inputHashes'].get(str(review.local(name)))
    require(isinstance(expected, str), 'ORIGINAL_PHASE_PROJECTION_SOURCE_PIN')
    path = authority.phase_local_file(review.root, name)
    require(review.hashes.hash(path) == expected.upper(), 'ORIGINAL_PHASE_PROJECTION_SOURCE_CHANGED')
    return path, expected.upper()


def _fixture_source(review, original, name, source, projection):
    """An expanded live probe does not replace the original execution's pinned program."""
    retained = projection.get('originalFixtureSources', {})
    if name not in retained:
        return _old_file(review, original, name)
    ref = retained[name]
    pin = original['inputHashes'].get(str(review.local(name)))
    require(isinstance(ref, dict) and set(ref) == {'path', 'sha256'}
            and isinstance(ref['path'], str) and isinstance(pin, str)
            and source == review.local(ref['path']) and source.suffix == '.slg'
            and source != review.local(name) and ref['sha256'] == pin.upper() == review.hashes.hash(source),
            'ORIGINAL_PHASE_PROJECTION_FIXTURE_SOURCE')
    return source, pin.upper()


def _text(path):
    return path.read_text(encoding='utf-8-sig')


def _reviewed_production_inputs(review, original, old_contract_ref, current_contract_ref, cases, reference):
    if reference is None:
        return {}
    from phase_compiler_preflight import projection_build_inputs

    comparison = review.linked(reference)
    require(comparison.get('status') == 'compared-before-slg-edit'
            and comparison.get('caseIds') == [case['id'] for case in cases]
            and all(isinstance(comparison.get(key), str) and comparison[key].strip()
                    for key in ('structure', 'branches', 'logic', 'diagnostics')),
            'ORIGINAL_PHASE_PROJECTION_PRODUCTION_REVIEW')
    for key, expected in (('originalContract', old_contract_ref), ('contract', current_contract_ref)):
        observed = comparison[key]
        require(review.local(observed['path']) == review.local(expected['path'])
                and observed['sha256'].upper() == expected['sha256'].upper(),
                'ORIGINAL_PHASE_PROJECTION_PRODUCTION_REVIEW')
    managed = review.linked(comparison['managedFirst'])
    require(managed.get('status') == 'passed' and managed.get('inputsStable') is True
            and managed.get('processesStopped') is True
            and managed.get('mode') == 'managed'
            and managed.get('completed') == managed.get('total') == len(cases)
            and [case['id'] for case in managed['cases']] == comparison['caseIds']
            and managed['inputHashes'].get(str(review.local(current_contract_ref['path'])))
                == current_contract_ref['sha256'].upper(),
            'ORIGINAL_PHASE_PROJECTION_PRODUCTION_REVIEW')
    review.runtime_compiler_pin(managed, 'managed')
    view = review.manifest['buildViews']
    native_build_ref = review.linked(view['selfhost'])['actualBuildRecord']
    require(review.local(review.source_root / native_build_ref['path']) == review.local(comparison['build']['path'])
            and native_build_ref['sha256'].upper() == comparison['build']['sha256'].upper(),
            'ORIGINAL_PHASE_PROJECTION_PRODUCTION_BUILD')
    birth = review.linked(comparison['build'])
    primary = review.manifest['compilerBinaries']['selfhost']
    require(birth.get('compilerSha256', '').upper() == primary['sha256'].upper()
            and birth.get('processesStopped') is True
            and review.hashes.hash(review.local(review.source_root / primary['path'])) == primary['sha256'].upper(),
            'ORIGINAL_PHASE_PROJECTION_PRODUCTION_BUILD')
    canonical = set(projection_build_inputs(review, review.source_root, birth))
    managed_build_ref = review.linked(view['managed'])['actualBuildRecord']
    managed_build = review.linked({**managed_build_ref, 'path': str(review.source_root / managed_build_ref['path'])})
    primary_managed = review.manifest['compilerBinaries']['managed']
    require(managed_build.get('status') == 'passed' and managed_build.get('inputsStable') is True
            and managed_build.get('processesStopped') is True
            and managed_build['generatedOutputHashes'].get(
                str(review.local(review.source_root / primary_managed['path']))) == primary_managed['sha256'],
            'ORIGINAL_PHASE_PROJECTION_PRODUCTION_BUILD')
    reviewed = {review.local(item['path']): item['sha256'].upper() for item in comparison['reviewedSources']}
    bindings = comparison.get('productionDependencyBindings')
    if bindings is None:
        # Some source comparisons record the full producer input set separately
        # from the smaller set of sources reviewed for the language decision.
        old_cases = review.linked(old_contract_ref)['cases']
        previous_paths = {review.local(name) for case in old_cases for name in case.get('additionalSources', [])}
        current_paths = {review.local(review.source_root / name)
                         for case in cases for name in case.get('additionalSources', [])}
        relocated = {path: review.local(review.root / path.relative_to(review.source_root))
                     for path in current_paths}
        inputs = comparison['actualProductionInputs']
        production = {review.local(row['current']['path']): row['current']['sha256'].upper() for row in inputs}
        require(set(production) == current_paths and len(production) == len(inputs)
                and previous_paths == set(relocated.values()),
                'ORIGINAL_PHASE_PROJECTION_PRODUCTION_REVIEW')
        bindings = [{**row, 'input': str(relocated[review.local(row['current']['path'])])}
                    for row in inputs]
        reviewed = production | reviewed
    result = {}
    for binding in bindings:
        old = review.local(binding['input'])
        relative = old.relative_to(review.root)
        path = review.local(binding['current']['path'])
        digest = binding['current']['sha256'].upper()
        previous = binding.get('verifiedOriginalHashes', binding['provenance']['historicalSha256s'])
        original_pin = original['inputHashes'].get(str(old))
        if path.suffix == '.slg' and path in canonical:
            build_pin = birth['inputHashes'].get(str(path))
        elif path.suffix == '.cs' and relative.as_posix().startswith('src/Sollang.Compiler/'):
            build_pin = managed_build['inputHashes'].get(str(path))
        else:
            build_pin = None
        require(binding['provenance']['scope'] == 'current-production-source'
                and old not in result
                and path == review.local(review.source_root / relative)
                and isinstance(original_pin, str)
                and original_pin.upper() in previous
                and reviewed.get(path) == digest == build_pin
                == review.hashes.hash(path), 'ORIGINAL_PHASE_PROJECTION_PRODUCTION_REVIEW')
        result[old] = (path, digest)
    return result


def _additional_file(review, original, name, projection, reviewed=None):
    """Version code under test only with explicit current build/review lineage."""
    from source_phase_context import authority
    expected = original['inputHashes'].get(str(review.local(name)))
    require(isinstance(expected, str), 'ORIGINAL_PHASE_PROJECTION_SOURCE_PIN')
    if reviewed is not None and review.local(name) in reviewed:
        return reviewed[review.local(name)]
    path = authority.phase_local_file(review.root, name)
    digest = review.hashes.hash(path)
    if digest == expected.upper():
        return path, digest
    relative = path.relative_to(review.root).as_posix()
    require(relative in projection.get('productionDependencies', [])
            and authority.source_scope_belongs_to_compiler(relative, 'semantic-analysis', 'selfhost'),
            'ORIGINAL_PHASE_PROJECTION_SOURCE_CHANGED')
    context = getattr(review, '_original_projection_production', None)
    if context is None:
        from phase_compiler_preflight import projection_build_inputs
        comparison = review.linked(review.manifest['productionSourceComparison'])
        birth = review.linked(review.manifest['selfhostActualBuild'])
        primary = review.manifest['compilerBinaries']['selfhost']
        require(birth.get('status') == 'passed' and birth.get('inputsStable') is True
                and birth.get('processesStopped') is True
                and birth.get('compilerSha256', '').upper() == primary['sha256'].upper()
                and review.hashes.hash(review.local(primary['path'])) == primary['sha256'].upper(),
                'ORIGINAL_PHASE_PROJECTION_PRODUCTION_BUILD')
        for source in projection_build_inputs(review, review.root, birth):
            review.hashes.hash(source)
        def reviewed_text(value):
            return ((isinstance(value, str) and bool(value.strip()))
                    or (isinstance(value, list) and bool(value)
                        and all(isinstance(v, str) and v.strip() for v in value)))
        require(all(reviewed_text(comparison.get(k))
                    for k in ('structure', 'branches', 'logic', 'diagnostics')),
                'ORIGINAL_PHASE_PROJECTION_PRODUCTION_REVIEW')
        context = comparison, birth
        review._original_projection_production = context
    comparison, birth = context
    require(comparison.get('sourceHashes', {}).get(relative, '').upper() == digest
            and comparison.get('completeReviewLineages', {}).get(relative, {}).get('current', '').upper() == digest
            and birth.get('inputHashes', {}).get(str(path), '').upper() == digest,
            'ORIGINAL_PHASE_PROJECTION_PRODUCTION_REVIEW')
    return path, digest


def _metadata_only_sources(review, original, case, projection):
    """A closed source graph with no file/process/native access cannot read metadata.

    The only external file namespace allowed here is its pure memory-borrow API.
    Unknown imports fail closed rather than relying on an asserted review flag.
    """
    retained = projection.get('originalMetadataSources', {})
    paths = [_old_file(review, original, case['source'])[0]]
    for name in case.get('additionalSources', []):
        if name not in retained:
            paths.append(_additional_file(review, original, name, projection)[0])
            continue
        reference = retained[name]
        source = review.local(reference['path'])
        expected = original['inputHashes'].get(str(review.local(name)), '')
        require(source.name == Path(name).name and source.suffix == '.slg'
                and review.hashes.hash(source) == reference['sha256'].upper() == expected.upper(),
                'ORIGINAL_PHASE_PROJECTION_METADATA_SOURCE_CHANGED')
        paths.append(source)
    texts = [re.sub(r'#[^\n]*', '', re.sub(r'"(?:\\.|[^"\\])*"', '""', _text(p))) for p in paths]
    modules = set()
    for source in texts:
        match = re.search(r'^namespace ([\w.]+)\s*$', source, re.M)
        if match:
            modules.add(match[1])
    for source in texts:
        require(not re.search(r'(?<![=><!])=(?![=>])\s*(?:intrinsic|native)\b'
                              r'|^\s*native\s+\w+\s+from\b'
                              r'|\buses\b[^{}\n]*\b(?:File|Process|Network)\b', source, re.M),
                'ORIGINAL_PHASE_PROJECTION_RUNTIME_INPUT')
        require(not re.search(r'\b(?:sys|std)\.(?:file|directory|process|net|socket)\.', source),
                'ORIGINAL_PHASE_PROJECTION_RUNTIME_INPUT')
        for module, alias in re.findall(r'^import ([\w.]+)(?: as (\w+))?\s*$', source, re.M):
            if module in modules:
                continue
            require(module == 'sys.file' and bool(alias), 'ORIGINAL_PHASE_PROJECTION_RUNTIME_INPUT')
            members = set(re.findall(r'\b' + re.escape(alias) + r'\.(\w+)', source))
            require(members <= {'SourceText', 'borrowText', 'borrowBytes'},
                    'ORIGINAL_PHASE_PROJECTION_RUNTIME_INPUT')


def _runtime_inputs(review, original, old_contract, current_contract, old_case, current_case, projection, reviewed):
    current_names = [current_case['source'], *current_case.get('additionalSources', []),
                     *current_contract.get('runtimeInputFiles', [])]
    current_paths = {review.local(review.source_root / name) for name in current_names}
    current_digests = {review.hashes.hash(path) for path in current_paths}
    removed = []
    for name in old_contract.get('runtimeInputFiles', []):
        old = review.local(name)
        digest = original['inputHashes'].get(str(old))
        require(isinstance(digest, str), 'ORIGINAL_PHASE_PROJECTION_RUNTIME_INPUT_PIN')
        if digest.upper() not in current_digests:
            if old in reviewed:
                production = reviewed[old][0]
                if production in current_paths:
                    continue
                if production.suffix.lower() == '.cs':
                    # Frozen C# reference files can differ from the verified
                    # production source only in CRLF/LF spelling. The closed
                    # source-graph checks below still have to prove that the
                    # fixture cannot read this reference file at runtime.
                    current_lines = production.read_bytes().replace(b'\r\n', b'\n')
                    references = [review.local(review.source_root / name)
                                  for name in current_contract.get('runtimeInputFiles', [])]
                    if any(path.name == production.name
                           and path.read_bytes().replace(b'\r\n', b'\n') == current_lines
                           for path in references):
                        removed.append(name)
                        continue
            # These are fixture-generation/compiler/reference documents, not an
            # exemption for arbitrary omitted .bin/.slg program input files.
            require(name in projection.get('metadataOnlyInputs', [])
                    and Path(name).suffix.lower() in ('.json', '.cs', '.md'),
                    'ORIGINAL_PHASE_PROJECTION_RUNTIME_INPUT')
            removed.append(name)
    if removed:
        _metadata_only_sources(review, original, old_case, projection)
        source = _text(_old_file(review, original, old_case['source'])[0])
        require(all(Path(x).name not in source for x in removed),
                'ORIGINAL_PHASE_PROJECTION_RUNTIME_INPUT')


def _format_inputs(review, original_ref, original, old_contract, current_contract, projection, reviewed):
    required = [(_additional_file(review, original, x, projection, reviewed)
                 if review.local(x) in reviewed
                 or review.local(x).relative_to(review.root).as_posix() in projection.get('productionDependencies', [])
                 else _old_file(review, original, x))[1]
                for x in old_contract.get('formatCheckSources', [])]
    current = {review.hashes.hash(review.local(review.source_root / x))
               for x in current_contract.get('formatCheckSources', [])}
    if set(required) <= current:
        return
    # Reuse the isolated original formatter stage only with its entire actual
    # input closure and raw streams still intact. Never call the old compiler
    # execution current because this independent formatter remains reusable.
    from verification_focused_proof import closed_processes
    for name in old_contract.get('formatCheckSources', []):
        _old_file(review, original, name)
    formatting = original.get('formatPreflight', {})
    compiler = Path(formatting.get('compiler', '')).resolve()
    require(formatting.get('exit') == 0
            and formatting.get('sources') == old_contract.get('formatCheckSources')
            and compiler.is_file()
            and review.hashes.hash(compiler) == original['inputHashes'].get(str(compiler), '').upper(),
            'ORIGINAL_PHASE_PROJECTION_FORMAT')
    processes = closed_processes(original, review.local(original_ref['path']), review.hashes)
    key = str(review.local(original_ref['path']).parent / 'format-preflight.stdout')
    process = processes.get(key, {})
    require(process.get('command') == [str(compiler), 'format', '--check',
                *[str(review.local(x)) for x in old_contract['formatCheckSources']]]
            and process.get('exit') == 0, 'ORIGINAL_PHASE_PROJECTION_FORMAT')


def _socket_import_sources(managed, generated, authority):
    """Prove the complete delta against the already verified process-entry revision."""
    failure = 'ORIGINAL_PHASE_PROJECTION_WINDOWS_SOCKET_SOURCES'
    before = b'WSAPoll,GetAddrInfoW'
    after = b'WSAPoll,select,GetAddrInfoW'
    require(managed.count(after) == generated.count(after) == 1, failure)
    previous = managed.replace(after, before)

    def digest(data):
        return hashlib.sha256(data).hexdigest().upper()

    def header(data):
        return b'# source-sha256: ' + digest(data.replace(b'\r\n', b'\n')).encode('ascii')

    require(generated.count(header(managed)) == 1, failure)
    old_module = generated.replace(after, before).replace(header(managed), header(previous))
    require(digest(previous) == authority['managedSource']['sha256'].upper()
            and digest(old_module) == authority['generatedSlg']['sha256'].upper(), failure)


def _socket_import_expectation(review, reference, authority, reviewed, current_contract, stdout):
    """Check the one winsock addition, preserving the original link and entry oracles."""
    failure = 'ORIGINAL_PHASE_PROJECTION_WINDOWS_SOCKET'
    revision = review.linked(reference)
    case_id = 'shared-WindowsLinkPolicy'
    heading = 'WindowsLinkPolicy.ImportLibraries:0'
    before, after = 'WSAPoll,GetAddrInfoW', 'WSAPoll,select,GetAddrInfoW'
    require(revision.get('status') == 'verified-policy-inputs'
            and revision.get('caseId') == case_id and revision.get('expectedLine') == heading
            and revision.get('previousImports') == before and revision.get('currentImports') == after
            and revision.get('compiler') == review.manifest['compilerBinaries']['managed'], failure)
    check = review.linked(revision['managedCheck'])
    require(check['status'] == 'passed' and check['inputsStable'] is True
            and check['processesStopped'] is True and len(check['processes']) == 1, failure)
    process = check['processes'][0]
    require(process['exit'] == 0 and process['shutdownConfirmed'] is True
            and process['command'][1:] == ['selfhost-sync', '--root', review.source_root.as_posix(), '--check'],
            failure)
    executable = review.local(process['command'][0])
    review.compiler_reference({'path': str(executable), 'sha256': review.hashes.hash(executable)}, 'managed')
    review.runtime_compiler_pin(check, 'managed')
    view = review.linked(review.manifest['buildViews']['managed'])
    require(view['actualBuildRecord'] == revision['managedBuild']
            and check['inputHashes'].get(str(executable)) == review.hashes.hash(executable)
            and check['inputHashes'].get(str(review.local(revision['managedBuild']['path'])))
                == revision['managedBuild']['sha256'], failure)
    sources = []
    for key, name in (('managedSource', 'src/Sollang.Compiler/Shared/Policies/WindowsLinkPolicy.cs'),
                      ('generatedSlg', 'selfhost/generated/windows_link_policy.slg')):
        path = review.local(review.source_root / name)
        digest = review.hashes.hash(path)
        require(reviewed.get(review.local(name)) == (path, digest)
                and review.local(revision[key]['path']) == path and revision[key]['sha256'] == digest
                and check['inputHashes'].get(str(path)) == digest, failure)
        sources.append(path.read_bytes())
    _socket_import_sources(*sources, authority)
    lines = stdout.split('\n')
    require(lines.count(heading) == 1 and lines.index(heading) + 1 < len(lines), failure)
    index = lines.index(heading) + 1
    require(lines[index].count(before) == 1, failure)
    lines[index] = lines[index].replace(before, after)
    expected = '\n'.join(lines)
    previous = review.linked(revision['previous'])
    require([c['stdout'] for c in previous['cases'] if c['id'] == case_id] == [stdout]
            and current_contract == {**previous, 'cases': [
                {**case, 'stdout': expected} if case['id'] == case_id else case for case in previous['cases']]},
            failure)
    observed = review.linked(revision['observed'])
    review.runtime_compiler_pin(observed, 'managed')
    failed = [case for case in observed['cases'] if case['id'] == case_id]
    raw = review.local(revision['actualOutput']['path'])
    runs = [p for p in observed['processes'] if review.local(p['stdoutPath']) == raw]
    require(observed['mode'] == 'managed' and observed['status'] == 'failed'
            and observed['inputsStable'] is True and observed['processesStopped'] is True
            and observed['inputHashes'].get(str(review.local(revision['previous']['path'])))
                == revision['previous']['sha256']
            and len(failed) == 1 and failed[0]['status'] == 'failed'
            and failed[0]['buildExit'] == failed[0]['runExit'] == 0
            and not failed[0]['buildStderr'] and not failed[0]['runStderr'] and failed[0]['runStdout'] == expected
            and len(runs) == 1 and runs[0]['exit'] == 0 and runs[0]['shutdownConfirmed'] is True
            and runs[0]['stdoutSha256'] == revision['actualOutput']['sha256']
            and raw == review.local(revision['observed']['path']).parent / case_id / 'run.stdout'
            and review.hashes.hash(raw) == revision['actualOutput']['sha256']
            and raw.read_bytes() == (expected + '\n').encode('utf-8'), failure)
    return expected


def _windows_link_policy_expectation(review, old_contract, current_contract, reviewed, archive=None,
                                     socket_review=None):
    failure = 'ORIGINAL_PHASE_PROJECTION_WINDOWS_LINK_POLICY'
    require(socket_review is None or archive is not None, failure)
    if archive is None:
        corrected = current_contract
        linked = review.linked
        historical_root = review.source_root
    else:
        require(set(archive) == {'root', 'originalRoot', 'correctedContract', 'managedBuild'}, failure)
        archive_root = review.local(archive['root'])
        historical_root = Path(archive['originalRoot'])
        require(archive_root.parent == review.root / 'artifacts/wr' and historical_root.is_absolute()
                and 'expectedPolicyCorrection' not in current_contract, failure)
        corrected_path = review.local(archive['correctedContract']['path'])
        require(corrected_path.is_relative_to(archive_root), failure)
        corrected = review.linked(archive['correctedContract'])

        def archived_path(name):
            old_path = Path(name)
            require(old_path.is_relative_to(historical_root), failure)
            target = review.local(archive_root / old_path.relative_to(historical_root))
            require(target.is_relative_to(archive_root), failure)
            return target

        def linked(reference):
            return review.linked({**reference, 'path': str(archived_path(reference['path']))})

    correction = corrected.get('expectedPolicyCorrection')
    if correction is None:
        require(archive is None and socket_review is None, failure)
        return None
    expected_keys = {'previous', 'authority', 'observed', 'changedCase', 'old', 'new'}
    case_id = 'shared-WindowsLinkPolicy'
    require(set(correction) == expected_keys and correction['changedCase'] == case_id
            and 'expectedPolicyCorrection' not in old_contract, failure)
    evidence = linked(correction['authority'])
    authority = evidence['authority']
    entry_ref = authority['processEntryContract']
    if archive is None:
        entry = linked(entry_ref)
    else:
        entry_path = Path('scripts/contracts/windows-process-entry-lifetime.json')
        require(Path(entry_ref['path']) == historical_root / entry_path, failure)
        entry = review.linked({**entry_ref, 'path': str(review.source_root / entry_path)})
    old = '/subsystem:console;/entry:' + entry['logicalEntryPoint']
    new = '/subsystem:console;/entry:' + entry['windowsProcessEntryPoint']
    require(old != new and correction['old'] == evidence['oldValue'] == old
            and correction['new'] == evidence['newValue'] == authority['generatedCheckedValue'] == new
            and evidence['status'] == 'single-stale-expectation-proven'
            and evidence['sourceInputsUnchanged'] is True
            and authority['compiledMethod'] == 'WindowsLinkPolicy.ExecutableArguments', failure)
    check = linked(authority['compilerGenerationCheck'])
    executable_path = check['command'][0]
    compiler = authority['compiledManagedPolicy']
    if archive is None:
        review.compiler_reference(compiler, 'managed')
        executable = review.local(executable_path)
        review.compiler_reference({'path': str(executable), 'sha256': review.hashes.hash(executable)}, 'managed')
    else:
        build_path = archived_path(str(Path(compiler['path']).parent.parent / 'result.json'))
        require(review.local(archive['managedBuild']['path']) == build_path, failure)
        build = review.linked(archive['managedBuild'])
        require(build.get('status') == 'passed' and build.get('inputsStable') is True
                and build.get('processesStopped') is True
                and Path(executable_path) == Path(compiler['path']).with_suffix('.exe')
                and build['inputHashes'].get(str(Path(authority['managedSource']['path'])))
                    == authority['managedSource']['sha256'].upper(), failure)
        for name in (compiler['path'], executable_path):
            require(build['generatedOutputHashes'].get(str(Path(name)))
                    == review.hashes.hash(archived_path(name)), failure)
        require(review.hashes.hash(archived_path(compiler['path'])) == compiler['sha256'].upper(), failure)
    for key, name in (('managedSource', 'src/Sollang.Compiler/Shared/Policies/WindowsLinkPolicy.cs'),
                      ('generatedSlg', 'selfhost/generated/windows_link_policy.slg')):
        source = authority[key]
        selected = review.local(review.source_root / name)
        require(Path(source['path']) == historical_root / name, failure)
        if socket_review is None:
            require(reviewed.get(review.local(name)) == (selected, source['sha256'].upper()), failure)
    require(check['status'] == 'passed' and check['exit'] == 0 and check['processesStopped'] is True
            and check['command'][1:] == ['selfhost-sync', '--root', historical_root.as_posix(), '--check'], failure)

    observed = linked(correction['observed'])
    previous = review.local(correction['previous']) if archive is None else archived_path(correction['previous'])
    previous_input = previous if archive is None else Path(correction['previous'])
    previous_digest = review.hashes.hash(previous)
    previous_contract = review.linked({'path': str(previous), 'sha256': previous_digest})
    require(observed['inputHashes'].get(str(previous_input)) == previous_digest
            and observed['status'] == 'failed' and observed['inputsStable'] is True
            and observed['processesStopped'] is True, failure)
    old_cases = [case for case in old_contract['cases'] if case['id'] == case_id]
    failed_cases = [case for case in observed['cases'] if case['id'] == case_id]
    require(len(old_cases) == len(failed_cases) == 1, failure)
    lines = old_cases[0]['stdout'].split('\n')
    require(lines.count(old) == 1 and lines[lines.index(old) - 1] == 'WindowsLinkPolicy.ExecutableArguments:0', failure)
    stdout = '\n'.join(new if line == old else line for line in lines)
    failed = failed_cases[0]
    require(failed['status'] == 'failed' and failed['buildExit'] == failed['runExit'] == 0
            and failed['runStdout'].rstrip('\n') == stdout.rstrip('\n'), failure)
    require([case['stdout'] for case in previous_contract['cases'] if case['id'] == case_id]
            == [old_cases[0]['stdout']], failure)
    updated = {**previous_contract,
               'cases': [{**case, 'stdout': stdout} if case['id'] == case_id else case
                         for case in previous_contract['cases']]}
    require(updated == {key: value for key, value in corrected.items()
                        if key != 'expectedPolicyCorrection'}, failure)
    if socket_review is not None:
        stdout = _socket_import_expectation(review, socket_review, authority, reviewed, current_contract, stdout)
    require([case['stdout'] for case in current_contract['cases'] if case['id'] == case_id] == [stdout], failure)
    return case_id, stdout


def _superset(old_source, current_source, old_case, current_case, projection):
    marker = projection.get('terminalMarker')
    require(isinstance(marker, str) and marker, 'ORIGINAL_PHASE_PROJECTION_SUPERSET_MARKER')
    require(old_source.count('main {') == current_source.count('main {') == 1,
            'ORIGINAL_PHASE_PROJECTION_SUPERSET_SHAPE')
    old_prefix, old_body = old_source.split('main {', 1)
    current_prefix, current_body = current_source.split('main {', 1)
    imports = lambda s: re.findall(r'^import .+$', s, re.M)
    helpers = lambda s: '\n'.join(x for x in s.splitlines() if not x.startswith('import ')).strip()
    require(helpers(old_prefix) == helpers(current_prefix), 'ORIGINAL_PHASE_PROJECTION_SUPERSET_HELPER')
    require(set(imports(old_prefix)) <= set(imports(current_prefix)),
            'ORIGINAL_PHASE_PROJECTION_SUPERSET_IMPORT')
    aliases = re.findall(r'^import .* as (\w+)\s*$', current_prefix, re.M)
    names = set(re.findall(r'^([A-Za-z_]\w*)[^\n]* -> ', old_prefix, re.M)) | set(aliases)
    require(len(aliases) == len(set(aliases))
            and not names.intersection(re.findall(r'=>\s*(\w+)!?', current_body)),
            'ORIGINAL_PHASE_PROJECTION_SUPERSET_SHADOW')
    old_lines = [x.strip() for x in old_body.strip().splitlines()]
    require(old_lines[-1] == '}'
            and old_lines[-2] == json.dumps(marker, ensure_ascii=False) + ' -> println',
            'ORIGINAL_PHASE_PROJECTION_SUPERSET_MARKER')
    lines = old_lines[:-2]
    require(bool(lines) and len(lines) % 2 == 0, 'ORIGINAL_PHASE_PROJECTION_SUPERSET_SHAPE')
    expected = old_case['stdout'].splitlines()
    actual_expected = current_case['stdout'].splitlines()
    require(len(expected) == len(lines) + 1 and expected[-1] == marker,
            'ORIGINAL_PHASE_PROJECTION_SUPERSET_VALUE')
    current_lines = [x.strip() for x in current_body.splitlines()]
    previous = -1
    for i in range(0, len(lines), 2):
        label = re.fullmatch(r'("(?:\\.|[^"\\])*") -> println', lines[i])
        require(label is not None and json.loads(label[1]) == expected[i],
                'ORIGINAL_PHASE_PROJECTION_SUPERSET_LABEL')
        require(re.fullmatch(r'[A-Za-z_]\w*(?:\.\w+)?\(.*\) -> println', lines[i+1]) is not None,
                'ORIGINAL_PHASE_PROJECTION_SUPERSET_CALL')
        positions = [j for j, text in enumerate(current_lines) if text == lines[i]]
        require(positions and all(j+1 < len(current_lines) and current_lines[j+1] == lines[i+1]
                                  for j in positions), 'ORIGINAL_PHASE_PROJECTION_SUPERSET_CALL')
        ordered = [j for j in positions if j > previous]
        require(bool(ordered), 'ORIGINAL_PHASE_PROJECTION_SUPERSET_ORDER')
        previous = ordered[0]
        outputs = [j for j, text in enumerate(actual_expected) if text == expected[i]]
        require(outputs and all(j+1 < len(actual_expected) and actual_expected[j+1] == expected[i+1]
                                for j in outputs), 'ORIGINAL_PHASE_PROJECTION_SUPERSET_VALUE')


def _library_original_record(review, row, reference, proof, original, seen):
    """Bind one immutable ABI group to the existing full domain consumer.

    The current consumer still checks all DLL calls, rejection reuse, interfaces,
    actual processes, cleanup evidence and compiler pins. This mapping adds the
    original side/kind, static contract and fixture-byte requirements.
    """
    from verification_focused_proof import _library_workflow_actions

    projection = row['originalSpecialProjection']
    require(set(projection) == {'kind', 'originalProof'}
            and projection['kind'] == 'library-abi-group-v1',
            'ORIGINAL_PHASE_PROJECTION_LIBRARY_KIND')
    require(len(row['proofs']) == 1 and 'selectedCaseIds' not in reference,
            'ORIGINAL_PHASE_PROJECTION_LIBRARY_SCOPE')
    old_proof = review.linked(projection['originalProof'])
    require(old_proof.get('status') == proof.get('status')
            == 'verified-original-library-abi-read-only',
            'ORIGINAL_PHASE_PROJECTION_LIBRARY_KIND')
    current_ref = reference.get('currentExecutionRecord', row.get('currentExecutionRecord'))
    require(isinstance(current_ref, dict), 'ORIGINAL_PHASE_PROJECTION_LIBRARY_SCOPE')
    current = review.linked(current_ref)
    old_qualified = review.linked(old_proof['qualification'])
    proof_root = (review.source_root if review.local(reference['path']).is_relative_to(review.source_root)
                  else review.root)
    qualification = proof['qualification']
    qualified = review.linked({**qualification, 'path': str(proof_root / qualification['path'])})
    old_groups = [g for g in old_qualified['groups'] if _same_reference(g['result'], row['record'])]
    groups = [g for g in qualified['groups'] if _same_reference(g['result'], current_ref)]
    require(len(old_groups) == len(groups) == 1, 'ORIGINAL_PHASE_RECORD_NOT_IN_PROOF')
    require((old_groups[0]['mode'], old_groups[0]['kind'])
            == (groups[0]['mode'], groups[0]['kind']), 'ORIGINAL_PHASE_PROJECTION_LIBRARY_ROLE')

    contracts = []
    for q, record_ref, root in ((old_qualified, row['record'], review.root), (qualified, current_ref, proof_root)):
        def linked(ref):
            path = review.local(root / ref['path'])
            return path, review.linked({**ref, 'path': str(path)})
        actions = _library_workflow_actions(q, linked, review.hashes, root=root)
        folder = review.local(record_ref['path']).parent
        selected = [a for a in actions if '--output' in a
                    and review.local(a[a.index('--output') + 1]) == folder]
        require(len(selected) == 1 and '--contract' in selected[0],
                'ORIGINAL_PHASE_PROJECTION_LIBRARY_CONTRACT')
        path = review.local(selected[0][selected[0].index('--contract') + 1])
        contracts.append((path, review.hashes.hash(path)))
    old_path, digest = contracts[0]
    require(contracts[1][1] == digest
            and original.get('inputHashes', {}).get(str(old_path), '').upper() == digest,
            'ORIGINAL_PHASE_PROJECTION_LIBRARY_CONTRACT')
    contract = json.loads(old_path.read_bytes())
    positive_stdout = review.local(row['record']['path']).parent / 'positive' / 'build.stdout'
    positive_builds = [p for p in original.get('processes', [])
                       if Path(p['stdoutPath']).resolve() == positive_stdout]
    require(len(positive_builds) == 1, 'ORIGINAL_PHASE_PROJECTION_LIBRARY_SCOPE')
    command = positive_builds[0]['command']
    require(len(command) >= 3 and command[1] == 'build'
            and review.local(command[2]) == review.local(contract['positive']['source']),
            'ORIGINAL_PHASE_PROJECTION_LIBRARY_CONTRACT')
    require(('--stdlib' in command) == (old_groups[0]['mode'] == 'native'),
            'ORIGINAL_PHASE_PROJECTION_LIBRARY_ROLE')
    cases = contract['cases'] + [dict(id='positive', **contract['positive'])]
    ids = [c['id'] for c in cases]
    require(len(ids) == len(set(ids)) == 8 and original.get('status') == 'passed'
            and original.get('completed') == original.get('total') == 8
            and original.get('inputsStable') is True and original.get('processesStopped') is True
            and [c['id'] for c in original['cases']] == ids
            and all(c.get('passed') is True for c in original['cases'])
            and [c['id'] for c in current['cases']] == ids,
            'ORIGINAL_PHASE_PROJECTION_LIBRARY_SCOPE')
    for case in cases:
        for name in [case['source'], *case.get('additionalSources', [])]:
            old_source = review.local(review.root / name)
            current_source = review.local(proof_root / name)
            require(review.hashes.hash(old_source) == original['inputHashes'].get(str(old_source), '').upper()
                    == review.hashes.hash(current_source),
                    'ORIGINAL_PHASE_PROJECTION_LIBRARY_SOURCE')
    identity = ('library-abi-original-group', str(review.local(current_ref['path'])))
    require(identity not in seen, 'ORIGINAL_PHASE_PROJECTION_DUPLICATE_BUILD')
    seen.add(identity)
    return {'record': row['record'], 'cases': 0, 'specialProducer': True, 'specialObservations': 8}


def _registry_original_record(review, row, reference, proof, original, seen):
    """Preserve the observer build and its two original registry commands."""
    projection = row['originalSpecialProjection']
    require(set(projection) == {'kind', 'originalProof'}
            and projection['kind'] == 'prepared-registry-record-v1'
            and len(row['proofs']) == 1 and 'selectedCaseIds' not in reference,
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_KIND')
    old_proof = review.linked(projection['originalProof'])
    require(old_proof.get('status') == proof.get('status') == 'verified-original-registry-read-only',
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_KIND')
    oldq = review.linked(old_proof['qualification'])
    current_ref = reference.get('currentExecutionRecord', row.get('currentExecutionRecord'))
    require(isinstance(current_ref, dict), 'ORIGINAL_PHASE_PROJECTION_REGISTRY_ROLE')
    if review.source_root != review.root and review.local(reference['path']).is_relative_to(review.source_root):
        qualification = proof['qualification']
        q = review.linked({**qualification, 'path': str(review.source_root / qualification['path'])})
        return _current_registry_original_record(review, row, oldq, q, original, current_ref, seen)
    q = review.linked(proof['qualification'])
    if 'observerProbeSourceChanges' in q:
        return _current_registry_original_record(review, row, oldq, q, original, current_ref, seen)
    roles = ('managedResult', 'sourceObserverBuild', 'nativeResult')
    old_roles = [k for k in roles if _same_reference(oldq[k], row['record'])]
    new_roles = [k for k in roles if _same_reference(q[k], current_ref)]
    require(len(old_roles) == 1 and old_roles == new_roles
            and old_roles[0] in ('sourceObserverBuild', 'nativeResult'),
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_ROLE')
    role = old_roles[0]
    require(_same_reference(oldq['managedResult'], q['managedResult'])
            and oldq['registeredComparison'] == q['registeredComparison']
            and original.get('inputHashes', {}).get(str(review.local(oldq['managedResult']['path'])), '').upper()
                == oldq['managedResult']['sha256'].upper(),
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_ORACLE')
    current = review.linked(current_ref)
    ids = ['current-source-emitter-build'] if role == 'sourceObserverBuild' else ['universe', 'selection']
    require(original.get('status') == 'passed' and original.get('inputsStable') is True
            and original.get('processesStopped') is True
            and original.get('completed') == original.get('total') == len(ids)
            and [c['id'] for c in original['cases']] == ids
            and all(c.get('passed') is True for c in original['cases'])
            and [c['id'] for c in current['cases']] == ids,
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_SCOPE')
    old_build, build = (review.linked(v['sourceObserverBuild']) for v in (oldq, q))
    old_processes, processes = original['processes'], current['processes']
    require(len(old_processes) == len(processes) == len(ids),
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_COMMAND')
    fixtures = []
    if role == 'sourceObserverBuild':
        commands = []
        for value, process in ((original, old_processes[0]), (current, processes[0])):
            command = list(process['command'])
            require(len(command) > 3 and command[1] == 'build' and '-o' in command
                    and review.local(command[command.index('-o') + 1]) == review.local(value['product']),
                    'ORIGINAL_PHASE_PROJECTION_REGISTRY_COMMAND')
            fixtures.append(command[2])
            command[command.index('-o') + 1] = '<observer-product>'
            commands.append(command)
        require(commands[0] == commands[1], 'ORIGINAL_PHASE_PROJECTION_REGISTRY_COMMAND')
    else:
        require(original['inputHashes'].get(str(review.local(oldq['sourceObserverBuild']['path'])), '').upper()
                    == oldq['sourceObserverBuild']['sha256'].upper()
                and original['inputHashes'].get(str(review.local(old_build['product'])), '').upper()
                    == old_build['productSha256'].upper()
                and original.get('registeredComparison') == oldq['registeredComparison'],
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_ORACLE')
        expected_profile = dict(maximumCaseSeconds=180, maximumAggregateSeconds=360, retryCount=0,
                                expectedDefinitions=oldq['registeredComparison']['managedTotal'])
        require(all(original.get(k) == current.get(k) == value for k, value in expected_profile.items()),
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_PROFILE')
        for old_process, process in zip(old_processes, processes):
            before, after = old_process['command'], process['command']
            require(len(before) == len(after) == 6
                    and review.local(before[0]) == review.local(old_build['product'])
                    and review.local(after[0]) == review.local(build['product'])
                    and before[1:] == after[1:], 'ORIGINAL_PHASE_PROJECTION_REGISTRY_COMMAND')
            fixtures.append(before[-1])
        require(all(0 <= p['durationMilliseconds'] <= 180000 for p in processes)
                and sum(p['durationMilliseconds'] for p in processes) <= 360000,
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_PROFILE')
    for name in fixtures:
        path = review.local(name)
        require(review.hashes.hash(path) == original['inputHashes'].get(str(path), '').upper(),
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_SOURCE')
    identity = ('prepared-registry-original-record', str(review.local(current_ref['path'])))
    require(identity not in seen, 'ORIGINAL_PHASE_PROJECTION_DUPLICATE_BUILD')
    seen.add(identity)
    return {'record': row['record'], 'cases': 0, 'specialProducer': True}


def _current_registry_original_record(review, row, oldq, q, original, current_ref, seen):
    """Check the original observer and outputs against the selected worktree."""
    roles = ('managedResult', 'sourceObserverBuild', 'nativeResult')
    old_roles = [k for k in roles if _same_reference(oldq[k], row['record'])]
    new_roles = [k for k in roles if _same_reference(q[k], current_ref)]
    require(len(old_roles) == 1 and old_roles == new_roles,
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_ROLE')
    role = old_roles[0]
    old_managed, managed = (review.linked(value['managedResult']) for value in (oldq, q))
    old_build, build = (review.linked(value['sourceObserverBuild']) for value in (oldq, q))
    old_native, native = (review.linked(value['nativeResult']) for value in (oldq, q))
    replay = 'historicalReplay' in q
    if replay:
        from verification_registry_history import verify_registry_history
        verify_registry_history(review, oldq, q, old_managed, managed, old_native, native, build)
    else:
        require(oldq['registeredComparison'] == q['registeredComparison'],
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_ORACLE')
    current = review.linked(current_ref)
    ids = [c['id'] for c in original['cases']]
    require(ids == [c['id'] for c in current['cases']]
            and all(r['status'] == 'passed' and r['completed'] == r['total'] == len(ids)
                    and r['inputsStable'] is True and r['processesStopped'] is True
                    and all(c['passed'] is True for c in r['cases']) for r in (original, current)),
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_SCOPE')

    from verification_focused_proof import closed_processes
    def streams(record, ref):
        return {Path(path).name: p for path, p in closed_processes(
            record, review.local(ref['path']), review.hashes).items()}

    before = streams(old_managed, oldq['managedResult'])['run.stdout']
    after = streams(managed, q['managedResult'])['run.stdout']
    expected = old_managed['cases'][0]['observation']
    actual = managed['cases'][0]['observation']
    require((replay or expected == actual)
            and expected == json.loads(review.local(before['stdoutPath']).read_bytes())
            and actual == json.loads(review.local(after['stdoutPath']).read_bytes())
            and before['command'][-1] == after['command'][-1] == 'registered-type-universe-named-vectors',
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_ORACLE')
    for records, qualification in (((old_build, old_native), oldq), ((build, native), q)):
        managed_ref = qualification['managedResult']
        require(all(r['inputHashes'].get(str(review.local(managed_ref['path'])), '').upper()
                    == managed_ref['sha256'].upper() for r in records),
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_ORACLE')

    old_native_streams = streams(old_native, oldq['nativeResult'])
    native_streams = streams(native, q['nativeResult'])
    for stream, mode in (('universe.stdout', 'universe-windows'), ('selection.stdout', 'registry-windows')):
        old_process, process = old_native_streams[stream], native_streams[stream]
        require((replay or old_process['stdoutSha256'] == process['stdoutSha256'])
                and old_process['command'][1] == process['command'][1] == mode
                and old_process['command'][3:5] == process['command'][3:5] == ['unused-cache', 'unused-staged'],
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_COMMAND')
        old_fixture, fixture = (review.local(p['command'][-1]) for p in (old_process, process))
        require(old_fixture.relative_to(review.root) == fixture.relative_to(review.source_root)
                and review.hashes.hash(old_fixture) == old_native['inputHashes'].get(str(old_fixture))
                == review.hashes.hash(fixture) == native['inputHashes'].get(str(fixture)),
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_SOURCE')
    require(all(old_native[k] == native[k] for k in
                ('maximumCaseSeconds', 'maximumAggregateSeconds', 'retryCount'))
            and (replay or old_native['expectedDefinitions'] == native['expectedDefinitions']),
            'ORIGINAL_PHASE_PROJECTION_REGISTRY_PROFILE')

    if role == 'sourceObserverBuild':
        comparison = review.linked(build['sourceComparison'])
        require(review.local(build['originalBuild']['path']) == review.local(oldq['sourceObserverBuild']['path'])
                and build['originalBuild']['sha256'] == oldq['sourceObserverBuild']['sha256']
                and build['originalCommandSourceOrderPreserved'] is True
                and comparison['status'] == 'compared-before-slg-edit'
                and comparison['managedProof'] == q['managedResult'],
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_COMMAND')
        old_cmd, cmd = old_build['processes'][0]['command'], build['processes'][0]['command']
        old_sources = [review.local(p).relative_to(review.root) for p in old_cmd[2:old_cmd.index('-o')]]
        sources = [review.local(p).relative_to(review.source_root) for p in cmd[2:cmd.index('-o')]]
        require(old_cmd[1] == cmd[1] == 'build'
                and [p for p in sources if p in set(old_sources)] == old_sources
                and [str(review.local(r['path'])) for r in comparison['currentObserverSources']]
                    == cmd[2:cmd.index('-o')]
                and all(build['inputHashes'].get(str(review.local(r['path']))) == r['sha256']
                        for r in comparison['currentObserverSources']),
                'ORIGINAL_PHASE_PROJECTION_REGISTRY_COMMAND')
        changes = q.get('observerProbeSourceChanges', {})
        reviewed_changes = set()
        for path in old_sources:
            if path.parts[:2] == ('scripts', 'probes'):
                before, after = (review.local(root / path) for root in (review.root, review.source_root))
                old_digest = old_build['inputHashes'].get(str(before))
                current_digest = review.hashes.hash(after)
                # The selected source bytes can also establish the original input
                # identity when they match the original execution's recorded hash.
                require(current_digest == build['inputHashes'].get(str(after)),
                        'ORIGINAL_PHASE_PROJECTION_REGISTRY_SOURCE')
                if old_digest == current_digest:
                    continue
                key = path.as_posix()
                require(path.parent == Path('scripts/probes/codegen-unit-stream')
                        and path.name in ('registry_context.slg', 'registry_uses.slg', 'registry_universe.slg')
                        and key in changes, 'ORIGINAL_PHASE_PROJECTION_REGISTRY_SOURCE')
                archived = changes[key]['original']
                require(review.hashes.hash(review.local(archived['path'])) == archived['sha256'] == old_digest
                        and review.local(changes[key]['current']['path']) == after
                        and changes[key]['current']['sha256'] == current_digest,
                        'ORIGINAL_PHASE_PROJECTION_REGISTRY_SOURCE')
                reviewed_changes.add(key)
        require(reviewed_changes == set(changes), 'ORIGINAL_PHASE_PROJECTION_REGISTRY_SOURCE')
    identity = ('prepared-registry-original-record', str(review.local(current_ref['path'])))
    require(identity not in seen, 'ORIGINAL_PHASE_PROJECTION_DUPLICATE_BUILD')
    seen.add(identity)
    return {'record': row['record'], 'cases': 0, 'specialProducer': True}


def _coroutine_original_record(review, row, reference, proof, original, seen):
    """Bind an original matrix to the complete current matrix for the same compiler kind."""
    from verification_coroutine_observations import coroutine_observations, coroutine_matrix_references
    projection = row['originalSpecialProjection']
    require(set(projection) in ({'kind', 'originalProof'}, {'kind', 'originalProof', 'historicalArchive'})
            and projection['kind'] == 'coroutine-matrix-record-v1'
            and len(row['proofs']) == 1 and 'selectedCaseIds' not in reference,
            'ORIGINAL_PHASE_PROJECTION_COROUTINE_KIND')
    old_proof = review.linked(projection['originalProof'])
    require(old_proof.get('status') == proof.get('status') == 'verified-original-coroutine-matrices-read-only'
            and old_proof.get('completed') == old_proof.get('total') == proof.get('completed') == proof.get('total') == 26,
            'ORIGINAL_PHASE_PROJECTION_COROUTINE_KIND')
    oldq, q = (review.linked(p['qualification']) for p in (old_proof, proof))
    old_refs, refs = (coroutine_matrix_references(value) for value in (oldq, q))
    current_ref = reference.get('currentExecutionRecord', row.get('currentExecutionRecord'))
    side = {'managed': 'managed', 'native': 'selfhost'}.get(original.get('compilerKind'))
    require(isinstance(current_ref, dict)
            and side in old_refs and side in refs
            and _same_reference(old_refs[side], row['record'])
            and _same_reference(refs[side], current_ref),
            'ORIGINAL_PHASE_PROJECTION_COROUTINE_ROLE')
    current = review.linked(current_ref)
    ids = [c['id'] for c in original['cases']]
    require(len(ids) == len(set(ids)) == 13 and [c['id'] for c in current['cases']] == ids
            and all(raw.get('status') == 'passed' and raw.get('compilerKind') == original['compilerKind']
                    and raw.get('completed') == raw.get('total') == 13
                    and raw.get('maximumCaseMilliseconds') == 180000
                    and (side == 'managed' or raw.get('maximumAggregateMilliseconds') == 900000)
                    and raw.get('compilerDrift') is False and raw.get('inputDrift') is False
                    and raw.get('failureIds') == raw.get('orphanProcessIds') == []
                    and all(c.get('passed') is True and 0 <= c.get('wholeCaseElapsedMilliseconds', 180001) <= 180000
                            for c in raw['cases']) for raw in (original, current)),
            'ORIGINAL_PHASE_PROJECTION_COROUTINE_SCOPE')
    fields = ('id', 'class', 'target', 'expectation', 'sourceSha256', 'compileExit', 'warningCount',
              'noteCount', 'diagnosticMatched', 'nativeExit', 'nativeExact', 'llvmAsExit', 'v004Exit',
              'allocationParity', 'passed', 'reusedFrom', 'controlledClockExact', 'claimsOriginalRealClockPassed')
    clock_fields = ('controlledClockExact', 'claimsOriginalRealClockPassed')
    for before, after in zip(original['cases'], current['cases']):
        compared = fields
        if (side == 'managed' and before['id'] == 'normal-parent-child-states'
                and all(before.get(field) is None for field in clock_fields)
                and any(after.get(field) is not None for field in clock_fields)):
            require(all(after.get(field) is True for field in clock_fields)
                    and before.get('nativeExact') is True and after.get('nativeExact') is True,
                    'ORIGINAL_PHASE_PROJECTION_COROUTINE_CLOCK')
            compared = fields[:-len(clock_fields)]
        require(all(before.get(field) == after.get(field) for field in compared),
                'ORIGINAL_PHASE_PROJECTION_COROUTINE_FACTS')
    archive_path = None
    if 'historicalArchive' in projection:
        archive = projection['historicalArchive']
        review.linked(archive)
        archive_path = review.local(archive['path'])
    origin = review.local(old_proof['qualification']['path'])
    key = (origin, archive_path, projection['originalProof']['sha256'])
    verified_history = getattr(review, '_verified_coroutine_history', {})
    if key not in verified_history:
        verified_history[key] = (coroutine_observations(origin) if archive_path is None
                                 else coroutine_observations(origin, historical_archive=archive_path))
        review._verified_coroutine_history = verified_history
    actual_old = verified_history[key]
    # Reader version metadata may advance; original runtime/source pins and all
    # rederived observations must remain identical to the immutable old proof.
    consumer = review.root / 'scripts/verification_coroutine_observations.py'
    require(all(isinstance(value.get('consumer'), dict) and set(value['consumer']) == {'path', 'sha256'}
                and review.local(value['consumer']['path']) == consumer for value in (old_proof, actual_old))
            and actual_old['consumer']['sha256'].upper() == review.hashes.hash(consumer)
            and {k: v for k, v in old_proof.items() if k != 'consumer'}
                == {k: v for k, v in actual_old.items() if k != 'consumer'},
            'ORIGINAL_PHASE_PROJECTION_COROUTINE_ORIGINAL_PROOF')
    identity = ('coroutine-original-record', str(review.local(current_ref['path'])))
    require(identity not in seen, 'ORIGINAL_PHASE_PROJECTION_DUPLICATE_BUILD')
    seen.add(identity)
    return {'record': row['record'], 'cases': 0, 'specialProducer': True, 'specialObservations': 13}


def _native_wrapper_original_record(review, row, reference, proof, original, seen):
    """Recheck the historical recipe, then bind its complete current exact run."""
    import copy
    from phase_native_producers import native_producer
    projection = row['originalSpecialProjection']
    require(set(projection) == {'kind', 'originalProof'}
            and projection['kind'] == 'native-exact-wrapper-record-v1'
            and len(row['proofs']) == 1 and 'selectedCaseIds' not in reference,
            'ORIGINAL_PHASE_PROJECTION_NATIVE_KIND')
    old_proof = review.linked(projection['originalProof'])
    current_ref = reference.get('currentExecutionRecord', row.get('currentExecutionRecord'))
    require(old_proof.get('status') == proof.get('status')
                == 'verified-original-native-exact-producer-observations'
            and isinstance(current_ref, dict)
            and _same_reference(old_proof['record'], row['record'])
            and _same_reference(proof['record'], current_ref),
            'ORIGINAL_PHASE_PROJECTION_NATIVE_RECORD')
    current = review.linked(current_ref)
    ids = [c['id'] for c in original['cases']]
    require(len(ids) == len(set(ids)) == 7
            and all([c['id'] for c in value['cases']] == ids for value in (current, old_proof, proof)),
            'ORIGINAL_PHASE_PROJECTION_NATIVE_CASE_SCOPE')
    identity = ('native-exact-wrapper-original-record', str(review.local(current_ref['path'])))
    require(identity not in seen, 'ORIGINAL_PHASE_PROJECTION_DUPLICATE_BUILD')
    command = review.linked(old_proof['cases'][0]['caseRecord'])['command']
    require(command.count('-Compiler') == 1 and command.index('-Compiler') + 1 < len(command),
            'ORIGINAL_PHASE_PROJECTION_NATIVE_ORIGINAL_COMPILER')
    compiler = review.local(command[command.index('-Compiler') + 1])
    batch = review.linked(old_proof['batch'])
    require(original['inputHashes'].get(str(compiler), '').upper() == batch['compilerSha256'].upper(),
            'ORIGINAL_PHASE_PROJECTION_NATIVE_ORIGINAL_COMPILER')
    # The original compiler identifies the immutable historical recipe only.
    # Its source/build is never promoted to current-source verification credit.
    subject = copy.copy(review)
    subject.manifest = copy.deepcopy(review.manifest)
    subject.manifest['compilerBinaries']['selfhost'] = {
        'path': str(compiler), 'sha256': batch['compilerSha256']}
    subject.manifest.pop('selfhostActualBuild', None)
    require(native_producer(subject, old_proof) == old_proof,
            'ORIGINAL_PHASE_PROJECTION_NATIVE_ORIGINAL_PROOF')
    seen.add(identity)
    return {'record': row['record'], 'cases': 0, 'specialProducer': True, 'specialObservations': 7}


def _cache_inputs_by_role(review, record, root, output, compiler):
    pins = {}
    for name, digest in record['inputHashes'].items():
        path = review.local(name)
        if path in (compiler, compiler.with_suffix('.dll')) or path.is_relative_to(output):
            continue
        if path.parent == compiler.parent:
            role = ('compiler-companion', path.name)
        elif path.is_relative_to(root):
            role = ('repository', path.relative_to(root).as_posix())
        else:
            role = ('external', str(path))
        require(role not in pins, 'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
        pins[role] = path, digest.upper()
    return pins


def _cache_managed_dependencies(path, compiler_name):
    descriptor = json.loads(path.read_bytes())
    require(set(descriptor) == {'runtimeTarget', 'compilationOptions', 'targets', 'libraries'}
            and len(descriptor['targets']) == len(descriptor['libraries']) == 1,
            'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
    target, = descriptor['targets']
    projects = descriptor['targets'][target]
    library, = descriptor['libraries']
    require(set(projects) == {library} and library.split('/', 1)[0] == compiler_name
            and descriptor['libraries'][library]['type'] == 'project',
            'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
    return (descriptor['runtimeTarget'], descriptor['compilationOptions'], target,
            projects[library], descriptor['libraries'][library])


def _cache_library_annotations(review, contract, previous, current):
    path = review.source_root / 'scripts/contracts/cache-stdlib-annotations.json'
    require(review.local(contract['path']) == path, 'ORIGINAL_PHASE_PROJECTION_CACHE_FACTS')
    plan = review.linked(contract)
    require(plan.get('schemaVersion') == 1 and bool(plan.get('sources')),
            'ORIGINAL_PHASE_PROJECTION_CACHE_FACTS')
    extra = {}
    for name, module in plan['sources'].items():
        require(name not in previous and current.get(name) == module['sha256']
                and module['annotations'] and not extra.keys() & module['annotations'].keys(),
                'ORIGINAL_PHASE_PROJECTION_CACHE_FACTS')
        extra.update(module['annotations'])
    return extra


CACHE_PRODUCER = 'scripts/verify-contextual-numeric-cache.py'
CACHE_SCHEMA12_REVIEW = 'scripts/contracts/evidence/current-cached-container-intrinsics-2026-12-16.json'


def _cache_producer_update(review, reference, path, digest):
    """Only the reviewed schema-12 reader may replace the archived cache producer."""
    code = 'ORIGINAL_PHASE_PROJECTION_CACHE_PRODUCER'
    require(isinstance(reference, dict) and reference.get('path') == CACHE_SCHEMA12_REVIEW
            and path == review.source_root / CACHE_PRODUCER and review.hashes.hash(path) == digest, code)
    proof = review.linked(reference)
    require(proof['status'] == 'passed' and proof['completed'] == proof['total'] == proof['passed'] > 0
            and {'path': CACHE_PRODUCER, 'sha256': digest} in proof['sources'], code)
    expected = {(side, scope) for side in ('managed', 'native')
                for scope in ('numeric', 'generic-closure', 'container-intrinsics')}
    expected.add(('native', 'link-failure'))
    for group in proof['cached']:
        record = review.linked(group['result'])
        folder = review.local(group['result']['path']).parent
        scope = group['scope']
        require(folder.name == scope, code)
        if record.get('compilerKind') == group['compiler']:
            scope = 'numeric'
        key = group['compiler'], scope
        ids = ['existing-cache-link-failure'] if scope == 'link-failure' else ['cold', 'warm']
        require(key in expected and record['status'] == 'passed'
                and record['inputsStable'] is True and record['processesStopped'] is True
                and record['inputHashes'].get(str(review.root / CACHE_PRODUCER)) == digest
                and record['completed'] == record['total'] == len(record['cases']) == len(ids)
                and [case['id'] for case in record['cases'] if case['passed'] is True] == ids, code)
        compiler = proof[group['compiler']]
        require(record['inputHashes'].get(str(review.root / compiler['path'])) == compiler['sha256'], code)
        expected.remove(key)
    require(not expected, code)


def _cache_original_record(review, row, reference, proof, original, seen):
    """Keep original cache cases, producer, facts and commands across relocation."""
    from verification_cache_observations import cache_observations
    projection = row['originalSpecialProjection']
    archive = projection.get('inputArchive')
    require(set(projection) == ({'kind', 'originalProof'} if archive is None
                                else {'kind', 'originalProof', 'inputArchive'})
            and projection['kind'] == 'cache-production-record-v1'
            and len(row['proofs']) == 1 and 'selectedCaseIds' not in reference,
            'ORIGINAL_PHASE_PROJECTION_CACHE_KIND')
    old_proof = review.linked(projection['originalProof'])
    require(old_proof.get('status') == proof.get('status') == 'verified-original-cache-production-read-only',
            'ORIGINAL_PHASE_PROJECTION_CACHE_ORIGINAL_PROOF')
    historical = review.local(old_proof['qualification']['path'])
    if archive is None:
        require(cache_observations(historical) == old_proof, 'ORIGINAL_PHASE_PROJECTION_CACHE_ORIGINAL_PROOF')
        q = review.linked(proof['qualification'])
    else:
        archive_record = review.linked(archive)
        key = (str(historical), archive['sha256'].upper())
        cache = getattr(review, '_verified_cache_archives', {})
        if key not in cache:
            cache[key] = cache_observations(historical, input_archive=archive)
            review._verified_cache_archives = cache
        require(cache[key] == old_proof, 'ORIGINAL_PHASE_PROJECTION_CACHE_ORIGINAL_PROOF')
        qualification = proof['qualification']
        q = review.linked({**qualification, 'path': str(review.source_root / qualification['path'])})
    oldq = review.linked(old_proof['qualification'])
    current_ref = reference.get('currentExecutionRecord', row.get('currentExecutionRecord'))
    require(isinstance(current_ref, dict), 'ORIGINAL_PHASE_PROJECTION_CACHE_ROLE')
    old_groups = [g for g in oldq['groups'] if _same_reference(g['result'], row['record'])]
    groups = [g for g in q['groups'] if _same_reference(g['result'], current_ref)]
    require(len(old_groups) == len(groups) == 1
            and (old_groups[0]['mode'], old_groups[0]['kind'])
                == (groups[0]['mode'], groups[0]['kind'])
            and groups[0]['mode'] in (('native',) if archive is None else ('managed', 'native'))
            and groups[0]['kind'] in ('numeric', 'generic-closure', 'link-failure'),
            'ORIGINAL_PHASE_PROJECTION_CACHE_ROLE')
    kind, mode = groups[0]['kind'], groups[0]['mode']
    current = review.linked(current_ref)
    roots = []
    for qualified in (oldq, q):
        numeric = [g for g in qualified['groups'] if (g['mode'], g['kind']) == (mode, 'numeric')]
        require(len(numeric) == 1, 'ORIGINAL_PHASE_PROJECTION_CACHE_ROLE')
        roots.append(review.local(numeric[0]['result']['path']).parent)
    ids = ['existing-cache-link-failure'] if kind == 'link-failure' else ['cold', 'warm']
    require(all(raw.get('status') == 'passed' and raw.get('inputsStable') is True
                and raw.get('processesStopped') is True and raw.get('completed') == raw.get('total') == len(ids)
                and [c['id'] for c in raw['cases']] == ids
                and all(c.get('passed') is True and c.get('wholeCaseBudgetSeconds') == 180
                        and 0 <= c.get('wholeCaseElapsedSeconds', 181) <= 180 for c in raw['cases'])
                for raw in (original, current)), 'ORIGINAL_PHASE_PROJECTION_CACHE_SCOPE')
    builds = [[p['command'][0] for p in raw['processes']
               if len(p['command']) > 1 and p['command'][1] == 'build'] for raw in (original, current)]
    require(all(len(set(b)) == 1 and len(b) == (1 if kind == 'link-failure' else 2) for b in builds),
            'ORIGINAL_PHASE_PROJECTION_CACHE_COMMAND')
    compiler = review.local(builds[1][0])
    review.compiler_reference({'path': str(compiler),
        'sha256': current['inputHashes'].get(str(compiler), '')}, 'managed' if mode == 'managed' else 'selfhost')
    producer = review.root / CACHE_PRODUCER
    saved = archive_record['inputs'].get(str(producer)) if archive is not None else None
    original_producer = review.local(saved['path']) if saved else producer
    require(original['inputHashes'].get(str(producer), '').upper() == review.hashes.hash(original_producer)
            and (not saved or (original_producer == review.local(archive['path']).parent / CACHE_PRODUCER
                               and saved['sha256'] == review.hashes.hash(original_producer))),
            'ORIGINAL_PHASE_PROJECTION_CACHE_PRODUCER')
    additions = {}
    if archive is None:
        for name, digest in original['inputHashes'].items():
            path = review.local(name)
            if path == review.local(builds[0][0]) or path.is_relative_to(roots[0]):
                continue
            require(current['inputHashes'].get(name, '').upper() == digest.upper()
                    and review.hashes.hash(path) == digest.upper(),
                    'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
    else:
        before = _cache_inputs_by_role(review, original, review.root, roots[0], review.local(builds[0][0]))
        after = _cache_inputs_by_role(review, current, review.source_root, roots[1], compiler)
        if 'stdlibRequalification' in q:
            from verification_stdlib_history import verify_library_transition
            comparison = review.linked(q['sourceComparison'])
            require(comparison.get('status') == 'compared-before-slg-edit'
                    and comparison['stdlibRequalification'] == q['stdlibRequalification']
                    and comparison['verifiedOriginalInputArchive'] == archive,
                    'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
            original_comparison = review.linked(comparison['sourceComparisonBeforeNative'])
            require(all(comparison.get(k) == v for k, v in original_comparison.items()),
                    'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
            libraries = verify_library_transition(review, original, current, q['stdlibRequalification'], archive)
            if (mode, kind) == ('managed', 'numeric') and 'additionalAnnotations' in comparison:
                additions = _cache_library_annotations(review, comparison['additionalAnnotations'], *libraries)
            # Compare all remaining roles as before. Only verified library
            # paths can differ in membership between these executions.
            for roles, library in zip((before, after), libraries):
                for path, digest in library.items():
                    pin = roles.pop(('repository', path), None)
                    require(pin is not None and pin[1] == digest, 'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
        require(before.keys() == after.keys(), 'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
        refreshed = q.get('requalifiedInputs', {})
        used_refreshes = set()
        if refreshed:
            comparison = review.linked(q['sourceComparison'])
            require(comparison['status'] == 'compared-before-slg-edit'
                    and comparison['requalifiedInputs'] == refreshed,
                    'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
        for role, (old_path, old_hash) in before.items():
            new_path, new_hash = after[role]
            if old_hash == new_hash:
                continue
            if role == ('repository', CACHE_PRODUCER):
                require(saved and 'stdlibRequalification' in q
                        and comparison.get('producerReview') == q.get('producerReview'),
                        'ORIGINAL_PHASE_PROJECTION_CACHE_PRODUCER')
                _cache_producer_update(review, q.get('producerReview'), new_path, new_hash)
                continue
            if mode == 'managed' and role == ('compiler-companion', compiler.with_suffix('.deps.json').name):
                require(review.hashes.hash(old_path) == old_hash and review.hashes.hash(new_path) == new_hash
                        and _cache_managed_dependencies(old_path, compiler.stem)
                            == _cache_managed_dependencies(new_path, compiler.stem),
                        'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
                continue
            historical_input = archive_record['inputs'].get(str(old_path))
            physical = review.local(historical_input['path']) if historical_input else old_path
            if role[0] == 'repository' and role[1] in refreshed:
                # These are restored build/lifecycle dependencies rather than
                # the cache fixtures or their outcome oracles. The current
                # producer ran both cache paths and the publication control.
                require(role[1] in ('scripts/completed_artifact_plan.py', 'stdlib/std/net/quic/protection.slg')
                        and historical_input is not None
                        and review.hashes.hash(physical) == historical_input['sha256'] == old_hash
                        and review.local(refreshed[role[1]]['path']) == new_path
                        and review.hashes.hash(new_path) == refreshed[role[1]]['sha256'] == new_hash,
                        'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
                used_refreshes.add(role[1])
                continue
            require(old_path.suffix in ('.py', '.ps1', '.txt')
                    and review.hashes.hash(physical) == old_hash
                    and review.hashes.hash(new_path) == new_hash
                    and physical.read_bytes().replace(b'\r\n', b'\n') == new_path.read_bytes().replace(b'\r\n', b'\n'),
                    'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')
        require(used_refreshes == set(refreshed), 'ORIGINAL_PHASE_PROJECTION_CACHE_SOURCE')

    def commands(raw, owned_root, selected, repo):
        result = []
        for process in raw['processes']:
            command = []
            for argument in process['command']:
                path = Path(argument)
                if argument == selected:
                    command.append('<compiler>')
                elif path.is_absolute() and review.local(argument).is_relative_to(owned_root):
                    command.append('<owned>/' + review.local(argument).relative_to(owned_root).as_posix())
                elif archive is not None and path.is_absolute() and path.resolve().is_relative_to(repo):
                    command.append('<repository>/' + path.resolve().relative_to(repo).as_posix())
                else:
                    command.append(argument)
            result.append((command, process['exit']))
        return result

    require(commands(original, roots[0], builds[0][0], review.root)
            == commands(current, roots[1], builds[1][0], review.source_root),
            'ORIGINAL_PHASE_PROJECTION_CACHE_COMMAND')
    fields = {'numeric': ('numericAnnotations', 'mainModule', 'runStdout'),
              'generic-closure': ('helperSha256', 'stdoutMatchesExpected'),
              'link-failure': ('expectedBuildExit', 'expectedToolExit', 'expectedTool', 'preserved')}[kind]
    for before, after in zip(original['cases'], current['cases'], strict=True):
        if additions:
            # Older annotations (including those in the original library) must
            # all survive unchanged. Require every added key on cold and warm.
            previous = before['numericAnnotations']
            require(not previous.keys() & additions.keys(), 'ORIGINAL_PHASE_PROJECTION_CACHE_FACTS')
            before = dict(before, numericAnnotations={**previous, **additions})
        require(all(field in before and before[field] == after.get(field) for field in fields),
                'ORIGINAL_PHASE_PROJECTION_CACHE_FACTS')
    identity = ('cache-production-original-record', str(review.local(current_ref['path'])))
    require(identity not in seen, 'ORIGINAL_PHASE_PROJECTION_DUPLICATE_BUILD')
    seen.add(identity)
    return {'record': row['record'], 'cases': 0, 'specialProducer': True, 'specialObservations': len(ids)}


def _command_plan_original_record(review, row, reference, proof, original, seen):
    """Relocate a negative plan without changing its original test contract."""
    from source_phase_context import authority
    projection = row['originalSpecialProjection']
    require(set(projection) == {'kind', 'originalProof'}
            and projection['kind'] == 'original-negative-command-plan-v1'
            and len(row['proofs']) == 1 and 'selectedCaseIds' not in reference,
            'ORIGINAL_PHASE_PROJECTION_COMMAND_KIND')
    old_proof = review.linked(projection['originalProof'])
    current_ref = reference.get('currentExecutionRecord', row.get('currentExecutionRecord'))
    require(old_proof.get('status') == proof.get('status')
                == 'verified-original-focused-command-plan-read-only'
            and isinstance(current_ref, dict)
            and _same_reference(old_proof['record'], row['record'])
            and _same_reference(proof['record'], current_ref),
            'ORIGINAL_PHASE_PROJECTION_COMMAND_KIND')
    old_plan, plan = (review.linked(p['plan']) for p in (old_proof, proof))
    current = review.linked(current_ref)
    require(original.get('inputHashes', {}).get(str(review.local(old_proof['plan']['path'])), '').upper()
                == old_proof['plan']['sha256'].upper(), 'ORIGINAL_PHASE_PROJECTION_COMMAND_CONTRACT')
    require(old_plan.get('schemaVersion') == plan.get('schemaVersion') == 1
            and old_plan.get('mode') == plan.get('mode') == 'paired'
            and old_plan.get('totalBudgetSeconds') == plan.get('totalBudgetSeconds')
            and all(record.get('maximumCaseSeconds') == 180
                    and record.get('maximumAggregateSeconds') == plan['totalBudgetSeconds']
                    and record.get('retryCount', 0) == 0 for record in (original, current)),
            'ORIGINAL_PHASE_PROJECTION_COMMAND_PROFILE')
    old_groups, groups = old_plan['cases'], plan['cases']
    ids = [g['case']['id'] for g in old_groups]
    require(bool(ids) and len(set(ids)) == len(ids)
            and [g['case']['id'] for g in groups] == ids
            and old_plan['total'] == plan['total'] == len(ids)
            and all(record.get('status') == 'passed' and record.get('inputsStable') is True
                    and record.get('processesStopped') is True
                    and record.get('completed') == record.get('total') == len(ids)
                    and [c['id'] for c in record['cases']] == ids
                    and all(c.get('passed') is True for c in record['cases'])
                    and len(record['processes']) == len(ids) for record in (original, current)),
            'ORIGINAL_PHASE_PROJECTION_COMMAND_SCOPE')
    for before, after, old_process in zip(old_groups, groups, original['processes']):
        old_case, case = before['case'], after['case']
        require(not old_case.get('requireNoLlvm') or case.get('requireNoLlvm') is True,
                'ORIGINAL_PHASE_PROJECTION_COMMAND_NO_LLVM')
        case_fields = {'source', 'requireNoLlvm'}
        require({k: v for k, v in old_case.items() if k not in case_fields}
                    == {k: v for k, v in case.items() if k not in case_fields}
                and case.get('expectedBuildExit') == 1,
                'ORIGINAL_PHASE_PROJECTION_COMMAND_CASE')
        require(len(before['steps']) == len(after['steps']) == 1,
                'ORIGINAL_PHASE_PROJECTION_COMMAND_ARGUMENTS')
        old_step, step = before['steps'][0], after['steps'][0]
        require(old_step['kind'] == step['kind'] == 'build'
                and old_step['expectedExit'] == step['expectedExit'] == 1
                and old_process['command'] == old_step['command'] and old_process['exit'] == 1,
                'ORIGINAL_PHASE_PROJECTION_COMMAND_ARGUMENTS')
        commands = [list(s['command']) for s in (old_step, step)]
        selected = review.local(commands[1][0])
        review.compiler_reference({'path': str(selected),
            'sha256': current['inputHashes'].get(str(selected), '')}, 'selfhost')
        source_paths = (review.local(review.root / old_case['source']),
                        review.local(review.source_root / case['source']))
        roots = (review.root, review.source_root)
        for command, static_plan, source, root in zip(commands, (old_plan, plan), source_paths, roots):
            require(len(command) > 4 and command[1] == 'build'
                    and review.local(command[2]) == source
                    and command.count('-o') == 1,
                    'ORIGINAL_PHASE_PROJECTION_COMMAND_ARGUMENTS')
            out_index = command.index('-o') + 1
            require(review.local(command[out_index]).is_relative_to(
                review.local(static_plan['output']) / case['id']),
                'ORIGINAL_PHASE_PROJECTION_COMMAND_ARGUMENTS')
            command[0], command[out_index] = '<compiler>', '<owned-output>'
            command[2] = source.relative_to(root).as_posix()
            for flag in ('--llvm', '--stdlib'):
                if flag in command:
                    arg = command.index(flag) + 1
                    command[arg] = review.local(command[arg]).relative_to(root).as_posix()
        require(commands[0] == commands[1], 'ORIGINAL_PHASE_PROJECTION_COMMAND_ARGUMENTS')
        old_source, source = source_paths
        require(review.hashes.hash(old_source) == original['inputHashes'].get(str(old_source), '').upper()
                and review.hashes.hash(source) == current['inputHashes'].get(str(source), '').upper()
                and old_source.read_bytes().replace(b'\r\n', b'\n') == source.read_bytes().replace(b'\r\n', b'\n'),
                'ORIGINAL_PHASE_PROJECTION_COMMAND_SOURCE')
        logs = []
        for static_plan, raw, static_step in ((old_plan, original, old_step), (plan, current, step)):
            name = str(review.local(static_step['originalLog']).with_suffix('.stderr'))
            digest = static_plan['inputHashes'].get(name, '').upper()
            require(bool(digest) and raw['inputHashes'].get(name, '').upper() == digest,
                    'ORIGINAL_PHASE_PROJECTION_COMMAND_ORACLE')
            preserved = authority.phase_input_file(review.root, name, digest)
            require(review.hashes.hash(preserved) == digest, 'ORIGINAL_PHASE_PROJECTION_COMMAND_ORACLE')
            logs.append((digest, preserved.read_bytes().replace(b'\r\n', b'\n')))
        require(logs[0] == logs[1], 'ORIGINAL_PHASE_PROJECTION_COMMAND_ORACLE')
        stderr_digest = old_process.get('stderrSha256')
        if stderr_digest is None:
            stderr_digest = review.hashes.hash(review.local(old_process['stderrPath']))
        old_stderr = authority.phase_input_file(review.root, old_process['stderrPath'], stderr_digest)
        require(old_stderr.read_bytes().replace(b'\r\n', b'\n') == logs[0][1],
                'ORIGINAL_PHASE_PROJECTION_COMMAND_ORACLE')
    identity = ('original-negative-command-plan', str(review.local(current_ref['path'])))
    require(identity not in seen, 'ORIGINAL_PHASE_PROJECTION_DUPLICATE_BUILD')
    seen.add(identity)
    return {'record': row['record'], 'cases': 0, 'specialProducer': True, 'specialObservations': len(ids)}


def _retained_sdk_diagnostic(review, reference, original_case):
    """Recover an SDK rejection from the current compiler's frozen batch."""
    failure = 'ORIGINAL_PHASE_PROJECTION_SDK_RETAINED_DIAGNOSTIC'
    case_id = reference['id']
    batch = review.linked(reference['batch'])
    child = review.linked(reference['result'])
    owner = review.local(reference['batch']['path']).parent
    child_path = review.local(reference['result']['path'])
    require(case_id == original_case['id'] and case_id.startswith('diagnostic/')
            and review.local(batch['outputDirectory']) == owner and child_path.is_relative_to(owner / 'cases')
            and batch['status'] == 'passed' and batch['inputsStable'] is True and batch['processesStopped'] is True
            and batch['target'] == 'windows-x64' and batch['verificationScope'] == 'regression'
            and batch['completed'] == batch['total'] == len(batch['cases'])
            and [case['id'] for case in batch['cases']] == batch['selectedCatalog']
            and child['id'] == case_id and child['status'] == 'passed', failure)
    review.runtime_compiler_pin(batch, 'managed')
    found = [case for case in batch['cases'] if case['id'] == case_id]
    require(len(found) == 1, failure)
    case = found[0]
    require(review.local(case['resultPath']) == child_path
            and case['resultSha256'] == reference['result']['sha256']
            and case['oracle'] == child['oracle']
            and case['requiresSelfHostCompiler'] is child['requiresSelfHostCompiler'] is False
            and len(case['processes']) == len(child['processes']) == 1, failure)
    build = child['processes'][0]
    index = case['processes'][0]
    require(type(index) is int and 0 <= index < len(batch['processes']), failure)
    require(all(build.get(key) == value for key, value in batch['processes'][index].items())
            and build['case'] == case_id and build['role'] == 'compile' and build['exit'] == build['actualExit'] != 0
            and build['shutdownConfirmed'] is True and build.get('error') is None
            and build.get('input') is None and build.get('environment') is None, failure)

    fixture_root = review.local(build['workingDirectory'])
    source = review.local(reference['source']['path'])
    oracle = review.local(reference['expected']['path'])
    require(source == fixture_root / ('examples/regression/' + case_id.replace('diagnostic/', 'diagnostics/') + '.slg')
            and oracle == source.with_suffix('.stderr.contains.txt')
            and case['oracle'] == {'kind': 'compiler-diagnostic', 'expectedPath': str(oracle),
                                   'requiredLlvmAssertions': False}, failure)
    for label, path in (('source', source), ('expected', oracle)):
        require(review.hashes.hash(path) == batch['fixtureInputHashes'].get(str(path))
                == batch['inputHashes'].get(str(path)) == reference[label]['sha256'], failure)
    compiler = review.local(review.source_root / review.manifest['compilerBinaries']['managed']['path'])
    command = build['command']
    require(command[:5] == ['dotnet', str(compiler), 'build', str(source), '-o']
            and review.local(command[5]).is_relative_to(owner / 'compiler-artifacts')
            and command[6:] == ['--target', 'windows-x64', '--llvm', str(fixture_root / '.tools/llvm-22.1.8')]
            and build['commandInputHashes'] == {
                str(compiler): review.hashes.hash(compiler), str(source): reference['source']['sha256']}, failure)
    output = []
    for stream in ('stdout', 'stderr'):
        path = review.local(build[stream + 'Path'])
        linked = reference['verifiedRawStreams'][stream]
        require(path.is_relative_to(child_path.parent) and review.local(linked['path']) == path
                and review.hashes.hash(path) == build[stream + 'Sha256'] == linked['sha256'], failure)
        output.append(_text(path))
    require(bool(_text(oracle).strip()) and _text(oracle).strip() in ''.join(output), failure)
    return case, batch, fixture_root


def _sdk_original_record(review, row, reference, proof, original, seen):
    """Keep the original SDK fixtures and recipes while selecting a new compiler."""
    projection = row['originalSpecialProjection']
    require(set(projection) - {'retainedFrozenDiagnostics'} == {'kind', 'originalProof'}
            and 'selectedCaseIds' not in reference,
            'ORIGINAL_PHASE_PROJECTION_SDK_KIND')
    old_proof = review.linked(projection['originalProof'])
    current_ref = reference.get('currentExecutionRecord', row.get('currentExecutionRecord'))
    require(old_proof.get('status') == proof.get('status') == 'verified-original-sdk-simple-observations'
            and isinstance(current_ref, dict) and _same_reference(old_proof['record'], row['record'])
            and _same_reference(proof['record'], current_ref), 'ORIGINAL_PHASE_PROJECTION_SDK_RECORD')
    current = review.linked(current_ref)
    proof_root = (review.source_root if review.local(reference['path']).is_relative_to(review.source_root)
                  else review.root)

    def profile(command, root):
        tail = list(command[6:])
        llvm = tail.index('--llvm') + 1
        tail[llvm] = review.local(tail[llvm]).relative_to(root).as_posix()
        return command[:1], command[2], command[4], tail

    ids = original['selectedCatalog']
    current_ids = current['selectedCatalog']
    retained = projection.get('retainedFrozenDiagnostics', [])
    retained_ids = [entry['id'] for entry in retained]
    require(bool(ids) and len(ids) == len(set(ids))
            and len(retained_ids) == len(set(retained_ids)) and set(retained_ids) <= set(ids)
            and current_ids == [case_id for case_id in ids if case_id not in retained_ids]
            and all(r.get('status') == 'passed' and r.get('inputsStable') is True
                    and r.get('processesStopped') is True and r.get('target') == 'windows-x64'
                    and r.get('verificationScope') == 'regression' and r['completed'] == r['total'] == len(expected)
                    and [c['id'] for c in r['cases']] == expected
                    for r, expected in ((original, ids), (current, current_ids)))
            and all(p['completed'] == p['total'] == len(expected) and [c['id'] for c in p['observations']] == expected
                    for p, expected in ((old_proof, ids), (proof, current_ids))), 'ORIGINAL_PHASE_PROJECTION_SDK_SCOPE')
    by_id = {case['id']: (case, current, proof_root) for case in current['cases']}
    old_by_id = {case['id']: case for case in original['cases']}
    for saved in retained:
        by_id[saved['id']] = _retained_sdk_diagnostic(review, saved, old_by_id[saved['id']])
    identities = {('sdk-original-record', str(review.local(current_ref['path'])))}
    for old_case in original['cases']:
        case, current_batch, current_root = by_id[old_case['id']]
        old_oracle, oracle = (item['oracle'] for item in (old_case, case))
        old_expected, expected = (review.local(item['expectedPath']) for item in (old_oracle, oracle))
        require(old_case['status'] == case['status'] == 'passed'
                and {k: v for k, v in old_oracle.items() if k != 'expectedPath'}
                    == {k: v for k, v in oracle.items() if k != 'expectedPath'}
                and old_expected.relative_to(review.root) == expected.relative_to(current_root)
                and old_case['requiresSelfHostCompiler'] is case['requiresSelfHostCompiler'] is False,
                'ORIGINAL_PHASE_PROJECTION_SDK_ORACLE')
        old_build, build = (record['processes'][item['processes'][0]]
                            for record, item in ((original, old_case), (current_batch, case)))
        old_command, command = old_build['command'], build['command']
        require(old_build['role'] == build['role'] == 'compile' and old_build['exit'] == build['exit']
                and old_command[0] == command[0] == 'dotnet' and old_command[2] == 'build'
                and old_command[4] == '-o' and '--llvm' in old_command[6:] and '--llvm' in command[6:]
                and profile(old_command, review.root) == profile(command, current_root),
                'ORIGINAL_PHASE_PROJECTION_SDK_PROFILE')
        for before, after in ((review.local(old_command[3]), review.local(command[3])), (old_expected, expected)):
            require(before.relative_to(review.root) == after.relative_to(current_root)
                    and original['fixtureInputHashes'].get(str(before), '').upper() == review.hashes.hash(before)
                    and current_batch['fixtureInputHashes'].get(str(after), '').upper() == review.hashes.hash(after)
                    and before.read_bytes().replace(b'\r\n', b'\n') == after.read_bytes().replace(b'\r\n', b'\n'),
                    'ORIGINAL_PHASE_PROJECTION_SDK_INPUT')
        identities.add(('generic-build', str(review.local(build['stdoutPath'])), build['startedAtUtc']))
    require(len(identities) == len(ids) + 1 and not (identities & seen),
            'ORIGINAL_PHASE_PROJECTION_DUPLICATE_BUILD')
    seen.update(identities)
    return {'record': row['record'], 'cases': 0, 'specialProducer': True, 'specialObservations': len(ids)}


def verify_original_record(review, row, seen):
    """Verify a whole original record; return no phase-completion credit."""
    original_ref = row['record']
    original = review.linked(original_ref)
    proofs = [(ref, review.verify_proof(ref)) for ref in row['proofs']]
    require(bool(proofs), 'ORIGINAL_PHASE_DIRECT_RECORD_UNPROVED')
    if any(p['status'] != 'verified-original-generic-observation-set' for _, p in proofs):
        if 'originalSpecialProjection' in row:
            require(len(proofs) == 1, 'ORIGINAL_PHASE_PROJECTION_LIBRARY_SCOPE')
            if row['originalSpecialProjection'].get('kind') == 'coroutine-matrix-record-v1':
                return _coroutine_original_record(review, row, *proofs[0], original, seen)
            if row['originalSpecialProjection'].get('kind') == 'native-exact-wrapper-record-v1':
                return _native_wrapper_original_record(review, row, *proofs[0], original, seen)
            if row['originalSpecialProjection'].get('kind') == 'cache-production-record-v1':
                return _cache_original_record(review, row, *proofs[0], original, seen)
            if row['originalSpecialProjection'].get('kind') == 'original-negative-command-plan-v1':
                return _command_plan_original_record(review, row, *proofs[0], original, seen)
            if row['originalSpecialProjection'].get('kind') == 'prepared-registry-record-v1':
                return _registry_original_record(review, row, *proofs[0], original, seen)
            if row['originalSpecialProjection'].get('kind') == 'sdk-simple-record-v1':
                return _sdk_original_record(review, row, *proofs[0], original, seen)
            return _library_original_record(review, row, *proofs[0], original, seen)
        require(all(any(_same_reference(original_ref, r) for r in review.proof_records(p))
                    for _, p in proofs), 'ORIGINAL_PHASE_RECORD_NOT_IN_PROOF')
        return {'record': original_ref, 'cases': 0, 'specialProducer': True}
    reuse = row.get('originalObservationReuse')
    shared = {}
    if reuse is not None:
        require(isinstance(reuse, dict) and set(reuse) == {'kind', 'cases'}
                and reuse['kind'] == 'identical-case-across-original-scopes-v1'
                and isinstance(reuse['cases'], list) and bool(reuse['cases']),
                'ORIGINAL_PHASE_PROJECTION_SHARED_BUILD')
        for item in reuse['cases']:
            require(isinstance(item, dict)
                    and set(item) == {'currentCaseId', 'originalCaseId', 'fromOriginalRecord'}
                    and item['currentCaseId'] not in shared,
                    'ORIGINAL_PHASE_PROJECTION_SHARED_BUILD')
            review.linked(item['fromOriginalRecord'])
            shared[item['currentCaseId']] = item
    covered, shared_used, completed = set(), set(), 0

    def owner_key(identity, owner, producer, current_id, original_id):
        return ('generic-original-owner', *identity[1:],
                str(review.local(owner['path'])).casefold(), owner['sha256'].upper(),
                str(review.local(producer['path'])).casefold(), producer['sha256'].upper(),
                current_id, original_id)
    original_contract = None
    for reference, proof in proofs:
        current_ref = reference.get('currentExecutionRecord', row.get('currentExecutionRecord', original_ref))
        observed = [r for r in proof['records'] if _same_reference(r['record'], current_ref)]
        require(len(observed) == 1, 'ORIGINAL_PHASE_RECORD_NOT_IN_PROOF')
        proof_root = (review.source_root if review.local(reference['path']).is_relative_to(review.source_root)
                      else review.root)
        manifest = proof['manifest']
        plan = review.linked({**manifest, 'path': str(proof_root / manifest['path'])})
        items = [r for r in plan['records'] if _same_reference(r['record'], current_ref)]
        require(len(items) == 1, 'ORIGINAL_PHASE_RECORD_NOT_IN_PROOF')
        item = items[0]
        retained_frozen = 'retainedFrozenCases' in item
        current_contract = review.linked(item['contract'])
        current = review.linked(current_ref)
        old_contract_ref = row.get('originalContract')
        if old_contract_ref is None and _same_reference(current_ref, original_ref):
            old_contract_ref = item['contract']
        require(isinstance(old_contract_ref, dict), 'ORIGINAL_PHASE_PROJECTION_ORIGINAL_CONTRACT')
        old_contract = review.linked(old_contract_ref)
        require(original.get('inputHashes', {}).get(str(review.local(old_contract_ref['path'])), '').upper()
                == old_contract_ref['sha256'].upper(), 'ORIGINAL_PHASE_PROJECTION_ORIGINAL_CONTRACT')
        require(original_contract is None or original_contract == old_contract,
                'ORIGINAL_PHASE_PROJECTION_ORIGINAL_CONTRACT')
        original_contract = old_contract
        require(original.get('status') == 'passed' and original.get('inputsStable') is True
                and original.get('processesStopped') is True
                and original.get('mode') == item['mode'] == current.get('mode'),
                'ORIGINAL_PHASE_PROJECTION_ORIGINAL_RECORD')
        old_ids = [c['id'] for c in old_contract['cases']]
        require(len(old_ids) == len(set(old_ids))
                and original.get('completed') == original.get('total') == len(old_ids)
                and [c['id'] for c in original['cases']] == old_ids,
                'ORIGINAL_PHASE_PROJECTION_ORIGINAL_RECORD')
        require(all(old_contract.get(k) == current_contract.get(k) for k in PROFILES),
                'ORIGINAL_PHASE_PROJECTION_PROFILE')
        _verify_managed_epoch(review, original, current, old_contract, current_contract,
                              retained_frozen=retained_frozen)
        changed = {k for k in set(old_contract) | set(current_contract)
                   if old_contract.get(k) != current_contract.get(k)}
        require(changed <= METADATA | set(PROFILES) | {MANAGED_COMPILER_PIN, 'cases', 'runtimeInputFiles',
                                                     'formatCheckSources', 'expectedPolicyCorrection'},
                'ORIGINAL_PHASE_PROJECTION_CONTRACT_FIELD')
        selected = reference.get('selectedCaseIds', observed[0]['caseIds'])
        require(bool(selected) and len(selected) == len(set(selected))
                and set(selected) <= set(observed[0]['caseIds']), 'ORIGINAL_PHASE_PROJECTION_SELECTION')
        mappings = reference.get('caseMappings', row.get('originalCaseMappings', []))
        aliases = {}
        for mapping in mappings:
            key = mapping['currentCaseId']
            require(key not in aliases, 'ORIGINAL_PHASE_PROJECTION_CASE_MAPPING')
            aliases[key] = mapping['originalCaseId']
        projection = row.get('originalProjection', {})
        require(isinstance(projection, dict)
                and set(projection) <= {'kind', 'terminalMarker', 'productionDependencies', 'metadataOnlyInputs',
                                        'productionSourceComparison', 'archivedWindowsLinkPolicyCorrection',
                                        'originalMetadataSources', 'windowsSocketImportReview',
                                        'originalFixtureSources'},
                'ORIGINAL_PHASE_PROJECTION_KIND')
        production = projection.get('productionDependencies', [])
        require(isinstance(production, list) and all(isinstance(x, str) for x in production)
                and len(production) == len(set(production)), 'ORIGINAL_PHASE_PROJECTION_PRODUCTION_ROLE')
        metadata = projection.get('metadataOnlyInputs', [])
        require(isinstance(metadata, list) and all(isinstance(x, str) for x in metadata)
                and len(metadata) == len(set(metadata)), 'ORIGINAL_PHASE_PROJECTION_RUNTIME_INPUT')
        kind = projection.get('kind', 'exact-case-v1')
        require(kind in ('exact-case-v1', 'labelled-call-superset-v1'),
                'ORIGINAL_PHASE_PROJECTION_KIND')
        if 'originalFixtureSources' in projection:
            retained = projection['originalFixtureSources']
            require(kind == 'exact-case-v1' and isinstance(retained, dict) and bool(retained)
                    and set(retained) <= {c['source'] for c in old_contract['cases']},
                    'ORIGINAL_PHASE_PROJECTION_FIXTURE_SOURCE')
        reviewed = _reviewed_production_inputs(review, original, old_contract_ref, item['contract'],
                                               current_contract['cases'], projection.get('productionSourceComparison'))
        link_expectation = _windows_link_policy_expectation(review, old_contract, current_contract, reviewed,
                                                           projection.get('archivedWindowsLinkPolicyCorrection'),
                                                           projection.get('windowsSocketImportReview'))
        _format_inputs(review, original_ref, original, old_contract, current_contract, projection, reviewed)
        for cid in selected:
            oid = aliases.get(cid, cid)
            require(oid in old_ids, 'ORIGINAL_PHASE_PROJECTION_CASE_MAPPING')
            require(oid not in covered, 'ORIGINAL_PHASE_PROJECTION_DUPLICATE_CASE')
            old_case = next(c for c in old_contract['cases'] if c['id'] == oid)
            case = next(c for c in current_contract['cases'] if c['id'] == cid)
            if link_expectation is not None and oid == link_expectation[0]:
                old_case = {**old_case, 'stdout': link_expectation[1]}
            excluded = {'id', 'source', 'additionalSources', 'requireNoLlvm'}
            if kind == 'labelled-call-superset-v1':
                excluded.add('stdout')
            require({k:v for k,v in old_case.items() if k not in excluded}
                    == {k:v for k,v in case.items() if k not in excluded},
                    'ORIGINAL_PHASE_PROJECTION_ORACLE')
            require(not old_case.get('requireNoLlvm') or case.get('requireNoLlvm') is True,
                    'ORIGINAL_PHASE_PROJECTION_NO_LLVM')
            source = review.local(review.source_root / case['source'])
            old_source, old_hash = _fixture_source(review, original, old_case['source'], source, projection)
            source_hash = review.hashes.hash(source)
            old_additional = [_additional_file(review, original, x, projection, reviewed)[1]
                              for x in old_case.get('additionalSources', [])]
            additional = [review.hashes.hash(review.local(review.source_root / x))
                          for x in case.get('additionalSources', [])]
            if kind == 'exact-case-v1':
                require(source_hash == old_hash and additional == old_additional,
                        'ORIGINAL_PHASE_PROJECTION_SOURCE_CHANGED')
            else:
                remaining = iter(additional)
                require(all(any(value == wanted for value in remaining) for wanted in old_additional),
                        'ORIGINAL_PHASE_PROJECTION_SOURCE_CHANGED')
                _metadata_only_sources(review, original, old_case, projection)
                _superset(_text(old_source), _text(source), old_case, case, projection)
            _runtime_inputs(review, original, old_contract, current_contract, old_case, case, projection, reviewed)
            if retained_frozen:
                # Use the actual compile identity so the wrapper cannot make a
                # second claim on the same frozen diagnostic process.
                process = next(c['observedProcess'] for c in current['cases'] if c['id'] == cid)
                stream = Path(process['stdoutPath']).resolve()
            else:
                stream = review.local(current_ref['path']).parent / cid / 'build.stdout'
                processes = [p for p in current['processes'] if Path(p['stdoutPath']).resolve() == stream]
                require(len(processes) == 1, 'ORIGINAL_PHASE_PROJECTION_BUILD_PROCESS')
                process = processes[0]
            identity = ('generic-build', str(stream), process['startedAtUtc'])
            if identity in seen:
                require(cid in shared, 'ORIGINAL_PHASE_PROJECTION_DUPLICATE_BUILD')
                previous = shared[cid]
                owner = previous['fromOriginalRecord']
                original_key = (str(review.local(original_ref['path'])).casefold(),
                                original_ref['sha256'].upper())
                require(kind == 'exact-case-v1' and not _same_reference(owner, original_ref)
                        and not any(x[0] == 'generic-original-owner' and x[1:3] == identity[1:]
                                    and x[3:5] == original_key for x in seen)
                        and owner_key(identity, owner, current_ref, cid, previous['originalCaseId']) in seen,
                        'ORIGINAL_PHASE_PROJECTION_SHARED_BUILD')
                shared_used.add(cid)
            seen.add(identity)
            seen.add(owner_key(identity, original_ref, current_ref, cid, oid))
            covered.add(oid)
            completed += 1
    require(covered == {c['id'] for c in original_contract['cases']},
            'ORIGINAL_PHASE_PROJECTION_INCOMPLETE')
    require(shared_used == set(shared), 'ORIGINAL_PHASE_PROJECTION_SHARED_BUILD')
    return {'record': original_ref, 'cases': completed, 'sharedCases': len(shared_used),
            'specialProducer': False}
