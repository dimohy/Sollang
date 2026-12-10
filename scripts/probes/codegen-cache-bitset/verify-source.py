"""Run the original BitSet synthetic-registration and capture controls.

This replaces the two historical runners' fixed compiler/output locations;
their source fixtures, assertions, optimization, jobs and deadlines are kept.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))

from completed_artifact_plan import initialize_output
from verification_contract_lease import VerificationContractLease
from verification_execution import VerificationExecution
from verification_fingerprints import managed_runtime_inputs
from verification_focused_proof import closed_processes
from verification_observations import InputSnapshot


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def admit(path):
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    assert data['status'] == 'passed' and data['completed'] == data['total']
    assert data['inputsStable'] and data['processesStopped']
    assert all(case['passed'] for case in data['cases'])
    for source, digest in data['inputHashes'].items():
        assert Path(source).is_file() and sha(source) == digest.upper(), source
    hashes = InputSnapshot()
    assert closed_processes(data, path, hashes)
    hashes.finish()
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--probe', choices=['registration', 'capture'], required=True)
    parser.add_argument('--managed-contracts', type=Path, required=True)
    parser.add_argument('--paired-reference', type=Path)
    parser.add_argument('--source-manifest', type=Path,
                        help='Explicit complete current capture source set; original fixture is preserved')
    parser.add_argument('--reusable-directory', type=Path, action='append', required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    output = args.output.resolve()
    managed_path = args.managed_contracts.resolve(strict=True)
    managed = admit(managed_path)
    assert managed['completed'] == managed['total'] == 13
    rows = [case for case in managed['cases'] if case['id'].startswith('registration-')]
    assert len(rows) == 8 and [row['relative'] for row in rows[:6]] == [0, 1, 0, 2, 2, 3]
    assert all(row['rejected'] for row in rows[6:])
    paired_path = args.paired_reference.resolve(strict=True) if args.paired_reference else None
    paired = admit(paired_path) if paired_path else None
    if paired:
        assert paired['probe'] == args.probe
        assert paired['inputHashes'][str(managed_path)] == sha(managed_path)
    probe = Path(__file__).resolve().parent
    if args.probe == 'registration':
        sources = [probe / 'registration.slg',
                   *[ROOT / 'selfhost/semantic' / name for name in
                     ['reference_synthetic_type_ids.slg', 'reference_type_ids.slg',
                      'type_name_policy.slg', 'generated/type_name_policy.slg']]]
        fixture = probe / 'registration.stdout.txt'
        extra = [fixture]
        build_seconds, run_seconds, total = 60, 10, 8
    else:
        if args.source_manifest is None:
            parser.error('capture requires --source-manifest: historical source set is no longer complete')
        manifest = args.source_manifest.resolve(strict=True)
        sources = [ROOT / line.strip() for line in manifest.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
        fixture = ROOT / 'scripts/probes/codegen-registered-universe/input.slg'
        extra = [manifest, fixture]
        build_seconds, run_seconds, total = 180, 15, 1
    paths = [Path(__file__).resolve(), compiler, managed_path, *sources, *extra,
             *sorted((ROOT / 'stdlib').rglob('*.slg')),
             ROOT / '.tools/llvm-22.1.8/bin/clang.exe',
             *[ROOT / 'scripts' / name for name in
               ['verification_execution.py', 'verification_contract_lease.py',
                'verification_fingerprints.py', 'completed_artifact_plan.py',
                'verification_focused_proof.py', 'verification_observations.py']]]
    if compiler.with_suffix('.dll').is_file():
        paths += managed_runtime_inputs(compiler)
    if paired_path:
        paths.append(paired_path)
    pins = {str(path.resolve()): sha(path) for path in paths}
    initialize_output(ROOT, output, reusable_directories=args.reusable_directory)
    output.mkdir(parents=True, exist_ok=False)
    result = dict(schemaVersion=1, status='running', completed=0, total=total,
                  probe=args.probe, inputHashes=pins, cases=[], claimsGoalComplete=False,
                  scope='Original BitSet source controls; no phase completion credit')
    with VerificationContractLease(list(map(Path, pins))):
        execution = VerificationExecution(ROOT, output, result,
            lambda: all(Path(path).is_file() and sha(path) == value for path, value in pins.items()), sha)
        error = None
        try:
            exe = output / (args.probe + '.exe')
            done = execution.run([str(compiler), 'build', *map(str, sources), '-o', str(exe),
                '--target', 'windows-x64', '-O1', '--jobs', '4', '--llvm', str(ROOT / '.tools/llvm-22.1.8')],
                output / (args.probe + '.build'), timeout=build_seconds)
            assert done.returncode == 0 and not done.stderr, (done.stdout[-3000:], done.stderr)
            done = execution.run([str(exe), *([str(fixture)] if args.probe == 'capture' else [])],
                output / (args.probe + '.run'), timeout=run_seconds)
            assert done.returncode == 0 and not done.stderr, (done.stdout, done.stderr)
            if args.probe == 'registration':
                expected = fixture.read_text(encoding='utf-8-sig').replace('\r\n', '\n')
                assert done.stdout == expected, (done.stdout, expected)
                lines = done.stdout.splitlines()
                assert len(lines) == 8
                result['cases'] = [dict(id=line.split(':')[0], passed=True, observed=line) for line in lines]
            else:
                assert 'bitset-capture:8\n' in done.stdout and 'record:struct:' in done.stdout, done.stdout
                result['cases'] = [dict(id='bitset-capture-positive-and-rejection-controls',
                    passed=True, controls=8, observedStdout=done.stdout)]
            if paired:
                assert done.stdout == paired['stdout'], 'BITSET_PAIRED_SOURCE_OUTPUT_DIFFERS'
            result.update(status='passed', completed=total, stdout=done.stdout, executableSha256=sha(exe))
        except BaseException as caught:
            error = caught
        finally:
            execution.finalize(error, cleanup=False)
    if error:
        raise error
    print(json.dumps({key: result[key] for key in
                     ['status', 'completed', 'total', 'inputsStable', 'processesStopped']}))


if __name__ == '__main__':
    main()
