"""Writes verify.slg with Ed25519 vectors, or prints the constants of std.crypto.ed25519.

usage: generate.py [vector count] [output file]
       generate.py constants

The vectors come from the cryptography package. Ed25519 is deterministic, so the
comparison is exact. They start with vectors of RFC 8032 section 7.1.
"""
import hashlib, pathlib, sys
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

HERE = pathlib.Path(__file__).resolve().parent
P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, -1, P) % P


def add(left, right):
    """The sum of two affine points of the curve."""
    (x1, y1), (x2, y2) = left, right
    t = D * x1 * x2 * y1 * y2 % P
    return (x1 * y2 + x2 * y1) * pow(1 + t, -1, P) % P, (y1 * y2 + x1 * x2) * pow(1 - t, -1, P) % P


def constants():
    """The radix constants modulo L and the table of base multiples."""
    y = 4 * pow(5, -1, P) % P
    square = (y * y - 1) * pow(D * y * y + 1, -1, P) % P
    x = pow(square, (P + 3) // 8, P)
    x = x if x * x % P == square else x * pow(2, (P - 1) // 4, P) % P
    teeth = [(P - x if x % 2 else x, y)]
    for _ in range(3):
        point = teeth[-1]
        for _ in range(64):
            point = add(point, point)
        teeth.append(point)
    words = lambda value, size: ", ".join(f"{value >> size * at & 2**size - 1:_}" for at in range(256 // size))
    print("orderRadix", words(2**256 % L, 32), "", sep="\n")
    print("orderSquaredRadix", words(2**512 % L, 32), "", sep="\n")
    print("orderInverse", f"{-pow(L, -1, 2**32) % 2**32:_}", "", sep="\n")
    print("baseMultiples")
    for entry in range(16):
        point = (0, 1)
        for at, tooth in enumerate(teeth):
            point = add(point, tooth) if entry >> at & 1 else point
        x, y = point
        for value in ((y + x) % P, (y - x) % P, 2 * D * x * y % P):
            print(words(value, 64) + ",")


def vector(seed, message):
    key = ed25519.Ed25519PrivateKey.from_private_bytes(seed)
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return (seed + public + key.sign(message) + message).hex()


def random(label, size=32):
    return hashlib.shake_256(b"ed25519 " + label.encode()).digest(size)


if sys.argv[1:] == ["constants"]:
    constants()
    sys.exit()
COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 32
OUTPUT = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "verify.slg"
SEEDS = [
    "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
    "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
    "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
    "833fe62409237b9d62ec77587520911e9a759cec1d19755b7da901b96dca3d42"]
MESSAGES = [b"", b"\x72", b"\xaf\x82", hashlib.sha512(b"abc").digest()]
rows = [vector(bytes.fromhex(seed), message) for seed, message in zip(SEEDS, MESSAGES)]
assert [row[128:136] for row in rows] == ["e5564300", "92a009a9", "6291d657", "dc2a4459"], "RFC 8032 section 7.1"
rows += [vector(bytes([value]) * 32, b"edge seed") for value in (0, 255, 1, 128)]
# Message lengths around the block boundary of both hashes: the prefix has 32
# bytes, R and the public key have 64, and the padding needs 17.
lengths = [1, 15, 16, 47, 48, 63, 64, 79, 80, 95, 96, 111, 112, 127, 128, 191, 192, 255, 256, 300]
at = 0
while len(rows) < COUNT:
    rows.append(vector(random(f"seed {at}"), random(f"message {at}", lengths[at % len(lengths)])))
    at += 1
template = (HERE / "verify.slg.template").read_text(encoding="utf-8")
text = ",\n".join(f'"{row}"' for row in rows)
OUTPUT.write_text(template.replace("@count@", str(len(rows))).replace('"@vectors@"', text), encoding="utf-8", newline="\n")
print(len(rows), "vectors")
