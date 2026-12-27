"""Cases for the server of the probe. A scripted client sends each octet, also wrong ones."""
import socket, ssl, statistics, struct, threading, time
from support import *

SMALL = b"Sollang!"


def expect(value, wanted):
    assert value == wanted, f"{value!r} instead of {wanted!r}"


def goaway(wire, code, last=None, end="eof", close=True):
    """The connection ends with this error code, and nothing of it is lost."""
    item = wire.wait(GOAWAY)
    expect(struct.unpack("!I", item.body[4:8])[0], code)
    if last is not None:
        expect(struct.unpack("!I", item.body[:4])[0], last)
    expect(wire.rest(), end)
    if close:
        wire.sock.close()


# ---- Errors of the connection

def broken(packet, code, last=0, start=True, lines=None):
    """A frame that ends the connection."""
    def case():
        with Program(True) as program:
            wire = program.connect(start=start)
            wire.send(packet(wire) if callable(packet) else packet)
            goaway(wire, code, last)
            expect(program.finish(), lines or [f"stopped=local {code}", "requests=0 cancelled=0 open=0"])
    return case


def opened(packet, code):
    """The same after the head of a request that waits for its content."""
    def case():
        with Program(True) as program:
            wire = program.connect()
            wire.send(wire.request(1, "/count", "POST", end=False))
            wire.send(packet(wire) if callable(packet) else packet)
            goaway(wire, code)
            lines = program.finish()
            assert "disconnected=1 0" in lines and f"stopped=local {code}" in lines, lines
    return case


BROKEN = {
    "settings-length": (frame(SETTINGS, 0, b"a"), 6),
    "settings-second-ack": (frame(SETTINGS, 0, flags=1), 1),
    "settings-ack-length": (frame(SETTINGS, 0, bytes(6), 1), 6),
    "settings-frame-size": (frame(SETTINGS, 0, settings(frame=16383)), 1),
    "settings-push": (frame(SETTINGS, 0, settings(push=2)), 1),
    "settings-window": (frame(SETTINGS, 0, settings(window=1 << 31)), 3),
    "settings-stream": (frame(SETTINGS, 1, b""), 1),
    "connection-credit": (frame(WINDOW, 0, word((1 << 31) - 1)), 3),
    "connection-credit-zero": (frame(WINDOW, 0, word(0)), 1),
    "window-length": (frame(WINDOW, 0, b"abc"), 6),
    "window-idle": (frame(WINDOW, 1, word(1)), 1),
    "ping-length": (frame(PING, 0, b"ping"), 6),
    "ping-stream": (frame(PING, 1, bytes(8)), 1),
    "goaway-length": (frame(GOAWAY, 0, bytes(4)), 6),
    "goaway-stream": (frame(GOAWAY, 1, bytes(8)), 1),
    "even-stream": (lambda wire: wire.request(2), 1),
    "headers-connection": (lambda wire: wire.request(0), 1),
    "data-connection": (frame(DATA, 0, b"x"), 1),
    "data-idle": (frame(DATA, 1, b"x"), 1),
    "reset-idle": (frame(RESET, 1, word(8)), 1),
    "priority-connection": (frame(PRIORITY, 0, bytes(5)), 1),
    "priority-length": (frame(PRIORITY, 1, bytes(4)), 6),
    "push": (frame(PUSH, 1, bytes(8), 4), 1),
    "continuation-idle": (frame(CONTINUATION, 1, b"", 4), 1),
    "continuation-missing": (frame(HEADERS, 1, b"") + frame(PING, 0, bytes(8)), 1),
    "continuation-other-stream": (frame(HEADERS, 1, b"") + frame(CONTINUATION, 3, b"", 4), 1),
    "continuation-unknown-frame": (frame(HEADERS, 1, b"") + frame(20, 0, b""), 1),
    "headers-padding": (frame(HEADERS, 1, b"\5abc", 13), 1),
    "hpack-index": (frame(HEADERS, 1, b"\x80", 5), 9),
    "hpack-size": (frame(HEADERS, 1, b"\x3f\xff\x20", 5), 9),
    "hpack-cut": (frame(HEADERS, 1, b"\x40\x05ab", 5), 9),
    "frame-size": (b"\x00\x40\x01" + bytes(6), 6),
}
# Frames that are wrong for an open stream, but concern the connection.
OPENED = {
    "data-padding": (frame(DATA, 1, b"\x01", 8), 1),
    "data-padding-length": (frame(DATA, 1, b"", 8), 6),
    "reset-length": (frame(RESET, 1, b"abc"), 6),
    "hpack-trailers": (frame(HEADERS, 1, b"\xff\xff\xff\xff\xff\xff", 5), 9),
    "connection-window": (lambda wire: b"".join(wire.request(sid, "/hold", "POST", end=False) + frame(DATA, sid, bytes(16384)) * 16 for sid in (3, 5, 7, 9))
                          + data(1, b"x"), 3),
}


def preface():
    with Program(True) as program:
        wire = program.connect(start=False)
        wire.send(b"GET / HTTP/1.1\r\nhost: peer.test\r\n\r\n")
        goaway(wire, 1, 0)
        expect(program.finish(), ["stopped=local 1", "requests=0 cancelled=0 open=0"])


def settings_first(packet):
    def case():
        with Program(True) as program:
            wire = program.connect(start=False)
            wire.send(PREFACE, packet)
            goaway(wire, 1, 0)
            expect(program.finish(), ["stopped=local 1", "requests=0 cancelled=0 open=0"])
    return case


def lower_number():
    with Program(True) as program:
        wire = program.connect()
        wire.works(5)
        wire.send(wire.request(3))
        goaway(wire, 1, 5)
        expect(program.finish(), ["stopped=local 1", "requests=1 cancelled=0 open=0"])


