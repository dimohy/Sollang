"""Permitted but unusual behaviour of a client that the server has to follow.

Numbers in the comments are sections of RFC 9000 unless another RFC is named.
"""
import hashlib, os, socket, struct, time
import wire
from hostile import HANDSHAKE_FAILURE, ILLEGAL, KEY_UPDATE, TOKEN, UNEXPECTED, VIOLATION
from support import case, pattern
from wire import APPLICATION, INITIAL, PING, challenge, new_id, opaque, stream


# Handshake

@case("setup: lengths of connection identifiers")
def identifier_lengths(world):
    for source, destination in ((0, 8), (1, 9), (8, 20), (20, 8), (20, 20)):
        client = world.connect(source=os.urandom(source), destination=os.urandom(destination))
        world.echo(client)
        assert client.request(b"send 20000\n") == pattern(20_000)


@case("setup: packets that a stateless reset can replace")
def shortest_packets(world):
    # 10.3: 22 octets more than the connection identifier that the server asks for.
    for source in (b"", os.urandom(20)):
        client = world.connect(source=source)
        client.rest(0.2)
        client.sizes.clear()
        for _ in range(3):
            client.send(APPLICATION, PING)
            client.rest(0.1)
        world.echo(client)
        assert client.sizes and min(client.sizes) >= 22 + len(client.destination), f"datagrams of {sorted(client.sizes)} octets"


@case("setup: P-256 key exchange")
def exchange_p256(world):
    client = world.connect(groups=(wire.P256,), shares=(wire.P256,))
    world.echo(client)


@case("setup: a certificate with an Ed25519 key", identity="ed25519")
def certificate_ed25519(world):
    world.echo(world.connect())


# Windows are powers of two in all cases, because .NET takes no others.
@case("setup: the announced limits", window=131_072, streamwindow=65_536, bidi=7, uni=5, idle=23_456)
def announced_limits(world):
    client = world.connect()
    found = [client.limit(name) for name in (wire.MAX_DATA, wire.DATA_REMOTE, wire.DATA_UNI, wire.STREAMS_BIDI, wire.STREAMS_UNI, wire.IDLE)]
    assert found == [131_072, 65_536, 65_536, 7, 5, 23_456], f"announced: {found}"


@case("setup: a ClientHello in many pieces and out of order")
def hello_pieces(world):
    orders = [[[(200, None), (100, 200), (0, 100)]], [[(200, None)], [(100, 200)], [(0, 100)]], [[(0, 150)], [(50, 250)], [(200, None), (0, 60)]],
              [[(at, at + 3) for at in range(0, 200, 6)] + [(at, at + 3) for at in range(3, 200, 6)], [(201, None)]]]
    for packets in orders:
        client = world.client()
        client.send_hello(packets)
        world.echo(world.established(client.complete()))


@case("setup: a ClientHello of 5,000 octets")
def large_hello(world):
    # 7.5: at least 4,096 octets must fit when they arrive out of order.
    filler = lambda size: lambda hello: hello.set(21, bytes(size))
    for size, order in ((3400, 1), (2000, -1), (2300, -1)):
        client = world.client(shares=(wire.HYBRID, wire.X25519), groups=(wire.HYBRID, wire.X25519), edit=filler(size))
        client.send_hello([[(at, at + 1100)] for at in range(0, len(client.hello), 1100)][::order])
        world.echo(world.established(client.complete()))


@case("setup: HelloRetryRequest")
def hello_retry(world):
    for groups, shares, chosen in (((wire.FFDHE, wire.X25519), (wire.FFDHE,), wire.X25519), ((wire.FFDHE, wire.P256), (wire.FFDHE,), wire.P256),
                                   ((wire.X25519, wire.P256), (), None)):
        client = world.connect(groups=groups, shares=shares)
        assert client.repeated and chosen in (None, client.group), f"group {client.group:#x}"
        world.echo(client)


@case("setup: HelloRetryRequest with Retry and version 2", retry=1)
def hello_retry_everything(world):
    client = world.connect(groups=(wire.FFDHE, wire.P256), shares=(wire.FFDHE,), version=wire.V2)
    assert client.repeated and client.retried
    world.echo(client)


@case("setup: a second hello without the demanded share", hostile=True)
def hello_retry_wrong(world):
    again = lambda hello: hello.set(wire.KEY_SHARE, wire.key_shares([(wire.FFDHE, bytes(256))]))
    client = world.client(groups=(wire.FFDHE, wire.X25519), shares=(wire.FFDHE,), again=again)
    client.send_hello()
    # RFC 8446 demands the abort (4.1.2) and names no alert.
    world.expect(client, ILLEGAL, HANDSHAKE_FAILURE, UNEXPECTED)


