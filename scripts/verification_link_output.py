"""Validate one compiler link result and its complete ordered progress stream."""
import json
import re


def validate_link_output(stdout, compiler_sha256, optimization, maximum_workers):
    """Validate the linker's actual partition sequence, not its worker ceiling."""
    lines = stdout.strip().splitlines()
    if not lines:
        raise ValueError('SOURCE_LINK_RESULT_INVALID')
    result = json.loads(lines[-1])
    if (not isinstance(result, dict) or result.get('status') != 'passed' or result.get('mode') != 'link'
            or result.get('optimization') != optimization
            or type(result.get('maximumWorkers')) is not int
            or result.get('maximumWorkers') != maximum_workers
            or result.get('compilerAssemblySha256') != compiler_sha256
            or type(result.get('resolvedWorkerLimit')) is not int
            or not 1 <= result['resolvedWorkerLimit'] <= maximum_workers):
        raise ValueError('SOURCE_LINK_RESULT_INVALID')
    progress = lines[:-1]
    for index, line in enumerate(progress, 1):
        match = re.fullmatch(r'\[native ([1-9][0-9]*)/([1-9][0-9]*)\] optimized partition', line)
        if not match or tuple(map(int, match.groups())) != (index, len(progress)):
            raise ValueError('SOURCE_LINK_PARTITION_OUTPUT_INVALID')
    return result
