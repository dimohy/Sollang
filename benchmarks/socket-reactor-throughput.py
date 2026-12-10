"""Compare socket readiness and completion on a shared loopback workload."""

import argparse
import ctypes
import hashlib
import json
import os
import platform
import queue
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


PAYLOAD_BYTE = 0xA5
MIB = 1024 * 1024
MODES = ("readiness", "completion")
TOTALS = re.compile(r"bytes=(\d+),checksum=(\d+),reads=(\d+),pending=(\d+)")


@dataclass(frozen=True)
class Workload:
    name: str
    total_bytes: int
    chunk_bytes: int
    delay_seconds: float


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest().upper()


def peak_rss_bytes(process):
    if sys.platform.startswith("linux"):
        status = Path(f"/proc/{process.pid}/status").read_text(encoding="utf-8")
        match = re.search(r"(?m)^VmHWM:\s+(\d+) kB$", status)
        if match is None:
            raise RuntimeError("Linux peak RSS counter is missing")
        return int(match[1]) * 1024

    class Counters(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("pageFaults", ctypes.c_uint32)] + [
            (field, ctypes.c_size_t)
            for field in ("peakWorkingSet", "workingSet", "peakPagedPool", "pagedPool",
                          "peakNonPagedPool", "nonPagedPool", "pagefile", "peakPagefile")
        ]

    memory = Counters()
    memory.size = ctypes.sizeof(memory)
    get_memory = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
    get_memory.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_uint32]
    get_memory.restype = ctypes.c_int
    if not get_memory(int(process._handle), ctypes.byref(memory), memory.size):
        raise ctypes.WinError(ctypes.get_last_error())
    return memory.peakWorkingSet


