"""Run the original BitSet registration/universe contracts on a chosen compiler."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))

from completed_artifact_plan import cleanup_output, initialize_output
from verification_contract_lease import VerificationContractLease
from verification_execution import VerificationExecution
from verification_fingerprints import managed_runtime_inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reusable-directory', type=Path, action='append', required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    output = args.output.resolve()
    probe = Path(__file__).resolve().parent
    paths = [Path(__file__).resolve(), compiler, *managed_runtime_inputs(compiler),
             probe / 'Program.cs', probe / 'CacheBitSet.csproj',
             ROOT / 'Directory.Build.props', ROOT / 'global.json',
             ROOT / 'src/Sollang.Compiler/Semantics/BoundProgram.cs',
             ROOT / 'src/Sollang.Compiler/Cli/IncrementalCodegenCache.cs',
             ROOT / 'src/Sollang.Compiler/Shared/Policies/CodegenCacheKeyPolicy.cs',
             ROOT / 'scripts/verification_execution.py',
             ROOT / 'scripts/verification_contract_lease.py',
             ROOT / 'scripts/verification_fingerprints.py',
             ROOT / 'scripts/completed_artifact_plan.py']
    sha = lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()
    pins = {str(path.resolve()): sha(path) for path in paths}
    initialize_output(ROOT, output, reusable_directories=args.reusable_directory)
    output.mkdir(parents=True, exist_ok=False)
    result = dict(schemaVersion=1, status='running', completed=0, total=13,
                  inputHashes=pins, cases=[], claimsGoalComplete=False,
                  scope='Original registration8 and production universe5; no Native or phase credit')
    with VerificationContractLease(list(map(Path, pins))):
        execution = VerificationExecution(ROOT, output, result,
            lambda: all(Path(path).is_file() and sha(path) == value
                        for path, value in pins.items()), sha)
        error = None
        try:
            done = execution.run(['dotnet', 'build', str(probe / 'CacheBitSet.csproj'),
                '-c', 'Release', '-o', str(output / 'probe'), '--artifacts-path',
                str(output / 'dotnet-artifacts'), '--disable-build-servers',
                '-p:UseSharedCompilation=false', '-nodeReuse:false', '--nologo'],
                output / 'harness.build', timeout=60)
            assert done.returncode == 0 and not done.stderr, (done.stdout, done.stderr)
            for mode in ['registration', 'universe']:
                done = execution.run(['dotnet', str(output / 'probe/CacheBitSet.dll'),
                    str(compiler.with_suffix('.dll')),
                    *([mode] if mode == 'registration' else [])],
                    output / (mode + '.run'), timeout=10)
                assert done.returncode == 0 and not done.stderr, (done.stdout, done.stderr)
                rows = [json.loads(line) for line in done.stdout.splitlines()]
                if mode == 'registration':
                    assert len(rows) == 8
                    assert [row['relative'] for row in rows[:6]] == [0, 1, 0, 2, 2, 3]
                    assert rows[6:] == [dict(kind='invalid', bitCount=0, rejected=True),
                                        dict(kind='invalid', bitCount=-1, rejected=True)]
                else:
                    assert [row['bitCount'] for row in rows] == [1, 64, 65, 130, 2147483647]
                    assert all(row['baseline'] == row['observed']
                               and row['standaloneRecord'] is False for row in rows)
                result['cases'] += [dict(id=mode + '-' + str(index), passed=True, **row)
                                    for index, row in enumerate(rows)]
                result['completed'] += len(rows)
                execution.save()
            result['status'] = 'passed'
        except BaseException as caught:
            error = caught
        finally:
            execution.finalize(error, cleanup=False)
    if error:
        raise error
    cleanup_output(ROOT, output, execute=True, reusable_directories=args.reusable_directory)
    print(json.dumps({key: result[key] for key in
                     ['status', 'completed', 'total', 'inputsStable', 'processesStopped']}))


if __name__ == '__main__':
    main()