def tolerated():
    """What a receiver has to ignore (RFC 9113 sections 4.1, 5.3.2 and 5.5)."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(frame(77, 0, b"unknown"), frame(77, 9, b"unknown"), frame(SETTINGS, 0, struct.pack("!HI", 99, 7)),
                  frame(PRIORITY, 7, word(7) + b"\1"), frame(PING, 0, b"question"))
        # Priority fields with a stream that depends on itself, padding, and reserved bits.
        head = wire.encoder.encode([(":method", "GET"), (":scheme", "https"), (":authority", "peer.test"), (":path", "/small")])
        wire.send(frame(HEADERS, 1, b"\3" + word(1) + b"\x10" + head + bytes(3), 0x2D | 0xD2), frame(WINDOW, 0x80000000, word(0x80000001)))
        answer, = wire.collect(1)
        expect((answer.status, bytes(answer.body)), ("200", SMALL))
        expect([(item.flags, item.body) for item in wire.control if item.kind == PING], [(1, b"question")])
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])


def end_client(wire):
    """A client that leaves in the usual way."""
    wire.send(frame(GOAWAY, 0, word(0, 0)))
    wire.sock.end()
    wire.rest(5)
    wire.sock.close()


# ---- Errors of one stream

def refused(extra=(), **options):
    """A malformed request gets the status 400 and RST_STREAM. The program does not learn of it."""
    def case():
        with Program(True) as program:
            wire = program.connect()
            wire.send(wire.request(1, extra=extra, **options))
            answer = wire.collect(1)[0]
            while answer.reset is None:
                wire.take(wire.frame())
            assert answer.status == "400" and answer.ended and answer.reset == 1 and answer.heads[0]["content-length"] == "0" \
                and "date" in answer.heads[0], answer
            wire.works(3)
            end_client(wire)
            expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])
    return case


MALFORMED = {
    "length": dict(extra=[("content-length", "4")]),
    "length-conflict": dict(extra=[("content-length", "4"), ("content-length", "5")], method="POST", end=False),
    "upper-case": dict(extra=[("X-Test", "true")]),
    "second-path": dict(extra=[(":path", "/other")]),
    "pseudo-order": dict(extra=[("x-a", "b"), (":authority", "peer.test")]),
    "pseudo-unknown": dict(extra=[(":protocol", "websocket")], method="CONNECT", authority="far.test:443"),
    "no-method": dict(drop=(":method",)),
    "no-path": dict(drop=(":path",)),
    "no-scheme": dict(drop=(":scheme",)),
    "empty-path": dict(path=""),
    "connection": dict(extra=[("connection", "close")]),
    "transfer-encoding": dict(extra=[("transfer-encoding", "chunked")], method="POST", end=False),
    "te": dict(extra=[("te", "gzip")]),
    "line-break": dict(extra=[("x-a", "b\r\nc: d")]),
}


def stream_error(packet, code, line=None, path="/count", head=True, **settings):
    """An error for a request that the program knows. Others go on."""
    def case():
        with Program(True, **settings) as program:
            wire = program.connect()
            wire.send(wire.request(1, path, "POST", end=False) if head else b"", packet(wire) if callable(packet) else packet)
            answer = wire.collect(1)[0]
            expect((answer.heads, answer.reset), ([], code))
            wire.works(3)
            end_client(wire)
            expect(program.finish(), [line or "malformed=1 0", "stopped=peer 0", "requests=2 cancelled=1 open=0"])
    return case


def content_length(content, end):
    def case():
        with Program(True) as program:
            wire = program.connect()
            wire.send(wire.request(1, "/count", "POST", [("content-length", "4")], False), data(1, content, end))
            answer = wire.collect(1)[0]
            expect((answer.heads, answer.reset), ([], 1))
            wire.works(3)
            end_client(wire)
            expect(program.finish(), ["malformed=1 0", "stopped=peer 0", "requests=2 cancelled=1 open=0"])
    return case


def after_end(packet):
    """The client goes on with a stream that it has ended (RFC 9113 section 5.1)."""
    def case():
        with Program(True) as program:
            wire = program.connect()
            wire.send(wire.request(1, "/hold", "POST"), packet(wire))
            expect(wire.collect(1)[0].reset, 5)
            wire.works(3)
            end_client(wire)
            expect(program.finish(), ["malformed=1 0", "stopped=peer 0", "requests=2 cancelled=1 open=0"])
    return case


def reset_by_client():
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold", "POST", end=False), frame(RESET, 1, word(8)), wire.request(3, "/hold"), frame(RESET, 3, word(2)))
        wire.works(5)
        end_client(wire)
        expect(program.finish(), ["reset=1 8", "reset=3 2", "stopped=peer 0", "requests=3 cancelled=2 open=0"])


def late_frames():
    """Frames that the client has sent before it knew of a reset (RFC 9113 section 5.1)."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/cancel/2", "POST", end=False))
        expect(wire.collect(1)[0].reset, 2)
        wire.send(data(1, bytes(400_000)), frame(WINDOW, 1, word(5)), wire.request(1, extra=[("x-kept", "in the table")]), frame(RESET, 1, word(8)))
        wire.send(wire.request(3, extra=[("x-kept", "in the table")]))
        expect(wire.collect(3)[0].status, "200")
        # The credit of the connection comes back.
        credit = sum(int.from_bytes(item.body, "big") for item in wire.control if item.kind == WINDOW and item.sid == 0)
        wire.send(wire.request(5, "/count", "POST", end=False), data(5, pattern(900_000), True)[:200_000])
        assert not [item for item in wire.quiet() if item.kind in (RESET, GOAWAY)], wire.control
        end_client(wire)
        lines = program.finish()
        assert lines[-1].startswith("requests=3"), (lines, credit)


def closed_stream():
    """DATA for a stream that has ended a long time ago is an error of the stream."""
    with Program(True) as program:
        wire = program.connect()
        wire.works(1)
        wire.send(data(1, b"abc"), data(1, b"def"), data(1, b"ghi"))
        wire.works(3)
        expect(wire.answers[1].reset, 5)
        # Only the first frame is answered.
        expect(len(wire.quiet()), 0)
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=2 cancelled=0 open=0"])


