"""Validate the retained platform, ABI and code generation cache roles on the current products."""
from pathlib import Path
import re

from completed_artifact_plan import RETAINED_OUTPUT
from verification_focused_proof import closed_processes, library_observations
from verification_observations import read, require

ROOT = Path(__file__).resolve().parent.parent

GENERIC = {'console': 'console', 'windows': 'windows', 'storage': 'storage',
           'parallel-frame': 'parallel-frame', 'runtimeContext': 'runtime-context',
           'coroutineRelease': 'coroutine', 'compiledPolicy': 'policy'}
BROWSER = {'browser': [0, 0, 0, 1, 0], 'stderr': [0, 0, 1, 1, 1, 1, 0, 0, 1, 1, 1]}
LINUX = {'linux': ['한글 environment value\n\nmissing\n', 'missing\n' * 4],
         'posix': ['', 'http-empty-request-body=ok\n', 'http-persistent-pipeline=ok\n']}


def evidence(reader, ref, compilers, size):
    unit = reader.linked(ref)
    require(unit['status'] == 'passed' and unit['completed'] == unit['total'] == unit['passed'] == size
            and unit['native'] == compilers['selfhost'] and unit['managed'] == compilers['managed'],
            'REPLAY_TARGET_COMPILERS')
    for item in [*unit['sources'], unit['build'], unit['managedBuild']]:
        require(reader.reference(item['path']) == item, 'REPLAY_TARGET_SOURCE')
    return unit


def execution(reader, ref, compiler, count, *, exit_code=0, inputs=()):
    proof = reader.linked(ref)
    require(proof['status'] == 'passed' and proof['inputsStable'] is True and proof['processesStopped'] is True
            and proof['completed'] == proof['total'] == len(proof['cases']) == count
            and all(c['passed'] is True for c in proof['cases']), 'REPLAY_TARGET_EXECUTION')
    pins = proof['inputHashes']
    require(all(pins.get(str(reader.local(item['path']))) == item['sha256'] for item in [compiler, *inputs])
            and all(reader.hashes.hash(Path(name) if Path(name).is_absolute() else reader.local(name)) == digest
                    for name, digest in pins.items()), 'REPLAY_TARGET_INPUTS')
    processes = closed_processes(proof, reader.local(ref['path']), reader.hashes)
    require(processes and all(p['exit'] == exit_code and not p.get('orphanProcessIds') for p in processes.values()),
            'REPLAY_TARGET_COMMAND')
    return proof


def stderr_arguments(case, args, side):
    # For interpolation both implementations test the initial write, body and
    # final LF. The managed emitter splits the body into five writes.
    middle = '1,1,1,1,' if side == 'managed' else ''
    expected = {'default': '', 'nonzero': '2,-1,1', 'first': '0,1,1',
                'body': '1,0,1', 'newline': '1,1,0', 'all': '0,0,0', 'interpolated': '',
                'mixed-0': '2,-1,' + middle + '1', 'mixed-1': '0,-1,' + middle + '1',
                'mixed-2': '2,0,' + middle + '1', 'mixed-3': '2,-1,' + middle + '0'}[case['id']]
    values = [a for a in args if a.startswith('--eprint-statuses')]
    require(case.get('host', case.get('hostReturnValues')) == expected
            and values == (['--eprint-statuses=' + expected] if expected else []), 'REPLAY_STDERR_WRITES')
    return [a for a in args if a not in values]


def check_browser(key, cases, processes, side):
    expected = BROWSER[key]
    statuses = [t.get('programExit', t.get('expectedProgramExit')) for t in cases]
    calls = [p for p in processes if Path(p['command'][0]).name == 'node.exe']
    require(statuses == expected and len(calls) == len(expected), 'REPLAY_BROWSER_EXIT')
    result = []
    for case, call, code in zip(cases, calls, expected, strict=True):
        args = call['command']
        require(Path(args[1]).name == 'verify-browser-program.mjs'
                and [a for a in args if a.startswith('--expected-exit')] ==
                ([] if case['id'] == 'standard-error' and code == 0 else [f'--expected-exit={code}'])
                and not Path(call['stderrPath']).read_bytes()
                and Path(call['stdoutPath']).read_bytes().startswith(b'PASS browser program: '),
                'REPLAY_BROWSER_HOST')
        if key == 'browser':
            require(case['rawHostOutputMatched'] and case['buildExit'] == case['runExit'] == 0,
                    'REPLAY_BROWSER_OUTPUT')
        arguments = stderr_arguments(case, args[3:], side) if key == 'stderr' else args[3:]
        result.append((arguments, call['stdoutSha256'], call['stderrSha256']))
    return result


