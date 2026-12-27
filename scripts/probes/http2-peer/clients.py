"""Cases for the client of the probe. A scripted server sends each octet, also wrong ones."""
import socket, struct, time
from support import *
from servers import expect, flood, goaway

frames = settings

GET = ("GET", "/bytes/8", 0, "s")


def leave(wire):
    """Reads up to the end that the client gives after its last job."""
    expect(wire.rest(), "eof")
    ends = [item.body for item in wire.control if item.kind == GOAWAY]
    expect(ends, [word(0, 0)])
    wire.sock.close()


def answer(wire, sid, size=8, status="200", end=True, extra=(), start=0):
    """A response with the content that the program expects."""
    wire.send(wire.reply(sid, status, extra), data(sid, pattern(size, start), end))


# ---- Errors of the connection

def broken(packet, code, start=True):
    def case():
        with Program(False, [GET]) as program:
            wire = program.accept(start=start)
            if start:
                wire.asked(1)
            wire.send(packet)
            goaway(wire, code, 0)
            lines = program.finish()
            expect(lines[-2:], ["0 0 0 0 right disconnected", f"stopped=local {code}"])
            assert lines[:-2] in ([], ["goaway"]), lines
    return case


BROKEN = {
    "push": (frame(PUSH, 1, word(2), 4), 1),
    "even stream": (frame(HEADERS, 2, b"\x88", 5), 1),
    "idle stream": (frame(HEADERS, 3, b"\x88", 5), 1),
    "idle data": (frame(DATA, 3, b"x"), 1),
    "settings push": (frame(SETTINGS, 0, settings(push=1)), 1),
    "hpack": (frame(HEADERS, 1, b"\xff\xff\xff\xff\xff\xff", 5), 9),
    "goaway rising": (frame(GOAWAY, 0, word(1, 0)) + frame(GOAWAY, 0, word(3, 0)), 1),
}


def settings_first():
    with Program(False, [GET]) as program:
        wire = program.accept(start=False)
        expect(peer.exactly(wire.sock, len(PREFACE)), PREFACE)
        wire.send(frame(PING, 0, bytes(8)))
        goaway(wire, 1, 0)
        expect(program.finish(), ["0 0 0 0 right disconnected", "stopped=local 1"])


def flooded(packet, first=b"", count=100):
    """Frames that change nothing for a message, 1,000 in each packet. Stream 1 is open, and 3 as well unless `first` ends it."""
    def case():
        with Program(False, [("GET", "/hold", 0, "s")] * 2) as program:
            wire = program.accept()
            wire.asked(3)
            flood(wire, first, packet * 1000, count)
            expect(struct.unpack("!I", wire.wait(GOAWAY).body[4:8])[0], 11)
            wire.sock.close()
            expect(program.finish()[-1], "stopped=local 11")
    return case


# ---- Errors of one response

def malformed(packet, how="malformed", code=1, status=0, received=0, **settings):
    """The response cannot be used, but the next request works, also with the same tables."""
    def case():
        with Program(False, [GET, ("GET", "/bytes/20", 0, "sq")], **settings) as program:
            wire = program.accept()
            wire.asked(1)
            wire.send(packet(wire))
            while wire.answers[1].reset is None:
                wire.take(wire.frame())
            expect(wire.answers[1].reset, code)
            wire.asked(3)
            answer(wire, 3, 20)
            leave(wire)
            expect(program.finish(), [f"0 {status} 0 {received} right {how}", "1 200 0 20 right complete", "stopped=finished"])
    return case


MALFORMED = {
    "data first": malformed(lambda wire: data(1, b"x", True)),
    "status 101": malformed(lambda wire: wire.reply(1, "101")),
    "status 099": malformed(lambda wire: wire.reply(1, "099", end=True)),
    "no status": malformed(lambda wire: blocks(1, wire.encoder.encode([("x-a", "b")]), True)),
    "request head": malformed(lambda wire: wire.request(1)),
    "upper case": malformed(lambda wire: wire.reply(1, extra=[("X-A", "b")], end=True)),
    "connection field": malformed(lambda wire: wire.reply(1, extra=[("connection", "close")], end=True)),
    "interim end": malformed(lambda wire: wire.reply(1, "103", end=True)),
    "length without content": malformed(lambda wire: wire.reply(1, extra=[("content-length", "1")], end=True)),
    "content too long": malformed(lambda wire: wire.reply(1, extra=[("content-length", "4")]) + data(1, pattern(5)), status=200),
    "content too short": malformed(lambda wire: wire.reply(1, extra=[("content-length", "9")]) + data(1, pattern(8), True), status=200),
    "trailers without end": malformed(lambda wire: wire.reply(1) + blocks(1, wire.encoder.encode([("x-a", "b")])), status=200),
    "trailers with status": malformed(lambda wire: wire.reply(1) + wire.reply(1, end=True), status=200),
    "large head": malformed(lambda wire: wire.reply(1, extra=[("x-first", "in the table"), ("x-large", "v" * 9000), ("x-last", "as well")], end=True), "too-large", 11, octets=5000),
}


