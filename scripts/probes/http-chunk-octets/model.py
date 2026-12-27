"""Independent model of the chunked transfer coding (RFC 9112 section 7).

Run as a program it prints what verify.slg must print. The peer of the
http-server probe uses `decode` and `framed` for whole requests.
"""
import re
import sys

TOKEN = rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
TEXT = rb"[\t\x20-\x7e\x80-\xff]*"
BWS = rb"[ \t]*"
# RFC 9110 section 5.6.4.
QUOTED = rb'"(?:[\t \x21\x23-\x5b\x5d-\x7e\x80-\xff]|\\[\t\x20-\x7e\x80-\xff])*"'
EXTENSION = BWS + b";" + BWS + TOKEN + b"(?:" + BWS + b"=" + BWS + b"(?:" + TOKEN + b"|" + QUOTED + b"))?"
SIZE_LINE = re.compile(rb"[0-9A-Fa-f]+(?:" + EXTENSION + b")*")
FIELD_LINE = re.compile(b"(" + TOKEN + b"):" + TEXT)
COMPLETE, LIMIT, LINE, SIZE, DATA, TRAILERS, TRAILER, PARTIAL = range(8)


class Stop(Exception):
    """The end of a run: (kind, position), as `decode` returns them."""


class Limits:
    def __init__(self, encoded=4096, decoded=64, line=24, trailer=40, fields=2):
        self.encoded, self.decoded, self.line, self.trailer, self.fields = encoded, decoded, line, trailer, fields


def octet(data, at, limits):
    if at >= len(data):
        raise Stop(PARTIAL, at)
    if at >= limits.encoded:
        raise Stop(LIMIT, at)
    return data[at]


def line(data, start, limits, kind, room, over):
    """The line at `start` without its CRLF, and the position after it. The
    octets before position `room` may belong to it; the CRLF of a trailer line
    counts too."""
    at = start
    while True:
        here = octet(data, at, limits)
        if over == TRAILERS and at >= room:
            raise Stop(over, at)
        if here == 13:
            break
        if here == 10:
            raise Stop(kind, at)
        if at >= room:
            raise Stop(over, at)
        at += 1
    feed = octet(data, at + 1, limits)
    if over == TRAILERS and at + 1 >= room:
        raise Stop(over, at + 1)
    if feed != 10:
        raise Stop(kind, at + 1)
    return data[start:at], at + 2


def sections(data, limits, content):
    """Yields nothing; appends the content and raises Stop at the end."""
    at = 0
    while True:
        text, after = line(data, at, limits, SIZE, at + limits.line, LINE)
        digits = re.match(rb"[0-9A-Fa-f]*", text)[0]
        # A size above the limit is seen before the rest of the line.
        if digits and int(digits, 16) > limits.decoded:
            raise Stop(LIMIT, after - 1)
        if not SIZE_LINE.fullmatch(text):
            raise Stop(SIZE, after - 1)
        size = int(digits, 16)
        if size > limits.decoded - len(content):
            raise Stop(LIMIT, after - 1)
        at = after
        if size == 0:
            break
        for _ in range(size):
            content.append(octet(data, at, limits))
            at += 1
        for expected in b"\r\n":
            if octet(data, at, limits) != expected:
                raise Stop(DATA, at)
            at += 1
    room, fields = at + limits.trailer, 0
    while True:
        text, at = line(data, at, limits, TRAILER, room, TRAILERS)
        if not text:
            raise Stop(COMPLETE, at)
        if fields and text[:1] in (b" ", b"\t"):
            # Obsolete line folding continues the field before it.
            if not re.fullmatch(TEXT, text):
                raise Stop(TRAILER, at - 1)
            continue
        if fields == limits.fields:
            raise Stop(TRAILERS, at - 1)
        field = FIELD_LINE.fullmatch(text)
        if not field or field[1].lower() in (b"content-length", b"transfer-encoding"):
            raise Stop(TRAILER, at - 1)
        fields += 1


def decode(data, limits=Limits()):
    """(kind, position, content) of the body at the start of `data`."""
    content = bytearray()
    try:
        sections(data, limits, content)
    except Stop as stop:
        return *stop.args, bytes(content)


def framed(values):
    """Whether the Transfer-Encoding values of a message frame it: together
    they name `chunked` exactly once and nothing else."""
    parts = [part.strip(b" \t").lower() for part in b",".join(values).split(b",")]
    return [part for part in parts if part] == [b"chunked"]


def digest(value, items):
    for item in items:
        value = (value * 31 + item) % 1_000_003
    return value


def changed(text):
    """`text` with every octet value at every position."""
    for at in range(len(text)):
        for value in range(256):
            yield text[:at] + bytes([value]) + text[at + 1:]


BODIES = [
    ("chunks", b"4\r\nWiki\r\n5\r\npedia\r\n0\r\n\r\nGET"),
    ("sizes", b"00A\r\n0123456789\r\n0b\r\n0123456789a\r\n00\r\n\r\n"),
    ("content limit", b"3f\r\n" + b"x" * 63 + b"\r\n1\r\ny\r\n0\r\n\r\n"),
    ("extensions", b"3;a;b=c\r\nabc\r\n0;last\r\n\r\n"),
    ("spaced extensions", b"3 \t; a\t = b ;c\r\nabc\r\n0 ;\td\r\n\r\n"),
    ("quoted extension", b'2;a="x\ty\\"\\z" ; b\r\nab\r\n0\r\n\r\n'),
    ("trailers", b"0\r\nAb: c\r\nX-Y:\tz \r\n\r\nGET"),
    ("folded trailer", b"1\r\na\r\n0\r\nA: b\r\n\tc d\r\n\r\n"),
    ("framing trailer", b"0\r\nContent-Length: 1\r\n\r\n"),
]
CODINGS = [
    ("one coding", [b"chunked"]),
    ("empty elements", [b" ,\tChunked , ,"]),
    ("two codings", [b"gzip, chunked"]),
    ("two fields", [b", ", b"chunked"]),
]


def main():
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for label, text in BODIES:
        counts, checksum = [0] * 3, 1
        for data in changed(text):
            kind, position, content = decode(data)
            counts[0 if kind == COMPLETE else 1 if kind == PARTIAL else 2] += 1
            checksum = digest(checksum, [kind, position, digest(1, content)])
        print(f"{label} complete={counts[0]} partial={counts[1]} refused={counts[2]} checksum={checksum} cut=0 again=0")
    for label, values in CODINGS:
        accepted = refused = 0
        checksum = 1
        for number in range(len(values)):
            for value in changed(values[number]):
                ok = bool(re.fullmatch(TEXT, value)) and framed(values[:number] + [value] + values[number + 1:])
                accepted, refused = accepted + ok, refused + (not ok)
                checksum = digest(checksum, [ok])
        for message in ("request", "response"):
            print(f"{message} {label} accepted={accepted} refused={refused} checksum={checksum} other=0")


if __name__ == "__main__":
    main()
