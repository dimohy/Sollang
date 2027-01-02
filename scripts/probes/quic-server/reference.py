"""The server of README.md with aioquic, so that run.py can be tried without a Sollang server.

usage: reference.py name=value ...

aioquic decides on its own when to raise limits. The contract wants limits that follow what the
program has read, so `Connection` replaces that part, and it makes the stateless reset tokens from
secret.bin. Everything else is aioquic with the corrections of corrections.py; run.py lists where that
differs from the RFCs.
"""
import asyncio, hashlib, hmac, os, time
import aioquic.asyncio.server as asyncio_server
from aioquic.asyncio.protocol import QuicConnectionProtocol
from aioquic.buffer import Buffer
from aioquic.quic import events
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.connection import QuicConnection, QuicErrorCode
from aioquic.quic.packet import QuicFrameType, QuicProtocolVersion, pull_quic_header
from aioquic.tls import Epoch
from contract import pattern, read_identity, read_options, say

DEFAULTS = {"port": 0, "any": 0, "seconds": 60, "kind": 0, "window": 1 << 20, "streamwindow": 1 << 18, "bidi": 100, "uni": 100,
            "idle": 30_000, "update": 0, "retry": 0, "busy": 0, "connections": 256}
SECRET = open("secret.bin", "rb").read() if os.path.exists("secret.bin") else os.urandom(32)


def reset_token(identifier):
    return hmac.digest(SECRET, b"reset" + identifier, "sha256")[:16]


