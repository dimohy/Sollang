"""Cases in which the scripted server keeps to the RFCs, but not to the usual course."""
import os, time
import support, wire
from scripted import CERTIFICATE, EXTENSIONS, FINISHED, REQUEST, V1, V2, VERIFY, ticket
from support import case, pattern
from wire import APPLICATION, HANDSHAKE, INITIAL
from world import digest

DATA = pattern(4000)
ECHO = ("request 4000 echo", "wait", "close 7")
RESULT = f"stream 1 {digest(DATA)}"


def exchange(server, client, version=1, *more):
    """Answers the request of ECHO and checks the end."""
    assert server.serve() == DATA, "the server received other data"
    client.finish(f"connected {version}", RESULT, *more, "done")
    found = server.closed()
    assert found and found[:2] == ("application", 7), f"the close of the client: {found}"


def usual(world, version=1, options=None, **settings):
    server = world.scripted(**settings)
    client = world.client(server.address, *ECHO, **(options or {}))
    exchange(server.handshake(), client, version)
    return server


@case("setup: version 1")
def version_1(world):
    server = usual(world)
    offer = server.offer
    assert server.sizes[0] >= 1200 and offer.session == b"" and offer.compression == b"\0", "the first flight"
    assert offer.numbers(wire.SIGNATURES) and offer.extensions[wire.VERSIONS] == b"\x02\x03\x04", "the TLS version"
    assert (offer.name(), offer.protocols()) == ("peer.test", ["echo"]), "the names"
    values = offer.parameters
    assert not values.keys() & {wire.ORIGINAL_ID, wire.RESET_TOKEN, wire.PREFERRED, wire.RETRY_ID}, "parameters that only servers send"
    assert values[wire.SOURCE_ID] == server.destination, "initial_source_connection_id"
    assert values[wire.VERSION_INFO].hex() == "00000001" + "00000001" + "6b3343cf", "version_information"
    assert offer.parameter(wire.STREAMS_BIDI) == 0 and offer.parameter(wire.STREAMS_UNI) == 16, "the stream limits"


@case("setup: version 2")
def version_2(world):
    server = usual(world, 2, dict(versions=2))
    assert server.offer.parameters[wire.VERSION_INFO].hex() == "6b3343cf" * 2, "version_information"


@case("setup: a server that takes P-256 after a HelloRetryRequest")
def other_group(world):
    server = world.scripted(group=wire.P256)
    client = world.client(server.address, *ECHO)
    server.begin()
    server.request_hello(wire.P256)
    assert list(server.offer.shares) == [wire.P256], "the shares of the second ClientHello"
    server.respond().complete()
    exchange(server, client)


