"""Re-derive coroutine outcomes from original owned-process observations.

The old matrix controller/schema digests remain provenance. They do not replace
verification of the actual child commands, program inputs and original oracles.
No historical controller is executed, and no producer-hash exception is added.
"""
import json
from pathlib import Path
import re
import shutil
import subprocess

from verification_observations import InputSnapshot, read, require
from verification_focused_proof import closed_processes, command_plan_observations
from verification_async_clock import instrument_snapshot_clock
from verification_llvm_allocation import instrument_owned_allocation_audit, allocation_failure_entrypoint

ROOT = Path(__file__).resolve().parent.parent


class CoroutineReview:
    def __init__(self, path):
        self.hashes = InputSnapshot()
        self.hashes.hash(Path(__file__))
        self.child_records = []
        self.excluded_browser_observations = 0
        self.path = Path(path).resolve()
        self.hashes.hash(self.path)
        self.qualified = read(self.path)
        browser_format = self.qualified.get('browserDiagnosticFormat', 'legacy-ir-comment')
        browser_expectations = {
            'legacy-ir-comment': 'browser-async-rejection.expected.txt',
            'v05-cli': 'browser-async-cli-rejection.expected.txt',
        }
        require(isinstance(browser_format, str) and browser_format in browser_expectations,
                'COROUTINE_BROWSER_DIAGNOSTIC_FORMAT_INVALID')
        if browser_format == 'v05-cli':
            require(self.qualified.get('status') == 'passed-current-original-matrices26',
                    'COROUTINE_BROWSER_DIAGNOSTIC_FORMAT_REQUIRES_DIRECT_NATIVE')
        self.native_browser_expected = ROOT / 'scripts/probes/async-task-observability' / browser_expectations[browser_format]
        self.contract_path = ROOT / 'scripts/contracts/async-task-observability.json'
        self.contract = read(self.contract_path)
        self.hashes.hash(self.contract_path)
        self.cases = [c for c in self.contract['probeMatrix'] if c.get('managed')]
        require(len(self.cases) == 13, 'COROUTINE_CONTRACT_SCOPE')
        self.controller = ROOT / 'scripts/verify-managed-async-task-observability-matrix.ps1'
        self.hashes.hash(self.controller)
        block = re.search(r'\$diagnosticById = @\{(.*?)\n\}', self.controller.read_text(encoding='utf-8-sig'), re.S)
        require(block is not None, 'COROUTINE_DIAGNOSTIC_CONTRACT_MISSING')
        self.diagnostics = {key: value[1:-1] for key, value in re.findall(
            r"'([^']+)'\s*=\s*(\"[^\"\r\n]*\"|'[^'\r\n]*')", block[1])}
        require(set(self.diagnostics) == {c['id'] for c in self.cases if c['expectation'] == 'compiler-rejected'}
                and all('$' not in v and '`' not in v for v in self.diagnostics.values()), 'COROUTINE_DIAGNOSTIC_CONTRACT_CHANGED')
        self.archived_inputs = {}
        self.historical_stdlib = None
        self.archived_dotnet = None
        self.closure_rechecks = {}
        self.historical_shell = None
        self.closure_shell = None
        if 'closurePowerShell' in self.qualified:
            ref = self.qualified['closurePowerShell']
            path = Path(ref['path'])
            require(self.qualified['status'] == 'passed-current-original-matrices26'
                    and path.is_absolute() and path.name.lower() == 'pwsh.exe'
                    and self.hashes.hash(path) == ref['sha256'].upper(),
                    'COROUTINE_CURRENT_SHELL_CHANGED')
            self.closure_shell = path

    def use_historical_archive(self, archive_path, composite_ref, composite):
        require(self.qualified['status'] == 'passed-original58-current-products',
                'COROUTINE_ARCHIVE_REQUIRES_HISTORICAL_COMPOSITE')
        archive_path = Path(archive_path).resolve()
        self.hashes.hash(archive_path)
        archive = read(archive_path)
        version = archive.get('schemaVersion')
        require(version in (2, 3)
                and archive.get('status') == 'verified-archived-historical-coroutine-project-inputs'
                and self.linked(archive['originalQualification'])[0] == self.path
                and self.linked(archive['originalComposite'])[0] == (ROOT / composite_ref['path']).resolve(),
                'COROUTINE_ARCHIVE_SCOPE')
        if 'closurePowerShell' in archive:
            shell = archive['closurePowerShell']
            path = Path(shell['path'])
            require(path.is_absolute() and path.name.lower() == 'pwsh.exe'
                    and self.hashes.hash(path) == shell['sha256'].upper(), 'COROUTINE_CURRENT_SHELL_CHANGED')
            self.closure_shell = path
        allowed = {str(self.controller), str(ROOT / 'scripts/verification_llvm_allocation.py')}
        historical_closure = str(ROOT / 'scripts/verify-llvm-direct-call-closure.ps1')
        if version == 2:
            allowed.add(str(ROOT / 'stdlib/std/net/quic/protection.slg'))
            require(set(archive['inputs']) in (allowed, allowed | {historical_closure}), 'COROUTINE_ARCHIVE_SCOPE')
        else:
            from verification_stdlib_history import check_library_history, library_pins
            self.historical_stdlib = library_pins(ROOT, composite['inputHashesStart'])
            _, changed, _ = check_library_history(self.hashes, ROOT, ROOT, self.historical_stdlib,
                                                  archive_path, archive['inputs'])
            allowed.update((historical_closure, str(ROOT / 'scripts/run-focused-command-plan.py')))
            allowed.update(str(ROOT / name) for name in changed)
            require(set(archive['inputs']) == allowed, 'COROUTINE_ARCHIVE_SCOPE')
            if 'managedHost' in archive:
                host = archive['managedHost']
                saved = Path(host['path']).resolve()
                require(saved == archive_path.parent / 'host/dotnet.exe'
                        and self.hashes.hash(saved) == host['sha256'].upper(), 'COROUTINE_HOST_ARCHIVE_CHANGED')
                self.archived_dotnet = saved
        for name, ref in archive['inputs'].items():
            path = Path(ref['path']).resolve()
            require(path.is_relative_to(archive_path.parent)
                    and (version == 2 or path == archive_path.parent / Path(name).relative_to(ROOT))
                    and composite['inputHashesStart'].get(name, '').upper()
                       == ref['sha256'].upper() == self.hashes.hash(path), 'COROUTINE_ARCHIVE_INPUT_CHANGED')
            self.archived_inputs[Path(name)] = path

    def observed_input_path(self, path, digest):
        path = Path(path).resolve()
        if path.is_file() and self.hashes.hash(path) == digest.upper():
            return path
        return self.archived_inputs.get(path, path)

    def observe_closure_shell(self, process, pins):
        command = process['command']
        closure = ROOT / 'scripts/verify-llvm-direct-call-closure.ps1'
        if not (self.archived_inputs and len(command) == 6
                and command[1:5] == ['-NoProfile', '-File', str(closure), '-LlvmPath']):
            return None
        shell = Path(command[0])
        digest = pins.get(str(shell), '').upper()
        llvm = Path(command[-1]).resolve()
        require(shell.name.casefold() == 'pwsh.exe'
                and re.fullmatch('[0-9A-F]{64}', digest)
                and shell.is_absolute() and llvm.is_relative_to(ROOT / 'artifacts/verification/runs')
                and process['exit'] == 0 and not self.raw(process['stderrPath']),
                'COROUTINE_HISTORICAL_CLOSURE_SCOPE')
        require(self.historical_shell in (None, (shell, digest)), 'COROUTINE_HISTORICAL_CLOSURE_SHELL_CHANGED')
        self.historical_shell = (shell, digest)
        self.closure_rechecks[llvm] = closure
        return shell

    def recheck_historical_closure(self):
        if not self.closure_rechecks:
            return
        # The closed records pin the historical shell. Verify the preserved
        # LLVM again on the available shell without executing the old binary.
        from concurrent.futures import ThreadPoolExecutor
        shell = self.closure_shell or Path(shutil.which('pwsh')).resolve()
        self.hashes.hash(shell)
        for llvm, closure in self.closure_rechecks.items():
            self.hashes.hash(llvm)
            self.hashes.hash(closure)

        def recheck(item):
            llvm, closure = item
            result = subprocess.run([str(shell), '-NoProfile', '-File', str(closure), '-LlvmPath', str(llvm)],
                                    capture_output=True, timeout=45)
            require(result.returncode == 0 and not result.stderr, 'COROUTINE_HISTORICAL_CLOSURE_RECHECK_FAILED')

        with ThreadPoolExecutor(max_workers=2) as executor:
            for _ in executor.map(recheck, self.closure_rechecks.items()):
                pass

    def linked(self, ref):
        path = (ROOT / ref['path']).resolve()
        require(path.is_relative_to(ROOT) and self.hashes.hash(path) == ref['sha256'].upper(), 'COROUTINE_REFERENCE_CHANGED')
        return path, read(path)

    def raw(self, path):
        self.hashes.hash(path)
        return Path(path).read_bytes()

    def primitive_children(self, directory, compiler):
        children = []
        for path in sorted(directory.glob('process-*/result.json')):
            digest = self.hashes.hash(path)
            self.child_records.append({'path': path.relative_to(ROOT).as_posix(), 'sha256': digest})
            record = read(path)
            require(record.get('status') == 'observed-not-qualified' and record.get('inputsStable') is True
                    and record.get('processesStopped') is True and len(record.get('processes', [])) == 1,
                    'COROUTINE_CHILD_NOT_CLOSED')
            process = next(iter(closed_processes(record, path, self.hashes).values()))
            require(process['exit'] == record['programExit'], 'COROUTINE_CHILD_EXIT_CHANGED')
            historical_shell = self.observe_closure_shell(process, record['inputHashes'])
            for name, digest in record['inputHashes'].items():
                if Path(name) == historical_shell:
                    continue
                observed = self.observed_input_path(name, digest)
                if (self.archived_dotnet and compiler.suffix.lower() == '.dll'
                        and Path(name) == Path(shutil.which('dotnet')).resolve()
                        and process['command'][:2] == [name, str(compiler)]):
                    # Only read the old host bytes. The pinned child command
                    # and its original input digest are still authoritative.
                    observed = self.archived_dotnet
                require(self.hashes.hash(observed) == digest.upper(), 'COROUTINE_CHILD_INPUT_CHANGED')
            children.append(process)
        require(bool(children), 'COROUTINE_CHILDREN_MISSING')
        return children

    def runtime_inputs(self, record, managed_path, comparison):
        require(record['inputHashesStart'] == record['inputHashesEnd'] and not record['inputDrift']
                and not record['compilerDrift'], 'COROUTINE_ORIGINAL_INPUTS_UNSTABLE')
        compiler = Path(record['compilerPath']).resolve()
        require(self.hashes.hash(compiler) == record['compilerSha256Start'] == record['compilerSha256End']
                == record['expectedCompilerSha256'], 'COROUTINE_COMPILER_CHANGED')
        paths = {'compiler': compiler, 'contract': self.contract_path,
                 'allocationInstrumenter': ROOT / 'scripts/verification_llvm_allocation.py',
                 'auditShim': ROOT / 'tests/native-interop/owned_array_audit.c',
                 'clang': ROOT / '.tools/llvm-22.1.8/bin/clang.exe',
                 'llvmAs': ROOT / '.tools/llvm-22.1.8/bin/llvm-as.exe',
                 'closure': ROOT / 'scripts/verify-llvm-direct-call-closure.ps1',
                 'processBridge': ROOT / 'scripts/verification_process_bridge.py',
                 'processSupervisor': ROOT / 'scripts/verification_execution.py',
                 'processPython': Path(shutil.which('python')).resolve()}
        require(set(paths).issubset(record['inputHashesStart'])
                and {n[7:] for n in record['inputHashesStart'] if n.startswith('source:')} == {c['id'] for c in self.cases}
                and {n[9:] for n in record['inputHashesStart'] if n.startswith('expected:')} ==
                    {c['id'] for c in self.cases if c['expectation'] != 'compiler-rejected'}, 'COROUTINE_RUNTIME_SCOPE_CHANGED')
        if record['compilerKind'] == 'managed':
            require({n[8:] for n in record['inputHashesStart'] if n.startswith('runtime:')} ==
                    {p.name for p in compiler.parent.iterdir() if p.is_file() and p.suffix in ('.dll', '.json')},
                    'COROUTINE_MANAGED_RUNTIME_SCOPE_CHANGED')
        managed = read(managed_path)
        for name, digest in record['inputHashesStart'].items():
            if name in ('verifier', 'schema'):
                # These are immutable controller provenance, not child inputs.
                require(isinstance(digest, str) and re.fullmatch('[0-9A-Fa-f]{64}', digest), 'COROUTINE_CONTROLLER_METADATA_CHANGED')
                continue
            if name.startswith('source:'):
                definitions = [c for c in self.cases if c['id'] == name[7:]]
                require(len(definitions) == 1, 'COROUTINE_SOURCE_SCOPE_CHANGED')
                path = ROOT / definitions[0]['source']
            elif name.startswith('expected:'):
                definitions = [c for c in self.cases if c['id'] == name[9:]]
                require(len(definitions) == 1, 'COROUTINE_ORACLE_SCOPE_CHANGED')
                path = (ROOT / definitions[0]['source']).with_suffix('.expected.txt')
            elif name.startswith('stdlib:'):
                path = ROOT / name[7:]
            elif name.startswith('runtime:'):
                path = compiler.parent / name[8:]
            elif name.startswith('managed:runtime:'):
                path = Path(managed['compilerPath']).parent / name[16:]
            elif name == 'managedCompiler':
                path = Path(managed['compilerPath'])
            elif name == 'managedResult':
                path = managed_path
            elif name == 'sourceComparison':
                path = comparison
            elif name == 'clockInstrumenter':
                path = ROOT / 'scripts/verification_async_clock.py'
            elif name == 'nativeBrowserExpected' and record['compilerKind'] == 'native':
                path = self.native_browser_expected
            else:
                require(name in paths, 'COROUTINE_UNKNOWN_RUNTIME_INPUT')
                path = paths[name]
            require(self.hashes.hash(self.observed_input_path(path, digest)) == digest.upper(),
                    'COROUTINE_RUNTIME_INPUT_CHANGED')
        self.check_library_inputs(record['inputHashesStart'])
        return compiler

    def check_library_inputs(self, inputs):
        rows = [(Path(n[7:]).as_posix(), h.upper()) for n, h in inputs.items() if n.startswith('stdlib:')]
        pins = dict(rows)
        require(len(pins) == len(rows), 'COROUTINE_STDLIB_SCOPE_CHANGED')
        if self.historical_stdlib is not None:
            require(pins == self.historical_stdlib, 'COROUTINE_STDLIB_HISTORY_CHANGED')
        else:
            require(pins.keys() == {p.relative_to(ROOT).as_posix() for p in (ROOT / 'stdlib').rglob('*.slg')},
                    'COROUTINE_STDLIB_SCOPE_CHANGED')

    def side(self, path, record, selected, managed_path, comparison, native=False):
        compiler = self.runtime_inputs(record, managed_path, comparison)
        children = self.primitive_children(path.parent, compiler)
        closure_shell = (self.historical_shell[0] if self.historical_shell
                         else self.closure_shell or Path(shutil.which('pwsh')).resolve())
        rows = {c['id']: c for c in record['cases']}
        all_ids = {c['id'] for c in self.cases}
        full_native = native and record.get('status') == 'passed'
        browser_command = [str(compiler), 'wasm-stdlib', str(ROOT / 'stdlib'),
                           str(ROOT / next(c['source'] for c in self.cases
                                           if c['id'] == 'browser-async-actionable-rejection'))]
        expected_ids = all_ids - {'browser-async-actionable-rejection'} if native and not full_native else all_ids
        require(len(rows) == len(record['cases']) == len(expected_ids) and set(rows) == set(selected) == expected_ids,
                'COROUTINE_SELECTED_CASE_MISSING')
        if full_native:
            require(record['completed'] == record['total'] == 13
                    and record['failureIds'] == record['orphanProcessIds'] == []
                    and record['maximumCaseMilliseconds'] == 180000
                    and record['maximumAggregateMilliseconds'] == 900000
                    and sum(c['wholeCaseElapsedMilliseconds'] for c in record['cases']) <= 900000
                    and 'nativeBrowserExpected' in record['inputHashesStart'],
                    'COROUTINE_FULL_NATIVE_SCOPE_CHANGED')
        elif native:
            require(record['status'] == 'failed' and record['completed'] == 12 and record['total'] == 13
                    and record['failureIds'] == ['ASYNC_TASK_OBSERVABILITY_BROWSER_ASYNC_ACTIONABLE_REJECTION_REJECTION_FAILED']
                    and record['failure'] == 'ASYNC_MATRIX_NATIVE_DIAGNOSTIC_DIFFERS_FROM_MANAGED', 'COROUTINE_PARTIAL_SOURCE_SCOPE_CHANGED')
        for child in children:
            owners = [name for name in all_ids if any(a.lower().startswith(str(path.parent / name).lower() + '\\') for a in child['command'])]
            if full_native and child['command'] == browser_command:
                owners.append('browser-async-actionable-rejection')
            require(len(owners) == 1, 'COROUTINE_UNOWNED_CHILD_PROCESS')
            if owners[0] not in expected_ids:
                case = next(c for c in self.cases if c['id'] == owners[0])
                failed_output = path.parent / owners[0] / 'probe.wasm'
                require(child['command'] == [str(compiler), 'build', str(ROOT / case['source']), '-o', str(failed_output),
                        '--target', 'wasm32-browser', '--llvm', str(ROOT / '.tools/llvm-22.1.8'), '-O0', '--keep-temps',
                        '--stdlib', str(ROOT / 'stdlib')] and child['exit'] == 1, 'COROUTINE_EXCLUDED_FAILURE_CHANGED')
                self.excluded_browser_observations += 1
        consumed = []
        for case in self.cases:
            if case['id'] not in selected:
                continue
            row = rows[case['id']]
            require(row['passed'] is True and not row['orphanProcessIds']
                    and row['wholeCaseElapsedMilliseconds'] <= 180000
                    and row['sourceSha256'] == self.hashes.hash(ROOT / case['source']), 'COROUTINE_CASE_CHANGED')
            if row.get('reusedFrom'):
                source_id = row['reusedFrom']
                definition = next(c for c in self.cases if c['id'] == source_id)
                require({k:v for k,v in definition.items() if k != 'id'} == {k:v for k,v in case.items() if k != 'id'},
                        'COROUTINE_ALIAS_CONTRACT_CHANGED')
                omitted = {'id', 'reusedFrom', 'wholeCaseElapsedMilliseconds'}
                require({k:v for k,v in row.items() if k not in omitted} ==
                        {k:v for k,v in rows[source_id].items() if k not in omitted}, 'COROUTINE_ALIAS_CHANGED')
                continue
            folder = path.parent / case['id']
            prefix = str(folder).lower() + '\\'
            processes = [p for p in children if any(a.lower().startswith(prefix) for a in p['command'])]
            if full_native and case['id'] == 'browser-async-actionable-rejection':
                processes = [p for p in children if p['command'] == browser_command]
            require(set(row['rootProcessIds']) == {p['pid'] for p in processes}, 'COROUTINE_CASE_PROCESS_SCOPE')
            used = set()

            def stage(command, exit_code=0, stem=None):
                matches = [p for p in processes if p['command'] == command]
                require(len(matches) == 1 and matches[0]['stdoutPath'] not in used
                        and matches[0]['exit'] == exit_code, 'COROUTINE_COMMAND_OR_EXIT_CHANGED')
                process = matches[0]
                used.add(process['stdoutPath'])
                stdout, stderr = self.raw(process['stdoutPath']), self.raw(process['stderrPath'])
                if stem:
                    require(stdout == self.raw(folder / (stem + '.stdout.txt'))
                            and stderr == self.raw(folder / (stem + '.stderr.txt')), 'COROUTINE_CAPTURE_CHANGED')
                return stdout, stderr

            target = 'wasm32-browser' if case['id'] == 'browser-async-actionable-rejection' else 'windows-x64'
            exe = folder / ('probe.wasm' if target == 'wasm32-browser' else 'probe.exe')
            args = ['build', str(ROOT / case['source']), '-o', str(exe), '--target', target,
                    '--llvm', str(ROOT / '.tools/llvm-22.1.8'), '-O0', '--keep-temps']
            command = [str(compiler), *args, '--stdlib', str(ROOT / 'stdlib')] if native else [str(Path(shutil.which('dotnet')).resolve()), str(compiler), *args]
            native_browser = full_native and case['id'] == 'browser-async-actionable-rejection'
            if native_browser:
                command = [str(compiler), 'wasm-stdlib', str(ROOT / 'stdlib'), str(ROOT / case['source'])]
            stdout, stderr = stage(command, case['expectedBuildExit'], 'compile')
            diagnostics = (stdout + stderr).decode('utf-8')
            require(row['warningCount'] == len(re.findall(r'\bwarning\b', diagnostics, re.I))
                    and row['noteCount'] == len(re.findall(r'\bnote\b', diagnostics, re.I)), 'COROUTINE_DIAGNOSTIC_COUNT_CHANGED')
            if case['expectation'] == 'compiler-rejected':
                require(self.diagnostics[case['id']] in diagnostics and row['diagnosticMatched'] is True
                        and not exe.exists(), 'COROUTINE_REJECTION_CHANGED')
                if native_browser:
                    require(stdout == self.raw(self.native_browser_expected) and not stderr,
                            'COROUTINE_BROWSER_ORIGINAL_OUTPUT_CHANGED')
                elif native:
                    require(stderr == self.raw(managed_path.parent / case['id'] / 'compile.stderr.txt'), 'COROUTINE_PAIRED_DIAGNOSTIC_CHANGED')
            else:
                require(not stderr and row['warningCount'] == row['noteCount'] == 0, 'COROUTINE_COMPILE_DIAGNOSTIC')
                expected = self.raw((ROOT / case['source']).with_suffix('.expected.txt'))
                stdout, stderr = stage([str(exe)], 0, 'native')
                require(stdout == expected and not stderr and row['nativeExact'] is True, 'COROUTINE_REAL_RUNTIME_CHANGED')
                llvm = Path(str(exe) + '.ll')
                self.hashes.hash(llvm)
                stdout, stderr = stage([str(ROOT / '.tools/llvm-22.1.8/bin/llvm-as.exe'), str(llvm), '-o', str(folder / 'probe.bc')], 0, 'llvm-as')
                require(not stdout and not stderr, 'COROUTINE_ASSEMBLY_CHANGED')
                _, stderr = stage([str(closure_shell), '-NoProfile', '-File',
                    str(ROOT / 'scripts/verify-llvm-direct-call-closure.ps1'), '-LlvmPath', str(llvm)], 0, 'v004')
                require(not stderr, 'COROUTINE_CLOSURE_CHANGED')
                if row.get('controlledClockExact'):
                    controlled = folder / 'probe.controlled.ll'
                    control_exe = folder / 'probe.controlled.exe'
                    instrument = ROOT / 'scripts/verification_async_clock.py'
                    checkpoint = 'probes.async_task_observability.parent_child_states.printSnapshot'
                    _, stderr = stage([str(Path(shutil.which('python')).resolve()), str(instrument), '--input', str(llvm), '--output', str(controlled),
                        '--checkpoint', checkpoint, '--release-after', '4', '--base-millis', '1000', '--delay-millis', '5'], 0, 'controlled-0')
                    manifest_path = controlled.with_suffix('.clock.json')
                    self.hashes.hash(manifest_path)
                    manifest = read(manifest_path)
                    require(not stderr and controlled.read_text(encoding='utf-8-sig') == allocation_failure_entrypoint(instrument_snapshot_clock(
                        llvm.read_text(encoding='utf-8-sig'), checkpoint, 4, 1000, 5))
                        and manifest['originalSha256'] == self.hashes.hash(llvm)
                        and manifest['outputSha256'] == self.hashes.hash(controlled)
                        and manifest['claimsOriginalRealClockPassed'] is False, 'COROUTINE_CONTROLLED_IR_CHANGED')
                    commands = [
                        [str(ROOT / '.tools/llvm-22.1.8/bin/clang.exe'), '-Wno-override-module', str(controlled), '-O0', '-o', str(control_exe), '-lws2_32', '-lshell32', '-lbcrypt', '-lole32'],
                        [str(ROOT / '.tools/llvm-22.1.8/bin/llvm-as.exe'), str(controlled), '-o', str(folder / 'probe.controlled.bc')],
                        [str(closure_shell), '-NoProfile', '-File', str(ROOT / 'scripts/verify-llvm-direct-call-closure.ps1'), '-LlvmPath', str(controlled)],
                        [str(control_exe)]]
                    for index, command in enumerate(commands, 1):
                        output, error = stage(command, 0, 'controlled-' + str(index))
                        require(not error, 'COROUTINE_CONTROLLED_STAGE_FAILED')
                    require(output == expected and row['claimsOriginalRealClockPassed'] is True, 'COROUTINE_CONTROLLED_CLOCK_NOT_REAL_CLOCK')
                if case['id'] == 'production-off-zero-overhead':
                    gate = self.contract['productionOffGate']
                    text = llvm.read_text(encoding='utf-8-sig')
                    require(gate['taskControlLlvmType'] in text and f"%control = call ptr @sollang_alloc(i64 {gate['taskControlBytes']})" in text
                            and not re.search(r'sollang_diagnostic_|diagnostic_session|diagnostic_header', text, re.I), 'COROUTINE_PRODUCTION_LAYOUT_CHANGED')
                    audit_llvm = folder / 'probe.audit.ll'
                    code = 'import sys;from pathlib import Path;sys.path.insert(0,str(Path(sys.argv[1])/"scripts"));from verification_llvm_allocation import instrument_owned_allocation_audit;Path(sys.argv[3]).write_text(instrument_owned_allocation_audit(Path(sys.argv[2]).read_text(encoding="utf-8-sig")),encoding="utf-8")'
                    _, error = stage([str(Path(shutil.which('python')).resolve()), '-c', code, str(ROOT), str(llvm), str(audit_llvm)])
                    require(not error and audit_llvm.read_text(encoding='utf-8-sig') == instrument_owned_allocation_audit(text), 'COROUTINE_AUDIT_IR_CHANGED')
                    audit = folder / 'probe.audit.exe'
                    output, error = stage([str(ROOT / '.tools/llvm-22.1.8/bin/clang.exe'), '-Wno-override-module', '-DEXPECTED_ALLOCATIONS=2', str(audit_llvm),
                        str(ROOT / 'tests/native-interop/owned_array_audit.c'), '-O1', '-o', str(audit), '-lws2_32', '-lshell32', '-lbcrypt', '-lole32'], 0, 'audit-link')
                    require(not output and not error, 'COROUTINE_AUDIT_LINK_CHANGED')
                    output, error = stage([str(audit)], 0, 'audit')
                    require(not error and b'allocations=2,releases=2' in output and row['allocationParity'] is True, 'COROUTINE_ALLOCATION_CHANGED')
            require(used == {p['stdoutPath'] for p in processes}, 'COROUTINE_UNEXPLAINED_PROCESS')
            consumed.extend(processes)
        return consumed


