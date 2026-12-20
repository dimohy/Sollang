"""Read a sealed exhaustive comparison and bind its actual processes to the two products."""
from collections import Counter
from pathlib import Path

from verification_compiler_closure import verify_frozen_inputs
from verification_observations import read, require


PROCESS_FIELDS = ('index', 'pid', 'case', 'role', 'exit', 'actualExit', 'shutdownConfirmed',
                  'stdoutPath', 'stderrPath', 'stdoutSha256', 'stderrSha256', 'command', 'commandInputHashes')


def case_targets(case, processes, compiler, driver, generated=None):
    builds = []
    outputs = set()
    shared = []
    for process in processes:
        role, cmd = process['role'], process['command']
        require(process['case'] == case['id'], 'SWEEP_WRONG_CASE')
        if role == 'compile':
            actual = cmd[1] if Path(cmd[0]).stem.lower() == 'dotnet' else cmd[0]
            require(Path(actual) == compiler and cmd.count('--target') == 1, 'SWEEP_WRONG_COMPILER')
            builds.append(cmd[cmd.index('--target') + 1])
            if cmd.count('-o') == 1 and process.get('exit') == 0:
                outputs.add(cmd[cmd.index('-o') + 1])
        elif role == 'emit' and not case['requiresSelfHostCompiler']:
            # Some fixtures build their own emitter. It must be the output of this
            # case's earlier compile and match the binary hashed before retirement.
            require(cmd[0] in outputs and generated and cmd[0] in generated
                    and process['commandInputHashes'].get(cmd[0]) == generated[cmd[0]],
                    'SWEEP_WRONG_LOCAL_EMITTER')
        elif role == 'emit' or (role == 'run' and Path(cmd[0]) == driver):
            require(Path(cmd[0]) == driver, 'SWEEP_WRONG_DRIVER')
            shared.append(role)
    if case['requiresSelfHostCompiler']:
        require(shared in (['emit'], ['run']) and not builds, 'SWEEP_SHARED_PROGRAM')
        return 'shared', shared
    require(not shared and builds and len(builds) == len(set(builds)), 'SWEEP_DIRECT_PROGRAM')
    return 'direct', sorted(builds)


def side_results(reader, folder, digest, reference, driver, names, frozen):
    path = folder / 'result.json'
    require(reader.hashes.hash(path) == digest, 'SWEEP_CHANGED_RESULT')
    record = read(path)
    compiler = reader.local(reference['path'])
    require(record['inputsStable'] is True and record['processesStopped'] is True
            and record['status'] == 'passed' and record['completed'] == record['total'] == len(names)
            and record['compilerSha256'] == reference['sha256'] and Path(record['compiler']) == compiler
            and sorted(record['selectedCatalog']) == sorted(names)
            and sorted(t['id'] for t in record['cases']) == sorted(names), 'SWEEP_SIDE_SCOPE')
    require(all(frozen[name] == digest for name, digest in record['fixtureInputHashes'].items())
            and all(reader.hashes.hash(name) == expected for name, expected in record['inputHashes'].items()),
            'SWEEP_CHANGED_INPUT')
    all_processes = record['processes']
    for i, proc in enumerate(all_processes):
        require(proc['index'] == i and proc['shutdownConfirmed'] is True and not proc.get('orphanProcessIds')
                and proc['actualExit'] == proc['exit'] and not proc['error'], 'SWEEP_PROCESS_STATUS')
        for key in ('stdout', 'stderr'):
            stream = Path(proc[key + 'Path'])
            require(stream.is_relative_to(folder) and reader.hashes.hash(stream) == proc[key + 'Sha256'],
                    'SWEEP_CHANGED_STREAM')
    consumed, targets = set(), {}
    generated = {}
    if any(p['role'] == 'emit' and Path(p['command'][0]) != driver for p in all_processes):
        plan = reader.linked(reader.reference(folder / 'artifact-cleanup-plan.json'))
        completion, = plan['completionRecords']
        require(Path(completion['path']) == path and completion['sha256'].upper() == digest
                and completion['disposition'] == 'verified-complete', 'SWEEP_EMITTER_LIFECYCLE')
        generated = {item['path']: item['sha256'].upper() for item in plan['targets']
                     if Path(item['output']) == folder and Path(item['path']).parent == folder / 'compiler-artifacts'}
    for case in record['cases']:
        detail = Path(case['resultPath'])
        require(detail.is_relative_to(folder) and reader.hashes.hash(detail) == case['resultSha256'],
                'SWEEP_CASE_CHANGED')
        local = read(detail)
        require(case['status'] == 'passed' and all(local[k] == case[k] for k in
                ('id', 'status', 'oracle', 'requiresSelfHostCompiler')), 'SWEEP_CASE_BINDING')
        for i, proc in zip(case['processes'], local['processes'], strict=True):
            require(i not in consumed and 0 <= i < len(all_processes) and
                    all(proc[k] == all_processes[i][k] for k in PROCESS_FIELDS), 'SWEEP_PROCESS_BINDING')
            consumed.add(i)
        targets[case['id']] = case_targets(case, local['processes'], compiler, driver, generated)
    require(consumed == {p['index'] for p in all_processes if p['case'] is not None},
            'SWEEP_UNUSED_PROCESS')
    return targets, len(all_processes)


