"""Verify the five later interpolation expression forms and their field metadata."""
import argparse
from pathlib import Path

from phase_compiler_preflight import CompilerPreflight
from phase_replay_coverage import ReplayCoverage, wsl_path
from verification_focused_proof import closed_processes
from verification_observations import read, require
from verification_source_proof import current_build_inputs
from verification_sweep_observations import batch


ROOT = Path(__file__).resolve().parent.parent
REGISTRY = 'scripts/contracts/structural-parity-detail.json'
SWEEP = {
    '2042-interpolated-contextual-struct-dictionary-key': [12, 13],
    '2046-interpolated-contextual-struct-dictionary-key-value': [12, 13],
    '2100-struct-literal-field-interpolation': [13, 14],
    '2107-struct-literal-text-field-interpolation': [13, 14],
    '2112-interpolation-imported-struct-literal-field': [13, 14],
    'diagnostic/2068-interpolated-generic-option-none': [15],
    'diagnostic/2070-interpolated-generic-option-missing': [15],
    'diagnostic/2072-interpolated-generic-option-local-type': [15],
    'diagnostic/2121-interpolation-spaced-generic-enum-variant': [15],
}
PROBES = {
    'scope': ('2853-source-parity-interpolation-control-scope', [17], 'value=2\n'),
    'enum-read': ('c385-enum-interpolation-ownership-anonymous-readonly', [15, 16], 'length=1\n'),
    'enum-move': ('c385-enum-interpolation-ownership-anonymous-move', [15, 16], ''),
    'dynamic': ('c385-direct-readonly-array-literal-in-interpolation', [16], 'value=7\n'),
    'fixed-slice': ('c385-slice-array-literal-fixed', [16], 'value=7\n'),
    'dynamic-slice': ('c385-slice-array-literal-dynamic', [16], 'value=7\n'),
}
MOVE_ERROR = ("sollang: semantic error at 5:5: [module '<main>'] owned container parameter calls "
              "must be direct calls or direct value-flow from a named owner\n")


def checked_fixture(reader, inputs, oracle, name):
    """The frozen examples use LF. No other edits are permitted."""
    stem = name.split('/')[-1]
    folder = oracle.parent.parent
    paths = [oracle, (oracle.parent if name.startswith('diagnostic/') else folder) / (stem + '.slg')]
    manifest = folder / 'expected' / (stem + '.sources.txt')
    if str(manifest) in inputs:
        paths.append(manifest)
        paths.extend(folder.parents[1] / p for p in manifest.read_text('utf-8-sig').splitlines() if p)
    for path in paths:
        original = reader.local(Path('examples/regression') / path.relative_to(folder))
        reader.hashes.hash(original)
        require(inputs.get(str(path)) == reader.hashes.hash(path)
                and path.read_bytes().replace(b'\r\n', b'\n') == original.read_bytes().replace(b'\r\n', b'\n'),
                'KINDS_SOURCE_DRIFT')


def sweep_reader(reader, sweep):
    """Use an archived compiler check only when the LLVM phase declared that revision."""
    view = reader.linked(reader.contract['buildViews']['selfhost'])
    product = sweep['native']
    require(view['actualBuildRecord'] == sweep['build']
            and view['binary'] == product == reader.reference(product['path']), 'KINDS_BUILD')
    if 'compilerPreflight' in reader.contract:
        require(reader.contract.get('preflightReader') == reader.reference('scripts/phase_compiler_preflight.py'),
                'KINDS_PREFLIGHT_READER')
        guard = CompilerPreflight(reader, reader.contract['compilerPreflight'], sweep['build'], product)
        return guard.sweep_reader(reader)

    require('preflightReader' not in reader.contract, 'KINDS_PREFLIGHT_MISSING')
    build = reader.linked(sweep['build'])
    current_build_inputs(reader.root, build)
    require(build['processesStopped'] is True and type(build['exit']) is int and build['exit'] == 0
            and build['completed'] == build['total'] == 1
            and build['compilerSha256'] == product['sha256']
            == build['generatedOutputHashes'].get(str(reader.local(product['path'])))
            and build['inputHashes'] == build['inputHashesStart']
            and all(reader.hashes.hash(path) == digest for path, digest in build['inputHashes'].items()),
            'KINDS_CURRENT_BUILD')
    return reader


