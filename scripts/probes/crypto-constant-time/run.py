"""Checks that secrets change neither the control flow nor the memory addresses.

usage: run.py <operations.ll> <clang> [level ...]

operations.ll is the LLVM IR that `sollang build operations.slg --target linux-x64
--keep-temps` leaves next to its output. For every level clang turns it into
x86-64 assembly. The levels -O1+split and -O3+split cut the module into parts
that are optimized separately, as a Windows build does with larger programs. A
function of another part is then called and not inlined. llvm-split has to be in
the folder of clang. The script then adds a call before each conditional or
indirect jump, memory access, division and allocator or copy call, which reports
the outcome, the address or the operands. The original instructions stay as they
are. Each operation runs with several secrets of one length, and all runs must
report the same events. The two control operations leak on purpose and must
report different events. The portable library code replaces the CPU-specific
kernels, except at the level -O3+cpu, which runs the kernels that the processor
supports. The program runs on Linux, or in WSL when the script runs on Windows.
Results are checked against the cryptography package.
"""
import concurrent.futures, hashlib, hmac, os, pathlib, re, shutil, subprocess, sys, tempfile, time
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, utils, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand

HERE = pathlib.Path(__file__).resolve().parent
IR, CLANG, LEVELS = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
LEVELS = LEVELS or ["-O0", "-Oz", "-O1", "-O3", "-O1+split", "-O3+split", "-O3+cpu"]
PARTS = 16
SECRETS = int(os.environ.get("SECRETS", "4"))
RAW = serialization.Encoding.Raw, serialization.PublicFormat.Raw
POINT = serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
MESSAGE = b"a public message that is signed or authenticated"
DIGEST = hashlib.sha256(MESSAGE).digest()
NONCE = bytes([7] * 12)

# %rsp moves by 144 bytes while a value is computed, which skips the red zone.
OPEN = "\tleaq\t-136(%rsp), %rsp\n\tpushq\t%rax\n"
CLOSE = "\tcallq\ttrace_hook\n\tpopq\t%rax\n\tleaq\t136(%rsp), %rsp\n"
MEMORY = re.compile(r"(?<![%\w])([-+.$\w@]*)\((%\w+)?(?:,(%\w+)(?:,(\d))?)?\)")
ARGUMENTS = {"memcpy": 3, "memmove": 3, "memcmp": 3, "bcmp": 3, "memset": 3, "malloc": 1, "calloc": 2, "realloc": 2, "free": 1}


def addresses(operands):
    for displacement, base, index, scale in MEMORY.findall(operands):
        if base == "%rip" or "%fs:" in operands:
            continue
        if base == "%rsp":
            displacement = f"{displacement or 0}+144"
        yield f"{displacement}({base}{',' + index + ',' + (scale or '1') if index else ''})"


def instrument(assembly):
    """The assembly with a trace call for each fact that a secret must not change."""
    output, code = [], True
    for line in assembly.splitlines():
        text = line.split("#")[0].strip()
        if text.startswith((".section", ".text")):
            code = ".text" in text
        if not code or not line.startswith("\t") or not text or text[0] == ".":
            output.append(line + "\n")
            continue
        name, _, operands = text.replace("\t", " ").partition(" ")
        while name in ("lock", "rep", "repne", "notrack", "data16"):
            name, _, operands = operands.strip().partition(" ")
        if name.startswith("rep;"):
            output += [OPEN + f"\tmovq\t{register}, %rax\n" + CLOSE for register in ("%rcx", "%rsi", "%rdi")]
        elif re.fullmatch(r"j(?!mp)\w+", name):
            output.append(OPEN + f"\tset{name[1:]}\t%al\n\tmovzbl\t%al, %eax\n" + CLOSE)
        elif not name.startswith(("lea", "nop", "prefetch")):
            output += [OPEN + f"\tleaq\t{address}, %rax\n" + CLOSE for address in addresses(operands)]
            if name.startswith(("call", "jmp")) and operands.startswith("*%"):
                output.append(OPEN + f"\tmovq\t{operands[1:]}, %rax\n" + CLOSE)
            if name.startswith("call"):
                count = ARGUMENTS.get(operands.split("@")[0], 0)
                output += [OPEN + f"\tmovq\t{register}, %rax\n" + CLOSE for register in ("%rdi", "%rsi", "%rdx")[:count]]
            if re.fullmatch(r"i?div[bwlq]", name):
                output.append(OPEN + CLOSE)
                if operands.startswith("%"):
                    wide = re.sub(r"%e(\w\w)$", r"%r\1", re.sub(r"(%r\d+)[bwd]$", r"\1", operands))
                    output.append(OPEN + f"\tmovq\t{wide}, %rax\n" + CLOSE)
        output.append(line + "\n")
    return "".join(output)


