"""Writes verify.slg with X25519 vectors, and field.slg with its expected output.

usage: generate.py [vector count] [output folder]

The expected values come from the formulas of RFC 7748 section 5 on Python
integers. Random vectors are also compared with the cryptography package.
"""
import hashlib, pathlib, sys
from cryptography.hazmat.primitives.asymmetric import x25519

HERE = pathlib.Path(__file__).resolve().parent
COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 40
FOLDER = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE
P = 2**255 - 19


def multiply(scalar, coordinate):
    k = int.from_bytes(scalar, "little") & (2**254 - 8) | 2**254
    x1 = int.from_bytes(coordinate, "little") % 2**255 % P
    x2, z2, x3, z3 = 1, 0, x1, 1
    for bit in range(254, -1, -1):
        swap = k >> bit & 1
        if swap:
            x2, z2, x3, z3 = x3, z3, x2, z2
        a, b, c, d = x2 + z2, x2 - z2, x3 + z3, x3 - z3
        aa, bb, da, cb = a * a % P, b * b % P, d * a % P, c * b % P
        e = aa - bb
        x3, z3 = (da + cb) ** 2 % P, x1 * (da - cb) ** 2 % P
        x2, z2 = aa * bb % P, e * (aa + 121665 * e) % P
        if swap:
            x2, z2, x3, z3 = x3, z3, x2, z2
    return (x2 * pow(z2, P - 2, P) % P).to_bytes(32, "little")


def fill(name, rows):
    template = (HERE / (name + ".template")).read_text(encoding="utf-8")
    text = ",\n".join(f'"{row}"' for row in rows)
    (FOLDER / name).write_text(template.replace("@count@", str(len(rows))).replace('"@rows@"', text), encoding="utf-8", newline="\n")


def random(label):
    return hashlib.sha256(b"x25519 " + label.encode()).digest()


number = lambda value: value.to_bytes(32, "little")
rows = []


def vector(scalar, coordinate, expected=None):
    result = multiply(scalar, coordinate)
    assert expected is None or result.hex() == expected
    rows.append((scalar + coordinate + result).hex())


# RFC 7748 sections 5.2 and 6.1
vector(bytes.fromhex("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4"),
       bytes.fromhex("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c"),
       "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552")
vector(bytes.fromhex("4b66e9d4d1b4673c5ad22691957d6af5c11b6421e0ea01d42ca4169e7918ba0d"),
       bytes.fromhex("e5210f12786811d3f4b7959d0538ae2c31dbe7106fc03c3efc4cd549c715a493"),
       "95cbde9476e8907d7aade45cb4b873f88b595a68799fa152e6f8f7647aac7957")
vector(bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"),
       bytes.fromhex("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"),
       "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742")
# Points of small order give zero for every scalar. The other coordinates are
# not below p, or have the ignored top bit.
small = [0, 1, P - 1, 325606250916557431795983626356110631294008115727848805560023387167927233504,
         39382357235489614581723060781553021112529911719440698176882885853963445705823]
for coordinate in small + [P, P + 1, P + 9, 2**255 - 1, 2**255 + 9, 2**256 - 1]:
    vector(random("edge"), number(coordinate))
assert all(row.endswith("0" * 64) for row in rows[3:8]), "small order"
for scalar in (bytes(32), b"\xff" * 32, number(2**254), number(7)):
    vector(scalar, number(9))
at = 0
while len(rows) < COUNT:
    scalar, coordinate = random(f"scalar {at}"), random(f"coordinate {at}")
    vector(scalar, coordinate)
    peer = x25519.X25519PublicKey.from_public_bytes(coordinate)
    assert x25519.X25519PrivateKey.from_private_bytes(scalar).exchange(peer).hex() == rows[-1][128:]
    at += 1
fill("verify.slg", rows)

# field.slg applies each operation to each pair of these elements and hashes the
# encoded results.
elements = [0, 1, 2, 18, 19, 20, 2**16 - 1, 2**16, 2**128, 2**240 - 1, 2**240, 2**254, P - 20, P - 19, P - 18, P - 2, P - 1,
            P, P + 1, P + 18] + [int.from_bytes(random(f"element {at}"), "little") % 2**255 for at in range(4)]
pairs = [(left, right) for left in elements for right in elements]
operations = {
    "add": [left + right for left, right in pairs],
    "subtract": [left - right for left, right in pairs],
    "multiply": [left * right for left, right in pairs],
    "square": [left * left for left in elements],
    "multiplySmall": [left * 121665 for left in elements],
    "invert": [pow(left, P - 2, P) for left in elements],
    "encode": elements}
# Sixteen equal limbs up to 2^62, and the largest limbs of a product
wide = [limb * sum(2**(16 * at) for at in range(16)) for limb in (2**16, 2**32 - 1, 2**42 + 65535, 2**55 - 1, 2**62)]
operations["normalize"] = wide
lines = [f"{name}={hashlib.sha512(b''.join(number(value % P) for value in values)).hexdigest()[:32]}" for name, values in operations.items()]
lines.append(f"equal={sum((left - right) % P == 0 for left, right in pairs)} of {len(pairs)}")
fill("field.slg", [number(value).hex() for value in elements])
(FOLDER / "field.stdout.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
print(len(rows), "vectors,", len(elements), "field elements")
