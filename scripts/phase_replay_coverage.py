"""Requalify historical decisions against current builds, diagnostics, source changes and platform runs."""
from pathlib import Path, PureWindowsPath
import re

from phase_expression_coverage import CORE, RECORDS
from phase_replay_controls import verify_controls
from phase_replay_history import COUNTS, compare_revisions, verify_archive
from phase_replay_targets import verify_targets
from phase_requalified_coverage import RequalifiedCoverage
from source_phase_context import source_sets, validate_build
from verification_focused_proof import closed_processes
from verification_observations import InputSnapshot, read, require
from verification_sweep_observations import verify_sweep


MODEL = 'replayed-original-phase-observations-v1'


def wsl_path(path):
    """Translate the drive path used by the Windows runner to its WSL mount."""
    require(path.is_absolute() and re.fullmatch('[A-Za-z]:', path.drive), 'REPLAY_CACHE_DRIVE')
    return '/mnt/' + path.drive[0].lower() + path.as_posix()[2:]


def verify_cache_commands(root, side, product, inputs, files, build, execution, output):
    """Bind the exact inputs, compiler, target and program to the captured streams."""
    target = output / 'source/program.exe'
    require(files == [target.parent / f for f in ('main.slg', 'alpha.slg', 'beta.slg')],
            'REPLAY_CACHE_COMMAND_FILES')
    wrapper = execution[:4]
    # Windows command discovery can return pwsh.EXE while the resolved pin ends in pwsh.exe.
    pinned = {PureWindowsPath(name) for name in inputs}
    require(len(wrapper) == 4 and wrapper[1:3] == ['-NoProfile', '-File']
            and PureWindowsPath(wrapper[0]).name.lower() == 'pwsh.exe' and PureWindowsPath(wrapper[0]) in pinned
            and PureWindowsPath(wrapper[3]).name == 'wsl-owned-tree.ps1' and PureWindowsPath(wrapper[3]) in pinned,
            'REPLAY_CACHE_WRAPPER')

    def wsl(arguments):
        return [*wrapper, '-ArgumentString', '-d Ubuntu --exec ' + ' '.join(arguments),
                '-OutputDirectory', str(output)]

    require(execution == wsl([wsl_path(target)]), 'REPLAY_CACHE_PROGRAM')
    if side == 'managed':
        require(len(build) == 15 and PureWindowsPath(build[0]) in pinned
                and PureWindowsPath(build[0]).name.lower() == 'dotnet.exe'
                and build[1:11] == [str(product), 'build', *map(str, files), '-o', str(target),
                                    '--target', 'linux-x64', '--llvm']
                and PureWindowsPath(build[11]).parent == PureWindowsPath(root) / '.tools'
                and build[-3:] == ['--jobs', '1', '-O0'], 'REPLAY_CACHE_MANAGED_COMMAND')
    else:
        require(side == 'selfhost' and build == wsl([
            wsl_path(product), 'build', *map(wsl_path, files), '-o', wsl_path(target), '--target',
            'linux-x64', '--stdlib', wsl_path(root / 'stdlib'), '--jobs', '1', '-O0'
        ]), 'REPLAY_CACHE_NATIVE_COMMAND')