def check_sweep(reader, unit):
    """Consume the original batches with the same snapshot and compiler identities as the LLVM phase."""
    sweep = reader.linked(reader.contract['windows'])
    products = {'managed': unit['managed'], 'selfhost': unit['native']}
    require(unit['whole'] == reader.contract['windows'] and sweep['managed'] == products['managed']
            and sweep['native'] == products['selfhost'], 'KINDS_PRODUCTS')
    observer = sweep_reader(reader, sweep)
    progress, plan = (reader.linked(sweep[key]) for key in ('result', 'plan'))
    require(progress['status'] == 'passed' and not progress['failed'] and not progress['unverified']
            and progress['passed'] == progress['checked'] == progress['total'] == plan['total'] == 2708
            and progress['inputsStable'] and progress['processesStopped'], 'KINDS_SWEEP')
    base = reader.local(sweep['result']['path']).parent
    driver = reader.local(plan['driverQualification']).with_name('compiler.exe')
    frozen = read(reader.local(plan['fixtureAdmission']))['fixtureInputHashes']
    found = set()
    for group, ref in zip(plan['batches'], progress['batches'], strict=True):
        selected = set(group['selectedCatalog']) & SWEEP.keys()
        if not selected:
            continue
        folder = base / group['name']
        targets, _ = batch(observer, group, ref, folder, products, driver, frozen)
        require(not found.intersection(selected), 'KINDS_REPEATED_FIXTURE')
        for name in selected:
            require(targets[name] == ('direct', ['windows-x64']), 'KINDS_DIRECT')
            seen = []
            for side in ('m', 'n'):
                record = read(folder / side / 'result.json')
                row, = (case for case in record['cases'] if case['id'] == name)
                last = record['processes'][row['processes'][-1]]
                negative = name.startswith('diagnostic/')
                oracle = Path(row['oracle']['expectedPath'])
                checked_fixture(reader, record['inputHashes'], oracle, name)
                text = oracle.read_text('utf-8-sig').strip()
                stream = Path(last['stderrPath' if negative else 'stdoutPath']).read_text('utf-8-sig')
                require(last['exit'] == int(negative) and last['role'] == ('compile' if negative else 'run')
                        and not Path(last['stdoutPath' if negative else 'stderrPath']).read_bytes()
                        and text and text == stream.strip(), 'KINDS_OUTPUT')
                seen.append(stream)
            require(seen[0] == seen[1], 'KINDS_OUTPUT_DIFFERENCE')
        found.update(selected)
    require(found == SWEEP.keys(), 'KINDS_MISSING_FIXTURE')


def check_run(reader, ref, side, target, unit, plan):
    path = reader.local(ref['path'])
    record = reader.linked(ref)
    inputs = record['inputHashes']
    product = unit[side]
    compiler = reader.local(product['path'])
    cli = compiler.with_suffix('.exe') if side == 'managed' else compiler
    required = [product, reader.reference(cli), unit['probePlan']]
    if side == 'native':
        required.append(unit['sourceReview'])
    require(record['status'] == 'passed' and record['completed'] == record['total'] == len(PROBES)
            and record['inputsStable'] is True and record['processesStopped'] is True
            and all(inputs.get(str(reader.local(p['path']))) == p['sha256'] for p in required)
            and all(reader.hashes.hash(name) == digest for name, digest in inputs.items()), 'KINDS_RUN')
    processes = closed_processes(record, path, reader.hashes)
    for row, step, key in zip(record['cases'], plan['steps'], PROBES, strict=True):
        stem, kinds, expected = PROBES[key]
        directory = 'examples/regression' if key == 'scope' else 'scripts/probes/interpolation'
        source = reader.local(f'{directory}/{stem}.slg')
        require(row['id'] == step['id'] == key and row['status'] == 'passed' and row['passed'] is True
                and step['kinds'] == kinds and row['source'] == step['source'] == reader.reference(source)
                and inputs.get(str(source)) == row['source']['sha256'], 'KINDS_CASE')
        dest = path.parent / key
        program = dest / ('test.exe' if target == 'windows' else 'test.elf')
        llvm = Path(str(program) + '.ll')
        error = MOVE_ERROR if key == 'enum-move' else ''

        def take(name, code=0, diagnostic=''):
            process = processes.pop(str(dest / (name + '.stdout')))
            require(process['exit'] == code and not process.get('orphanProcessIds')
                    and Path(process['stderrPath']).read_text('utf-8-sig') == diagnostic, 'KINDS_EXIT')
            return process['command'], Path(process['stdoutPath']).read_text('utf-8-sig')

        build, output = take('build', int(bool(error)), error)
        require(build[:7] == [str(cli), 'build', str(source), '-o', str(program), '--target', target + '-x64']
                and build.count('--target') == 1 and row['positive'] == step['positive'] == (not error)
                and row['buildExit'] == row['expectedBuildExit'] == step['exit'] == int(bool(error))
                and row['buildStderr'] == step['stderr'] == error
                and row['stdout'] == step['stdout'] == expected, 'KINDS_BUILD')
        generated = record['generatedOutputHashes']
        if error:
            require(not output and row['rejectedBeforeLlvm'] and row['unexpectedLlvmOutputs'] == []
                    and not any(Path(k).is_relative_to(dest) for k in generated), 'KINDS_REJECTION')
            continue
        assemble, _ = take('assemble')
        closure, log = take('closure')
        run, stdout = take('program')
        execute = [str(program)] if target == 'windows' else [
            *plan['wsl'], '-ArgumentString', '-d Ubuntu --exec ' + wsl_path(program), '-OutputDirectory', str(dest)]
        require(Path(assemble[0]).stem == 'llvm-as' and assemble[1:] == [str(llvm), '-o', str(dest / 'assembled.bc')]
                and closure[-3:] == [str(reader.local('scripts/verify-llvm-direct-call-closure.ps1')), '-LlvmPath', str(llvm)]
                and '[LLVM direct-call closure] PASS' in log and run == execute and stdout == expected
                and generated.get(str(llvm)) == row['llvm']['sha256']
                and generated.get(str(dest / 'assembled.bc')) == row['bitcode']['sha256']
                and str(program) in generated, 'KINDS_EXECUTION')
    require(not processes, 'KINDS_EXTRA_PROCESS')