def check_linux(key, cases, processes):
    require(len(processes) % len(cases) == 0, 'REPLAY_LINUX_PROCESS_COUNT')
    stride = len(processes) // len(cases)
    require(stride in ((4, 5) if key == 'posix' else (3,)), 'REPLAY_LINUX_STEPS')
    for i, (case, expected) in enumerate(zip(cases, LINUX[key], strict=True)):
        build, assemble, *rest = processes[i * stride:(i + 1) * stride]
        run = rest[-1]
        require(case['buildExit'] == case['llvmAsExit'] == 0
                and ('linux-x64' in build['command'] or (key == 'posix' and build['command'][1] == 'linux-stdlib'))
                and Path(assemble['command'][0]).name == 'llvm-as.exe'
                and Path(run['stdoutPath']).read_bytes() == expected.encode()
                and not Path(run['stderrPath']).read_bytes(), 'REPLAY_LINUX_OUTPUT')
        if key == 'posix':
            require(case['runExit'] == 0 and case['exactOriginalOutput'] is True
                    and case['declarations'] == dict(close=1, poll=1, read=1, write=1, eventfd=int(i == 0)),
                    'REPLAY_LINUX_DECLARATIONS')
        else:
            require(case['runtimeExit'] == 0 and case['stdoutExact'] is True, 'REPLAY_LINUX_ENVIRONMENT')


def file_rejection(reader, unit, compilers, descriptor):
    pair = unit['observed']
    source = reader.linked(unit['sourceReview'])
    require(unit['role'] == descriptor['ids'][0] and source['managedFirst'] == pair['m']
            and source['original'] == unit['original'] == descriptor['wasmUnsupportedFile']
            and source['status'] == 'compared-before-slg-edit', 'REPLAY_FILE_COMPARISON')
    for side, key in [('managed', 'm'), ('selfhost', 'n')]:
        inputs = [] if key == 'm' else [pair['m'], unit['sourceReview']]
        current = execution(reader, pair[key], compilers[side], 1, exit_code=1, inputs=inputs)
        process, = current['processes']
        case, = current['cases']
        require(case['id'] == 'async-file-browser-unavailable' and case['rejectedBeforeLlvm'] is True
                and not current['generatedOutputHashes'] and not Path(process['stdoutPath']).read_bytes()
                and process['stderrSha256'] == unit['stderrSha256'] and 'wasm32-browser' in process['command']
                and Path(process['stderrPath']).read_bytes() == (source['diagnostics'] + '\r\n').encode(),
                'REPLAY_FILE_NEGATIVE')