def late_pieces():
    """The client has filled the window of a stream with small frames before it knew that the server had given the request up."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold"), wire.request(3, "/cancel/8", "POST", end=False), frame(DATA, 3, bytes(10)) * (262_144 // 10))
        expect(wire.collect(3)[0].reset, 8)
        wire.works(5)
        wire.send(wire.request(7, "/release"))
        expect(bytes(wire.collect(1, 7)[0].body), b"0 right")
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=4 cancelled=0 open=0"])


def reset_during_response():
    with Program(True) as program:
        wire = program.connect(credit=0, initial=b"")
        wire.send(wire.request(1, "/bytes/10000000"))
        while len(wire.answers[1].body) < 65535:
            wire.take(wire.frame())
        wire.send(frame(RESET, 1, word(8)), frame(WINDOW, 0, word(1_000_000)), wire.request(3))
        expect(wire.collect(3)[0].status, "200")
        expect(len(wire.answers[1].body), 65535)
        end_client(wire)
        expect(program.finish(), ["reset=1 8", "stopped=peer 0", "requests=2 cancelled=1 open=0"])


# ---- Heads

def fields_above(extra, **settings):
    """A head above the limits costs its stream only, and the table stays in step."""
    def case():
        with Program(True, **settings) as program:
            wire = program.connect()
            wire.works(1)
            wire.send(wire.request(3, "/count", "POST", [("x-first", "kept in the table"), *extra, ("x-last", "kept as well")], False), data(3, b"content", True))
            answer = wire.collect(3)[0]
            assert answer.status == "431" and answer.reset is None and "date" in answer.heads[0], answer
            answer = wire.ask(5, extra=[("x-first", "kept in the table"), ("x-last", "kept as well")])
            expect(answer.status, "200")
            end_client(wire)
            expect(program.finish(), ["stopped=peer 0", "requests=2 cancelled=0 open=0"])
    return case


def head_accepted(extra, **settings):
    def case():
        with Program(True, **settings) as program:
            wire = program.connect()
            answer = wire.ask(1, extra=extra)
            expect((answer.status, bytes(answer.body)), ("200", SMALL))
            end_client(wire)
            expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])
    return case


def split_head():
    """A head in many small frames, whose order nothing may break."""
    with Program(True) as program:
        wire = program.connect()
        encoded = wire.encoder.encode([(":method", "GET"), (":scheme", "https"), (":authority", "peer.test"), (":path", "/small"), ("x-long", "abcde" * 200)])
        wire.send(blocks(1, encoded, True, 100))
        expect(wire.collect(1)[0].status, "200")
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])


def endless_head():
    """CONTINUATION without an end (CVE-2024-27316)."""
    with Program(True) as program:
        wire = program.connect()
        flood(wire, frame(HEADERS, 1, b"\x00\x01a\x7f\x80\x7f" + bytes(16000)), frame(CONTINUATION, 1, bytes(16384)), 2000)
        goaway_after_flood(program, wire, 0)


def empty_continuation():
    with Program(True) as program:
        wire = program.connect()
        flood(wire, frame(HEADERS, 1, b""), frame(CONTINUATION, 1, b"") * 100, 2000)
        goaway_after_flood(program, wire, 0)


def large_response(size, limit=None):
    def case():
        with Program(True) as program:
            wire = program.connect(initial=settings(section=limit) if limit else None)
            wire.send(wire.request(1, f"/large/{size}"))
            if limit:
                # The program can send a smaller head instead. This one waits.
                expect([item.kind for item in wire.quiet()], [])
                end_client(wire)
                expect(program.finish(), ["refused=1 72", "disconnected=1 0", "stopped=peer 0", "requests=1 cancelled=1 open=0"])
                return
            answer = wire.collect(1)[0]
            expect((answer.status, len(answer.heads[0]["x-large"]), bytes(answer.body)), ("200", size, SMALL))
            end_client(wire)
            expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])
    return case


# ---- Messages

def exchange(path, check, lines=("stopped=peer 0", "requests=1 cancelled=0 open=0"), content=None, trailers=None, method="GET", extra=(), initial=None, authority="peer.test"):
    """One request with a certain answer."""
    def case():
        with Program(True) as program:
            wire = program.connect(initial)
            end = content is None and trailers is None
            wire.send(wire.request(1, path, method, extra, end, authority=authority))
            if content is not None:
                wire.send(data(1, content, trailers is None))
            if trailers:
                wire.send(blocks(1, wire.encoder.encode(trailers), True))
            answer = wire.collect(1)[0]
            assert answer.ended and answer.reset is None and check(answer), answer
            end_client(wire)
            expect(program.finish(), list(lines))
    return case


def head_and_date(answer):
    head = answer.heads[0]
    return answer.status == "200" and head["content-length"] == "8" and head["x-repeated"] == "a compressed header" \
        and time.strptime(head["date"], "%a, %d %b %Y %H:%M:%S GMT") and not answer.body


MESSAGES = {
    "small": exchange("/small", lambda answer: answer.status == "200" and answer.body == SMALL and answer.trailers is None),
    "head-method": exchange("/small", head_and_date, method="HEAD"),
    # The program writes the content as for GET.
    "head-content": exchange("/bytes/300000", lambda answer: answer.status == "200" and answer.heads[0]["content-length"] == "300000" and not answer.body, method="HEAD"),
    "head-trailers": exchange("/stream/70000", lambda answer: answer.status == "200" and not answer.body and answer.trailers is None, method="HEAD"),
    "status-204": exchange("/status/204", lambda answer: answer.status == "204" and not answer.body and "content-length" not in answer.heads[0]),
    "status-304": exchange("/status/304", lambda answer: answer.status == "304" and not answer.body),
    "interim": exchange("/info", lambda answer: [head[":status"] for head in answer.heads] == ["103", "200"] and "date" not in answer.heads[0]),
    "empty": exchange("/bytes/0", lambda answer: answer.status == "200" and not answer.body),
    "large": exchange("/bytes/3000000", lambda answer: answer.body == pattern(3000000)),
    "trailers-sent": exchange("/stream/70000", lambda answer: answer.body == pattern(70000) and answer.trailers == {"x-result": "complete"}),
    "trailers-only": exchange("/stream/0", lambda answer: not answer.body and answer.trailers == {"x-result": "complete"}),
    "trailers-received": exchange("/count", lambda answer: answer.body == b"92000 right trailers", content=pattern(92000), trailers=[("x-complete", "true")], method="POST"),
    "upload": exchange("/count", lambda answer: answer.body == b"3000000 right", content=pattern(3000000), method="POST", extra=[("content-length", "3000000")]),
    "expected": exchange("/count", lambda answer: [head[":status"] for head in answer.heads] == ["100", "200"], content=b"", method="POST", extra=[("expect", "100-continue")]),
    "echo": exchange("/echo", lambda answer: answer.body == pattern(500000), content=pattern(500000), method="POST"),
    "tunnel": exchange("", lambda answer: answer.status == "200" and answer.body == pattern(70000), content=pattern(70000), method="CONNECT", authority="far.test:443"),
    "misuse": exchange("/misuse", lambda answer: answer.body == pattern(8), ["misuse=OOWH-OW3W05W-OOtt", "stopped=peer 0", "requests=1 cancelled=0 open=0"],
                       initial=settings(section=60000)),
}


def ping():
    """PING of the program. Its answer has to have the same octets, and another one is no answer."""
    with Program(True, flags=1) as program:
        wire = program.connect()
        while not (questions := [item for item in wire.control if item.kind == PING]):
            wire.take(wire.frame())
        wire.send(frame(PING, 0, questions[0].body, 1))
        assert program.wait_for("ping"), program.lines
        wire.send(wire.request(1, "/ping"))
        question = wire.wait(PING)
        expect(question.flags, 0)
        wire.send(frame(PING, 0, bytes(8), 1))
        expect(wire.quiet(), [])
        wire.send(frame(PING, 0, question.body, 1))
        expect(wire.collect(1)[0].status, "200")
        end_client(wire)
        expect(program.finish(), ["ping", "stopped=peer 0", "requests=1 cancelled=0 open=0"])


def one_record():
    """HEADERS and the first DATA leave in one TLS record."""
    with Program(True) as program:
        wire = program.connect()
        for sid, path in ((1, "/small"), (3, "/bytes/100000"), (5, "/stream/9")):
            wire.send(wire.request(sid, path))
            # OpenSSL returns at most one record for each call.
            first = wire.fill(5)
            size = 9 + int.from_bytes(first[:3], "big")
            assert len(first) > size + 9 and first[size + 3] == DATA, (path, first[:200])
            assert len(first) <= 16384
            wire.collect(sid)
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=3 cancelled=0 open=0"])


def latency():
    """Small answers do not wait for the acknowledgment of the client's kernel."""
    with Program(True) as program:
        wire = program.connect()
        times = []
        for index in range(100):
            began = time.perf_counter()
            wire.works(2 * index + 1)
            times.append(time.perf_counter() - began)
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=100 cancelled=0 open=0"])
        assert statistics.median(times) < 0.02, statistics.median(times)


def keep_content():
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/keep", "POST", end=False))
        answer = wire.collect(1)[0]
        expect((answer.status, bytes(answer.body), answer.reset), ("200", SMALL, None))
        wire.send(data(1, pattern(200_000), True))
        assert program.wait_for("late=200000 right"), program.lines
        end_client(wire)
        expect(program.finish(), ["late=200000 right", "stopped=peer 0", "requests=1 cancelled=0 open=0"])