def coroutine_matrix_references(qualified):
    """Select one explicit legacy/completed-matrix protocol, never both."""
    require(qualified.get('matrixCompleted') == qualified.get('matrixTotal') == 26,
            'COROUTINE_QUALIFICATION_SCOPE')
    if qualified.get('status') == 'passed-original58-current-products':
        require(qualified.get('completed') == qualified.get('total') == 58
                and 'nativeMatrix' not in qualified, 'COROUTINE_QUALIFICATION_SCOPE')
        native = qualified.get('nativeMatrixComposite')
    elif qualified.get('status') == 'passed-current-original-matrices26':
        require(qualified.get('completed') == qualified.get('total') == 26
                and all(qualified.get(k) is False for k in
                        ('claimsWholeDecisionComplete', 'claimsPhaseComplete', 'claimsGoalComplete'))
                and 'nativeMatrixComposite' not in qualified and 'nativeReuseAudit' not in qualified
                and isinstance(qualified.get('sourceComparison'), dict), 'COROUTINE_QUALIFICATION_SCOPE')
        native = qualified.get('nativeMatrix')
    else:
        require(False, 'COROUTINE_QUALIFICATION_SCOPE')
    refs = {'managed': qualified.get('managedMatrix'), 'selfhost': native}
    require(all(isinstance(ref, dict) and {'path', 'sha256'}.issubset(ref) for ref in refs.values()),
            'COROUTINE_QUALIFICATION_SCOPE')
    return refs


