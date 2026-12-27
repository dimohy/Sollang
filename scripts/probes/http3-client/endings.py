"""Cases about the end of requests and connections: resets, cancellation, time, GOAWAY, shutdown and close, and what
happens to complete responses that the program has not read yet."""
import os, time
import wire
from h3 import CANCELLED, DATA, FRAME_ERROR, GOAWAY, INTERNAL_ERROR, NO_ERROR, REJECTED, UNEXPECTED, frame
from hostile import RESERVED, data, head, message
from stage import Stopwatch, end, over, part, whole
from support import case, pattern
from wire import APPLICATION, number

VERSION_FALLBACK, FINAL_SIZE = 0x110, 0x06
LEFT = over("local-application", NO_ERROR)
FOREVER = (1 << 60) - 1


def ending(name, **options):
    return case(name, linux=True, **options)


# Resets

def reset(name, code, cause, *before, content=b"", expected=()):
    @ending(f"reset: {name}")
    def action(world):
        """The other requests go on."""
        server, client = world.play("get /a", *([f"arrived 1 {len(content)}", "note some"] if content else []), "wait", "get /b", "wait")
        server.request()
        server.write_stream(0, b"".join(before))
        if content:
            world.told(server, client, "note")
        server.settled()
        server.reset(0, code)
        server.request(1)
        server.reply(1, 200, b"good")
        client.finish("connected 1", *expected, f"cancelled 1 {cause}", *whole(2, b"good"), "done")


reset("before the head, with the code for a request that was not processed", REJECTED, "unprocessed")
for code in (CANCELLED, NO_ERROR, INTERNAL_ERROR, VERSION_FALLBACK, 0x1234):
    reset(f"before the head, with the code {code:#x}", code, f"reset {code}")
reset("after an interim head, with the code for a request that was not processed", REJECTED, f"reset {REJECTED}", head(103), expected=["interim 1 103"])
reset("after the head, with the code for a request that was not processed", REJECTED, f"reset {REJECTED}", head(200), expected=["reply 1 200"])
SOME = pattern(1000)
reset("in the content", CANCELLED, f"reset {CANCELLED}", head(200, ("content-length", "5000")), data(SOME), content=SOME,
      expected=["note some", "reply 1 200", part(1, SOME)])


@ending("reset: during the content of the request")
def reset_upload(world):
    """The client gives up its side too."""
    server, client = world.play("open /a -", "write 1 1000", "wait", "write 1 5", "get /b", "wait")
    server.request()
    server.reset(0, INTERNAL_ERROR)
    server.give_up(0, receiving=False)
    server.request(1)
    server.reply(1)
    client.finish("connected 1", f"cancelled 1 reset {INTERNAL_ERROR}", "refused 1 closed", *whole(2), "done")


def noisy(server, size):
    """What a server may still send about a response that is complete."""
    server.settled()
    server.send(APPLICATION, wire.reset(0, CANCELLED, size), wire.stop(0, NO_ERROR), wire.max_stream_data(0, 1 << 30))
    server.write_stream(0, b"", True)
    server.settled()


@ending("complete: a reset after the end")
def reset_after_end(world):
    """RFC 9000 3.2 permits to drop what has arrived, RFC 9114 4.1.1 does not count such a response as failed."""
    server, client = world.play("get /a", "wait", "get /b", "wait")
    server.request()
    octets = message(200, b"abc")
    server.send(APPLICATION, wire.stream(0, octets, 0, True), wire.reset(0, CANCELLED, len(octets)))
    server.offsets[0] = len(octets)
    server.request(1)
    server.reply(1)
    client.finish("connected 1", *whole(1, b"abc"), *whole(2), "done")


@ending("complete: a response that the program reads late")
def read_late(world):
    """Neither a reset nor the time ends a response that is complete."""
    server, client = world.play("get /a", "hold 1", "get /b", "wait 2", "run 2500", "resume 1", "wait", stall=700)
    server.request(1)
    octets = message(200, SOME)
    server.write_stream(0, octets, True)
    noisy(server, len(octets))
    server.reply(1)
    server.rest(2)
    client.finish("connected 1", *whole(1, SOME), *whole(2), "done")
    server.ends()


