"""Instrument an explicit snapshot checkpoint without changing production inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def require(condition, failure):
    if not condition:
        raise ValueError('ASYNC_CLOCK_' + failure)


def function_body(text, symbol):
    pattern = re.compile(r'^define[^\n]*@' + re.escape(symbol)
                         + r'\([^\n]*\)[^\n]*\{\n(.*?)^}', re.M | re.S)
    found = list(pattern.finditer(text))
    require(len(found) == 1, 'FUNCTION_NOT_UNIQUE:' + symbol)
    return found[0]


def instrument_snapshot_clock(text, checkpoint, release_after, base_millis, delay_millis):
    require(all(type(x) is int and x > 0 for x in (release_after, base_millis, delay_millis))
            and base_millis + delay_millis < 2**63 and bool(checkpoint), 'CONTRACT')
    text = text.replace('\r\n', '\n')
    require('matrix_clock_' not in text, 'ALREADY_INSTRUMENTED')
    clock = function_body(text, 'sollang_now_millis')
    require(re.fullmatch(r'entry:\s*(%[-\w.$]+) = call i64 @GetTickCount64\(\)\s*ret i64 \1\s*', clock[1])
            is not None and text.count('call i64 @GetTickCount64()') == 1, 'CLOCK_BODY_CHANGED')
    symbol = 'sollang_fn_$' + checkpoint.encode('utf-8').hex().upper()
    consumer = function_body(text, symbol)
    entry = re.match(r'\s*[-\w.$]+:[ \t]*\n', consumer[1])
    require(entry is not None, 'CHECKPOINT_ENTRY')
    require(not re.match(r'\s*%[-\w.$]+ = phi\b', consumer[1][entry.end():]), 'CHECKPOINT_PHI')
    global_name = '@__matrix_clock_checkpoint_count'
    injected = ('  %matrix_clock_seen = load i64, ptr ' + global_name + ', align 8\n'
                '  %matrix_clock_next = add i64 %matrix_clock_seen, 1\n'
                '  store i64 %matrix_clock_next, ptr ' + global_name + ', align 8\n')
    consumer_body = consumer[1][:entry.end()] + injected + consumer[1][entry.end():]
    clock_body = ('entry:\n  %matrix_clock_phase = load i64, ptr ' + global_name + ', align 8\n'
                  f'  %matrix_clock_released = icmp uge i64 %matrix_clock_phase, {release_after}\n'
                  f'  %matrix_clock_now = select i1 %matrix_clock_released, i64 {base_millis + delay_millis}, i64 {base_millis}\n'
                  '  ret i64 %matrix_clock_now\n')
    edits = [(clock.start(1), clock.end(1), clock_body),
             (consumer.start(1), consumer.end(1), consumer_body)]
    for start,end,replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text + '\n' + global_name + ' = internal global i64 0, align 8\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--checkpoint', required=True)
    parser.add_argument('--release-after', type=int, required=True)
    parser.add_argument('--base-millis', type=int, required=True)
    parser.add_argument('--delay-millis', type=int, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    output = args.output.resolve()
    require(output.is_relative_to(root / 'artifacts') and output.suffix == '.ll'
            and not output.exists(), 'OUTPUT_BOUNDARY')
    source = args.input.resolve()
    original = source.read_bytes()
    transformed = instrument_snapshot_clock(original.decode('utf-8-sig'), args.checkpoint,
        args.release_after, args.base_millis, args.delay_millis)
    from verification_llvm_allocation import allocation_failure_entrypoint
    transformed = allocation_failure_entrypoint(transformed)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(transformed, encoding='utf-8')
    require(source.read_bytes() == original, 'ORIGINAL_INPUT_CHANGED')
    manifest = dict(schemaVersion=1, mode='controlled-clock-additional-test',
        originalInput=str(source), originalSha256=hashlib.sha256(original).hexdigest().upper(),
        outputSha256=hashlib.sha256(output.read_bytes()).hexdigest().upper(),
        checkpoint=args.checkpoint, releaseAfter=args.release_after,
        baseMillis=args.base_millis, delayMillis=args.delay_millis,
        claimsOriginalRealClockPassed=False)
    output.with_suffix('.clock.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps(dict(status='instrumented', mode=manifest['mode'])))
