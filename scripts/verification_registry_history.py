"""Bind the original registry oracle to a replay using its own library version."""
from datetime import datetime
import json
from pathlib import Path

from verification_focused_proof import closed_processes
from verification_observations import require
from verification_stdlib_history import library_pins, verify_library_transition


def _streams(review, ref, record, ids):
    processes = list(closed_processes(record, review.local(ref['path']), review.hashes).values())
    require(record['status'] == 'passed' and record['completed'] == record['total'] == len(ids)
            and record['inputsStable'] is True and record['processesStopped'] is True
            and [c['id'] for c in record['cases']] == ids and all(c['passed'] is True for c in record['cases'])
            and record['maximumCaseSeconds'] == 180 and len(processes) == 2
            and all(p['exit'] == 0 and 0 <= p['durationMilliseconds'] <= 180000
                    and not Path(p['stderrPath']).read_bytes() for p in processes), 'REGISTRY_HISTORY_SCOPE')
    return processes


def verify_registry_history(review, oldq, q, old_managed, managed, old_native, native, producer):
    """Check old bytes with today's compiler and observer before accepting a new graph."""
    review.hashes.hash(Path(__file__))
    root = review.source_root
    replay = q['historicalReplay']
    old, new = verify_library_transition(review, old_managed, managed, replay['library'], replay['archive'])
    require(library_pins(review.root, old_native['inputHashes']) == old
            and library_pins(root, native['inputHashes']) == new
            and library_pins(root, producer['inputHashes']) == new, 'REGISTRY_HISTORY_INPUTS')
    fixture_root = review.local(replay['fixtureRoot'])
    fixture = Path('scripts/probes/codegen-prepared-registry/input.slg')
    require(fixture_root.is_relative_to(root / 'artifacts')
            and {p.relative_to(fixture_root).as_posix() for p in (fixture_root / 'stdlib').rglob('*.slg')}
                == old.keys()
            and list((fixture_root / fixture.parent).glob('*.slg')) == [fixture_root / fixture],
            'REGISTRY_HISTORY_INPUTS')
    runs = [review.linked(replay[k]) for k in ('managed', 'native')]
    emitter = Path(producer['product'])
    for role, run in zip(('managedResult', 'nativeResult'), runs):
        pins = run['inputHashes']
        require(library_pins(fixture_root, pins) == old and run['originalRun'] == oldq[role]
                and run['currentRun'] == q[role]
                and pins[str(review.local(q[role]['path']))] == q[role]['sha256']
                and pins[str(fixture_root / fixture)] == review.hashes.hash(root / fixture)
                and pins[str(fixture_root / 'Sollang.slnx')] == review.hashes.hash(root / 'Sollang.slnx'),
                'REGISTRY_HISTORY_INPUTS')
        for name, digest in pins.items():
            path = review.local(name)
            if path == emitter:
                # registry_observations already proved this product or its cleanup receipt.
                require(role == 'nativeResult' and producer['productSha256'] == digest, 'REGISTRY_HISTORY_EMITTER')
            else:
                require(review.hashes.hash(path) == digest, 'REGISTRY_HISTORY_INPUTS')
    baseline, observed = runs
    comparison = review.linked(observed['sourceComparison'])
    checked_at = datetime.fromisoformat(comparison['observedAtUtc'])
    require(observed['managed'] == comparison['historicalManaged'] == replay['managed']
            and datetime.fromisoformat(baseline['processes'][-1]['finishedAtUtc']) <= checked_at
                <= datetime.fromisoformat(observed['processes'][0]['startedAtUtc'])
            and comparison['sourceObserver'] == q['sourceObserverBuild']
            and comparison['priorReview'] == producer['sourceComparison']
            and comparison['status'] == 'compared-before-slg-edit'
            and baseline['library'] == comparison['libraryVersion'] == replay['library']
            and all(observed['inputHashes'][str(review.local(r['path']))] == r['sha256']
                    for r in (replay['managed'], observed['sourceComparison'], q['sourceObserverBuild'])),
            'REGISTRY_HISTORY_ORDER')
    build, run = _streams(review, replay['managed'], baseline, ['actual-registered-types'])
    work = review.local(replay['managed']['path']).parent
    dll = review.local(review.manifest['compilerBinaries']['managed']['path'])
    require(all(baseline['inputHashes'][str(root / 'scripts/probes/codegen-identity' / name)]
                == managed['inputHashes'][str(root / 'scripts/probes/codegen-identity' / name)]
                == old_managed['inputHashes'][str(review.root / 'scripts/probes/codegen-identity' / name)]
                for name in ('Limits.cs', 'CodegenLimits.csproj'))
            and build['command'] == ['dotnet', 'build', '--disable-build-servers', '-nodeReuse:false',
                '-p:UseSharedCompilation=false', str(root / 'scripts/probes/codegen-identity/CodegenLimits.csproj'),
                '-c', 'Release', '-o', str(work / 'harness'), '--artifacts-path', str(work / 'dotnet-artifacts')]
            and run['command'] == ['dotnet', str(work / 'harness/CodegenLimits.dll'), str(dll),
                                  str(fixture_root / fixture.parent), 'registered-type-universe-named-vectors']
            and baseline['inputHashes'][str(dll)] == review.hashes.hash(dll)
            and run['stdoutSha256'] == old_managed['processes'][1]['stdoutSha256']
            and json.loads(Path(run['stdoutPath']).read_bytes()) == baseline['cases'][0]['observation']
                == old_managed['cases'][0]['observation'], 'REGISTRY_HISTORY_MANAGED')
    processes = _streams(review, replay['native'], observed, ['universe', 'selection'])
    require(observed['maximumAggregateSeconds'] == 360 and observed['retryCount'] == 0
            and observed['inputHashes'][str(emitter)] == producer['productSha256']
            and old_native['registeredComparison'] == oldq['registeredComparison']
            and native['registeredComparison'] == q['registeredComparison'], 'REGISTRY_HISTORY_ORACLE')
    for process, original, mode in zip(processes, old_native['processes'],
                                       ('universe-windows', 'registry-windows'), strict=True):
        require(process['command'] == [str(emitter), mode, str(fixture_root / 'stdlib'),
                                       'unused-cache', 'unused-staged', str(fixture_root / fixture)]
                and process['stdoutSha256'] == original['stdoutSha256'], 'REGISTRY_HISTORY_NATIVE')
    for data, result in ((old_managed, old_native), (managed, native)):
        count = sum(len(rows) for rows in data['cases'][0]['observation']['records'].values())
        graph = result['registeredComparison']
        require(graph['equal'] is True and not graph['missing'] and not graph['extra']
                and count == graph['managedTotal'] == graph['nativeTotal'] == result['expectedDefinitions'],
                'REGISTRY_HISTORY_DEFINITIONS')