def batch(reader, plan, ref, folder, compilers, driver, frozen):
    comparison = reader.linked(ref)
    names = plan['selectedCatalog']
    require(reader.local(ref['path']) == folder / 'comparison.json'
            and not comparison['failed'] and not comparison['unverified']
            and sorted(comparison['accepted']) == sorted(names) and len(names) == len(set(names)),
            'SWEEP_BATCH_SCOPE')
    actual = comparison['results']
    require(set(actual) == {str(folder / s / 'result.json') for s in ('m', 'n')}, 'SWEEP_SIDES')
    pair, counts = [], {}
    for side, suffix in [('managed', 'm'), ('selfhost', 'n')]:
        digest = actual[str(folder / suffix / 'result.json')]
        targets, count = side_results(reader, folder / suffix, digest, compilers[side], driver, names, frozen)
        pair.append(targets)
        counts[side] = count
    require(pair[0] == pair[1], 'SWEEP_TARGET_MISMATCH')
    return pair[0], counts


def verify_plan_inputs(reader, unit, plan, config):
    """Bind the frozen input set to the signed-off configuration and actual producers."""
    fixed = {str(reader.local(unit[key]['path'])): unit[key]['sha256']
             for key in ('configuration', 'runner', 'managed', 'native')}
    protected = config['protected']
    require(len(fixed) == 4 and not fixed.keys() & protected.keys()
            and plan['inputHashes'] == protected | fixed, 'SWEEP_PLAN_SCOPE')
    for key in ('managed', 'native', 'review'):
        require(config[key] == str(reader.local(unit[key]['path']))
                and plan['inputHashes'].get(config[key]) == unit[key]['sha256'],
                'SWEEP_PLAN_PRODUCT')
    required = {config[k] for k in ('host', 'runner', 'managedInput', 'nativeInput', 'nativeBuild',
                                    'managedBuild', 'history', 'catalog', 'support', 'format', 'oracleAdjustments')}
    directory = Path(config['nativeProof'])
    require(plan['fixtureAdmission'] == config['nativeInput']
            and Path(plan['driverQualification']) == directory / 'result.json'
            and required | {plan['driverQualification'], str(directory / 'compiler.exe')} <= protected.keys(),
            'SWEEP_REQUIRED_INPUTS')
    verify_frozen_inputs(reader, unit, plan['inputHashes'])


def check_relocated_manifest(before, after, previous_root, root, *, removed=None):
    """A new snapshot relocates local inputs. External tools keep their exact paths."""
    expected = {}
    for name, digest in before.items():
        path = Path(name)
        if path == removed:
            continue
        if path.is_relative_to(previous_root):
            require('..' not in path.parts, 'SWEEP_FIXTURE_PATH')
            path = root / path.relative_to(previous_root)
        expected[str(path)] = digest
    require(len(expected) == len(before) - int(removed is not None) and expected == after,
            'SWEEP_FIXTURE_TRANSITION')