@ending("complete: a response that is read after the end of the connection")
def read_after_end(world):
    server, client = world.play("get /a", "hold 1", "get /b", "end", "resume 1", "wait")
    server.request(1)
    server.write_stream(0, message(200, SOME), True)
    server.settled()
    server.close(INTERNAL_ERROR)
    client.finish("connected 1", *whole(1, SOME), "cancelled 2 disconnected", over("peer-application", INTERNAL_ERROR), "done",
                  order=["cancelled 2 disconnected", over("peer-application", INTERNAL_ERROR), end(1, SOME)])


# Two different ends of one stream (RFC 9000 4.5).
TWO_ENDS = wire.stream(4, b"", 5, True), wire.stream(4, b"", 6, True)


@ending("complete: a response that is read after an error of QUIC")
def read_after_own_error(world):
    """The client ends the connection by itself, and nothing says that the response was wrong."""
    server, client = world.play("get /a", "hold 1", "get /b", "end", "resume 1", "wait")
    server.request(1)
    server.write_stream(0, message(200, SOME), True)
    server.settled()
    server.send(APPLICATION, *TWO_ENDS, repeat=False)
    server.ends(FINAL_SIZE, "transport")
    broken = over("local-transport", FINAL_SIZE)
    client.finish("connected 1", *whole(1, SOME), "cancelled 2 disconnected", broken, "done", order=["cancelled 2 disconnected", broken, end(1, SOME)])


@ending("complete: a response and an error of QUIC in one datagram")
def error_behind(world):
    server, client = world.play("get /a", "get /b", "wait", "end")
    server.request(1)
    server.settled()
    server.send(APPLICATION, wire.stream(0, message(200, SOME), 0, True), *TWO_ENDS, repeat=False)
    server.ends(FINAL_SIZE, "transport")
    client.finish("connected 1", *whole(1, SOME), "cancelled 2 disconnected", over("local-transport", FINAL_SIZE), "done")


@ending("complete: responses that are read in small parts when the connection ends")
def read_in_parts(world):
    """A program that reads once for each event has got everything before the event Stopped."""
    count = 5
    server, client = world.play("read 100", *["get /a"] * count, "end", busy=20)
    server.request(count - 1)
    for at in range(count):
        server.write_stream(4 * at, message(200, SOME), True)
    server.settled()
    server.close(NO_ERROR)
    client.finish("connected 1", *(line for at in range(count) for line in whole(at + 1, SOME)), over("peer-application", NO_ERROR), "done")


@ending("complete: a response, GOAWAY and the end of the connection in one datagram")
def one_datagram(world):
    server, client = world.play("get /a", "wait", "end")
    server.request()
    control = server.critical[0]
    server.settled()
    server.send(APPLICATION, wire.stream(0, message(200, SOME), 0, True), wire.stream(control, frame(GOAWAY, number(4)), server.offsets[control]),
                wire.close(NO_ERROR, application=True), repeat=False)
    client.finish("connected 1", *whole(1, SOME), over("peer-application", NO_ERROR), "done", optional=["goaway"])


@ending("complete: an early response to content without credit")
def early_answer(world):
    """The content can never leave. Its end by the time limit does not touch the response, which is read later."""
    server, client = world.play("post /a 5000000", "hold 1", "get /b", "wait 2", "run 2500", "resume 1", "wait", stall=700,
                                server=dict(change={wire.DATA_REMOTE: 50_000}))
    server.request(1)
    server.write_stream(0, message(200, SOME), True)
    server.settled()
    server.reply(1)
    server.rest(2)
    client.finish("connected 1", *whole(1, SOME), *whole(2), "refused 1 unwanted", "done")


@ending("complete: a response that the server ends with a stop")
def stop_and_answer(world):
    """RFC 9114 4.1.1: the server does not need the rest of the request."""
    server, client = world.play("post /a 5000000", "wait")
    server.request()
    server.stop(0, NO_ERROR)
    server.reply(0, 200, b"enough")
    client.finish("connected 1", "refused 1 unwanted", *whole(1, b"enough"), "done")


@ending("complete: the code after a stop")
def stop_code(world):
    """RFC 9000 3.5: the client resets its side with the same code."""
    server, client = world.play("post /a 5000000", "wait")
    server.request()
    server.stop(0, NO_ERROR)
    server.give_up(0, NO_ERROR, receiving=False)
    server.reply(0)
    client.finish("connected 1", "refused 1 unwanted", *whole(1), "done")


@ending("complete: a stop after the whole request")
def late_stop(world):
    server, client = world.play("post /a 100", "wait")
    server.whole()
    server.stop(0, NO_ERROR)
    server.settled()
    server.reply(0, 200, b"abc")
    client.finish("connected 1", *whole(1, b"abc"), "done")