def interims(count, allowed):
    """Interim responses are given to the program up to a limit."""
    def case():
        with Program(False, [GET], interims=allowed) as program:
            wire = program.accept()
            wire.asked(1)
            wire.send(wire.reply(1, "103", [("link", "</style.css>")]) * count)
            if count > allowed:
                while wire.answers[1].reset is None:
                    wire.take(wire.frame())
                expect(wire.answers[1].reset, 11)
                leave(wire)
                expect(program.finish(), [f"0 0 {allowed} 0 right too-large", "stopped=finished"])
                return
            answer(wire, 1)
            leave(wire)
            expect(program.finish(), [f"0 200 {count} 8 right complete", "stopped=finished"])
    return case


def large_interims():
    """The heads of interim responses wait for the program, so all of them together are limited like a section."""
    with Program(False, [GET, GET], fields=0) as program:
        wire = program.accept()
        wire.asked(3)
        wire.send(wire.reply(1, "103", [("x-large", "v" * 20_000)]) * 4)
        while wire.answers[1].reset is None:
            wire.take(wire.frame())
        expect(wire.answers[1].reset, 11)
        # The limit holds for each request, and the final head has one of its own.
        wire.send(wire.reply(3, "103", [("x-large", "v" * 20_000)]) * 3)
        answer(wire, 3, extra=[("x-large", "v" * 60_000)])
        leave(wire)
        expect(program.finish(), ["0 0 3 0 right too-large", "1 200 3 8 right complete", "stopped=finished"])


def many_fields():
    """With the usual options a head may have as many fields as fit into the size that the server learns, 32 octets for each."""
    with Program(False, [GET], fields=0) as program:
        wire = program.accept()
        wire.asked(1)
        expect(wire.settings[6], 65536)
        answer(wire, 1, extra=[(f"x-{index}", "v") for index in range(1600)])
        leave(wire)
        expect(program.finish(), ["0 200 0 8 right complete", "stopped=finished"])


def once(how):
    """A program that reads 4,000 octets once for each event gets every complete response, also after the end of the connection."""
    def case():
        with Program(False, [("GET", "/bytes/200000", 0, "s")] * 3, flags=64) as program:
            wire = program.accept()
            wire.asked(5)
            content = b"".join(wire.reply(sid) + data(sid, pattern(200_000), True) for sid in (1, 3, 5))
            last = "stopped=finished"
            if how == "error":
                wire.send(content, frame(DATA, 99, b"x"))
                goaway(wire, 1, 0)
                last = "stopped=local 1"
            elif how == "goaway":
                wire.send(content, frame(GOAWAY, 0, word(5, 2)))
                wire.sock.end()
                wire.sock.close()
                last = "stopped=peer 2"
            else:
                wire.send(content)
                leave(wire)
            lines = [line for line in program.finish() if line != "goaway"]
            expect((sorted(lines[:-1]), lines[-1]), ([f"{index} 200 0 200000 right complete" for index in range(3)], last))
    return case


def before_error(leaves):
    """What the server had sent before it broke a rule counts: a complete response, and GOAWAY for a request that it does not process."""
    def case():
        with Program(False, [("GET", "/bytes/200000", 0, "sl"), GET, GET]) as program:
            wire = program.accept()
            wire.asked(5)
            answer(wire, 1, 200_000)
            wire.send(frame(GOAWAY, 0, word(3, 0)) if leaves else b"", frame(DATA, 99, b"x"))
            goaway(wire, 1, 0)
            expect(sorted(program.finish()), sorted((["goaway"] if leaves else []) + [
                "0 200 0 200000 right complete", "1 0 0 0 right disconnected", f"2 0 0 0 right {'unprocessed' if leaves else 'disconnected'}", "stopped=local 1"]))
    return case


def never_left():
    """A request that waits for the permission of the server when the connection ends can be sent again (RFC 9113 section 8.7)."""
    with Program(False, [("GET", "/bytes/8", 0, "sb")] * 100) as program:
        wire = program.accept(initial=frames(streams=1, window=WIDE), settle=False)
        while True:
            item = wire.frame()
            wire.take(item)
            if (item.kind, item.flags) == (SETTINGS, 1):
                break
        left = len(wire.answers)
        assert left < 100, "all requests have left before the SETTINGS arrived"
        wire.sock.end()
        wire.sock.close()
        lines = program.finish()
        expect(lines, [f"{index} 0 0 0 right {'disconnected' if index < left else 'unprocessed'}" for index in range(100)] + ["stopped=finished"])


def reset(code, how, first=b"", status=0):
    def case():
        with Program(False, [GET, GET]) as program:
            wire = program.accept()
            wire.asked(3)
            wire.send(first(wire) if callable(first) else first, frame(RESET, 1, word(code)))
            answer(wire, 3)
            leave(wire)
            lines = program.finish()
            expect(sorted(lines[:2]), [f"0 {status} 0 0 right {how}", "1 200 0 8 right complete"])
            expect(lines[2:], ["stopped=finished"])
    return case