def _support_for_pair(reader, plan, config, review, prior, before, support):
    """Rebind only the two compiler copies consumed by the frozen example runner."""
    old, new = prior['compilerPair']['managed'], plan['compilerPair']['managed']
    if old == new:
        return support
    product, receipt = review['managed'], review['managedBuild']
    pins = plan['inputHashes']
    require(config['managed'] == str(reader.local(product['path']))
            and config['managedBuild'] == str(reader.local(receipt['path']))
            and pins.get(config['managed']) == product['sha256'] == new
            and pins.get(config['managedBuild']) == receipt['sha256'], 'SWEEP_MANAGED_BUILD')
    build = reader.linked(receipt)
    require(build['status'] == 'passed' and build['inputsStable'] is True and build['processesStopped'] is True
            and build['compilerSha256'] == build['generatedOutputHashes'].get(config['managed']) == new,
            'SWEEP_MANAGED_BUILD')
    expected = support.copy()
    for name in ('src/Sollang.Compiler/bin/Release/net11.0/Sollang.Compiler.dll',
                 'artifacts/runner-host-qualified/Sollang.Compiler.dll'):
        path = str(before / name)
        require(expected.get(path) == old, 'SWEEP_MANAGED_SUPPORT')
        expected[path] = new
    return expected


def _verify_recheck(reader, plan, review, paired):
    """A later compiler pair must reproduce the original controls on both sources."""
    ref = review.get('diagnosticRecheck')
    require(ref and plan['inputHashes'].get(str(reader.local(ref['path']))) == ref['sha256'],
            'SWEEP_UNPINNED_RECHECK')
    current = reader.linked(ref)
    require(current['compilerPair'] == plan['compilerPair']
            and current['correction'] == review['diagnosticCorrection']
            and all(current[key] == paired[key] for key in (
                'status', 'completed', 'total', 'sources', 'results', 'previousFailedReview'))
            and set(current['sources']) == set(current['results']['managed']),
            'SWEEP_RECHECK_SCOPE')
    for side in ('managed', 'native'):
        digest = plan['compilerPair'][side]
        for version in ('original', 'current'):
            run = reader.linked(current['receipts'][side][version]['execution'])
            inputs = {key: source for key, source in current['sources'].items()
                      if (key == 'growable') == (version == 'original')}
            probes = {Path(source['path']).stem: key for key, source in inputs.items()}
            require(len(probes) == len(inputs) > 0
                    and run['status'] == 'passed' and run['compilerSha256'] == digest
                    and run['inputsStable'] is True and run['processesStopped'] is True
                    and run['completed'] == run['total'] == len(probes)
                    and sorted(row['id'] for row in run['cases']) == sorted(probes),
                    'SWEEP_RECHECK_EXECUTION')
            for row in run['cases']:
                key = probes[row['id']]
                source = current['sources'][key]
                processes = [run['processes'][i] for i in row['processes']]
                require(row['status'] == 'passed' and [p['role'] for p in processes] == ['compile', 'run']
                        and all(p['shutdownConfirmed'] and p['exit'] == p['actualExit'] == 0
                                and not p.get('error') for p in processes)
                        and case_targets(row, processes, Path(run['compiler']), None) == ('direct', ['windows-x64']),
                        'SWEEP_RECHECK_PROCESSES')
                build, execute = processes
                observed = build['commandInputHashes']
                cmd = build['command']
                path = reader.local(source['path'])
                require(observed.get(run['compiler']) == digest
                        and observed.get(str(path)) == reader.reference(path)['sha256'] == source['sha256']
                        and cmd.count('build') == 1 and cmd[cmd.index('build') + 1] == str(path)
                        and cmd.count('-o') == 1 and cmd[cmd.index('-o') + 1] == execute['command'][0],
                        'SWEEP_RECHECK_PRODUCER')
                result = current['results'][side][key]
                for proc, stream, expected in ((build, 'stderr', result['diagnostics']),
                                               (execute, 'stdout', result['stdout']), (execute, 'stderr', '')):
                    path = reader.local(proc[stream + 'Path'])
                    require(reader.reference(path)['sha256'] == proc[stream + 'Sha256']
                            and path.read_text('utf-8-sig') == expected, 'SWEEP_RECHECK_OUTPUT')


