"""Run the original native registry observations against a current C# graph."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import time

from completed_artifact_plan import initialize_output
from verification_contract_lease import VerificationContractLease
from verification_execution import VerificationExecution

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def require(condition, failure):
    if not condition:
        raise ValueError(failure)


def admit_proof(path):
    record = json.loads(Path(path).read_bytes())
    require(record.get('status') == 'passed' and record.get('completed') == 1
            and record.get('total') == 1 and record.get('inputsStable') is True
            and record.get('processesStopped') is True
            and len(record.get('cases', [])) == 1
            and record['cases'][0].get('passed') is True, 'REGISTRY_PROOF_INCOMPLETE')
    require(record.get('processes') and all(
        type(p.get('exit')) is int and p.get('shutdownConfirmed') is True
        for p in record['processes']), 'REGISTRY_PROCESS_NOT_CLOSED')
    pins = record.get('inputHashes', {})
    require(pins and all(Path(p).is_file() and sha(p) == digest
                         for p, digest in pins.items()), 'REGISTRY_INPUT_DRIFT')
    return record


def validate_selection(text):
    for prefix, fields in (('registry:', 4), ('declarations:', 2), ('used:', 2)):
        rows = [line.split(':') for line in text.splitlines() if line.startswith(prefix)]
        require(len(rows) == 1 and len(rows[0]) == fields
                and all(value.isdecimal() for value in rows[0][1:])
                and int(rows[0][1]) > 0, 'REGISTRY_SELECTION_CAPTURE_INVALID')


def observation_modes(selection):
    modes = (('universe', 'universe-windows'), ('selection', 'registry-windows'))
    require(selection in ('both', 'universe', 'selection'), 'REGISTRY_OBSERVATION_MODE_INVALID')
    return tuple(row for row in modes if selection == 'both' or row[0] == selection)


def validate_fixture(root, fixture, managed, producer):
    fixture = fixture.resolve()
    require(fixture.is_relative_to(root.resolve()) and fixture.suffix == '.slg'
            and fixture.is_file(), 'REGISTRY_FIXTURE_INVALID')
    require(all(record['inputHashes'].get(str(fixture)) == sha(fixture)
                for record in (managed, producer)), 'REGISTRY_FIXTURE_MISMATCH')
    require(any(process.get('command', [])[-2:] ==
                [str(fixture.parent), 'registered-type-universe-named-vectors']
                for process in managed['processes']), 'REGISTRY_MANAGED_FIXTURE_COMMAND_MISMATCH')
    return fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--managed-result', type=Path, required=True)
    parser.add_argument('--emitter-result', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--fixture', type=Path,
                        default=ROOT / 'scripts/probes/codegen-prepared-registry/input.slg')
    parser.add_argument('--observations', choices=('both', 'universe', 'selection'), default='both')
    parser.add_argument('--reusable-directory', type=Path, action='append', required=True)
    args = parser.parse_args()
    managed_path, emitter_path = args.managed_result.resolve(), args.emitter_result.resolve()
    managed, producer = admit_proof(managed_path), admit_proof(emitter_path)
    require(producer['inputHashes'].get(str(managed_path)) == sha(managed_path),
            'REGISTRY_MANAGED_FIRST_LINK_MISSING')
    emitter = Path(producer['product'])
    require(emitter.is_file() and sha(emitter) == producer['productSha256'],
            'REGISTRY_EMITTER_CHANGED')
    fixture = validate_fixture(ROOT, args.fixture, managed, producer)
    modes = observation_modes(args.observations)
    comparator = ROOT / 'scripts/verify-codegen-type-universe.py'
    spec = importlib.util.spec_from_file_location('registry_comparator', comparator)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    observation = managed['cases'][0]['observation']
    expected_count = sum(len(rows) for rows in observation['records'].values())
    require(expected_count > 0, 'REGISTRY_EMPTY_MANAGED_GRAPH')
    pins = {**managed['inputHashes'], **producer['inputHashes']}
    for path in (managed_path, emitter_path, emitter, Path(__file__).resolve(),
                 comparator, ROOT / 'scripts/verification_execution.py'):
        pins[str(path)] = sha(path)
    stable = lambda: all(Path(p).is_file() and sha(p) == digest for p, digest in pins.items())
    output = args.output.resolve()
    require(not output.exists(), 'REGISTRY_OUTPUT_ALREADY_EXISTS')
    initialize_output(ROOT, output, reusable_directories=args.reusable_directory)
    output.mkdir()
    budget = 180 * len(modes)
    result = dict(schemaVersion=1, status='running', completed=0, total=len(modes), cases=[],
                  inputHashes=pins, maximumCaseSeconds=180, maximumAggregateSeconds=budget,
                  fixture=str(fixture), observations=args.observations,
                  retryCount=0, expectedDefinitions=expected_count, claimsGoalComplete=False,
                  scope='Original full registered graph and scratch/root/invalid/unresolved controls')
    started, error = time.monotonic(), None
    with VerificationContractLease(list(map(Path, pins))):
        execution = VerificationExecution(ROOT, output, result, stable, sha)
        try:
            for name, mode in modes:
                row = dict(id=name, passed=False)
                result['cases'].append(row)
                remaining = min(180, budget - (time.monotonic() - started))
                require(remaining > 0, 'REGISTRY_AGGREGATE_BUDGET_EXHAUSTED')
                done = execution.run([str(emitter), mode, str(ROOT / 'stdlib'),
                                      'unused-cache', 'unused-staged', str(fixture)],
                                     output / name, timeout=remaining)
                require(done.returncode == 0 and not (output / (name + '.stderr')).read_bytes(),
                        'REGISTRY_OBSERVATION_FAILED:' + name)
                text = (output / (name + '.stdout')).read_bytes().decode('utf-8')
                if name == 'universe':
                    comparison = module.compare_registered_universe(observation, text)
                    result['registeredComparison'] = comparison
                    require(comparison['equal'] and comparison['managedTotal'] ==
                            comparison['nativeTotal'] == expected_count, 'REGISTRY_GRAPH_MISMATCH')
                else:
                    validate_selection(text)
                row.update(passed=True, status='passed', expectedExit=0, exit=done.returncode)
                result['completed'] += 1
                execution.save()
            result['status'] = 'passed'
        except BaseException as caught:
            error = caught
        finally:
            execution.finalize(error, cleanup=False)
    if error:
        raise error
    print(json.dumps({key: result[key] for key in
                      ('status', 'completed', 'total', 'inputsStable', 'processesStopped')}))


if __name__ == '__main__':
    main()