def check_roles(contract, unit):
    catalog = contract['sourceKindCatalog']
    roles = {k: ('field-metadata' if k == 13 else 'expression') for k in range(12, 18)}
    require(contract['status'] == 'current-source-paired-verified'
            and contract['additionalSourceKindsQualification']['status'] == 'current-pair-verified'
            and contract['semanticOwnedKinds'] == list(range(12)) and len(catalog) == 18
            and contract['additionalSourceKindsQualification']['ids'] == list(roles)
            and unit['status'] == 'passed' and unit['completed'] == unit['passed'] == unit['total'] == 6,
            'KINDS_SCOPE')
    cases = {**SWEEP, **{name: record[1] for name, record in PROBES.items()}}
    for row, k in zip(unit['steps'], roles, strict=True):
        require(catalog[k]['id'] == k and catalog[k]['role'] == roles[k]
                and catalog[k]['qualification'] == 'current-pair-verified'
                and row == dict(id=f'kind-{k}', status='complete', kind=k, role=roles[k],
                                cases=[name for name in cases if k in cases[name]]), 'KINDS_ROLE')


def verify(contract_path):
    contract = read(contract_path)
    ref = contract['additionalSourceKindsQualification']['evidence']
    path = (ROOT / ref['path']).resolve()
    require(path.is_relative_to(ROOT / 'scripts/contracts/evidence'), 'KINDS_EVIDENCE_PATH')
    detail = read(ROOT / REGISTRY)
    llvm, = (r for r in detail['phaseProgress'] if r['phase'] == 'llvm-generation')
    paired = read(ROOT / llvm['decisionInventory']['pairedRecord'])
    binding = paired['executionInputs']['contract']
    reader = ReplayCoverage(ROOT, binding['path'])
    unit = reader.linked(ref)
    check_roles(contract, unit)
    release = reader.linked(unit['structural'])
    require(release['registry'] == reader.reference(REGISTRY) and reader.linked(release['registry']) == detail
            and release['status'] == 'passed' and release['completed'] == release['total'] == 326
            and release['whole'] == unit['whole'] and len(release['phases']) == 7
            and detail['phaseClosure'] == dict(status='complete', completed=7, total=7)
            and reader.phase == 'llvm-generation' and reader.reference(reader.path) == binding
            and reader.linked(llvm['currentPhaseQualification'])['records']['pairedRecord']
            == reader.reference(llvm['decisionInventory']['pairedRecord']), 'KINDS_PHASES')
    combined = reader.linked(release['combined'])
    require(combined['inputsStable'] and combined['exitCode'] == 0
            and release['registry'] in combined['files'] and reader.reference(combined['log']['path']) == combined['log']
            and '[structural parity detail] PASS phases 7/7' in reader.local(combined['log']['path']).read_text('utf-8-sig'),
            'KINDS_PHASE_REVIEW')
    plan = reader.linked(unit['probePlan'])
    review = reader.linked(unit['sourceReview'])
    proof = unit['probeRuns']
    require(review['status'] == 'compared' and review['plan'] == unit['probePlan']
            and review['managedFirst'] == [proof['managed'][t] for t in ('windows', 'linux')]
            and review['compiler'] == plan['managed'] == unit['managed'] == release['managed']
            and review['candidate'] == plan['native'] == unit['native'] == release['native']
            and [d['ids'] for d in review['decisions']] == [[12, 13, 14], [15, 16], [17]]
            and all(reader.reference(p['path']) == p for p in review['sources'])
            and proof.keys() == {'managed', 'native'}, 'KINDS_REVIEW')
    for side in proof:
        require(proof[side].keys() == {'windows', 'linux'}, 'KINDS_TARGETS')
        for target, run in proof[side].items():
            check_run(reader, run, side, target, unit, plan)
    check_sweep(reader, unit)
    reader.hashes.finish()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--contract', required=True, type=Path)
    verify(parser.parse_args().contract)
    print('[interpolation source kinds] PASS 5 expressions, 1 field metadata role, 9 sweep cases, 24 target cases')
