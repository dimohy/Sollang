"""Independent model of the texts that the request writer accepts.

Prints what verify.slg must print. The rules are those of RFC 9110 sections 5.5,
5.6.2, 7.2 and 9.1 and RFC 3986 section 3.2; the addresses are judged by the
ipaddress module of Python.
"""
import ipaddress
import re
import sys

TOKEN = rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
NAME = rb"(?:[A-Za-z0-9\-._~!$&'()*+,;=]|%[0-9A-Fa-f]{2})+"
AUTHORITY = re.compile(rb"(?:\[([^\]]*)\]|" + NAME + rb")(?::([0-9]+))?")


def is_address(text):
    # A zone identifier is no part of a URI host.
    if b"%" in text:
        return False
    try:
        ipaddress.IPv6Address(text.decode())
        return True
    except ValueError:
        return False


def is_authority(text):
    found = AUTHORITY.fullmatch(text)
    return bool(found) and (found[1] is None or is_address(found[1])) and int(found[2] or 0) <= 65535


def head(way, text):
    """The head that a request with `text` in one place has, or None."""
    method, target, authority, field = b"GET", b"/", b"a.test", b""
    if way == "method":
        method, valid = text, re.fullmatch(TOKEN, text)
    elif way == "target":
        target, valid = text, re.fullmatch(rb"/[\x21\x22\x24-\x7e]*", text)
    elif way == "authority":
        authority, valid = text, is_authority(text)
    elif way == "name":
        field, valid = text + b": v\r\n", re.fullmatch(TOKEN, text)
    else:
        field, valid = b"X: " + text + b"\r\n", re.fullmatch(rb"[\t\x20-\x7e]*", text)
    if not valid:
        return None
    length = b"Content-Length: 0\r\n" if method in (b"POST", b"PUT", b"PATCH") else b""
    return method + b" " + target + b" HTTP/1.1\r\nHost: " + authority + b"\r\n" + field + length + b"\r\n"


def digest(value, items):
    for item in items:
        value = (value * 31 + item) % 1_000_003
    return value


def changed(text):
    """`text` with every ASCII octet at every position."""
    for at in range(len(text)):
        for value in range(128):
            yield text[:at] + bytes([value]) + text[at + 1:]


def addresses(count):
    """Texts in brackets that are built like addresses."""
    groups = [b"0", b"1", b"ab", b"FFFF", b"a1", b"2001", b"db8", b"f", b"0000", b"7", b"9.8.7.6", b"12345", b"1.2.3.256", b"01.2.3.4", b"g", b""]
    state = 1

    def draw(limit):
        nonlocal state
        state = (state * 1_103_515_245 + 12_345) % 2_147_483_648
        return state // 65_536 % limit

    for _ in range(count):
        text = b"::" if draw(4) == 0 else b""
        for number in range(1 + draw(9)):
            if number:
                text += b"::" if draw(8) == 0 else b":"
            text += groups[draw(16)]
        yield b"[" + text + (b"::]" if draw(4) == 0 else b"]")


CASES = [
    ("HEAD", "method", b"HEAD"),
    ("POST", "method", b"POST"),
    ("target", "target", b"/a?b=c"),
    ("field name", "name", b"X-Ab"),
    ("field value", "value", b"a b"),
    ("registered name", "authority", b"a-b.test:443"),
    ("encoded name", "authority", b"a%4fb"),
    ("address", "authority", b"[2001:db8::1]:80"),
    ("mapped address", "authority", b"[::ffff:1.25.0.9]"),
    ("full address", "authority", b"[1:2:3:4:5:6:7:8]"),
]


def show(label, way, texts):
    accepted = refused = 0
    checksum = 1
    for text in texts:
        built = head(way, text)
        if built is None:
            refused += 1
            checksum = digest(checksum, [0])
        else:
            accepted += 1
            checksum = digest(checksum, [1 if text == b"HEAD" else 2, *built])
    print(f"{label} accepted={accepted} refused={refused} checksum={checksum}")


def main():
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for label, way, text in CASES:
        show(label, way, changed(text))
    show("random addresses", "authority", addresses(50_000))


if __name__ == "__main__":
    main()
