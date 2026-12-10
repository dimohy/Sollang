"""Consume the original cache producer's records without rebuilding its outputs.

Legacy cache records retain exited-process and lifecycle shutdown evidence, not
per-process timestamps or raw-stream hashes. Preserve that evidence boundary.
"""
import importlib.util
import json
from pathlib import Path
import re

from verification_observations import InputSnapshot, read, require
from source_phase_context import authority

ROOT = Path(__file__).resolve().parent.parent


def cache_observations(path, *, root=ROOT, input_archive=None):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    path = Path(path).resolve()
    hashes.hash(path)
    qualified = read(path)
    qualification_totals = {'passed-current-cache-api8-and-production9': 17,
                            'passed-current-cache-production9': 9}
    require(qualified.get('status') in qualification_totals
            and qualified.get('completed') == qualified.get('total')
            == qualification_totals[qualified['status']], 'CACHE_QUALIFICATION_SCOPE')

    def linked(ref):
        p = (root / ref['path']).resolve()
        require(p.is_relative_to(root) and hashes.hash(p) == ref['sha256'].upper(), 'CACHE_REFERENCE_CHANGED')
        return p, read(p)

    producer = root / 'scripts/verify-contextual-numeric-cache.py'
    spec = importlib.util.spec_from_file_location('original_numeric_cache', producer)
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    actions = None
    if qualified['status'] == 'passed-current-cache-api8-and-production9':
        _, workflow = linked(qualified['originalExecutionPlan'])
        actions = [a['args'] for s in workflow['stages'] for a in s.get('actions', [])
                   if a.get('args') and Path(a['args'][0]).resolve() == producer]
        require(len(actions) == 2, 'CACHE_ORIGINAL_ACTION_SCOPE')
    groups = {(g['kind'], g['mode']): g for g in qualified['groups'] if g['kind'] != 'api'}
    require(set(groups) == {('numeric', 'managed'), ('numeric', 'native'),
            ('generic-closure', 'managed'), ('generic-closure', 'native'), ('link-failure', 'native')},
            'CACHE_GROUP_SCOPE')
    records = {key: linked(g['result']) for key, g in groups.items()}
    archived = {}
    if input_archive is not None:
        archive_path = Path(input_archive['path']).resolve()
        require(hashes.hash(archive_path) == input_archive['sha256'].upper(), 'CACHE_INPUT_ARCHIVE_CHANGED')
        archive = read(archive_path)
        expected_records = {p: hashes.hash(p) for p, _ in records.values()}
        archive_records = {Path(item['path']).resolve(): item['sha256'].upper()
                           for item in archive['originalExecutionRecords']}
        require(archive.get('status') == 'original-input-bytes-restored'
                and archive_records == expected_records
                and len(archive_records) == len(archive['originalExecutionRecords']),
                'CACHE_INPUT_ARCHIVE_SCOPE')
        for name, pin in archive['inputs'].items():
            original_path = Path(name).resolve()
            saved = Path(pin['path']).resolve()
            digest = pin['sha256'].upper()
            require(original_path.is_relative_to(root)
                    and saved.is_relative_to(archive_path.parent)
                    and saved != original_path and saved.name == original_path.name
                    and all(record['inputHashes'].get(str(original_path), '').upper() == digest
                            for _, record in records.values())
                    and hashes.hash(saved) == digest, 'CACHE_INPUT_ARCHIVE_SCOPE')
            archived[str(original_path)] = {'path': str(saved), 'sha256': digest}
    compilers = {}
    for mode in ('managed', 'native'):
        numeric_path, record = records[('numeric', mode)]
        if actions is None:
            # The producer's result records retain every actual compile/run
            # command, even when no outer workflow process record was retained.
            require(record.get('compilerKind') == mode
                    and record['inputHashes'].get(str(producer)) == hashes.hash(producer),
                    'CACHE_PRODUCER_IDENTITY_CHANGED')
            compilers[mode] = (Path(record['processes'][0]['command'][0]).resolve(), original.FIXTURES)
        else:
            matching = [a for a in actions if '--output' in a
                        and Path(a[a.index('--output') + 1]).resolve() == numeric_path.parent]
            require(len(matching) == 1, 'CACHE_ORIGINAL_ACTION_MISSING')
            args = matching[0]
            fixtures = Path(args[args.index('--fixtures') + 1]).resolve() if '--fixtures' in args else original.FIXTURES
            compilers[mode] = (Path(args[args.index('--compiler') + 1]).resolve(), fixtures)
    native_path, native_record = records[('numeric', 'native')]
    link_path, link_record = records[('link-failure', 'native')]
    require(len(link_record.get('cases', [])) == 1, 'CACHE_LINK_CASE_SCOPE')
    failure = link_record['cases'][0]
    published = native_record['generatedOutputHashes']
    removed = {}
    for name, digest in link_record['inputHashes'].items():
        p = Path(name).resolve()
        if p.is_file() or str(p) in archived:
            continue
        require(p.is_relative_to(native_path.parent) and p != native_path.parent
                and (p == native_path.parent / 'probe.exe' or '.sollang-cache' in p.parts)
                and published.get(str(p), '').upper() == digest.upper(), 'CACHE_UNOWNED_INPUT_MISSING')
        candidates = []
        for cleanup in qualified['cleanupRecords']:
            _, plan = linked(cleanup['plan'])
            if any(Path(t['path']).resolve() == p for t in plan['targets']):
                candidates.append(cleanup)
        require(len(candidates) == 1, 'CACHE_CLEANUP_OWNER_MISSING')
        authority.validate_fixture_binary(root, {'path': str(p), 'sha256': digest}, candidates[0],
                                          archived_inputs=archived if input_archive is not None else None)
        removed[str(p)] = digest
    require(len(removed) == 2, 'CACHE_RETIRED_PUBLISHED_INPUT_SCOPE')
    total = 0
    for (kind, mode), (record_path, record) in records.items():
        count = 1 if kind == 'link-failure' else 2
        require(record.get('status') == 'passed' and record.get('completed') == record.get('total') == count
                and record.get('inputsStable') is True and record.get('inputStable') is True
                and record.get('processesStopped') is True and not record.get('activeProcess')
                and len(record.get('cases', [])) == count
                and all(c.get('passed') is True and c.get('status') == 'passed'
                        and c.get('wholeCaseBudgetSeconds') == 180
                        and 0 <= c.get('wholeCaseElapsedSeconds', 181) <= 180 for c in record['cases']),
                'CACHE_RECORD_NOT_CLOSED')
        pins = record['inputHashes']
        require(pins == record['inputSha256'], 'CACHE_INPUT_SNAPSHOT_CHANGED')
        for name, digest in pins.items():
            p = Path(name).resolve()
            if str(p) in removed and not p.exists():
                require(kind == 'link-failure' and digest == removed[str(p)], 'CACHE_REMOVED_INPUT_CHANGED')
            else:
                physical = Path(archived[str(p)]['path']) if str(p) in archived else p
                require(physical.is_file() and hashes.hash(physical) == digest.upper(), 'CACHE_INPUT_CHANGED')
        parent = record_path.parent if kind == 'numeric' else record_path.parent.parent
        require(parent == records[('numeric', mode)][0].parent, 'CACHE_GROUP_OUTPUT_CHANGED')
        compiler, fixtures = compilers[mode]
        require(pins.get(str(compiler), '').upper() == hashes.hash(compiler), 'CACHE_COMPILER_CHANGED')
        processes = record['processes']
        require(all(p.get('status') == 'exited' and type(p.get('pid')) is int and p['pid'] > 0
                    and type(p.get('exit')) is int for p in processes), 'CACHE_PROCESS_NOT_CLOSED')

        def command(index, expected, exit_code):
            require(index < len(processes) and processes[index]['command'] == expected
                    and processes[index]['exit'] == exit_code, 'CACHE_COMMAND_OR_EXIT_CHANGED')

        def text(name):
            p = record_path.parent / name
            hashes.hash(p)
            return p.read_text(encoding='utf-8-sig')

        if kind != 'link-failure':
            require(len(processes) == 4 and [c['id'] for c in record['cases']] == ['cold', 'warm'], 'CACHE_PAIR_SCOPE')
            exe = record_path.parent / 'probe.exe'
            previous = None
            for index, row in enumerate(record['cases']):
                label = row['id']
                if kind == 'numeric':
                    versions = [fixtures / n for n in ('main.slg', 'provider-a.slg', 'provider-b.slg')]
                    main, provider = parent / 'main.slg', parent / 'numeric_cache/provider.slg'
                    require(row['sourceHashes'] == {str(main): hashes.hash(versions[0]),
                            str(provider): hashes.hash(versions[index + 1])}, 'CACHE_SOURCE_ORDER_CHANGED')
                    expected = f'4,4,4,{index + 1}'
                    annotations = row['numericAnnotations']
                    require(len(annotations) >= 3 and (previous is None or annotations == previous), 'CACHE_CAPTURED_FACTS_CHANGED')
                    if mode == 'managed':
                        require({'builtin:UInt8', 'builtin:UInt16'}.issubset(annotations.values()), 'CACHE_NUMERIC_TYPES_MISSING')
                    else:
                        require({16, 18}.issubset({v[3] for v in annotations.values() if v[0] == 1 and v[2] == 0}),
                                'CACHE_NUMERIC_TYPES_MISSING')
                    previous = annotations
                    sources, options = [main, provider], []
                else:
                    main, expected_path, *versions = original.generic_closure_inputs()
                    provider = record_path.parent / 'unrelated.slg'
                    require(row['helperSha256'] == hashes.hash(versions[index]), 'CACHE_HELPER_ORDER_CHANGED')
                    expected = expected_path.read_text(encoding='utf-8-sig').strip()
                    sources, options = [main, provider], ['-O1']
                build = [str(compiler), 'build', *map(str, sources), '-o', str(exe),
                         '--llvm', str(root / '.tools/llvm-22.1.8'), '--target', 'windows-x64', *options]
                command(2 * index, build, 0)
                command(2 * index + 1, [str(exe)], 0)
                stdout, stderr = text(label + '.build.stdout.log'), text(label + '.build.stderr.log')
                require(stderr == row['buildStderr'] and text(label + '.run.stdout.log').strip() == expected
                        and not text(label + '.run.stderr.log').strip(), 'CACHE_ORIGINAL_OUTPUT_CHANGED')
                if kind == 'numeric':
                    require(row['runStdout'] == expected
                            and row['semanticStatus'] == [s for s in stdout.splitlines() if s.startswith('[semantic-cache]')],
                            'CACHE_RECORDED_STATUS_CHANGED')
                else:
                    require(stdout == row['cacheStatus'] and row['stdoutMatchesExpected'] is True, 'CACHE_RECORDED_STATUS_CHANGED')
                if index:
                    if mode == 'managed':
                        require('[semantic-cache] loaded;' in stdout and '; main reused;' in stdout, 'CACHE_RESTORATION_MISSING')
                    else:
                        match = re.search(r'\[semantic-cache\] load-status 0; reused (\d+)/(\d+) sources; rejected (\d+); uncached (\d+);', stdout)
                        require(match is not None, 'CACHE_RESTORATION_MISSING')
                        used, owners, rejected, uncached = map(int, match.groups())
                        require(used > 0 and rejected == uncached + 1 and used + rejected == owners, 'CACHE_RESTORATION_COUNTS_CHANGED')
        else:
            require(len(processes) == 3 and failure['id'] == 'existing-cache-link-failure'
                    and failure['expectedBuildExit'] == 1 and failure['expectedToolExit'] == 42
                    and failure['expectedTool'] == 'lld-link.exe' and failure['preserved'] is True,
                    'CACHE_LINK_FAILURE_CONTRACT_CHANGED')
            copies = {p.name: hashes.hash(p) for p in original.link_failure_tool_inputs() if p.name != 'lld-link.exe'}
            require(failure['realToolCopies'] == copies, 'CACHE_REAL_TOOL_COPIES_CHANGED')
            fake = record_path.parent / 'fake-llvm'
            source = record_path.parent / 'fail-lld.c'
            hashes.hash(source)
            require(source.read_text() == '#include <stdio.h>\nint main(void) { fputs("C476 injected linker failure\\n", stderr); return 42; }\n',
                    'CACHE_FAILURE_TOOL_SOURCE_CHANGED')
            command(0, [str(root / '.tools/llvm-22.1.8/bin/clang.exe'), '-x', 'c', str(source), '-o', str(fake / 'bin/lld-link.exe')], 0)
            command(1, [str(compiler), 'build', str(parent / 'main.slg'), str(parent / 'numeric_cache/provider.slg'), '-o', str(parent / 'probe.exe'),
                        '--llvm', str(fake), '--target', 'windows-x64'], 1)
            command(2, [str(parent / 'probe.exe')], 0)
            stdout, stderr = text('build.stdout'), text('build.stderr')
            require('sollang: lld-link.exe failed with exit code 42' in stderr and 'C476 injected linker failure' in stderr
                    and 'sollang: native linker failed with exit code 1' in stdout and '[semantic-cache]' not in stdout
                    and text('run.stdout').strip() == '4,4,4,2' and not text('run.stderr'), 'CACHE_FAILURE_OUTPUT_CHANGED')
            for prefix in ('cache', 'executable'):
                before, after = failure[prefix + 'Sha256Before'], failure[prefix + 'Sha256After']
                candidates = [digest for name, digest in removed.items()
                              if (Path(name) == parent / 'probe.exe') == (prefix == 'executable')]
                require(len(candidates) == 1 and before == after == candidates[0], 'CACHE_PUBLISHED_IDENTITY_CHANGED')
        total += count
    hashes.finish()
    return {'schemaVersion': 1, 'status': 'verified-original-cache-production-read-only',
            'completedRecords': 5, 'totalRecords': 5, 'completed': total, 'total': 9,
            'newCompilerInvocations': 0, 'phaseCompletionCredit': 0,
            'processEvidence': 'Original exited process records and lifecycle shutdown; per-process timestamps and stream hashes were not recorded.',
            'cacheEvidence': 'Original captured facts and verified completed cleanup; failed-link intermediates are not substituted for published caches.',
            'qualification': {'path': path.relative_to(root).as_posix(), 'sha256': hashes.hash(path)}}
