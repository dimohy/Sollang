"""Runs every case of cases.slg: only case 0 may print a result.

    python run.py <program> [<program> ...]
"""
import subprocess
import sys

STOPPED = {0xC000001D, -4, 132}  # An illegal instruction, on Windows and on Linux.
CASES = 17
INSIDE = "result 45"

failures = 0
for program in sys.argv[1:]:
    for case in range(CASES + 1):
        done = subprocess.run([program, str(case)], capture_output=True, text=True, timeout=30)
        printed = done.stdout.strip()
        # Without optimization Windows can fail to walk the stack after the illegal
        # instruction and then reports an access violation. The message of the managed
        # compiler tells that the check has stopped the program nevertheless.
        stopped = done.returncode in STOPPED or "bounds_fail" in done.stderr
        right = done.returncode == 0 and printed == INSIDE if case == 0 else stopped and not printed
        if not right:
            failures += 1
            print(f"FAIL {program} case {case}: exit code {done.returncode}, printed {printed!r}")
print("failures", failures)
sys.exit(1 if failures else 0)
