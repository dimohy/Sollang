"""Execute pinned focused commands with static exit authority and original streams."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import time

from completed_artifact_plan import (assert_artifact_path, expected_build_exit, expected_runtime_exit,
                                     initialize_output, runtime_exit_matches)
from verification_execution import VerificationExecution

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = ROOT / 'scripts/contracts/focused-command-plan.json'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def require(condition, failure):
    if not condition:
        raise ValueError(failure)


def validate_plan(path):
    path = Path(path).resolve()
    plan = json.loads(path.read_bytes())
    schema = json.loads(SCHEMA.read_bytes())
    require(plan.get('schemaVersion') == 1 and plan.get('mode') in ('managed', 'paired')
            and bool(plan.get('scope')), 'PLAN_HEADER')
    budget = plan.get('totalBudgetSeconds')
    require(type(budget) in (int, float) and math.isfinite(budget) and budget > 0, 'BUDGET')
    try:
        output = assert_artifact_path(ROOT, Path(plan['output']))
    except ValueError as error:
        raise ValueError(f'OUTPUT_BOUNDARY: {error}') from error
    require(not output.exists() and not output.is_symlink(), 'OUTPUT_BOUNDARY')
    plan['output'] = str(output)
    require(not plan.get('pendingAllocationAudit') and not plan.get('reusableCheckedProducer'),
            'UNSUPPORTED_AUDIT_MODE')
    pins = dict(plan.get('inputHashes', {}))
    require(bool(pins), 'INPUT_DRIFT_EMPTY')
    for name, digest in pins.items():
        source = Path(name)
        require(source.is_absolute() and source.is_file() and sha(source) == digest, 'INPUT_DRIFT:' + name)
    for source in (path, Path(__file__).resolve(), SCHEMA):
        pins[str(source)] = sha(source)
    cases = plan.get('cases', [])
    require(bool(cases) and type(plan.get('total')) is int and plan['total'] == len(cases), 'CASE_COUNT')
    ids = [group['case']['id'] for group in cases]
    require(len(set(ids)) == len(ids) and all(isinstance(i, str) and
            re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', i) for i in ids), 'CASE_IDS')
    record = {'inputHashes': pins}
    for group in cases:
        case, steps = group['case'], group.get('steps', [])
        require(str(Path(case['source'])) in pins, 'SOURCE_NOT_PINNED:' + case['id'])
        require(bool(steps) and steps[0]['kind'] == 'build', 'STEP_ORDER')
        kinds = [step['kind'] for step in steps]
        require(len(set(kinds)) == len(kinds), 'STEP_DUPLICATE')
        authority = expected_build_exit(record, case, default=None)
        require(type(case.get('expectedBuildExit')) is int and authority is not None
                and authority == case['expectedBuildExit'], 'EXIT_AUTHORITY:' + case['id'])
        for step in steps:
            kind = step.get('kind')
            require(kind in schema['stepKinds'] and isinstance(step.get('command'), list)
                    and bool(step['command']) and all(isinstance(a, str) and a for a in step['command'])
                    and type(step.get('expectedExit')) is int, 'STEP')
            expected = authority if kind == 'build' else (
                expected_runtime_exit(record, case) if kind == 'run' else 0)
            require(expected is not None and step['expectedExit'] == expected, 'EXIT_AUTHORITY:' + kind)
            if kind in ('build', 'run'):
                original = Path(step['originalLog'])
                streams = ('stderr',) if kind == 'build' else ('stdout', 'stderr')
                for stream in streams:
                    source = original.with_suffix('.' + stream)
                    require(source.is_file() and str(source) in pins, 'ORIGINAL_STREAM:' + str(source))
        if case.get('requiredDiagnosticStream'):
            require(case['requiredDiagnosticStream'] in ('stdout', 'stderr')
                    and bool(case.get('diagnostic')), 'DIAGNOSTIC_CONTRACT')
    return plan, pins


def execute(path):
    plan, pins = validate_plan(path)
    stable = lambda: all(Path(p).is_file() and sha(p) == h for p, h in pins.items())
    out = Path(plan['output'])
    initialize_output(ROOT, out, reusable_directories=list(map(Path, plan.get('reusableDirectories', []))))
    out.mkdir(exist_ok=False)
    result = dict(schemaVersion=1, mode=plan['mode'], status='running', scope=plan['scope'],
                  completed=0, total=plan['total'], inputHashes=pins, cases=[],
                  maximumCaseSeconds=180, maximumAggregateSeconds=plan['totalBudgetSeconds'],
                  retryCount=0, claimsGoalComplete=False)
    execution = VerificationExecution(ROOT, out, result, stable, sha)
    started, error = time.monotonic(), None
    norm = lambda p: p.read_bytes().replace(b'\r\n', b'\n')
    try:
        for group in plan['cases']:
            case = group['case']
            folder = out / case['id']
            folder.mkdir()
            row = dict(id=case['id'], status='running', passed=False,
                       expectedBuildExit=case['expectedBuildExit'], target=case.get('target'))
            result['cases'].append(row)
            execution.save()
            case_start = time.monotonic()
            for step in group['steps']:
                remaining = min(180 - (time.monotonic() - case_start),
                                plan['totalBudgetSeconds'] - (time.monotonic() - started))
                require(remaining > 0, 'EXECUTION_BUDGET_EXHAUSTED')
                kind, prefix = step['kind'], folder / step['kind']
                done = execution.run(step['command'], prefix, timeout=remaining)
                row[dict(build='buildExit', assemble='llvmAsExit', closure='v004Exit', run='runtimeExit')[kind]] = done.returncode
                require(runtime_exit_matches(done.returncode, step['expectedExit']), 'ACTUAL_EXIT:' + case['id'])
                if kind in ('build', 'run'):
                    original = Path(step['originalLog'])
                    for stream in (('stderr',) if kind == 'build' else ('stdout', 'stderr')):
                        require(norm(prefix.with_suffix('.' + stream)) == norm(original.with_suffix('.' + stream)),
                                'ORIGINAL_STREAM_MISMATCH:' + case['id'] + ':' + stream)
                    if kind == 'run':
                        row['stdoutExact'] = True
                    elif case.get('requiredDiagnosticStream'):
                        require(case['diagnostic'] in prefix.with_suffix('.' + case['requiredDiagnosticStream']).read_text(encoding='utf-8-sig'),
                                'DIAGNOSTIC_STREAM_MISMATCH:' + case['id'])
            if case.get('requireNoLlvm'):
                unexpected = [str(p) for p in folder.rglob('*') if p.suffix.lower() in ('.exe', '.ll', '.bc', '.o', '.obj', '.cgu', '.cgm')]
                row.update(rejectedBeforeLlvm=not unexpected, unexpectedLlvmOutputs=unexpected)
                require(not unexpected, 'UNEXPECTED_LLVM_OUTPUT:' + case['id'])
            row.update(status='passed', passed=True, durationMilliseconds=round((time.monotonic() - case_start) * 1000, 3))
            result['completed'] += 1
            execution.save()
        result['status'] = 'passed'
    except BaseException as caught:
        error = caught
    finally:
        execution.finalize(error, cleanup=False)
    print(json.dumps({k: result.get(k) for k in ('status', 'completed', 'total', 'failure', 'inputsStable', 'processesStopped')}))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.check:
        plan, _ = validate_plan(args.plan)
        print(json.dumps({'status': 'plan-valid', 'total': plan['total']}))
    else:
        raise SystemExit(execute(args.plan))
