"""Cases in which the scripted server breaks a rule. Every one names the code with which the client has to end."""
import os, random, struct
import wire
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from scripted import CERTIFICATE, EXTENSIONS, FINISHED, KEY_UPDATE, REQUEST, SERVER_HELLO, V1, V2, VERIFY, certificates, extension, list_of, \
    ticket
from support import case
from wire import APPLICATION, HANDSHAKE, INITIAL, KEY_SHARE, VERSIONS, Reader, message, number, opaque
from world import days

FLOW_CONTROL, STREAM_LIMIT, STREAM_STATE, FINAL_SIZE, FRAME_ENCODING, PARAMETER, IDENTIFIER_LIMIT, VIOLATION = range(3, 11)
BUFFER, KEY_UPDATE_ERROR, VERSION_ERROR = 13, 14, 17
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


def alert(value):
    return 0x100 + value


def expect(server, client, code, *before):
    """Checks that the client ends the connection with the code and tells it to the server."""
    server.wait(lambda: server.closes)
    assert server.closes, f"the client has not closed the connection: {client.report()}"
    found = server.closes[0]
    assert found[:2] == ("transport", code), f"closed with {found.kind} {found.code:#x}, expected {code:#x}"
    client.finish(*before, f"ended local-transport {code}", "done" if before else "failed ended")


# TLS (RFC 8446, RFC 9001 4 and 8)

def broken_hello(name, code, options=None, **settings):
    @case(f"tls: {name}")
    def action(world):
        server = world.scripted(**settings)
        client = world.client(server.address, "end", **(options or {}))
        server.begin().respond()
        expect(server, client, code)


def without(kind):
    return dict(edit={kind: lambda body: None})


def edited(kind, function):
    return dict(edit={kind: function})


def hello_with(**changes):
    """A ServerHello with other values."""
    def action(world_body):
        # legacy_version, random, session ID, suite, compression, extensions
        fields = {"version": world_body[:2], "random": world_body[2:34], "session": b"\0", "suite": world_body[35:37], "compression": b"\0",
                  "extensions": world_body[38:], **changes}
        return b"".join(fields[name] for name in ("version", "random", "session", "suite", "compression", "extensions"))
    return edited(SERVER_HELLO, action)


def share_of(size, group=wire.X25519):
    return list_of([(VERSIONS, b"\x03\x04"), (KEY_SHARE, struct.pack(">H", group) + opaque(2, bytes(size)))])


broken_hello("an application protocol that was not offered", alert(47), alpn="other")
broken_hello("no application protocol", alert(120),
             **edited(EXTENSIONS, lambda body: opaque(2, body[2 + body[5] + body[4] * 256 + 4:])))
broken_hello("a certificate of another root with the same name", alert(42), dict(root="direct"))
broken_hello("a certificate of an unknown issuer", alert(48), **edited(CERTIFICATE, lambda body: certificates([Reader(body[4:]).opaque(3)])))
broken_hello("a certificate for another name", alert(42), dict(name="other.test"))
broken_hello("a certificate that is over", alert(45), dict(now=days(20)))
broken_hello("a certificate that is not valid yet", alert(45), dict(now=days(-20)))
broken_hello("no certificate at all", alert(50), **edited(CERTIFICATE, lambda body: certificates([])))
broken_hello("a damaged certificate", alert(42), **edited(CERTIFICATE, lambda body: certificates([os.urandom(300)])))
broken_hello("a signature of another key", alert(51), **edited(VERIFY, lambda body: body[:2] + opaque(2, OTHER_KEY.sign(b"x", ec.ECDSA(SHA256())))))
broken_hello("a signature scheme that was not offered", alert(47), **edited(VERIFY, lambda body: b"\x02\x03" + body[2:]))
broken_hello("a wrong Finished message", alert(51), **edited(FINISHED, lambda body: bytes(32)))
broken_hello("a Finished message of 31 octets", alert(51), **edited(FINISHED, lambda body: body[:31]))
broken_hello("no certificate message", alert(10), order=(EXTENSIONS, VERIFY, FINISHED))
broken_hello("no signature", alert(10), order=(EXTENSIONS, CERTIFICATE, FINISHED))
broken_hello("no EncryptedExtensions", alert(10), order=(CERTIFICATE, VERIFY, FINISHED))
broken_hello("a certificate request after the certificate", alert(10), order=(EXTENSIONS, CERTIFICATE, REQUEST, VERIFY, FINISHED))
broken_hello("an extension that was not offered", alert(110), **edited(EXTENSIONS, lambda body: opaque(2, body[2:] + extension(0x1234, b""))))
broken_hello("octets after the EncryptedExtensions", alert(50), **edited(EXTENSIONS, lambda body: body + b"\0"))
broken_hello("a cipher suite that was not offered", alert(47), **hello_with(suite=b"\x13\x05"))
broken_hello("a session ID that was not sent", alert(47), **hello_with(session=opaque(1, bytes(32))))
broken_hello("a compression method", alert(47), **hello_with(compression=b"\x01"))
broken_hello("only TLS 1.2", alert(70), **hello_with(extensions=list_of([])))
broken_hello("a key share of zeros", alert(47), **hello_with(extensions=share_of(32)))
broken_hello("a key share of 31 octets", alert(47), **hello_with(extensions=share_of(31)))
broken_hello("a key share for a group without a share", alert(47), **hello_with(extensions=share_of(65, wire.P256)))
broken_hello("a cut ServerHello", alert(50), **edited(SERVER_HELLO, lambda body: body[:20]))


