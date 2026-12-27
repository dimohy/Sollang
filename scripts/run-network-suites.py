"""Builds the network programs of scripts/probes with one compiler, runs them on one target and records the results.

usage: python scripts/run-network-suites.py COMPILER windows|linux|linux-asan [NAME ...] [--jobs N] [--fresh] [--list]

COMPILER is Sollang.Compiler.exe (C#) or a self-hosted compiler. NAME is a suite such as https-server, the folder of a
probe such as http2-core, or a pattern such as "tls-*"; without a name everything runs. The script runs on Windows,
Linux programs run in WSL, and linux-asan builds them with the address and leak checks of gcc.

The record is a JSON file below artifacts, which holds for each name the compiler, the hashes of all files that the
result depends on, the peers, the commands and what passed, failed and was skipped. Another call reuses a result that
passed with the same inputs and runs what is missing, has failed or has changed; so it also goes on after an
interruption. A repetition never replaces a failure: all attempts with the same inputs stay in the record.

Exit code: 0 all passed, 1 something failed or was not run, 3 something passed only after a failure with the same inputs.

The suites look for openssl, node, curl, dotnet and a browser. PEER_OPENSSL, PEER_BROWSER and PEER_WSL name other ones
than the usual, and PYTHONPATH a folder with the Python packages h2 and hpack, also for WSL.
"""
import argparse, contextlib, ctypes, datetime, fnmatch, functools, hashlib, json, msvcrt, os, pathlib, re, shutil, subprocess, sys
import threading, time
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROBES, LIBRARY = ROOT / "scripts/probes", ROOT / "stdlib"
DISTRIBUTION = os.environ.get("PEER_WSL", "Ubuntu")


class Suite(NamedTuple):
    """A run.py. `programs` are sources without their ending, {0} in `arguments` is the build of the first one, and
    `shares` are the other suites whose scripts it imports. One with `starts_wsl` runs on Windows for every target."""
    programs: tuple
    arguments: tuple
    shares: tuple = ()
    starts_wsl: bool = False
    documents: tuple = ()


WORKERS = ("--workers", "4")
SUITES = {
    "tls-server": Suite(("tls-server/server", "tls-stream-client/client"), ("{0}", "{openssl}", "{1}")),
    "tls-stream-client": Suite(("tls-stream-client/client",), ("{0}", "{openssl}")),
    "https-server": Suite(("https-server/server", "https-client/client"), ("{0}", "{1}"), ("tls-server",)),
    "https-client": Suite(("https-client/client",), ("{0}",), ("http-client-peer", "tls-stream-client")),
    "http-server": Suite(("http-server/server",), ("{0}",), ("http-chunk-octets",)),
    "http-client-peer": Suite(("http-client-peer/client",), ("{0}",)),
    # Without the second and the third program it skips the clients of the library.
    "https-negotiation": Suite(("https-negotiation/server", "https-client/client", "http2-peer/peer"), ("{0}", "{1}", "{2}", *WORKERS),
                               ("http2-peer", "tls-server"), documents=("docs/SPEC.md",)),
    "http2-peer": Suite(("http2-peer/peer",), ("{0}", *WORKERS), ("tls-server",)),
    "quic-server": Suite(("quic-server/server",), ("{0}", *WORKERS), starts_wsl=True),
    "quic-client": Suite(("quic-client/peer", "quic-server/server"), ("{0}", "--server", "{1}", *WORKERS), ("quic-server",), True),
    "http3-server": Suite(("http3-server/server",), ("{0}", "--without", "table", *WORKERS), ("quic-server",), True),
    "http3-client": Suite(("http3-client/client", "http3-server/server"), ("{0}", "--server", "{1}", *WORKERS),
                          ("http3-server", "quic-client", "quic-server"), True),
}
# Probes: every X.slg in these folders beside an X.stdout.txt, which is what the program has to print.
FOLDERS = ("http*-*", "quic-*", "tls-*", "tcp-*", "crypto-*", "p256-signing", "short-socket-waits", "socket-settings", "time-http-date")
LINUX_ONLY = ("tcp-connect-within/timeout-linux",)
ELSEWHERE = {"crypto-constant-time": "its run.py checks LLVM text with clang",
             "socket-completion": "scripts/verify-socket-completion-focused.ps1 runs it",
             "portable-memory-io": "scripts/verify-portable-socket-completion-submission.ps1 runs its socket programs"}