def verify_fixture_scope(reader, plan, config, review, frozen, support):
    """Bind a diagnostic correction to the failed sweep and its paired regression."""
    require(len(support) == 80, 'SWEEP_PLAN_INPUTS')
    if 'diagnosticCorrection' not in review:
        require('diagnosticRecheck' not in review and len(frozen) == 8672, 'SWEEP_PLAN_INPUTS')
        return

    ref = review['diagnosticCorrection']
    require(plan['inputHashes'].get(str(reader.local(ref['path']))) == ref['sha256'],
            'SWEEP_UNPINNED_CORRECTION')
    fix = reader.linked(ref)
    failed = reader.linked(fix['failedReview'])
    prior = reader.linked(failed['plan'])
    progress = reader.linked(failed['result'])
    old_config = reader.linked(failed['configuration'])
    observed = reader.linked(failed['observations'])
    case = fix['case']
    require(fix['status'] == failed['status'] == 'passed' and progress['status'] == 'failed'
            and progress['failed'] == [case] and progress['unverified'] == []
            and progress['checked'] == progress['total'] == 2708 and progress['passed'] == 2707
            and progress['inputsStable'] is True and progress['processesStopped'] is True
            and prior['compilerPair'] == progress['compilerPair']
            and prior['batches'] == plan['batches'] and prior['environment'] == plan['environment']
            and observed['result'] == failed['result'] and observed['plan'] == failed['plan']
            and observed['configuration'] == failed['configuration'], 'SWEEP_CORRECTION_BASE')

    old = reader.linked(observed['frozenAdmission'])['fixtureInputHashes']
    prior_support = reader.linked(observed['support'])
    before, root = Path(old_config['root']), Path(config['root'])
    source = Path('examples/regression') / (case + '.slg')
    diagnostic = source.parent / 'expected' / (case + '.compiler.stderr.exact.txt')
    removed = before / diagnostic
    # The correction and its controls belong to the first corrected snapshot.
    # Subsequent snapshots must still contain exactly the same source bytes.
    corrected = reader.local(fix['currentSource']['path'])
    require(Path(case).name == case and before != root and len(old) == 8672
            and str(reader.local(observed['frozenAdmission']['path'])) == prior['fixtureAdmission']
            == old_config['nativeInput'] and str(reader.local(observed['support']['path'])) == old_config['support']
            and fix['removed'] == diagnostic.as_posix()
            and observed['failedExpectation'] == fix['priorDiagnostic'] == reader.reference(removed)
            and old.get(str(removed)) == fix['priorDiagnostic']['sha256']
            and not (root / diagnostic).exists()
            and observed['failedSource'] == reader.reference(before / source)
            and corrected.parts[-len(source.parts):] == source.parts
            and fix['currentSource'] == reader.reference(corrected)
            and old.get(str(before / source)) == observed['failedSource']['sha256']
            == fix['currentSource']['sha256'] == reader.reference(root / source)['sha256'],
            'SWEEP_CORRECTION_INPUT')
    check_relocated_manifest(old, frozen, before, root, removed=removed)
    expected = _support_for_pair(reader, plan, config, review, prior, before, prior_support)
    check_relocated_manifest(expected, support, before, root)

    paired = reader.linked(fix['paired'])
    results = paired['results']
    previous, current = results['managed']['growable'], results['managed']['fixed']
    require(paired['status'] == 'passed' and paired['compilerPair'] == prior['compilerPair']
            and paired['previousFailedReview'] == fix['failedReview']
            and paired['sources']['fixed'] == fix['currentSource']
            and paired['completed'] == paired['total'] == 2 * len(results['managed'])
            and results['managed'] == results['native']
            and previous['diagnostics'] == previous['expectedDiagnostics'] == removed.read_text('utf-8-sig')
            and previous['diagnostics'].startswith('warning S003 ')
            and current['diagnostics'] == current['expectedDiagnostics'] == ''
            and previous['stdout'] == previous['expectedOutput'] == current['stdout']
            == current['expectedOutput'], 'SWEEP_CORRECTION_CONTROL')
    if plan['compilerPair'] != prior['compilerPair'] or 'diagnosticRecheck' in review:
        _verify_recheck(reader, plan, review, paired)