@case("tls: a second HelloRetryRequest")
def two_requests(world):
    server = world.scripted()
    client = world.client(server.address, "end")
    server.begin()
    server.request_hello(cookie=b"one")
    server.request_hello(cookie=b"two")
    expect(server, client, alert(10))


@case("tls: a HelloRetryRequest without a demand")
def empty_request(world):
    server = world.scripted()
    client = world.client(server.address, "end")
    server.begin()
    server.request_hello()
    expect(server, client, alert(47))


@case("tls: a HelloRetryRequest for the group that was there")
def useless_request(world):
    server = world.scripted()
    client = world.client(server.address, "end")
    server.begin()
    server.request_hello(wire.X25519)
    expect(server, client, alert(47))


def initial_data(name, code, make):
    @case(f"tls: {name}")
    def action(world):
        server = world.scripted()
        client = world.client(server.address, "end")
        server.begin()
        server.send_crypto(INITIAL, make(server))
        expect(server, client, code)


initial_data("a message of a client", alert(10), lambda server: server.whole_hello())
initial_data("a Handshake message in an Initial packet", alert(10), lambda server: message(EXTENSIONS, list_of([])))
initial_data("octets after the ServerHello", VIOLATION, lambda server: server.answer_hello() + b"\x08\0\0")
initial_data("a message without end", BUFFER, lambda server: message(SERVER_HELLO, bytes(20_000)))


@case("tls: octets after the Finished message")
def rest_after_finished(world):
    server = world.scripted()
    client = world.client(server.address, "end")
    server.begin()
    server.send_crypto(INITIAL, server.answer_hello())
    server.send_crypto(HANDSHAKE, server.flight() + b"\x04\0\0")
    server.wait(lambda: server.closes)
    assert server.closes and server.closes[0][:2] in (("transport", VIOLATION), ("transport", alert(10))), f"{server.closes}"
    client.finish(f"ended local-transport {server.closes[0].code}", "failed ended")


def late_message(name, code, data):
    @case(f"tls: {name} after the handshake")
    def action(world):
        server = world.scripted()
        client = world.connected(server, "end")
        server.send_crypto(APPLICATION, data)
        expect(server, client, code, "connected 1")


late_message("a KeyUpdate message", alert(10), message(KEY_UPDATE, b"\0"))
late_message("a CertificateRequest", VIOLATION, message(REQUEST, opaque(1, b"x") + list_of([(13, opaque(2, b"\x04\x03"))])))
late_message("a second Finished message", alert(10), message(FINISHED, bytes(32)))
late_message("a ticket with another value for early data", VIOLATION, ticket([(42, b"\0\0\x40\0")]))
late_message("a ticket without a value", alert(50), ticket(value=b""))
late_message("a cut ticket", alert(50), message(4, bytes(8)))