def tunnel_trailers():
    """A tunnel ends with DATA only (RFC 9113 section 8.5)."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, method="CONNECT", end=False, authority="far.test:443"), blocks(1, wire.encoder.encode([("x-a", "b")]), True))
        expect(wire.collect(1)[0].reset, 1)
        wire.works(3)
        end_client(wire)
        expect(program.finish(), ["malformed=1 0", "stopped=peer 0", "requests=2 cancelled=1 open=0"])


# ---- Flow control

def windows_of_streams():
    """The response follows the windows of its stream, also below zero (RFC 9113 section 6.9.2)."""
    with Program(True) as program:
        wire = program.connect(initial=settings(window=10))
        answer = wire.answers[1]
        wire.send(wire.request(1, "/bytes/100"))
        wire.quiet()
        expect(len(answer.body), 10)
        wire.send(frame(WINDOW, 1, word(15)))
        wire.quiet()
        expect(len(answer.body), 25)
        # The new initial window takes ten octets away, so the first eight of these give nothing.
        wire.send(frame(SETTINGS, 0, settings(window=0)), frame(WINDOW, 1, word(8)))
        wire.quiet()
        expect(len(answer.body), 25)
        wire.send(frame(WINDOW, 1, word(5)))
        wire.quiet()
        expect(len(answer.body), 28)
        wire.send(frame(SETTINGS, 0, settings(window=1000)))
        wire.collect(1)
        assert answer.body == pattern(100), answer
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])


def window_of_connection():
    with Program(True) as program:
        wire = program.connect(credit=0)
        wire.send(wire.request(1, "/bytes/60000"), wire.request(3, "/bytes/60000"))
        wire.quiet()
        expect(len(wire.answers[1].body) + len(wire.answers[3].body), 65535)
        # A complete answer without content needs no window.
        expect(wire.ask(5, "/status/204").status, "204")
        wire.send(frame(WINDOW, 0, word(200_000)))
        first, second = wire.collect(1, 3)
        assert first.body == second.body == pattern(60000)
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=3 cancelled=0 open=0"])


def large_windows():
    """The sum of the initial window and the credit of a stream has the limit 2^31-1."""
    with Program(True) as program:
        wire = program.connect(initial=settings(window=1000))
        wire.send(wire.request(1, "/hold", "POST", end=False), frame(WINDOW, 1, word((1 << 31) - 1 - 1000)))
        wire.works(3)
        # Another stream may have more credit now, and the first one is over.
        wire.send(frame(RESET, 1, word(8)), frame(SETTINGS, 0, settings(window=(1 << 31) - 1)))
        wire.works(5)
        wire.send(wire.request(7, "/hold", "POST", end=False), frame(WINDOW, 7, word(1)))
        expect(wire.collect(7)[0].reset, 3)
        wire.works(9)
        end_client(wire)
        expect(program.finish(), ["reset=1 8", "malformed=7 0", "stopped=peer 0", "requests=5 cancelled=2 open=0"])


def settings_overflow():
    """A new initial window that makes the window of an open stream too large."""
    with Program(True) as program:
        wire = program.connect(initial=settings(window=1000))
        wire.send(wire.request(1, "/hold", "POST", end=False), frame(WINDOW, 1, word(5000)), frame(SETTINGS, 0, settings(window=(1 << 31) - 1000)))
        goaway(wire, 3, 1)
        expect(program.finish(), ["disconnected=1 0", "stopped=local 3", "requests=1 cancelled=1 open=0"])


def unread_stream():
    """A request that the program does not read stops itself, but no other one."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold", "POST", end=False), data(1, pattern(262_144)))
        sid, left = 3, 2_000_000
        wire.send(wire.request(sid, "/echo", "POST", end=False))
        credit, stream = 1_048_576 - 262_144, 262_144
        sent = 0
        while sent < left:
            size = min(16384, credit, stream, left - sent)
            if size:
                wire.send(data(sid, pattern(size, sent)))
                sent, credit, stream = sent + size, credit - size, stream - size
                continue
            item = wire.wait(WINDOW)
            assert item.sid in (0, sid), item
            amount = int.from_bytes(item.body, "big")
            if item.sid:
                stream += amount
            else:
                credit += amount
        wire.send(data(sid, b"", True))
        assert wire.collect(sid)[0].body == pattern(left)
        assert not [item for item in wire.control if item.kind == WINDOW and item.sid == 1]
        wire.send(wire.request(5, "/release"))
        # Now the program reads the first request.
        while not [item for item in wire.control if item.kind == WINDOW and item.sid == 1]:
            wire.take(wire.frame())
        wire.send(data(1, pattern(1000, 262_144), True))
        expect(bytes(wire.collect(1)[0].body), b"263144 right")
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=3 cancelled=0 open=0"])


def stream_window():
    """More than the window of a stream ends only this one."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold", "POST", end=False), data(1, bytes(262_144)), data(1, b"x"))
        expect(wire.collect(1)[0].reset, 3)
        wire.works(3)
        end_client(wire)
        expect(program.finish(), ["malformed=1 0", "stopped=peer 0", "requests=2 cancelled=1 open=0"])


def small_windows():
    """Windows of one octet and buffers of one octet still move everything."""
    with Program(True, window=1, total=65535, held=1, heldtotal=1) as program:
        wire = program.connect(initial=settings(window=3))
        expect(wire.settings[4], 1)
        wire.send(wire.request(1, "/echo", "POST", end=False))
        content, sent, credit = pattern(300), 0, 1
        answer = wire.answers[1]
        while sent < len(content) or not answer.ended:
            if credit and sent < len(content):
                wire.send(frame(DATA, 1, content[sent:sent + 1], 1 if sent + 1 == len(content) else 0))
                sent, credit = sent + 1, credit - 1
                continue
            item = wire.frame()
            wire.take(item)
            if item.kind == WINDOW and item.sid == 1:
                credit += int.from_bytes(item.body, "big")
            if item.kind == DATA and item.body:
                wire.send(frame(WINDOW, 1, word(len(item.body))))
        assert answer.body == content, answer
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])


def padding():
    """Padding uses the windows and is given back."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/count", "POST", end=False))
        content, total, stream = pattern(20000), 1_048_576, 262_144
        for at in range(0, 20000, 2):
            while total < 258 or stream < 258:
                item = wire.wait(WINDOW)
                if item.sid:
                    stream += int.from_bytes(item.body, "big")
                else:
                    total += int.from_bytes(item.body, "big")
            wire.send(frame(DATA, 1, b"\xff" + content[at:at + 2] + bytes(255), 9 if at == 19998 else 8))
            total, stream = total - 258, stream - 258
        expect(bytes(wire.collect(1)[0].body), b"20000 right")
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])