def random(label, size=32):
    return hashlib.shake_256(b"constant time " + label.encode()).digest(size)


def ecdsa(scalar):
    scheme = ec.ECDSA(utils.Prehashed(hashes.SHA256()), deterministic_signing=True)
    r, s = utils.decode_dss_signature(p256(scalar).sign(DIGEST, scheme))
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def expand(secret, label, context=hashlib.sha256().digest()):
    """HKDF-Expand-Label of RFC 8446 section 7.1 with SHA-256 and 32 bytes of output."""
    info = b"\0\x20" + bytes([6 + len(label)]) + b"tls13 " + label + bytes([len(context)]) + context
    return HKDFExpand(hashes.SHA256(), 32, info).derive(secret)


def main_secret(shared):
    """The main secret of a TLS 1.3 handshake without a pre-shared key."""
    secret = hmac.digest(bytes(32), bytes(32), "sha256")
    for material in (shared, bytes(32)):
        secret = hmac.digest(expand(secret, b"derived"), material, "sha256")
    return secret


def wrong(tag):
    """Tags that differ from the right one in the first, a middle, the last or many bytes."""
    changes = [bytes(at) + b"\1" + bytes(15 - at) for at in (0, 7, 15)] + [b"\xff" * 16, random("tag", 16)]
    return [bytes(one ^ other for one, other in zip(tag, change)) for change in changes]


