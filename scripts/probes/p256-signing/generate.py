"""Writes verify.slg with ECDSA P-256 vectors from the cryptography package.

usage: generate.py [vector count] [output file]

The signatures are deterministic (RFC 6979), so the comparison is exact. Scalars
and digests include short values and values next to the group order.
"""
import hashlib, pathlib, sys
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 40
HERE = pathlib.Path(__file__).resolve().parent
OUTPUT = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "verify.slg"
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
SCHEME = ec.ECDSA(utils.Prehashed(hashes.SHA256()), deterministic_signing=True)


def vector(scalar, digest):
    key = ec.derive_private_key(scalar, ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    der = key.sign(digest, SCHEME)
    r, s = utils.decode_dss_signature(der)
    return (scalar.to_bytes(32, "big") + digest + public + r.to_bytes(32, "big") + s.to_bytes(32, "big") + der).hex()


def number(index):
    return int.from_bytes(hashlib.sha256(b"p256 scalar %d" % index).digest(), "big")


rfc = 0xC9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721
scalars = [1, 2, 3, 2**32 - 1, 2**32, 2**128, 2**224, 2**248 - 1, N - 1, N - 2, N // 2]
digests = [bytes(32), b"\xff" * 32, N.to_bytes(32, "big"), (N - 1).to_bytes(32, "big"), (N + 5).to_bytes(32, "big"), bytes(31) + b"\1"]
rows = [vector(rfc, hashlib.sha256(text).digest()) for text in (b"sample", b"test")]
assert rows[0][258:266] == "efd48b2a" and rows[1][258:266] == "f1abb023", "RFC 6979 A.2.5"
rows += [vector(scalar, hashlib.sha256(b"scalar %d" % at).digest()) for at, scalar in enumerate(scalars)]
rows += [vector(number(at) % (N - 1) + 1, digest) for at, digest in enumerate(digests)]
lengths = set()
at = 0
while len(rows) < COUNT or not {68, 70, 71, 72} <= lengths:
    row = vector(number(100 + at) % (N - 1) + 1, hashlib.sha256(b"digest %d" % at).digest())
    size = len(row) // 2 - 193
    # Keeps the first signature of each DER length, then fills up.
    if size not in lengths or (len(rows) < COUNT and size >= 70):
        rows.append(row)
        lengths.add(size)
    at += 1
    if at == 200000:
        break
template = (HERE / "verify.slg.template").read_text(encoding="utf-8")
OUTPUT.write_text(template.replace("@count@", str(len(rows))).replace('    "@vectors@"', ",\n".join(f'    "{row}"' for row in rows)), encoding="utf-8", newline="\n")
print(len(rows), "vectors, DER lengths", sorted(lengths))
