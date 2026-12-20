"""Re-evaluate current executions for the four phases with archived decision records."""
from importlib import import_module
import json
from pathlib import Path

from verification_focused_proof import closed_processes, generic_observations
from verification_observations import require


GROUPS = {
    'expression-lowering': {'expr-o1-jobs4': 5, 'expr-default': 7, 'expr-o0': 2, 'expr-o0-jobs1': 1},
    'ownership': {'indexed': 19, 'field': 3, 'positive': 10, 'direct': 20},
    'type-commit': {'consumed': 2},
    'llvm-generation': {'console': 2, 'windows': 7, 'storage': 6, 'parallel-frame': 5,
                        'runtime-context': 3, 'coroutine': 3, 'policy': 2},
}
DIRECT = 'scripts/contracts/direct-owned-field-binding.json'
STEPS = ('build', 'run', 'assemble', 'closure', 'audit-link', 'audit-run')
PARALLEL_SOURCE_SHA256 = 'D736C65564AC5650D0AC9FB0896C2B331E3C4C3F156D4A0FCBCEBDCF32F4474A'


def verify_pins(reader, record, required):
    pins = record['inputHashes']
    require(all(pins.get(str(reader.local(ref['path']))) == ref['sha256'] for ref in required)
            and all(reader.hashes.hash(reader.local(k)) == v for k, v in pins.items()),
            'REPLAY_REQUIRED_INPUTS')


def direct_cases(reader, proof, compiler):
    contract = reader.local(DIRECT)
    pins = dict(compiler=compiler['path'], contract=contract, contractSchema=contract.with_suffix('.schema.json'),
                resultSchema=contract.with_name('direct-owned-field-binding-result.schema.json'),
                verifier='scripts/verify-direct-owned-field-binding.ps1',
                closureVerifier='scripts/verify-llvm-direct-call-closure.ps1',
                auditShim='tests/native-interop/owned_array_audit.c')
    tests = reader.linked(reader.reference(contract))['cases']
    require(proof['runStatus'] == 'passed' and proof['completionStatus'] == 'complete'
            and proof['completed'] == proof['total'] == len(tests) == len(proof['cases']) == 20
            and not proof['failureIds'] and proof['compilerSha256'] == compiler['sha256'], 'REPLAY_DIRECT_SCOPE')
    for test, obs in zip(tests, proof['cases'], strict=True):
        for key in ('source', 'expected'):
            if key in test:
                pins[key + ':' + test['id']] = test[key]
        positive = test['kind'] == 'positive'
        require(test['kind'] in ('positive', 'negative') and test['id'] == obs['id']
                and obs['passed'] is True and not obs['failure'] and obs['warningNoteFree'] is True
                and reader.reference(test['source'])['sha256'] == obs['sourceSha256']
                and obs['compileExit'] == test['expectedBuildExit'] == (0 if positive else 1)
                and obs['llvmProduced'] is positive
                and obs['llvmAsExit'] == obs['closureExit'] == obs['nativeExit'] == (0 if positive else None)
                and obs['auditExit'] == (0 if 'auditAllocations' in test else None)
                and obs['diagnosticMatched'] is (None if positive else True), 'REPLAY_DIRECT_RESULT')
    require(proof['inputHashes'] == {k: reader.reference(p)['sha256'] for k, p in pins.items()},
            'REPLAY_DIRECT_INPUTS')
    return [t['id'] for t in tests]


def prior_storage_pins(reader, proof, compiler, providers, tests):
    """Resolve only changed standard-library inputs of the previous managed run."""
    admission = reader.linked(providers['admission'])
    root = reader.local(providers['root'])
    require(root.is_relative_to(reader.root / 'artifacts')
            and admission['status'] == 'validated' and admission['completed'] == 0
            and admission['inputsStable'] is True and admission['processesStopped'] is True
            and reader.local(admission['compiler']) == reader.local(compiler['path'])
            and admission['compilerSha256'] == compiler['sha256'], 'REPLAY_STORAGE_ADMISSION')
    sources = {reader.local(test['source']) for test in tests}
    pins = proof['inputHashes'].copy()
    for name, digest in proof['inputHashes'].items():
        live = reader.local(name)
        if live in sources or not live.is_relative_to(reader.root / 'stdlib') or live.suffix != '.slg':
            continue
        if reader.hashes.hash(live) == digest:
            continue
        original = reader.local(root / live.relative_to(reader.root))
        require(original.is_relative_to(root / 'stdlib') and str(original) not in pins
                and admission['fixtureInputHashes'].get(str(original)) == digest,
                'REPLAY_STORAGE_PROVIDER')
        pins[str(original)] = pins.pop(name)
    return pins