def only_padding():
    """Frames without content use up the window of a stream. The client gets credit for them like for any other."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/count", "POST", end=False), frame(DATA, 1, b"\xff" + bytes(255), 8) * 1024)
        assert int.from_bytes(wire.wait(WINDOW, 1).body, "big") >= 131_072
        wire.send(data(1, pattern(100), True))
        expect(bytes(wire.collect(1)[0].body), b"100 right")
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])


def given_back(size, step, stream=65535):
    """The client reads the content in small steps and gives back each of them, on the connection and on the stream."""
    def case():
        with Program(True) as program:
            wire = program.connect(initial=settings(window=stream), credit=0)
            wire.send(wire.request(1, f"/bytes/{size}"))
            answer = wire.answers[1]
            while not answer.ended:
                item = wire.frame()
                wire.take(item)
                if item.kind == DATA and item.body:
                    wire.send(credit_in_steps(1, len(item.body), step))
            assert answer.body == pattern(size), len(answer.body)
            end_client(wire)
            expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])
    return case


def beside_downloads():
    """20 downloads have room for a long time. A small request and a reset meanwhile reach the program, and PING is answered."""
    with Program(True) as program:
        wire = program.connect(initial=settings(window=4 << 20))
        wire.send(*(wire.request(sid, "/bytes/20000000") for sid in range(1, 41, 2)))
        octets, is_answered = 0, False
        while octets < 2_000_000:
            item = wire.frame()
            octets += len(item.body) if item.kind == DATA else wire.take(item) or 0
        octets = 0
        wire.send(frame(PING, 0, bytes(8)), frame(RESET, 1, word(8)), wire.request(41))
        while not (is_answered and wire.answers[41].ended and "reset=1 8" in program.lines):
            item = wire.frame()
            if item.kind != DATA or item.sid == 41:
                wire.take(item)
            octets, is_answered = octets + len(item.body), is_answered or item.kind == PING
            assert octets < 30_000_000, (is_answered, wire.answers[41], program.lines)
        expect(bytes(wire.answers[41].body), SMALL)
        # The client wants nothing of the others any more.
        wire.send(*(frame(RESET, sid, word(8)) for sid in range(3, 41, 2)), wire.request(43))
        while not wire.answers[43].ended:
            item = wire.frame()
            if item.kind != DATA or item.sid == 43:
                wire.take(item)
            octets += len(item.body)
        assert octets < 60_000_000, octets
        end_client(wire)
        expect(program.finish(), [f"reset={sid} 8" for sid in range(1, 21, 2)] + ["stopped=peer 0", "requests=22 cancelled=20 open=0"])


def beside_credit():
    """The client gives credit in a record for every 4,096 octets, as Go does. A request behind those records does not wait for the downloads."""
    with Program(True) as program:
        wire = program.connect(initial=settings(window=4 << 20))
        wire.send(*(wire.request(sid, "/bytes/20000000") for sid in range(1, 41, 2)))
        octets, asked = 0, None
        while not wire.answers[41].ended:
            item = wire.frame()
            if item.kind != DATA or item.sid == 41:
                wire.take(item)
                continue
            octets += len(item.body)
            for at in range(0, len(item.body), 4096):
                wire.send(frame(WINDOW, item.sid, word(min(4096, len(item.body) - at))))
            if asked is None and octets >= 40_000_000:
                asked = octets
                wire.send(wire.request(41))
            assert octets < 60_000_000, octets
        expect(bytes(wire.answers[41].body), SMALL)
        wire.send(*(frame(RESET, sid, word(8)) for sid in range(1, 41, 2)), wire.request(43))
        while not wire.answers[43].ended:
            item = wire.frame()
            if item.kind != DATA or item.sid == 43:
                wire.take(item)
        end_client(wire)
        expect(program.finish(), [f"reset={sid} 8" for sid in range(1, 21, 2)] + ["stopped=peer 0", "requests=22 cancelled=20 open=0"])


def both_directions(size, **settings_of_program):
    """The client writes without reading until nothing moves any more. Then it reads."""
    def case():
        with Program(True, **settings_of_program) as program:
            wire = program.connect()
            wire.send(wire.request(1, "/echo", "POST", end=False))
            content, sent, total, stream = pattern(size), 0, 1_048_576, 262_144
            total, stream = settings_of_program.get("total", total), settings_of_program.get("window", stream)
            answer = wire.answers[1]
            while sent < size or not answer.ended:
                part = min(16384, total, stream, size - sent)
                if part and sent < size:
                    wire.send(frame(DATA, 1, content[sent:sent + part], 1 if sent + part == size else 0))
                    sent, total, stream = sent + part, total - part, stream - part
                    continue
                item = wire.frame()
                wire.take(item)
                if item.kind == WINDOW and item.sid:
                    stream += int.from_bytes(item.body, "big")
                elif item.kind == WINDOW:
                    total += int.from_bytes(item.body, "big")
            assert answer.body == content, len(answer.body)
            end_client(wire)
            expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])
    return case


# ---- Many requests

def parallel():
    """100 responses at once, whose frames alternate."""
    with Program(True) as program:
        wire = program.connect(credit=0)
        expect(wire.settings[3], 100)
        sids = range(1, 201, 2)
        wire.send(b"".join(wire.request(sid, f"/bytes/{500000 + sid}") for sid in sids))
        # The first window is only enough for one of them.
        wire.quiet()
        wire.send(frame(WINDOW, 0, word(WIDE)))
        first = {}
        while len(first) < 100:
            item = wire.frame()
            wire.take(item)
            if item.kind == DATA:
                first.setdefault(item.sid, len([sid for sid in sids if wire.answers[sid].ended]))
        # Each had its turn before the first one was complete.
        expect(max(first.values()), 0)
        for sid, answer in zip(sids, wire.collect(*sids)):
            assert answer.body == pattern(500000 + sid), sid
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=100 cancelled=0 open=0"])


def too_many():
    with Program(True, streams=3) as program:
        wire = program.connect()
        expect(wire.settings[3], 3)
        wire.send(*(wire.request(sid, "/hold", "POST", end=False) for sid in (1, 3, 5, 7)))
        expect(wire.collect(7)[0].reset, 7)
        wire.send(data(7, b"late"), frame(RESET, 3, word(8)))
        wire.works(9)
        # The number in GOAWAY is the last request that was accepted.
        wire.send(wire.request(11, "/hold"), wire.request(13), frame(PING, 0, b"abc"))
        goaway(wire, 6, 11)
        lines = program.finish()
        expect(lines[-2:], ["stopped=local 6", "requests=5 cancelled=4 open=0"])


def refused_last():
    """The last stream was refused, so GOAWAY does not name it as processed."""
    with Program(True, streams=1) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold"), wire.request(3))
        expect(wire.collect(3)[0].reset, 7)
        wire.send(frame(PING, 0, b"abc"))
        goaway(wire, 6, 1)
        expect(program.finish(), ["disconnected=1 0", "stopped=local 6", "requests=1 cancelled=1 open=0"])


# ---- Limits against abuse

def flood(wire, first, packet, count):
    """Sends until everything has left or the program has closed. The answers are read on another thread."""
    def push():
        try:
            wire.send(first)
            for index in range(count):
                wire.send(packet(index) if callable(packet) else packet)
        except (OSError, ValueError):
            pass
    thread = threading.Thread(target=push, daemon=True)
    thread.start()
    return thread


def goaway_after_flood(program, wire, requests=None, code=11):
    item = wire.wait(GOAWAY, timeout=15)
    expect(struct.unpack("!I", item.body[4:8])[0], code)
    wire.sock.close()
    lines = program.finish()
    assert f"stopped=local {code}" in lines, lines
    if requests is not None:
        assert lines[-1].startswith(f"requests={requests} "), lines


def attack(packet, count, first=b"", requests=None):
    """Work without a use ends the connection (RFC 9113 section 10.5)."""
    def case():
        with Program(True) as program:
            wire = program.connect()
            flood(wire, first(wire) if callable(first) else first, (lambda index: packet(wire, index)) if callable(packet) else packet, count)
            goaway_after_flood(program, wire, requests)
    return case


POST = b"\x83\x87\x04\x05/hold\x01\x09peer.test"
ATTACKS = {
    # CVE-2023-44487 and CVE-2025-8671.
    "rapid-reset": attack(lambda wire, index: frame(HEADERS, 2 * index + 1, POST, 4) + frame(RESET, 2 * index + 1, word(8)), 4000),
    "made-reset": attack(lambda wire, index: frame(HEADERS, 2 * index + 1, POST, 4) + frame(WINDOW, 2 * index + 1, word(0)), 4000),
    "malformed": attack(lambda wire, index: frame(HEADERS, 2 * index + 1, b"\x82", 5), 4000, requests=0),
    # CVE-2019-9513, 9515, 9517 and 9518 and their relatives.
    "ping": attack(frame(PING, 0, bytes(8)) * 1000, 100),
    "ping-answers": attack(frame(PING, 0, bytes(8), 1) * 1000, 100),
    "settings": attack(frame(SETTINGS, 0) * 1000, 100),
    "settings-large": attack(frame(SETTINGS, 0, settings(window=1) * 2700), 200, requests=1,
                             first=lambda wire: wire.request(1, "/hold", "POST", end=False)),
    "priority": attack(frame(PRIORITY, 1, bytes(5)) * 1000, 100),
    "window": attack(frame(WINDOW, 0, word(1)) * 1000, 100),
    "window-of-stream": attack(frame(WINDOW, 1, word(1)) * 1000, 100, first=lambda wire: wire.request(1, "/hold", "POST", end=False), requests=1),
    "empty-continuation": attack(frame(CONTINUATION, 1) * 1000, 100, first=frame(HEADERS, 1, POST), requests=0),
    "resets-of-closed-stream": attack(frame(RESET, 1, word(8)) * 1000, 100, first=lambda wire: wire.request(1)),
    "goaway": attack(frame(GOAWAY, 0, word(0, 0)) * 1000, 100),
    "unknown": attack(frame(99, 0) * 1000, 100),
    "empty-data": attack(frame(DATA, 1) * 1000, 100, first=lambda wire: wire.request(1, "/count", "POST", end=False), requests=1),
    "closed-stream": attack(frame(DATA, 1) * 1000, 100, first=lambda wire: wire.request(1)),
}


def unread_answers():
    """Questions whose answers are not read (CVE-2019-9512), while the program is busy with one response."""
    with Program(True) as program:
        wire = program.connect()
        # The buffers of both kernels fill, so the answers have to wait in the program.
        wire.send(wire.request(1, "/bytes/50000000"))
        time.sleep(0.5)
        flood(wire, b"", frame(PING, 0, bytes(8)) * 100, 100)
        assert program.wait_for("stopped=local 11"), program.lines
        wire.sock.close()
        expect(program.finish()[-3:], ["disconnected=1 0", "stopped=local 11", "requests=1 cancelled=1 open=0"])


def paid_pings():
    """Many more frames than an attack may have, but one after the other or together with content."""
    with Program(True) as program:
        wire = program.connect()
        for _ in range(3000):
            wire.send(frame(PING, 0, b"question"))
            item = wire.frame()
            assert (item.kind, item.flags) == (PING, 1), item
        # A client that gives credit for each frame that it gets.
        wire.send(wire.request(1, "/bytes/8000000"))
        answer, count = wire.answers[1], 0
        while not answer.ended:
            item = wire.frame()
            wire.take(item)
            if item.kind == DATA:
                wire.send(frame(WINDOW, 0, word(1)), frame(WINDOW, 0, word(1)), frame(PING, 0, bytes(8), 1))
                count += 3
        assert answer.body == pattern(8_000_000)
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])


def paid_resets():
    """A client that gives up every second request, and more than 1,000 in all."""
    with Program(True) as program:
        wire = program.connect()
        for round in range(30):
            base = 200 * round
            wire.send(b"".join(wire.request(base + 2 * index + 1, "/hold" if index % 2 else "/small") + (frame(RESET, base + 2 * index + 1, word(8)) if index % 2 else b"")
                               for index in range(100)))
            wire.collect(*(base + 2 * index + 1 for index in range(0, 100, 2)))
        end_client(wire)
        expect(program.finish()[-2:], ["stopped=peer 0", "requests=3000 cancelled=1500 open=0"])


# ---- The end of a connection

def shutdown():
    """The two steps of RFC 9113 section 6.8: a request in between is served."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold", "POST", end=False), wire.request(3, "/shutdown/10000"))
        first, question = wire.wait(GOAWAY), wire.wait(PING)
        expect((first.body, question.flags), (word(0x7FFFFFFF, 0), 0))
        wire.works(5)
        wire.send(frame(PING, 0, question.body, 1))
        expect(wire.wait(GOAWAY).body, word(5, 0))
        # This one comes too late. The client may send it again elsewhere.
        wire.send(wire.request(7), data(1, pattern(100_000), True))
        wire.send(frame(WINDOW, 7, word(5)))
        assert not wire.answers[7].heads
        # The response was held until now.
        expect(program.wait_for("nothing", 0.3), False)
        wire.send(frame(RESET, 1, word(8)))
        expect(wire.rest(), "eof")
        expect((wire.answers[3].status, wire.answers[7].heads, wire.answers[7].reset), ("200", [], None))
        wire.sock.close()
        expect(program.finish(), ["reset=1 8", "stopped=finished", "requests=3 cancelled=1 open=0"])


