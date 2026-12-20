"""Check block argument lifetimes in the unoptimized LLVM emitted by either compiler."""

import argparse
from pathlib import Path
import re

# Ordered allocation sizes per loop in these linear probes. The empty slice
# in boundaries has no stack allocation. Function-local names can repeat.
CASES = {
    "partition-point-boundaries": {"sollang_start": (0, 4, 4, 16, 16, 24)},
    "partition-point-fixed-readonly-lifetime": {"sollang_start": (16,)},
    "partition-point-noncopyable": {"sollang_start": (24,)},
    "partition-point-scope-unit": {"sollang_fn_named": (24,), "sollang_start": (12,)},
    "partition-point-flow": {"sollang_fn_report": (16,), "sollang_start": (12,)},
}

FUNCTION = re.compile(r"^define [^\n]*?@(\w+)\([^\n]*\{(.*?)^\}", re.M | re.S)
LIFETIME = re.compile(
    r"call void @llvm\.lifetime\.(start|end)\.p0\(i64 (\d+), ptr (%stack_slot\d+)\)"
)
LOOP = re.compile(
    r"^(?:bb_while_condition\d+|while\d+_header):\n"
    r"[^:]*?br i1 [^\n]*?, label %(?:bb_while_body\d+|while\d+_body), "
    r"label %(?P<exit>bb_while_end\d+|while\d+_exit)\n"
    r".*?^(?P=exit):",
    re.M | re.S,
)


def check(case: str, ir: str) -> None:
    expected = CASES[case]
    seen = set()
    for function in FUNCTION.finditer(ir):
        name, body = function.groups()
        if name == "main":  # Linux entry point
            name = "sollang_start"
        if name not in expected:
            continue
        if name in seen:
            raise ValueError(f"duplicate function {name}")
        seen.add(name)
        sizes = expected[name]
        loops = list(LOOP.finditer(body))
        events = list(LIFETIME.finditer(body))
        if len(loops) != len(sizes):
            raise ValueError(f"{name}: expected {len(sizes)} complete loops, got {len(loops)}")
        expected_markers = 2 * sum(size > 0 for size in sizes)
        if len(events) != body.count("call void @llvm.lifetime.") or len(events) != expected_markers:
            raise ValueError(f"{name}: unmatched or missing stack lifetime markers")
        pairs = iter(events)
        previous = 0
        for number, (loop, size) in enumerate(zip(loops, sizes, strict=True), 1):
            if not size:
                previous = loop.end()
                continue
            start, end = next(pairs), next(pairs)
            if start.groups()[:2] != ("start", str(size)) or end.groups() != ("end", *start.groups()[1:]):
                raise ValueError(f"{name} loop {number}: lifetime size or slot mismatch")
            if not previous < start.start() < loop.start() < loop.end() < end.start():
                raise ValueError(f"{name} loop {number}: lifetime must enclose the entire loop")
            if case == "partition-point-fixed-readonly-lifetime":
                later = body[loop.end():end.start()]
                if not re.search(r"getelementptr [^\n]*i64 %\w+", later) or "load i32" not in later:
                    raise ValueError(f"{name}: fixed array must remain live for the subsequent read")
            previous = end.end()
    if seen != expected.keys():
        raise ValueError(f"missing functions {sorted(expected.keys() - seen)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("llvm", type=Path)
    args = parser.parse_args()
    try:
        check(args.case, args.llvm.read_text(encoding="utf-8"))
    except ValueError as error:
        parser.error(f"{args.case}: {error}")
    print(f"{args.case}: PASS complete block lifetimes")


if __name__ == "__main__":
    main()