def positive_cases(reader, ref, compiler, side, contract, *, prior_providers=None):
    proof = reader.linked(ref)
    tests = reader.linked(contract)['cases']
    pins = proof['inputHashes']
    if prior_providers is not None:
        require(side == 'managed', 'REPLAY_STORAGE_ADMISSION')
        pins = prior_storage_pins(reader, proof, compiler, prior_providers, tests)
    verify_pins(reader, {'inputHashes': pins},
                [contract, compiler, reader.reference('scripts/verify-fixed-storage-ownership.py')])
    folder = reader.local(ref['path']).parent
    require(proof['status'] == 'passed' and proof['inputStable'] is True
            and proof['processShutdownConfirmed'] is True and proof['orphanProcessIds'] == []
            and reader.local(proof['outputOwner']) == folder
            and proof['completed'] == proof['total'] == len(tests) == len(proof['cases']) == 10,
            'REPLAY_STORAGE_SCOPE')
    expected_steps = []
    for test, obs in zip(tests, proof['cases'], strict=True):
        name = test['id'] + '.' + side
        n = test['allocations']
        expected = {'allocations': n, 'releases': n, 'invalidReleases': 0, 'stdout': test['stdout']}
        steps = [name + '.' + key for key in STEPS]
        require(str(reader.local(test['source'])) in proof['inputHashes']
                and obs['id'] == test['id'] and obs['status'] == 'passed' and obs[side] == expected
                and list(obs['steps']) == steps and all(t['exit'] == 0 for t in obs['steps'].values()),
                'REPLAY_STORAGE_RESULT')
        expected_steps.extend(steps)
        for step in steps:
            for suffix in ('stdout', 'stderr'):
                path = folder / (step + '.' + suffix)
                reader.hashes.hash(path)
                actual = path.read_text(encoding='utf-8-sig').strip()
                if suffix == 'stderr':
                    require(not actual, 'REPLAY_STORAGE_STDERR')
                elif step.endswith('.run'):
                    require(actual == test['stdout'], 'REPLAY_STORAGE_STDOUT')
                elif step.endswith('.audit-run'):
                    require(actual == test['stdout'] + f'\nallocations={n},releases={n}',
                            'REPLAY_STORAGE_ALLOCATIONS')
    require(len(proof['processes']) == len(expected_steps) and
            [p['step'] for p in proof['processes'] if p['status'] == 'terminal' and p['exitCode'] == 0]
            == expected_steps, 'REPLAY_STORAGE_PROCESSES')
    return [t['id'] for t in tests]