def platform_behavior(reader, unit, compilers, roles, review):
    observations = unit['observations']
    require(observations.keys() == BROWSER.keys() | LINUX.keys(), 'REPLAY_PLATFORM_GROUPS')
    for name, group in observations.items():
        cmp = reader.linked(group['comparison'])
        require(cmp['managedFirst'] == observations['browser' if name == 'stderr' else name]['managed']
                and cmp['nativeBuild'] == unit['build'] and cmp['review'] == review
                and all(reader.reference(t['path']) == t for t in cmp['sources']), 'REPLAY_PLATFORM_REVIEW')
        seen = []
        for side, role in [('managed', 'managed'), ('selfhost', 'native')]:
            receipts = group[role] if name == 'stderr' and side == 'managed' else [group[role]]
            sizes = (7, 4) if name == 'stderr' and side == 'managed' else (len((BROWSER | LINUX)[name]),)
            cases, processes = [], []
            for ref, count in zip(receipts, sizes, strict=True):
                required = []
                if side == 'selfhost':
                    required = [group['comparison']]
                    if name == 'stderr':
                        required += [group['plan'], *group['managed']]
                    else:
                        required += [group['managed'], unit['build']]
                proof = execution(reader, ref, compilers[side], count, inputs=required)
                cases.extend(proof['cases'])
                processes.extend(proof['processes'])
            ids = [t['id'] for t in cases]
            require(len(set(ids)) == len(ids), 'REPLAY_PLATFORM_DUPLICATE')
            if name in BROWSER:
                seen.append((ids, check_browser(name, cases, processes, side)))
            else:
                check_linux(name, cases, processes)
                seen.append(ids)
        require(seen[0] == seen[1], 'REPLAY_PLATFORM_PAIR')
        if name == 'stderr':
            plan = reader.linked(group['plan'])
            prior = reader.linked(unit['stderrDecision'])
            require(cases == [c for t in prior['observations'] if t['side'] == 'n'
                              for k in ('observations', 'mixed') for c in reader.linked(t[k])['cases']]
                    and [s['cmd'] for s in plan['steps']] == [p['command'] for p in processes]
                    and plan['compiled'] == observations['browser']['native'], 'REPLAY_STDERR_SEQUENCE')
        else:
            origin = (roles['linux']['deduplicatedLinuxRuntimePrograms'] if name == 'posix'
                      else roles[name]['native'])
            expected = [c['id'] for c in reader.linked(origin)['cases']]
            require(ids == expected + (['standard-error'] if name == 'browser' else []), 'REPLAY_PLATFORM_CASES')


def check_cache(cases):
    require(len(cases) == 7 and [r['id'] for r in cases] ==
            ['cold', 'exact', 'body-change', 'type-change', 'corrupt', 'fresh', 'kept']
            and [r['reused'] for r in cases] == [0, 4, 1, 0, 0, 0, 0]
            and all(r['units'] == 4 for r in cases), 'REPLAY_CACHE_COUNTS')
    require(cases[0]['beta'] == cases[1]['beta'] == cases[2]['beta']
            and cases[2]['beta']['implementation'] != cases[3]['beta']['implementation']
            and cases[3]['beta'] == cases[4]['beta'] == cases[5]['beta'] == cases[6]['beta']
            and isinstance(cases[4]['rejectedCacheSha256'], str)
            and re.fullmatch('[A-F0-9]{64}', cases[4]['rejectedCacheSha256'])
            and not any(t['rejectedCacheSha256'] for i, t in enumerate(cases) if i != 4),
            'REPLAY_CACHE_INVALIDATION')


def original_windows_run(reader, ref, kind, side):
    # The same four historical runs as LlvmCoverage.delta_executions, narrowed
    # to the named result. No current execution can use this location.
    require(kind in ('cache', 'library') and side in ('managed', 'native'), 'REPLAY_WINDOWS_ORIGIN')
    path = ROOT / RETAINED_OUTPUT / f'v05-resume-llvm-{kind}-{side}' / 'result.json'
    require(Path(ref['path']) == path and reader.hashes.hash(path) == ref['sha256'], 'REPLAY_WINDOWS_ORIGIN')
    return read(path)


