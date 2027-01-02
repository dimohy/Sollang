"""Clients that break a rule on purpose, and the error code that has to follow.

Numbers in the comments are sections of RFC 9000 unless another RFC is named. Where an RFC leaves the
choice, all permitted ends are listed; None means that the connection may go on.
"""
import os, random, socket, struct, time
import support, wire
from support import case
from wire import ALPN, APPLICATION, GROUPS, HANDSHAKE, INITIAL, KEY_SHARE, PARAMETERS, PING, SIGNATURES, VERSIONS
from wire import ack, challenge, close, crypto, key_shares, message, new_id, number, opaque, stream
from world import QUIET

NO_ERROR, INTERNAL, REFUSED, FLOW, LIMIT, STATE, SIZE, ENCODING, PARAMETER, IDENTIFIERS, VIOLATION, TOKEN, APPLICATION_ERROR, \
    CRYPTO_BUFFER, KEY_UPDATE, AEAD_LIMIT, NO_PATH, VERSION = range(18)
# TLS alerts as transport errors (RFC 9001 4.8).
UNEXPECTED, HANDSHAKE_FAILURE, ILLEGAL, DECODE, DECRYPT, PROTOCOL_VERSION, INSUFFICIENT, MISSING, NO_PROTOCOL = \
    (0x100 + alert for alert in (10, 40, 47, 50, 51, 70, 71, 109, 120))
TOP = (1 << 62) - 1

# Frames in 1-RTT packets. The client has stream 0, which the server holds after 105 octets, and stream 2,
# of which 10 octets have arrived; the server has opened stream 3, which waits for credit.
FRAMES = {
    # 12.4
    "an unknown frame type": ([ENCODING], lambda c: number(0x1F)),
    "an unknown frame type of two octets": ([ENCODING], lambda c: number(0x1234)),
    "a frame type that is longer than needed": ([VIOLATION, None], lambda c: number(1, 2)),
    # RFC 9221 3; without support for that RFC the type is unknown.
    "a DATAGRAM frame that was not permitted": ([VIOLATION, ENCODING], lambda c: b"\x31\x01x"),
    # 13.1, 19.3
    "an ACK of a packet that was never sent": ([VIOLATION], lambda c: ack(c.spaces[2].largest + 1_000_000)),
    "an ACK below packet zero": ([ENCODING], lambda c: ack(1, first=2)),
    "an ACK with a gap below packet zero": ([ENCODING], lambda c: ack(c.spaces[2].largest, 0, [(c.spaces[2].largest, 0)])),
    "an ACK with fewer ranges than it announces": ([ENCODING], lambda c: b"\x02\0\0" + number(1 << 30) + b"\0"),
    "an ACK with the largest delay": ([None], lambda c: ack(c.spaces[2].largest, delay=TOP)),
    "an ACK with ECN counts": ([None], lambda c: ack(c.spaces[2].largest, counts=(1, 2, 3))),
    # 19.4, 4.5, 3
    "RESET_STREAM for a stream of the server": ([STATE], lambda c: wire.reset(3, 0, 0)),
    "RESET_STREAM for a stream that the server did not open": ([STATE], lambda c: wire.reset(1, 0, 0)),
    "RESET_STREAM below the received data": ([SIZE], lambda c: wire.reset(0, 0, 104)),
    "RESET_STREAM beyond the credit": ([FLOW], lambda c: wire.reset(0, 0, 1 << 40)),
    "RESET_STREAM twice with two sizes": ([SIZE], lambda c: wire.reset(0, 0, 200) + wire.reset(0, 0, 201)),
    "RESET_STREAM for a stream above the limit": ([LIMIT], lambda c: wire.reset(4 * c.credit[0x12] + 400, 0, 0)),
    # 19.5
    "STOP_SENDING for a stream that the server cannot send on": ([STATE], lambda c: wire.stop(2, 0)),
    "STOP_SENDING for a stream that the server did not open": ([STATE], lambda c: wire.stop(7, 0)),
    # 19.6, 7.5
    "CRYPTO beyond the largest offset": ([ENCODING, CRYPTO_BUFFER], lambda c: crypto(TOP, b"xy")),
    "CRYPTO far ahead": ([CRYPTO_BUFFER, None], lambda c: crypto(1 << 30, b"xy")),
    # 19.7, 19.20
    "NEW_TOKEN from a client": ([VIOLATION], lambda c: wire.new_token(b"token")),
    "HANDSHAKE_DONE from a client": ([VIOLATION], lambda c: wire.HANDSHAKE_DONE),
    # 19.8, 4.1, 4.5, 4.6
    "STREAM for a stream of the server": ([STATE], lambda c: stream(3, b"x")),
    "STREAM for a stream that the server did not open": ([STATE], lambda c: stream(1, b"x")),
    "STREAM above the bidirectional limit": ([LIMIT], lambda c: stream(4 * c.credit[0x12] + 400, b"x")),
    "STREAM above the unidirectional limit": ([LIMIT], lambda c: stream(4 * c.credit[0x13] + 402, b"x")),
    "STREAM with the largest identifier": ([LIMIT], lambda c: stream(TOP - 3, b"x")),
    "STREAM beyond the largest offset": ([ENCODING, FLOW], lambda c: stream(0, b"xy", TOP)),
    "STREAM without data beyond the credit": ([FLOW], lambda c: stream(0, b"", 1 << 40, True)),
    "STREAM beyond the final size": ([SIZE], lambda c: stream(0, b"x", 200, True) + stream(0, b"x", 201)),
    "STREAM with a second final size": ([SIZE], lambda c: stream(0, b"x", 200, True) + stream(0, b"x", 199, True)),
    "STREAM with an end below the received data": ([SIZE], lambda c: stream(0, b"", 104, True)),
    # 2.2
    "STREAM with other octets at a known offset": ([VIOLATION, None], lambda c: stream(2, b"y" * 10)),
    # 19.9 to 19.14
    "MAX_DATA with a smaller value": ([None], lambda c: wire.max_data(1)),
    "MAX_STREAM_DATA for a stream that the server cannot send on": ([STATE], lambda c: wire.max_stream_data(2, 10)),
    "MAX_STREAM_DATA for a stream that the server did not open": ([STATE], lambda c: wire.max_stream_data(7, 10)),
    "MAX_STREAMS above 2^60": ([ENCODING], lambda c: wire.max_streams((1 << 60) + 1)),
    "MAX_STREAMS above 2^60 for one direction": ([ENCODING], lambda c: wire.max_streams((1 << 60) + 1, False)),
    "MAX_STREAMS with a smaller value": ([None], lambda c: wire.max_streams(0)),
    "DATA_BLOCKED and the other notices": ([None], lambda c: wire.data_blocked(5) + wire.stream_data_blocked(0, 5) + wire.streams_blocked(5)),
    "STREAM_DATA_BLOCKED for a stream of the server": ([STATE], lambda c: wire.stream_data_blocked(3, 0)),
    "STREAMS_BLOCKED above 2^60": ([LIMIT, ENCODING], lambda c: wire.streams_blocked((1 << 60) + 1)),
    # 19.15, 5.1.1
    "NEW_CONNECTION_ID without octets": ([ENCODING], lambda c: new_id(1, b"")),
    "NEW_CONNECTION_ID with 21 octets": ([ENCODING], lambda c: new_id(1, bytes(21))),
    "NEW_CONNECTION_ID that retires itself": ([ENCODING], lambda c: new_id(1, os.urandom(8), retire=2)),
    "NEW_CONNECTION_ID above the limit": ([IDENTIFIERS], lambda c: b"".join(new_id(at, os.urandom(8)) for at in range(1, c.limit(wire.ID_LIMIT) + 1))),
    "NEW_CONNECTION_ID with a used number": ([VIOLATION, None], lambda c: new_id(1, b"12345678") + new_id(1, b"87654321")),
    "NEW_CONNECTION_ID twice": ([None], lambda c: new_id(1, b"12345678", token=bytes(16)) * 2),
    # 19.16
    "RETIRE_CONNECTION_ID for an unknown number": ([VIOLATION], lambda c: wire.retire_id(1000)),
    "RETIRE_CONNECTION_ID for the largest number": ([VIOLATION], lambda c: wire.retire_id(TOP)),
    "RETIRE_CONNECTION_ID for the identifier in use": ([VIOLATION, None], lambda c: wire.retire_id(0)),
    # 19.18
    "PATH_RESPONSE without a challenge": ([VIOLATION, None], lambda c: wire.response(b"12345678")),
    # 19.19
    "CONNECTION_CLOSE with a reason beyond the packet": ([ENCODING], lambda c: b"\x1c\0\0" + number(1 << 40)),
    # RFC 9001 6
    "a TLS KeyUpdate message": ([UNEXPECTED], lambda c: crypto(0, message(24, b"\0"))),
    "a TLS message that only servers send": ([UNEXPECTED], lambda c: crypto(0, message(4, bytes(20)))),
}