def late_frames():
    """Frames that the server has sent before it knew that the request was given up."""
    with Program(False, [("GET", "/bytes/8", 0, "sr"), ("GET", "/bytes/8", 0, "sq")]) as program:
        wire = program.accept()
        wire.asked(1)
        wire.send(wire.reply(1, extra=[("x-kept", "in the table")]))
        while wire.answers[1].reset is None:
            wire.take(wire.frame())
        expect(wire.answers[1].reset, 8)
        wire.send(data(1, bytes(500_000)), frame(WINDOW, 1, word(9)), blocks(1, wire.encoder.encode([("x-other", "also")]), True))
        wire.asked(3)
        answer(wire, 3, extra=[("x-kept", "in the table"), ("x-other", "also")])
        leave(wire)
        expect(program.finish(), ["0 200 0 0 right given-up", "1 200 0 8 right complete", "stopped=finished"])


def late_pieces():
    """The server has filled the window of a stream with small frames before it knew that the request was given up."""
    with Program(False, [("GET", "/bytes/8", 0, "sr"), GET]) as program:
        wire = program.accept()
        wire.asked(3)
        wire.send(wire.reply(1), frame(DATA, 1, bytes(10)) * (262_144 // 10))
        answer(wire, 3)
        leave(wire)
        expect(wire.answers[1].reset, 8)
        expect(sorted(program.finish()), ["0 200 0 0 right given-up", "1 200 0 8 right complete", "stopped=finished"])


def never_sent():
    """A request that is given up before it was sent does not reach the server."""
    with Program(False, [("GET", "/bytes/8", 0, "sc"), GET]) as program:
        wire = program.accept()
        wire.asked(3)
        answer(wire, 3)
        leave(wire)
        assert 1 not in wire.answers, wire.answers
        expect(program.finish(), ["0 0 0 0 right given-up", "1 200 0 8 right complete", "stopped=finished"])


# ---- Requests

def request_head():
    """What a request looks like on the wire."""
    with Program(False, [("POST", "/count?a=b", 0, "sa"), ("OPTIONS", "*", 0, "s"), ("HEAD", "/bytes/8", 0, "s")]) as program:
        wire = program.accept(settle=False)
        # The first request in its encoded form.
        while (item := wire.frame()).kind != HEADERS:
            pass
        assert (item.kind, item.flags, item.sid) == (HEADERS, 5, 1), item
        # Credentials are literals that are never indexed, with the static names 23 and 32.
        assert b"\x1f\x08" in item.body and b"\x1f\x11" in item.body, item.body
        head = dict(wire.decoder.decode(item.body))
        assert list(head)[:4] == [":method", ":scheme", ":authority", ":path"], head
        expect((head[":method"], head[":scheme"], head[":authority"], head[":path"]), ("POST", "https", "peer.test", "/count?a=b"))
        expect((head["content-length"], head["cookie"], head["authorization"]), ("0", "a=b; c=d", "Basic c2VjcmV0"))
        expect((wire.asked(3)[":path"], wire.asked(5)[":method"]), ("*", "HEAD"))
        wire.send(wire.reply(1, "204", end=True), wire.reply(3, end=True), wire.reply(5, extra=[("content-length", "8")], end=True))
        leave(wire)
        expect(program.finish(), ["0 204 0 0 right complete", "1 200 0 0 right complete", "2 200 0 0 right complete", "stopped=finished"])


def upload(size, letters, stream=65535, **settings):
    """Content that arrives completely and never exceeds a window."""
    def case():
        with Program(False, [("POST", "/count", size, letters)], **settings) as program:
            wire = program.accept(initial=b"" if stream == 65535 else frames(window=stream), credit=0, settle=False)
            head = wire.asked(1)
            expect(head.get("content-length"), None if "u" in letters else str(size))
            if "w" in letters:
                expect(head["expect"], "100-continue")
                assert not [item for item in wire.quiet() if item.kind == DATA]
                wire.send(wire.reply(1, "100"))
            # The window of the SETTINGS counts from their acknowledgement and can fall below zero.
            answer_, room, total = wire.answers[1], 65535, 65535
            while not answer_.ended:
                item = wire.frame()
                wire.take(item)
                if (item.kind, item.flags) == (SETTINGS, 1):
                    room += stream - 65535
                if item.kind == DATA:
                    room, total = room - len(item.body), total - len(item.body)
                    assert not item.body or min(room, total) >= 0, (room, total)
                while room < 5000:
                    wire.send(frame(WINDOW, 1, word(7000)))
                    room += 7000
                while total < 5000:
                    wire.send(frame(WINDOW, 0, word(7000)))
                    total += 7000
            assert answer_.body == pattern(size) and answer_.trailers == ({"x-complete": "true"} if "t" in letters else None), answer_
            answer(wire, 1)
            leave(wire)
            lines = program.finish()
            expect(lines[-2:], [f"0 200 {1 if 'w' in letters else 0} 8 right complete", "stopped=finished"])
    return case


def given_back(size, step, stream=65535):
    """The server reads the content in small steps and gives back each of them, on the connection and on the stream."""
    def case():
        with Program(False, [("POST", "/bytes/8", size, "")]) as program:
            wire = program.accept(initial=frames(window=stream), credit=0, settle=False)
            answer_ = wire.answers[1]
            while not answer_.ended:
                item = wire.frame()
                wire.take(item)
                if item.kind == DATA and item.body:
                    wire.send(credit_in_steps(1, len(item.body), step))
            assert answer_.body == pattern(size), len(answer_.body)
            answer(wire, 1)
            leave(wire)
            expect(program.finish(), ["0 200 0 8 right complete", "stopped=finished"])
    return case


def beside_uploads():
    """20 uploads have room for a long time. What the server sends meanwhile reaches the program, and PING is answered."""
    with Program(False, [GET] + [("POST", "/count", 20_000_000, "")] * 20) as program:
        wire = program.accept(initial=frames(window=4 << 20))
        wire.asked(41)
        answer(wire, 1)
        wire.send(frame(PING, 0, bytes(8)))
        octets, is_answered = 0, False
        while not (is_answered and "0 200 0 8 right complete" in program.lines):
            item = wire.frame()
            octets, is_answered = octets + len(item.body), is_answered or item.kind == PING
            assert octets < 30_000_000, (is_answered, program.lines)
        # The server wants none of the uploads any more.
        wire.send(*(frame(RESET, sid, word(8)) for sid in range(3, 43, 2)))
        while (item := wire.frame()).kind != GOAWAY:
            octets += len(item.body)
        assert octets < 60_000_000, octets
        expect(item.body, word(0, 0))
        expect(wire.rest(), "eof")
        wire.sock.close()
        expect(sorted(program.finish()), sorted(["0 200 0 8 right complete", "stopped=finished"] + [f"{index} 0 0 0 right reset 8" for index in range(1, 21)]))


def beside_credit():
    """The server gives credit in a record for every 4,096 octets. An answer behind those records does not wait for the uploads."""
    with Program(False, [GET] + [("POST", "/count", 20_000_000, "")] * 20) as program:
        wire = program.accept(initial=frames(window=4 << 20))
        wire.asked(41)
        octets, is_answered = 0, False
        while "0 200 0 8 right complete" not in program.lines:
            item = wire.frame()
            octets += len(item.body)
            for at in range(0, len(item.body) if item.kind == DATA else 0, 4096):
                wire.send(frame(WINDOW, item.sid, word(min(4096, len(item.body) - at))))
            if not is_answered and octets >= 40_000_000:
                is_answered = True
                answer(wire, 1)
            assert octets < 60_000_000, octets
        wire.send(*(frame(RESET, sid, word(8)) for sid in range(3, 43, 2)))
        while wire.frame().kind != GOAWAY:
            pass
        expect(wire.rest(), "eof")
        wire.sock.close()
        expect(sorted(program.finish()), sorted(["0 200 0 8 right complete", "stopped=finished"] + [f"{index} 0 0 0 right reset 8" for index in range(1, 21)]))


def only_padding():
    """Frames without content use up the window of a stream. The server gets credit for them like for any other."""
    with Program(False, [("GET", "/bytes/100", 0, "s")]) as program:
        wire = program.accept()
        wire.asked(1)
        wire.send(wire.reply(1), frame(DATA, 1, b"\xff" + bytes(255), 8) * 1024)
        assert int.from_bytes(wire.wait(WINDOW, 1).body, "big") >= 131_072
        wire.send(data(1, pattern(100), True))
        leave(wire)
        expect(program.finish(), ["0 200 0 100 right complete", "stopped=finished"])


def head_limit():
    """A head above the limit of the server stays here."""
    with Program(False, [("GET", "/", 0, "s"), ("GET", "/bytes/8", 0, "sbq"), GET]) as program:
        wire = program.accept(initial=settings(section=30000))
        wire.asked(1)
        wire.send(wire.reply(1, "204", end=True))
        wire.asked(3)
        answer(wire, 3)
        leave(wire)
        expect(program.finish(), ["0 204 0 0 right complete", "1 0 0 0 right head", "2 200 0 8 right complete", "stopped=finished"])


def large_head():
    """A head that needs several frames."""
    with Program(False, [("GET", "/bytes/8", 0, "sb")]) as program:
        wire = program.accept()
        expect(len(wire.asked(1)["x-large"]), 40000)
        answer(wire, 1, extra=[("x-large", "v" * 50000)])
        leave(wire)
        expect(program.finish(), ["0 200 0 8 right complete", "stopped=finished"])


def busy(limit, own=0, letters="s", count=30):
    """No more requests at the same time than both sides allow. Large heads (b) wait in the client when the limit arrives."""
    def case():
        most = min(limit, own or 100)
        with Program(False, [("GET", "/bytes/8", 0, letters)] * count, streams=own) as program:
            wire = program.accept(initial=frames(streams=limit, window=WIDE), settle=False)
            # What the client sends before it knows the limit is only bounded by its own.
            seen, waiting, known, checked = [], [], False, False
            while len(seen) < count:
                item = wire.frame()
                wire.take(item)
                if (item.kind, item.flags) == (SETTINGS, 1):
                    known = True
                    while len(waiting) > most:
                        answer(wire, waiting.pop(0))
                if item.kind == HEADERS:
                    seen.append(item.sid)
                    waiting.append(item.sid)
                    assert len(waiting) <= (most if known else own or 100), waiting
                if known and len(waiting) == most:
                    # Nothing comes before one of them is over.
                    if not checked:
                        checked = True
                        expect(wire.quiet(), [])
                    answer(wire, waiting.pop(0))
            for sid in waiting:
                answer(wire, sid)
            expect(seen, list(range(1, 2 * count, 2)))
            leave(wire)
            lines = program.finish()
            expect((sorted(lines[:-1]), lines[-1]), (sorted(f"{index} 200 0 8 right complete" for index in range(count)), "stopped=finished"))
    return case


def no_streams_yet():
    """A server that permits nothing at first."""
    with Program(False, [GET] * 101) as program:
        wire = program.accept(initial=settings(streams=0))
        # The first ones can have left before the SETTINGS arrived.
        for item in wire.quiet():
            wire.take(item)
        early = set(wire.answers)
        wire.send(b"".join(frame(RESET, sid, word(7)) for sid in early))
        expect([item for item in wire.quiet() if item.kind == HEADERS], [])
        wire.send(frame(SETTINGS, 0, settings(streams=5)))
        for sid in range(1, 203, 2):
            if sid not in early:
                wire.asked(sid)
                answer(wire, sid)
        leave(wire)
        lines = program.finish()
        expect((len(lines), lines[-1]), (102, "stopped=finished"))
        expect(sum(line.endswith("unprocessed") for line in lines), len(early))
        assert len(early) <= 100 and all(line.endswith(("complete", "unprocessed")) for line in lines[:-1]), lines


def misuse():
    with Program(False, [("POST", "/bytes/8", 8, "m")]) as program:
        wire = program.accept()
        wire.collect(1)
        expect(bytes(wire.answers[1].body), pattern(8))
        answer(wire, 1)
        leave(wire)
        expect(program.finish(), ["misuse=length length none pending invalid invalid", "0 200 0 8 right complete", "stopped=finished"])


def tunnel(status):
    with Program(False, [("CONNECT", "far.test:443", 50000, "k")]) as program:
        wire = program.accept()
        expect(wire.asked(1), {":method": "CONNECT", ":authority": "far.test:443", "x-repeated": "a compressed header"})
        expect(wire.quiet(), [])
        if status == 200:
            wire.send(wire.reply(1))
            wire.collect(1)
            expect(bytes(wire.answers[1].body), pattern(50000))
            wire.send(data(1, pattern(30000), True))
            lines = ["0 200 0 30000 right complete"]
        else:
            # The client does not wait for the program to end a tunnel that was refused.
            answer(wire, 1, 5, str(status))
            wire.collect(1)
            expect(bytes(wire.answers[1].body), b"")
            lines = [f"0 stops at write: order", f"0 {status} 0 5 right complete"]
        leave(wire)
        expect(program.finish(), lines + ["stopped=finished"])


# ---- Responses

def lenient(method, target, letters, status, length, line):
    """Responses with a harmless fault, which every client accepts."""
    def case():
        with Program(False, [(method, target, 0, letters)]) as program:
            wire = program.accept()
            wire.asked(1)
            wire.send(wire.reply(1, status, [("content-length", length)] if length else [], end=status == "204"))
            if status != "204":
                wire.send(data(1, pattern(8), True))
            leave(wire)
            expect(program.finish(), [line, "stopped=finished"])
    return case


def trailers():
    with Program(False, [GET]) as program:
        wire = program.accept()
        wire.asked(1)
        wire.send(wire.reply(1), data(1, pattern(8)), blocks(1, wire.encoder.encode([("x-result", "complete")]), True))
        leave(wire)
        expect(program.finish(), ["0 200 0 8 right trailers complete", "stopped=finished"])


def unread_responses():
    """Responses that the program reads late do not stop the others, however many they are."""
    with Program(False, [("GET", "/bytes/262144", 0, "sl")] * 8 + [("GET", "/bytes/3000000", 0, "s")]) as program:
        wire = program.accept()
        wire.asked(17)
        # The window of the connection holds that of each stream.
        total = 65_535 + sum(int.from_bytes(item.body, "big") for item in wire.control if item.kind == WINDOW and item.sid == 0)
        expect(total, 100 * 262_144)
        late = range(1, 17, 2)
        for sid in late:
            wire.send(wire.reply(sid), data(sid, pattern(262144)))
        total, stream, sent = total - len(late) * 262_144, 262_144, 0
        wire.send(wire.reply(17))
        while sent < 3_000_000:
            part = min(16384, total, stream, 3_000_000 - sent)
            if part:
                sent, total, stream = sent + part, total - part, stream - part
                wire.send(frame(DATA, 17, pattern(part, sent - part), 1 if sent == 3_000_000 else 0))
                continue
            item = wire.wait(WINDOW)
            assert item.sid in (0, 17), item
            if item.sid:
                stream += int.from_bytes(item.body, "big")
            else:
                total += int.from_bytes(item.body, "big")
        for sid in late:
            wire.send(data(sid, b"", True))
        leave(wire)
        lines = program.finish()
        expect((lines[0], lines[-1]), ("8 200 0 3000000 right complete", "stopped=finished"))
        expect(sorted(lines[1:-1]), [f"{index} 200 0 262144 right complete" for index in range(8)])


def late_stream(packet):
    """What a server sends on a stream after its end is an error of the server, but a program that reads late still gets the response."""
    def case():
        with Program(False, [("GET", "/bytes/200000", 0, "sl"), GET]) as program:
            wire = program.accept()
            wire.asked(3)
            answer(wire, 1, 200_000)
            time.sleep(0.2)
            wire.send(packet(wire) if callable(packet) else packet)
            wire.quiet()
            answer(wire, 3)
            leave(wire)
            expect(program.finish(), ["1 200 0 8 right complete", "0 200 0 200000 right complete", "stopped=finished"])
    return case


def slow_program():
    """20 answers that are there at once, for a program that needs a fifth of the time limit for each event."""
    with Program(False, [GET] * 20, stall=800, flags=8) as program:
        wire = program.accept()
        wire.asked(39)
        for sid in range(1, 41, 2):
            answer(wire, sid)
        leave(wire)
        lines = program.finish()
        expect((sorted(lines[:-1]), lines[-1]), (sorted(f"{index} 200 0 8 right complete" for index in range(20)), "stopped=finished"))


def in_turn():
    """20 responses, one after the other. Most of them wait much longer than the limit for their turn, but the server sends all the time."""
    with Program(False, [("GET", "/bytes/3000", 0, "s")] * 20, stall=800) as program:
        wire = program.accept()
        wire.asked(39)
        for sid in range(1, 41, 2):
            wire.send(wire.reply(sid))
        for sid in range(1, 41, 2):
            for start in (0, 1000, 2000):
                time.sleep(0.04)
                wire.send(data(sid, pattern(1000, start), start == 2000))
        leave(wire)
        expect(program.finish(), [f"{index} 200 0 3000 right complete" for index in range(20)] + ["stopped=finished"])


def behind_unread():
    """The program does not read the first response, which uses up the window of the connection. So the server cannot send the other one."""
    with Program(False, [("GET", "/bytes/65535", 0, "sp"), GET], window=65535, total=65535, stall=600, slice=100) as program:
        wire = program.accept()
        wire.asked(3)
        answer(wire, 1, 65_535)
        wire.send(wire.reply(3))
        wire.wait(WINDOW, 0)
        wire.send(data(3, pattern(8), True))
        leave(wire)
        lines = program.finish()
        expect(sorted(lines), ["0 200 0 65535 right complete", "1 200 0 8 right complete", "stopped=finished"])


def stalled_connection():
    """A server that takes nothing, before and after its answer. The end of the connection does not wait for it."""
    with Program(False, [("POST", "/bytes/8", 50_000_000, "s")], stall=800) as program:
        wire = program.accept(initial=frames(window=WIDE))
        wire.asked(1)
        answer(wire, 1)
        began = time.monotonic()
        lines = program.finish()
        assert time.monotonic() - began < 8, time.monotonic() - began
        wire.sock.close()
        expect(lines, ["0 200 0 8 right complete", "stopped=stalled"])


def early_answer(code):
    """A complete response before the end of the request. The server wants no more of it (RFC 9113 section 8.1)."""
    with Program(False, [("POST", "/bytes/8", 5_000_000, "")]) as program:
        wire = program.accept(initial=b"", credit=0)
        wire.asked(1)
        answer(wire, 1)
        wire.send(frame(RESET, 1, word(code)))
        leave(wire)
        lines = program.finish()
        assert lines in (["0 200 0 8 right complete", "stopped=finished"], ["0 stops at write: unwanted", "0 200 0 8 right complete", "stopped=finished"]), lines


def goaway_of_server():
    """The server takes no more requests. Those above its number can be sent again."""
    with Program(False, [("GET", "/bytes/50000", 0, "s"), GET, GET, ("GET", "/bytes/8", 0, "sq")]) as program:
        wire = program.accept()
        wire.asked(5)
        # The first number permits all requests that are on the way.
        wire.send(wire.reply(1), data(1, pattern(20000)), frame(GOAWAY, 0, word(0x7FFFFFFF, 0)), frame(PING, 0, bytes(8)))
        wire.wait(PING)
        answer(wire, 5)
        wire.send(frame(GOAWAY, 0, word(1, 0)))
        time.sleep(0.2)
        wire.send(data(1, pattern(30000, 20000), True))
        leave(wire)
        lines = program.finish()
        expect(sorted(lines), sorted(["goaway", "0 200 0 50000 right complete", "1 0 0 0 right unprocessed", "2 200 0 8 right complete", "3 0 0 0 right leaving", "stopped=finished"]))


def server_closes(how, line):
    """What a response is worth when the connection ends."""
    def case():
        with Program(False, [("GET", "/bytes/200000", 0, "sl"), GET, ("GET", "/bytes/8", 0, "sq")]) as program:
            wire = program.accept()
            wire.asked(3)
            answer(wire, 1, 200_000)
            wire.send(wire.reply(3), data(3, pattern(5)))
            time.sleep(0.3)
            if how == "goaway":
                wire.send(frame(GOAWAY, 0, word(3, 2) + b"trouble"))
            if how != "cut":
                wire.sock.end()
            if how == "reset":
                wire.sock.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0))
            wire.sock.close()
            lines = program.finish()
            if how == "goaway":
                expect(lines.pop(0), "goaway")
            expect(lines[0], "1 200 0 5 right disconnected")
            # The complete one can still be read.
            assert "0 200 0 200000 right complete" in lines, lines
            assert lines[-2].startswith(line) and lines[-1] == "left=1", lines
    return case