def coroutine_observations(path, *, historical_archive=None):
    review = CoroutineReview(path)
    q = review.qualified
    refs = coroutine_matrix_references(q)
    direct = q['status'] == 'passed-current-original-matrices26'
    managed_path, managed = review.linked(refs['managed'])
    native_path, native = review.linked(refs['selfhost'])
    if historical_archive is not None:
        review.use_historical_archive(historical_archive, refs['selfhost'], native)
    if direct:
        comparison, compared = review.linked(q['sourceComparison'])
        require(compared.get('status') == 'compared-before-slg-edit' and 'sourceResults' not in native,
                'COROUTINE_DIRECT_NATIVE_SCOPE')
    else:
        _, audit = review.linked(q['nativeReuseAudit'])
        comparison = ROOT / 'artifacts/verification/current/source-semantic-analysis/cooperative-coroutine/matrix-source-comparison.json'
    review.hashes.hash(comparison)
    for value in (managed, native):
        require(value['status'] == 'passed' and value['completed'] == value['total'] == len(value['cases']) == 13
                and value['failureIds'] == value['orphanProcessIds'] == [] and value['maximumCaseMilliseconds'] == 180000
                and [c['id'] for c in value['cases']] == [c['id'] for c in review.cases], 'COROUTINE_MATRIX_SCOPE')
    require(native['inputHashesStart'] == native['inputHashesEnd']
            and native['maximumAggregateMilliseconds'] == 900000, 'COROUTINE_COMPOSITE_CHANGED')
    if not direct:
        require(native['sourceResults'] == audit['sourceResults'], 'COROUTINE_COMPOSITE_CHANGED')
        for name, digest in native['inputHashesStart'].items():
            require(review.hashes.hash(review.observed_input_path(name, digest)) == digest.upper(),
                    'COROUTINE_COMPOSITE_INPUT_CHANGED')
    managed_children = review.side(managed_path, managed, [c['id'] for c in review.cases], managed_path, comparison)
    native_children, covered = [], []
    sources = ([dict(refs['selfhost'], caseIds=[c['id'] for c in review.cases])]
               if direct else native['sourceResults'])
    for ref in sources:
        source_path, source = review.linked({'path': ref['path'], 'sha256': ref['sha256']})
        if ref['caseIds'] == ['browser-async-actionable-rejection']:
            plan = ROOT / 'artifacts/verification/current/source-semantic-analysis/cooperative-coroutine/browser-command-plan.json'
            if historical_archive is None:
                command_plan_observations(source_path, plan)
            else:
                command_plan_observations(source_path, plan, input_resolver=review.observed_input_path)
            process = source['processes'][0]
            expected = ROOT / 'scripts/probes/async-task-observability/browser-async-rejection.expected.txt'
            require(review.raw(process['stdoutPath']) == review.raw(expected) and not review.raw(process['stderrPath']), 'COROUTINE_BROWSER_ORIGINAL_OUTPUT_CHANGED')
            native_children.extend(source['processes'])
        else:
            native_children.extend(review.side(source_path, source, ref['caseIds'], managed_path, comparison, native=True))
            source_rows = {c['id']:c for c in source['cases']}
            require(all(next(c for c in native['cases'] if c['id'] == name) == source_rows[name] for name in ref['caseIds']), 'COROUTINE_COMPOSITE_CASE_CHANGED')
        covered.extend(ref['caseIds'])
    require(len(covered) == len(set(covered)) == 13 and set(covered) == {c['id'] for c in review.cases}, 'COROUTINE_COMPOSITE_CASE_SCOPE')
    require({p['pid'] for p in managed_children} == set(managed['rootProcessIds'])
            and {p['pid'] for p in native_children} == set(native['rootProcessIds']), 'COROUTINE_ROOT_PROCESS_SCOPE')
    require(sum(c['wholeCaseElapsedMilliseconds'] for c in native['cases']) <= 900000, 'COROUTINE_AGGREGATE_BUDGET')
    schema = ROOT / 'scripts/contracts/async-task-observability-managed-matrix-result.schema.json'
    review.hashes.hash(schema)
    quote = lambda p: "'" + str(p).replace("'", "''") + "'"
    code = ("$ErrorActionPreference='Stop'; "
        "$ast=[Management.Automation.Language.Parser]::ParseFile(" + quote(review.controller) + ",[ref]$null,[ref]$null); "
        "$fn=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Confirm-MatrixSchemaControls'},$true); "
        "if($null -eq $fn){throw 'MISSING_SCHEMA_CONSUMER'}; Invoke-Expression $fn.Extent.Text; "
        "$counts=@(foreach($p in @(" + quote(managed_path) + ',' + quote(native_path) + ")) { "
        "$record=Get-Content -LiteralPath $p -Raw | ConvertFrom-Json; Confirm-MatrixSchemaControls $record " + quote(schema) + " }); "
        "if($counts.Count -ne 2 -or @($counts | Where-Object {$_ -ne 9}).Count -ne 0){throw 'SCHEMA_CONTROLS_FAILED'}; "
        "@{passed=$true;records=2;negativeCasesPerRecord=9}|ConvertTo-Json -Compress")
    schema_result = subprocess.run([str(review.closure_shell or 'pwsh'), '-NoProfile', '-NonInteractive', '-Command', code],
                                   capture_output=True, text=True, encoding='utf-8', check=True, timeout=60)
    controls = json.loads(schema_result.stdout)
    require(controls == {'passed': True, 'records': 2, 'negativeCasesPerRecord': 9}, 'COROUTINE_SCHEMA_CONTROLS_CHANGED')
    review.recheck_historical_closure()
    review.hashes.finish()
    return {'schemaVersion': 1, 'status': 'verified-original-coroutine-matrices-read-only',
            'completedRecords': 2, 'totalRecords': 2, 'completed': 26, 'total': 26,
            'newCompilerInvocations': 0, 'newRuntimeExecutions': 0, 'phaseCompletionCredit': 0,
            'schemaControls': controls,
            'originalChildProcessObservations': {'managed': len(managed_children), 'native': len(native_children)},
            'excludedOriginalFailedBrowserObservations': review.excluded_browser_observations,
            'childRecords': review.child_records,
            'consumer': {'path': Path(__file__).relative_to(ROOT).as_posix(), 'sha256': review.hashes.hash(Path(__file__))},
            'controllerEvidence': 'Historical controller/schema digests remain provenance; child commands, executable inputs and original oracles were independently revalidated. No producer exception added.',
            'qualification': {'path': review.path.relative_to(ROOT).as_posix(), 'sha256': review.hashes.hash(review.path)}}
