"""Check ZIP AES interoperability with independently built envelopes and Python crypto."""
import hashlib
import hmac
import struct
import sys
import zlib
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

PASSWORD = b"sample"
BODY = b"zip" * 28


def transform(data, key):
    cipher = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    counters = b"".join(n.to_bytes(16, "little") for n in range(1, (len(data) + 15) // 16 + 1))
    mask = cipher.update(counters) + cipher.finalize()
    return bytes(a ^ b for a, b in zip(data, mask))


def derive(salt, size, password=PASSWORD):
    keys = hashlib.pbkdf2_hmac("sha1", password, salt, 1000, size * 2 + 2)
    return keys[:size], keys[size:-2], keys[-2:]


def envelope(data, size):
    # Fixed public salt for reproducible read fixtures only.
    salt = bytes(range(size // 2))
    key, mac, verifier = derive(salt, size)
    ciphertext = transform(data, key)
    return salt + verifier + ciphertext + hmac.digest(mac, ciphertext, "sha1")[:10]


def vector(version):
    size, method = (16, 0) if version == 1 else (32, 8)
    raw = BODY if method == 0 else zlib.compress(BODY, wbits=-15)
    payload = envelope(raw, size)
    name = b"x"
    extra = struct.pack("<HHH2sBH", 0x9901, 7, version, b"AE", size // 8 - 1, method)
    crc = zlib.crc32(BODY) if version == 1 else 0
    fields = struct.pack("<5H3I2H", 51, 1, 99, 0, 33, crc, len(payload), len(BODY), len(name), len(extra))
    local = b"PK\x03\x04" + fields + name + extra + payload
    directory = (b"PK\x01\x02" + struct.pack("<H", 51) + fields
                 + struct.pack("<3H2I", 0, 0, 0, 0, 0) + name + extra)
    end = struct.pack("<I4H2IH", 0x06054b50, 0, 0, 1, 1, len(directory), len(local), 0)
    return local + directory + end


def verify(data):
    expected = [(b"s", 0, 16, b"abc"), (b"d", 8, 32, b"abcabcabcabc")]
    signature, disk, start, count, total, length, offset, comment = struct.unpack("<I4H2IH", data[-22:])
    assert (signature, disk, start, count, total, comment) == (0x06054b50, 0, 0, 2, 2, 0)
    assert offset + length == len(data) - 22
    position = 0
    for name, method, size, body in expected:
        assert data[position:position + 4] == b"PK\x03\x04"
        assert data[offset:offset + 4] == b"PK\x01\x02"
        fields = data[position + 4:position + 30]
        assert fields == data[offset + 6:offset + 32]
        assert struct.unpack_from("<I", data, offset + 42)[0] == position
        version, flags, code, _, _, crc, encoded, decoded, names, extra = struct.unpack("<5H3I2H", fields)
        assert (version, flags, code, crc, decoded, names, extra) == (51, 1, 99, 0, len(body), 1, 11)
        meta = name + struct.pack("<HHH2sBH", 0x9901, 7, 2, b"AE", size // 8 - 1, method)
        assert data[position + 30:position + 42] == meta == data[offset + 46:offset + 58]
        position += 42
        blob = data[position:position + encoded]
        key, mac, verifier = derive(blob[:size // 2], size)
        assert verifier == blob[size // 2:size // 2 + 2]
        ct = blob[size // 2 + 2:-10]
        assert hmac.compare_digest(blob[-10:], hmac.digest(mac, ct, "sha1")[:10])
        plaintext = transform(ct, key)
        assert (zlib.decompress(plaintext, -15) if method else plaintext) == body
        position += encoded
        offset += 58
    assert position + length == offset == len(data) - 22


def literal(data):
    return "[UInt8(" + str(data[0]) + "), " + ", ".join(map(str, data[1:])) + "; ~]"


if __name__ == "__main__":
    base = Path(__file__).parent
    inputs = (base / "encrypted.slg").read_text()
    for version in [1, 2]:
        assert literal(vector(version)).replace("UInt8(80)", "80") in inputs
    tests = (base / "aes-interop.slg").read_text()
    for size in [16, 24, 32]:
        assert literal(envelope(bytes(range(80)), size)).replace("; ~]", "]") in tests
    for filename in sys.argv[1:]:
        raw = Path(filename).read_text().strip()
        verify(bytes(map(int, raw.split(","))))
    print(f"Verified 5 frozen AES inputs and {len(sys.argv) - 1} fresh encrypted archives")