@case("tls: a new message in the Handshake packets after the handshake")
def late_handshake_data(world):
    server = world.scripted()
    server.completing = False
    client = world.client(server.address, "end")
    server.begin()
    server.completing = False
    server.respond()
    client.wait("connected")
    server.send_crypto(HANDSHAKE, message(FINISHED, bytes(32)))
    expect(server, client, VIOLATION, "connected 1")


# Transport parameters (RFC 9000 7.3, 7.4 and 18.2)

def parameter(name, change, code=PARAMETER, **settings):
    @case(f"parameter: {name}")
    def action(world):
        server = world.scripted(change=change, **settings)
        client = world.client(server.address, "end", **({"versions": 1} if "version" not in name else {}))
        server.begin().respond()
        expect(server, client, code)


parameter("no original_destination_connection_id", {wire.ORIGINAL_ID: None})
parameter("another original_destination_connection_id", {wire.ORIGINAL_ID: os.urandom(12)})
def early_confirmation(name, build):
    @case(f"frame: HANDSHAKE_DONE before the Finished message of the client, {name}")
    def action(world):
        """RFC 9001 4.1.2: the server confirms a handshake that is complete, and here it cannot be."""
        server = world.scripted()
        client = world.client(server.address, "end")
        server.begin()
        server.completing = False
        hello, flight = server.answer_hello(), server.flight()
        done = server.packet(APPLICATION, wire.HANDSHAKE_DONE + wire.PADDING * 3)
        build(server, hello, flight, done)
        server.wait(lambda: server.closes)
        assert server.closes and server.closes[0][:2] == ("transport", VIOLATION), f"{server.closes}, {client.report()}"
        lines = client.gone()
        assert f"ended local-transport {VIOLATION}" in lines, f"the client printed {lines}"


def in_one_datagram(server, hello, flight, done):
    server.transmit(server.packet(INITIAL, wire.crypto(0, hello)), server.packet(HANDSHAKE, wire.crypto(0, flight)), done)


def after_an_acknowledgement(server, hello, flight, done):
    """The client has Handshake keys and has sent a packet with them."""
    server.transmit(server.packet(INITIAL, wire.crypto(0, hello)), server.packet(HANDSHAKE, wire.crypto(0, flight[:400])))
    server.wait(lambda: server.spaces[HANDSHAKE].received)
    server.transmit(server.packet(HANDSHAKE, wire.crypto(400, flight[400:])), done)


early_confirmation("with the whole flight", in_one_datagram)
early_confirmation("after an acknowledgement in the Handshake space", after_an_acknowledgement)

parameter("no initial_source_connection_id", {wire.SOURCE_ID: None})
parameter("another initial_source_connection_id", {wire.SOURCE_ID: os.urandom(8)})
parameter("retry_source_connection_id without Retry", {wire.RETRY_ID: b"identity"})
parameter("max_udp_payload_size 1199", {wire.PAYLOAD_SIZE: 1199})
parameter("ack_delay_exponent 21", {wire.ACK_EXPONENT: 21})
parameter("max_ack_delay 16384", {wire.ACK_DELAY: 16384})
parameter("active_connection_id_limit 1", {wire.ID_LIMIT: 1})
parameter("initial_max_streams_bidi above 2^60", {wire.STREAMS_BIDI: 2 ** 60 + 1})
parameter("a reset token of 15 octets", {wire.RESET_TOKEN: bytes(15)})
parameter("a preferred address that is cut", {wire.PREFERRED: bytes(24) + b"\x08" + bytes(20)})
parameter("a preferred address without a connection ID", {wire.PREFERRED: bytes(41)})
parameter("a preferred address from a server without a connection ID", {wire.PREFERRED: bytes(24) + b"\x08" + bytes(24)}, source=b"")
parameter("an integer with more octets", {wire.IDLE: b"\x01\x02"})
parameter("disable_active_migration with a value", {wire.NO_MIGRATION: b"\x01"})
parameter("another chosen version", {wire.VERSION_INFO: struct.pack(">III", V2, V1, V2)}, VERSION_ERROR)
parameter("the version information is cut", {wire.VERSION_INFO: bytes(7)})
parameter("the version zero", {wire.VERSION_INFO: struct.pack(">III", V1, V1, 0)})