class Connection(QuicConnection):
    """aioquic's connection with limits that follow what `consume` reported."""

    options = {}

    def __init__(self, **arguments):
        super().__init__(**arguments)
        self._local_max_streams_bidi.value = self._local_max_streams_bidi.sent = self.options["bidi"]
        self._local_max_streams_uni.value = self._local_max_streams_uni.sent = self.options["uni"]
        self.cause, self.consumed = None, 0
        # The key phase of the next packet of this side, and the number of the first packet in it.
        self.phase, self.phase_start = 0, 0
        self.name_tokens()

    def name_tokens(self):
        for item in self._host_cids:
            item.stateless_reset_token = reset_token(item.cid)

    def _replenish_connection_ids(self):
        super()._replenish_connection_ids()
        self.name_tokens()

    def close(self, error_code=QuicErrorCode.NO_ERROR, frame_type=None, reason_phrase=""):
        if self._close_event is None:
            self.cause = "local-application" if frame_type is None else "local-transport"
        super().close(error_code, frame_type, reason_phrase)

    def handle_timer(self, now):
        if now >= self._close_at and self._close_event is None:
            self.cause = "idle"
        super().handle_timer(now)

    def consume(self, stream_id, count):
        """The program has read `count` octets of a stream."""
        self.consumed += count
        stream = self._streams.get(stream_id)
        if stream is not None:
            stream.consumed = getattr(stream, "consumed", 0) + count

    def _write_connection_limits(self, builder, space):
        window = self.options["window"]
        limits = [(self._local_max_data, self.consumed + window, window // 2)]
        for limit, kind in ((self._local_max_streams_bidi, 0), (self._local_max_streams_uni, 2)):
            finished = sum(1 for identifier in self._streams_finished if identifier % 4 == kind)
            limits.append((limit, finished + self.options["bidi" if kind == 0 else "uni"], 1))
        for limit, value, step in limits:
            if value - limit.value >= step:
                limit.value = value
            if limit.value != limit.sent:
                buffer = builder.start_frame(limit.frame_type, capacity=9, handler=self._on_connection_limit_delivery, handler_args=(limit,))
                buffer.push_uint_var(limit.value)
                limit.sent = limit.value

    def _write_stream_limits(self, builder, space, stream):
        value = getattr(stream, "consumed", 0) + self.options["streamwindow"]
        if stream.max_stream_data_local and value - stream.max_stream_data_local >= self.options["streamwindow"] // 2:
            stream.max_stream_data_local = value
        if stream.max_stream_data_local_sent != stream.max_stream_data_local:
            buffer = builder.start_frame(QuicFrameType.MAX_STREAM_DATA, capacity=17, handler=self._on_max_stream_data_delivery, handler_args=(stream,))
            buffer.push_uint_var(stream.stream_id)
            buffer.push_uint_var(stream.max_stream_data_local)
            stream.max_stream_data_local_sent = stream.max_stream_data_local

    def note_phase(self):
        """Notes with which packet the keys change, also after an update of the client, which aioquic follows at once."""
        phase = self._cryptos[Epoch.ONE_RTT].key_phase
        if phase != self.phase:
            self.phase, self.phase_start = phase, self._packet_number

    def update_keys(self):
        """Starts a key update when enough packets were sent under the current keys and one of them was acknowledged
        (RFC 9001 6.1)."""
        interval, space = self.options["update"], self._spaces.get(Epoch.ONE_RTT)
        if not interval or not self._handshake_confirmed:
            return
        self.note_phase()
        if self._packet_number - self.phase_start >= interval and space.largest_acked_packet >= self.phase_start:
            self.request_key_update()
            self.note_phase()


class Server(asyncio_server.QuicServer):
    """aioquic's dispatcher, which also answers packets of lost connections with a stateless reset and
    negotiates the version with clients whose connection IDs have more than 20 octets."""

    def answer_version(self, data, addr):
        """Handles a long header of an unknown version; returns whether it was one."""
        buffer = Buffer(data=data)
        if len(data) < 7 or not buffer.pull_uint8() & 0x80 or (version := buffer.pull_uint32()) in self._configuration.supported_versions:
            return False
        if version and len(data) >= 1200:
            destination, source = (buffer.pull_bytes(buffer.pull_uint8()) for _ in range(2))
            self._transport.sendto(asyncio_server.encode_quic_version_negotiation(
                source_cid=destination, destination_cid=source, supported_versions=self._configuration.supported_versions), addr)
        return True

    def datagram_received(self, data, addr):
        if self.answer_version(data, addr):
            return
        try:
            header = pull_quic_header(Buffer(data=data), host_cid_length=self._configuration.connection_id_length)
        except ValueError:
            return
        if header.version is None and header.destination_cid not in self._protocols and len(data) > 21:
            size = min(len(data) - 1, 43)
            self._transport.sendto(bytes([0x40 | os.urandom(1)[0] & 0x3F]) + os.urandom(size - 17) + reset_token(header.destination_cid), addr)
        else:
            super().datagram_received(data, addr)


class Stream:
    """What the server does for one stream of the client."""

    def __init__(self, owner, identifier):
        self.owner, self.quic, self.identifier = owner, owner._quic, identifier
        self.line, self.words, self.count, self.digest, self.ended = b"", None, 0, hashlib.sha256(), False

    def answer(self, data, end=True):
        """Writes unless the client has asked to stop."""
        sender = self.quic._streams[self.identifier].sender
        if sender._reset_error_code is None and sender._buffer_fin is None:
            self.quic.send_stream_data(self.identifier, data, end)

    def refuse(self, code):
        self.quic.reset_stream(self.identifier, code)
        self.stop(code)

    def stop(self, code):
        if not self.quic._streams[self.identifier].receiver.is_finished:
            self.quic.stop_stream(self.identifier, code)

    def receive(self, data, end):
        if self.ended:
            # aioquic reports a repeated end again.
            return
        self.ended = end
        if self.identifier % 4 == 2:
            self.quic.consume(self.identifier, len(data))
            self.collect(data)
            if end:
                say("received", self.owner.index, self.count, self.digest.hexdigest())
            return
        if self.words is None:
            self.line += data
            head, found, data = self.line.partition(b"\n")
            if not found and len(self.line) < 64 and not end:
                return
            self.quic.consume(self.identifier, len(head) + 1)
            self.words = head.split(b" ") if found and len(head) < 64 else [b"wrong"]
            self.begin(self.words[0], [int(word) if word.isdigit() else -1 for word in self.words[1:]])
        name = self.words[0]
        if name != b"hold":
            self.quic.consume(self.identifier, len(data))
        if name == b"echo" and (data or end):
            self.answer(data, end)
        elif name == b"sink":
            self.collect(data)
            if end:
                self.answer(b"%d %s\n" % (self.count, self.digest.hexdigest().encode()))

    def collect(self, data):
        self.count += len(data)
        self.digest.update(data)

    def begin(self, name, values):
        counts = {b"echo": 0, b"sink": 0, b"hold": 0, b"send": 1, b"reset": 2, b"stop": 1, b"open": 2, b"close": 1, b"quit": 0}
        if counts.get(name) != len(values) or -1 in values:
            self.words = [b"wrong"]
            self.refuse(1)
        elif name == b"send":
            self.answer(pattern(values[0]))
        elif name == b"reset":
            self.answer(pattern(values[0]), False)
            self.quic.reset_stream(self.identifier, values[1])
        elif name == b"stop":
            self.stop(values[0])
            self.answer(b"stopped\n")
        elif name == b"open":
            for _ in range(values[0]):
                self.quic.send_stream_data(self.quic.get_next_available_stream_id(True), pattern(values[1]), True)
            self.answer(b"opened %d\n" % values[0])
        elif name == b"close":
            self.quic.close(values[0])
        elif name == b"quit":
            self.owner.ended.set()


class Protocol(QuicConnectionProtocol):
    connections, ended = 0, None

    def __init__(self, *arguments, **others):
        super().__init__(*arguments, **others)
        self.streams, self.index = {}, None

    def quic_event_received(self, event):
        if isinstance(event, events.HandshakeCompleted):
            Protocol.connections += 1
            self.index = Protocol.connections
            say("connected", self.index, 1 if self._quic._version == QuicProtocolVersion.VERSION_1 else 2)
        elif isinstance(event, events.StreamDataReceived):
            self.streams.setdefault(event.stream_id, Stream(self, event.stream_id)).receive(event.data, event.end_stream)
        elif isinstance(event, events.StreamReset) and event.stream_id % 4 == 0:
            self._quic.reset_stream(event.stream_id, event.error_code)
        elif isinstance(event, events.StopSendingReceived):
            # aioquic resets with code 0; the frame has not been sent yet.
            self._quic._streams[event.stream_id].sender._reset_error_code = event.error_code
        elif isinstance(event, events.ConnectionTerminated) and self.index:
            cause = self._quic.cause or ("peer-application" if event.frame_type is None else "peer-transport")
            say("closed", self.index, cause, 0 if cause == "idle" else event.error_code)
        if Connection.options["busy"]:
            time.sleep(Connection.options["busy"] / 1000)

    def transmit(self):
        self._quic.update_keys()
        super().transmit()


async def main():
    options = read_options(DEFAULTS)
    key, chain = read_identity(options["kind"])
    configuration = QuicConfiguration(is_client=False, alpn_protocols=["echo"], idle_timeout=options["idle"] / 1000,
                                      max_data=options["window"], max_stream_data=options["streamwindow"],
                                      certificate=chain[0], certificate_chain=chain[1:], private_key=key)
    configuration.supported_versions = [QuicProtocolVersion.VERSION_1, QuicProtocolVersion.VERSION_2]
    Connection.options, Protocol.ended = options, asyncio.Event()
    asyncio_server.QuicConnection = Connection
    asyncio_server.QuicServer = Server
    server = await asyncio_server.serve("0.0.0.0" if options["any"] else "127.0.0.1", options["port"], configuration=configuration,
                                        create_protocol=Protocol, retry=bool(options["retry"]))
    say("listening", options["port"])
    try:
        await asyncio.wait_for(Protocol.ended.wait(), options["seconds"])
    except asyncio.TimeoutError:
        pass
    ends = [asyncio.create_task(protocol.wait_closed()) for protocol in set(server._protocols.values())]
    server.close()
    if ends:
        await asyncio.wait(ends, timeout=5)
    say("done")


if __name__ == "__main__":
    asyncio.run(main())