p256 = lambda scalar: ec.derive_private_key(int.from_bytes(scalar, "big"), ec.SECP256R1())
edwards = ed25519.Ed25519PrivateKey.from_private_bytes
montgomery = x25519.X25519PrivateKey.from_private_bytes
PEER = montgomery(random("peer")).public_key()
PEER256 = ec.derive_private_key(12345, ec.SECP256R1()).public_key()
blocks = [bytes(100), b"\xff" * 100] + [random(f"block {at}", 100) for at in range(SECRETS)]
keys = [bytes(32), b"\xff" * 32, b"\x08" + bytes(31), bytes(31) + b"\x40"] + [random(f"key {at}") for at in range(SECRETS)]
scalars = [number.to_bytes(32, "big") for number in (1, 3, 2**255, N // 2, N - 1)]
scalars += [(int.from_bytes(random(f"scalar {at}"), "big") % (N - 1) + 1).to_bytes(32, "big") for at in range(SECRETS)]
table = bytes([99, 124, 119, 123, 242, 107, 111, 197, 48, 1, 103, 43, 254, 215, 171, 118])
# name: secrets, public input, expected result of a secret
OPERATIONS = {
    "control-address": (keys, b"", lambda secret: bytes(table[byte % 16] for byte in secret)),
    "control-branch": (keys, b"", lambda secret: bytes([32 - len(secret.lstrip(b"\0"))])),
    "sha256": (blocks, b"", lambda secret: hashlib.sha256(secret).digest()),
    "sha384": (blocks, b"", lambda secret: hashlib.sha384(secret).digest()),
    "sha512": (blocks, b"", lambda secret: hashlib.sha512(secret).digest()),
    "hmac-sha256": (keys, MESSAGE, lambda secret: hmac.digest(secret, MESSAGE, "sha256")),
    "hmac-sha384": (keys, MESSAGE, lambda secret: hmac.digest(secret, MESSAGE, "sha384")),
    "hkdf-sha256": (keys, MESSAGE, lambda secret: HKDFExpand(hashes.SHA256(), 42, MESSAGE).derive(secret)),
    "hkdf-sha384": (keys, MESSAGE, lambda secret: HKDFExpand(hashes.SHA384(), 48, MESSAGE).derive(secret)),
    "tls13-handshake": (keys, DIGEST, main_secret),
    "chacha20-poly1305": (keys, MESSAGE, lambda secret: ChaCha20Poly1305(secret).encrypt(NONCE, MESSAGE, MESSAGE)[-16:]),
    "chacha20-poly1305-tag": (wrong(ChaCha20Poly1305(bytes([7] * 32)).encrypt(NONCE, b"", MESSAGE)), MESSAGE, lambda secret: b"\0"),
    "gcm-tag": (wrong(AESGCM(bytes([7] * 16)).encrypt(NONCE, b"", MESSAGE)), MESSAGE, lambda secret: b"\0"),
    "ghash": (blocks, MESSAGE, lambda secret: AESGCM(bytes([7] * 16)).encrypt(NONCE, MESSAGE, secret)[-16:]),
    "x25519": (keys, PEER.public_bytes(*RAW), lambda secret: montgomery(secret).exchange(PEER)),
    "x25519-public": (keys, b"", lambda secret: montgomery(secret).public_key().public_bytes(*RAW)),
    "ed25519-public": (keys, b"", lambda secret: edwards(secret).public_key().public_bytes(*RAW)),
    "ed25519-sign": (keys, MESSAGE, lambda secret: edwards(secret).sign(MESSAGE)),
    "p256-public": (scalars, b"", lambda secret: p256(secret).public_key().public_bytes(*POINT)),
    "p256-agree": (scalars, PEER256.public_bytes(*POINT), lambda secret: p256(secret).exchange(ec.ECDH(), PEER256)),
    "p256-sign": (scalars, DIGEST, ecdsa)}


def linux(folder, script, name="script"):
    """Runs a shell script in the folder and returns its output lines."""
    (folder / f"{name}.sh").write_text(script, encoding="utf-8", newline="\n")
    command = ["wsl", "--", "bash", f"{name}.sh"] if os.name == "nt" else ["bash", f"{name}.sh"]
    result = subprocess.run(command, cwd=folder, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return result.stdout.splitlines() + ([result.stderr.strip()[-600:]] if result.returncode else [])


def remove(folder):
    """Deletes the folder. WSL holds it for a moment after its last program ends."""
    for _ in range(50):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.1)


def call(name, at, limit=""):
    secrets, given, expected = OPERATIONS[name]
    words = [name, secrets[at].hex(), given.hex() or '""', expected(secrets[at]).hex()]
    return f"{limit}setarch -R ./traced {' '.join(words)} 2>&1 | tr '\\n' ' '; echo\n"


def first_difference(folder, name, at, low, high):
    """The function that contains the first event on which run `at` differs from run 0."""
    while high - low > 1:
        middles = sorted({low + (high - low) * step // 16 for step in range(1, 16)} - {low, high})
        lines = linux(folder, "".join(call(name, run, f"TRACE_LIMIT={middle} ") for middle in middles for run in (0, at)), name)
        pairs = [(middle, lines[2 * step].split()[1:3] == lines[2 * step + 1].split()[1:3]) for step, middle in enumerate(middles)]
        low = max([low] + [middle for middle, equal in pairs if equal])
        high = min([high] + [middle for middle, equal in pairs if not equal])
    address = int(linux(folder, call(name, 0, f"TRACE_LIMIT={high} "), name)[0].split()[3], 16)
    symbols = [line.split() for line in linux(folder, "nm -n traced", name)]
    symbols = [(int(line[0], 16), line[2]) for line in symbols if len(line) == 3 and line[1] in "tT"]
    owner = max(symbol for symbol in symbols if symbol[0] <= address)[1]
    readable = re.sub(r"\$((?:[0-9A-F]{2})+)", lambda match: bytes.fromhex(match[1]).decode("latin-1"), owner)
    return f"event {high} in {readable}"


def build(folder, level):
    """Compiles, instruments and links the program."""
    level, _, option = level.partition("+")
    target = [CLANG, "-target", "x86_64-unknown-linux-gnu", level, "-Wno-override-module"]
    modules = [folder / "program.ll"]
    if option == "split":
        prepare = ["-flto=full", "-emit-llvm"] + (["-Xclang", "-disable-llvm-passes"] if level == "-O1" else [])
        subprocess.run([*target, *prepare, "-c", str(modules[0]), "-o", str(folder / "module.bc")], check=True)
        clang = pathlib.Path(shutil.which(CLANG))
        subprocess.run([str(clang.with_name("llvm-split" + clang.suffix)), "-j", str(PARTS), "--round-robin", "-o", str(folder / "part.bc"), str(folder / "module.bc")], check=True)
        modules = [folder / f"part.bc{part}" for part in range(PARTS)]

    def compile(part):
        plain, traced = folder / f"plain{part}.s", folder / f"traced{part}.s"
        subprocess.run([*target, "-fno-addrsig", "-S", "-x", "ir", str(modules[part]), "-o", str(plain)], check=True)
        traced.write_text(instrument(plain.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(compile, range(len(modules))))
    shutil.copy(HERE / "trace.c", folder)
    linked = linux(folder, "cc -O2 -c trace.c -o trace.o && cc -no-pie traced*.s trace.o -o traced -ldl -lm -lpthread 2> link.txt && echo linked || head -5 link.txt\n")
    if linked != ["linked"]:
        sys.exit("\n".join(linked))


def check(folder, name):
    """Runs one operation with all its secrets: whether it passed, and a description."""
    count = len(OPERATIONS[name][0])
    lines = [line.split() for line in linux(folder, "".join(call(name, at) for at in range(count)), name)]
    wrong = [line for line in lines if line[:1] != ["ok"]]
    different = [at for at, line in enumerate(lines) if line[1:] != lines[0][1:]]
    if wrong or len(lines) != count:
        return False, f"{len(wrong)} of {len(lines)} results are wrong: {' '.join(wrong[0])[:200] if wrong else ''}"
    facts = f"{count} secrets, {lines[0][1]} events, "
    if name.startswith("control"):
        return bool(different), facts + ("different as intended" if different else "but the leak was not found")
    if different:
        shortest = min(int(lines[0][1]), int(lines[different[0]][1]))
        return False, facts + f"{len(different)} different, first {first_difference(folder, name, different[0], 0, shortest + 1)}"
    return True, facts + "the same events"


source = IR.read_text(encoding="utf-8")
portable, kernels = re.subn(r"(%selected = select i1 %supported, ptr )\S+_x86, ptr (\S+_portable)", r"\1\2, ptr \2", source)
if kernels != 3:
    sys.exit(f"expected the kernels of SHA-256, AES and GHASH, found {kernels}")
failures = 0
selected = os.environ.get("OPERATIONS", "").split() or list(OPERATIONS)
for level in LEVELS:
    folder = pathlib.Path(tempfile.mkdtemp(prefix="constant-time-"))
    try:
        (folder / "program.ll").write_text(source if level.endswith("+cpu") else portable, encoding="utf-8", newline="\n")
        build(folder, level)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for name, (passed, description) in zip(selected, pool.map(lambda name: check(folder, name), selected)):
                failures += not passed
                print(f"{'ok  ' if passed else 'FAIL'} {level} {name}: {description}", flush=True)
    finally:
        remove(folder)
print(f"failures={failures}")
sys.exit(failures > 0)