def changed_parameters(name, code, change):
    @case(f"parameter: {name}")
    def action(world):
        server = world.scripted(edit={EXTENSIONS: change})
        client = world.client(server.address, "end")
        server.begin().respond()
        expect(server, client, code)


def protocol_and(*others):
    return list_of([(wire.ALPN, opaque(2, opaque(1, b"echo"))), *others])


changed_parameters("no transport parameters", alert(109), lambda body: protocol_and())
changed_parameters("a parameter twice", PARAMETER, lambda body: protocol_and((wire.PARAMETERS, b"\x01\x01\x05\x01\x01\x05")))
changed_parameters("a cut list", PARAMETER, lambda body: protocol_and((wire.PARAMETERS, b"\x01\x04\x05")))


@case("parameter: no retry_source_connection_id after Retry")
def missing_retry_id(world):
    server = world.scripted(change={wire.RETRY_ID: None})
    client = world.client(server.address, "end")
    server.begin()
    server.retry()
    server.respond()
    expect(server, client, PARAMETER)


@case("parameter: another retry_source_connection_id after Retry")
def wrong_retry_id(world):
    server = world.scripted(change={wire.RETRY_ID: os.urandom(8)})
    client = world.client(server.address, "end")
    server.begin()
    server.retry()
    server.respond()
    expect(server, client, PARAMETER)


# Versions (RFC 9368 4)

def downgraded(name, available):
    @case(f"version: {name}")
    def action(world):
        server = world.scripted(change={wire.VERSION_INFO: available})
        client = world.client(server.address, "end", versions=21)
        server.begin()
        # Somebody on the way claims that the server speaks version 1 only.
        server.negotiate([V1])
        server.renew()
        server.respond()
        expect(server, client, VERSION_ERROR)


downgraded("a forged Version Negotiation packet", struct.pack(">III", V1, V2, V1))
downgraded("no version_information after a Version Negotiation packet", None)


@case("version: no common version")
def no_version(world):
    server = world.scripted()
    client = world.client(server.address, "end")
    server.begin()
    server.negotiate([0x1A2A3A4A, 0xFF00001D])
    client.finish(f"ended local-transport {VERSION_ERROR}", "failed ended")
    assert server.silent(0.3), "the client went on"


@case("version: an answer in a version that was not offered")
def foreign_version(world):
    server = world.scripted(switch=V2)
    client = world.client(server.address, "end", versions=1, handshake=1000)
    server.begin().respond()
    client.finish("ended handshake 0", "failed ended")


# Frames (RFC 9000 19)

# A program that does not read keeps its streams.
UNREAD = ("pause", "request 4 hold", "end")


def frame(name, code, *content, script=("request 4 hold", "end"), options=None, prepare=None, change=None, **header):
    @case(f"frame: {name}")
    def action(world):
        server = world.scripted(change=change)
        client = world.connected(server, *script, **(options or {}))
        server.wait(lambda: 0 in server.streams)
        if prepare:
            prepare(server)
            server.wait(lambda: not server.spaces[APPLICATION].waiting)
        server.send(APPLICATION, *(item(server) if callable(item) else item for item in content), repeat=False, **header)
        expect(server, client, code, "connected 1")


frame("an unknown type", FRAME_ENCODING, b"\x21")
frame("a DATAGRAM frame", VIOLATION, b"\x31\x01x")
frame("RESET_STREAM for a stream that the client did not open", STREAM_STATE, wire.reset(4, 0, 0))
frame("STREAM for a stream that the client did not open", STREAM_STATE, wire.stream(4, b"x"))
frame("STREAM for a stream on which only the client sends", STREAM_STATE, wire.stream(2, b"x"), script=("post 4", "request 4 hold", "end"))
frame("STOP_SENDING for a stream that the client did not open", STREAM_STATE, wire.stop(4, 0))
frame("STOP_SENDING for a stream on which only the server sends", STREAM_STATE, wire.stop(3, 0))
frame("MAX_STREAM_DATA for a stream that the client did not open", STREAM_STATE, wire.max_stream_data(4, 9))
frame("MAX_STREAM_DATA for a stream on which only the server sends", STREAM_STATE, wire.max_stream_data(3, 9))
frame("STREAM_DATA_BLOCKED for a stream on which only the client sends", STREAM_STATE, wire.stream_data_blocked(2, 9),
      script=("post 4", "request 4 hold", "end"))