@case("setup: a HelloRetryRequest with a cookie")
def cookie(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    server.request_hello(cookie=b"crumbs" * 20)
    assert server.offer.extensions[wire.COOKIE] == wire.opaque(2, b"crumbs" * 20), "the cookie of the second ClientHello"
    server.respond().complete()
    exchange(server, client)


@case("setup: a CertificateRequest in the handshake")
def certificate_request(world):
    server = usual(world, order=(EXTENSIONS, REQUEST, CERTIFICATE, VERIFY, FINISHED))
    assert server.presented == bytes([11, 0, 0, 4]) + bytes(4), "the empty Certificate message"


@case("setup: a flight in many pieces and out of order")
def pieces(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    hello = server.answer_hello()
    server.send_crypto(INITIAL, hello, [[(at, at + 7)] for at in reversed(range(0, len(hello), 7))])
    flight = server.flight()
    server.send_crypto(HANDSHAKE, flight, [[(at, at + 60), (at + 30, at + 90)] for at in reversed(range(0, len(flight), 60))])
    exchange(server.complete(), client)


@case("setup: Handshake and 1-RTT packets before the ServerHello")
def early_packets(world):
    server = world.scripted()
    client = world.client(server.address, "end")
    server.begin()
    hello, flight = server.answer_hello(), server.flight()
    server.send(APPLICATION, wire.PING)
    server.send_crypto(HANDSHAKE, flight)
    server.send_crypto(INITIAL, hello)
    server.complete()
    server.send(APPLICATION, wire.close(5, application=True), repeat=False)
    client.finish("connected 1", "ended peer-application 5", "done")


@case("setup: a server without a connection ID")
def no_identifier(world):
    usual(world, source=b"")


@case("setup: a server without a connection ID and with a reset token")
def no_identifier_but_token(world):
    """RFC 9000 18.2 forbids only preferred_address without a connection ID."""
    usual(world, source=b"", change={wire.RESET_TOKEN: os.urandom(16)})


@case("setup: a flight of more than 20 KB whose first packet comes last", identity="huge")
def large_flight(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    server.send_crypto(INITIAL, server.answer_hello())
    flight = server.flight()
    assert len(flight) > 20_000, f"a flight of {len(flight)} octets"
    pieces = [[(at, at + 1100)] for at in range(0, len(flight), 1100)]
    server.send_crypto(HANDSHAKE, flight, pieces[1:] + pieces[:1])
    exchange(server.complete(), client)


@case("setup: connection IDs of 20 octets")
def long_identifier(world):
    usual(world, source=os.urandom(20))


@case("setup: a preferred address")
def preferred_address(world):
    fresh = os.urandom(8)
    value = bytes([127, 0, 0, 1, 1, 1]) + bytes(18) + wire.opaque(1, fresh) + os.urandom(16)
    server = world.scripted(change={wire.PREFERRED: value})
    client = world.client(server.address, *ECHO)
    server.handshake()
    # Its connection ID has the sequence number 1, so the next one is 2.
    server.sources.add(fresh)
    server.send(APPLICATION, wire.new_id(2, os.urandom(8)))
    exchange(server, client)


@case("setup: unknown transport parameters, tickets and tokens")
def unknown_values(world):
    server = world.scripted(change={0x1B * 31 + 27: b"grease", 0x20: 1200, 0x2AB2: b""})
    client = world.client(server.address, *ECHO)
    server.handshake()
    server.send_crypto(APPLICATION, ticket([(42, b"\xff" * 4), (0x5A5A, b"x")]) + ticket())
    server.send(APPLICATION, wire.new_token(b"for the next time"), wire.new_token(bytes(900)))
    exchange(server, client)


@case("setup: the local port")
def local_port(world):
    port = support.free_port()
    server = world.scripted()
    client = world.client(server.address, "end", local=port)
    server.handshake()
    assert server.client[1] == port, "the port of the client"
    second = world.client(server.address, "end", local=port)
    assert second.gone()[-1] == "failed socket", f"a port that is taken: {second.report()}"
    server.send(APPLICATION, wire.close(0, application=True), repeat=False)
    client.finish("connected 1", "ended peer-application 0", "done")


@case("setup: IPv6")
def ipv6(world):
    if world.program.linux:
        # Its ::1 is not that of this side.
        return
    server = world.scripted(listen="::1")
    client = world.client(server.address, *ECHO, six=1, host="127.0.0.1")
    exchange(server.handshake(), client)


@case("setup: options that are not allowed")
def wrong_options(world):
    port = support.free_port()
    for options in (dict(versions=3), dict(versions=11), dict(versions=121), dict(versions=0), dict(name="peer..test"), dict(name=""), dict(handshake=0),
                    dict(bidi=70_000)):
        client = world.client((world.listen, port), "end", **options)
        assert client.gone() == ["failed options"], f"{options}: {client.report()}"


@case("setup: a host with brackets, a port or a zone")
def wrong_hosts(world):
    """They belong to a URL or to a socket and can be in no certificate. The client does not begin with them."""
    address = world.listen, support.free_port()
    for name in ("[::1]", "[::1]:443", "peer.test:443", "127.0.0.1:443", "::1%1", ":", "::g"):
        client = world.client(address, "end", name=name)
        assert client.gone() == ["failed options"], f"{name}: {client.report()}"


@case("setup: a server address that nobody can reach")
def wrong_endpoints(world):
    """Port 0, and an own address of the other family. The client says so at once."""
    for address, options in (((world.listen, 0), {}), ((world.listen, 0), dict(six=1)), ((world.listen, support.free_port()), dict(six=1, local=support.free_port()))):
        began = time.monotonic()
        client = world.client(address, "end", **options)
        assert client.gone() == ["failed options"] and time.monotonic() - began < 3, f"{address[1]}, {options}: {client.report()}"


# Addresses as the host (RFC 6066 3, RFC 9525)

def address(name):
    @case(f"setup: a certificate for the address {name}", identity="address")
    def action(world):
        server = usual(world, options=dict(name=name))
        assert server.offer.name() is None, "the client has sent an address as server_name"


for text in ("127.0.0.1", "::1", "0:0:0:0:0:0:0:1", "2001:DB8::A:1"):
    address(text)


def wrong_address(name, identity="address"):
    @case(f"setup: {name} is not in a certificate for {'addresses' if identity == 'address' else 'peer.test'}", identity=identity)
    def action(world):
        server = world.scripted()
        client = world.client(server.address, *ECHO, name=name)
        server.begin().respond()
        client.finish(f"ended local-transport {0x100 + 42}", "failed ended")


# The certificate has 127.0.0.2 as a DNS name only.
for text in ("127.0.0.2", "127.0.0.1.", "::2"):
    wrong_address(text)
wrong_address("127.0.0.1", "p256")


@case("setup: an address and an IPv6 connection", identity="address")
def address_with_ipv6(world):
    if world.program.linux:
        # Its ::1 is not that of this side.
        return
    server = world.scripted(listen="::1")
    client = world.client(server.address, *ECHO, six=1, host="127.0.0.1", name="::1")
    exchange(server.handshake(), client)
    assert server.offer.name() is None


@case("setup: an address in every ClientHello", identity="address")
def address_again(world):
    """The client makes another one after a Version Negotiation packet and changes it after a HelloRetryRequest."""
    server = world.scripted(group=wire.P256, change={wire.VERSION_INFO: bytes.fromhex("0000000100000001")})
    client = world.client(server.address, *ECHO, versions=21, name="127.0.0.1")
    server.begin()
    names = [server.offer.name()]
    server.negotiate([V1])
    server.renew()
    names.append(server.offer.name())
    server.request_hello(wire.P256)
    names.append(server.offer.name())
    server.respond().complete()
    assert names == [None] * 3, f"the names in the hellos: {names}"
    exchange(server, client)


@case("setup: a host with the dot of the root")
def rooted_name(world):
    server = usual(world, options=dict(name="peer.test."))
    assert server.offer.name() == "peer.test", "the name in the ClientHello"


# Versions (RFC 9368, RFC 9369)

def switched(first, second, name):
    @case(f"version: a server that changes from version {first} to {second}")
    def action(world):
        server = usual(world, second, dict(versions=f"{first}{second}"), switch=V1 if second == 1 else V2)
        assert server.first_version == (V1 if first == 1 else V2)


switched(1, 2, "up")
switched(2, 1, "down")


@case("version: the server changes the version and sends no version_information")
def switched_silently(world):
    usual(world, 1, dict(versions=21), switch=V1, change={wire.VERSION_INFO: None})


@case("version: a change with lost packets on both sides")
def switched_with_losses(world):
    server = world.scripted(switch=V2)
    client = world.client(server.address, *ECHO)
    server.begin()
    # The client repeats its hello in the first version, which the server has to read as well.
    server.acknowledging = False
    assert server.poll(3) and len(server.initials) > 1, "no repeated hello"
    server.acknowledging = True
    exchange(server.respond().complete(), client, 2)


@case("version: Version Negotiation")
def negotiation(world):
    server = world.scripted(change={wire.VERSION_INFO: bytes.fromhex("0000000100000001")})
    client = world.client(server.address, *ECHO, versions=21)
    server.begin()
    assert server.version == V2
    server.negotiate([0x1A2A3A4A, V1])
    old = server.original, server.destination, server.whole_hello()
    server.renew()
    assert server.version == V1 and server.original != old[0], "the second attempt"
    server.respond().complete()
    assert server.offer.parameters[wire.VERSION_INFO].hex() == "00000001" * 2, "version_information of the second attempt"
    exchange(server, client, 1)


@case("version: false Version Negotiation packets")
def false_negotiation(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    server.negotiate([V2, V1])
    server.negotiate([V2], source=os.urandom(8))
    server.negotiate([V2], destination=os.urandom(12))
    server.negotiate([])
    server.transmit(bytes([0x80]) + bytes(4) + wire.opaque(1, server.destination) + wire.opaque(1, server.original) + b"\x6b\x33\x43")
    exchange(server.respond().complete(), client)


@case("version: a Version Negotiation packet after the ServerHello")
def late_negotiation(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    server.send_crypto(INITIAL, server.answer_hello())
    server.wait(lambda: not server.spaces[INITIAL].waiting)
    server.negotiate([V2])
    server.negotiate([V2], source=server.source)
    server.send_crypto(HANDSHAKE, server.flight())
    exchange(server.complete(), client)


# Retry (RFC 9000 8.1.2 and 17.2.5)

def retried(version):
    @case(f"retry: version {version}")
    def action(world):
        server = world.scripted()
        client = world.client(server.address, *ECHO, versions=version)
        server.begin()
        server.retry(os.urandom(300), os.urandom(20))
        server.source = server.retried
        server.sources = {server.source}
        exchange(server.respond().complete(), client, version)
        assert len(server.initials) > 0


retried(1)
retried(2)


@case("retry: another connection ID after the Retry packet, and a change of the version")
def retry_and_switch(world):
    server = world.scripted(switch=V2)
    client = world.client(server.address, *ECHO)
    server.begin()
    server.retry(source=os.urandom(4))
    exchange(server.respond().complete(), client, 2)


@case("retry: a Retry packet with an empty connection ID")
def retry_without_identifier(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    server.retry(source=b"")
    exchange(server.respond().complete(), client)


@case("retry: Retry packets that do not count")
def false_retries(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    good = server.retry_packet()
    for packet in (server.retry_packet(tag=bytes(16)), server.retry_packet(token=b""), server.retry_packet(source=server.original),
                   server.retry_packet(original=os.urandom(8)), server.retry_packet(version=V2), good[:-1], good[:20]):
        server.transmit(packet)
    server.send_crypto(INITIAL, server.answer_hello())
    server.wait(lambda: not server.spaces[INITIAL].waiting)
    # Too late, because the server has answered.
    server.transmit(good)
    server.send_crypto(HANDSHAKE, server.flight())
    exchange(server.complete(), client)


@case("retry: a second Retry packet")
def second_retry(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    server.retry(source=os.urandom(8))
    server.transmit(server.retry_packet(token=b"another", original=server.first))
    server.transmit(server.retry_packet(token=b"another", original=server.original))
    exchange(server.respond().complete(), client)


# Loss and time in the handshake (RFC 9002 6.2)

@case("time: the client repeats its hello")
def repeated_hello(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    began, hello = time.monotonic(), server.whole_hello()
    times = []
    while len(times) < 4:
        server.poll(5)
        times.append(time.monotonic() - began)
    assert server.whole_hello() == hello and 0.5 < times[0] < 1.6 and times[3] < 6, f"the times of the repetitions: {times}"
    exchange(server.respond().complete(), client)


@case("time: a server that waits for its address validation")
def no_deadlock(world):
    """The client has nothing to repeat after the acknowledgement of its hello, but has to send (RFC 9002 6.2.2.1)."""
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin()
    server.send(INITIAL, wire.ack(server.spaces[INITIAL].largest), repeat=False)
    server.rest(0.1)
    server.acknowledging, before = False, len(server.sizes)
    server.rest(2.5)
    assert len(server.sizes) > before, "no Initial packet of the client after the acknowledgement"
    server.acknowledging = True
    server.send_crypto(INITIAL, server.answer_hello())
    server.wait(lambda: not server.spaces[INITIAL].waiting)
    # The time doubles with each packet that brought no news of the validation (RFC 9002 6.2.1).
    before = len(server.sizes)
    server.wait(lambda: len(server.sizes) > before, 10)
    assert len(server.sizes) > before and server.write[INITIAL] is None, "no Handshake packet of the client after the ServerHello"
    server.send_crypto(HANDSHAKE, server.flight())
    exchange(server.complete(), client)


@case("time: a lost Finished message")
def lost_finished(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO)
    server.begin().respond()
    end, count = time.monotonic() + 5, 0
    # Whatever has Handshake packets gets lost twice.
    while count < 3 and time.monotonic() < end:
        datagram = server.socket.recv(65536)
        if datagram[0] >> 4 & 3 == 2:
            count += 1
    server.sizes.append(len(datagram))
    server.handle(datagram)
    exchange(server.complete(), client)


@case("time: a late HANDSHAKE_DONE")
def late_confirmation(world):
    server = world.scripted()
    server.completing = False
    client = world.client(server.address, *ECHO)
    server.begin()
    server.completing = False
    server.respond()
    assert server.serve() == DATA, "the server received other data"
    # The acknowledgement of a 1-RTT packet confirms the handshake too (RFC 9001 4.1.2).
    client.finish("connected 1", RESULT, "done")
    server.wait(lambda: server.closes)
    assert server.closes and server.closes[0][:2] == ("application", 7), f"the close of the client: {server.closes}"


@case("time: HANDSHAKE_DONE more than once")
def repeated_confirmation(world):
    server = world.scripted()
    client = world.connected(server, *ECHO)
    for _ in range(3):
        server.send(APPLICATION, wire.HANDSHAKE_DONE)
    exchange(server, client)


@case("time: no answer")
def no_answer(world):
    server = world.scripted()
    began = time.monotonic()
    client = world.client(server.address, *ECHO, handshake=1000)
    server.begin()
    client.finish("ended handshake 0", "failed ended")
    assert 0.8 < time.monotonic() - began < 3, "the time until the end"
    assert server.rest(0.2)[-1:] >= [1200] and server.closes[-1:] and server.closes[-1][:2] == ("transport", 0), "the close of the client"


@case("time: nobody at the address")
def nobody(world):
    server = world.scripted()
    server.socket.close()
    client = world.client(server.address, *ECHO, handshake=1000)
    client.finish("ended handshake 0", "failed ended")


@case("time: a server that answers for ever")
def endless_answers(world):
    """The handshake ends after three times its time at the latest."""
    server = world.scripted()
    began = time.monotonic()
    client = world.client(server.address, *ECHO, handshake=700)
    server.begin()
    while not server.closes and time.monotonic() - began < 6:
        server.send(INITIAL, wire.PING, repeat=False)
        server.rest(0.2)
    assert 1.8 < time.monotonic() - began < 4 and server.closes, "the time until the end"
    client.finish("ended handshake 0", "failed ended")


@case("time: a deadline in the handshake")
def deadline(world):
    server = world.scripted()
    began = time.monotonic()
    client = world.client(server.address, *ECHO, budget=700)
    server.begin()
    server.wait(lambda: server.closes)
    assert server.closes and server.closes[0][:2] == ("transport", 12), f"the close of the client: {server.closes}"
    client.finish("failed timed-out")
    assert 0.6 < time.monotonic() - began < 3, "the time until the end"


@case("time: a deadline between the ServerHello and the end of the handshake")
def deadline_with_keys(world):
    server = world.scripted()
    client = world.client(server.address, *ECHO, budget=1000)
    server.begin()
    server.send_crypto(INITIAL, server.answer_hello())
    server.wait(lambda: server.closes)
    assert server.closes and server.closes[0][:2] == ("transport", 12) and server.closes[0].level == HANDSHAKE, f"{server.closes}"
    client.finish("failed timed-out")


@case("time: no time and a cancellation before the start")
def no_time(world):
    server = world.scripted()
    world.client(server.address, *ECHO, budget=0).finish("failed timed-out")
    world.client(server.address, *ECHO, cancel=1).finish("failed cancelled")
    server.socket.settimeout(0.3)
    try:
        server.socket.recv(65536)
    except OSError:
        return
    raise AssertionError("the client has sent something")


@case("time: a deadline and a cancellation while the connection lives")
def control(world):
    server = world.scripted()
    client = world.connected(server, "late", "cancelled", *ECHO)
    exchange(server, client, 1, "late false", "cancelled")


@case("time: calls after the end")
def after_end(world):
    server = world.scripted()
    client = world.connected(server, "end", "again", "again", "openable")
    server.send(APPLICATION, wire.close(2 ** 62 - 1, b"over", application=True), repeat=False)
    code = 2 ** 62 - 1
    client.finish("connected 1", f"ended peer-application {code}", *[f"again ended peer-application {code}", "ended"] * 2, "openable 0 0", "done")
    assert server.silent(0.3), "the client sent something in the draining period"


def idle(own, other, seconds):
    @case(f"time: an idle timeout of {own} ms here and {other} ms there")
    def action(world):
        server = world.scripted(change={wire.IDLE: other or None})
        client = world.connected(server, "end", idle=own)
        server.rest(0.3)
        began = time.monotonic()
        client.finish("connected 1", "ended idle 0", "done")
        assert seconds - 0.7 < time.monotonic() - began < seconds + 0.7, f"the time until the end: {time.monotonic() - began}"
        server.rest(0.1)
        assert not pings(server), "a PING that nobody has asked for"


idle(1500, 30_000, 1.5)
idle(30_000, 1500, 1.5)
idle(1500, 0, 1.5)


@case("time: data that waits for credit keeps a connection open")
def blocked(world):
    server = world.scripted(change={wire.IDLE: 1000, wire.DATA_REMOTE: 5})
    client = world.connected(server, *ECHO)
    server.rest(3)
    server.send(APPLICATION, wire.max_stream_data(0, 1 << 20))
    exchange(server, client)


# A connection that the client keeps alive (RFC 9000 10.1.2)

def pings(server):
    """When the PING frames of the client in 1-RTT packets arrived."""
    return [frame.time for frame in server.frames if frame.kind == 0x01 and frame.space == APPLICATION]


def pauses(times):
    return [round(second - first, 2) for first, second in zip(times, times[1:])]


def kept(own, other):
    @case(f"alive: PING frames with an idle timeout of {own} ms here and {other} ms there")
    def action(world):
        server = world.scripted(change={wire.IDLE: other or None})
        client = world.connected(server, "keep 1", "run 3300", "keep 0", "end", idle=own)
        server.rest(3.5)
        times = pings(server)
        assert 4 <= len(times) <= 7 and all(0.4 < pause < 1 for pause in pauses(times)), f"the time between the PING frames: {pauses(times)}"
        client.finish("connected 1", "ended idle 0", "done")
        assert 0.6 < time.monotonic() - times[-1] < 2, f"the end came {time.monotonic() - times[-1]} s after the last PING"
        server.rest(0.1)
        assert len(pings(server)) == len(times), "a PING after `keep 0`"


kept(1000, 30_000)
kept(30_000, 1000)
kept(1000, 0)


@case("alive: a response that takes longer than the idle timeout")
def late_response(world):
    server = world.scripted(change={wire.IDLE: 1000})
    client = world.connected(server, "keep 1", *ECHO)
    server.rest(3)
    exchange(server, client)


@case("alive: no idle timeout on both sides")
def no_timeout(world):
    server = world.scripted(change={wire.IDLE: None})
    client = world.connected(server, "keep 1", "run 1500", *ECHO, idle=0)
    server.rest(1.2)
    assert not pings(server), "a PING without an idle timeout"
    exchange(server, client)


@case("alive: packets that nobody has to acknowledge do not count")
def silent_packets(world):
    """They do not begin the idle period of the server again, so it still needs the PING frames."""
    server = world.scripted(change={wire.IDLE: 1000})
    client = world.connected(server, "keep 1", "end")
    end = time.monotonic() + 2.7
    while time.monotonic() < end:
        server.send(APPLICATION, wire.PADDING, repeat=False)
        server.rest(0.1)
    times = pings(server)
    assert len(times) >= 3 and all(pause < 1 for pause in pauses(times)), f"the time between the PING frames: {pauses(times)}"
    server.send(APPLICATION, wire.close(0, application=True), repeat=False)
    client.finish("connected 1", "ended peer-application 0", "done")


@case("alive: packets that have to be acknowledged take the place of a PING")
def loud_packets(world):
    server = world.scripted(change={wire.IDLE: 1600})
    client = world.connected(server, "keep 1", "end")
    for _ in range(12):
        server.send(APPLICATION, wire.PING, repeat=False)
        server.rest(0.2)
    assert not pings(server), "a PING without need"
    server.rest(1.2)
    assert pings(server), "no PING after the packets of the server"
    server.send(APPLICATION, wire.close(0, application=True), repeat=False)
    client.finish("connected 1", "ended peer-application 0", "done")


@case("alive: a program that asks for it late")
def late_wish(world):
    server = world.scripted(change={wire.IDLE: 2400})
    client = world.connected(server, "run 1800", "keep 1", "keep 1", "run 1800", *ECHO)
    began = time.monotonic()
    server.wait(lambda: pings(server), 4)
    assert pings(server) and 1.4 < pings(server)[0] - began < 2.3, "the time of the first PING"
    server.rest(1.8)
    assert len(pings(server)) >= 2, "no further PING"
    exchange(server, client)


@case("alive: a server that is gone")
def gone_server(world):
    """The idle period begins again with the PING, but not with its repetitions."""
    server = world.scripted(change={wire.IDLE: 1000})
    client = world.connected(server, "keep 1", "end")
    server.wait(lambda: pings(server))
    server.acknowledging, began = False, time.monotonic()
    server.wait(lambda: len(pings(server)) > 1)
    client.finish("connected 1", "ended idle 0", "done")
    assert 1 < time.monotonic() - began < 2.6, f"the time until the end: {time.monotonic() - began}"


# Streams and limits

@case("stream: the limits of the server")
def limits(world):
    server = world.scripted(change={wire.MAX_DATA: 3000, wire.DATA_REMOTE: 1000, wire.STREAMS_BIDI: 2, wire.STREAMS_UNI: 0})
    client = world.connected(server, "openable", *["request 2000 echo"] * 3, "openable", "wait", "openable", "close 7")
    server.wait(lambda: len(server.streams) == 2 and sum(len(item.data) for item in server.streams.values()) == 2000)
    server.rest(0.3)
    assert {key: len(item.data) for key, item in server.streams.items()} == {0: 1000, 4: 1000}, "the first data"
    server.send(APPLICATION, wire.max_stream_data(0, 5000), wire.max_stream_data(4, 5000))
    server.rest(0.3)
    assert sum(len(item.data) for item in server.streams.values()) == 3000, "the credit of the connection"
    server.send(APPLICATION, wire.max_data(1 << 20))
    for identifier in (0, 4):
        assert server.serve(identifier) == pattern(2000)
    server.rest(0.2)
    assert 8 not in server.streams, "a stream above the limit"
    server.send(APPLICATION, wire.max_streams(3))
    server.wait(lambda: 8 in server.streams)
    server.send(APPLICATION, wire.max_stream_data(8, 5000))
    assert server.serve(8) == pattern(2000)
    expected = [f"stream {index} {digest(pattern(2000))}" for index in (1, 2, 3)]
    client.finish("connected 1", "openable 2 0", "openable 0 0", "openable 0 0", *expected, "done")


@case("stream: the limits of the client follow what the program reads")
def own_limits(world):
    server = world.scripted()
    client = world.connected(server, "pause", "request 0 send", "run 1500", "resume", "wait", "close", window=20_000, streamwindow=10_000)
    server.answer(0)
    data = pattern(40_000)
    server.write_stream(0, data[:10_000])
    server.rest(0.5)
    assert (0x11, 0) not in server.credit and server.credit.get(0x10, 0) <= 20_000, "credit for data that nobody has read"
    server.wait(lambda: server.credit.get((0x11, 0), 0) > 10_000)
    at = 10_000
    while at < len(data):
        server.wait(lambda: min(server.credit.get((0x11, 0), 0), server.credit.get(0x10, 0)) > at)
        end = min(server.credit[(0x11, 0)], server.credit[0x10], len(data))
        assert end > at, "no more credit"
        server.write_stream(0, data[at:end], end == len(data))
        at = end
    client.finish("connected 1", f"stream 1 {digest(data)}", "done")


@case("stream: streams that the server opens in both directions")
def server_streams(world):
    server = world.scripted()
    client = world.connected(server, "run 60000", bidi=2, uni=3)
    first = [server.open_stream(True) for _ in range(2)]
    for identifier in first:
        server.write_stream(identifier, DATA, True)
    for identifier in first:
        assert server.answer(identifier).decode().split() == digest(DATA).split(), "the answer to a stream of the server"
    # The client raises a limit when less than half of the streams is left.
    server.wait(lambda: server.credit.get(0x12, 0) >= 3)
    assert server.credit.get(0x12) in (3, 4), "the limit of the client after two streams"
    pushed = [server.open_stream() for _ in range(3)]
    for identifier in pushed:
        server.write_stream(identifier, DATA, True)
    server.wait(lambda: server.credit.get(0x13, 0) >= 5)
    assert server.credit.get(0x13) in (5, 6), "the limit of the client for one direction"
    server.send(APPLICATION, wire.close(3, application=True), repeat=False)
    client.finish("connected 1", *[f"pushed {digest(DATA)}"] * 5, "ended peer-application 3", "done")


@case("stream: resets and stops")
def codes(world):
    server = world.scripted()
    client = world.connected(server, "request 2000000 echo", "request 1000 echo", "wait", "close")
    server.wait(lambda: len(server.streams) == 2)
    server.send(APPLICATION, wire.stop(0, 11))
    server.wait(lambda: server.incoming(0).reset is not None)
    assert server.streams[0].reset == 11, "the code of the reset that answers STOP_SENDING"
    server.send(APPLICATION, wire.stream(0, b"rest", 0, True))
    server.send(APPLICATION, wire.stream(4, b"part"), wire.reset(4, 22, 10))
    client.finish("connected 1", "stream 1 stopped 11", f"stream 1 {digest(b'rest')}", "stream 2 reset 22", "done")


@case("stream: the client gives up both directions")
def own_codes(world):
    server = world.scripted()
    client = world.connected(server, "request 2000000 echo", "run 300", "reset 1 41", "stop 1 42", "wait", "deliver", "close")
    server.wait(lambda: server.incoming(0).reset is not None and server.incoming(0).stopped is not None)
    assert (server.streams[0].reset, server.streams[0].stopped) == (41, 42), "the codes of the client"
    size = next(frame.size for frame in server.frames if frame.kind == 0x04)
    assert size >= len(server.streams[0].data), "the final size of the reset stream"
    client.finish("connected 1", "delivered", "done")


@case("stream: everything is delivered before the close")
def delivery(world):
    server = world.scripted()
    client = world.connected(server, "post 300000", "wait", "deliver", "close 9")
    server.wait(lambda: server.closes)
    assert bytes(server.streams[2].data) == pattern(300_000) and server.streams[2].complete(), "the data before the close"
    client.finish("connected 1", "delivered", "done")


@case("stream: an event for the delivery, and an end before it")
def awaited_delivery(world):
    server = world.scripted()
    client = world.connected(server, "post 3000", "wait", "await", "run 500", "post 5000", "wait", "deliver", "end")
    server.wait(lambda: "delivered" in client.lines.items)
    server.acknowledging = False
    server.wait(lambda: 6 in server.streams)
    server.send(APPLICATION, wire.close(0, application=True), repeat=False)
    client.finish("connected 1", "delivered", "undelivered", "ended peer-application 0", "done")


def rounds(client, count):
    """Waits until the client has printed so many results of `stalled`."""
    assert client.lines.wait(lambda line: sum(item.startswith("stalled") for item in client.lines.items) >= count), client.report()


@case("stream: streams that the server does not take")
def stalled(world):
    server = world.scripted(change={wire.DATA_REMOTE: 1000})
    client = world.connected(server, "request 4000 echo", "post 5", "run 500", *["stalled 1"] * 4, "run 1500", "stalled 1", "stalled 0", *ECHO[1:])
    rounds(client, 4)
    assert len(server.incoming(0).data) <= 1000
    # An acknowledgement of more octets begins the count again.
    server.send(APPLICATION, wire.max_stream_data(0, 2000))
    server.wait(lambda: len(server.incoming(0).data) == 2000)
    server.wait(lambda: len(client.lines.items) == 7, 5)
    server.send(APPLICATION, wire.max_stream_data(0, 1 << 20))
    exchange(server, client, 1, "stalled", "stalled", "stalled 0", "stalled 0", "stalled", "stalled 0")


@case("stream: a negative limit for streams that the server does not take")
def stalled_without_limit(world):
    """It counts as 0. Stream 0 waits for nothing, stream 2 for credit."""
    server = world.scripted(change={wire.DATA_UNI: 1000})
    client = world.connected(server, "request 10 hold", "post 3000", "run 500", *["stalled -1"] * 3, "stalled 0", "close")
    client.finish("connected 1", "stalled", "stalled 2", "stalled 2", "stalled 2", "done")


@case("stream: isReadable for a stream that only the client writes")
def own_direction(world):
    """`read` answers Unknown for it at once, so there is nothing to wait for."""
    server = world.scripted(change={wire.DATA_UNI: 1000})
    client = world.connected(server, "post 1000000", "request 10 hold", "run 300", "readable 1", "readable 2", "close")
    client.wait("readable")
    client.finish("connected 1", "readable true", "readable false", "done")
    assert client.lines.items[1:3] == ["readable true", "readable false"], f"{client.lines.items}"


@case("stream: data that the server does not acknowledge")
def not_acknowledged(world):
    """The first question only begins the count, because the credit of the handshake came before it."""
    server = world.scripted()
    client = world.connected(server, "run 300", "post 3000", "request 10 hold", "run 300", *["stalled 1"] * 3, "run 1500", "stalled 0", "close")
    server.acknowledging = False
    server.wait(lambda: any(line.startswith("stalled") for line in client.lines.items))
    server.acknowledging = True
    client_lines = lambda: [line for line in client.lines.items if line.startswith("stalled")]
    server.wait(lambda: len(client_lines()) == 4)
    server.wait(lambda: server.closes)
    assert client.lines.wait_end(5) and sorted(client_lines()[2].split()) == ["0", "2", "stalled"], f"the client printed {client.lines.items}"
    assert client_lines()[:2] + client_lines()[3:] == ["stalled"] * 3, f"the client printed {client.lines.items}"


@case("stream: streams that only wait for their turn")
def in_turn(world):
    """A server that takes one stream after the other keeps nobody waiting, as long as the credit of a stream is not used up."""
    server = world.scripted(change={wire.MAX_DATA: 3000})
    client = world.connected(server, "run 300", "post 3000", "request 4000 hold", "run 300", "stalled 0", *["run 400", "stalled 0"] * 4, "close")
    for at in range(1, 6):
        assert client.lines.wait(lambda line: sum(item.startswith("stalled") for item in client.lines.items) >= at), client.report()
        server.send(APPLICATION, wire.max_data(3000 + 500 * at))
    client.finish("connected 1", *["stalled"] * 5, "done")


# Connection IDs and the path

@case("identifier: new connection IDs and their withdrawal")
def new_identifiers(world):
    server = world.scripted()
    client = world.connected(server, *ECHO)
    fresh = [os.urandom(8) for _ in range(3)]
    server.sources.update(fresh)
    for sequence, identifier in enumerate(fresh, 1):
        server.send(APPLICATION, wire.new_id(sequence, identifier))
    server.wait(lambda: not server.spaces[APPLICATION].waiting)
    server.sources.add(last := os.urandom(20)[:8])
    server.send(APPLICATION, wire.new_id(4, last, 3))
    retired = lambda: {frame.value for frame in server.frames if frame.kind == 0x19}
    server.wait(lambda: len(retired()) >= 3)
    assert retired() == {0, 1, 2}, f"the retired connection IDs: {retired()}"
    exchange(server, client)
    assert server.used in (fresh[2], last), "the connection ID after the withdrawal"


@case("identifier: the client gives its own connection IDs")
def own_identifiers(world):
    server = world.scripted()
    client = world.connected(server, *ECHO)
    server.wait(lambda: len(server.identifiers) >= 3)
    assert sorted(server.identifiers) == [1, 2, 3], f"the connection IDs of the client: {sorted(server.identifiers)}"
    old, server.destination = server.destination, server.identifiers[2]
    server.send(APPLICATION, wire.retire_id(0))
    server.wait(lambda: 4 in server.identifiers)
    assert 4 in server.identifiers, "no new connection ID for a retired one"
    exchange(server, client)


@case("path: PATH_CHALLENGE")
def challenge(world):
    server = world.scripted()
    client = world.connected(server, *ECHO)
    for data in (b"question", b"another!"):
        server.send(APPLICATION, wire.challenge(data), pad=1200)
        server.wait(lambda: any(frame.kind == 0x1B and frame.data == data for frame in server.frames))
        assert any(frame.kind == 0x1B and frame.data == data for frame in server.frames), "no PATH_RESPONSE"
    exchange(server, client)


@case("path: datagrams of others")
def strangers(world):
    server = world.scripted()
    client = world.connected(server, *ECHO)
    stranger = world.scripted()
    close = server.packet(APPLICATION, wire.close(1, application=True))
    for datagram in (close, os.urandom(40), b"", bytes(1500)):
        stranger.socket.sendto(datagram, server.client)
    for datagram in (os.urandom(60), b"\x40", bytes(1472), b"\xc0" + os.urandom(1300)):
        server.transmit(datagram)
    # That packet itself was good, but has not come from the server's address.
    exchange(server, client)


@case("path: a stateless reset")
def stateless_reset(world):
    token = os.urandom(16)
    server = world.scripted(change={wire.RESET_TOKEN: token})
    client = world.connected(server, "end")
    for other in (os.urandom(16), bytes(16)):
        server.transmit(b"\x42" + os.urandom(30) + other)
    server.send(APPLICATION, wire.PING)
    server.wait(lambda: not server.spaces[APPLICATION].waiting)
    server.transmit(b"\x42" + os.urandom(30) + token)
    client.finish("connected 1", "ended peer-reset 0", "done")
    assert not server.rest(0.3), "the client answered a stateless reset"


@case("path: a stateless reset for a new connection ID")
def later_reset(world):
    old, token = os.urandom(16), os.urandom(16)
    server = world.scripted(change={wire.RESET_TOKEN: old})
    client = world.connected(server, "end")
    server.sources.add(fresh := os.urandom(8))
    server.send(APPLICATION, wire.new_id(1, fresh, 1, token))
    server.wait(lambda: server.used == fresh)
    # The token of a retired connection ID does not count any more (RFC 9000 10.3.1).
    server.transmit(b"\x42" + os.urandom(30) + old)
    server.send(APPLICATION, wire.PING)
    server.wait(lambda: not server.spaces[APPLICATION].waiting)
    assert not server.spaces[APPLICATION].waiting, "the old token has ended the connection"
    server.transmit(b"\x42" + os.urandom(30) + token)
    client.finish("connected 1", "ended peer-reset 0", "done")


@case("path: a stateless reset of a server without a connection ID")
def reset_without_identifier(world):
    token = os.urandom(16)
    server = world.scripted(source=b"", change={wire.RESET_TOKEN: token})
    client = world.connected(server, "end")
    server.transmit(b"\x42" + os.urandom(30) + os.urandom(16))
    server.send(APPLICATION, wire.PING)
    server.wait(lambda: not server.spaces[APPLICATION].waiting)
    assert not server.spaces[APPLICATION].waiting, "another token has ended the connection"
    server.transmit(b"\x42" + os.urandom(30) + token)
    client.finish("connected 1", "ended peer-reset 0", "done")


@case("path: a stateless reset in the handshake")
def early_reset(world):
    token = os.urandom(16)
    server = world.scripted(change={wire.RESET_TOKEN: token})
    client = world.client(server.address, *ECHO)
    server.begin()
    server.transmit(b"\x42" + os.urandom(30) + token)
    server.send_crypto(INITIAL, server.answer_hello())
    server.transmit(b"\x42" + os.urandom(30) + token)
    server.send_crypto(HANDSHAKE, server.flight())
    exchange(server.complete(), client)


# Keys (RFC 9001 6)

@case("keys: key updates by the server")
def server_updates(world):
    server = world.scripted()
    client = world.connected(server, "end")
    for _ in range(4):
        server.update()
        # Only a packet under the new keys can be opened from now on.
        server.previous = None
        server.send(APPLICATION, wire.PING)
        server.wait(lambda: not server.spaces[APPLICATION].waiting)
        assert not server.spaces[APPLICATION].waiting and server.spaces[APPLICATION].received, "no answer after a key update"
    server.send(APPLICATION, wire.close(0, application=True), repeat=False)
    client.finish("connected 1", "ended peer-application 0", "done")


@case("keys: key updates by the client")
def client_updates(world):
    server = world.scripted()
    # The scripted server sends without a look at the credit, so all of the answer has to fit into the window.
    client = world.connected(server, "request 300000 echo", "wait", "close 7", update=20, streamwindow=400_000)
    data = server.serve(timeout=30)
    client.finish("connected 1", f"stream 1 {digest(data)}", "done")
    assert data == pattern(300_000) and server.updates >= 3, f"{server.updates} key updates"


@case("keys: a late packet under the old keys")
def late_packet(world):
    server = world.scripted()
    client = world.connected(server, "end")
    late = server.packet(APPLICATION, wire.stream(3, b"late", 0, True))
    server.update()
    server.send(APPLICATION, wire.PING)
    server.wait(lambda: not server.spaces[APPLICATION].waiting)
    server.transmit(late)
    client.wait("pushed")
    server.send(APPLICATION, wire.close(0, application=True), repeat=False)
    client.finish("connected 1", f"pushed {digest(b'late')}", "ended peer-application 0", "done")


# The end (RFC 9000 10.2)

@case("close: the client closes with a code")
def own_close(world):
    server = world.scripted()
    client = world.client(server.address, "close 77")
    server.begin().respond().wait(lambda: server.closes)
    assert server.closes[0][:2] == ("application", 77), f"the close of the client: {server.closes}"
    client.finish("connected 1", "done")


@case("close: the client closes and goes on")
def leaving(world):
    server = world.scripted()
    client = world.connected(server, "run 200", "leave 77", "leave 78", "late", "work 1500", "leave 79", "again", "openable", "stalled 0", "close 80")
    server.wait(lambda: server.closes, 1.2)
    assert server.closes and not client.lines.ended, "the call of `next` after `leave` has not told the server"
    client.finish("connected 1", "ended local-application 77", "late true", "again ended local-application 77", "ended", "openable 0 0", "stalled", "done")
    server.rest(0.2)
    assert [item[:2] for item in server.closes] == [("application", 77)], f"the closes of the client: {server.closes}"


@case("close: the client closes after the server")
def leaving_too_late(world):
    server = world.scripted()
    client = world.connected(server, "end", "leave 5", "again", "close 6")
    server.send(APPLICATION, wire.close(4, application=True), repeat=False)
    client.finish("connected 1", "ended peer-application 4", "again ended peer-application 4", "ended", "done")
    assert not server.rest(0.3), "the client sent something in the draining period"


@case("close: the client closes with a request to a server that is gone")
def leaving_with_data(world):
    server = world.scripted()
    client = world.connected(server, "run 200", "request 300000 echo", "run 300", "leave 5", "end")
    server.acknowledging = False
    client.finish("connected 1", "ended local-application 5", "done")
    server.wait(lambda: server.closes)
    assert server.closes and server.closes[0][:2] == ("application", 5), f"the close of the client: {server.closes}"


@case("close: data that the program reads after its own close")
def data_after_own_close(world):
    server = world.scripted()
    client = world.connected(server, "pause", "request 100 hold", "run 900", "leave 5", "late", "resume", "again")
    server.wait(lambda: 0 in server.streams)
    server.send(APPLICATION, wire.stream(0, b"part"), wire.stream(3, DATA[:900], 0, True))
    server.wait(lambda: server.closes)
    lines = client.gone()
    assert lines == ["connected 1", "ended local-application 5", "late true", *lines[3:5], "again ended local-application 5", "ended", "done"] \
        and sorted(lines[3:5]) == [f"pushed {digest(DATA[:900])}", "stream 1 unknown"], f"the client printed {lines}"


@case("close: Closed is the next event after the client's own close")
def events_after_own_close(world):
    """`deliver` receives the answer and keeps its event, which does not come any more. The answer can still be read."""
    server = world.scripted()
    client = world.connected(server, "request 100 hold", "run 200", "work 1000", "deliver", "leave 5", "late", "resume")
    server.wait(lambda: 0 in server.streams)
    server.rest(0.6)
    server.send(APPLICATION, wire.stream(0, DATA[:700], 0, True), repeat=False)
    server.wait(lambda: server.closes)
    lines = client.gone()
    assert lines == ["connected 1", "delivered", "ended local-application 5", "late true", f"stream 1 {digest(DATA[:700])}", "done"], \
        f"the client printed {lines}"


def refused(level, code, name):
    @case(f"close: the server ends the handshake in {name} packets")
    def action(world):
        server = world.scripted()
        client = world.client(server.address, *ECHO)
        server.begin()
        if level == HANDSHAKE:
            server.send_crypto(INITIAL, server.answer_hello())
            server.wait(lambda: not server.spaces[INITIAL].waiting)
        server.send(level, wire.close(code, b"no"), repeat=False)
        client.finish(f"ended peer-transport {code}", "failed ended")


refused(INITIAL, 2, "Initial")
refused(HANDSHAKE, 0x178, "Handshake")


@case("close: data and a close at the same time")
def data_and_close(world):
    server = world.scripted()
    client = world.connected(server, "end")
    server.write_stream(server.open_stream(), DATA[:100], True)
    client.wait("pushed")
    server.send(APPLICATION, wire.close(6), repeat=False)
    client.finish("connected 1", f"pushed {digest(DATA[:100])}", "ended peer-transport 6", "done")


@case("close: data that arrives together with a close")
def data_with_close(world):
    """The client finds everything at once and first gives the program what came before the end."""
    server = world.scripted()
    client = world.connected(server, "request 100 hold", "work 500", "end")
    # The answer has no end.
    server.send(APPLICATION, wire.stream(0, b"part"), repeat=False)
    for at in range(3):
        server.send(APPLICATION, wire.stream(3 + 4 * at, DATA[:1000 + at], 0, True), repeat=False)
    server.send(APPLICATION, wire.stream(15, DATA[:100]), wire.reset(15, 9, 100), wire.stream(19, DATA[:5], 0, True), wire.close(8, application=True),
                repeat=False)
    lines = client.gone()
    assert sorted(lines[1:-2]) == sorted([*(f"pushed {digest(DATA[:1000 + at])}" for at in range(3)), f"pushed {digest(DATA[:5])}",
                                          "stream 0 reset 9"]) and lines[-2:] == ["ended peer-application 8", "done"], f"the client printed {lines}"


@case("close: data that the program reads after the idle timeout")
def data_after_silence(world):
    server = world.scripted()
    client = world.connected(server, "pause", "end", "resume", idle=700)
    server.send(APPLICATION, wire.stream(3, DATA[:900], 0, True))
    server.wait(lambda: client.lines.ended)
    client.finish("connected 1", "ended idle 0", f"pushed {digest(DATA[:900])}", "done")


@case("close: data that the program reads after an error that the client has found")
def data_after_error(world):
    """What was complete before the error is not lost."""
    server = world.scripted()
    client = world.connected(server, "pause", "request 100 hold", "end", "resume", "again")
    server.wait(lambda: 0 in server.streams)
    server.send(APPLICATION, wire.stream(0, b"part"), wire.stream(3, DATA[:900], 0, True), wire.stream(7, DATA[:10], 0, True))
    server.wait(lambda: not server.spaces[APPLICATION].waiting)
    # Another final size than before.
    server.send(APPLICATION, wire.stream(7, DATA[:20], 0, True), repeat=False)
    server.wait(lambda: server.closes)
    assert server.closes[0][:2] == ("transport", 6), f"the close of the client: {server.closes}"
    lines = client.gone()
    assert lines[:2] + lines[-3:] == ["connected 1", "ended local-transport 6", "again ended local-transport 6", "ended", "done"] \
        and sorted(lines[2:-3]) == sorted([f"pushed {digest(DATA[:900])}", f"pushed {digest(DATA[:10])}", "stream 1 unknown"]), f"the client printed {lines}"


@case("close: data that the program reads after a close")
def data_after_close(world):
    server = world.scripted()
    client = world.connected(server, "pause", "request 100 hold", "end", "resume", "again")
    server.wait(lambda: 0 in server.streams)
    server.send(APPLICATION, wire.stream(0, b"part"), wire.stream(3, DATA[:900], 0, True))
    server.wait(lambda: not server.spaces[APPLICATION].waiting)
    server.send(APPLICATION, wire.close(0x100), repeat=False)
    client.finish("connected 1", "ended peer-transport 256", f"pushed {digest(DATA[:900])}", "stream 1 unknown", "again ended peer-transport 256", "ended", "done")