def prepared(world, **options):
    """A client with the streams that `FRAMES` describes."""
    client = world.connect(change={wire.DATA_UNI: 1000, **options.pop("change", {})}, **options)
    client.write_stream(client.open_stream(), b"hold\n" + b"x" * 100)
    client.write_stream(client.open_stream(False), b"x" * 10)
    client.write_stream(client.open_stream(), b"open 1 5000\n", True)
    client.wait(lambda: len(client.incoming(3).data) == 1000 and not client.spaces[APPLICATION].waiting)
    assert len(client.incoming(3).data) == 1000, "the stream of the server did not start"
    return client


def frame_case(name, expected, build):
    @case(f"frame: {name}", hostile=True)
    def action(world):
        client = prepared(world)
        client.send(APPLICATION, build(client), repeat=False)
        world.expect(client, *expected)


for name, (expected, build) in FRAMES.items():
    frame_case(name, expected, build)


@case("frame: every frame cut short", hostile=True, cost=3)
def cut_frames(world):
    whole = [ack(3, 1, [(0, 0)]), ack(3, counts=(1, 2, 3)), wire.reset(0, 300, 300), wire.stop(0, 300), crypto(300, b"xyz"),
             wire.new_token(b"xyz"), stream(0, b"xyz", 300), wire.max_data(300), wire.max_stream_data(0, 300), wire.max_streams(300),
             wire.max_streams(300, False), wire.data_blocked(300), wire.stream_data_blocked(0, 300), wire.streams_blocked(300),
             new_id(1, bytes(8)), wire.retire_id(300), challenge(bytes(8)), wire.response(bytes(8)), close(300, b"xyz"), close(300, b"xyz", application=True)]
    for frame in whole:
        for size in {1, len(frame) // 2, len(frame) - 1}:
            client = world.connect()
            client.send(APPLICATION, PING * 4, frame[:size], repeat=False)
            world.expect(client, ENCODING)


@case("frame: random payloads", hostile=True, cost=3)
def random_payloads(world):
    source = random.Random(9000)
    kinds = [*range(0x20), 0x30, 0x31, 0x40]
    for _ in range(60):
        client = world.connect()
        for _ in range(20):
            values = b"".join(number(source.choice((0, 1, 3, 4, 63, 64, 1000, 1 << 30, TOP))) for _ in range(source.randrange(8)))
            client.send(APPLICATION, PING * 4, number(source.choice(kinds)), values, source.randbytes(source.randrange(20)), repeat=False)
        client.rest(0.01)


# The frames that only 0-RTT and 1-RTT packets may carry (12.4, table 3).
LATE = {"RESET_STREAM": wire.reset(0, 0, 0), "STOP_SENDING": wire.stop(0, 0), "NEW_TOKEN": wire.new_token(b"x"), "STREAM": stream(0, b"x"),
        "MAX_DATA": wire.max_data(1), "MAX_STREAM_DATA": wire.max_stream_data(0, 1), "MAX_STREAMS": wire.max_streams(1),
        "DATA_BLOCKED": wire.data_blocked(1), "STREAM_DATA_BLOCKED": wire.stream_data_blocked(0, 1), "STREAMS_BLOCKED": wire.streams_blocked(1),
        "NEW_CONNECTION_ID": new_id(1, bytes(8)), "RETIRE_CONNECTION_ID": wire.retire_id(0), "PATH_CHALLENGE": challenge(bytes(8)),
        "PATH_RESPONSE": wire.response(bytes(8)), "HANDSHAKE_DONE": wire.HANDSHAKE_DONE, "an application CONNECTION_CLOSE": close(0, application=True)}


def halfway(world, **options):
    """A client that has the server's whole flight and has not sent its Finished message."""
    client = world.client(**options)
    client.finishing = False
    client.send_hello()
    client.wait(lambda: client.established)
    assert client.established, f"the server's flight is incomplete: {client.closes}"
    return client


@case("frame: frames that Handshake packets must not carry", hostile=True, cost=2)
def late_in_handshake(world):
    for name, frame in LATE.items():
        client = halfway(world)
        client.send(HANDSHAKE, frame, repeat=False)
        try:
            world.expect(client, VIOLATION)
        except AssertionError as error:
            raise AssertionError(f"{name}: {error}") from None


@case("frame: frames that Initial packets must not carry", hostile=True, cost=2)
def late_in_initial(world):
    # 17.2.2 leaves it to the server whether it closes or drops the packet.
    for frame in LATE.values():
        client = world.client()
        client.send_hello(before=frame)
        world.expect(client, VIOLATION, None)


# Headers

@case("header: reserved bits in 1-RTT packets", hostile=True)
def reserved_short(world):
    for bits in (1, 2, 3):
        client = world.connect()
        client.send(APPLICATION, PING, reserved=bits)
        world.expect(client, VIOLATION)


@case("header: reserved bits in Handshake packets", hostile=True)
def reserved_handshake(world):
    client = halfway(world)
    client.send(HANDSHAKE, PING, reserved=2, repeat=False)
    world.expect(client, VIOLATION)


@case("header: reserved bits in Initial packets", hostile=True)
def reserved_initial(world):
    client = world.client()
    client.send_hello(reserved=1)
    world.expect(client, VIOLATION, None)


@case("header: packets without frames", hostile=True)
def no_frames(world):
    client = world.connect()
    client.transmit(client.packet(APPLICATION, b"", number_size=4))
    world.expect(client, VIOLATION)
    client = halfway(world)
    client.transmit(client.packet(HANDSHAKE, b"", number_size=4))
    world.expect(client, VIOLATION)


@case("header: packets without the fixed bit are dropped", hostile=True)
def no_fixed_bit(world):
    client = world.connect()
    client.send(APPLICATION, wire.HANDSHAKE_DONE, fixed=False, repeat=False)
    world.expect(client, None)


@case("header: every damaged packet of a connection is dropped", hostile=True)
def damaged_packets(world):
    client = world.connect()
    source = random.Random(1)
    for _ in range(300):
        packet = bytearray(client.packet(APPLICATION, stream(0, b"close 1\n", fin=True)))
        packet[source.randrange(9, len(packet))] ^= 1 << source.randrange(8)
        client.transmit(bytes(packet))
    world.expect(client, None)


@case("header: forged 1-RTT packets", hostile=True, cost=2)
def forged_packets(world):
    client = world.connect()
    for at in range(20_000):
        # The first octet varies the key phase, so that the server also tries the next keys.
        client.transmit(bytes([0x40 | at & 0x3F]) + client.destination + os.urandom(20 + at % 100))
        if at % 200 == 0:
            client.poll(0.001)
    world.expect(client, None)


@case("header: coalesced packets for another connection are dropped", hostile=True)
def foreign_coalesced(world):
    # 12.2: the second packet of the datagram names another connection.
    client, other = world.connect(), world.connect()
    foreign = other.packet(APPLICATION, stream(0, b"close 1\n", fin=True))
    client.transmit(client.packet(HANDSHAKE, PING * 4, keys=client.write[APPLICATION]), foreign)
    world.expect(client, None)
    world.expect(other, None)


@case("header: datagrams of junk", hostile=True)
def junk(world):
    source, plain = random.Random(2), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    plain.setblocking(False)
    sample = world.client()
    valid = sample.packet(INITIAL, crypto(0, sample.hello), pad=1200)
    for size in range(1500):
        data = source.randbytes(size)
        for item in (data, bytes([0x40 | size & 0x3F]) + data[1:], bytes([0xC0 | size & 0x3F, 0, 0, 0, 1]) + data[5:], valid[:size]):
            try:
                plain.sendto(item, world.server.address)
            except OSError:
                pass
        if size % 50 == 0:
            time.sleep(0.005)
    plain.close()


@case("header: damaged Initial packets", hostile=True)
def damaged_initial(world):
    source = random.Random(3)
    for at in range(400):
        client = world.client()
        packet = bytearray(client.packet(INITIAL, crypto(0, client.hello), pad=1200))
        # Most changes hit the header, whose lengths the server must check before it can decrypt.
        for _ in range(source.randrange(1, 4)):
            packet[source.randrange(40 if at % 4 else 1200)] = source.randrange(256)
        client.transmit(bytes(packet))
        client.socket.close()


@case("header: impossible lengths in long headers", hostile=True)
def impossible_lengths(world):
    client = world.client()
    for length in (0, 1, 3, 19, 20, 1300, 16383):
        client.transmit(client.packet(INITIAL, crypto(0, client.hello), pad=1200, length=length))
    head = b"\xc3" + struct.pack(">I", wire.V1)
    for tail in (b"\xff" + bytes(1190), b"\x08" + bytes(8) + b"\xff" + bytes(1190), b"\x08" + bytes(8) + b"\0" + b"\xff" * 8 + bytes(1190),
                 b"\x15" + bytes(1190), b"\x08" + bytes(8) + b"\x15" + bytes(1190), b"\0\0" + bytes(1190)):
        client.transmit(head + tail)
    assert not client.rest(0.3) or client.closes, "an answer to an impossible packet"


@case("header: packet numbers with the largest gaps", hostile=True)
def number_gaps(world):
    client = world.connect()
    for value in (1000, 1_000_000, 1 << 30, (1 << 30) + (1 << 31) - 100):
        client.send(APPLICATION, PING, packet_number=value, number_size=4)
        world.echo(client)


@case("header: 0-RTT packets without a session are dropped", hostile=True)
def early_data(world):
    # A server without the keys must not treat them as an error (RFC 9001 5.7, 4.6.2).
    client = world.client()
    early = client.packet(APPLICATION, stream(0, b"close 1\n", fin=True), kind=1, keys=wire.Keys(os.urandom(32), wire.V1), pad=1200)
    client.send_hello()
    client.transmit(early)
    world.echo(world.established(client.complete()))


# TLS

def signatures(*values):
    return opaque(2, b"".join(struct.pack(">H", value) for value in values))


HELLOS = {
    # RFC 7301 3.2, RFC 9001 8.1
    "no common application protocol": ([NO_PROTOCOL], dict(alpn=("other", "h3"))),
    "no list of application protocols": ([NO_PROTOCOL], dict(edit=lambda h: h.remove(ALPN))),
    "an empty list of application protocols": ([DECODE, ILLEGAL], dict(edit=lambda h: h.set(ALPN, b"\0\0"))),
    # RFC 8446 4.1.1, 4.1.2
    "no common cipher suite": ([HANDSHAKE_FAILURE, INSUFFICIENT], dict(suites=(0x1304, 0x1305))),
    "no common group": ([HANDSHAKE_FAILURE, INSUFFICIENT], dict(groups=(wire.FFDHE,), shares=(wire.FFDHE,))),
    "no usable signature algorithm": ([HANDSHAKE_FAILURE], dict(edit=lambda h: h.set(SIGNATURES, signatures(0x0808)))),
    "a compression method": ([ILLEGAL], dict(edit=lambda h: setattr(h, "compression", b"\1\0"))),
    "only TLS 1.2": ([PROTOCOL_VERSION], dict(edit=lambda h: h.set(VERSIONS, b"\2\3\3"))),
    "no supported_versions": ([PROTOCOL_VERSION], dict(edit=lambda h: h.remove(VERSIONS))),
    # RFC 8446 9.2, RFC 9001 8.2
    "no signature_algorithms": ([MISSING], dict(edit=lambda h: h.remove(SIGNATURES))),
    "no supported_groups": ([MISSING], dict(edit=lambda h: h.remove(GROUPS))),
    "no key_share": ([MISSING], dict(edit=lambda h: h.remove(KEY_SHARE))),
    "no transport parameters": ([MISSING], dict(edit=lambda h: h.remove(PARAMETERS))),
    # RFC 9001 8.4: SHOULD
    "a session identifier": ([VIOLATION, None], dict(edit=lambda h: setattr(h, "session", bytes(32)))),
    # RFC 8446 4.2: the alert for a second extension of one type is not named.
    "an extension twice": ([ILLEGAL, DECODE], dict(edit=lambda h: h.extensions.append(h.extensions[0]))),
    # RFC 8446 4.2.8: servers may check these two.
    "a share for a group that is not offered": ([ILLEGAL, None], dict(groups=(wire.P256,), shares=(wire.X25519, wire.P256))),
    "two shares for one group": ([ILLEGAL, None], dict(edit=lambda h: h.set(KEY_SHARE, key_shares([(wire.X25519, os.urandom(32))] * 2)))),
    "an X25519 share of 31 octets": ([ILLEGAL, DECODE], dict(edit=lambda h: h.set(KEY_SHARE, key_shares([(wire.X25519, os.urandom(31))])))),
    # RFC 8446 7.4.2 demands the check and names no alert.
    "an X25519 share of zeros": ([ILLEGAL, HANDSHAKE_FAILURE, DECODE], dict(edit=lambda h: h.set(KEY_SHARE, key_shares([(wire.X25519, bytes(32))])))),
    "a P-256 share that is no point": ([ILLEGAL, DECODE], dict(edit=lambda h: h.set(KEY_SHARE, key_shares([(wire.P256, b"\4" + bytes(64))])))),
    "a compressed P-256 share": ([ILLEGAL, DECODE], dict(edit=lambda h: h.set(KEY_SHARE, key_shares([(wire.P256, b"\2" + os.urandom(32))])))),
    "a cut extension": ([DECODE, ILLEGAL], dict(edit=lambda h: h.set(KEY_SHARE, key_shares([(wire.X25519, os.urandom(32))])[:-1]))),
}


def hello_case(name, expected, options):
    @case(f"hello: {name}", hostile=True)
    def action(world):
        client = world.client(**options)
        client.send_hello()
        world.expect(client, *expected)


for name, (expected, options) in HELLOS.items():
    hello_case(name, expected, options)


def grown(extra):
    """An edit that appends octets to the transport parameters."""
    return lambda hello: hello.set(PARAMETERS, dict(hello.extensions)[PARAMETERS] + extra)


# 7.4, 18.2; the version information is RFC 9368 4.
BAD_PARAMETERS = {
    "original_destination_connection_id": ([PARAMETER], {wire.ORIGINAL_ID: bytes(8)}),
    "stateless_reset_token": ([PARAMETER], {wire.RESET_TOKEN: bytes(16)}),
    "preferred_address": ([PARAMETER], {wire.PREFERRED: bytes(24) + b"\x08" + bytes(24)}),
    "retry_source_connection_id": ([PARAMETER], {wire.RETRY_ID: bytes(8)}),
    "max_udp_payload_size 1199": ([PARAMETER], {wire.PAYLOAD_SIZE: 1199}),
    "ack_delay_exponent 21": ([PARAMETER], {wire.ACK_EXPONENT: 21}),
    "max_ack_delay 16384": ([PARAMETER], {wire.ACK_DELAY: 1 << 14}),
    "active_connection_id_limit 1": ([PARAMETER], {wire.ID_LIMIT: 1}),
    "initial_max_streams_bidi above 2^60": ([PARAMETER], {wire.STREAMS_BIDI: (1 << 60) + 1}),
    "initial_max_streams_uni above 2^60": ([PARAMETER], {wire.STREAMS_UNI: (1 << 60) + 1}),
    "disable_active_migration with a value": ([PARAMETER], {wire.NO_MIGRATION: b"\0"}),
    "an integer with more octets": ([PARAMETER], {wire.MAX_DATA: b"\1\2"}),
    "an integer with fewer octets": ([PARAMETER], {wire.MAX_DATA: b"\x80\0"}),
    "an integer without octets": ([PARAMETER], {wire.MAX_DATA: b""}),
    "no initial_source_connection_id": ([PARAMETER], {wire.SOURCE_ID: None}),
    # 7.3 permits both codes.
    "another initial_source_connection_id": ([PARAMETER, VIOLATION], {wire.SOURCE_ID: b"12345678"}),
    "version information with another chosen version": ([VERSION], {wire.VERSION_INFO: struct.pack(">3I", wire.V2, wire.V2, wire.V1)}),
    "version information with version zero": ([PARAMETER], {wire.VERSION_INFO: struct.pack(">3I", wire.V1, wire.V1, 0)}),
    "version information without the chosen version": ([PARAMETER], {wire.VERSION_INFO: struct.pack(">2I", wire.V1, wire.V2)}),
    "version information of seven octets": ([PARAMETER], {wire.VERSION_INFO: bytes(3) + b"\1" + bytes(3)}),
}


def parameter_case(name, expected, change):
    @case(f"parameter: {name}", hostile=True)
    def action(world):
        client = world.client(change=change)
        client.send_hello()
        world.expect(client, *expected)


for name, (expected, change) in BAD_PARAMETERS.items():
    parameter_case(name, expected, change)


@case("parameter: a parameter twice", hostile=True)
def parameter_twice(world):
    client = world.client(edit=grown(wire.parameters({wire.IDLE: 1000})))
    client.send_hello()
    world.expect(client, PARAMETER)


@case("parameter: a cut list", hostile=True)
def parameter_cut(world):
    for extra in (b"\x40", b"\x01", b"\x3e\x05abcd", b"\x3e" + number(1 << 40)):
        client = world.client(edit=grown(extra))
        client.send_hello()
        world.expect(client, PARAMETER)


@case("parameter: the outermost permitted values", hostile=True)
def parameter_outermost(world):
    client = world.connect(change={wire.IDLE: TOP, wire.PAYLOAD_SIZE: TOP, wire.MAX_DATA: TOP, wire.DATA_LOCAL: TOP, wire.DATA_REMOTE: TOP,
                                   wire.DATA_UNI: TOP, wire.STREAMS_BIDI: 1 << 60, wire.STREAMS_UNI: 1 << 60, wire.ACK_EXPONENT: 20,
                                   wire.ACK_DELAY: (1 << 14) - 1, wire.ID_LIMIT: TOP, wire.NO_MIGRATION: b"", 0x3E: os.urandom(100), 27: b""})
    world.echo(client)
    assert len(client.request(b"send 100000\n")) == 100_000


# The handshake after the ClientHello

@case("handshake: another message than a ClientHello", hostile=True)
def wrong_first_message(world):
    for kind in (0, 2, 20, 24, 255):
        client = world.client()
        client.send(INITIAL, crypto(0, message(kind, client.hello[4:])), repeat=False)
        world.expect(client, UNEXPECTED)


@case("handshake: a second ClientHello", hostile=True)
def second_hello(world):
    # RFC 9001 4.1.3: no new data in a level that is complete. An acknowledgement in a Handshake packet would let
    # the server drop the Initial keys.
    client = world.client()
    client.finishing = client.acknowledging = False
    client.send_hello()
    assert client.wait(lambda: client.established), f"the server's flight is incomplete: {client.closes}"
    client.send(INITIAL, crypto(len(client.hello), client.hello), repeat=False)
    world.expect(client, VIOLATION, UNEXPECTED)


@case("handshake: octets after the ClientHello", hostile=True)
def after_hello(world):
    client = world.client()
    client.send(INITIAL, crypto(0, client.hello + b"\x01"), repeat=False)
    world.expect(client, VIOLATION, UNEXPECTED)


@case("handshake: a wrong Finished message", hostile=True)
def wrong_finished(world):
    client = halfway(world)
    client.send_finished(message(20, bytes(32)))
    world.expect(client, DECRYPT)


@case("handshake: a Finished message of another size", hostile=True)
def short_finished(world):
    for size in (0, 31, 33):
        client = halfway(world)
        client.send_finished(message(20, bytes(size)))
        world.expect(client, DECODE, DECRYPT)


@case("handshake: octets after the Finished message", hostile=True)
def after_finished(world):
    client = halfway(world)
    client.send_finished(client.final + b"\x14")
    world.expect(client, VIOLATION, UNEXPECTED)


@case("handshake: other messages instead of Finished", hostile=True)
def other_messages(world):
    # Certificate, CertificateVerify, EndOfEarlyData, KeyUpdate and an unknown type.
    for kind, body in ((11, bytes(4)), (15, b"\4\3\0\0"), (5, b""), (24, b"\0"), (99, b"")):
        client = halfway(world)
        client.send_finished(message(kind, body))
        world.expect(client, UNEXPECTED)


@case("handshake: CRYPTO far ahead of the hello", hostile=True)
def crypto_ahead(world):
    # 7.5: 4,096 octets out of order must fit; this is far more.
    client = world.client()
    client.send(INITIAL, crypto(1 << 32, b"xyz"), repeat=False)
    world.expect(client, CRYPTO_BUFFER)


@case("handshake: a ClientHello without end", hostile=True, cost=2)
def endless_hello(world):
    for announced in ((1 << 24) - 1, 200_000):
        client = world.client()
        data = b"\1" + announced.to_bytes(3, "big") + os.urandom(150_000)
        for at in range(0, len(data), 1100):
            client.send(INITIAL, crypto(at, data[at:at + 1100]), repeat=False)
            client.poll(0.001)
            if client.closes:
                break
        world.expect(client, CRYPTO_BUFFER, DECODE, ILLEGAL, UNEXPECTED)


@case("handshake: conflicting pieces of a ClientHello", hostile=True)
def conflicting_hello(world):
    client = world.client()
    client.send(INITIAL, crypto(100, b"x" * 100), repeat=False)
    client.send(INITIAL, crypto(100, b"y" * 100), repeat=False)
    world.expect(client, VIOLATION, None)


@case("handshake: 300 damaged ClientHellos", hostile=True, cost=3)
def damaged_hellos(world):
    source = random.Random(4)
    for _ in range(300):
        client = world.client()
        hello = bytearray(client.hello)
        for _ in range(source.randrange(1, 4)):
            hello[source.randrange(4, len(hello))] = source.randrange(256)
        # The answers are not looked at: a changed hello can be a valid one with other wishes.
        client.send(INITIAL, crypto(0, bytes(hello)), repeat=False)
        client.socket.close()


@case("handshake: 1-RTT packets before the Finished message are not processed", hostile=True)
def early_application(world):
    # RFC 9001 5.7
    client = halfway(world)
    client.send(APPLICATION, stream(client.open_stream(), b"echo\nearly", fin=True), repeat=False)
    client.rest(0.3)
    assert not client.incoming(0).data and not client.closes, "the server answered before the handshake was complete"
    client.send_finished()
    world.echo(world.established(client.complete()))


# Limits

@case("keys: a packet under new keys with a lower number than one under old keys", hostile=True)
def disordered_keys(world):
    # RFC 9001 6.4. In the second round the first packet under the new keys has a permitted number.
    for first in ((), (9,)):
        client = world.connect()
        client.rest(0.1)
        start = client.spaces[APPLICATION].next
        client.send(APPLICATION, PING, packet_number=start + 5, repeat=False)
        client.update()
        for packet_number in (*first, 1):
            client.send(APPLICATION, PING, packet_number=start + packet_number, repeat=False)
        world.expect(client, KEY_UPDATE)


@case("limit: an acknowledgement of a packet number that the server has left out", hostile=True)
def optimistic_client(world):
    # 21.4: a client that acknowledges packets without having received them would be sent too much at once.
    client = world.connect()
    assert client.request(b"send 200000\n") == support.pattern(200_000)
    client.rest(0.2)
    received = client.spaces[APPLICATION]
    assert len(received.received) > 1, "no packet number was left out"
    client.send(APPLICATION, ack(received.largest, received.largest), repeat=False)
    world.expect(client, VIOLATION)


@case("limit: the last permitted octet of a stream and the next one", hostile=True, streamwindow=1 << 16)
def stream_credit(world):
    client = world.connect()
    client.send(APPLICATION, stream(client.open_stream(), b"hold\n"), stream(0, b"x", 65_535))
    world.expect(client, None)
    client.send(APPLICATION, stream(0, b"x", 65_536))
    world.expect(client, FLOW)


@case("limit: the last permitted octet of a connection and the next one", hostile=True, window=1 << 16, streamwindow=1 << 15)
def connection_credit(world):
    client = world.connect()
    for identifier in (0, 4):
        client.send(APPLICATION, stream(identifier, b"hold\n"), stream(identifier, b"x", 32_767))
    client.wait(lambda: not client.spaces[APPLICATION].waiting)
    client.rest(0.1)
    assert not client.closes, f"closed within the credit: {client.closes[0]}"
    client.send(APPLICATION, stream(8, b"x"))
    world.expect(client, FLOW)


@case("limit: the credit counts final sizes", hostile=True, window=1 << 16, streamwindow=1 << 15)
def final_credit(world):
    # 4.5: the final size of a reset stream uses credit like data.
    client = world.connect()
    client.send(APPLICATION, stream(0, b"hold\n"), stream(4, b"hold\n"), wire.reset(0, 0, 32_768), stream(4, b"", 32_768, True), stream(8, b"x"))
    world.expect(client, FLOW)


@case("limit: the last permitted streams and the next ones", hostile=True, bidi=3, uni=3)
def stream_count(world):
    client = world.connect()
    # Stream 8 opens streams 0 and 4 as well (3.2).
    client.send(APPLICATION, stream(8, b"echo\nlast", fin=True))
    assert client.answer(8) == b"last"
    client.send(APPLICATION, stream(10, b"last", fin=True))
    assert world.server.wait("received", client.index)[0] == "4"
    limit = client.credit[0x12]
    client.send(APPLICATION, stream(4 * limit + 4, b"echo\n", fin=True))
    world.expect(client, LIMIT)
    client = world.connect()
    client.send(APPLICATION, stream(14, b"x"))
    world.expect(client, LIMIT)


@case("limit: gaps between all octets", hostile=True, cost=2)
def many_gaps(world):
    # A server may refuse such a stream; it must not take more time or memory with every piece.
    client = world.connect()
    client.send(APPLICATION, stream(client.open_stream(), b"sink\n"))
    for at in range(0, 40_000, 100):
        client.send(APPLICATION, *(stream(0, b"x", 5 + (at + step) * 2) for step in range(100)), repeat=False)
        client.poll(0.001)
    world.expect(client, INTERNAL, VIOLATION, None)


@case("limit: streams that are opened and reset at once", hostile=True, bidi=20, cost=3)
def rapid_resets(world):
    client = world.connect()
    for at in range(1000):
        client.wait(lambda: client.credit[0x12] > at, 5)
        assert client.credit[0x12] > at, f"no credit for stream {at}: {client.closes}"
        client.opened[0] = at + 1
        client.send(APPLICATION, stream(4 * at, b"send 100000\n"), wire.reset(4 * at, 8, 12), wire.stop(4 * at, 8))
    world.expect(client, None)


@case("limit: a flood of small frames", hostile=True, cost=2)
def small_frames(world):
    client = world.connect()
    for at in range(300):
        client.send(APPLICATION, b"".join(challenge(struct.pack(">Q", at * 100 + step)) for step in range(100)), repeat=False)
        client.send(APPLICATION, PING * 1000, repeat=False)
        client.send(APPLICATION, wire.max_data(1 << 31) * 100, wire.max_streams(1000) * 100, repeat=False)
        client.poll(0.001)
    client.rest(0.3)
    world.expect(client, None)


@case("limit: connection identifiers that are retired without end", hostile=True, cost=2)
def retired_identifiers(world):
    # 5.1.2: a server may close when too many retirements wait for an acknowledgement.
    client = world.connect()
    for sequence in range(1, 3000):
        client.send(APPLICATION, new_id(sequence, struct.pack(">Q", sequence), retire=sequence), repeat=False)
        client.sources.add(struct.pack(">Q", sequence))
        if sequence % 10 == 0:
            client.poll(0.001)
        if client.closes:
            break
    world.expect(client, IDENTIFIERS, None)


@case("limit: an identifier that is retired before it was sent", hostile=True)
def early_retirement(world):
    # 19.16. The packets with fresh identifiers wait for the congestion window, which stays full. Only a probe can
    # carry them; then the client tries it again with the next one.
    client = world.connect()
    assert client.wait(lambda: len(client.identifiers) == client.values[wire.ID_LIMIT]), "the server did not send its identifiers"
    client.acknowledging = False
    client.write_stream(client.open_stream(), b"send 1000000\n", True)
    client.rest(0.3)
    for _ in range(20):
        known = max(client.identifiers)
        client.send(APPLICATION, b"".join(wire.retire_id(sequence) for sequence in range(1, known + 1)), repeat=False)
        client.send(APPLICATION, wire.retire_id(known + 1), repeat=False)
        if client.wait(lambda: client.closes or max(client.identifiers) > known + 1, 2) and client.closes:
            break
    world.expect(client, VIOLATION)


@case("limit: ended connections keep nobody out", hostile=True, cost=5)
def ended_connections(world):
    # 10.2: they last for three probe timeouts, and the client can make this time long.
    clients = []
    for _ in range(300):
        client = world.client(change={wire.ACK_DELAY: 16_383, wire.IDLE: QUIET})
        client.send_hello()
        assert client.wait(lambda: client.confirmed or client.closes), "no answer"
        if client.closes:
            assert client.closes[0][:2] == ("transport", REFUSED), f"a full server answered {client.closes[0]}"
            break
        clients.append(world.established(client))
    for client in clients:
        client.send(APPLICATION, close(0, application=True), repeat=False)
        world.ended(client, "peer-application", 0)
    world.echo(world.connect())


@case("limit: a client that comes together with the end of the others", connections=2, busy=300)
def change_of_clients(world):
    """While the program works, both clients of a full server leave and a new one arrives, so the server reads all of that at once."""
    clients = [world.connect(), world.connect()]
    # A server that ignores the configured limit would also accept the last client.
    extra = world.client()
    extra.send_hello()
    world.expect(extra, REFUSED)
    clients[0].write_stream(clients[0].open_stream(), b"echo\nabc", True)
    clients[0].rest(0.1)
    for client in clients:
        client.send(APPLICATION, close(0, application=True), repeat=False)
    world.echo(world.connect())


@case("limit: a retired identifier when the server has none left", hostile=True, cost=2)
def last_identifier(world):
    """The client makes the server give up its spare identifier with an address that never answers, then retires the other
    one with a number that the server knows already. Nothing is left that the server could send to (19.15)."""
    client = world.connect()
    fresh, token = os.urandom(8), os.urandom(16)
    client.sources.add(fresh)
    client.send(APPLICATION, new_id(1, fresh, 0, token))
    client.wait(lambda: not client.spaces[APPLICATION].waiting and 1 in client.identifiers)
    first, old = client.destination, client.rebind()
    client.destination, client.answering = client.identifiers[1], False
    client.send(APPLICATION, PING)
    given_up = lambda: any(frame.kind == 0x19 and frame.value == 1 for frame in client.frames)
    # Until the server believes that nobody is there.
    client.rest(5)
    away, client.socket = client.socket, old
    client.destination = first
    client.send(APPLICATION, PING)
    assert client.wait(given_up, 3), "the server still has two identifiers of the client"
    client.send(APPLICATION, new_id(1, fresh, 1, token), repeat=False)
    away.close()
    world.expect(client, VIOLATION)


# Closing

@case("close: CONNECTION_CLOSE in every phase", hostile=True)
def close_everywhere(world):
    first = world.client()
    first.send(INITIAL, close(REFUSED, b"instead of a hello"), repeat=False)
    second = world.client()
    second.send(INITIAL, crypto(0, second.hello), close(REFUSED), repeat=False)
    third = halfway(world)
    third.transmit(third.packet(INITIAL, close(VIOLATION), pad=1200))
    fourth = halfway(world)
    fourth.send(HANDSHAKE, close(DECRYPT, b"in the handshake", 6), repeat=False)
    for kind, application, code in (("peer-transport", False, INTERNAL), ("peer-application", True, 4711), ("peer-application", True, TOP)):
        client = world.connect()
        client.send(APPLICATION, close(code, "Grüße \u0000".encode() + b"\xff", application=application), repeat=False)
        world.ended(client, kind, code)


@case("close: an application close in the handshake", hostile=True)
def application_close_early(world):
    # 12.5: only the transport variant is permitted here.
    client = halfway(world)
    client.send(HANDSHAKE, close(5, application=True), repeat=False)
    world.expect(client, VIOLATION)


@case("close: a closed connection repeats its close and does nothing else", hostile=True)
def closing_state(world):
    # 10.2.1
    client = prepared(world)
    client.send(APPLICATION, wire.HANDSHAKE_DONE, repeat=False)
    client.wait(lambda: client.closes)
    client.frames.clear()
    before = len(client.sizes)
    for _ in range(50):
        client.send(APPLICATION, stream(8, b"echo\nx", fin=True), repeat=False)
    # The server may send the same packet again, which counts as a duplicate here.
    client.wait(lambda: len(client.sizes) > before, 1)
    assert len(client.sizes) > before, "no repeated close"
    client.rest(0.2)
    assert not client.incoming(8).data, "the server answered a stream after its close"
    # Its closing time is over quickly; then a stateless reset may follow.
    assert all(found[:2] == ("transport", VIOLATION) or found.kind == "reset" for found in client.closes), f"other closes: {client.closes}"
    assert len(client.sizes) - before <= 50, f"{len(client.sizes) - before} datagrams for 50 packets"


@case("close: silence after the client has closed", hostile=True)
def draining_state(world):
    # 10.2.2: at most one packet with CONNECTION_CLOSE; stateless resets may follow the draining time.
    client = prepared(world)
    client.send(APPLICATION, close(3, application=True), repeat=False)
    world.ended(client, "peer-application", 3)
    # What the server sent before it read the close is still on its way.
    client.rest(0.1)
    client.frames.clear()
    for _ in range(20):
        client.send(APPLICATION, stream(8, b"echo\nx", fin=True), repeat=False)
    client.rest(0.5)
    assert all(frame.kind in (0x1C, 0x1D) for frame in client.frames) and len(client.frames) <= 1, f"after the close: {client.frames}"


# Many clients

class RealClient:
    """A client that comes in the middle of a flood. Up to 250 handshakes are in front of it, and a server with memory
    checks needs far more time for each of them than a usual one, so its patience depends on a client that is alone."""

    def __init__(self, world):
        self.world, self.patience = world, 60
        self.patience = max(5, 500 * self.time())

    def time(self):
        began = time.monotonic()
        self.world.echo(self.world.established(self.world.client().handshake(self.patience)))
        taken = time.monotonic() - began
        assert taken < self.patience, f"a real client waited for more than {self.patience:.1f} s"
        return taken


@case("flood: 1,000 half-open handshakes next to a real client", hostile=True, cost=4)
def half_open(world):
    real = RealClient(world)
    sockets = []
    for at in range(1000):
        client = wire.Client(world.server.address)
        # Every packet of the flood comes from its own port; the answers are never read.
        client.transmit(client.packet(INITIAL, crypto(0, client.hello), pad=1200))
        sockets.append(client.socket)
        if at % 250 == 249:
            real.time()
    for plain in sockets:
        plain.close()


@case("flood: 300 handshakes that never end next to a real client", hostile=True, cost=4)
def endless_handshakes(world):
    # These clients have proven their addresses, so only their number can be limited.
    real = RealClient(world)
    for at in range(300):
        halfway(world)
        if at % 100 == 99:
            real.time()


@case("flood: 500 partial hellos next to a real client", hostile=True, cost=4)
def partial_hellos(world):
    clients = [wire.Client(world.server.address) for _ in range(500)]
    for client in clients:
        client.transmit(client.packet(INITIAL, crypto(100, client.hello[100:]), pad=1200))
    world.echo(world.connect())
    for client in clients:
        client.socket.close()


@case("flood: packets for unknown connections", hostile=True, cost=2)
def unknown_connections(world):
    plain = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    plain.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 22)
    plain.connect(world.server.address)
    plain.settimeout(0.2)
    sent = received = answers = 0
    for at in range(3000):
        size = 20 + at % 1180
        plain.send(bytes([0x40 | at & 0x3F]) + os.urandom(size - 1))
        sent += size
    try:
        while True:
            answer = plain.recv(65536)
            received, answers = received + len(answer), answers + 1
            assert len(answer) >= 21 and answer[0] & 0xC0 == 0x40, "the form of a stateless reset"
    except OSError:
        pass
    plain.close()
    # 10.3.3
    assert answers <= 3000 and received < sent, f"{received} octets in answer to {sent}"