def ping():
    with Program(False, [("GET", "/bytes/8", 0, "s")], flags=1) as program:
        wire = program.accept()
        wire.asked(1)
        question = [item for item in wire.control if item.kind == PING][0]
        wire.send(frame(PING, 0, question.body, 1), frame(PING, 0, b"question"))
        item = wire.wait(PING)
        expect((item.flags, item.body), (1, b"question"))
        answer(wire, 1)
        leave(wire)
        expect(program.finish(), ["ping", "0 200 0 8 right complete", "stopped=finished"])


def pieces(slice, flags):
    """A large response while each call of `next` ends after a short time, and in pieces."""
    def case():
        with Program(False, [("GET", "/bytes/500000", 0, "s")], slice=slice, flags=flags) as program:
            wire = program.accept()
            wire.asked(1)
            octets, credit = wire.reply(1) + data(1, pattern(500_000), True), 262_144
            for at in range(0, 60_000, 10_007):
                record = wire.sock.record(octets[at:at + 10_007])
                for start in (0, 3000, 9000):
                    wire.sock.tcp.sendall(record[start:{0: 3000, 3000: 9000, 9000: len(record)}[start]])
                    time.sleep(0.01)
            at = 60_042
            sent = at
            while sent < len(octets):
                size = min(16384, len(octets) - sent, credit - sent)
                if size > 0:
                    wire.send(octets[sent:sent + size])
                    sent += size
                    continue
                item = wire.wait(WINDOW)
                if item.sid:
                    credit += int.from_bytes(item.body, "big")
            leave(wire)
            expect(program.finish(), (["cancelled"] if flags & 16 else []) + ["0 200 0 500000 right complete", "stopped=finished"])
    return case