frame("a stream of the server without permission", STREAM_LIMIT, wire.stream(1, b"x"))
frame("a stream of the server above the limit", STREAM_LIMIT, wire.stream(16 * 4 + 3, b"x"))
frame("RESET_STREAM with another final size", FINAL_SIZE, wire.reset(0, 0, 5), script=UNREAD, prepare=lambda server: server.send(APPLICATION, wire.stream(0, b"1234", 0, True)))
frame("STREAM data beyond the end", FINAL_SIZE, wire.stream(0, b"5", 4), script=UNREAD, prepare=lambda server: server.send(APPLICATION, wire.stream(0, b"1234", 0, True)))
frame("STREAM with an end below the received data", FINAL_SIZE, wire.stream(0, b"", 2, True),
      prepare=lambda server: server.send(APPLICATION, wire.stream(0, b"1234")))
frame("STREAM data beyond the credit of the stream", FLOW_CONTROL, wire.stream(0, b"x", 262_144))
frame("RESET_STREAM beyond the credit of the stream", FLOW_CONTROL, wire.reset(0, 0, 262_145))
frame("STREAM data beyond the credit of the connection", FLOW_CONTROL, wire.stream(0, b"x", 9_999), wire.stream(3, b"x"),
      options=dict(window=10_000, streamwindow=10_000))
frame("STREAM beyond the largest offset", FRAME_ENCODING, b"\x0e" + number(0) + number(2 ** 62 - 1) + b"\x02ab")
frame("MAX_STREAMS above 2^60", FRAME_ENCODING, wire.max_streams(2 ** 60 + 1))
frame("STREAMS_BLOCKED above 2^60", FRAME_ENCODING, wire.streams_blocked(2 ** 60 + 1))
frame("an ACK of a packet that was never sent", VIOLATION, wire.ack(1000))
frame("an ACK below packet zero", FRAME_ENCODING, wire.ack(0, 1))
frame("NEW_TOKEN without a token", FRAME_ENCODING, wire.new_token(b""))
frame("NEW_CONNECTION_ID above the limit", IDENTIFIER_LIMIT, *(wire.new_id(at, os.urandom(8)) for at in range(1, 9)))
frame("NEW_CONNECTION_ID that withdraws later ones", FRAME_ENCODING, wire.new_id(1, os.urandom(8), 2))
frame("NEW_CONNECTION_ID without octets", FRAME_ENCODING, wire.new_id(1, b""))
frame("NEW_CONNECTION_ID with 21 octets", FRAME_ENCODING, wire.new_id(1, os.urandom(21)))
frame("NEW_CONNECTION_ID with another ID for one number", VIOLATION, wire.new_id(1, bytes(8)), wire.new_id(1, bytes([1] * 8)))
frame("NEW_CONNECTION_ID with one ID for two numbers", VIOLATION, wire.new_id(1, bytes(8), 0, bytes(16)), wire.new_id(2, bytes(8), 0, bytes(16)))
frame("RETIRE_CONNECTION_ID for an unknown number", VIOLATION, wire.retire_id(99))
frame("RETIRE_CONNECTION_ID for the ID in use", VIOLATION, wire.retire_id(0))
frame("PATH_RESPONSE without a question", VIOLATION, wire.response(b"12345678"))
frame("a type in more octets than needed", VIOLATION, b"\x40\x01")
frame("reserved bits", VIOLATION, wire.PING, reserved=1)
frame("CRYPTO beyond the buffer", BUFFER, wire.crypto(1 << 20, b"x"))