# Cancellation by the program

def cancelled(name, code, *steps, sending=False, sent=None, answer=b""):
    @ending(f"cancel: {name}")
    def action(world):
        """The server goes on with the response as if it had not seen the cancellation; nothing of it is printed."""
        server, client = world.play(*steps, f"cancel 1 {code}", "get /c", "wait")
        server.request(1)
        server.write_stream(0, answer)
        server.reply(1)
        server.give_up(0, sent or code, sending=sending)
        server.write_stream(0, head(200) * (not answer) + data(SOME), True)
        server.request(2)
        server.reply(2, 200, b"good")
        expected = (["reply 1 200"] if answer else []) + list(whole(2)) + list(whole(3, b"good"))
        client.finish("connected 1", *expected, "done")


cancelled("before the head", CANCELLED, "get /a", "get /b", "wait 2")
cancelled("in the content", NO_ERROR, "get /a", "get /b", f"arrived 1 {len(SOME)}", "wait 2", answer=head(200) + data(SOME))
cancelled("during the content of the request", INTERNAL_ERROR, "post /a 5000000", "get /b", "wait 2", sending=True)
cancelled("with the code that only servers use", REJECTED, "get /a", "get /b", "wait 2", sent=CANCELLED)
cancelled("with a code that no frame can carry", 1 << 62, "get /a", "get /b", "wait 2", sent=CANCELLED)


@ending("cancel: right after the request")
def cancelled_at_once(world):
    """The request may never leave, and its number is not used again."""
    server, client = world.play("get /a", f"cancel 1 {CANCELLED}", "open /b 5", f"cancel 2 {CANCELLED}", "get /c", "wait")
    server.request(2)
    assert server.asked[8].path == "/c", f"the third request is {server.asked[8]}"
    server.reply(2)
    client.finish("connected 1", *whole(3), "done")
    server.ends()


# Time

def in_time(watch, low, high):
    assert low < watch.seconds < high, f"after {watch.seconds:.1f} s"


def drip(server, index, seconds):
    """Sends something of a response all the time and returns its content."""
    watch, content = Stopwatch(), b""
    while watch.seconds < seconds:
        server.write_stream(4 * index, data(b"abcd"))
        content += b"abcd"
        server.rest(0.1)
    server.write_stream(4 * index, b"", True)
    return content


@ending("time: no answer")
def silence(world):
    """The time counts from the moment on in which the server sends nothing for other requests either."""
    server, client = world.play("get /a", "get /b", "wait", "end", stall=1000)
    server.request(1)
    server.write_stream(4, head(200))
    content = drip(server, 1, 3)
    assert not any(line.startswith("cancelled") for line in client.lines.items), f"a request that waits for its turn: {client.report()}"
    watch = Stopwatch()
    server.give_up(0, sending=False, timeout=12)
    in_time(watch, 0.6, 10)
    server.close()
    client.finish("connected 1", "cancelled 1 stalled", *whole(2, content), over("peer-application", NO_ERROR), "done")


@ending("time: responses that come one after the other")
def in_turn(world):
    count = 5
    server, client = world.play(*["get /a"] * count, "wait", stall=1000)
    server.request(count - 1)
    contents = []
    for at in range(count):
        server.write_stream(4 * at, head(200))
        contents.append(drip(server, at, 0.8))
    client.finish("connected 1", *(line for at in range(count) for line in whole(at + 1, contents[at])), "done")


def uploads(name, seconds, result):
    @ending(f"time: {name}")
    def action(world):
        """The window of the connection has room for less than one of ten requests."""
        count, size, granted = 10, 10_000, 2_000
        server, client = world.play(*[f"post /a {size}"] * count, "wait", stall=700, server=dict(change={wire.MAX_DATA: granted}))
        watch = Stopwatch()
        while watch.seconds < seconds and granted < 1_000_000:
            granted += 1_000
            server.send(APPLICATION, wire.max_data(granted))
            server.rest(0.1)
        result(server, client, count, size)


def all_taken(server, client, count, size):
    server.send(APPLICATION, wire.max_data(1 << 30))
    for at in range(count):
        assert server.whole(at).content == pattern(size)
        server.reply(at)
    client.finish("connected 1", *(line for at in range(count) for line in whole(at + 1)), "done")


def none_taken(server, client, count, size):
    client.finish("connected 1", *(f"cancelled {at + 1} stalled" for at in range(count)), "done")