def stalled():
    """A server that does not answer one request."""
    with Program(False, [("GET", "/bytes/8", 0, "s"), GET, ("CONNECT", "far.test:1", 0, "k")], stall=800) as program:
        wire = program.accept()
        wire.asked(5)
        answer(wire, 3)
        wire.send(wire.reply(5))
        while wire.answers[1].reset is None:
            wire.take(wire.frame())
        expect(wire.answers[1].reset, 8)
        wire.send(data(5, b"", True))
        leave(wire)
        expect(program.finish(), ["1 200 0 8 right complete", "0 0 0 0 right stalled", "2 200 0 0 right complete", "stopped=finished"])


def unused(protocols, line):
    """A server without HTTP/2 gets nothing of it."""
    def case():
        with Program(False, [GET]) as program:
            wire = program.accept(start=False, protocols=protocols)
            try:
                expect(wire.fill(5), b"")
            except Lost:
                pass
            wire.sock.close()
            expect(program.finish(), [line])
    return case


def untrusted():
    other = peer.Identity("unrelated", peer.p256, 0)
    with Program(False, [GET], trust=other) as program:
        try:
            wire = program.accept(start=False)
            wire.fill(5)
            raise AssertionError("the identity was accepted")
        except (Lost, ssl.SSLError, ConnectionError) as error:
            pass
        expect(program.finish(), ["tls-error=local 48"])