def enum_cases(reader, unit, prior, compilers):
    ref = unit['enum']
    current = reader.linked(ref)
    baseline = reader.linked(current['prior'])
    default = unit['records']['expr-default']
    mod = import_module('verify-borrowed-enum-subject-structure')
    require(current['status'] == 'passed' and current['inputsStable'] is True and current['processesStopped'] is True
            and current['completed'] == current['total'] == len(current['cases']) == len(mod.PHASES)
            and current['prior'] == reader.linked(prior['enum'])['prior']
            and current['criterion'] == baseline['criterion'] == 'user-approved-four-phase-structure'
            and current['decisionId'] == baseline['decisionId'] == mod.DECISION
            and current['comparedCompiler'] == compilers['selfhost']
            and current['managedFirst'] == default['managed']
            and current['sourceComparison'] == default['sourceReview']
            and current['verifier'] == reader.reference(mod.__file__)
            and current['originalExactOutputPassed'] is unit['originalExactOutputPassed'] is False,
            'REPLAY_ENUM_SCOPE')
    approval = reader.linked(current['priorApprovedStructure'])
    observation = reader.linked(current['priorObservation'])
    require(approval['decisionId'] == mod.DECISION and approval['status'] == observation['status'] == 'passed'
            and current['priorApprovedStructure'] == baseline['priorApprovedStructure'] == observation['approvedStructure']
            and current['priorObservation'] == baseline['priorObservation']
            and approval['originalExactOutputPassed'] is observation['originalExactOutputPassed'] is False,
            'REPLAY_ENUM_APPROVAL')
    files = [reader.local(p['path']) for p in approval['fixtureInputs']]
    require(tuple(p.name for p in files) == mod.FIXTURES, 'REPLAY_ENUM_SOURCES')
    verify_pins(reader, current, [current[k] for k in ('priorApprovedStructure', 'priorObservation', 'verifier',
                                                       'prior', 'comparedCompiler', 'managedFirst', 'sourceComparison')]
                + [default['native'], unit['build'], *approval['fixtureInputs']])
    processes = closed_processes(current, reader.local(ref['path']), reader.hashes)
    modes = ['ast-nodes', *mod.PHASES]
    require(len(processes) == len(modes) and [c['mode'] for c in current['captures']] == modes,
            'REPLAY_ENUM_MODES')
    captures = {}
    for capture in current['captures']:
        output = capture['stdout']
        path = reader.local(output['path'])
        mode = capture['mode']
        process = processes.pop(str(path))
        command = [str(reader.local(compilers['selfhost']['path'])), mode, *map(str, files)]
        require(process['command'] == command and process['exit'] == 0 and output == reader.reference(path)
                and not Path(process['stderrPath']).read_bytes(), 'REPLAY_ENUM_EXECUTION')
        captures[mode] = path
    ast = mod.parse_ast(captures['ast-nodes'].read_text(encoding='utf-8-sig'))
    for mode, row, original in zip(mod.PHASES, current['cases'], approval['cases'], strict=True):
        path = captures[mode]
        ir = mod.parse_ir(path.read_text(encoding='utf-8-sig'))
        structures = mod.structure(ast, ir, tuple(p.read_bytes() for p in files))
        actual = [{'match': k, 'subject': structures[k]} for k in sorted(structures)]
        require(row['id'] == mode and row['passed'] is True and row['structures'] == len(actual) == 3
                and row['currentRawSha256'] == row['previousRawSha256'] == reader.hashes.hash(path)
                and json.loads(json.dumps(actual)) == original['subjectStructures'], 'REPLAY_ENUM_SUBJECT')
    return list(mod.PHASES)


def groups(plan, receipt):
    rows = receipt['groups']
    by_name = {r['group']: r for r in rows}
    scopes = {name: (phase, count) for phase, sizes in GROUPS.items() for name, count in sizes.items()
              if name not in ('positive', 'direct')}
    require(len(by_name) == len(rows) and plan['groups'] == [
        {k: v for k, v in row.items() if k != 'managed'} for row in rows]
        and {n: (r['phase'], len(r['caseIds'])) for n, r in by_name.items()} == scopes
        and all(len(set(r['caseIds'])) == len(r['caseIds']) for r in rows)
        and receipt['total'] == receipt['completed'] == sum(t[1] for t in scopes.values()),
        'REPLAY_MANAGED_SCOPE')
    return by_name