# The cases that a run.py leaves out without a word, by what they need.
UNSAID = {
    "tls-server": {"openssl with ech": ["openssl encrypted hello", "openssl encrypted hello and a retry"], "node": ["node"]},
    "https-server": {"node": ["node keep-alive"], "curl": ["curl"]},
    # Windows drops what it has received when the reset arrives that a closed socket sends.
    "https-client": {"Linux": ["/refuse-cut 8388608"]},
    "http-client-peer": {"Linux": ["/refuse-cut 8388608, pool with deadline", "/refuse-cut 8388608, client with deadline"]},
    "quic-client": {"a client whose library allows 100 packets for a key (--limited)": [
        "limited: the client updates its keys in time", "limited: no packet under the key was acknowledged", "limited: the handshake was never confirmed"]},
}


def linux_path(path):
    path = pathlib.Path(path).resolve()
    return f"/mnt/{path.drive[0].lower()}{path.as_posix()[2:]}"


def wsl(*words):
    return ["wsl.exe", "-d", DISTRIBUTION, "--exec", *map(str, words)]


def execute(command, seconds, folder=ROOT, env=None, apart=False):
    """The exit code, or None when the time is over, and the output. `apart` leaves the error output out of the first text."""
    process = subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE if apart else subprocess.STDOUT)
    try:
        output, errors = process.communicate(timeout=seconds)
        code = process.returncode
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
        (output, errors), code = process.communicate(), None
    return code, *(text.decode("utf-8", "replace").replace("\r\n", "\n") for text in (output, errors or b""))


@functools.cache
def is_awake():
    """Whether WSL answers. It sleeps when nobody uses it, and its first answer can take long."""
    return any(execute(wsl("hostname", "-I"), 120)[1].strip() for _ in range(3))


@functools.cache
def peers(linux):
    """What the suites find on this side, with its version; an empty text stands for what is missing."""
    ask = lambda *words: execute(wsl(*words) if linux else words, 60, apart=True)
    found = {"Linux": "yes" if linux else "", "browser": "" if linux else os.environ.get("PEER_BROWSER", "the usual place")}
    for name, word in (("openssl", "version"), ("node", "--version"), ("curl", "--version"), ("dotnet", "--list-sdks")):
        named = os.environ.get("PEER_OPENSSL") if name == "openssl" and not linux else None
        path = ask("sh", "-c", f"command -v {name}")[1].strip() if linux else named or shutil.which(name) or ""
        lines = ask(path, word)[1].strip().splitlines() if path else []
        line = lines[-1 if name == "dotnet" else 0] if lines else "no answer"
        found[name] = path and f"{path}: {line}{' with HTTP/2' if any(' HTTP2 ' in line for line in lines) else ''}"
        if name == "openssl":
            found["openssl with ech"] = "yes" if path and ask(path, "ech", "-help")[0] == 0 else ""
    packages = "import importlib.metadata as m; print(*(f'{d.name} {d.version}' for n in ('cryptography', 'h2', 'hpack') for d in m.distributions(name=n)))"
    python = ["env", f"PYTHONPATH={python_path()}", "python3"] if linux else [sys.executable]
    found["Python packages"] = ask(*python, "-c", packages)[1].strip()
    return found


def python_path():
    return ":".join(linux_path(path) for path in os.environ.get("PYTHONPATH", "").split(os.pathsep) if path)


# What a result depends on

@functools.cache
def modules():
    """The files of each library module. Its name is the namespace, because some modules have a second file below sys."""
    found = {}
    for path in sorted(LIBRARY.rglob("*.slg")):
        found.setdefault(re.search(r"^namespace ([\w.]+)", path.read_text("utf-8"), re.M)[1], []).append(path)
    return found


def sources(program):
    """The program, the library modules that it names itself or through others, and the runtime, which needs no import."""
    waiting, files = [PROBES / f"{program}.slg", *(LIBRARY / "sys").rglob("*.slg")], set()
    while waiting:
        path = waiting.pop()
        if path not in files:
            files.add(path)
            for name in set(re.findall(r"\b(?:std|sys)(?:\.\w+)+", path.read_text("utf-8"))):
                while name and name not in modules():
                    name = name.rpartition(".")[0]
                waiting += modules().get(name, [])
    return files


def hashes(files):
    return {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(files)}