@case("frame: every frame cut short")
def cut_frames(world):
    whole = {"ACK": wire.ack(1, 0), "RESET_STREAM": wire.reset(0, 1, 1), "STOP_SENDING": wire.stop(0, 1), "CRYPTO": wire.crypto(0, b"ab"),
             "NEW_TOKEN": wire.new_token(b"ab"), "STREAM": wire.stream(0, b"ab"), "MAX_DATA": wire.max_data(1 << 20),
             "MAX_STREAM_DATA": wire.max_stream_data(0, 1 << 20), "MAX_STREAMS": wire.max_streams(200), "DATA_BLOCKED": wire.data_blocked(1 << 20),
             "NEW_CONNECTION_ID": wire.new_id(1, bytes(8)), "RETIRE_CONNECTION_ID": b"\x19", "PATH_CHALLENGE": wire.challenge(bytes(8)),
             "PATH_RESPONSE": wire.response(bytes(8)), "CONNECTION_CLOSE": wire.close(0, b"ab")}
    for name, data in whole.items():
        server = world.scripted()
        client = world.connected(server, "end")
        # The packet ends with the cut frame; what comes before makes it long enough.
        server.send(APPLICATION, wire.PADDING * 4, data[:-1] if len(data) > 1 else data, repeat=False)
        server.wait(lambda: server.closes)
        assert server.closes and server.closes[0][:2] == ("transport", FRAME_ENCODING), f"{name}: {server.closes}"
        client.finish("connected 1", f"ended local-transport {FRAME_ENCODING}", "done")


@case("frame: a packet without frames")
def empty_packet(world):
    server = world.scripted()
    client = world.connected(server, "end")
    server.transmit(server.packet(APPLICATION, b"", number_size=4))
    expect(server, client, VIOLATION, "connected 1")


def wrong_level(name, level, content):
    @case(f"frame: {name}")
    def action(world):
        server = world.scripted()
        client = world.client(server.address, "end")
        server.begin()
        if level == HANDSHAKE:
            server.send_crypto(INITIAL, server.answer_hello())
            server.wait(lambda: not server.spaces[INITIAL].waiting)
        server.send(level, content, repeat=False)
        expect(server, client, VIOLATION)


wrong_level("STREAM in an Initial packet", INITIAL, wire.stream(3, b"x"))
wrong_level("HANDSHAKE_DONE in a Handshake packet", HANDSHAKE, wire.HANDSHAKE_DONE)
wrong_level("an application close in an Initial packet", INITIAL, wire.close(1, application=True))
wrong_level("NEW_CONNECTION_ID in a Handshake packet", HANDSHAKE, wire.new_id(1, bytes(8)))


@case("frame: NEW_CONNECTION_ID from a server without a connection ID")
def identifier_of_nobody(world):
    server = world.scripted(source=b"")
    client = world.connected(server, "end")
    server.send(APPLICATION, wire.new_id(1, os.urandom(8)), repeat=False)
    expect(server, client, VIOLATION, "connected 1")


# Keys (RFC 9001 6)

@case("keys: a packet under new keys with a lower number than one under old keys")
def disordered_keys(world):
    server = world.scripted()
    client = world.connected(server, "end")
    start = server.spaces[APPLICATION].next
    server.send(APPLICATION, wire.PING, packet_number=start + 5, repeat=False)
    server.update()
    for packet_number in (start + 9, start + 1):
        server.send(APPLICATION, wire.PING, packet_number=packet_number, repeat=False)
    expect(server, client, KEY_UPDATE_ERROR, "connected 1")


# Packets that have to be dropped (RFC 9000 12.2 and 17.2)

@case("packet: packets that do not count in the handshake")
def dropped_packets(world):
    """None of them may end the attempt or change it."""
    server = world.scripted()
    client = world.client(server.address, "end")
    server.begin()
    keys = wire.Keys(os.urandom(32), V1)
    strange = [server.packet(INITIAL, wire.close(1), keys=keys, pad=1200),
               server.packet(INITIAL, wire.close(1), token=b"token", pad=1200),
               server.packet(INITIAL, wire.close(1), destination=os.urandom(12), pad=1200),
               server.packet(INITIAL, wire.close(1), kind=1, pad=1200),
               server.packet(INITIAL, wire.close(1), fixed=False, pad=1200),
               server.packet(INITIAL, wire.close(1), length=5000, pad=1200),
               os.urandom(1200), b"\xc0\0\0\0\x01", b""]
    for packet in strange:
        server.transmit(packet)
    server.respond().complete()
    server.send(APPLICATION, wire.close(4, application=True), repeat=False)
    client.finish("connected 1", "ended peer-application 4", "done")