uploads("requests that wait for the credit of the connection", 6, all_taken)
uploads("no credit for the connection", 0, none_taken)


@ending("time: a response that finds no room in the window")
def full_window(world):
    """Two responses that the program does not read have filled it, so the server cannot answer the third request."""
    content = pattern(60_000)
    server, client = world.play("get /a", "hold 1", "get /b", "hold 2", "get /c", "run 2500", "resume 1", "resume 2", "wait", stall=700,
                                window=80_000, streamwindow=50_000)
    server.request(2)
    octets = head(200) + data(content)
    sent = [server.upload(4 * at, octets, True, timeout=0.3) for at in range(2)]
    assert server.room(8) == 0, f"the client still gives credit after {sent}"
    for at in range(2):
        server.upload(4 * at, octets[sent[at]:], True)
    server.upload(8, octets, True)
    client.finish("connected 1", *(line for at in range(3) for line in whole(at + 1, content)), "done")


@ending("time: nothing but frames without effect")
def only_noise(world):
    server, client = world.play("get /a", "wait", stall=2000)
    server.request()
    watch = Stopwatch()
    while not client.lines.ended and watch.seconds < 12:
        server.write_stream(0, frame(RESERVED, b"noise"))
        server.rest(0.1)
    in_time(watch, 1.5, 10)
    client.finish("connected 1", "cancelled 1 stalled", "done")


def given_up(server, client, count, act, every):
    """The client must give up so many requests, whatever `act` does from time to time. When they are the last ones it
    ends the connection, perhaps before its lines have come."""
    watch = Stopwatch()
    left = lambda: count - sum(line.startswith("cancelled ") for line in list(client.lines.items))
    while left() > 0 and watch.seconds < 12 and not server.closes:
        act()
        server.until(lambda: left() <= 0, every)
    assert left() <= 0 or server.closes, f"{left()} of {count} requests are open after {watch.seconds:.1f} s"


@ending("time: a window that is full of gaps")
def gaps(world):
    """The server has used up all credit, but what the program could read is missing. So the program is not to blame."""
    server, client = world.play(*["get /a"] * 5, "wait", stall=1500, window=1_000_000, streamwindow=262_144)
    server.request(4)
    left = 1_000_000 - sum(server.offsets.values())
    for at in range(1, 5):
        size = min(262_144, left)
        server.send(APPLICATION, wire.stream(4 * at, b"x", size - 1))
        left -= size
    assert not left, "the streams have no room for the whole window"
    given_up(server, client, 5, lambda: server.send(APPLICATION, b"\x01", repeat=False), 0.5)
    client.finish("connected 1", *(f"cancelled {at + 1} stalled" for at in range(5)), "done")


@ending("time: octets that nobody has asked for")
def refused_octets(world):
    """They belong to no response, so they do not show that the server goes on with one."""
    server, client = world.play("get /a", "get /b", "wait", "get /c", "get /d", "wait", stall=1500)
    server.request(1)
    stream = server.open_stream()
    server.write_stream(stream, number(RESERVED))
    assert server.until(lambda: server.incoming(stream).stopped is not None), "the client has not refused the stream"
    given_up(server, client, 2, lambda: server.write_stream(stream, bytes(100)), 0.2)
    # An endless frame of an unknown type on the control stream has no effect either.
    server.request(3)
    server.control(number(RESERVED) + number(1 << 40))
    given_up(server, client, 4, lambda: server.control(bytes(100)), 0.2)
    client.finish("connected 1", *(f"cancelled {at + 1} stalled" for at in range(4)), "done")


@ending("time: a response that brings hardly anything beside the others")
def trickle(world):
    server, client = world.play(*["get /a"] * 5, "wait", stall=1500)
    server.request(4)
    server.write_stream(0, head(200) + frame(DATA, b"", len(SOME)))
    start = server.offsets[0]
    given_up(server, client, 4, lambda: server.write_stream(0, SOME[server.offsets[0] - start:][:1]), 1.0)
    server.write_stream(0, SOME[server.offsets[0] - start:], True)
    client.finish("connected 1", *whole(1, SOME), *(f"cancelled {at + 1} stalled" for at in range(1, 5)), "done")