def project_cache(reader, unit, compilers, role):
    comparison = reader.linked(unit['sourceReview'])
    require(comparison['managedFirst'] == unit['managedFirst'] and comparison['role'] == role['ids'][0]
            and comparison['build'] == unit['build'] and comparison['status'] == 'compared-before-slg-edit',
            'REPLAY_CACHE_REVIEW')
    for side, key, historical in [('managed', 'managedFirst', 'managedFirst'), ('selfhost', 'paired', 'native')]:
        record = execution(reader, unit[key], compilers[side], 7, inputs=[comparison['verifier']])
        compiler = reader.local(compilers[side]['path']).with_suffix('.exe')
        old = original_windows_run(reader, role[historical], 'cache', 'managed' if side == 'managed' else 'native')
        folder = reader.local(unit[key]['path']).parent
        data = record['cases']
        check_cache(data)
        commands = record['processes']
        require(len(commands) == 14 and any(p.endswith('kept.exe.ll') for p in record['generatedOutputHashes']),
                'REPLAY_CACHE_STEPS')
        for i, (r, prior) in enumerate(zip(data, old['cases'], strict=True)):
            build, run = commands[i * 2:i * 2 + 2]
            args = build['command']
            files = {Path(k).name: h for k, h in r['sourceHashes'].items()}
            require(files == {Path(k).name: h for k, h in prior['sourceHashes'].items()}
                    and len(files) == len(r['sourceHashes']) == 4 and r['id'] == prior['id']
                    and args[:4] == [str(compiler), 'build', '--project', str(folder / 'project')]
                    and run['command'] == [args[args.index('-o') + 1]]
                    and not Path(build['stderrPath']).read_bytes() and not Path(run['stderrPath']).read_bytes()
                    and Path(run['stdoutPath']).read_text(encoding='utf-8-sig') == r['stdout'] == prior['stdout'],
                    'REPLAY_CACHE_COMMAND')
            counts = re.findall(r'\[codegen-cache\].*?reused (\d+)/(\d+) units;',
                                Path(build['stdoutPath']).read_text(encoding='utf-8-sig'))
            require(counts == [(str(r['reused']), str(r['units']))], 'REPLAY_CACHE_LOG')


def library(reader, unit, compilers, role):
    item, = [g for g in unit['groups'] if g['group'] == 'library']
    report = reader.linked(item['proof'])
    qualification = reader.linked(item['qualification'])
    inputs = qualification['receiptEvidence']
    managed = reader.reference(reader.local(compilers['managed']['path']).with_suffix('.exe'))
    require(item['qualification'] == report['qualification'] and inputs['sourceComparison'] == item['comparison']
            and inputs['nativeCompiler'] == compilers['selfhost'] and inputs['managedCompiler'] == managed,
            'REPLAY_ABI_PRODUCT')
    resolver = None
    if 'compilerPreflight' in reader.contract:
        resolver = reader.hashes.verified.resolve
    observed = library_observations(reader.local(item['qualification']['path']), root=reader.root,
                                    input_resolver=resolver)
    require(all(observed[k] == report[k] for k in ('originalDllCalls', 'reusedRejections', 'completed', 'total'))
            and observed['completed'] == 32, 'REPLAY_ABI_OBSERVATIONS')
    expected = [s['id'] for s in original_windows_run(reader, role['native'], 'library', 'native')['cases']]
    for group in qualification['groups']:
        result = reader.linked(group['result'])
        require([c['id'] for c in result['cases']] == expected, 'REPLAY_ABI_CASES')


def verify_targets(reader, refs, history, compilers, generic):
    inputs = reader.linked(history['phases']['llvm-generation']['originalContract'])
    original = reader.linked(inputs['qualification'])
    suite = evidence(reader, refs['platforms'], compilers, 21)
    require(suite['roles'] == original['changedRolesQualification'], 'REPLAY_ROLE_ORIGIN')
    baseline = reader.linked(suite['roles'])
    roles = baseline['evidence']
    require(roles.keys() == GENERIC.keys() | {'browser', 'linux', 'descriptor', 'library', 'cache'}
            and {i for role in roles.values() for i in role['ids']} == set(baseline['verifiedChangedRoleIds'])
            and len(set(baseline['verifiedChangedRoleIds'])) == 23, 'REPLAY_ROLE_COVERAGE')
    for label, key in GENERIC.items():
        prior = reader.linked(roles[label]['native'])
        require(generic[key] == [c['id'] for c in prior['cases']], 'REPLAY_ROLE_CASES')
    platform_behavior(reader, suite, compilers, roles, history['phases']['llvm-generation']['comparison'])
    file_rejection(reader, evidence(reader, refs['file'], compilers, 1), compilers, roles['descriptor'])
    project_cache(reader, evidence(reader, refs['project'], compilers, 7), compilers, roles['cache'])
    library(reader, evidence(reader, refs['abi'], compilers, 67), compilers, roles['library'])
    return {label: value['ids'] for label, value in roles.items()}