def inputs(name):
    if name not in SUITES:
        return hashes({PROBES / f"{name}.stdout.txt"} | sources(name))
    suite = SUITES[name]
    scripts = {path for folder in (name, *suite.shares) for path in (PROBES / folder).iterdir() if path.suffix in (".py", ".cs", ".cjs", ".mjs")}
    return hashes(scripts.union({ROOT / path for path in suite.documents}, *map(sources, suite.programs)))


# Building and running

class NotRun(Exception):
    """Why nothing was started."""


class NotBuilt(Exception):
    """What a compiler or a tool said."""


def wait_for_calm():
    """Waits until the processors of the whole machine have room, so that this run neither slows others nor fails by them."""
    def times():
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        ctypes.windll.kernel32.GetSystemTimes(*map(ctypes.byref, (idle, kernel, user)))
        return idle.value, kernel.value + user.value  # The kernel time contains the idle time.
    end, is_told = time.monotonic() + options.patience * 60, False
    while True:
        before = times()
        time.sleep(4)
        idle, total = (new - old for new, old in zip(times(), before))
        load = 100 - 100 * idle / total
        if load <= options.max_load:
            return
        if time.monotonic() > end:
            raise NotRun(f"the machine had no room for {options.patience} minutes, last {load:.0f} %")
        if not is_told:
            sys.stdout.write(f"waiting    the machine is at {load:.0f} %\n")
            is_told = True
        time.sleep(20)


BUILT, LOCKS, SERIAL = {}, {}, threading.Lock()


def placed(program):
    """The path below the repository for the build of a program from its present sources."""
    state = hashlib.sha256(json.dumps(hashes(sources(program))).encode()).hexdigest()[:8]
    return f"{BUILDS.relative_to(ROOT).as_posix()}/{program.replace('/', '-')}-{state}/{program.split('/')[1]}{'.exe' if options.target == 'windows' else ''}"


def build_command(program, place):
    target = "windows-x64" if options.target == "windows" else "linux-x64"
    return [COMPILER["path"], "build", f"scripts/probes/{program}.slg", "-o", place, "--target", target, "--llvm", options.llvm, "--jobs", "4",
            *(["-O0", "--keep-temps"] if ASAN else ["-O1"]), *(["--stdlib", "stdlib"] if COMPILER["kind"] == "SLG" else [])]


def build(program, place):
    path = ROOT / place
    with LOCKS.setdefault(program, threading.Lock()):
        if path not in BUILT:
            wait_for_calm()
            path.parent.mkdir(parents=True)
            code, output, _ = execute(build_command(program, place), 900)
            lines = [line for line in output.splitlines() if line.strip() and not line.startswith("[")]
            BUILT[path] = "" if code == 0 and path.exists() else f"{program}.slg does not build, exit code {code}: " + " | ".join(lines[-6:])
            if ASAN and not BUILT[path]:
                BUILT[path] = add_checks(path)
            for item in path.parent.iterdir():
                if item != path:
                    shutil.rmtree(item) if item.is_dir() else item.unlink()
        if BUILT[path]:
            raise NotBuilt(BUILT[path])


def add_checks(path):
    """Marks every function in the LLVM text of a build for the address sanitizer and links it anew in WSL with the
    library of gcc. Returns what went wrong."""
    text = "".join(file.read_text("utf-8") for file in path.parent.glob("*.ll"))
    if not text:
        return f"{path.stem}: the compiler has left no LLVM text"
    text, count = re.subn(r"^(define [^\n]*?)( personality [^\n]*)?( \{)$", r"\1 sanitize_address\2\3", text, flags=re.M)
    marked, checked, code = (path.with_name(f"checked.{ending}") for ending in ("ll", "bc", "o"))
    marked.write_text(text, "utf-8", newline="\n")
    tools = pathlib.Path(options.llvm) / "bin"
    for command in ([tools / "opt.exe", "-passes=asan", marked, "-o", checked],
                    [tools / "llc.exe", "-O0", "-filetype=obj", "--frame-pointer=all", "-relocation-model=pic", checked, "-o", code],
                    wsl("env", f"TMPDIR={linux_path(TEMPORARY)}", "gcc", linux_path(code), "-fsanitize=address", "-ldl", "-lm", "-lpthread", "-o", linux_path(path))):
        result, output, _ = execute(command, 600)
        if result != 0 or not count or not path.exists():
            return f"{path.stem}: {pathlib.Path(command[0]).name} failed for the address sanitizer: {output[-600:]}"
    return ""