@ending("time: hardly any credit for the requests of a connection")
def little_credit(world):
    granted = [2_000]
    server, client = world.play(*["post /a 10000"] * 5, "wait", stall=1500, server=dict(change={wire.MAX_DATA: granted[0]}))

    def grant():
        granted[0] += 1
        server.send(APPLICATION, wire.max_data(granted[0]))

    # One of them gets the octet each time.
    given_up(server, client, 4, grant, 1.0)
    for at in range(5):
        server.reset(at, CANCELLED)
    client.finish("connected 1", *((f"cancelled {at + 1} stalled", f"cancelled {at + 1} reset {CANCELLED}") for at in range(5)), "done")


@ending("time: silence in the content")
def silence_in_content(world):
    server, client = world.play("get /a", "wait", "end", stall=1000)
    server.request()
    server.write_stream(0, head(200) + data(SOME))
    server.give_up(0, sending=False, timeout=12)
    server.close()
    client.finish("connected 1", "reply 1 200", part(1, SOME), "cancelled 1 stalled", over("peer-application", NO_ERROR), "done")


@ending("time: a server that takes no content")
def no_credit(world):
    server, client = world.play("post /a 5000000", "get /b", "wait", "end", stall=1500)
    server.request(1)
    server.reply(1)
    server.give_up(0, timeout=12)
    server.close()
    client.finish("connected 1", *whole(2), "cancelled 1 stalled", over("peer-application", NO_ERROR), "done")