@case("setup: a large certificate chain and the limit before address validation", identity="large")
def amplification(world):
    # 8.1: three times the received octets, whatever timers do.
    client = world.client()
    client.acknowledging = client.finishing = False
    client.send_hello()
    received = sum(client.rest(3))
    assert 1200 < received <= 3 * 1200, f"{received} octets for 1,200"
    client.acknowledging = client.finishing = True
    client.send(INITIAL, PING)
    received = sum(client.sizes) + sum(client.rest(0.3))
    world.echo(world.established(client.complete()))


@case("setup: datagrams below 1,200 octets are ignored")
def small_initial(world):
    # 14.1
    client = world.client()
    client.transmit(client.packet(INITIAL, wire.crypto(0, client.hello), pad=1199))
    assert not client.rest(0.3), "the server answered a small Initial datagram"
    world.echo(world.established(client.handshake()))


@case("setup: the server repeats what was lost")
def lost_flight(world):
    client = world.client()
    client.send_hello()
    time.sleep(0.05)
    client.socket.setblocking(False)
    try:
        while True:
            client.socket.recv(65536)
    except OSError:
        pass
    world.echo(world.established(client.complete()))


@case("setup: every datagram arrives twice")
def duplicates(world):
    client = world.client()
    single = client.transmit
    client.transmit = lambda *packets: (single(*packets), single(*packets))
    world.established(client.handshake())
    for _ in range(5):
        world.echo(client)
    assert client.request(b"send 50000\n") == pattern(50_000)


# Retry and versions

@case("retry: Retry in both versions", retry=1)
def retry(world):
    for version in (wire.V1, wire.V2):
        client = world.connect(version=version)
        assert client.retried, "no Retry packet"
        world.echo(client)


@case("retry: a token from another address", hostile=True, retry=1)
def foreign_token(world):
    # 8.1.4; 8.1.2 recommends INVALID_TOKEN, a server may also drop the packet or treat it as a new client.
    first = world.client()
    first.send_hello()
    first.transmit = lambda *packets: None
    first.wait(lambda: first.retried)
    second = world.client(destination=first.destination)
    second.token = first.token
    second.send_hello()
    second.wait(lambda: second.closes or second.established, 0.5)
    assert second.retried or not second.established, "the server accepted a token from another address"
    if second.closes:
        world.expect(second, TOKEN)


