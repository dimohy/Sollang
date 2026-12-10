"""Read shared checked-source producers, emitted LLVM and static diagnostics.

The producer, contract, complete inputs and raw process streams remain the
authority. Lifecycle-cleaned generated files are read from their preserved
stdout and recorded hashes. This reader never executes a compiler or program.
"""
import argparse
from datetime import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re

from source_phase_context import authority
from verification_focused_proof import closed_processes, generic_proof
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require

ROOT = Path(__file__).resolve().parent.parent
CASE_FIELDS = frozenset(('id', 'source', 'additionalSources', 'programSource',
    'observedSourceOrder', 'runArguments', 'exit', 'stderr', 'stdout',
    'runStderr', 'expectedRuntimeExit', 'expectedEmittedRuntimeExit', 'emittedLlvm',
    'expectedEmittedRawStdout', 'expectedAllocations'))


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path(__file__).with_name(name))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def process_text(data):
    """Match the runner's text-mode newlines; raw hashes and raw oracles stay exact."""
    return data.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')


def observe(record_path, contract_path, *, root=ROOT, input_resolver=None):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    def local(name):
        path = (root/name).resolve()
        require(path.is_relative_to(root), 'CHECKED_SOURCE_REFERENCE_BOUNDARY')
        return path
    record_path, contract_path = local(record_path), local(contract_path)
    hashes.hash(record_path)
    hashes.hash(contract_path)
    contract = read(contract_path)
    require(contract.get('schemaVersion') == 1 and bool(contract.get('cases')),
            'CHECKED_SOURCE_CONTRACT')
    cases = contract['cases']
    require(all(set(case).issubset(CASE_FIELDS) for case in cases),
            'CHECKED_SOURCE_UNKNOWN_CASE_ORACLE')
    for case in cases:
        if 'expectedEmittedRawStdout' in case:
            require(case.get('emittedLlvm') is True
                    and isinstance(case['expectedEmittedRawStdout'], str),
                    'CHECKED_SOURCE_RAW_ORACLE_INVALID')
        if 'expectedAllocations' in case:
            require(case.get('emittedLlvm') is True
                    and type(case['expectedAllocations']) is int and case['expectedAllocations'] >= 0,
                    'CHECKED_SOURCE_ALLOCATION_ORACLE_INVALID')
    validator = module('verify-checked-package-emitter.py')
    validator.validate_reusable(contract, root)
    runner = module('verify-c385-preir-call-numeric.py')
    def resolve_input(name, digest):
        if input_resolver is not None:
            # Historical readers can locate the original bytes. generic_proof
            # still checks their complete SHA-256 against the execution record.
            return input_resolver(name, digest)
        path = Path(name).resolve()
        return authority.phase_input_file(root, name, digest) if path.is_relative_to(root) else path
    record = generic_proof(record_path, contract_path, len(cases), 'managed',
        prefix='CHECKED_SOURCE_', input_resolver=resolve_input, input_snapshot=hashes)
    require(type(record.get('completed')) is int and type(record.get('total')) is int,
            'CHECKED_SOURCE_COUNT_TYPE')
    pins = record['inputHashes']
    group, producer = contract['reusableCheckedProducer'], record.get('reusableCheckedProducer', {})
    compiler = local(record['managedCompiler'])
    dll = compiler.with_suffix('.dll')
    digest = hashes.hash(dll)
    require(pins.get(str(compiler)) == hashes.hash(compiler)
            and pins.get(str(dll)) == digest == record.get('managedCompilerDllSha256'),
            'CHECKED_SOURCE_COMPILER_CHANGED')
    if 'expectedManagedDllSha256' in contract:
        require(contract['expectedManagedDllSha256'] == digest, 'CHECKED_SOURCE_EXPECTED_COMPILER_CHANGED')
    executable = record_path.parent/'_checked-producer'/group['id']/'probe.exe'
    require(isinstance(producer.get('executableSha256'), str)
            and re.fullmatch(r'[A-F0-9]{64}', producer['executableSha256'])
            and all(producer.get(k) == group[k] for k in ('id', 'source', 'additionalSources', 'stdlibSourceOrder'))
            and producer.get('status') == 'built' and producer.get('buildCount') == 1
            and producer.get('buildExit') == 0 and producer.get('buildStderr') == ''
            and producer.get('consumerStatus') == 'passed'
            and producer.get('consumersCompleted') == producer.get('consumersTotal') == len(cases)
            and producer.get('executable') == str(executable)
            and producer.get('executableSha256') == record['generatedOutputHashes'].get(str(executable)),
            'CHECKED_SOURCE_PRODUCER_CHANGED')
    require(producer.get('programHashes') == {
        c['programSource']: hashes.hash(local(c['programSource'])) for c in cases},
        'CHECKED_SOURCE_PROGRAM_CHANGED')
    processes = closed_processes(record, record_path, hashes)
    consumed = set()
    def stage(folder, name, command, exit_code, *, budget=180):
        key = str(folder/(name+'.stdout'))
        require(key in processes and key not in consumed, 'CHECKED_SOURCE_PROCESS_MISSING_OR_REUSED')
        process = processes[key]
        require(process['command'] == command and process['exit'] == exit_code,
                'CHECKED_SOURCE_COMMAND_OR_EXIT_CHANGED')
        start, finish = (datetime.fromisoformat(process[k]) for k in ('startedAtUtc', 'finishedAtUtc'))
        require(start.tzinfo is not None and finish.tzinfo is not None
                and 0 <= (finish-start).total_seconds() <= budget,
                'CHECKED_SOURCE_PROCESS_TIME')
        consumed.add(key)
        return process, Path(key).read_bytes(), Path(process['stderrPath']).read_bytes()
    bridge = local(contract['windowsLinkBridge']['bridge'])
    require(str(bridge) in pins, 'CHECKED_SOURCE_LINK_BRIDGE_UNPINNED')
    _, policy_stdout, policy_stderr = stage(record_path.parent, 'windows-entry-policy',
        ['dotnet', str(bridge), 'policy', str(dll), digest], 0, budget=30)
    policy = json.loads(policy_stdout)
    require(not policy_stderr.strip() and policy == record.get('windowsEntryPolicy')
            and policy.get('status') == 'passed' and policy.get('compilerAssemblySha256') == digest
            and isinstance(policy.get('entryPoint'), str)
            and re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', policy['entryPoint']),
            'CHECKED_SOURCE_WINDOWS_POLICY')
    if contract.get('formatCheckSources'):
        formatting = record.get('formatPreflight', {})
        formatter = local(formatting['compiler'])
        require(formatting.get('exit') == 0 and formatting.get('sources') == contract['formatCheckSources']
                and str(formatter) in pins, 'CHECKED_SOURCE_FORMAT_CHANGED')
        stage(record_path.parent, 'format-preflight', [str(formatter), 'format', '--check',
            *[str(local(p)) for p in contract['formatCheckSources']]], 0)
    sources = [local(group['source']), *[local(s) for s in group['additionalSources']]]
    require(all(str(s) in pins for s in sources), 'CHECKED_SOURCE_PRODUCER_INPUT_UNPINNED')
    build, _, build_stderr = stage(executable.parent, 'build', [str(compiler), 'build',
        *map(str, sources), '-o', str(executable), '--target', 'windows-x64', '--keep-temps',
        *runner.harness_build_options(contract, 'managed'), '--llvm', str(root/'.tools/llvm-22.1.8')], 0)
    require(not build_stderr.strip(), 'CHECKED_SOURCE_BUILD_DIAGNOSTIC')
    rows = []
    for index, (case, row) in enumerate(zip(cases, record['cases'])):
        folder = record_path.parent/case['id']
        require(folder.parent == record_path.parent and case['id'] not in ('.', '..'),
                'CHECKED_SOURCE_CASE_BOUNDARY')
        require(row.get('status') == 'passed' and row.get('expectedBuildExit') == case['exit'] == 0
                and row.get('buildExit') == 0 and row.get('buildStderr') == case['stderr'] == ''
                and row.get('producerId') == group['id']
                and row.get('producerSha256') == producer['executableSha256']
                and row.get('reusedProducer') is (index > 0)
                and row.get('programSource') == case['programSource']
                and row.get('programSha256') == hashes.hash(local(case['programSource']))
                and row.get('observedSourceOrder') == case['observedSourceOrder']
                and row.get('runArguments') == case['runArguments'], 'CHECKED_SOURCE_CASE_CHANGED')
        require(row.get('wholeCaseBudgetSeconds') == 180
                and type(row.get('wholeCaseElapsedSeconds')) in (int, float)
                and 0 <= row['wholeCaseElapsedSeconds'] <= 180, 'CHECKED_SOURCE_CASE_BUDGET')
        run, stdout, stderr = stage(folder, 'run', [str(executable), *case['runArguments']],
            case.get('expectedRuntimeExit', 0))
        require(process_text(stderr).strip() == case.get('runStderr', '') == row.get('runStderr')
                and row.get('runExit') == row.get('expectedRuntimeExit') == case.get('expectedRuntimeExit', 0),
                'CHECKED_SOURCE_DIAGNOSTIC_CHANGED')
        if case['emittedLlvm']:
            llvm = folder/'emitted.ll'
            require(hashlib.sha256(stdout).hexdigest().upper() == row.get('emittedLlvmSha256')
                    == record['generatedOutputHashes'].get(str(llvm))
                    and len(stdout) == row.get('emittedLlvmBytes'), 'CHECKED_SOURCE_LLVM_CHANGED')
            entry = validator.validate_emitted_entrypoint(stdout.decode('utf-8-sig'), 'windows',
                windows_entry_point=policy['entryPoint'])
            require(entry == row.get('emittedEntryPoint'), 'CHECKED_SOURCE_ENTRY_CHANGED')
            _, _, error = stage(folder, 'assemble',
                [str(root/'.tools/llvm-22.1.8/bin/llvm-as.exe'), str(llvm), '-o', str(folder/'emitted.bc')], 0)
            require(not error.strip() and row.get('assemblyExit') == 0, 'CHECKED_SOURCE_ASSEMBLY')
            _, link_stdout, error = stage(folder, 'native-link', ['dotnet', str(bridge), 'link',
                str(dll), digest, str(root/'.tools/llvm-22.1.8'), str(llvm), str(folder/'emitted.exe'),
                str(folder), '-O1', '1'], 0)
            link = json.loads(link_stdout)
            require(not error.strip() and row.get('nativeLinkExit') == 0 and link == row.get('windowsLink')
                    and link.get('status') == 'passed' and link.get('entryPoint') == entry
                    and link.get('compilerAssemblySha256') == digest and link.get('optimization') == '-O1'
                    and link.get('maximumWorkers') == link.get('resolvedWorkerLimit') == 1,
                    'CHECKED_SOURCE_LINK')
            _, runtime_stdout, runtime_stderr = stage(folder, 'native-run', [str(folder/'emitted.exe')],
                case.get('expectedEmittedRuntimeExit', 0))
            require(row.get('nativeRunExit') == row.get('expectedEmittedRuntimeExit')
                        == case.get('expectedEmittedRuntimeExit', 0)
                    and process_text(runtime_stdout).strip() == row.get('nativeRunStdout') == case['stdout']
                    and not runtime_stderr.strip(), 'CHECKED_SOURCE_RUNTIME_ORACLE')
            if 'expectedEmittedRawStdout' in case:
                require(runtime_stdout.decode('utf-8-sig') == case['expectedEmittedRawStdout'],
                        'CHECKED_SOURCE_RAW_RUNTIME_ORACLE')
            if 'expectedAllocations' in case:
                count = case['expectedAllocations']
                audit_source = local('tests/native-interop/owned_array_audit.c')
                require(pins.get(str(audit_source)) == hashes.hash(audit_source),
                        'CHECKED_SOURCE_ALLOCATION_HARNESS_UNPINNED')
                # Reconstruct the original writer's bytes after generated-file cleanup.
                llvm_text = process_text(stdout)
                audit_text = runner.instrument_owned_allocation_audit(llvm_text)
                audit_digest = hashlib.sha256(audit_text.replace('\n', os.linesep).encode('utf-8')).hexdigest().upper()
                require(audit_digest == row.get('auditLlvmSha256')
                        == record['generatedOutputHashes'].get(str(folder/'audit.ll')),
                        'CHECKED_SOURCE_ALLOCATION_IR_CHANGED')
                _, _, error = stage(folder, 'audit-link',
                    [str(root/'.tools/llvm-22.1.8/bin/clang.exe'), '-Wno-override-module',
                     str(folder/'audit.ll'), str(audit_source), f'-DEXPECTED_ALLOCATIONS={count}',
                     '-O1', '-o', str(folder/'audit.exe'), *runner.WINDOWS_RUNTIME_LIBRARIES], 0)
                require(not error.strip() and row.get('auditLinkExit') == 0,
                        'CHECKED_SOURCE_ALLOCATION_LINK')
                _, audit_stdout, error = stage(folder, 'audit-run', [str(folder/'audit.exe')], 0)
                expected = '\n'.join(p for p in
                    (case['stdout'], f'allocations={count},releases={count}') if p)
                require(not error.strip() and process_text(audit_stdout).strip()
                        == row.get('auditRunStdout') == expected and row.get('auditRunExit') == 0
                        and row.get('expectedAllocations') == count,
                        'CHECKED_SOURCE_ALLOCATION_RUNTIME_ORACLE')
        else:
            require(process_text(stdout).strip() == row.get('runStdout') == case['stdout'],
                    'CHECKED_SOURCE_STATIC_DIAGNOSTIC_ORACLE')
            require(not any(Path(p).parent == folder and '.ll' in Path(p).suffixes
                            for p in record['generatedOutputHashes']), 'CHECKED_SOURCE_NEGATIVE_LLVM')
        used = [processes[p] for p in list(processes) if p in consumed]
        case_processes = [p for p in used if Path(p['stdoutPath']).parent == folder]
        if index == 0:
            case_processes.append(build)
        start = min(datetime.fromisoformat(p['startedAtUtc']) for p in case_processes)
        end = max(datetime.fromisoformat(p['finishedAtUtc']) for p in case_processes)
        require((end-start).total_seconds() <= 180, 'CHECKED_SOURCE_OBSERVED_CASE_BUDGET')
        rows.append({'id': case['id'], 'emittedLlvm': case['emittedLlvm'],
                     'programSha256': row['programSha256'], 'status': 'passed'})
    require(consumed == set(processes), 'CHECKED_SOURCE_UNEXPLAINED_PROCESS')
    hashes.finish()
    return {'schemaVersion': 1, 'status': 'verified-original-shared-checked-source-observations',
        'completed': len(rows), 'total': len(cases), 'cases': rows,
        'emittedRuntimeObservations': sum(c['emittedLlvm'] for c in cases),
        'staticDiagnosticObservations': sum(not c['emittedLlvm'] for c in cases),
        'record': {'path': record_path.relative_to(root).as_posix(), 'sha256': hashes.hash(record_path)},
        'contract': {'path': contract_path.relative_to(root).as_posix(), 'sha256': hashes.hash(contract_path)},
        'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record', type=Path, required=True)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'CHECKED_SOURCE_OUTPUT_EXISTS')
    result = observe(args.record, args.contract)
    write_json_atomic(args.output, result)
    print(json.dumps({k: v for k, v in result.items() if k != 'cases'}))