@ending("time: a server that has answered takes no more content")
def no_credit_after_head(world):
    """Only the sending side ends, because the response goes on."""
    server, client = world.play("post /a 5000000", "wait", stall=1000)
    server.request()
    server.write_stream(0, head(200))
    watch = Stopwatch()
    while server.incoming(0).reset is None and watch.seconds < 12 and not server.closes:
        server.write_stream(0, data(b"abcd"))
        server.rest(0.1)
    assert (server.incoming(0).reset, server.incoming(0).stopped) == (CANCELLED, None), f"the client gave up with {server.incoming(0).reset}, {server.closes[:1]}"
    server.write_stream(0, data(b"abcd"), True)
    content = b"abcd" * ((server.offsets[0] - len(head(200))) // 6)
    client.finish("connected 1", "refused 1 unwanted", *whole(1, content), "done")


@ending("time: a stop without an answer")
def stop_only(world):
    server, client = world.play("post /a 5000000", "wait", stall=1500)
    server.request()
    server.stop(0, NO_ERROR)
    client.finish("connected 1", "refused 1 unwanted", "cancelled 1 stalled", "done")


@ending("time: slow content and a slow head")
def slow_server(world):
    """Both need much longer than the time limit, but something arrives all the time."""
    server, client = world.play("get /a", "get /b", "wait", stall=1500)
    server.request(1)
    server.write_stream(0, head(200))
    octets, at = message(200, b"abc", ("x-slow", "a slow head")), 0
    while at < len(octets) or at < 24:
        server.write_stream(0, data(b"abcd"))
        server.write_stream(4, octets[at:at + 1], at == len(octets) - 1) if at < len(octets) else None
        at += 1
        server.rest(0.15)
    server.write_stream(0, b"", True)
    client.finish("connected 1", *whole(1, b"abcd" * at), *whole(2, b"abc"), "done")


@ending("time: a server that takes the content slowly")
def slow_taker(world):
    server, client = world.play("post /a 6000", "wait", stall=1500, server=dict(change={wire.DATA_REMOTE: 300}))
    server.request()
    granted, watch = 300, Stopwatch()
    while not server.asked[0].ended():
        granted += 200
        server.send(APPLICATION, wire.max_stream_data(0, granted))
        server.rest(0.15)
        server.advance()
        assert not server.closes and watch.seconds < 20, f"the client gave up: {server.asked[0]}, {server.closes[:1]}"
    server.reply(0)
    client.finish("connected 1", *whole(1), "done")


@ending("time: a program that reads late")
def slow_program(world):
    """The server cannot send more because the program does not read, so nobody has stalled."""
    content = pattern(300_000)
    server, client = world.play("get /a", "hold 1", "reply 1", "run 2500", "resume 1", "wait", stall=700, streamwindow=50_000)
    server.request()
    octets = head(200) + data(content)
    sent = server.upload(0, octets, True, timeout=2.6)
    server.upload(0, octets[sent:], True)
    client.finish("connected 1", *whole(1, content), "done")


@ending("time: a program that works for long after every event")
def busy_program(world):
    """All answers are there at once. The program needs much longer than the time limit for them."""
    count = 20
    server, client = world.play(*(f"get /{at}" for at in range(count)), "wait", stall=800, busy=100)
    server.request(count - 1)
    for at in range(count):
        server.reply(at, 200, SOME)
    client.finish("connected 1", *(line for at in range(count) for line in whole(at + 1, SOME)), "done")


@ending("time: a program that works between its calls")
def absent_program(world):
    """The answers arrive while the program calls nothing for longer than the time limit."""
    server, client = world.play("get /a", "get /b", "run 100", "work 2000", "wait", stall=700)
    server.request(1)
    server.reply(0, 200, SOME)
    server.write_stream(4, head(200) + data(SOME))
    server.rest(1)
    server.write_stream(4, data(SOME), True)
    client.finish("connected 1", *whole(1, SOME), *whole(2, SOME * 2), "done")


@ending("time: PING while an answer is outstanding")
def keep_alive(world):
    server, client = world.play("get /a", "wait", idle=1500)
    server.request()
    server.rest(4)
    server.reply(0, 200, b"late")
    client.finish("connected 1", *whole(1, b"late"), "done")


@ending("time: no PING without a request")
def no_keep_alive(world):
    """RFC 9114 5.1: a client keeps a connection only as long as it needs it."""
    server, client = world.play("get /a", "wait", "end", idle=1200)
    server.request()
    server.reply(0)
    world.told(server, client, "end")
    server.settled()
    server.rest(0.2)
    began, before = time.monotonic(), len(server.frames)
    client.finish("connected 1", *whole(1), over("idle", 0), "done", timeout=10)
    server.rest(0.2)
    pings = [item for item in server.frames[before:] if item.kind == 1]
    assert not pings and time.monotonic() - began > 0.5, f"PING frames without a request: {len(pings)}"


@ending("time: the status 100 never comes")
def no_continue(world):
    server, client = world.play("expect /a 1000", "wait")
    request = server.request()
    assert request.get("expect") == "100-continue", f"the fields {request.fields}"
    watch = Stopwatch()
    assert server.whole().content == pattern(1000)
    in_time(watch, 0.5, 8)
    server.reply(0)
    client.finish("connected 1", *whole(1), "done")


# GOAWAY (RFC 9114 5.2)

@ending("goaway: first the largest number and then the right one")
def two_steps(world):
    server, client = world.play("get /a", "get /b", "leaving", "get /c", "wait", "end")
    server.request(1)
    server.go_away(FOREVER)
    world.told(server, client, "goaway")
    server.go_away(2)
    server.settled()
    server.reply(0, 200, b"abc")
    server.reply(1, 200, b"def")
    server.ends()
    client.finish("connected 1", "goaway", "refused 3 leaving", *whole(1, b"abc"), *whole(2, b"def"), LEFT, "done")
    assert len(server.asked) == 2, "a request after GOAWAY"


@ending("goaway: requests that the server does not process")
def unprocessed(world):
    server, client = world.play(*["get /a"] * 5, "wait", "end")
    server.request(4)
    server.go_away(2)
    for at in (2, 3, 4):
        server.give_up(at, sending=False)
    server.go_away(2)
    for at in range(2):
        server.reply(at)
    server.ends()
    client.finish("connected 1", *whole(1), *whole(2), *(f"cancelled {at} unprocessed" for at in (3, 4, 5)), "goaway", LEFT, "done",
                  order=["cancelled 5 unprocessed", "goaway"])


@ending("goaway: a second number that is smaller")
def smaller(world):
    server, client = world.play(*["get /a"] * 3, "wait", "end")
    server.request(2)
    server.go_away(2)
    server.give_up(2, sending=False)
    server.go_away(1)
    server.give_up(1, sending=False)
    server.reply(0)
    client.finish("connected 1", *whole(1), "cancelled 2 unprocessed", "cancelled 3 unprocessed", "goaway", LEFT, "done")


@ending("goaway: requests above the number that have an answer")
def answered(world):
    """The server has processed them, whatever it says."""
    server, client = world.play(*["get /a"] * 3, "reply 1", "reply 2", "note begun", "wait", "end")
    server.request(2)
    server.write_stream(0, head(200))
    server.write_stream(4, head(103))
    server.write_stream(4, head(200))
    world.told(server, client, "note")
    server.go_away(0)
    server.give_up(2, sending=False)
    server.write_stream(0, data(b"abc"), True)
    server.write_stream(4, data(b"def"), True)
    client.finish("connected 1", "note begun", "interim 2 103", *whole(1, b"abc"), *whole(2, b"def"), "cancelled 3 unprocessed", "goaway", LEFT, "done")


@ending("goaway: no request is open")
def idle_goaway(world):
    server, client = world.play("get /a", "wait", "end")
    server.request()
    server.reply(0)
    world.told(server, client, "end")
    server.go_away(1)
    server.ends()
    client.finish("connected 1", *whole(1), "goaway", LEFT, "done")


@ending("goaway: something wrong behind it")
def goaway_and_error(world):
    """Only the requests that the server may have processed are lost without a word."""
    server, client = world.play("get /a", "get /b", "wait", "end")
    server.request(1)
    server.control(frame(GOAWAY, number(4)) + frame(DATA, b"x"))
    server.ends(UNEXPECTED)
    client.finish("connected 1", "goaway", "cancelled 1 disconnected", "cancelled 2 unprocessed", over("local-application", UNEXPECTED), "done")


@ending("goaway: a server that never takes the control stream of the client")
def goaway_without_credit(world):
    """The client has nothing to wait for except that stream, and PING frames keep the connection alive."""
    server, client = world.play("get /a", "wait", "end", stall=1000, server=dict(change={wire.DATA_UNI: 0}))
    server.request()
    server.reply(0)
    server.go_away(1)
    watch = Stopwatch()
    while not server.closes and watch.seconds < 12:
        server.send(APPLICATION, b"\x01")
        server.rest(0.2)
    server.ends()
    in_time(watch, 0, 10)
    client.finish("connected 1", *whole(1), "goaway", LEFT, "done")


@ending("goaway: requests that wait for a place")
def goaway_while_busy(world):
    """They never leave."""
    server, client = world.play(*["get /a"] * 5, "wait", "end", server=dict(change={wire.STREAMS_BIDI: 2}))
    server.request(1)
    world.told(server, client, "busy")
    server.go_away(2)
    # The program knows of it before there is room for more.
    world.told(server, client, "goaway")
    server.send(APPLICATION, wire.max_streams(100))
    server.settled()
    server.reply(0)
    server.reply(1)
    server.ends()
    assert len(server.asked) == 2, f"requests after GOAWAY: {server.asked}"
    client.finish("connected 1", "busy", *whole(1), *whole(2), *(f"refused {at} leaving" for at in (3, 4, 5)), "goaway", LEFT, "done")


@ending("goaway: requests of which no octet has left")
def goaway_before_sending(world):
    """The client has their heads, but no credit for them."""
    server, client = world.play("get /a", "get /b", "wait", "end", server=dict(change={wire.DATA_REMOTE: 0}))
    server.until(lambda: server.settings is not None)
    server.rest(0.2)
    server.go_away(0)
    server.ends()
    client.finish("connected 1", "cancelled 1 unprocessed", "cancelled 2 unprocessed", "goaway", LEFT, "done")


@ending("places: never more requests than the server permits")
def places(world):
    server, client = world.play(*["get /a"] * 7, "wait", server=dict(change={wire.STREAMS_BIDI: 2}))
    server.request(1)
    world.told(server, client, "busy")
    server.reply(0)
    server.reply(1)
    server.settled()
    server.rest(0.3)
    assert len(server.asked) == 2, "more requests than places"
    for limit in (3, 7):
        server.send(APPLICATION, wire.max_streams(limit))
        server.request(limit - 1)
        assert len(server.asked) == limit, "more requests than places"
        for at in range(2 if limit == 3 else 3, limit):
            server.reply(at)
    client.finish("connected 1", "busy", *(line for at in range(7) for line in whole(at + 1)), "done")


@ending("places: never more requests than the options permit")
def chosen_places(world):
    server, client = world.play(*["get /a"] * 5, "active", "wait", requests=2)
    server.request(1)
    world.told(server, client, "busy")
    for at in range(5):
        server.settled()
        server.rest(0.2)
        assert len(server.asked) == min(at + 2, 5), f"{len(server.asked)} requests after {at} responses"
        server.reply(at)
        server.request(min(at + 2, 4))
    client.finish("connected 1", "busy", "active 2", *(line for at in range(5) for line in whole(at + 1)), "done")


@ending("places: the server and the options permit the same number")
def same_places(world):
    """One place is not enough, whichever of the two comes first."""
    count = 8
    server, client = world.play(*["get /a"] * count, "wait", requests=2, server=dict(change={wire.STREAMS_BIDI: 2}))
    server.request(1)
    world.told(server, client, "busy")
    for at in range(count - 2):
        steps = [lambda: server.reply(at), lambda: server.send(APPLICATION, wire.max_streams(at + 3))]
        for step in steps if at % 2 else reversed(steps):
            assert len(server.asked) == at + 2, f"{len(server.asked)} requests after {at} responses"
            step()
            server.settled()
            server.rest(0.1)
        server.request(at + 2)
    server.reply(count - 2)
    server.reply(count - 1)
    client.finish("connected 1", "busy", *(line for at in range(count) for line in whole(at + 1)), "done")


# The end of the connection

def ended(name, code, cause="peer-application"):
    @ending(f"end: the server closes the connection {name}")
    def action(world):
        server, client = world.play("get /a", "post /b 5000000", "open /c 5", "wait", "end", "again")
        server.request(2)
        server.close(code, cause == "peer-application")
        client.finish("connected 1", *(f"cancelled {at} disconnected" for at in (1, 2, 3)), over(cause, code), f"again ended {cause} {code}", "done")


ended("without an error", NO_ERROR)
ended("with an error of HTTP/3", FRAME_ERROR)
ended("with a code that nobody knows", 0x1234)
ended("with an error of QUIC", 1, "peer-transport")


@ending("end: a stateless reset")
def stateless(world):
    token = os.urandom(16)
    server, client = world.play("get /a", "wait", "end", server=dict(change={wire.RESET_TOKEN: token}), idle=4000)
    server.request()
    server.settled()
    server.transmit(b"\x42" + os.urandom(30) + token)
    client.finish("connected 1", "cancelled 1 disconnected", over("peer-reset", 0), "done")


@ending("end: shutdown of the client")
def shutdown(world):
    """It announces the end with a push ID, since only the server can push, and waits for its responses."""
    server, client = world.play("get /a", "post /b 5", "shutdown 20000", "end")
    server.whole(1)
    assert server.until(lambda: server.goaways) and server.goaways == [0], f"GOAWAY {server.goaways}"
    server.reply(0, 200, b"abc")
    server.rest(0.2)
    assert not server.closes, "the client has not waited for its responses"
    server.reply(1, 200, b"def")
    server.ends()
    client.finish("connected 1", *whole(1, b"abc"), *whole(2, b"def"), LEFT, "done")


@ending("end: shutdown without a request")
def quiet_shutdown(world):
    server, client = world.play("get /a", "wait", "shutdown 20000", "end")
    server.whole()
    server.reply(0)
    server.ends()
    client.finish("connected 1", *whole(1), LEFT, "done")


@ending("end: shutdown with too little time")
def short_shutdown(world):
    server, client = world.play("get /a", "shutdown 800", "end")
    server.whole()
    watch = Stopwatch()
    server.ends()
    in_time(watch, 0.4, 8)
    client.finish("connected 1", "cancelled 1 disconnected", LEFT, "done")


@ending("end: close with open requests")
def closed(world):
    server, client = world.play("get /a", "post /b 5000000", "get /c", "wait 3", "close", "note never")
    server.request(2)
    server.reply(2)
    server.ends()
    client.finish("connected 1", *whole(3), "done")


# Connecting

@ending("connect: a server without HTTP/3")
def without_h3(world):
    """RFC 7301 3.2: such a server ends the handshake with the alert no_application_protocol."""
    server = world.scripted()
    client = world.client(server.address, "get /", "wait")
    server.begin()
    server.send(wire.INITIAL, wire.close(0x178, frame=6))
    client.finish(f"failed ended peer-transport {0x178}")


@ending("connect: Version Negotiation")
def negotiation(world):
    server = world.scripted(change={wire.VERSION_INFO: bytes.fromhex("0000000100000001")})
    client = world.client(server.address, "get /", "wait", versions=21)
    server.begin()
    server.negotiate([wire.V1])
    server.renew()
    server.respond().complete()
    server.whole()
    server.reply(0)
    client.finish("connected 1", *whole(1), "done")


@ending("connect: the port of the server is closed for a moment")
def closed_port(world):
    """The system of the client may tell that nobody listens there. That is no reason to give up."""
    server, client = world.play("get /a", "wait", idle=4000)
    server.request()
    server.settled()
    address, server.socket = server.address, server.socket.close()
    time.sleep(1.5)
    server.listen_again(address)
    server.reply(0, 200, b"back")
    client.finish("connected 1", *whole(1, b"back"), "done")