def same_contract(left, right):
    # JSON booleans and numbers must remain distinct even when Python considers them equal.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def required_growable_source(reader, before, managed, cases):
    """C904: the archived parallel block requires [T; ~]. Retain both original warnings."""
    warning = ("warning S003 in module '' at 12:99: growable array 'values' has a fixed length of 24; "
               "use a fixed array value")
    source = 'artifacts/wr/c892-llvm-bounded-owned-drop/inputs/compute-runtime-inputs/329-parallel-active-workers.slg'
    original = dict(id='compute-active', source=source, exit=0, stdout='pool-active=true, results=24',
                    stderr=warning, runStderr='')
    matches = [i for i, case in enumerate(cases) if same_contract(case, original)]
    require(len(matches) == 1, 'REPLAY_MANAGED_CONTRACT')
    index = matches[0]
    path = reader.local(source)
    native = reader.linked(before['native'])
    require(reader.hashes.hash(path) == PARALLEL_SOURCE_SHA256 and native['mode'] == 'paired'
            and native['managedCompilerDllSha256'] == managed['managedCompilerDllSha256']
            and all(native['inputHashes'].get(str(reader.local(ref['path']))) == ref['sha256']
                    for ref in (before['managed'], before['contract'])), 'REPLAY_PARALLEL_INPUTS')
    for proof in (managed, native):
        require(proof['status'] == 'passed' and proof['inputsStable'] is True and proof['processesStopped'] is True
                and proof['inputHashes'].get(str(path)) == PARALLEL_SOURCE_SHA256
                and proof['completed'] == proof['total'] == len(cases) == len(proof['cases']),
                'REPLAY_PARALLEL_HISTORY')
        observed = proof['cases'][index]
        expected = dict(id=original['id'], passed=True, buildExit=0, runExit=0,
                        buildStderr=warning, runStdout=original['stdout'], runStderr='')
        require(same_contract({k: observed.get(k) for k in expected}, expected), 'REPLAY_PARALLEL_WARNING')
    return [dict(case, stderr='') if i == index else case for i, case in enumerate(cases)]


def managed_contract(reader, old, current, before, earlier, record, contract, *, group=None):
    """Require the original inputs and options and verify any diagnostic transition."""
    if old['sha256'] == current['sha256']:
        require(record['contract'] == earlier['contract'], 'REPLAY_MANAGED_CONTRACT')
        return
    original = reader.linked(earlier['contract'])
    proof = reader.linked(before['managed'])
    pins = proof['inputHashes']
    require(before['contract'] == earlier['contract'] and before['managed'] == earlier['managedFirst']
            and record['managed'] != before['managed'] and proof['status'] == 'passed' and proof['mode'] == 'managed'
            and proof['inputsStable'] is True and proof['processesStopped'] is True
            and proof['completed'] == proof['total'] == len(original['cases']) == len(proof['cases'])
            and [c['id'] for c in proof['cases'] if c['passed'] is True] == [c['id'] for c in original['cases']]
            and Path(proof['managedCompiler']).with_suffix('.dll') == reader.local(old['path'])
            and original['expectedManagedDllSha256'] == proof['managedCompilerDllSha256'] == old['sha256']
            and all(pins.get(str(reader.local(ref['path']))) == ref['sha256'] for ref in (old, before['contract'])),
            'REPLAY_MANAGED_HISTORY')
    expected = dict(original, expectedManagedDllSha256=current['sha256'])
    if group == 'windows' and contract['cases'] != original['cases']:
        expected['cases'] = required_growable_source(reader, before, proof, original['cases'])
    require(same_contract(contract, expected), 'REPLAY_MANAGED_CONTRACT')


def ownership_cases(reader, name, record, before, old, compilers, controls):
    changed = old['sha256'] != compilers['managed']['sha256']
    require((record['managed'] != before['managed']) == changed, 'REPLAY_OWNERSHIP_LINK')

    def observe(ref, compiler, side, *, prior=False):
        if name == 'positive':
            providers = controls.get('priorManagedProviders') if prior else None
            return positive_cases(reader, ref, compiler, side, controls['positiveContract'],
                                  prior_providers=providers)
        return direct_cases(reader, reader.linked(ref), compiler)

    managed = observe(record['managed'], compilers['managed'], 'managed')
    if changed:
        require(managed == observe(before['managed'], old, 'managed', prior=True), 'REPLAY_OWNERSHIP_HISTORY')
    require(managed == observe(record['native'], compilers['selfhost'], 'selfhost'), 'REPLAY_OWNERSHIP_CASES')
    return managed