def close_at_once():
    """`close` still tells the server."""
    with Program(False, [GET], flags=2) as program:
        wire = program.accept()
        wire.asked(1)
        answer(wire, 1)
        expect(wire.rest(), "eof")
        expect([item.body for item in wire.control if item.kind == GOAWAY], [word(0, 0)])
        wire.sock.close()
        expect(program.finish(), ["0 200 0 8 right complete"])


CASES = {f"client: {name}": broken(*values) for name, values in BROKEN.items()}
CASES |= {f"client: malformed {name}": case for name, case in MALFORMED.items()}
CASES |= {
    "client: settings missing": settings_first,
    "client: attack ping": flooded(frame(PING, 0, bytes(8))),
    "client: attack ping answers": flooded(frame(PING, 0, bytes(8), 1)),
    "client: attack settings": flooded(frame(SETTINGS, 0)),
    "client: attack priority": flooded(frame(PRIORITY, 1, bytes(5))),
    "client: attack window": flooded(frame(WINDOW, 0, word(1))),
    "client: attack window of a stream": flooded(frame(WINDOW, 1, word(1))),
    "client: attack empty data": flooded(frame(DATA, 1), frame(HEADERS, 1, b"\x88", 4)),
    "client: attack empty continuation": flooded(frame(CONTINUATION, 1), frame(HEADERS, 1, b"\x88")),
    "client: attack resets of a closed stream": flooded(frame(RESET, 3, word(8)), frame(RESET, 3, word(8))),
    "client: attack goaway": flooded(frame(GOAWAY, 0, word(3, 0))),
    "client: attack unknown": flooded(frame(99, 0)),
    "client: interims": interims(5, 5),
    "client: too many interims": interims(6, 5),
    "client: large interims": large_interims,
    "client: many fields": many_fields,
    "client: one read for each event": once("open"),
    "client: one read for each event before the end": once("goaway"),
    "client: one read for each event before an error": once("error"),
    "client: complete response before an error": before_error(False),
    "client: goaway before an error": before_error(True),
    "client: request that never left": never_left,
    "client: reset": reset(2, "reset 2"),
    "client: reset during response": reset(8, "reset 8", lambda wire: wire.reply(1), 200),
    "client: request not processed": reset(7, "unprocessed"),
    "client: late frames": late_frames,
    "client: late small frames": late_pieces,
    "client: request never sent": never_sent,
    "client: request heads": request_head,
    "client: upload": upload(300_000, ""),
    "client: upload of unknown length": upload(300_000, "ut"),
    "client: upload at once": upload(300_000, "s"),
    "client: upload after 100": upload(100_000, "w"),
    "client: upload with small windows": upload(200_000, "", stream=5000),
    "client: upload with small buffers": upload(300_000, "", held=100, heldtotal=100),
    "client: upload to a server that gives back 10 octets at a time": given_back(400_000, 10),
    "client: upload to a server with a window of one octet": given_back(75_000, 1, 1),
    "client: answer beside uploads": beside_uploads,
    "client: answer behind credit in many records": beside_credit,
    "client: only padding": only_padding,
    "client: head above limit": head_limit,
    "client: large heads": large_head,
    "client: 3 streams of the server": busy(3),
    "client: 4 streams of the client": busy(50, 4),
    "client: 2 streams of the server and large heads": busy(2, letters="sb"),
    "client: no streams at first": no_streams_yet,
    "client: misuse": misuse,
    "client: tunnel": lambda: tunnel(200),
    "client: refused tunnel": lambda: tunnel(403),
    "client: 204 with content-length": lenient("GET", "/bytes/8", "s", "204", "5", "0 204 0 0 right complete"),
    "client: tunnel with content-length": lenient("CONNECT", "far.test:443", "k", "200", "5", "0 200 0 8 right complete"),
    "client: status 799": lenient("GET", "/bytes/8", "s", "799", None, "0 799 0 8 right complete"),
    "client: trailers": trailers,
    "client: unread responses": unread_responses,
    "client: data after a late response": late_stream(data(1, b"x")),
    "client: head after a late response": late_stream(lambda wire: blocks(1, wire.encoder.encode([("x-a", "b")]), True)),
    "client: credit zero after a late response": late_stream(frame(WINDOW, 1, word(0))),
    "client: credit overflow after a late response": late_stream(frame(WINDOW, 1, word((1 << 31) - 1))),
    "client: slow program": slow_program,
    "client: responses in turn": in_turn,
    "client: response behind unread content": behind_unread,
    "client: stalled connection": stalled_connection,
    "client: early answer": lambda: early_answer(0),
    "client: early answer with another code": lambda: early_answer(8),
    "client: server leaves": goaway_of_server,
    "client: server closes": server_closes("end", "stopped=peer 0"),
    "client: server closes with code": server_closes("goaway", "stopped=peer 2"),
    "client: server is cut off": server_closes("cut", "stopped=transport=truncated"),
    "client: transport is reset": server_closes("reset", "stopped="),
    "client: ping": ping,
    "client: pieces": pieces(3, 0),
    "client: pieces with past deadlines": pieces(5, 32 | 16),
    "client: stalled response": stalled,
    "client: server without ALPN": unused([], "http2-error=local 120"),
    "client: unknown identity": untrusted,
    "client: close": close_at_once,
}