def run_command(name, places):
    linux = options.target != "windows"
    limited = ["timeout", "-k", "5", options.seconds, "env", *([f"ASAN_OPTIONS={CHECKS}"] if ASAN else [])]
    if name not in SUITES:
        return wsl(*limited, linux_path(ROOT / places[0])) if linux else [str(ROOT / places[0])]
    suite = SUITES[name]
    openssl = peers(linux and not suite.starts_wsl)["openssl"].partition(": ")[0]
    words = [word.format(*places, openssl=openssl) for word in suite.arguments] + (["--only", options.only] if options.only else [])
    script = ["-X", "utf8", "-B", f"scripts/probes/{name}/run.py", *words]
    if suite.starts_wsl or not linux:
        return [sys.executable, *script]
    return wsl(*limited, f"TMPDIR={linux_path(TEMPORARY)}", f"PYTHONPATH={python_path()}", "python3", *script)


def listed(name, *words):
    """The names of the cases that a run.py has with these arguments. It needs to know --list."""
    return execute([sys.executable, "-X", "utf8", "-B", f"scripts/probes/{name}/run.py", *words, "--list"], 60, apart=True)[1].splitlines()


def attempt(name, command, log):
    """Runs a suite or a probe once."""
    # The log shows each case as soon as it has ended. WSLENV hands variables on to the programs in WSL, also to those of a suite on Windows.
    env = os.environ | {"TEMP": str(TEMPORARY), "TMP": str(TEMPORARY), "PYTHONUNBUFFERED": "1", "VERBOSE": "1", "WSLENV": "PYTHONUNBUFFERED:VERBOSE"}
    if ASAN:
        env |= {"ASAN_OPTIONS": CHECKS, "WSLENV": env["WSLENV"] + ":ASAN_OPTIONS"}
    at, began = datetime.datetime.now().astimezone().isoformat(timespec="seconds"), time.monotonic()
    code, output, errors = execute(command, options.seconds + 30, TEMPORARY if name not in SUITES else ROOT, env, name not in SUITES)
    result = {"state": "passed", "at": at, "seconds": round(time.monotonic() - began, 1), "exitCode": code, "passed": 0, "failed": [], "skipped": []}
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(output + errors, "utf-8", newline="\n")
    if name in SUITES:
        counted = re.findall(r"^(\d+)/(\d+) passed", output, re.M)[-1:]
        result["failed"] = [line[5:].strip()[:500] for line in output.splitlines() if line.startswith("FAIL ")]
        # These suites count a skipped case as passed.
        said = [line[5:] for line in output.splitlines() if line.startswith("SKIP ")]
        here, unsaid = peers(options.target != "windows" and not SUITES[name].starts_wsl), dict(UNSAID.get(name, {}))
        if "--without" in SUITES[name].arguments:
            unsaid["a server with a dynamic table for QPACK"] = [case for case in listed(name) if case.startswith("table:")]
        result["skipped"] = said + [f"{case}: needs {needed}" for needed, cases in unsaid.items() if not here.get(needed) for case in cases if options.only in case]
        result["passed"] = int(counted[0][0]) - len(said) if counted else 0
        good = code == 0 and counted and counted[0][0] == counted[0][1] and result["passed"] > 0
        if code in (None, 124):
            ended = re.findall(r"^(PASS|FAIL|SKIP|ok|known)\s+(?:[\d.]+ s  )?(.*)", output, re.M)
            words = command[command.index(f"scripts/probes/{name}/run.py") + 1:]
            has_ended = lambda case: any(re.match(re.escape(case) + r"(\s+[\d.]+ ?s\b.*|:.*|\s*)$", line) for _, line in ended)
            waiting = [case for case in listed(name, *words) if not has_ended(case)] if "--workers" in words else []
            result["passed"] = sum(word in ("PASS", "ok") for word, _ in ended)
            result["failed"] += [f"stopped after {options.seconds} s, {len(waiting) or 'an unknown number of'} cases had not ended",
                                 *(f"had not ended: {case}" for case in waiting)]
    else:
        wanted = (PROBES / f"{name}.stdout.txt").read_text("utf-8")
        good = code == 0 and output == wanted
        result["passed"] = int(good)
        if output != wanted:
            pairs = enumerate(zip(output.splitlines() + ["(end)"], wanted.splitlines() + ["(end)"]), 1)
            result["failed"] = [next((f"line {at}: {found[:200]!r} instead of {right[:200]!r}" for at, (found, right) in pairs if found != right), "another line end")]
    if not good:
        result["state"] = "failed"
        result["failed"] = result["failed"] or [f"exit code {code}: " + " | ".join((output + errors).splitlines()[-8:])[-900:]]
    return result


