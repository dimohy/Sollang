"""Runs a probe with the portable kernels instead of the CPU-specific ones.

usage: portable.py <program.ll> <clang> <expected output> [level]

program.ll is the LLVM IR that `sollang build <probe>.slg --target linux-x64
--keep-temps` leaves next to its output. SHA-256, AES and GHASH use special
instructions when the processor has them, so an ordinary run does not reach the
library code. The script makes every kernel selection choose the portable
function, links the program and compares its output with the expected output. The
program runs on Linux, or in WSL when the script runs on Windows.
"""
import os, pathlib, re, shutil, subprocess, sys, tempfile, time

source, clang, expected = pathlib.Path(sys.argv[1]), sys.argv[2], pathlib.Path(sys.argv[3])
level = sys.argv[4] if len(sys.argv) > 4 else "-O1"
kernel = r"(%selected = select i1 %supported, ptr )\S+_x86, ptr (\S+_portable)"
portable, kernels = re.subn(kernel, r"\1\2, ptr \2", source.read_text(encoding="utf-8"))
if not kernels:
    sys.exit("the program has no CPU-specific kernel")
folder = pathlib.Path(tempfile.mkdtemp(prefix="portable-"))
try:
    (folder / "portable.ll").write_text(portable, encoding="utf-8", newline="\n")
    command = [clang, "-target", "x86_64-unknown-linux-gnu", level, "-Wno-override-module", "-c", "portable.ll", "-o", "portable.o"]
    subprocess.run(command, cwd=folder, check=True)
    (folder / "run.sh").write_text("cc -no-pie portable.o -o portable -ldl -lm -lpthread && ./portable\n", encoding="utf-8", newline="\n")
    command = (["wsl", "--"] if os.name == "nt" else []) + ["bash", "run.sh"]
    result = subprocess.run(command, cwd=folder, capture_output=True, text=True, stdin=subprocess.DEVNULL)
finally:
    # WSL holds the folder for a moment after its last program ends.
    for _ in range(50):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            break
        time.sleep(0.1)
actual, wanted = result.stdout.splitlines(), expected.read_text(encoding="utf-8").splitlines()
passed = actual == wanted and result.returncode == 0
different = next((at for at, pair in enumerate(zip(actual + [None], wanted + [None])) if pair[0] != pair[1]), None)
print(f"{'ok  ' if passed else 'FAIL'} {source.name} {level}: {kernels} kernels replaced, {len(actual)} of {len(wanted)} lines")
if not passed:
    line = "" if different is None else f"line {different + 1}: {(actual + [''])[different]!r}"
    print(f"  exit code {result.returncode} {line} {result.stderr.strip()[-400:]}")
sys.exit(not passed)