def verify_linux_cache(reader, cache, native, managed):
    baseline = cache['prior']
    require(reader.hashes.hash(baseline['path']) == baseline['sha256'], 'REPLAY_CACHE_HISTORY')
    origin = read(baseline['path'])
    require(origin['status'] == 'passed' and origin['phase'] == 'llvm-generation'
            and origin['completed'] == origin['total'] == len(origin['cases']) == 4
            and origin['processesStopped'] and origin['inputsStable'], 'REPLAY_CACHE_PRIOR')
    sources = [reader.root / 'scripts/probes/codegen-function-order' / name
               for name in ('main.slg', 'alpha.slg', 'before.slg')]
    pins = [reader.hashes.hash(src) for src in sources]
    require(pins == [origin['inputHashesStart'][str(src)] for src in sources], 'REPLAY_CACHE_FIXTURES')
    review = reader.linked(cache['comparison'])
    require(review['managedFirst'] == cache['managed'] and review['compiler'] == native
            and all(review[key] for key in ('structure', 'branches', 'logic', 'diagnostics')),
            'REPLAY_CACHE_REVIEW')
    for offset, side, compiler in ((0, 'managed', managed), (2, 'selfhost', native)):
        run = reader.linked(cache[side])
        product = reader.local(compiler['path'])
        require(run['status'] == 'passed' and run['inputsStable'] and run['processesStopped']
                and run['completed'] == run['total'] == len(run['cases']) == 2
                and len(run['processes']) == 4 and run['inputHashes'][str(product)] == compiler['sha256']
                and run['inputHashes'][str(Path(baseline['path']))] == baseline['sha256']
                and all(reader.hashes.hash(f) == h for f, h in run['inputHashes'].items()),
                'REPLAY_CACHE_PINS')
        receipt = reader.local(cache[side]['path'])
        streams = closed_processes(run, receipt, reader.hashes)
        require(len(streams) == 4 and all(
            p['exit'] == 0 and not p.get('orphanProcessIds') and not Path(p['stderrPath']).read_bytes()
            for p in streams.values()), 'REPLAY_CACHE_PROCESS')
        if side == 'selfhost':
            for ref in (cache['managed'], cache['comparison']):
                require(run['inputHashes'].get(str(reader.local(ref['path']))) == ref['sha256'],
                        'REPLAY_CACHE_SOURCE_ORDER')
        target = receipt.parent / 'source/program.exe'
        outputs = run['generatedOutputHashes']
        caches = [h for path, h in outputs.items()
                  if Path(path).parent == target.parent / '.sollang-cache' and Path(path).suffix == '.cgu']
        for pos, state in enumerate(('cold', 'warm')):
            build, execution = run['processes'][2 * pos:2 * pos + 2]
            case = run['cases'][pos]
            history = origin['cases'][offset + pos]
            output = Path(execution['stdoutPath']).read_text(encoding='utf-8-sig')
            text = Path(build['stdoutPath']).read_text(encoding='utf-8-sig')
            files = case['inputFiles']
            verify_cache_commands(reader.root, side, product, run['inputHashes'],
                                  [reader.local(f['path']) for f in files], build['command'],
                                  execution['command'], receipt.parent)
            require(case['id'] == case['case'] == state and case['side'] == side and case['passed']
                    and case['status'] == 'passed' and case['reusedUnits'] == 4 * pos and case['totalUnits'] == 4
                    and re.findall(r'\[codegen-cache\].*?reused (\d+)/(\d+) units;', text) == [(str(pos * 4), '4')]
                    and output == case['stdout'] == 'beta\n10\npeer\n7\n'
                    and all(history[k] == case[k] for k in ('stdout', 'side', 'case', 'reusedUnits', 'totalUnits'))
                    and pins == [reader.reference(p['path'])['sha256'] for p in files] == [p['sha256'] for p in files]
                    and [case['cacheSha256']] == caches and case['exeSha256'] == outputs[str(target)],
                    'REPLAY_CACHE_BEHAVIOR')