# The record

WRITING = threading.Lock()


def work(name):
    """Runs a suite or a probe unless its result can be reused, and returns the state and a line for the summary."""
    key = f"{name} --only {options.only}" if options.only else name
    try:
        suite = SUITES.get(name)
        if (options.target != "windows" or suite and suite.starts_wsl) and not is_awake():
            raise NotRun("WSL does not answer")
        before = inputs(name)
        programs = suite.programs if suite else (name,)
        places = [placed(program) for program in programs]
        command = run_command(name, places)
        commands = [subprocess.list2cmdline(map(str, words)) for words in (*map(build_command, programs, places), command)]
        entry = {"compiler": COMPILER, "inputs": before, "commands": commands} | ({"peers": peers(options.target != "windows" and not suite.starts_wsl)} if suite else {})
        old = RECORD["suites"].get(key)
        # The time limit does not matter for what has passed.
        same = lambda one: [one["compiler"], one["inputs"], one.get("peers"), [re.sub(r" timeout -k 5 \d+ ", " ", text) for text in one["commands"]]]
        attempts = old["attempts"] if old and same(old) == same(entry) else []
        is_reused = bool(attempts) and attempts[-1]["state"] == "passed" and not options.fresh
        since = [path for path in sorted(before | old["inputs"]) if before.get(path) != old["inputs"].get(path)] if old and not is_reused else []
        if not is_reused:
            try:
                for program, place in zip(programs, places):
                    build(program, place)
                with SERIAL if suite and suite.starts_wsl else contextlib.nullcontext():
                    if suite:
                        wait_for_calm()
                    result = attempt(name, command, LOGS / f"{re.sub('[^a-z0-9-]+', '-', key)}-{len(attempts) + 1}.txt")
            except NotBuilt as reason:
                result = {"state": "failed", "passed": 0, "failed": [str(reason)], "skipped": []}
            if inputs(name) != before:
                result["state"] = "changed"
            attempts = [*attempts, result]
            with WRITING:
                RECORD["suites"][key] = entry | {"attempts": attempts}
                save()
    except NotRun as reason:
        return report("not run", name, str(reason))
    last, failures = attempts[-1], [item for item in attempts[:-1] if item["state"] == "failed"]
    state = "unreliable" if last["state"] == "passed" and failures else last["state"]
    text = f"{last['passed']} passed, {len(last['failed'])} failed, {len(last['skipped'])} skipped, {last.get('seconds', 0):.0f} s{', reused' if is_reused else ''}"
    details = [f"failed: {case}" for case in last["failed"]] + [f"failed before: {case}" for item in failures for case in item["failed"]]
    if since:
        details.append(f"run again, because these files are not the same as before: {', '.join(since[:4])}{f' and {len(since) - 4} more' if len(since) > 4 else ''}")
    if state == "changed":
        details.append("its files changed while it ran, so this result counts for nothing")
    return report(state, name, text, *details, *(f"skipped: {case}" for case in last["skipped"]))


def report(state, name, *lines):
    sys.stdout.write(f"{state:11}{name:38}" + "\n            ".join(lines) + "\n")
    sys.stdout.flush()
    return state, name


