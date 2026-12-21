"""Independent ZIP32 and ZIP64 descriptor vectors for stream.slg."""
import io
from pathlib import Path
import struct
import sys
import zipfile
import zlib


def deflated():
    # The two short blocks contain no repeated three-byte phrases.
    bits = []
    for text in (b"alpha", b"beta"):
        bits.extend([0, 1, 0])
        for byte in text:
            bits.extend(map(int, format(48 + byte, "08b")))
        bits.extend([0] * 7)
    bits.extend([1, 1, 0] + [0] * 7)
    bits.extend([0] * (-len(bits) % 8))
    raw = bytes(sum(bit << i for i, bit in enumerate(bits[n:n + 8])) for n in range(0, len(bits), 8))
    assert zlib.decompress(raw, -15) == b"alphabeta"
    return raw


def archive(wide):
    header, directory = bytearray(), bytearray()
    version = 45 if wide else 20
    for name, data, method in ((b"s", b"PK\x07\x08X", 0), (b"d", b"alphabeta", 8)):
        offset = len(header)
        payload = deflated() if method else data
        crc = zlib.crc32(data)
        size, decoded = len(payload), len(data)
        extra = struct.pack("<HHQQ", 1, 16, 0, 0) if wide else b""
        field = 0xffffffff if wide else 0
        header += struct.pack("<I5H3I2H", 0x04034b50, version, 8, method, 0, 33, 0,
                              field, field, len(name), len(extra)) + name + extra + payload
        header += struct.pack("<IIQQ" if wide else "<4I", 0x08074b50, crc, size, decoded)
        directory += struct.pack("<I6H3I5H2I", 0x02014b50, 20, version, 8, method, 0, 33, crc,
                                 field or size, field or decoded, len(name), len(extra), 0, 0, 0,
                                 0x01800000, offset) + name
        if wide:
            directory += struct.pack("<HHQQ", 1, 16, decoded, size)
    start, length = len(header), len(directory)
    header += directory
    count = 2
    if wide:
        end = len(header)
        header += struct.pack("<IQHHIIQQQQ", 0x06064b50, 44, 45, 45, 0, 0, count, count, length, start)
        header += struct.pack("<IIQI", 0x07064b50, 0, end, 1)
        count, length, start = 65535, 0xffffffff, 0xffffffff
    header += struct.pack("<I4H2IH", 0x06054b50, 0, 0, count, count, length, start, 2) + b"ok"
    with zipfile.ZipFile(io.BytesIO(header)) as check:
        assert check.namelist() == ["s", "d"] and check.comment == b"ok"
        assert check.testzip() is None and check.read("s") == b"PK\x07\x08X"
        assert check.read("d") == b"alphabeta"
        assert [item.flag_bits for item in check.infolist()] == [8, 8]
    return header


if __name__ == "__main__":
    lines = [",".join(map(str, archive(wide))) for wide in (False, True)]
    expected = "\n".join([*lines, "stream=true", ""])
    if len(sys.argv) == 1:
        sys.stdout.write(expected)
    else:
        for name in sys.argv[1:]:
            if Path(name).read_text(encoding="utf-8-sig") != expected:
                raise SystemExit(f"ZIP stream output mismatch in {name}")
        print(f"ZIP stream checks passed on {len(sys.argv)-1} output(s)")