def measure(binary, mode, workload, timeout):
    deadline = time.monotonic() + timeout

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError("sample exceeded its deadline")
        return seconds

    with tempfile.TemporaryFile(mode="w+b") as stderr:
        with subprocess.Popen([str(binary), mode], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=stderr, text=True,
                              encoding="utf-8") as child:
            lines = queue.Queue()

            def drain_output():
                for line in child.stdout:
                    lines.put(line.rstrip("\r\n"))
                lines.put(None)

            reader = threading.Thread(target=drain_output, daemon=True)
            reader.start()

            def read_line():
                line = lines.get(timeout=remaining())
                if line is None:
                    raise RuntimeError("benchmark process closed stdout prematurely")
                return line

            try:
                port = re.fullmatch(r"port=(\d+)", read_line())
                if port is None or not 0 < int(port[1]) <= 65535:
                    raise RuntimeError("benchmark did not publish its loopback port")
                with socket.create_connection(("127.0.0.1", int(port[1])), timeout=remaining()) as peer:
                    if read_line() != "ready":
                        raise RuntimeError("benchmark receiver did not become ready")
                    chunk = bytes([PAYLOAD_BYTE]) * workload.chunk_bytes
                    start = time.perf_counter_ns()
                    for offset in range(0, workload.total_bytes, workload.chunk_bytes):
                        if workload.delay_seconds:
                            time.sleep(workload.delay_seconds)
                        peer.settimeout(remaining())
                        peer.sendall(chunk[:min(workload.chunk_bytes, workload.total_bytes - offset)])
                    peer.shutdown(socket.SHUT_WR)
                    totals = read_line()
                    elapsed_ns = time.perf_counter_ns() - start
                match = TOTALS.fullmatch(totals)
                if match is None:
                    raise RuntimeError(f"invalid benchmark result {totals!r}")
                received, checksum, reads, pending = map(int, match.groups())
                if (received != workload.total_bytes or checksum != received * PAYLOAD_BYTE
                        or reads <= 0 or not 0 <= pending <= reads
                        or (mode == "readiness" and pending != 0)
                        or (mode == "completion" and workload.delay_seconds and pending == 0)):
                    raise RuntimeError(f"incorrect input or missing completion coverage: {totals}")
                peak = peak_rss_bytes(child)
                if peak <= 0:
                    raise RuntimeError("invalid peak memory counter")
                child.stdin.write("1\n")
                child.stdin.flush()
                if child.wait(timeout=remaining()) != 0:
                    raise RuntimeError(f"benchmark exit {child.returncode}")
                reader.join(timeout=remaining())
                if reader.is_alive() or lines.get_nowait() is not None:
                    raise RuntimeError("benchmark emitted unexpected trailing output")
                stderr.seek(0)
                if stderr.read():
                    raise RuntimeError("benchmark emitted stderr")
                return dict(bytes=received, checksum=checksum, reads=reads, pendingReads=pending,
                            elapsedNs=elapsed_ns, mibPerSecond=received / MIB * 1e9 / elapsed_ns,
                            peakRssBytes=peak, exitCode=0, processesStopped=True, status="passed")
            except Exception as error:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
                stderr.seek(0)
                detail = stderr.read().decode("utf-8", errors="replace").strip()
                message = str(error) or type(error).__name__
                raise RuntimeError(f"{mode}/{workload.name}: {message}; exit={child.returncode}; stderr={detail}") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if os.name != "nt" and not sys.platform.startswith("linux"):
        parser.error("Windows and Linux peak RSS counters are supported")
    binary = args.binary.resolve(strict=True)
    if sha256(binary) != args.sha256.upper():
        parser.error("benchmark executable hash differs from the expected product")
    source = Path(__file__).with_suffix(".slg")
    pins = {str(path): sha256(path) for path in (binary, source, Path(__file__))}
    workloads = (Workload("burst", 2 * MIB if args.smoke else 64 * MIB, 64 * 1024, 0),
                 Workload("paced", 64 * 1024 if args.smoke else MIB, 4096, 0.002))
    samples = []
    rounds = 1 if args.smoke else 4
    warmups = 0 if args.smoke else 1
    failure = None
    with args.output.open("x", encoding="utf-8") as output:
        try:
            for workload in workloads:
                for index in range(warmups + rounds):
                    for mode in (MODES if index % 2 == 0 else reversed(MODES)):
                        row = measure(binary, mode, workload, timeout=45)
                        samples.append(dict(workload=workload.name, mode=mode, round=index,
                                            warmup=index < warmups, **row))
        except (OSError, RuntimeError, TimeoutError, subprocess.TimeoutExpired, queue.Empty) as error:
            failure = str(error) or type(error).__name__
        drift = [str(path) for path in pins if sha256(Path(path)) != pins[path]]
        summary = []
        if not args.smoke and not failure and not drift:
            for workload in workloads:
                for mode in MODES:
                    observed = [row for row in samples if row["workload"] == workload.name
                                and row["mode"] == mode and not row["warmup"]]
                    summary.append(dict(workload=workload.name, mode=mode, samples=len(observed),
                                        medianMiBPerSecond=statistics.median(row["mibPerSecond"] for row in observed),
                                        peakRssBytes=max(row["peakRssBytes"] for row in observed)))
        result = dict(schemaVersion=1, status="failed" if failure or drift else "passed",
                      kind="smoke" if args.smoke else "measurement", target=platform.platform(),
                      machine=platform.machine(), logicalCpus=os.cpu_count(), observedAtUtc=utc_now(),
                      completed=len(samples), total=len(workloads) * (rounds + warmups) * len(MODES),
                      inputStable=not drift, inputDrift=drift, inputHashes=pins, failure=failure,
                      processesStopped=True, workloads=[vars(w) for w in workloads], cases=samples,
                      summary=summary)
        json.dump(result, output, indent=2)
        output.write("\n")
    print(json.dumps(summary if summary else {"status": result["status"], "failure": failure}, indent=2))
    return int(result["status"] != "passed")


if __name__ == "__main__":
    sys.exit(main())