@case("retry: damaged tokens", hostile=True, retry=1)
def damaged_tokens(world):
    first = world.client()
    first.send_hello()
    first.transmit = lambda *packets: None
    first.wait(lambda: first.retried)
    damaged = bytearray(first.token)
    damaged[len(damaged) // 2] ^= 1
    for token in (bytes(damaged), first.token[:-1], first.token + b"x", b"x", os.urandom(200)):
        client = world.client()
        client.token = token
        client.send_hello()
        client.wait(lambda: client.closes or client.established, 0.5)
        assert client.retried or not client.established, "the server accepted a damaged token"
        if client.closes:
            world.expect(client, TOKEN)


@case("retry: an unknown token without Retry")
def unknown_token(world):
    # 8.1.3: the client goes on without a validated address.
    client = world.client()
    client.token = os.urandom(40)
    world.echo(world.established(client.handshake()))


def ask_version(world, datagram):
    """Sends one datagram and returns all answers to it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as plain:
        plain.connect(world.server.address)
        plain.settimeout(0.3)
        plain.send(datagram)
        answers = []
        try:
            while True:
                answers.append(plain.recv(65536))
        except OSError:
            return answers


@case("version: negotiation")
def version_negotiation(world):
    # 6.1, RFC 8999 6: identifiers of other versions can have up to 255 octets.
    for destination, source in ((8, 8), (0, 0), (20, 0), (255, 255)):
        ours, theirs = os.urandom(source), os.urandom(destination)
        head = b"\xc0" + struct.pack(">I", 0x1A2A3A4A) + opaque(1, theirs) + opaque(1, ours)
        answers = ask_version(world, head + bytes(1200 - len(head)))
        assert len(answers) == 1, f"{len(answers)} answers"
        reader = wire.Reader(answers[0])
        assert reader.integer(1) & 0x80 and reader.integer(4) == 0 and (reader.opaque(1), reader.opaque(1)) == (ours, theirs), answers[0][:40]
        versions = {reader.integer(4) for _ in range(reader.left() // 4)}
        assert {wire.V1, wire.V2} <= versions and not reader.left() and 0x1A2A3A4A not in versions, versions
    head = b"\xc0" + struct.pack(">I", 0x1A2A3A4A) + opaque(1, bytes(8)) + opaque(1, bytes(8))
    assert not ask_version(world, head + bytes(1199 - len(head))), "an answer to a small datagram"
    head = b"\xc0" + struct.pack(">I", 0) + opaque(1, bytes(8)) + opaque(1, bytes(8)) + struct.pack(">I", 0x1A2A3A4A)
    assert not ask_version(world, head + bytes(1200 - len(head))), "an answer to a version negotiation packet"


@case("version: version 2")
def version_two(world):
    # RFC 9369 4: servers that support version 2 send the version information.
    client = world.connect(version=wire.V2, change={wire.VERSION_INFO: struct.pack(">3I", wire.V2, wire.V2, wire.V1)})
    assert wire.VERSION_INFO in client.peer, "no version information"
    world.echo(client)
    client.update()
    world.echo(client)


@case("version: a client that prefers version 2 and starts with version 1")
def version_upgrade(world):
    # RFC 9368 2.3: the server may change to version 2 or stay.
    client = world.connect(change={wire.VERSION_INFO: struct.pack(">3I", wire.V1, wire.V2, wire.V1)})
    world.echo(client)


# Keys

@case("keys: ten key updates by the client")
def client_updates(world):
    client = world.connect()
    for _ in range(10):
        client.update()
        world.echo(client)
    assert client.read_phase == client.write_phase == 10


@case("keys: key updates by the server", update=50)
def server_updates(world):
    client = world.connect()
    # At most one update for each round trip.
    assert client.request(b"send 4000000\n", 30) == pattern(4_000_000)
    assert client.updates >= 5, f"{client.updates} updates"
    world.echo(client)


@case("keys: key updates by both sides", update=30)
def mutual_updates(world):
    client = world.connect()
    for _ in range(20):
        if client.write_phase == client.read_phase:
            client.update()
        assert client.request(b"send 50000\n") == pattern(50_000)


@case("keys: old keys after an update", hostile=True)
def old_keys(world):
    # RFC 9001 6.4: an error as long as the server still has the old keys.
    client = world.connect()
    old = client.write[APPLICATION]
    client.update()
    world.echo(client)
    client.send(APPLICATION, PING, keys=old, phase=0, repeat=False)
    world.expect(client, KEY_UPDATE, None)


@case("keys: two updates at once", hostile=True)
def hasty_updates(world):
    # RFC 9001 6.1, 6.2: not permitted; a server may close or drop the packets.
    client = world.connect()
    client.update()
    client.update()
    client.send(APPLICATION, PING, repeat=False)
    client.wait(lambda: client.closes, 0.3)
    if client.closes:
        world.expect(client, KEY_UPDATE)


# Paths

def path_answer(client, data):
    return client.wait(lambda: next((frame for frame in client.frames if frame.kind == 0x1B and frame.data == data), None), 3)


@case("path: PATH_CHALLENGE on the path in use")
def path_challenge(world):
    # 8.2.2: the same octets in a datagram of at least 1,200 octets, once.
    client = world.connect()
    client.rest(0.1)
    data, before = os.urandom(8), len(client.sizes)
    client.send(APPLICATION, challenge(data), repeat=False, pad=1200)
    assert path_answer(client, data), "no PATH_RESPONSE"
    client.rest(0.2)
    assert max(client.sizes[before:]) >= 1200, "the datagram with the PATH_RESPONSE is small"
    assert [frame.data for frame in client.frames if frame.kind == 0x1B] == [data], "a repeated PATH_RESPONSE"
    world.echo(client)


@case("path: two PATH_CHALLENGE frames in one packet")
def path_challenges(world):
    client = world.connect()
    first, second = os.urandom(8), os.urandom(8)
    client.send(APPLICATION, challenge(first), challenge(second), repeat=False, pad=1200)
    assert path_answer(client, first) and path_answer(client, second), "a PATH_RESPONSE is missing"
    world.echo(client)


@case("path: a probe from another address does not move the connection")
def path_probe(world):
    # 9.1
    client = world.connect()
    client.wait(lambda: 1 in client.identifiers)
    client.offer_ids()
    data = os.urandom(8)
    old = client.rebind()
    client.send(APPLICATION, challenge(data), destination=client.identifiers[1], repeat=False, pad=1200)
    assert path_answer(client, data), "no PATH_RESPONSE to the address that asked"
    probe, client.socket = client.socket, old
    world.echo(client)
    probe.close()


def rebind_from(client, host):
    """Continues from another address of this computer; returns the old socket. A server in WSL sees this computer
    under one address only, so for it just the port changes."""
    if client.address[0] != "127.0.0.1":
        return client.rebind()
    old, client.socket = client.socket, socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 22)
    client.socket.bind((host, 0))
    client.socket.connect(client.address)
    return old


def move_during_transfer(world, identifier, host=None, **options):
    client = world.connect(**options)
    client.wait(lambda: 1 in client.identifiers)
    if client.source:
        client.offer_ids()
    known, first = client.open_stream(), client.used
    client.write_stream(known, b"send 600000\n", True)
    client.wait(lambda: len(client.incoming(known).data) > 100_000)
    old = rebind_from(client, host) if host else client.rebind()
    if identifier:
        client.destination = client.identifiers[1]
        client.send(APPLICATION, wire.retire_id(0))
    client.send(APPLICATION, PING)
    assert client.answer(known, 20) == pattern(600_000)
    assert any(frame.kind == 0x1A for frame in client.frames), "the server did not validate the new address"
    world.echo(client)
    old.close()
    return client.used == first


@case("path: the client's port changes during a transfer")
def path_rebinding(world):
    move_during_transfer(world, False)


@case("path: the client moves with a new connection identifier")
def path_migration(world):
    # 9.5: the server must not use the identifier of the old address for the new one.
    assert not move_during_transfer(world, True), "the server kept the identifier that it used for the old address"


@case("path: little goes to an address that does not answer", hostile=True)
def path_spoofed(world):
    # 9.3.1: three times what came from there; 9.3.2: then back to the last valid address.
    client = world.connect()
    client.rest(0.1)
    old, before = client.rebind(), len(client.sizes)
    client.answering = client.acknowledging = False
    packet = client.packet(APPLICATION, stream(client.open_stream(), b"send 200000\n", fin=True))
    client.transmit(packet)
    client.rest(2)
    received = sum(client.sizes[before:])
    assert received <= 3 * len(packet), f"{received} octets for {len(packet)}"
    client.socket.close()
    client.socket, client.answering, client.acknowledging = old, True, True
    client.send(APPLICATION, PING)
    assert client.answer(0, 20) == pattern(200_000)
    world.echo(client)


@case("path: the client moves to another host")
def path_host(world):
    # 9.4: other than after a change of the port alone, the congestion control starts again.
    assert not move_during_transfer(world, True, "127.0.0.2"), "the server kept the identifier that it used for the old address"


@case("path: the host changes on the way")
def path_host_rebinding(world):
    move_during_transfer(world, False, "127.0.0.3")


@case("path: a client without connection identifiers moves")
def path_no_identifiers(world):
    # 9.5: there is no identifier to change.
    move_during_transfer(world, True, "127.0.0.2", source=b"")


@case("path: back to the last address that answered", hostile=True, cost=4)
def path_return(world):
    # 9.3.2: without another packet from there.
    client = world.connect()
    client.offer_ids()
    old = client.rebind()
    client.answering = client.acknowledging = False
    client.send(APPLICATION, stream(client.open_stream(), b"send 200000\n", fin=True), repeat=False)
    client.rest(0.5)
    client.socket.close()
    client.socket, client.answering, client.acknowledging = old, True, True
    assert client.answer(0, 20) == pattern(200_000)
    world.echo(client)


@case("path: a late packet from the old address")
def path_late(world):
    # 9.3: only the packet with the highest number moves the connection.
    client = world.connect()
    client.offer_ids()
    late = client.packet(APPLICATION, PING * 4)
    client.spaces[APPLICATION].next += 1
    old = client.rebind()
    world.echo(client)
    old.send(late)
    client.rest(0.1)
    world.echo(client)
    old.settimeout(0.1)
    found = []
    try:
        while True:
            found.append(len(old.recv(2000)))
    except OSError:
        pass
    # The question whether the old path still works (9.3.3).
    assert len(found) <= 6, f"the server went on sending to the old address: {found}"
    old.close()


@case("path: a lost PATH_CHALLENGE")
def path_challenge_lost(world):
    # 8.2.1 permits another one, with other octets. The server has to use this: without it, one lost datagram leaves
    # the connection below the limit for unknown addresses.
    client = world.connect()
    client.offer_ids()
    old = client.rebind()
    client.answering = False
    client.send(APPLICATION, PING)
    asked = lambda: [frame.data for frame in client.frames if frame.kind == 0x1A]
    assert client.wait(lambda: len(asked()) > 1, 3), f"{len(asked())} PATH_CHALLENGE frames"
    assert len(set(asked())) == len(asked()), "the same octets twice"
    client.answering = True
    assert client.request(b"send 100000\n") == pattern(100_000)
    old.close()


@case("path: PATH_RESPONSE from another address")
def path_response_elsewhere(world):
    # 8.2.3: it proves the address to which the PATH_CHALLENGE went.
    client = world.connect()
    client.offer_ids()
    old = client.rebind()
    client.answering = False
    client.send(APPLICATION, PING)
    asked = lambda: [frame.data for frame in client.frames if frame.kind == 0x1A]
    assert client.wait(lambda: asked(), 3), "no PATH_CHALLENGE"
    old.send(client.packet(APPLICATION, wire.response(asked()[0]), pad=1200))
    client.spaces[APPLICATION].next += 1
    client.answering = True
    assert client.request(b"send 100000\n") == pattern(100_000)
    old.close()


@case("path: probes from many addresses", hostile=True)
def path_many(world):
    client = world.connect()
    client.wait(lambda: 1 in client.identifiers)
    client.offer_ids()
    home, others = client.socket, []
    for _ in range(20):
        others.append(client.rebind())
        client.send(APPLICATION, challenge(os.urandom(8)), destination=client.identifiers[1], repeat=False, pad=1200)
        client.rest(0.01)
    others.append(client.socket)
    client.socket = home
    world.echo(client)
    assert client.request(b"send 100000\n") == pattern(100_000)
    for other in others:
        if other is not home:
            other.close()


@case("path: probes from addresses that are given up, then a move")
def path_given_up(world):
    # 5.1.2: the client returns the identifier that it used at an address, so the server returns its own.
    client = world.connect()
    client.offer_ids()
    offered, returned = client.limit(wire.ID_LIMIT) - 1, 0
    for turn in range(1, 13):
        assert client.wait(lambda: turn in client.identifiers, 3), f"no identifier {turn}"
        home = client.rebind()
        value, client.acknowledging = os.urandom(8), False
        client.send(APPLICATION, challenge(value), destination=client.identifiers[turn], repeat=False, pad=1200)
        found = client.wait(lambda: any(frame.kind == 0x1B and frame.data == value for frame in client.frames), 2)
        client.socket.close()
        client.socket, client.acknowledging = home, True
        assert found, f"no answer at address {turn}"
        client.send(APPLICATION, wire.retire_id(turn))
        client.wait(lambda: not client.spaces[APPLICATION].waiting)
        world.echo(client)
        gone = len({frame.value for frame in client.frames if frame.kind == 0x19})
        for _ in range(gone - returned):
            offered += 1
            fresh = os.urandom(8)
            client.sources.add(fresh)
            client.send(APPLICATION, wire.new_id(offered, fresh))
        returned = gone
    assert returned >= 12, f"the server returned {returned} identifiers"
    old = client.rebind()
    client.destination = client.identifiers[13]
    client.send(APPLICATION, PING)
    assert client.request(b"send 100000\n") == pattern(100_000)
    old.close()


@case("path: probes over a slow address beside a busy one")
def path_slower(world):
    # 9.1, 13.2.3: a packet that is late by many others is no copy of one.
    client = world.connect()
    client.offer_ids()
    assert client.wait(lambda: 1 in client.identifiers, 3)
    home, late, sent = client.socket, [], []
    client.rebind()
    away, client.socket = client.socket, home
    for turn in range(8):
        sent.append(os.urandom(8))
        late.append(client.packet(APPLICATION, challenge(sent[-1]), destination=client.identifiers[1], pad=1200))
        for _ in range(12):
            world.echo(client)
        away.send(late.pop())
    client.socket = away
    client.wait(lambda: len({frame.data for frame in client.frames if frame.kind == 0x1B}) == len(sent), 2)
    client.socket = home
    answered = {frame.data for frame in client.frames if frame.kind == 0x1B}
    assert answered == set(sent), f"{len(answered)} of {len(sent)} PATH_CHALLENGE frames were answered"
    world.echo(client)
    away.close()


@case("path: many moves in a short time")
def path_hopping(world):
    # 9.5: each move takes a new identifier of both sides, and the client gives a new one for each that comes back.
    client = world.connect()
    client.offer_ids()
    given, current, old = [client.limit(wire.ID_LIMIT)], 0, client.handle_frame

    def handle(space, frame):
        if frame.kind == 0x19:
            fresh = os.urandom(8)
            client.sources.add(fresh)
            client.send(APPLICATION, wire.new_id(given[0], fresh))
            given[0] += 1
        old(space, frame)
    client.handle_frame = handle
    client.rest(0.2)
    for hop in range(1, 25):
        assert client.wait(lambda: max(client.identifiers) > current, 3), f"no identifier for address {hop}"
        before, current = current, max(client.identifiers)
        client.rebind().close()
        client.destination = client.identifiers[current]
        client.send(APPLICATION, wire.retire_id(before))
        assert client.request(b"echo\nfrom address %d" % hop, 5) == b"from address %d" % hop
        client.rest(0.02 if hop % 3 else 0.2)
    assert client.request(b"send 100000\n") == pattern(100_000)


@case("path: a move without spare connection identifiers")
def path_no_spare(world):
    # 9.5: the server cannot send to the new address; the client comes back.
    client = world.connect()
    client.wait(lambda: 1 in client.identifiers)
    client.rest(0.1)
    old, first = client.rebind(), client.destination
    client.destination = client.identifiers[1]
    client.send(APPLICATION, PING)
    client.rest(0.2)
    moved, client.socket = client.socket, old
    client.destination = first
    client.send(APPLICATION, PING)
    world.echo(client)
    assert client.request(b"send 100000\n") == pattern(100_000)
    moved.close()


# Connection identifiers

@case("identifier: every identifier of the server in turn")
def identifiers_in_turn(world):
    # 5.1.1: a new one follows each that is retired.
    client = world.connect()
    for sequence in range(20):
        assert client.wait(lambda: sequence + 1 in client.identifiers, 3), f"no identifier {sequence + 1}"
        client.destination = client.identifiers[sequence + 1]
        client.send(APPLICATION, wire.retire_id(sequence))
        world.echo(client)
    known = list(client.identifiers.values())
    assert len(set(known)) == len(known) and len(set(map(len, known))) == 1, "identifiers repeat or have several lengths"


@case("identifier: the server changes to a new identifier of the client")
def identifiers_of_client(world):
    # 5.1.2
    client = world.connect()
    for sequence in range(1, 10):
        fresh = os.urandom(8)
        client.sources.add(fresh)
        client.send(APPLICATION, new_id(sequence, fresh, retire=sequence))
        assert client.wait(lambda: any(frame.kind == 0x19 and frame.value == sequence - 1 for frame in client.frames), 3), "no RETIRE_CONNECTION_ID"
        world.echo(client)
        assert client.used == fresh, "the server still uses a retired identifier"


@case("identifier: NEW_CONNECTION_ID from a client without identifiers", hostile=True)
def identifiers_unused(world):
    # 19.15
    client = world.connect(source=b"")
    client.send(APPLICATION, new_id(1, os.urandom(8)), repeat=False)
    world.expect(client, VIOLATION)


# Timers

@case("time: the server's idle timeout ends a connection in silence", idle=1000, cost=2)
def server_idle(world):
    # 10.1
    client = world.connect()
    world.echo(client)
    client.rest(0.3)
    client.frames.clear()
    began = time.monotonic()
    world.ended(client, "idle")
    assert 0.4 < time.monotonic() - began < 3, "the time until the end"
    client.rest(0.2)
    assert not client.frames, f"the server sent {client.frames}"


@case("time: the client's shorter idle timeout counts", cost=2)
def client_idle(world):
    client = world.connect(change={wire.IDLE: 1000})
    began = time.monotonic()
    world.ended(client, "idle")
    assert 0.6 < time.monotonic() - began < 4, "the time until the end"


@case("time: PING keeps a connection open", idle=1000, cost=3)
def kept_open(world):
    client = world.connect()
    for _ in range(8):
        client.send(APPLICATION, PING)
        client.rest(0.4)
    world.echo(client)


@case("time: data that waits for credit keeps a connection open", idle=1000, cost=3)
def waiting_data(world):
    # 4.1: the server looks whether the client is still there. The client only acknowledges.
    client = world.connect(change={wire.DATA_LOCAL: 1000})
    identifier = client.open_stream()
    client.write_stream(identifier, b"send 5000\n", True)
    client.rest(3)
    assert not client.closes and len(client.incoming(identifier).data) == 1000, f"after 3 s: {client.closes}"
    client.send(APPLICATION, wire.max_stream_data(identifier, 5000))
    assert client.answer(identifier) == pattern(5000), "the content"


@case("time: a client that disappears during a transfer", idle=1000, cost=2)
def vanished_client(world):
    client = world.connect()
    client.write_stream(client.open_stream(), b"send 50000000\n", True)
    client.wait(lambda: len(client.incoming(0).data) > 50_000)
    client.socket.close()
    world.echo(world.connect())
    world.ended(client, "idle")


@case("time: acknowledgements are prompt and end")
def acknowledgements(world):
    # 13.2.1; the server announces how long it waits.
    client = world.connect()
    client.rest(0.3)
    delays = []
    for _ in range(9):
        packet, began = client.spaces[APPLICATION].next, time.perf_counter()
        client.send(APPLICATION, PING)
        assert client.wait(lambda: packet in client.spaces[APPLICATION].acknowledged, 3), "no acknowledgement"
        delays.append(time.perf_counter() - began)
    assert sorted(delays)[4] < client.limit(wire.ACK_DELAY) / 1000 + 0.05, f"delays {delays}"
    client.rest(0.3)
    assert not client.rest(1), "packets on an idle connection"


@case("time: a packet that comes later than others is acknowledged")
def late_packet(world):
    # 13.2.1: although the client has seen an ACK frame with a higher number.
    client = world.connect()
    client.rest(0.1)
    state, asked = client.spaces[APPLICATION], client.open_stream()
    client.acknowledging = False
    first = state.next
    request = client.packet(APPLICATION, stream(asked, b"echo\nhello", fin=True), packet_number=first)
    late = client.packet(APPLICATION, PING, packet_number=first + 1, pad=60)
    client.transmit(request)
    client.transmit(client.packet(APPLICATION, state.ack(), packet_number=first + 2))
    assert client.wait(lambda: client.incoming(asked).complete(), 3), "no answer"
    client.transmit(late)
    client.send(APPLICATION, state.ack(), repeat=False)
    client.acknowledging = True
    assert client.wait(lambda: first + 1 in state.acknowledged, 2), "the late packet was never acknowledged"
    world.echo(client)


# Stateless reset

@case("reset: packets for a connection that a restarted server does not know")
def reset_after_restart(world):
    # 10.3
    client = world.connect()
    world.echo(client)
    world.restart()
    # Each answer is compared with its packet, so the client sends nothing else.
    client.acknowledging = False
    client.spaces[APPLICATION].waiting.clear()
    client.rest(0.1)
    for size in (1200, 100, 43, 0):
        client.closes.clear()
        packet = client.packet(APPLICATION, PING * 4, pad=size)
        client.transmit(packet)
        client.wait(lambda: client.closes, 2)
        assert client.closes and client.closes[0].kind == "reset", f"no stateless reset for {len(packet)} octets"
        assert 21 <= client.sizes[-1] < len(packet), f"{client.sizes[-1]} octets for {len(packet)}"


@case("reset: packets for a connection that timed out", idle=600, cost=2)
def reset_after_idle(world):
    client = world.connect()
    world.ended(client, "idle")
    client.send(APPLICATION, PING, pad=100, repeat=False)
    client.wait(lambda: client.closes, 2)
    assert client.closes and client.closes[0].kind == "reset", "no stateless reset"


# Flow control of the server's data

@case("credit: the server keeps the client's limits for data")
def credit_data(world):
    # 4.1
    client = world.connect(change={wire.MAX_DATA: 5000, wire.DATA_LOCAL: 3000})
    first, second = client.open_stream(), client.open_stream()
    for identifier in (first, second):
        client.write_stream(identifier, b"send 100000\n", True)
    client.wait(lambda: sum(len(client.incoming(identifier).data) for identifier in (first, second)) >= 5000)
    client.rest(0.3)
    counts = [len(client.incoming(identifier).data) for identifier in (first, second)]
    # How the server divides the credit of the connection is its own affair.
    assert sum(counts) == 5000 and max(counts) <= 3000, f"{counts} octets"
    for total in range(20_000, 220_000, 20_000):
        client.send(APPLICATION, wire.max_data(total), wire.max_stream_data(first, total // 2 + 1000), wire.max_stream_data(second, total // 2 + 1000))
        client.wait(lambda: sum(len(client.incoming(identifier).data) for identifier in (first, second)) >= min(total, 200_000), 3)
        assert sum(len(client.incoming(identifier).data) for identifier in (first, second)) == min(total, 200_000), f"below the limit {total}"
    assert client.answer(first) == client.answer(second) == pattern(100_000)


@case("credit: the server keeps the client's limit for streams")
def credit_streams(world):
    # 4.6
    client = world.connect(change={wire.STREAMS_UNI: 3})
    known = client.open_stream()
    client.write_stream(known, b"open 12 100\n", True)
    pushed = lambda: sorted(identifier for identifier in client.streams if identifier % 4 == 3)
    client.wait(lambda: len(pushed()) >= 3)
    client.rest(0.3)
    assert pushed() == [3, 7, 11], f"streams {pushed()}"
    client.send(APPLICATION, wire.max_streams(12, False))
    assert client.answer(known) == b"opened 12\n"
    assert all(client.answer(identifier) == pattern(100) for identifier in range(3, 51, 4)) and len(pushed()) == 12


@case("credit: a client that grants nothing at first")
def credit_zero(world):
    client = world.connect(change={wire.MAX_DATA: 0, wire.DATA_LOCAL: 0, wire.STREAMS_UNI: 0, wire.STREAMS_BIDI: 0})
    known = client.open_stream()
    client.write_stream(known, b"echo\nhello", True)
    client.rest(0.3)
    assert not client.incoming(known).data
    client.send(APPLICATION, wire.max_data(100), wire.max_stream_data(known, 100))
    assert client.answer(known) == b"hello"


@case("credit: the server keeps the client's largest datagram")
def largest_datagram(world):
    client = world.connect(change={wire.PAYLOAD_SIZE: 1200})
    assert client.request(b"send 100000\n") == pattern(100_000)
    assert max(client.sizes) <= 1200, f"a datagram of {max(client.sizes)} octets"


@case("credit: small windows and many streams move on", window=16_384, streamwindow=4_096, bidi=2, uni=2)
def credit_renewed(world):
    client = world.connect()
    for at in range(30):
        client.wait(lambda: client.credit[0x12] > at, 3)
        assert client.credit[0x12] > at, f"no credit for stream {at}"
        identifier, body, sent = client.open_stream(), os.urandom(12_000), 0
        data = b"sink\n" + body
        while sent < len(data):
            limit = lambda: min(client.credit.get((0x11, identifier), 4_096), sent + client.credit[0x10] - sum(client.offsets.values()))
            assert client.wait(lambda: limit() > sent, 3), f"no credit after {sent} octets of stream {at}"
            step = data[sent:limit()]
            sent += len(step)
            client.write_stream(identifier, step, sent == len(data))
        assert client.answer(identifier) == b"12000 %s\n" % hashlib.sha256(body).hexdigest().encode()


# Streams

@case("stream: resets and stops in both directions")
def stream_ends(world):
    client = world.connect()
    known = client.open_stream()
    client.write_stream(known, b"reset 1000 77\n")
    client.wait(lambda: client.incoming(known).reset is not None)
    data = bytes(client.incoming(known).data)
    assert client.incoming(known).reset == 77 and pattern(1000).startswith(data), "the reset of the server"
    known = client.open_stream()
    client.write_stream(known, b"stop 55\n")
    assert client.answer(known) == b"stopped\n" and client.wait(lambda: client.incoming(known).stopped) == 55
    client.send(APPLICATION, wire.reset(known, 55, 8))
    # 3.5: a client that asks to stop gets a reset with its own code.
    known = client.open_stream()
    client.write_stream(known, b"send 100000000\n", True)
    client.wait(lambda: client.incoming(known).data)
    client.send(APPLICATION, wire.stop(known, 1234))
    assert client.wait(lambda: client.incoming(known).reset, 5) == 1234, "the answer to STOP_SENDING"
    for command in (b"echo\n", b"sink\n"):
        known = client.open_stream()
        client.write_stream(known, command + b"some octets")
        client.send(APPLICATION, wire.reset(known, 99, len(command) + 11))
        assert client.wait(lambda: client.incoming(known).reset, 5) == 99, "the answer to a reset"
    world.echo(client)


@case("stream: command lines in pieces and wrong ones")
def command_lines(world):
    client = world.connect()
    known = client.open_stream()
    for part in (b"e", b"ch", b"o", b"\nab", b"", b"c"):
        client.write_stream(known, part)
        client.rest(0.02)
    client.write_stream(known, b"", True)
    assert client.answer(known) == b"abc"
    for line in (b"nonsense\n", b"send\n", b"send x\n", b"x" * 64, b"echo", b"", b"\n"):
        known = client.open_stream()
        client.write_stream(known, line, True)
        assert client.wait(lambda: client.incoming(known).reset, 5) == 1, f"the answer to {line[:10]}"
    world.echo(client)


@case("stream: unidirectional streams of both sides")
def one_direction(world):
    client = world.connect()
    data = os.urandom(100_000)
    client.write_stream(client.open_stream(False), data, True)
    assert world.server.wait("received", client.index) == ["100000", hashlib.sha256(data).hexdigest()]
    known = client.open_stream()
    client.write_stream(known, b"open 20 3000\n", True)
    assert client.answer(known) == b"opened 20\n"
    assert all(client.answer(identifier) == pattern(3000) for identifier in range(3, 83, 4))


@case("stream: held streams do not delay others", window=1 << 20, streamwindow=1 << 15)
def held_streams(world):
    client = world.connect()
    for _ in range(20):
        client.write_stream(client.open_stream(), b"hold\n" + b"x" * 32_000)
    for _ in range(20):
        world.echo(client)


@case("stream: many sequential streams", cost=3)
def sequential(world):
    client = world.connect()
    for at in range(2000):
        assert client.request(b"echo\n%d" % at) == b"%d" % at


@case("close: the server closes with a code")
def server_closes(world):
    client = world.connect()
    client.write_stream(client.open_stream(), b"close 4242\n", True)
    world.expect(client, 4242, kind="application")


@case("close: a busy server and a client that closes after its data", busy=30, cost=2)
def busy_server(world):
    """The server has acknowledged the data, so the client may leave (10.2), and the program may still not have read it."""
    client = world.connect()
    data = [os.urandom(50_000) for _ in range(4)]
    for item in data:
        client.write_stream(client.open_stream(False), item, True)
    assert client.wait(lambda: not client.spaces[APPLICATION].waiting, 30), "the server has not acknowledged everything"
    client.send(APPLICATION, wire.close(9, application=True), repeat=False)
    assert world.server.wait("closed", client.index, timeout=30) == ["peer-application", "9"], "the end of the connection"
    lines = [line for line in world.server.lines.items if line.startswith("received")]
    expected = [f"received {client.index} {len(item)} {hashlib.sha256(item).hexdigest()}" for item in data]
    assert sorted(lines) == sorted(expected), f"{len(lines)} of {len(data)} streams were received"
