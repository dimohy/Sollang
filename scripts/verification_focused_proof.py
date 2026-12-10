"""Check current, exact-case evidence emitted by the focused compiler runner."""
import hashlib
import json
import importlib.util
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def normalized_references(value, pointer=''):
    """Read the repository's explicit reference shapes with portable separators."""
    import re
    from verification_observations import require
    if isinstance(value, dict):
        for path_key, hash_key in (('path', 'sha256'), ('resultPath', 'sha256'), ('result', 'resultSha256')):
            name = value.get(path_key)
            if path_key in value and hash_key in value:
                require(isinstance(name, str) and bool(name), 'REFERENCE_PATH_INVALID')
                digest = value[hash_key]
                require(isinstance(digest, str) and re.fullmatch('[0-9A-Fa-f]{64}', digest), 'REFERENCE_DIGEST_INVALID')
                yield {'path': name.replace('\\', '/'), 'sha256': digest.upper(), 'pointer': pointer or '/'}
        for key, child in value.items():
            escaped = str(key).replace('~', '~0').replace('/', '~1')
            yield from normalized_references(child, pointer + '/' + escaped)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from normalized_references(child, pointer + '/' + str(index))


def reference_inventory(intake_path, prefix, *, root=ROOT):
    """Inventory declared result references; never claim transitive coverage."""
    import os
    from verification_observations import InputSnapshot, require
    root, intake_path = Path(root).resolve(), Path(intake_path).resolve()
    prefix = (root / prefix).resolve()
    require(prefix.is_relative_to(root / 'artifacts/verification/runs')
            and prefix != root / 'artifacts/verification/runs', 'REFERENCE_PREFIX_OUTSIDE_SCOPE')
    hashes = InputSnapshot()
    hashes.hash(intake_path)
    intake = read(intake_path)
    providers = intake['qualificationProviders']
    require(bool(providers), 'REFERENCE_PROVIDERS_EMPTY')
    results, provenance = {}, []
    for name, decisions in providers.items():
        provider = (root / name).resolve()
        require(provider.is_relative_to(root), 'REFERENCE_PROVIDER_OUTSIDE_SCOPE')
        provenance.append({'path': provider.relative_to(root).as_posix(), 'sha256': hashes.hash(provider)})
        for ref in normalized_references(read(provider)):
            path = (root / ref['path']).resolve()
            if not path.is_relative_to(prefix) or path.name.casefold() != 'result.json':
                continue
            key = os.path.normcase(str(path))
            if key in results:
                require(results[key]['sha256'] == ref['sha256'], 'REFERENCE_CONFLICTING_DIGESTS')
            else:
                require(hashes.hash(path) == ref['sha256'], 'REFERENCE_TARGET_CHANGED')
                results[key] = {'path': path.relative_to(root).as_posix(), 'sha256': ref['sha256'], 'declaredBy': []}
            results[key]['declaredBy'].append({'provider': provider.relative_to(root).as_posix(),
                'pointer': ref['pointer'], 'decisionIds': decisions})
    hashes.finish()
    return {'schemaVersion': 1, 'status': 'declared-current-result-references-inventoried',
            'providerCount': len(providers), 'currentResultCount': len(results),
            'records': list(results.values()), 'providers': provenance,
            'prefix': prefix.relative_to(root).as_posix(), 'claimsTransitiveClosure': False,
            'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}


def closed_processes(proof, path, hashes):
    """Check the original runner's process closure and complete raw streams."""
    from verification_observations import require
    path = Path(path).resolve()
    processes = {}
    for process in proof.get('processes', []):
        stdout = Path(process['stdoutPath']).resolve()
        stderr = Path(process['stderrPath']).resolve()
        require(stdout.is_relative_to(path.parent) and stderr == stdout.with_suffix('.stderr'),
                'PROCESS_STREAM_BOUNDARY')
        require(str(stdout) not in processes, 'DUPLICATE_PROCESS_STREAM')
        require(process.get('shutdownConfirmed') is True
                and process.get('naturalShutdownObservation', {}).get('outcome') == 'drained'
                and type(process.get('exit')) is int
                and process.get('startedAtUtc') and process.get('finishedAtUtc'), 'PROCESS_NOT_CLOSED')
        for stream, stream_path in [('stdout', stdout), ('stderr', stderr)]:
            require(hashes.hash(stream_path) == process.get(stream + 'Sha256', '').upper(),
                    'PROCESS_STREAM_CHANGED')
        processes[str(stdout)] = process
    return processes


def generic_proof(path, contract, total, mode, prefix='FOCUSED_UNIT_', *, input_resolver=None,
                  input_snapshot=None):
    def require(condition, failure):
        if not condition:
            raise ValueError(prefix + failure)
    hash_input = sha
    if input_snapshot is not None:
        from verification_observations import InputSnapshot
        require(isinstance(input_snapshot, InputSnapshot), 'INPUT_SNAPSHOT_REQUIRED')
        hash_input = input_snapshot.hash
    proof = read(path)
    require(proof.get('status') == 'passed' and proof.get('completed') == total
            and proof.get('total') == total and proof.get('mode') == mode
            and proof.get('inputsStable') is True and proof.get('processesStopped') is True
            and len(proof.get('cases', [])) == total
            and all(case.get('passed') is True for case in proof['cases']), 'INCOMPLETE')
    pins = proof.get('inputHashes', {})
    require(pins.get(str(contract.resolve())) == hash_input(contract), 'CONTRACT_LINK')
    for name, expected in pins.items():
        source = Path(name) if input_resolver is None else input_resolver(name, expected)
        require(source.is_file() and hash_input(source) == expected, 'INPUT_DRIFT: ' + name)
    require([case['id'] for case in proof['cases']]
            == [case['id'] for case in read(contract)['cases']], 'CASE_COVERAGE')
    return proof


def _generic_input_resolver(root):
    from source_phase_context import authority
    from verification_observations import require

    @cache
    def resolve(name, digest):
        source = Path(name).resolve()
        if source.is_relative_to(root):
            return authority.phase_input_file(root, name, digest)
        require(source.is_file(), 'EXTERNAL_INPUT_MISSING')
        return source

    return resolve


def generic_observations(path, contract, mode, compiler, compiler_sha256, *, root=None,
                         _snapshot=None, _input_resolver=None):
    """Read original generic processes without granting phase completion credit.

    This consumes the actual runner recipe, static oracles and preserved streams.
    Generated executables need not survive verified lifecycle cleanup. Special
    emission and shared-producer contracts require their own consumer.
    """
    from verification_observations import InputSnapshot, require
    root = Path(root or Path(__file__).resolve().parent.parent).resolve()
    path, contract, compiler = map(lambda p: Path(p).resolve(), (path, contract, compiler))
    spec = importlib.util.spec_from_file_location(
        'focused_observation_runner', Path(__file__).with_name('verify-c385-preir-call-numeric.py'))
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    plan = read(contract)
    require(all(isinstance(c.get('source'), str) and type(c.get('exit')) is int
                and isinstance(c.get('stderr'), str) for c in plan['cases']),
            'SPECIAL_RUNNER_REQUIRES_CONSUMER')
    require(not plan.get('reusableCheckedProducer'), 'SPECIAL_PRODUCER_REQUIRES_CONSUMER')
    require(not any(any(c.get(k) for k in ('emittedLlvm', 'runtimeSelection'))
                    for c in plan['cases']), 'EMISSION_REQUIRES_CONSUMER')
    resolve_input = _input_resolver or _generic_input_resolver(root)
    hashes = _snapshot or InputSnapshot()
    hashes.hash(path)
    hashes.hash(contract)
    # Keep one input snapshot through receipt and process/oracle review. Its
    # final content rehash remains mandatory; avoid a separate initial scan.
    proof = generic_proof(path, contract, len(plan['cases']), mode,
                          input_resolver=resolve_input, input_snapshot=hashes)
    pins = proof['inputHashes']
    require(hashes.hash(compiler) == compiler_sha256.upper()
            and pins.get(str(compiler), '').upper() == compiler_sha256.upper(), 'COMPILER_CHANGED')
    processes = closed_processes(proof, path, hashes)
    consumed, observations = set(), []

    def stage(folder, name, command, expected_exit):
        key = str(folder / (name + '.stdout'))
        require(key in processes and key not in consumed, 'MISSING_OR_REUSED_PROCESS')
        p = processes[key]
        require(p['command'] == command and p['exit'] == expected_exit, 'COMMAND_OR_EXIT_CHANGED')
        consumed.add(key)
        return p, runner.read(Path(key)).strip(), runner.read(Path(p['stderrPath'])).strip()

    format_sources = plan.get('formatCheckSources', [])
    if format_sources:
        formatting = proof.get('formatPreflight', {})
        formatter = Path(formatting.get('compiler', '')).resolve()
        require(formatting.get('exit') == 0 and formatting.get('sources') == format_sources
                and str(formatter) in pins
                and all(str((root / s).resolve()) in pins for s in format_sources),
                'FORMAT_PREFLIGHT_CHANGED')
        stage(path.parent, 'format-preflight', [str(formatter), 'format', '--check',
              *[str((root / s).resolve()) for s in format_sources]], 0)

    for case, row in zip(plan['cases'], proof['cases']):
        folder = path.parent / case['id']
        sources = [(root / s).resolve() for s in [case['source'], *case.get('additionalSources', [])]]
        require(len(set(sources)) == len(sources) and all(
            s.is_relative_to(root) and s.suffix == '.slg' and str(s) in pins for s in sources),
            'SOURCE_CLOSURE_CHANGED')
        exe = folder / 'probe.exe'
        command = [str(compiler), 'build', *map(str, sources), '-o', str(exe),
                   '--target', 'windows-x64', '--keep-temps', *runner.harness_build_options(plan, mode),
                   '--llvm', str(root / '.tools/llvm-22.1.8')]
        if mode == 'paired':
            command += ['--stdlib', str(root / 'stdlib')]
        build, _, stderr = stage(folder, 'build', command, case['exit'])
        require(stderr == case['stderr'] == row.get('buildStderr')
                and row.get('buildExit') == case['exit'], 'STATIC_COMPILE_ORACLE_CHANGED')
        if 'nativeCoroutineWorkers' in case:
            from verification_async_workers import validate_workers
            candidates = [p for p in (Path(str(exe) + '.ll'), exe.with_suffix('.ll')) if p.is_file()]
            require(len(candidates) == 1, 'WORKER_LLVM_AUTHORITY_MISSING')
            llvm = candidates[0]
            digest = hashes.hash(llvm)
            require(digest == row.get('nativeCoroutineLlvmSha256')
                    and digest == proof.get('generatedOutputHashes', {}).get(str(llvm)),
                    'WORKER_LLVM_CHANGED')
            require(validate_workers(runner.read(llvm), case['nativeCoroutineWorkers'])
                    == row.get('nativeCoroutineWorkers'), 'WORKER_OBSERVATION_CHANGED')
        require(row.get('wholeCaseBudgetSeconds') == 180
                and type(row.get('wholeCaseElapsedSeconds')) in (int, float)
                and 0 <= row['wholeCaseElapsedSeconds'] <= 180, 'CASE_BUDGET_CHANGED')
        if case.get('requireNoLlvm'):
            require(row.get('rejectedBeforeLlvm') is True and row.get('unexpectedLlvmOutputs') == [],
                    'NEGATIVE_LLVM_PROOF_MISSING')
            require(not any(Path(name).resolve().is_relative_to(folder)
                            and '.ll' in Path(name).suffixes
                            for name in proof.get('generatedOutputHashes', {})), 'NEGATIVE_LLVM_OUTPUT_RECORDED')
        if case['exit'] == 0:
            _, stdout, stderr = stage(folder, 'run', [str(exe), *case.get('arguments', [])], case.get('expectedRuntimeExit', 0))
            require(stdout == case['stdout'] == row.get('runStdout')
                    and stderr == case.get('runStderr', '') == row.get('runStderr')
                    and row.get('runExit') == case.get('expectedRuntimeExit', 0), 'STATIC_RUNTIME_ORACLE_CHANGED')
            if 'expectedRawStdout' in case:
                require(runner.read(folder / 'run.stdout') == case['expectedRawStdout']
                        and row.get('rawStdoutMatched') is True, 'RAW_STDOUT_ORACLE_CHANGED')
        if 'expectedAllocations' in case:
            n = case['expectedAllocations']
            audit = folder / 'audit.exe'
            command = [str(root / '.tools/llvm-22.1.8/bin/clang.exe'), '-Wno-override-module',
                       str(folder / 'audit.ll'), str(root / 'tests/native-interop/owned_array_audit.c'),
                       f'-DEXPECTED_ALLOCATIONS={n}', '-O1', '-o', str(audit), *runner.WINDOWS_RUNTIME_LIBRARIES]
            _, _, stderr = stage(folder, 'audit-link', command, 0)
            require(not stderr, 'ALLOCATION_LINK_FAILED')
            _, stdout, stderr = stage(folder, 'audit-run', [str(audit)], 0)
            expected = '\n'.join(x for x in (case['stdout'], f'allocations={n},releases={n}') if x)
            require(stdout == expected == row.get('auditRunStdout') and not stderr
                    and row.get('expectedAllocations') == n, 'ALLOCATION_ORACLE_CHANGED')
        observations.append({'id': case['id'], 'sourceOrder': [str(s) for s in sources],
                             'expectedBuildExit': case['exit'], 'buildProcess': build})
    require(consumed == set(processes), 'UNEXPLAINED_PROCESS')
    if _snapshot is None:
        hashes.finish()
    return {'status': 'verified-original-generic-observations', 'mode': mode,
            'completed': len(observations), 'total': len(plan['cases']),
            'cases': observations, 'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}


def frozen_managed_diagnostics(root, path, contract, compiler, digest, bindings, hashes, resolve_input):
    """Read an exact rejection from its frozen batch and original process streams."""
    from verification_observations import require

    def pinned(reference):
        recorded = Path(reference['path'])
        resolved = resolve_input(str((root / recorded).resolve()), reference['sha256'])
        require(hashes.hash(resolved) == reference['sha256'], 'FROZEN_DIAGNOSTIC_REFERENCE_CHANGED')
        return resolved

    plan = read(contract)
    cases = plan['cases']
    proof = generic_proof(path, contract, len(cases), 'managed', input_resolver=resolve_input,
                          input_snapshot=hashes)
    require(proof.get('qualificationModel') == 'frozen-managed-exact-diagnostics-using-same-compiler-dll'
            and compiler.suffix.lower() == '.dll' and hashes.hash(compiler) == digest
            and proof['inputHashes'].get(str(compiler)) == digest,
            'FROZEN_DIAGNOSTIC_COMPILER_CHANGED')
    require(not any(plan.get(k) for k in ('formatCheckSources', 'harnessBuildOptimization',
                    'harnessBuildJobs', 'runtimeInputFiles', 'reusableCheckedProducer'))
            and [b['caseId'] for b in bindings] == [c['id'] for c in cases], 'FROZEN_DIAGNOSTIC_SCOPE')

    observations = []
    for case, row, binding in zip(cases, proof['cases'], bindings, strict=True):
        require(set(case) <= {'id', 'source', 'additionalSources', 'exit', 'stderr', 'stdout'}
                and case['exit'] == 1 and not case.get('additionalSources') and not case.get('stdout'),
                'FROZEN_DIAGNOSTIC_CASE_NOT_EXACT_REJECTION')
        batch_path, result_path, source = (pinned(binding[k]) for k in ('batch', 'result', 'source'))
        batch, result = read(batch_path), read(result_path)
        require(batch['status'] == result['status'] == 'passed' and batch['inputsStable'] is True
                and batch['processesStopped'] is True and batch['completed'] == batch['total'] == len(batch['cases'])
                and batch['target'] == 'windows-x64' and Path(batch['compiler']).resolve() == compiler
                and batch['compilerSha256'] == digest and Path(batch['outputDirectory']).resolve() == batch_path.parent,
                'FROZEN_DIAGNOSTIC_BATCH_NOT_CLOSED')
        members = [entry for entry in batch['cases'] if entry['id'] == result['id']]
        require(len(members) == 1 and members[0]['status'] == 'passed'
                and Path(members[0]['resultPath']).resolve() == result_path
                and members[0]['resultSha256'] == binding['result']['sha256']
                and result_path.parent.is_relative_to(batch_path.parent)
                and members[0]['oracle'] == result['oracle'] and len(result['processes']) == 1,
                'FROZEN_DIAGNOSTIC_BATCH_MEMBERSHIP')
        process = result['processes'][0]
        expected_process = {k: v for k, v in process.items()
                            if k not in ('diagnosticOutput', 'input', 'environment')}
        require(members[0]['processes'] == [process['index']]
                and expected_process in batch['processes'] and row['observedProcess'] == process
                and process.get('input') is None and process.get('environment') is None
                and process['case'] == result['id'] and process['role'] == 'compile'
                and process['actualExit'] == process['exit'] == row['buildExit'] == case['exit']
                and process['shutdownConfirmed'] is True and process['startedAtUtc'] and process['finishedAtUtc'],
                'FROZEN_DIAGNOSTIC_PROCESS_CHANGED')
        current_source = (root / case['source']).resolve()
        source_digest = binding['source']['sha256']
        require(proof['inputHashes'].get(str(current_source)) == source_digest
                and batch['fixtureInputHashes'].get(str(source)) == source_digest
                and process['commandInputHashes'] == {str(compiler): digest, str(source): source_digest},
                'FROZEN_DIAGNOSTIC_SOURCE_CHANGED')
        command = process['command']
        working = Path(process['workingDirectory']).resolve()
        require(len(command) == 10 and Path(command[0]).stem.lower() == 'dotnet'
                and command[1:5] == [str(compiler), 'build', str(source), '-o']
                and Path(command[5]).resolve().is_relative_to(batch_path.parent / 'compiler-artifacts')
                and command[6:] == ['--target', 'windows-x64', '--llvm', str(working / '.tools/llvm-22.1.8')]
                and source.is_relative_to(working), 'FROZEN_DIAGNOSTIC_COMMAND_CHANGED')
        streams = {name: Path(process[name + 'Path']).resolve() for name in ('stdout', 'stderr')}
        require(all(p.parent == result_path.parent and hashes.hash(p) == process[name + 'Sha256']
                    for name, p in streams.items()) and streams['stdout'].with_suffix('.stderr') == streams['stderr']
                and not streams['stdout'].read_text(encoding='utf-8-sig').strip()
                and streams['stderr'].read_text(encoding='utf-8-sig').strip() == case['stderr'] == row['buildStderr']
                and row['wholeCaseBudgetSeconds'] == 180
                and 0 <= row['wholeCaseElapsedSeconds'] == result['durationMilliseconds'] / 1000 <= 180,
                'FROZEN_DIAGNOSTIC_ORACLE_CHANGED')
        observations.append({'id': case['id'], 'buildProcess': process})
    return {'cases': observations, 'total': len(observations)}


def observation_set(root, manifest):
    """Consume a pinned set; counts denote observations, never phase milestones."""
    from source_phase_context import authority
    from verification_observations import InputSnapshot, require
    root, manifest = Path(root).resolve(), Path(manifest).resolve()
    require(manifest.is_relative_to(root), 'OBSERVATION_SET_REFERENCE_CHANGED')
    hashes = InputSnapshot()
    resolve_input = _generic_input_resolver(root)
    hashes.hash(manifest)
    plan = read(manifest)
    require(plan.get('schemaVersion') == 1 and bool(plan.get('records')), 'EMPTY_OBSERVATION_SET')
    records, identities, observed_builds = [], set(), set()
    for item in plan['records']:
        identity = (item['record']['path'], item['mode'])
        require(identity not in identities, 'DUPLICATE_OBSERVATION_RECORD')
        identities.add(identity)
        paths = {}
        for key in ('record', 'contract', 'compiler'):
            ref = item[key]
            p = authority.phase_path(root, ref['path'])
            require((key != 'contract' or p.is_relative_to(root)) and hashes.hash(p) == ref['sha256'].upper(),
                    'OBSERVATION_SET_REFERENCE_CHANGED')
            paths[key] = p
        if 'retainedFrozenCases' in item:
            require(item['mode'] == 'managed', 'FROZEN_DIAGNOSTIC_SIDE')
            result = frozen_managed_diagnostics(root, paths['record'], paths['contract'], paths['compiler'],
                                                item['compiler']['sha256'], item['retainedFrozenCases'],
                                                hashes, resolve_input)
        else:
            result = generic_observations(paths['record'], paths['contract'], item['mode'],
                                          paths['compiler'], item['compiler']['sha256'], root=root,
                                          _snapshot=hashes, _input_resolver=resolve_input)
        all_ids = [case['id'] for case in result['cases']]
        selected = item.get('caseIds', all_ids)
        require(isinstance(selected, list) and bool(selected) and len(selected) == len(set(selected))
                and set(selected).issubset(all_ids), 'OBSERVATION_SELECTION_CHANGED')
        for case in (case for case in result['cases'] if case['id'] in selected):
            build = case['buildProcess']
            identity = (str(Path(build['stdoutPath']).resolve()), build['startedAtUtc'])
            require(identity not in observed_builds, 'DUPLICATE_BUILD_OBSERVATION')
            observed_builds.add(identity)
        records.append({'record': item['record'], 'mode': item['mode'],
                        'caseIds': selected, 'completed': len(selected), 'total': len(selected),
                        'wholeRecordVerified': result['total']})
    hashes.finish()
    return {'schemaVersion': 1, 'status': 'verified-original-generic-observation-set',
            'records': records, 'completedRecords': len(records), 'totalRecords': len(plan['records']),
            'completed': sum(x['completed'] for x in records), 'total': sum(x['total'] for x in records),
            'newCompilerInvocations': 0, 'phaseCompletionCredit': 0,
            'manifest': {'path': manifest.relative_to(root).as_posix(), 'sha256': hashes.hash(manifest)}}


def _registry_observer_product(root, qualified, producer):
    """Validate live observer bytes or actual completed cleanup, exclusively."""
    from verification_observations import require
    from source_phase_context import authority
    emitter = Path(producer['product']).resolve()
    digest = producer['productSha256'].upper()
    require(qualified['sourceObserverProductSha256'].upper() == digest
            and producer.get('generatedOutputHashes', {}).get(str(emitter), '').upper() == digest,
            'REGISTRY_OBSERVER_IDENTITY_CHANGED')
    retired = qualified.get('retiredGeneratedInputs', [])
    if emitter.is_file():
        require(retired == [], 'REGISTRY_ACTIVE_INPUT_SCOPE')
        cleanup = None
    else:
        require(isinstance(retired, list) and len(retired) == 1
                and Path(retired[0]['path']).resolve() == emitter
                and retired[0]['sha256'].upper() == digest and retired[0]['consumer'] == 'native',
                'REGISTRY_RETIRED_INPUT_SCOPE')
        cleanup = {k: retired[0][k] for k in ('plan', 'execution')}
    authority.validate_fixture_binary(root, {'path': str(emitter), 'sha256': digest}, cleanup)
    return emitter, digest


def registry_observations(path, *, root=ROOT):
    """Revalidate original observations after owned-product cleanup; never run."""
    from verification_observations import InputSnapshot, require
    from source_phase_context import authority
    hashes = InputSnapshot()
    root = Path(root).resolve()
    path = Path(path).resolve()
    require(path.is_relative_to(root), 'REGISTRY_REFERENCE_CHANGED')
    hashes.hash(path)
    qualified = json.loads(path.read_bytes())
    require(qualified.get('status') == 'passed-original-prepared-registry3-current'
            and qualified.get('completed') == qualified.get('total') == 3,
            'REGISTRY_QUALIFICATION_SCOPE')

    def linked(reference):
        p = (root / reference['path']).resolve()
        require(p.is_relative_to(root) and hashes.hash(p) == reference['sha256'].upper(),
                'REGISTRY_REFERENCE_CHANGED')
        return p, json.loads(p.read_bytes())

    managed_path, managed = linked(qualified['managedResult'])
    producer_path, producer = linked(qualified['sourceObserverBuild'])
    native_path, native = linked(qualified['nativeResult'])
    emitter, emitter_hash = _registry_observer_product(root, qualified, producer)
    streams = {}
    for name, record_path, record, total in (
            ('managed', managed_path, managed, 1), ('observer', producer_path, producer, 1),
            ('native', native_path, native, 2)):
        require(record.get('status') == 'passed' and record.get('completed') == record.get('total') == total
                and record.get('inputsStable') is True and record.get('processesStopped') is True
                and len(record.get('cases', [])) == total
                and all(c.get('passed') is True for c in record['cases']), 'REGISTRY_PROOF_INCOMPLETE')
        require(bool(record.get('inputHashes')), 'REGISTRY_INPUTS_MISSING')
        for original, digest in record['inputHashes'].items():
            p = Path(original).resolve()
            if p == emitter and not p.exists():
                require(name == 'native' and digest.upper() == emitter_hash, 'REGISTRY_RETIRED_INPUT_CHANGED')
                continue
            if p.is_relative_to(root) and not p.is_file():
                p = authority.phase_input_file(root, original, digest)
            require(p.is_file() and hashes.hash(p) == digest.upper(), 'REGISTRY_INPUT_DRIFT')
        streams[name] = closed_processes(record, record_path, hashes)
        require(bool(streams[name]) and all(p['exit'] == 0 for p in streams[name].values()),
                'REGISTRY_PROCESS_NOT_CLOSED')
    require(producer['inputHashes'].get(str(managed_path), '').upper() == hashes.hash(managed_path)
            and native['inputHashes'].get(str(producer_path), '').upper() == hashes.hash(producer_path)
            and native['inputHashes'].get(str(managed_path), '').upper() == hashes.hash(managed_path),
            'REGISTRY_MANAGED_FIRST_LINK_MISSING')
    run = streams['managed'].get(str(managed_path.parent / 'run.stdout'))
    require(run is not None and run['command'][0] == 'dotnet'
            and run['command'][-1] == 'registered-type-universe-named-vectors',
            'REGISTRY_MANAGED_COMMAND_CHANGED')
    observation = json.loads(Path(run['stdoutPath']).read_bytes())
    require(observation == managed['cases'][0]['observation'], 'REGISTRY_MANAGED_GRAPH_CHANGED')
    compiler = Path(run['command'][2]).resolve()
    require(managed['inputHashes'].get(str(compiler), '').upper() == hashes.hash(compiler),
            'REGISTRY_MANAGED_COMPILER_CHANGED')
    builds = list(streams['observer'].values())
    require(len(builds) == 1 and builds[0]['command'][0:2] == [str(compiler.with_suffix('.exe')), 'build']
            and builds[0]['command'][builds[0]['command'].index('-o') + 1] == str(emitter)
            and producer['inputHashes'].get(str(compiler), '').upper() == hashes.hash(compiler),
            'REGISTRY_OBSERVER_BUILD_CHANGED')
    comparator = root / 'scripts/verify-codegen-type-universe.py'
    hashes.hash(comparator)
    spec = importlib.util.spec_from_file_location('readonly_registry_comparator', comparator)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    selection_validator = root / 'scripts/verify-codegen-prepared-registry.py'
    hashes.hash(selection_validator)
    selection_spec = importlib.util.spec_from_file_location('original_registry_consumer', selection_validator)
    original_consumer = importlib.util.module_from_spec(selection_spec)
    selection_spec.loader.exec_module(original_consumer)
    require(len(streams['native']) == 2, 'REGISTRY_NATIVE_PROCESS_SCOPE')
    fixture = root / 'scripts/probes/codegen-prepared-registry/input.slg'
    for name, mode in (('universe', 'universe-windows'), ('selection', 'registry-windows')):
        process = streams['native'].get(str(native_path.parent / (name + '.stdout')))
        require(process is not None and process['command'] == [str(emitter), mode, str(root / 'stdlib'),
                'unused-cache', 'unused-staged', str(fixture)]
                and not Path(process['stderrPath']).read_bytes(), 'REGISTRY_NATIVE_COMMAND_CHANGED')
        text = Path(process['stdoutPath']).read_bytes().decode('utf-8')
        if name == 'universe':
            comparison = module.compare_registered_universe(observation, text)
            require(comparison['equal'] and comparison == native['registeredComparison']
                    == qualified['registeredComparison'], 'REGISTRY_GRAPH_MISMATCH')
        else:
            original_consumer.validate_selection(text)
    hashes.finish()
    return {'schemaVersion': 1, 'status': 'verified-original-registry-read-only',
            'completedRecords': 3, 'totalRecords': 3, 'completed': 3, 'total': 3,
            'registeredDefinitionsPerCompiler': comparison['managedTotal'],
            'newCompilerInvocations': 0, 'newObserverExecutions': 0, 'phaseCompletionCredit': 0,
            'qualification': {'path': path.relative_to(root).as_posix(), 'sha256': hashes.hash(path)}}

def _library_receipt_actions(qualified, linked, *, root=None):
    """Read the original recipes from closed runner records and their input pins."""
    from datetime import datetime
    from source_phase_context import authority
    from verification_observations import require
    root = ROOT if root is None else root
    evidence = qualified['receiptEvidence']
    separate = 'sourceComparisons' in evidence
    comparison_key = 'sourceComparisons' if separate else 'sourceComparison'
    require(set(evidence) == {comparison_key, 'managedCompiler', 'nativeCompiler'}, 'LIBRARY_RECEIPT_SCOPE')
    groups = {(g['mode'], g['kind']): g for g in qualified['groups']}
    order = (('managed', 0), ('managed', 1), ('native', 0), ('native', 1))
    require(len(qualified['groups']) == 4 and set(groups) == set(order), 'LIBRARY_GROUP_SCOPE')
    contracts = ('library-abi-focused.json', 'library-unit-value-abi.json')
    records, actions = {}, []
    managed_refs = [groups['managed', kind]['result'] for kind in (0, 1)]
    comparison_refs = evidence[comparison_key] if separate else [evidence[comparison_key]] * 2
    require(len(comparison_refs) == 2, 'LIBRARY_RECEIPT_COMPARISON_SCOPE')
    comparisons = []
    for kind, reference in enumerate(comparison_refs):
        path, comparison = linked(reference)
        require(comparison.get('status') == 'compared-before-slg-edit', 'LIBRARY_RECEIPT_SOURCE_COMPARISON')
        if separate:
            actual_ref = comparison.get('managedProof', comparison.get('csharpFirst'))
            contract_path, _ = linked(comparison['contract'])
            require(actual_ref == managed_refs[kind] and contract_path == root / 'scripts/contracts' / contracts[kind],
                    'LIBRARY_RECEIPT_MANAGED_LINK')
        else:
            require([r['result'] for r in comparison['csharpFirst']] == managed_refs, 'LIBRARY_RECEIPT_MANAGED_LINK')
        comparisons.append((path, reference['sha256'], datetime.fromisoformat(comparison['observedAtUtc'])))
    managed = authority.phase_path(root, evidence['managedCompiler']['path'])
    native_path = authority.phase_path(root, evidence['nativeCompiler']['path'])
    for mode, kind in order:
        group = groups[mode, kind]
        path, record = linked(group['result'])
        require(record.get('status') == 'passed' and record.get('completed') == record.get('total') == 8
                and record.get('inputsStable') is True and record.get('processesStopped') is True,
                'LIBRARY_RECORD_NOT_CLOSED')
        native = mode == 'native'
        comparison_path, comparison_hash, compare_time = comparisons[kind]
        time_key = 'startedAtUtc' if native else 'finishedAtUtc'
        timestamps = [datetime.fromisoformat(p[time_key]) for p in record['processes']]
        require(bool(timestamps) and compare_time.tzinfo is not None and all(t.tzinfo is not None for t in timestamps)
                and (min(timestamps) >= compare_time if native else max(timestamps) <= compare_time),
                'LIBRARY_RECEIPT_SOURCE_ORDER')
        args = [str(root / 'scripts/verify-library-abi-parity.py'), '--compiler', str(managed),
                '--contract', str(root / 'scripts/contracts' / contracts[kind]), '--output', str(path.parent)]
        pins = record['inputHashes']
        require(pins.get(str(managed)) == evidence['managedCompiler']['sha256'], 'LIBRARY_RECEIPT_MANAGED_LINK')
        if native:
            managed_result, managed_ref = records['managed', kind]
            require(pins.get(str(managed_result)) == managed_ref['sha256']
                    and pins.get(str(native_path)) == evidence['nativeCompiler']['sha256']
                    and pins.get(str(comparison_path)) == comparison_hash,
                    'LIBRARY_RECEIPT_SOURCE_COMPARISON')
            args += ['--native-compiler', str(native_path), '--managed-result', str(managed_result),
                     '--source-comparison', str(comparison_path)]
        if kind == 1:
            reused, reference = records[mode, 0]
            if not separate or str(reused) in pins:
                require(pins.get(str(reused)) == reference['sha256'], 'LIBRARY_RECEIPT_REUSE_LINK')
                args += ['--reuse-rejections', str(reused)]
        records[mode, kind] = path, group['result']
        actions.append(args)
    return actions


def _library_workflow_actions(qualified, linked, hashes, *, root=None):
    """Read actual execution plans, including a managed/native split."""
    from verification_observations import require
    if 'receiptEvidence' in qualified:
        require(not any(k in qualified for k in ('workflowEvidence', 'workflow', 'workflowState')),
                'LIBRARY_WORKFLOW_EVIDENCE_AMBIGUOUS')
        return _library_receipt_actions(qualified, linked, root=root)
    if 'workflowEvidence' not in qualified:
        _, workflow = linked(qualified['workflow'])
        _, state = linked(qualified['workflowState'])
        require(state.get('status') == 'completed', 'LIBRARY_WORKFLOW_NOT_CLOSED')
        return [a['args'] for stage in workflow['stages'] for a in stage.get('actions', [])]

    require('workflow' not in qualified and 'workflowState' not in qualified,
            'LIBRARY_WORKFLOW_EVIDENCE_AMBIGUOUS')
    evidence = qualified['workflowEvidence']
    require(isinstance(evidence, list) and len(evidence) == 2
            and all(isinstance(item, dict) and set(item) == {'workflow', 'workflowState'}
                    for item in evidence), 'LIBRARY_WORKFLOW_EVIDENCE_SCOPE')
    actions, seen = [], set()
    for item in evidence:
        plan_path, workflow = linked(item['workflow'])
        state_path, state = linked(item['workflowState'])
        require(plan_path not in seen, 'LIBRARY_WORKFLOW_EVIDENCE_SCOPE')
        seen.add(plan_path)
        require(state.get('status') == 'completed' and not state.get('activeCommand'),
                'LIBRARY_WORKFLOW_NOT_CLOSED')
        require(state.get('planSha256', '').upper() == hashes.hash(plan_path),
                'LIBRARY_WORKFLOW_PLAN_CHANGED')
        steps, rows = workflow.get('stages', []), state.get('stages', [])
        require(bool(steps) and len(steps) == len(rows), 'LIBRARY_WORKFLOW_STAGE_NOT_VERIFIED')
        for step, row in zip(steps, rows):
            attempts = row.get('attempts', [])
            require(row.get('id') == step['id'] and row.get('status') == 'completed'
                    and bool(attempts) and len(attempts) <= step['maxAttempts'],
                    'LIBRARY_WORKFLOW_STAGE_NOT_VERIFIED')
            last = attempts[-1]
            require(last.get('status') == 'passed'
                    and len(last.get('actions', [])) == len(step['actions'])
                    and len(last.get('checks', [])) == len(step['checks']),
                    'LIBRARY_WORKFLOW_STAGE_NOT_VERIFIED')
            for expected, actual in zip(step['checks'], last['checks']):
                require(expected['id'] == actual.get('id'), 'LIBRARY_WORKFLOW_STAGE_NOT_VERIFIED')
            for record in last['actions'] + last['checks']:
                require(record.get('status') == 'passed' and record.get('exitCode') == 0,
                        'LIBRARY_WORKFLOW_COMMAND_NOT_VERIFIED')
                for stream in ('stdout', 'stderr'):
                    log = Path(record[stream + 'Path']).resolve()
                    require(log.is_relative_to(state_path.parent)
                            and hashes.hash(log) == record.get(stream + 'Sha256', '').upper(),
                            'LIBRARY_WORKFLOW_LOG_CHANGED')
            actions.extend(a['args'] for a in step['actions'])
    return actions


def library_observations(path, *, root=None, input_resolver=None):
    """Verify original ABI calls and rejection reuse without loading a DLL.

    A read-only resolver can locate archived input bytes. The execution record
    still pins every input, and cleanup evidence must show completed removal.
    """
    import re
    import sys
    from verification_observations import InputSnapshot, require
    from verification_library_reuse import admit
    from source_phase_context import authority
    root = ROOT if root is None else Path(root).resolve()
    hashes = InputSnapshot()
    path = Path(path).resolve()
    hashes.hash(path)
    qualified = read(path)
    variant = qualified.get('status')
    require(variant in ('passed-current-library-abi32-with-identical-rejection-reuse',
                         'passed-current-library-abi32-with-executed-rejections')
            and qualified.get('completed') == qualified.get('total') == 32, 'LIBRARY_QUALIFICATION_SCOPE')

    def linked(ref):
        p = authority.phase_path(root, ref['path'])
        require(hashes.hash(p) == ref['sha256'].upper(), 'LIBRARY_REFERENCE_CHANGED')
        return p, read(p)

    actions = [args for args in _library_workflow_actions(qualified, linked, hashes, root=root)
               if args and Path(args[0]).resolve() == root / 'scripts/verify-library-abi-parity.py']
    require(len(actions) == 4 and len(qualified.get('groups', [])) == 4, 'LIBRARY_ACTION_SCOPE')
    spec = importlib.util.spec_from_file_location('original_library_consumer', root / 'scripts/verify-library-abi-parity.py')
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    records, completed, calls, reused = {}, 0, 0, 0
    groups = sorted(qualified['groups'], key=lambda g: (g['mode'] == 'native', g['kind']))
    require({(g['mode'], g['kind']) for g in groups} == {('managed', 0), ('managed', 1), ('native', 0), ('native', 1)},
            'LIBRARY_GROUP_SCOPE')
    for group in groups:
        record_path, record = linked(group['result'])
        commands = [a for a in actions if '--output' in a and Path(a[a.index('--output') + 1]).resolve() == record_path.parent]
        require(len(commands) == 1, 'LIBRARY_ORIGINAL_ACTION_MISSING')
        args = commands[0]
        contract_path = Path(args[args.index('--contract') + 1]).resolve()
        contract = read(contract_path)
        native = group['mode'] == 'native'
        option = '--native-compiler' if native else '--compiler'
        require(option in args, 'LIBRARY_COMPILER_ACTION_MISSING')
        compiler = Path(args[args.index(option) + 1]).resolve()
        require(record.get('status') == 'passed' and record.get('completed') == record.get('total') == 8
                and record.get('inputsStable') is True and record.get('processesStopped') is True
                and len(record.get('cases', [])) == 8 and all(c.get('passed') is True for c in record['cases']),
                'LIBRARY_RECORD_NOT_CLOSED')
        pins = record['inputHashes']
        require(pins.get(str(contract_path), '').upper() == hashes.hash(contract_path)
                and pins.get(str(compiler), '').upper() == hashes.hash(compiler), 'LIBRARY_CONTRACT_OR_COMPILER_CHANGED')
        archived_inputs = {}
        for name, digest in pins.items():
            current_path = Path(name).resolve()
            source = current_path if input_resolver is None else Path(input_resolver(name, digest)).resolve()
            require(hashes.hash(source) == digest.upper(), 'LIBRARY_INPUT_DRIFT')
            if source != current_path:
                archived_inputs[str(current_path)] = {'path': str(source), 'sha256': digest}
        processes = closed_processes(record, record_path, hashes)
        consumed = set()
        require(contract.get('target') == 'windows-x64' and contract.get('optimization') == 'O0'
                and contract.get('jobs') == 1 and contract.get('wholeCaseSeconds') == 180, 'LIBRARY_PROFILE_CHANGED')
        reuse_path = (Path(args[args.index('--reuse-rejections') + 1]).resolve()
                      if '--reuse-rejections' in args else record_path)
        rejection_rows, _ = admit(reuse_path, contract, compiler, root, native,
                                  input_resolver=input_resolver)
        cases = contract['cases'] + [dict(id='positive', **contract['positive'])]
        require([c['id'] for c in record['cases']] == [c['id'] for c in cases], 'LIBRARY_CASE_SCOPE')
        for case, row in zip(cases, record['cases']):
            if case['id'] != 'positive' and reuse_path != record_path:
                require(row == rejection_rows[case['id']], 'LIBRARY_REUSE_CHANGED')
                reused += 1
                continue
            folder = record_path.parent / case['id']
            dll = folder / 'math.dll'
            command = [str(compiler), 'build', str(root / case['source']), '-o', str(dll), '--library',
                       '--target', 'windows-x64', '--llvm', str(root / '.tools/llvm-22.1.8'), '--jobs', '1', '-O0']
            if native:
                command += ['--stdlib', str(root / 'stdlib')]
            key = str(folder / 'build.stdout')
            require(key in processes, 'LIBRARY_PROCESS_MISSING')
            build = processes[key]
            require(build['command'] == command and build['exit'] == row['exit'] == (0 if case['id'] == 'positive' else 1)
                    and build['durationMilliseconds'] <= 180000, 'LIBRARY_BUILD_CHANGED')
            consumed.add(key)
            stderr = Path(build['stderrPath']).read_text(encoding='utf-8-sig')
            if case['id'] != 'positive':
                require(not Path(build['stdoutPath']).read_bytes() and stderr == row['stderr'], 'LIBRARY_DIAGNOSTIC_CHANGED')
                if case.get('diagnostic') == 'fixed-width-type':
                    match = re.fullmatch(r"sollang: type '([0-9]+)' is not a fixed-width library ABI type\n", stderr)
                    require(match is not None and int(match[1]) == row['diagnosticTypeId'], 'LIBRARY_DIAGNOSTIC_TYPE_CHANGED')
                else:
                    require(stderr == case['stderr'], 'LIBRARY_STATIC_DIAGNOSTIC_CHANGED')
                continue
            require(not stderr, 'LIBRARY_POSITIVE_BUILD_DIAGNOSTIC')
            interface = folder / 'math.windows-x64.slglib.json'
            hashes.hash(interface)
            metadata = read(interface)
            require(metadata == record['interface'], 'LIBRARY_INTERFACE_CHANGED')
            if native:
                require(metadata == records[('managed', group['kind'])]['interface'], 'LIBRARY_PAIRED_INTERFACE_CHANGED')
            authority.validate_fixture_binary(root, {'path': str(dll), 'sha256': record['generatedOutputHashes'][str(dll)]},
                                             {'plan': group['cleanupPlan'], 'execution': group['cleanupExecution']},
                                             archived_inputs=archived_inputs or None)
            matrix = 'calls' in case
            expected_calls = case['calls'] if matrix else [dict(export=metadata['exports'][0]['name'],
                arguments=[case['argument']], expected=case['expected'])]
            inputs = [{k: call[k] for k in ('export', 'arguments')} for call in expected_calls]
            key = str(folder / 'call.stdout')
            require(key in processes, 'LIBRARY_CALL_PROCESS_MISSING')
            call = processes[key]
            expected_command = [str(Path(sys.executable).resolve()), '-c', original.LIBRARY_CALL_SOURCE, str(dll), str(interface),
                                json.dumps(inputs), 'matrix' if matrix else 'single']
            expected_output = (json.dumps([x['expected'] for x in expected_calls]) if matrix else str(case['expected'])) + '\n'
            require(call['command'] == expected_command
                    and call['exit'] == 0 and not Path(call['stderrPath']).read_bytes()
                    and Path(call['stdoutPath']).read_text(encoding='utf-8-sig') == expected_output == row['stdout']
                    and row['actualLibraryCalls'] == len(expected_calls)
                    and build['durationMilliseconds'] + call['durationMilliseconds'] <= 180000, 'LIBRARY_CALL_CHANGED')
            consumed.add(key)
            calls += len(expected_calls)
        require(consumed == set(processes), 'LIBRARY_UNEXPLAINED_PROCESS')
        records[(group['mode'], group['kind'])] = record
        completed += 8
    expected_reuse = 14 if variant == 'passed-current-library-abi32-with-identical-rejection-reuse' else 0
    require(completed == 32 and calls == qualified['actualDllCalls'] == 14
            and reused == qualified['reusedCaseObservations'] == expected_reuse, 'LIBRARY_TOTAL_CHANGED')
    hashes.finish()
    return {'schemaVersion': 1, 'status': 'verified-original-library-abi-read-only',
            'completedRecords': 4, 'totalRecords': 4, 'completed': completed, 'total': 32,
            'originalDllCalls': calls, 'reusedRejections': reused, 'newCompilerInvocations': 0,
            'newDllExecutions': 0, 'phaseCompletionCredit': 0,
            'originalHostInterpreterEvidence': 'Original command path and inline source; interpreter image hash was not recorded by the original runner.',
            'qualification': {'path': path.relative_to(root).as_posix(), 'sha256': hashes.hash(path)}}


def command_plan_observations(path, plan_path, *, input_resolver=None):
    """Consume a closed focused-command plan with its original static oracles."""
    from completed_artifact_plan import expected_build_exit, expected_runtime_exit, runtime_exit_matches
    from verification_observations import InputSnapshot, require
    from source_phase_context import authority
    hashes = InputSnapshot()
    path = authority.phase_path(ROOT, Path(path).absolute())
    plan_path = authority.phase_path(ROOT, Path(plan_path).absolute())
    hashes.hash(path)
    hashes.hash(plan_path)
    proof, plan = read(path), read(plan_path)
    cases = plan['cases']
    require(plan.get('schemaVersion') == 1 and plan.get('mode') in ('managed', 'paired')
            and proof.get('mode') == plan['mode'] and Path(plan['output']).resolve() == path.parent,
            'COMMAND_PLAN_SCOPE_CHANGED')
    require(proof.get('status') == 'passed' and proof.get('completed') == proof.get('total') == plan['total'] == len(cases)
            and proof.get('inputsStable') is True and proof.get('processesStopped') is True
            and proof.get('retryCount') == 0 and proof.get('maximumCaseSeconds') == 180
            and proof.get('maximumAggregateSeconds') == plan['totalBudgetSeconds'], 'COMMAND_PLAN_NOT_CLOSED')
    pins = proof['inputHashes']
    require(pins.get(str(plan_path), '').upper() == hashes.hash(plan_path), 'COMMAND_PLAN_NOT_PINNED')
    require(all(pins.get(name, '').upper() == digest.upper() for name, digest in plan['inputHashes'].items()),
            'COMMAND_PLAN_INPUT_SCOPE_CHANGED')
    for name, digest in pins.items():
        p = Path(name).resolve()
        if input_resolver is not None:
            p = input_resolver(p, digest)
        elif p == ROOT / 'scripts/run-focused-command-plan.py' and (
                not p.is_file() or hashes.hash(p) != digest.upper()):
            snapshots = ROOT / 'artifacts/verification/snapshots'
            registry = snapshots / 'producer-origins.json'
            hashes.hash(registry)
            origins = read(registry)
            require(origins.get('schemaVersion') == 1, 'COMMAND_PLAN_RUNNER_ORIGIN_SCHEMA_CHANGED')
            matches = [item for item in origins.get('focusedCommandRunners', ())
                       if item['sha256'].upper() == digest.upper()]
            require(len(matches) == 1, 'COMMAND_PLAN_RUNNER_ORIGIN_MISSING')
            archived = authority.phase_path(ROOT, matches[0]['path'])
            require(archived.is_relative_to(snapshots) and archived.name == p.name,
                    'COMMAND_PLAN_RUNNER_ORIGIN_INVALID')
            p = archived
        elif p.is_relative_to(ROOT) and not p.is_file():
            p = authority.phase_input_file(ROOT, name, digest)
        require(hashes.hash(p) == digest.upper(), 'COMMAND_PLAN_INPUT_CHANGED')
    processes = closed_processes(proof, path, hashes)
    require([row['id'] for row in proof['cases']] == [group['case']['id'] for group in cases],
            'COMMAND_PLAN_CASE_SCOPE_CHANGED')
    consumed, elapsed = set(), 0
    fields = {'build': 'buildExit', 'assemble': 'llvmAsExit', 'closure': 'v004Exit', 'run': 'runtimeExit'}
    for group, row in zip(cases, proof['cases']):
        case, steps = group['case'], group['steps']
        require(row.get('passed') is True and row.get('status') == 'passed'
                and bool(steps) and steps[0]['kind'] == 'build'
                and len({s['kind'] for s in steps}) == len(steps), 'COMMAND_PLAN_CASE_NOT_CLOSED')
        require(row.get('durationMilliseconds', 181000) <= 180000, 'COMMAND_PLAN_CASE_BUDGET_CHANGED')
        elapsed += row['durationMilliseconds']
        folder = path.parent / case['id']
        require(str(Path(case['source'])) in pins, 'COMMAND_PLAN_SOURCE_NOT_PINNED')
        for step in steps:
            kind = step['kind']
            require(kind in fields, 'COMMAND_PLAN_STEP_CHANGED')
            expected = expected_build_exit(proof, case, default=None) if kind == 'build' else (
                expected_runtime_exit(proof, case) if kind == 'run' else 0)
            require(expected is not None and expected == step['expectedExit'], 'COMMAND_PLAN_STATIC_EXIT_CHANGED')
            key = str(folder / (kind + '.stdout'))
            require(key in processes and key not in consumed, 'COMMAND_PLAN_PROCESS_MISSING')
            process = processes[key]
            require(process['command'] == step['command']
                    and runtime_exit_matches(process['exit'], expected)
                    and runtime_exit_matches(row[fields[kind]], expected), 'COMMAND_PLAN_COMMAND_OR_EXIT_CHANGED')
            consumed.add(key)
            if kind in ('build', 'run'):
                original = Path(step['originalLog'])
                for stream in (('stderr',) if kind == 'build' else ('stdout', 'stderr')):
                    old = original.with_suffix('.' + stream)
                    require(str(old) in pins, 'COMMAND_PLAN_ORIGINAL_STREAM_NOT_PINNED')
                    preserved = authority.phase_input_file(ROOT, str(old), pins[str(old)])
                    hashes.hash(preserved)
                    actual = Path(process[stream + 'Path']).read_bytes().replace(b'\r\n', b'\n')
                    require(actual == preserved.read_bytes().replace(b'\r\n', b'\n'), 'COMMAND_PLAN_ORIGINAL_STREAM_CHANGED')
                if kind == 'build' and case.get('requiredDiagnosticStream'):
                    value = Path(process[case['requiredDiagnosticStream'] + 'Path']).read_text(encoding='utf-8-sig')
                    require(case['diagnostic'] in value, 'COMMAND_PLAN_DIAGNOSTIC_CHANGED')
        if case.get('requireNoLlvm'):
            require(row.get('rejectedBeforeLlvm') is True and row.get('unexpectedLlvmOutputs') == []
                    and not any(Path(name).resolve().is_relative_to(folder)
                                and Path(name).suffix.lower() in ('.exe', '.ll', '.bc', '.o', '.obj', '.cgu', '.cgm')
                                for name in proof.get('generatedOutputHashes', {})), 'COMMAND_PLAN_EARLY_REJECTION_CHANGED')
    require(consumed == set(processes) and elapsed <= plan['totalBudgetSeconds'] * 1000,
            'COMMAND_PLAN_PROCESS_SCOPE_OR_BUDGET_CHANGED')
    hashes.finish()
    record_name = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    plan_name = plan_path.relative_to(ROOT) if plan_path.is_relative_to(ROOT) else plan_path
    return {'schemaVersion': 1, 'status': 'verified-original-focused-command-plan-read-only',
            'completedRecords': 1, 'totalRecords': 1, 'completed': len(cases), 'total': len(cases),
            'aggregateBudgetSeconds': plan['totalBudgetSeconds'], 'newCompilerInvocations': 0,
            'phaseCompletionCredit': 0, 'record': {'path': record_name.as_posix(), 'sha256': hashes.hash(path)},
            'plan': {'path': plan_name.as_posix(), 'sha256': hashes.hash(plan_path)}}


if __name__ == '__main__':
    import argparse
    from verification_json_records import write_json_atomic
    parser = argparse.ArgumentParser(description='Verify a pinned set of original generic observations without compiling.')
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--observation-set', type=Path)
    inputs.add_argument('--registry-qualification', type=Path)
    inputs.add_argument('--library-qualification', type=Path)
    inputs.add_argument('--command-plan', type=Path)
    inputs.add_argument('--cache-qualification', type=Path)
    inputs.add_argument('--coroutine-qualification', type=Path)
    inputs.add_argument('--reference-intake', type=Path)
    inputs.add_argument('--sdk-manifest', type=Path)
    inputs.add_argument('--required-scope-bindings', type=Path)
    inputs.add_argument('--original-phase-manifest', type=Path)
    parser.add_argument('--reference-prefix', type=Path)
    parser.add_argument('--current-source-root', type=Path)
    parser.add_argument('--current-source-association', type=Path)
    parser.add_argument('--record', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--all-original-observations', action='store_true')
    args = parser.parse_args()
    if args.all_original_observations and not args.original_phase_manifest:
        parser.error('all-original-observations requires original-phase-manifest')
    if bool(args.command_plan) != bool(args.record):
        parser.error('command-plan and record must be supplied together')
    if bool(args.reference_intake) != bool(args.reference_prefix):
        parser.error('reference-intake and reference-prefix must be supplied together')
    if bool(args.current_source_root) != bool(args.current_source_association):
        parser.error('current-source-root and current-source-association must be supplied together')
    if args.current_source_root and not args.required_scope_bindings:
        parser.error('current-source-root and current-source-association require required-scope-bindings')
    if args.original_phase_manifest:
        from phase_original_observations import OriginalScopeReview
        review = OriginalScopeReview(Path(__file__).resolve().parent.parent, args.original_phase_manifest)
        result = review.all_original_admission() if args.all_original_observations else review.source_and_original_admission()
    elif args.required_scope_bindings:
        from verification_required_scope import required_scope_bindings
        association = None
        if args.current_source_association:
            path = args.current_source_association.resolve()
            if not path.is_relative_to(args.current_source_root.resolve()):
                parser.error('current-source-association must be inside current-source-root')
            association = {'path': str(path), 'sha256': sha(path)}
        result = required_scope_bindings(args.required_scope_bindings,
                                         current_source_root=args.current_source_root,
                                         current_source_association=association)
    elif args.sdk_manifest:
        from verification_sdk_observations import sdk_observations
        result = sdk_observations(args.sdk_manifest)
    elif args.reference_intake:
        result = reference_inventory(args.reference_intake, args.reference_prefix)
    elif args.coroutine_qualification:
        from verification_coroutine_observations import coroutine_observations
        result = coroutine_observations(args.coroutine_qualification)
    elif args.cache_qualification:
        from verification_cache_observations import cache_observations
        result = cache_observations(args.cache_qualification)
    else:
        result = (command_plan_observations(args.record, args.command_plan) if args.command_plan
              else library_observations(args.library_qualification) if args.library_qualification
              else registry_observations(args.registry_qualification) if args.registry_qualification
              else observation_set(Path(__file__).resolve().parent.parent, args.observation_set))
    if args.output:
        write_json_atomic(args.output, result)
    print(json.dumps({k: v for k, v in result.items() if k not in ('records', 'childRecords', 'providers', 'sourceHashes')}))