def shutdown_unanswered():
    """A client that does not answer PING is told the last request after two seconds."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/shutdown/10000"))
        expect(wire.wait(GOAWAY).body, word(0x7FFFFFFF, 0))
        began = time.monotonic()
        expect(wire.wait(GOAWAY).body, word(1, 0))
        assert 1.5 < time.monotonic() - began < 3.5, time.monotonic() - began
        expect(wire.rest(), "eof")
        wire.sock.close()
        expect(program.finish(), ["stopped=finished", "requests=1 cancelled=0 open=0"])


def shutdown_limit():
    """The time limit ends the requests that are still open."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold"), wire.request(3, "/shutdown/600"))
        began = time.monotonic()
        expect(wire.rest(), "eof")
        assert 0.3 < time.monotonic() - began < 3, time.monotonic() - began
        expect([item.body for item in wire.control if item.kind == GOAWAY], [word(0x7FFFFFFF, 0), word(3, 0)])
        expect(program.finish(), ["disconnected=1 0", "stopped=finished", "requests=2 cancelled=1 open=0"])


def slow_reader(size, busy):
    """Everything arrives at a client that reads slowly and still sends, although the program has ended."""
    def case():
        with Program(True) as program:
            wire = program.connect()
            wire.send(wire.request(1, f"/bytes/{size}"), wire.request(3, "/shutdown/15000"))
            question = wire.wait(PING)
            wire.send(frame(PING, 0, question.body, 1))
            answer = wire.answers[1]
            for _ in range(20):
                if answer.ended:
                    break
                wire.take(wire.frame())
                if busy:
                    # Input that the program never uses. Without care it destroys the output.
                    wire.send(frame(WINDOW, 0, word(1)) * 50)
                time.sleep(0.03)
            time.sleep(0.5)
            expect(wire.rest(), "eof")
            assert answer.ended and answer.body == pattern(size), len(answer.body)
            wire.sock.close()
            expect(program.finish(), ["stopped=finished", "requests=2 cancelled=0 open=0"])
    return case


def error_with_input():
    """The error code reaches a client that is still sending."""
    with Program(True) as program:
        wire = program.connect()
        thread = flood(wire, wire.request(1, "/count", "POST", end=False) + frame(PING, 0, b"abc"), frame(DATA, 1, bytes(1000)), 3000)
        thread.join(10)
        goaway(wire, 6, 1)
        expect(program.finish(), ["disconnected=1 0", "stopped=local 6", "requests=1 cancelled=1 open=0"])


def client_leaves():
    """GOAWAY of a client does not end its requests (RFC 9113 section 6.8)."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold", "POST", end=False), frame(GOAWAY, 0, word(0, 0) + b"bye"), data(1, pattern(50), True))
        wire.works(3)
        wire.send(wire.request(5, "/release"))
        expect(bytes(wire.collect(1)[0].body), b"50 right")
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=3 cancelled=0 open=0"])


def silent_end():
    """The connection ends also when the client does not close its side."""
    with Program(True) as program:
        wire = program.connect()
        began = time.monotonic()
        wire.send(frame(PING, 0, b"abc"))
        goaway(wire, 6, 0, close=False)
        assert time.monotonic() - began < 1, time.monotonic() - began
        expect(program.finish(), ["stopped=local 6", "requests=0 cancelled=0 open=0"])
        assert 4 < time.monotonic() - began < 7, time.monotonic() - began


def error_with_output():
    """An error while content waits for the windows leaves at once."""
    with Program(True) as program:
        wire = program.connect(initial=settings(window=1000))
        wire.send(wire.request(1, "/bytes/1000000"))
        while len(wire.answers[1].body) < 1000:
            wire.take(wire.frame())
        began = time.monotonic()
        wire.send(frame(WINDOW, 1, word(9)) + frame(PING, 0, b"abc"))
        goaway(wire, 6, 1)
        assert time.monotonic() - began < 1, time.monotonic() - began
        expect(program.finish(), ["disconnected=1 0", "stopped=local 6", "requests=1 cancelled=1 open=0"])


def client_error():
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold"), frame(GOAWAY, 0, word(0, 2)))
        began = time.monotonic()
        wire.sock.end()
        expect(program.finish(), ["disconnected=1 0", "stopped=peer 2", "requests=1 cancelled=1 open=0"])
        # The program does not wait for the end of TCP after the end of TLS.
        assert time.monotonic() - began < 2, time.monotonic() - began


def half_closed():
    """A client that closes its side still gets the response that the program has given."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/bytes/200000"), wire.request(3, "/hold"))
        wire.sock.end()
        wire.sock.tcp.shutdown(socket.SHUT_WR)
        expect(wire.rest(), "eof")
        assert wire.answers[1].ended and wire.answers[1].body == pattern(200_000), wire.answers
        expect(program.finish(), ["disconnected=3 0", "stopped=peer 0", "requests=2 cancelled=1 open=0"])