class ReplayCoverage(RequalifiedCoverage):
    def __init__(self, root, contract):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        self.path = self.local(contract)
        self.contract = self.linked(self.reference(self.path))
        self.phase = self.contract['phase']
        require(self.contract['schemaVersion'] == 1 and self.phase in COUNTS
                and self.contract['executionEvidenceModel'] == MODEL, 'REPLAY_CONTRACT')

    def builds(self, sources):
        views = self.contract['buildViews']
        require(views.keys() == sources.keys() == {'managed', 'selfhost'}, 'REPLAY_BUILD_SIDES')
        binaries, products, births = {}, {}, {}
        for side, ref in views.items():
            build = self.linked(ref)
            validate_build(self.root, self.phase, side, build, sources[side])
            products[side] = build['binary']
            births[side] = build['actualBuildRecord']
            require(self.reference(products[side]['path']) == products[side]
                    and self.reference(births[side]['path']) == births[side], 'REPLAY_BUILD_REFERENCE')
            binaries[side] = {**products[side], 'buildRecord': ref['path'], 'buildRecordSha256': ref['sha256']}
        return binaries, products, births

    def reviewed_inputs(self):
        inventory = self.contract['inventory']
        registry = read(self.root / 'scripts/contracts/structural-parity-detail.json')
        original, = [r['decisionInventory'] for r in registry['phaseProgress'] if r['phase'] == self.phase]
        require(inventory['phase'] == self.phase and inventory['status'] == 'reviewed'
                and all(original[k] == inventory[k] for k in CORE), 'REPLAY_DECISIONS_CHANGED')
        sources, coverage = source_sets(self.root, self.phase, inventory)
        combined = coverage['managed'] | coverage['selfhost']
        require(all(self.reference(p)['sha256'] == h for p, h in combined.items()), 'REPLAY_BUILD_SOURCE')
        binaries, products, births = self.builds(coverage)
        controls = self.linked(self.contract['controls'])
        archive = self.linked(controls['history'])
        history = self.linked(archive['history'])
        for unit in (archive, controls):
            require(unit['status'] == 'passed' and unit['completed'] == unit['total'] > 0
                    and unit['managedBuild'] == births['managed'] and unit['build'] == births['selfhost']
                    and all(self.reference(r['path']) == r for r in unit['sources']), 'REPLAY_HISTORY_LINKS')
        old = verify_archive(self, inventory, history, sources, coverage)
        review = compare_revisions(self, history, old, combined, inventory, sources)
        observer = self
        if 'compilerPreflight' in self.contract:
            from phase_compiler_preflight import CompilerPreflight
            require(self.contract['preflightReader'] == self.reference('scripts/phase_compiler_preflight.py'),
                    'REPLAY_PREFLIGHT_READER')
            revision = CompilerPreflight(self, self.contract['compilerPreflight'],
                                         births['selfhost'], products['selfhost'])
            revision.build_inputs(self.root, revision.build)
            observer = revision.sweep_reader(self)
            self.closed_observer = observer
        results = verify_controls(observer, controls['controls'][self.phase], history, review, products)
        if self.phase == 'llvm-generation':
            targets = self.linked(self.contract['targets'])
            require(targets['status'] == 'passed' and targets['completed'] == targets['total'] == 23
                    and targets['build'] == births['selfhost'] and targets['managedBuild'] == births['managed']
                    and targets['controls'] == self.contract['controls']
                    and targets['roles'] == verify_targets(observer, targets['evidence'], history, products, results)
                    and all(self.reference(r['path']) == r for r in targets['sources']), 'REPLAY_PLATFORM_ROLES')
        return inventory, binaries, products, coverage, history, results

    def current_linux(self, products):
        proof = self.linked(self.contract['linux'])
        stage = self.linked(proof['linuxStage2'])
        batch = self.linked(stage['exactBatch'])
        shared = self.linked(stage['sharedRuntime'])
        executable = stage['compiler']
        require(self.reference(executable['path']) == executable
                and proof['managed'] == products['managed'] and proof['native'] == products['selfhost']
                and proof['status'] == 'passed' and proof['completed'] == proof['total'] > 0
                and stage['windowsComparison'] == self.contract['windows']
                and stage['status'] == 'verified-stage2-published'
                and shared['compilerSha256'] == batch['compilerSha256'] == executable['sha256']
                and shared['exactResultSha256'] == stage['exactBatch']['sha256']
                and shared['status'] == batch['state'] == 'passed' and batch['label'] == 'linux-stage2'
                and batch['platform'] == 'linux', 'REPLAY_LINUX_STAGE2')
        expected = {'1339-http-empty-request-body', '1341-http-persistent-pipeline'}
        checked = {x['Fixture'] for x in batch['results'] if x['Success'] is True and not x['Error']}
        require(expected <= checked == set(batch['phaseFixturePlan'])
                and len(checked) == len(batch['phaseFixturePlan']) == len(batch['results'])
                == batch['completed'] == batch['passed'] == batch['total'] == 405
                and batch['failed'] == batch['missing'] == 0, 'REPLAY_LINUX_EXACT_SCOPE')
        if self.phase == 'llvm-generation':
            inputs = self.linked(self.linked(self.linked(self.contract['controls'])['history'])['history'])
            previous = self.linked(inputs['phases'][self.phase]['originalContract'])
            clock = self.linked(previous['clockRequalification'])
            require(proof['linuxCache']['prior'] == clock['latestLinuxCacheCases'], 'REPLAY_CLOCK_BINDING')
            verify_linux_cache(self, proof['linuxCache'], executable, products['managed'])
        else:
            reviewed = self.linked(proof['platforms'])
            require(reviewed['native'] == products['selfhost'] and reviewed['managed'] == products['managed']
                    and reviewed['status'] == 'passed', 'REPLAY_LINUX_DECLARATION_PAIR')
            for side in ('managed', 'native'):
                record = self.linked(reviewed['observations']['posix'][side])
                require(record['status'] == 'passed' and record['inputsStable'] and record['processesStopped']
                        and record['total'] == record['completed'] == len(record['cases']) == 3
                        and {x['id'] for x in record['cases'] if x['passed'] and x['llvmAsExit'] == 0
                             and x['exactOriginalOutput'] and all(x['declarations'][fn] == 1 for fn in
                             ('close', 'poll', 'read', 'write'))} == expected | {'mouse-socket'},
                        'REPLAY_LINUX_DECLARATION_OUTPUT')
        return {'stage': proof['linuxStage2'], 'exact': len(checked)}

    def expected(self):
        require(self.contract.get('windows'), 'REPLAY_WINDOWS_EVIDENCE_REQUIRED')
        if self.phase in ('type-commit', 'llvm-generation'):
            require(self.contract.get('linux'), 'REPLAY_LINUX_EVIDENCE_REQUIRED')
        inventory, binaries, products, sources, history, controls = self.reviewed_inputs()
        observer = self.closed_observer if 'compilerPreflight' in self.contract else self
        sweep = verify_sweep(observer, self.contract['windows'], products)
        platform = {}
        if self.phase in ('type-commit', 'llvm-generation'):
            platform = self.current_linux(products)
        records = history['phases'][self.phase]['originalRecords']
        original = self.linked(records['pairedRecord'])
        ids = inventory['requiredDecisionIds']
        cases = original['cases']
        require(len(set(ids)) == len(ids) == len(cases) == COUNTS[self.phase]
                and {row['id'] for row in cases if row['status'] == 'passed'
                     and row['decisionIds'] == [row['id']]} == set(ids), 'REPLAY_CASE_PARTITION')
        common = {'schemaVersion': 1, 'status': 'passed', 'phase': self.phase, 'mode': 'phase-exhaustive',
                  'executionEvidenceModel': MODEL, 'completed': len(ids), 'total': len(ids), 'decisionIds': ids,
                  'cases': cases, 'inputStable': True, 'exitCode': 0, 'failureIds': [], 'orphanProcessIds': [],
                  'canceled': False, 'originalRecords': records, 'currentControls': controls,
                  'windows': sweep, 'platform': platform, 'sourceReview': history['phases'][self.phase]['comparison'],
                  'executionInputs': {'runner': self.reference(__file__), 'contract': self.reference(self.path)},
                  'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}
        combined = sources['managed'] | sources['selfhost']
        managed = {**common, 'compilerBinaries': {'managed': binaries['managed']},
                   'sourceHashesStart': sources['managed'], 'sourceHashesEnd': sources['managed']}
        comparison = {'schemaVersion': 1, 'status': 'compared', 'phase': self.phase,
                      'sourceHashes': combined, 'decisions': inventory['decisions']}
        paired = {**common, 'compilerBinaries': binaries, 'sourceHashesStart': combined, 'sourceHashesEnd': combined}
        return inventory, managed, comparison, paired


def validate_canonical(root, inventory):
    paired = read(root / inventory['pairedRecord'])
    review = ReplayCoverage(root, paired['executionInputs']['contract']['path'])
    require(inventory['phase'] == review.phase
            and all(inventory[k] == review.contract['inventory'][k] for k in CORE + RECORDS),
            'REPLAY_CANONICAL_SCOPE')
    return review.register(assemble=False)
