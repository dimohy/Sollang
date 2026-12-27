"""Writes vectors.slg with AES-GCM vectors from the cryptography package.

usage: generate.py [vector count] [output file]

The keys have 16 and 32 bytes. The lengths of the plaintext and of the additional
data end before, at and after a block boundary.
"""
import hashlib, pathlib, sys
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HERE = pathlib.Path(__file__).resolve().parent
COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 40
OUTPUT = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "vectors.slg"
PLAIN = [0, 1, 15, 16, 17, 31, 32, 33, 48, 63, 64, 65, 100]
AAD = [0, 13, 5, 16, 20, 1, 32, 15, 17, 40, 48]


def random(label, size):
    return hashlib.shake_256(b"aes-gcm " + label.encode()).digest(size)


def vector(at):
    size = 32 if at % 2 else 16
    key, nonce = random(f"key {at}", size), random(f"nonce {at}", 12)
    plaintext, aad = random(f"plaintext {at}", PLAIN[at % len(PLAIN)]), random(f"aad {at}", AAD[at % len(AAD)])
    # The first keys are special: all zeros and all ones.
    key = [bytes(16), b"\xff" * 32][at] if at < 2 else key
    sealed = AESGCM(key).encrypt(nonce, plaintext, aad)
    lengths = bytes([size, len(aad), len(plaintext)])
    return (lengths + key + nonce + aad + plaintext + sealed).hex()


template = (HERE / "vectors.slg.template").read_text(encoding="utf-8")
text = ",\n".join(f'"{vector(at)}"' for at in range(COUNT))
OUTPUT.write_text(template.replace("@count@", str(COUNT)).replace('"@vectors@"', text), encoding="utf-8", newline="\n")
print(COUNT, "vectors")