def broken_transport():
    """The client disappears without an end of TLS."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold"))
        wire.quiet(0.2)
        wire.sock.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0))
        wire.sock.close()
        lines = program.finish()
        assert lines[0] == "disconnected=1 0" and lines[1].startswith("stopped=transport") and lines[2:] == ["requests=1 cancelled=1 open=0"], lines


def early_answer(size):
    """A response before the content. The client may send all of it, but not without an end."""
    def case():
        with Program(True) as program:
            wire = program.connect()
            wire.send(wire.request(1, "/small", "POST", end=False))
            answer = wire.collect(1)[0]
            expect((answer.status, bytes(answer.body)), ("200", SMALL))
            total, stream, sent = 1_048_576, 262_144, 0
            while sent < size and answer.reset is None:
                part = min(16384, total, stream, size - sent)
                if part:
                    wire.send(frame(DATA, 1, bytes(part), 1 if sent + part == size else 0))
                    sent, total, stream = sent + part, total - part, stream - part
                    continue
                item = wire.frame()
                wire.take(item)
                if item.kind == WINDOW and item.sid:
                    stream += int.from_bytes(item.body, "big")
                elif item.kind == WINDOW:
                    total += int.from_bytes(item.body, "big")
            wire.works(3)
            expect(answer.reset, 0 if size > 1 << 20 else None)
            end_client(wire)
            expect(program.finish(), ["stopped=peer 0", "requests=2 cancelled=0 open=0"])
    return case


def early_answer_time():
    """A client that stops sending without ending its side is asked to after two seconds."""
    with Program(True) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/small", "POST", end=False), data(1, b"abc"))
        began = time.monotonic()
        wire.collect(1)
        expect(int.from_bytes(wire.wait(RESET).body, "big"), 0)
        assert 1.5 < time.monotonic() - began < 3.5, time.monotonic() - began
        wire.works(3)
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=2 cancelled=0 open=0"])


# ---- Deadlines

def pieces(slice, flags=0):
    """Frames and TLS records arrive in pieces while each call of `next` ends after a short time."""
    def case():
        with Program(True, slice=slice, flags=flags) as program:
            wire = program.connect(start=False)
            content = pattern(3000)
            octets = PREFACE + frame(SETTINGS, 0, settings(window=WIDE)) + wire.request(1, "/echo", "POST", end=False) + data(1, content, True)
            # Three records whose borders are in the middle of frames, each in pieces on the transport.
            for start, end in ((0, 40), (40, 90), (90, len(octets))):
                record = wire.sock.record(octets[start:end])
                step = max(1, len(record) // 6)
                for at in range(0, len(record), step):
                    wire.sock.tcp.sendall(record[at:at + step])
                    time.sleep(0.015)
            assert wire.collect(1)[0].body == content, wire.answers
            end_client(wire)
            expect(program.finish(), (["cancelled"] if flags & 16 else []) + ["stopped=peer 0", "requests=1 cancelled=0 open=0"])
    return case


def stalled_response():
    """A client that gives no credit loses the request, not the connection."""
    with Program(True, stall=800) as program:
        wire = program.connect(initial=settings(window=100))
        began = time.monotonic()
        # The program has not written all of this response.
        expect(wire.ask(1, "/bytes/1000000").reset, 8)
        assert 0.6 < time.monotonic() - began < 2.5, time.monotonic() - began
        # It is done with this one, so it does not learn of the end.
        expect(wire.ask(3, "/bytes/1000").reset, 8)
        wire.works(5)
        end_client(wire)
        expect(program.finish(), ["stalled=1 0", "stopped=peer 0", "requests=3 cancelled=1 open=0"])


def stalled_upload():
    """A client that sends nothing more. A tunnel may be quiet for longer."""
    with Program(True, stall=800) as program:
        wire = program.connect()
        wire.send(wire.request(1, method="CONNECT", end=False, authority="far.test:443"), wire.request(3, "/count", "POST", end=False), data(3, b"abc"))
        expect(wire.collect(3)[0].reset, 8)
        wire.send(data(1, b"still here", True))
        expect(bytes(wire.collect(1)[0].body), b"still here")
        end_client(wire)
        expect(program.finish(), ["stalled=3 0", "stopped=peer 0", "requests=2 cancelled=1 open=0"])


def slow_program():
    """20 requests that have arrived completely, for a program that needs a fifth of the time limit for each event."""
    with Program(True, stall=800, flags=8, millis=40000) as program:
        wire = program.connect()
        sids = range(1, 41, 2)
        wire.send(b"".join(wire.request(sid, "/count", "POST", end=False) for sid in sids))
        time.sleep(0.4)
        wire.send(b"".join(data(sid, b"abc", True) for sid in sids))
        answers = wire.collect(*sids)
        expect([answer.reset for answer in answers], [None] * 20)
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=20 cancelled=0 open=0"])


def in_turn():
    """20 requests whose content comes one after the other. Most of them wait much longer than the limit for their turn."""
    with Program(True, stall=800) as program:
        wire = program.connect()
        sids = range(1, 41, 2)
        wire.send(b"".join(wire.request(sid, "/count", "POST", end=False) for sid in sids))
        for sid in sids:
            for start in (0, 1000, 2000):
                time.sleep(0.04)
                wire.send(data(sid, pattern(1000, start), start == 2000))
        expect([(answer.reset, bytes(answer.body)) for answer in wire.collect(*sids)], [(None, b"3000 right")] * 20)
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=20 cancelled=0 open=0"])


def behind_unread():
    """The program does not read the first request, which uses up the window of the connection. So the client cannot send the other one."""
    with Program(True, window=65535, total=65535, stall=600) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/hold", "POST", end=False), data(1, pattern(65_535), True), wire.request(3, "/count", "POST", end=False))
        wire.quiet(1.5)
        expect(wire.answers[3].reset, None)
        wire.send(wire.request(5, "/release"))
        wire.wait(WINDOW, 0)
        wire.send(data(3, pattern(8), True))
        expect([bytes(answer.body) for answer in wire.collect(1, 3, 5)], [b"65535 right", b"8 right", SMALL])
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=3 cancelled=0 open=0"])


def once():
    """A program that reads 4,000 octets once for each event gets all of the content."""
    with Program(True, flags=64) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/count", "POST", end=False), wire.request(3, "/echo", "POST", end=False), wire.request(5, "/keep", "POST", end=False),
                  *(data(sid, pattern(50_000), True) for sid in (1, 3, 5)))
        answers = wire.collect(1, 3, 5)
        expect([bytes(answer.body) for answer in answers], [b"50000 right", pattern(50_000), SMALL])
        assert program.wait_for("late=50000 right", 5), program.lines
        end_client(wire)
        expect(program.finish(), ["late=50000 right", "stopped=peer 0", "requests=3 cancelled=0 open=0"])


def many_downloads():
    """A client reads 100 responses at a constant rate. Each one waits much longer than the limit for its turn."""
    with Program(True, stall=1000) as program:
        wire = program.connect(credit=0)
        sids = range(1, 201, 2)
        wire.send(b"".join(wire.request(sid, "/bytes/40000") for sid in sids))
        got = 0
        while not all(wire.answers[sid].ended or wire.answers[sid].reset is not None for sid in sids):
            item = wire.frame()
            wire.take(item)
            if item.kind == DATA:
                got += len(item.body)
                if got >= 32_768:
                    time.sleep(0.05)
                    wire.send(frame(WINDOW, 0, word(got)))
                    got = 0
        expect([sid for sid in sids if wire.answers[sid].reset is not None], [])
        assert all(wire.answers[sid].body == pattern(40_000) for sid in sids)
        end_client(wire)
        expect(program.finish(), ["stopped=peer 0", "requests=100 cancelled=0 open=0"])


def stalled_connection():
    """A client that reads nothing at all."""
    with Program(True, stall=800) as program:
        wire = program.connect()
        wire.send(wire.request(1, "/bytes/50000000"))
        assert program.wait_for("stopped=stalled", 8), program.lines
        wire.sock.close()
        lines = program.finish()
        expect((lines[0], lines[-1]), ("disconnected=1 0", "requests=1 cancelled=1 open=0"))


# ---- The handshake

def wrong_protocol():
    with Program(True) as program:
        context = ssl.create_default_context(cafile=str(IDENTITY.root))
        context.set_alpn_protocols(["http/1.1"])
        with socket.create_connection(("127.0.0.1", program.port), timeout=10) as tcp:
            incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
            channel = context.wrap_bio(incoming, outgoing, server_hostname="peer.test")
            try:
                channel.do_handshake()
            except ssl.SSLWantReadError:
                tcp.sendall(outgoing.read())
            expect(peer.exactly(tcp, 7), b"\x15\x03\x03\x00\x02\x02\x78")
        expect(program.finish(), ["tls-error=local 120"])


def no_protocol():
    """A client without ALPN gets the alert no_application_protocol, too."""
    with Program(True) as program:
        context = ssl.create_default_context(cafile=str(IDENTITY.root))
        with socket.create_connection(("127.0.0.1", program.port), timeout=10) as tcp:
            try:
                with context.wrap_socket(tcp, server_hostname="peer.test") as channel:
                    expect(channel.recv(1), b"")
            except (ssl.SSLError, ConnectionError):
                pass
        lines = program.finish()
        assert lines in (["tls-error=local 120"], ["http2-error=local 120"]), lines


CASES = {f"server: {name}": broken(*values) for name, values in BROKEN.items()}
CASES |= {f"server: open {name}": opened(*values) for name, values in OPENED.items()}
CASES |= {f"server: malformed {name}": refused(**options) for name, options in MALFORMED.items()}
CASES |= {f"server: message {name}": case for name, case in MESSAGES.items()}
CASES |= {f"server: attack {name}": case for name, case in ATTACKS.items()}
CASES |= {
    "server: preface": preface,
    "server: settings missing": settings_first(frame(PING, 0, bytes(8))),
    "server: settings ack first": settings_first(frame(SETTINGS, 0, flags=1)),
    "server: lower number": lower_number,
    "server: ignored frames": tolerated,
    "server: content too short": content_length(b"abc", True),
    "server: content too long": content_length(b"abcde", False),
    "server: trailers with pseudo field": stream_error(lambda wire: wire.reply(1, end=True), 1),
    "server: trailers without end": stream_error(lambda wire: blocks(1, wire.encoder.encode([("x-a", "b")])), 1),
    "server: stream credit": stream_error(frame(WINDOW, 1, word((1 << 31) - 1)), 3),
    "server: stream credit zero": stream_error(frame(WINDOW, 1, word(0)), 1),
    "server: large trailers": stream_error(lambda wire: blocks(1, wire.encoder.encode([("x-a", "b" * 20000)]), True), 11),
    "server: data after end": after_end(lambda wire: data(1, b"x")),
    "server: head after end": after_end(lambda wire: wire.request(1)),
    "server: reset by client": reset_by_client,
    "server: late frames": late_frames,
    "server: late small frames": late_pieces,
    "server: closed stream": closed_stream,
    "server: reset during response": reset_during_response,
    "server: head too large": fields_above([("x-large", "v" * 20000)]),
    "server: head far too large": fields_above([(f"x-large-{index}", "v" * 9000) for index in range(20)]),
    "server: head with too many fields": fields_above([(f"x-{index}", "v") for index in range(130)], fields=128),
    "server: head near the limit": head_accepted([("x-large", "X" * 15800)]),
    "server: host in another case": head_accepted([("host", "PEER.test")]),
    "server: cookie in many fields": head_accepted([("cookie", f"a{index}=b") for index in range(200)], fields=16),
    "server: head in many frames": split_head,
    "server: head without end": endless_head,
    "server: empty continuation": empty_continuation,
    "server: large response head": large_response(60000),
    "server: response head above limit": large_response(60000, 30000),
    "server: ping": ping,
    "server: one record": one_record,
    "server: latency": latency,
    "server: content after response": keep_content,
    "server: tunnel with trailers": tunnel_trailers,
    "server: windows of streams": windows_of_streams,
    "server: window of connection": window_of_connection,
    "server: large windows": large_windows,
    "server: settings overflow": settings_overflow,
    "server: unread stream": unread_stream,
    "server: stream window exceeded": stream_window,
    "server: windows of one octet": small_windows,
    "server: padding": padding,
    "server: only padding": only_padding,
    "server: download by a client that gives back 10 octets at a time": given_back(400_000, 10),
    "server: download by a client with a window of one octet": given_back(10_000, 1, 1),
    "server: small request beside downloads": beside_downloads,
    "server: small request behind credit in many records": beside_credit,
    "server: both directions": both_directions(3_000_000),
    "server: both directions with small windows": both_directions(400_000, window=5000, total=65535, held=3000, heldtotal=9000),
    "server: 100 streams": parallel,
    "server: too many streams": too_many,
    "server: refused stream is not the last": refused_last,
    "server: attack unread-answers": unread_answers,
    "server: useful pings": paid_pings,
    "server: useful resets": paid_resets,
    "server: shutdown": shutdown,
    "server: shutdown without answer": shutdown_unanswered,
    "server: shutdown limit": shutdown_limit,
    "server: slow reader": slow_reader(2_000_000, False),
    "server: slow reader that sends": slow_reader(300_000, True),
    "server: error with unread input": error_with_input,
    "server: error with waiting output": error_with_output,
    "server: client leaves": client_leaves,
    "server: client does not close": silent_end,
    "server: client reports error": client_error,
    "server: half closed": half_closed,
    "server: broken transport": broken_transport,
    "server: early answer": early_answer(900_000),
    "server: early answer, endless content": early_answer(10_000_000),
    "server: early answer, silent client": early_answer_time,
    "server: pieces": pieces(5),
    "server: pieces with past deadlines": pieces(7, 32),
    "server: pieces after cancellation": pieces(20, 16),
    "server: stalled response": stalled_response,
    "server: stalled upload": stalled_upload,
    "server: slow program": slow_program,
    "server: many slow downloads": many_downloads,
    "server: requests in turn": in_turn,
    "server: request behind unread content": behind_unread,
    "server: one read for each event": once,
    "server: stalled connection": stalled_connection,
    "server: wrong protocol": wrong_protocol,
    "server: no protocol": no_protocol,
}