def verify_sweep(reader, ref, compilers):
    unit = reader.linked(ref)
    progress = reader.linked(unit['result'])
    plan = reader.linked(unit['plan'])
    observation = reader.linked(unit['observations'])
    pins = {'managed': compilers['managed']['sha256'], 'native': compilers['selfhost']['sha256']}
    require(unit['status'] == progress['status'] == observation['status'] == 'passed'
            and compilers == {'managed': unit['managed'], 'selfhost': unit['native']}
            and observation['plan'] == unit['plan'] and observation['progress'] == unit['result']
            and progress['compilerPair'] == plan['compilerPair'] == pins
            and not progress['failed'] and not progress['unverified'] and progress['inputsStable'] is True
            and progress['processesStopped'] is True and len(progress['batches']) == len(plan['batches']) == 216
            and progress['checked'] == progress['passed'] == progress['total'] == plan['total'] == 2708,
            'SWEEP_TERMINAL_STATUS')
    inputs = reader.linked(unit['configuration'])
    verify_plan_inputs(reader, unit, plan, inputs)
    root = reader.local(unit['result']['path']).parent
    admission = reader.local(plan['fixtureAdmission'])
    driver_receipt = reader.local(plan['driverQualification'])
    driver = driver_receipt.with_name('compiler.exe')
    origin, = [s for s in unit['steps'] if s['id'] == 'compare-actual-producers']
    require(reader.hashes.hash(driver) == read(driver_receipt)['compilerSha256'] == pins['native']
            and reader.reference(driver_receipt) == origin['driver']
            and origin['linked'] == observation['references']
            and all(str(p) in plan['inputHashes'] for p in (driver_receipt, admission, reader.local(inputs['support']))),
            'SWEEP_DRIVER_IDENTITY')
    frozen = read(admission)['fixtureInputHashes']
    support = read(reader.local(inputs['support']))
    review = reader.linked(unit['review'])
    verify_fixture_scope(reader, plan, inputs, review, frozen, support)
    for files in (frozen, support):
        require(all(reader.hashes.hash(k) == v for k, v in files.items()), 'SWEEP_PLAN_INPUTS')
    targets, totals = {}, Counter()
    for group, stamp in zip(plan['batches'], progress['batches'], strict=True):
        found, counts = batch(reader, group, stamp, root / group['name'], compilers, driver, frozen)
        require(not targets.keys() & found.keys(), 'SWEEP_DUPLICATE_PROGRAM')
        targets.update(found)
        totals.update(counts)
    shared = {name for name, (kind, _) in targets.items() if kind == 'shared'}
    independent = reader.linked(observation['references'])
    source = reader.linked(independent['reference'])
    verified = {r['id'] for r in independent['details'] if r['status'] == 'passed'}
    require(independent['reference'] == review['linkedManagedReferences'] and source['managed'] == unit['managed']
            and verified == {r['id'] for r in source['actual']} and len(source['actual']) == 185
            and shared - verified == set(source['emissionOnlyOrDriver'])
            and len(targets) == 2708 and len(shared) == 250 and verified <= shared
            and independent['status'] == 'passed' and independent['plan'] == unit['plan']
            and independent['managed'] == unit['managed'] and independent['native'] == unit['native']
            and len(verified) == len(independent['details']) == independent['total'] == independent['completed'] == 185
            and totals['managed'] == unit['summary']['confirmedProcesses']['managed']
            and totals['selfhost'] == unit['summary']['confirmedProcesses']['native'], 'SWEEP_ORIGIN_COUNTS')
    return {'checked': len(targets), 'shared': len(shared), 'independentShared': len(verified),
            'childProcesses': sum(totals.values())}