# Damaged content in authentic packets. The client has to end in one of its ways, or to go on.

def damage(generator, data):
    """Changes, removes or adds a few octets."""
    data = bytearray(data)
    for _ in range(generator.choice((1, 1, 2, 5))):
        at, value = generator.randrange(len(data) + 1), generator.choice((0, 1, 0x3F, 0x40, 0x7F, 0x80, 0xC0, 0xFF, generator.randrange(256)))
        what = generator.randrange(4)
        if what < 2 and at < len(data):
            data[at] = value
        elif what == 2:
            del data[at:at + generator.choice((1, 2, 30))]
        else:
            data[at:at] = bytes([value]) * generator.choice((1, 1, 2, 40))
    return bytes(data)


@case("damage: 200 handshakes with changed messages", cost=2)
def damaged_handshakes(world):
    seed = int.from_bytes(os.urandom(4), "big")
    generator = random.Random(seed)
    for at in range(200):
        kind = generator.choice((SERVER_HELLO, EXTENSIONS, EXTENSIONS, CERTIFICATE, VERIFY, FINISHED))
        server = world.scripted(edit={kind: lambda body: damage(generator, body)})
        server.shares_keys = kind != SERVER_HELLO
        client = world.client(server.address, "end", handshake=500)
        server.begin().respond().wait(lambda: server.closes or server.confirmed or client.lines.ended, 3)
        if server.confirmed and not server.closes:
            server.send(APPLICATION, wire.close(0), repeat=False)
        try:
            client.gone()
        except AssertionError as error:
            raise AssertionError(f"seed {seed}, round {at}, message {kind}: {error}") from None
        server.socket.close()


@case("damage: 200 connections with random frames", cost=2)
def damaged_frames(world):
    seed = int.from_bytes(os.urandom(4), "big")
    generator = random.Random(seed)

    def value():
        return generator.choice((0, 1, 2, 3, 4, 7, 63, 64, 1000, 16_384, 262_144, 1 << 20, 1 << 32, (1 << 62) - 1, generator.randrange(1 << 62)))

    def text():
        return generator.randbytes(generator.choice((0, 1, 8, 100)))

    makers = [lambda: wire.ack(value(), value(), [(value(), value())] * generator.randrange(3)), lambda: wire.reset(value(), value(), value()),
              lambda: wire.stop(value(), value()), lambda: wire.crypto(value(), text()), lambda: wire.new_token(text()),
              lambda: wire.stream(value(), text(), value(), generator.random() < 0.3), lambda: wire.max_data(value()),
              lambda: wire.max_stream_data(value(), value()), lambda: wire.max_streams(value(), generator.random() < 0.5),
              lambda: wire.data_blocked(value()), lambda: wire.stream_data_blocked(value(), value()), lambda: wire.streams_blocked(value()),
              lambda: wire.new_id(value(), text(), value()), lambda: wire.retire_id(value()), lambda: wire.challenge(generator.randbytes(8)),
              lambda: wire.response(generator.randbytes(8)), lambda: wire.PING, lambda: generator.randbytes(20)]
    for at in range(200):
        server = world.scripted()
        client = world.connected(server, "request 30000 hold", "post 30000", "end", bidi=2)
        sent = []
        for _ in range(generator.randrange(1, 12)):
            content = b"".join(generator.choice(makers)() for _ in range(generator.choice((1, 1, 3))))
            sent.append(damage(generator, content) if generator.random() < 0.3 else content)
            server.send(APPLICATION, sent[-1] or wire.PING, repeat=False)
        server.rest(0.02)
        server.send(APPLICATION, wire.close(0), repeat=False)
        try:
            client.gone()
        except AssertionError as error:
            raise AssertionError(f"seed {seed}, round {at}, frames {[item.hex()[:80] for item in sent]}: {error}") from None
        server.socket.close()
