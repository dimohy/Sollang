"""Recheck original ExampleTests simple cases without invoking the compiler."""
from datetime import datetime
from pathlib import Path

from verification_observations import InputSnapshot, read, require

ROOT = Path(__file__).resolve().parent.parent


def sdk_observations(manifest_path, *, root=ROOT):
    from source_phase_context import authority
    root = Path(root).resolve()
    hashes = InputSnapshot()

    def linked(ref):
        p = authority.phase_path(root, ref['path'])
        require(hashes.hash(p) == ref['sha256'].upper(), 'SDK_REFERENCE_CHANGED')
        return p, read(p)

    manifest_path = Path(manifest_path).resolve()
    hashes.hash(manifest_path)
    contract = read(manifest_path)
    require(contract.get('schemaVersion') == 1 and contract.get('cases'), 'SDK_EMPTY_SCOPE')
    record_path, record = linked(contract['record'])
    compiler = authority.phase_path(root, contract['compiler']['path'])
    compiler_hash = contract['compiler']['sha256'].upper()
    require(compiler.suffix == '.dll' and hashes.hash(compiler) == compiler_hash
            and Path(record['compiler']).resolve() == compiler
            and record['compilerSha256'] == compiler_hash, 'SDK_COMPILER_CHANGED')
    ids = contract['cases']
    require(len(ids) == len(set(ids)) and record.get('selectedCatalog') == ids
            and [c['id'] for c in record.get('cases', [])] == ids
            and record.get('completed') == record.get('total') == len(ids)
            and record.get('status') == 'passed' and record.get('verificationScope') == 'regression'
            and record.get('target') == 'windows-x64' and record.get('inputsStable') is True
            and record.get('processesStopped') is True, 'SDK_INCOMPLETE_SCOPE')
    pins = record['inputHashes']
    require(pins.get(str(compiler)) == compiler_hash and record['fixtureInputHashes']
            and all(pins.get(n) == digest for n, digest in record['fixtureInputHashes'].items()),
            'SDK_INPUT_SCOPE')
    for name, digest in pins.items():
        require(hashes.hash(Path(name)) == digest.upper(), 'SDK_INPUT_CHANGED')
    cleanup = contract.get('cleanup')
    cleanup_plan, owners = None, []
    if cleanup is not None:
        cleanup_path, cleanup_plan = linked(cleanup['plan'])
        execution_path, cleanup_execution = linked(cleanup['execution'])
        from completed_artifact_plan import validate_plan
        validate_plan(cleanup_plan, completed_execution=cleanup_execution)
        require(execution_path == Path(str(cleanup_path) + '.execution.json')
                and Path(cleanup_plan['repoRoot']).resolve() == root
                and cleanup_execution.get('schemaVersion') == 1
                and cleanup_execution.get('status') == 'completed'
                and cleanup_execution.get('plannedFiles') == cleanup_plan['files']
                and cleanup_execution.get('plannedDirectories') == cleanup_plan['directories']
                and cleanup_execution.get('logicalBytes') == cleanup_plan['logicalBytes'], 'SDK_CLEANUP_NOT_COMPLETE')
        owners = [r for r in cleanup_plan['completionRecords']
                  if Path(r['path']).resolve() == record_path and Path(r['output']).resolve() == record_path.parent]
        require(len(owners) == 1 and owners[0]['sha256'].upper() == hashes.hash(record_path)
                and owners[0]['disposition'] == 'verified-complete'
                and {'output': owners[0]['output'], 'disposition': 'verified-complete', 'recordStatus': 'passed'}
                    in cleanup_execution.get('completionDispositions', [])
                and all(not Path(t['path']).exists() for t in cleanup_plan['targets']), 'SDK_CLEANUP_OWNER')
    parent_processes = record['processes']
    used = set()
    observations = []

    def text(p):
        with Path(p).open(encoding='utf-8-sig', newline='') as stream:
            return stream.read().replace('\r\n', '\n')

    for case in record['cases']:
        case_id = case['id']
        child_path, child = linked({'path': case['resultPath'], 'sha256': case['resultSha256']})
        require(child_path.is_relative_to(record_path.parent / 'cases')
                and child['id'] == case_id and child['status'] == case.get('status') == 'passed'
                and child['oracle'] == case['oracle']
                and child.get('requiresSelfHostCompiler') is case.get('requiresSelfHostCompiler') is False,
                'SDK_CHILD_CHANGED')
        diagnostic = case_id.startswith('diagnostic/')
        name = case_id.removeprefix('diagnostic/')
        source = root / 'examples/regression' / ('diagnostics' if diagnostic else '') / (name + '.slg')
        expected = source.with_suffix('.stderr.contains.txt') if diagnostic else root / 'examples/regression/expected' / (name + '.stdout.txt')
        require(case['oracle'] == {'kind': 'compiler-diagnostic' if diagnostic else 'runtime',
                                  'expectedPath': str(expected), 'requiredLlvmAssertions': False}
                and pins.get(str(source)) == hashes.hash(source)
                and pins.get(str(expected)) == hashes.hash(expected), 'SDK_ORACLE_CHANGED')
        # This reader handles the original simple single-source recipe only.
        # More complex source/argument/LLVM contracts need their own reader.
        extras = expected.parent
        require(all(p in (source, expected) for p in extras.glob(name + '.*'))
                and not source.with_name(name + '.windows-x64.slg').exists()
                and not source.with_suffix('.sources.txt').exists(), 'SDK_UNSUPPORTED_CASE_CONTRACT')
        processes = child['processes']
        require(len(processes) == (1 if diagnostic else 2)
                and len(case['processes']) == len(processes), 'SDK_PROCESS_SCOPE')
        for index, process in zip(case['processes'], processes):
            require(type(index) is int and 0 <= index < len(parent_processes) and index not in used,
                    'SDK_PROCESS_REUSED')
            used.add(index)
            parent = parent_processes[index]
            require(all(process.get(k) == v for k, v in parent.items())
                    and process.get('case') == case_id and process.get('shutdownConfirmed') is True
                    and process.get('error') is None and type(process.get('exit')) is int
                    and process['exit'] == process.get('actualExit')
                    and type(process.get('pid')) is int and process['pid'] > 0
                    and Path(process['workingDirectory']).resolve() == root, 'SDK_PROCESS_NOT_CLOSED')
            start, finish = (datetime.fromisoformat(process[k]) for k in ('startedAtUtc', 'finishedAtUtc'))
            require(start.tzinfo is not None and finish.tzinfo is not None and finish >= start,
                    'SDK_PROCESS_TIME')
            for stream in ('stdout', 'stderr'):
                p = Path(process[stream + 'Path']).resolve()
                require(p.is_relative_to(child_path.parent)
                        and hashes.hash(p) == process[stream + 'Sha256'], 'SDK_RAW_STREAM_CHANGED')
            for name, digest in process['commandInputHashes'].items():
                p = Path(name).resolve()
                if p.exists():
                    require(hashes.hash(p) == digest, 'SDK_COMMAND_INPUT_CHANGED')
                else:
                    require(process['role'] == 'run' and p == Path(process['command'][0]).resolve()
                            and p.is_relative_to(record_path.parent / 'compiler-artifacts'), 'SDK_MISSING_INPUT')
                    require(cleanup_plan is not None, 'SDK_MISSING_CLEANUP')
                    targets = [t for t in cleanup_plan['targets'] if Path(t['path']).resolve() == p]
                    require(len(targets) == 1 and targets[0]['sha256'].upper() == digest
                            and targets[0]['output'] == owners[0]['output'], 'SDK_RETIRED_BINARY_CHANGED')
        build = processes[0]
        command = build['command']
        require(len(command) > 5 and command[:4] == ['dotnet', str(compiler), 'build', str(source)]
                and command[4] == '-o', 'SDK_BUILD_COMMAND')
        output = Path(command[5]).resolve()
        require(output.is_relative_to(record_path.parent / 'compiler-artifacts')
                and command[6:] == ['--target', 'windows-x64', '--llvm', str(root / '.tools/llvm-22.1.8')]
                    + ([] if diagnostic else ['-O1'])
                and build['role'] == 'compile'
                and build['commandInputHashes'].get(str(compiler)) == compiler_hash
                and build['commandInputHashes'].get(str(source)) == pins[str(source)], 'SDK_BUILD_PROFILE_CHANGED')
        if diagnostic:
            require(build['exit'] != 0 and text(expected).strip()
                    and text(expected).strip() in text(build['stdoutPath']) + text(build['stderrPath']),
                    'SDK_DIAGNOSTIC_DIFFERS')
        else:
            run = processes[1]
            require(build['exit'] == 0 and run['exit'] == 0 and run['role'] == 'run'
                    and run['command'] == [str(output)] and run.get('input') is None
                    and run.get('environment') is None and build.get('input') is None
                    and build.get('environment') is None
                    and set(run['commandInputHashes']) == {str(output)}
                    and text(run['stdoutPath']) == text(expected), 'SDK_RUNTIME_DIFFERS')
        observations.append({'id': case_id, 'processCount': len(processes),
                             'childRecord': {'path': str(child_path), 'sha256': hashes.hash(child_path)}})
    require(used == set(range(len(parent_processes))), 'SDK_UNASSIGNED_PROCESS')
    hashes.finish()
    return {'schemaVersion': 1, 'status': 'verified-original-sdk-simple-observations',
            'record': contract['record'], 'completedRecords': 1, 'totalRecords': 1,
            'completed': len(ids), 'total': len(ids), 'observations': observations,
            'manifest': {'path': str(manifest_path), 'sha256': hashes.hash(manifest_path)},
            'consumer': {'path': str(Path(__file__).resolve()), 'sha256': hashes.hash(Path(__file__))},
            'newCompilerInvocations': 0, 'phaseCompletionCredit': 0,
            'evidenceLimit': 'Original SDK records do not record per-process natural-shutdown drain observations.'}