def generic_cases(reader, name, group, unit, prior, review, compilers):
    record = unit['records'][name]
    before = prior['records'][name]
    contract = reader.linked(record['contract'])
    comparison = reader.linked(record['comparison'])
    earlier = reader.linked(comparison['previousReview'])
    ids = [c['id'] for c in contract['cases']]
    require(comparison['status'] == 'compared-before-slg-edit' and comparison['noNewEdits'] is True
            and comparison['contract'] == group['contract'] == record['contract']
            and comparison['caseIds'] == group['caseIds'] == earlier['caseIds'] == ids
            and comparison['managedFirst'] == record['managed'] == group['managed']
            and group['prior'] == before['managed'] and comparison['previousReview'] == before['comparison']
            and comparison['review'] == unit['sourceReviews'][reader.phase] == record['sourceReview']
            and comparison['build'] == unit['build'] and comparison['comparison'] == unit['comparison']
            and comparison['selfhost'] == compilers['selfhost'], 'REPLAY_COMPARISON_LINK')
    if 'sourceHashes' in earlier:
        require(comparison['decisionReview'] == earlier['decisionReview'] == review['previousComparison']
                and comparison['sourceHashes'] == earlier['sourceHashes']
                == reader.linked(review['previousComparison'])['sourceHashes'], 'REPLAY_PRIOR_ASSOCIATION')
    dll = compilers['managed']
    managed_contract(reader, prior['managed'], dll, before, earlier, record, contract, group=name)
    for role, mode, compiler in [('managed', 'managed', reader.reference(reader.local(dll['path']).with_suffix('.exe'))),
                                 ('native', 'paired', compilers['selfhost'])]:
        proof = reader.linked(record[role])
        pins = proof['inputHashes']
        require(proof['managedCompilerDllSha256'] == contract['expectedManagedDllSha256'] == dll['sha256']
                == pins[str(reader.local(dll['path']))] and all(
                    pins[str(reader.local(record[k]['path']))] == record[k]['sha256']
                    for k in (() if role == 'managed' else ('managed', 'comparison'))), 'REPLAY_PAIRED_INPUTS')
        generic_observations(reader.local(record[role]['path']), reader.local(record['contract']['path']),
                             mode, reader.local(compiler['path']), compiler['sha256'], root=reader.root,
                             _snapshot=reader.hashes, _input_resolver=lambda path, digest: Path(path))
    if name == 'policy':
        require(len(contract['cases'][0]['stdout']) > 100000 and reader.linked(unit['providerProof'])['status'] == 'passed'
                and reader.linked(unit['priorMismatch'])['status'] != 'passed',
                'REPLAY_POLICY_OBSERVER')
    return ids


def verify_controls(reader, controls, history, review, compilers):
    phase = reader.phase
    unit = reader.linked(controls['evidence'])
    prior = reader.linked(unit['prior'])
    plan = reader.linked(unit['plan'])
    receipt = reader.linked(unit['managedQualification'])
    qualified = groups(plan, receipt)
    sizes = GROUPS[phase]
    expected = 71 if phase in ('expression-lowering', 'ownership') else 30
    steps = [s['id'] for s in unit['steps'] if s['status'] == 'complete']
    require(unit['status'] == 'passed' and len(set(steps)) == len(unit['steps']) == expected
            == unit['completed'] == unit['total'] == unit['passed']
            and unit['steps'] == prior['steps'] and unit['records'].keys() == prior['records'].keys()
            and plan['compilers'] == compilers == {'managed': unit['managed'], 'selfhost': unit['native']}
            and receipt['plan'] == unit['plan'] and unit['sourceReviews'][phase] == history['phases'][phase]['comparison']
            and review['managedFirst'] == {n: unit['records'][n]['managed'] for n in sizes}, 'REPLAY_UNIT_COVERAGE')
    observed = {}
    for name, size in sizes.items():
        record = unit['records'][name]
        if name in ('positive', 'direct'):
            require(record['comparison'] == unit['sourceReviews'][phase], 'REPLAY_OWNERSHIP_LINK')
            ids = ownership_cases(reader, name, record, prior['records'][name], prior['managed'], compilers, controls)
        else:
            ids = generic_cases(reader, name, qualified[name], unit, prior, review, compilers)
        require(len(ids) == len(set(ids)) == size, 'REPLAY_GROUP_COUNT')
        observed[name] = ids
    if phase == 'expression-lowering':
        observed['enum'] = enum_cases(reader, unit, prior, compilers)
    require(all(name + '-' + case in steps for name, cases in observed.items() for case in cases),
            'REPLAY_STEPS')
    return observed