def save():
    waiting = options.record.with_suffix(".new")
    waiting.write_text(json.dumps(RECORD, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n")
    waiting.replace(options.record)


def every_name():
    """The suites and probes of the target, and why other programs are not among them."""
    folders = sorted({folder for pattern in FOLDERS for folder in PROBES.glob(pattern) if folder.is_dir()} - {PROBES / name for name in ELSEWHERE})
    unknown = [folder.name for folder in folders if (folder / "run.py").exists() and folder.name not in SUITES]
    assert not unknown, f"SUITES does not say how to call {unknown}"
    probes, absent, built = [], dict(ELSEWHERE), {program for suite in SUITES.values() for program in suite.programs}
    for path in (path for folder in folders for path in sorted(folder.glob("*.slg"))):
        name = f"{path.parent.name}/{path.stem}"
        if not path.with_suffix(".stdout.txt").exists():
            absent |= {} if name in built else {name: "it has no expected output"}
        elif name in LINUX_ONLY and options.target == "windows":
            absent[name] = "it is for Linux only"
        else:
            probes.append(name)
    return [*SUITES, *probes], absent


parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("compiler", type=pathlib.Path)
parser.add_argument("target", choices=("windows", "linux", "linux-asan"))
parser.add_argument("names", nargs="*", metavar="NAME")
parser.add_argument("--jobs", type=int, default=2, help="builds and suites at the same time, 2 by default")
parser.add_argument("--fresh", action="store_true", help="run also what has passed with the same inputs")
parser.add_argument("--only", default="", metavar="TEXT", help="only the cases whose name contains the text, for a suite that knows this option; it has a result of its own")
parser.add_argument("--record", type=pathlib.Path, help="default: artifacts/active/network-suites/<cs or slg>-<target>.json")
parser.add_argument("--llvm", default=str(ROOT / ".tools/llvm-22.1.8"))
parser.add_argument("--seconds", type=int, default=600, help="time limit of one suite, 600 by default")
parser.add_argument("--max-load", type=int, default=85, metavar="PERCENT", help="use of all processors above which nothing is started")
parser.add_argument("--patience", type=int, default=30, metavar="MINUTES", help="how long to wait for that before a name is reported as not run")
parser.add_argument("--keep", action="store_true", help="keep the builds")
parser.add_argument("--list", action="store_true", help="show the names")
options = parser.parse_intermixed_args()

ASAN, CHECKS = options.target == "linux-asan", "detect_leaks=1:quarantine_size_mb=16"
names, absent = every_name()
wanted = lambda name, pattern: fnmatch.fnmatchcase(name, pattern) or fnmatch.fnmatchcase(name.split("/")[0], pattern)
if unknown := [pattern for pattern in options.names if not any(wanted(name, pattern) for name in names)]:
    parser.error(f"nothing here is called {', '.join(unknown)}")
names = [name for name in names if not options.names or any(wanted(name, pattern) for pattern in options.names)]
if options.only and any("--workers" not in SUITES[name].arguments if name in SUITES else True for name in names):
    parser.error("--only goes with " + ", ".join(name for name, suite in SUITES.items() if "--workers" in suite.arguments))
if options.list:
    print(*names, *(f"not here: {name}, {reason}" for name, reason in absent.items()), sep="\n")
    sys.exit()

# The executable of the C# compiler only starts the library beside it.
file = options.compiler.resolve(strict=True)
kind = "C#" if file.with_suffix(".dll").exists() else "SLG"
COMPILER = {"kind": kind, "path": str(file), "sha256": hashlib.sha256((file.with_suffix(".dll") if kind == "C#" else file).read_bytes()).hexdigest()}
options.record = (options.record or ROOT / f"artifacts/active/network-suites/{'cs' if kind == 'C#' else 'slg'}-{options.target}.json").resolve()
if not options.record.is_relative_to(ROOT / "artifacts"):
    parser.error("the record belongs below artifacts")
BUILDS, LOGS = options.record.with_suffix(".builds"), options.record.with_suffix(".logs")
TEMPORARY = BUILDS / "tmp"
options.record.parent.mkdir(parents=True, exist_ok=True)
lock = open(options.record.with_suffix(".lock"), "w")
try:
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
except OSError:
    parser.error(f"another run writes {options.record}")
RECORD = json.loads(options.record.read_text("utf-8")) if options.record.exists() else {"suites": {}}
RECORD |= {"target": options.target, "compiler": COMPILER}
shutil.rmtree(BUILDS, ignore_errors=True)  # An interrupted run leaves it behind.
TEMPORARY.mkdir(parents=True)
began = time.monotonic()
try:
    with ThreadPoolExecutor(options.jobs) as pool:
        states = list(pool.map(work, names))
finally:
    if not options.keep:
        shutil.rmtree(BUILDS, ignore_errors=True)
of = lambda *kinds: [name for state, name in states if state in kinds]
RECORD["lastCall"] = {"arguments": sys.argv[1:], "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "seconds": round(time.monotonic() - began),
                      **{state.replace(" ", ""): of(state) for state in ("passed", "unreliable", "failed", "changed", "not run")}}
save()
lock.close()
options.record.with_suffix(".lock").unlink(missing_ok=True)
print(f"\n{len(of('passed'))} of {len(names)} passed in {time.monotonic() - began:.0f} s: {options.record}")
for state in ("unreliable", "failed", "changed", "not run"):
    if of(state):
        print(f"{state}: {', '.join(of(state))}")
if not options.names:
    print(*(f"not here: {name}, {reason}" for name, reason in absent.items()), sep="\n")
sys.exit(1 if of("failed", "changed", "not run") else 3 if of("unreliable") else 0)
