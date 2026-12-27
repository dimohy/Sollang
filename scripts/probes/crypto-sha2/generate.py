"""Writes lengths.stdout.txt, the expected output of lengths.slg, with hashlib and hmac."""
import hashlib, hmac, pathlib

HERE = pathlib.Path(__file__).resolve().parent
message = lambda size, salt=0: bytes((at * 13 + at // 251 + size * 7 + salt) % 256 for at in range(size))
total = lambda parts: hashlib.sha512(b"".join(parts)).hexdigest()[:32]
lines = []
for name in ("sha256", "sha384", "sha512"):
    lines.append(f"{name} lengths 0 to 300={total(hashlib.new(name, message(size)).digest() for size in range(301))}")
    lines.append(f"{name} million a={hashlib.new(name, b'a' * 1000000).hexdigest()}")
lines.append(f"sha256 split at 0 to 200={total([hashlib.sha256(message(200)).digest()] * 201)}")
for name in ("sha256", "sha384"):
    lines.append(f"hmac {name} keys 0 to 200={total(hmac.digest(message(size, 1), message(size % 70), name) for size in range(201))}")
(HERE / "lengths.stdout.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
print(len(lines), "lines")
