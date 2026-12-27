"""The two HTTP/3 layers of reference.py, both on the QUIC of aioquic.

`Plain` is the layer of aioquic. It has no interim responses and no GOAWAY, so this file adds these two, and nothing
else: run.py lists where aioquic differs from the RFCs. `Strict` is another layer that follows them and has the
limits of the library's client, so that every case can be proved before there is a library.

A layer sends with `send_head`, `send_data` and `send_trailers`. `receive` takes an event of QUIC and returns what it
means, as (word, stream, value):

    interim, reply   (status, fields)
    data             octets of the content
    end              the trailer fields, None without a trailer section
    refused          (cause, code): the response breaks a rule of its stream
    reset, stopped   the code of the server
    progress         nothing but octets of the message
    goaway           the ID in the frame, with None as the stream

An error of the connection is the exception `Broken`.
"""
import re
import h3
from aioquic.h3.connection import FrameType, H3Connection, HeadersState, ProtocolError
from aioquic.h3.events import DataReceived, HeadersReceived
from aioquic.quic import events
from h3 import CANCEL_PUSH, CLOSED_CRITICAL, CONTROL, DATA, DECODER, ENCODER, EXCESSIVE, FIELD_SIZE, FRAME_ERROR, GOAWAY, HEADERS, ID_ERROR, MAX_PUSH_ID, \
    MESSAGE_ERROR, MISSING_SETTINGS, PROTOCOL_ERROR, PUSH, PUSH_PROMISE, SETTINGS, SETTINGS_ERROR, STREAM_CREATION, UNEXPECTED, frame, section
from wire import Reader, number

# Elements without effect that a server may send between two that have one, and settings.
PATIENCE, MOST_SETTINGS = 4096, 64


class Broken(Exception):
    """An error of the connection."""

    def __init__(self, code):
        super().__init__(hex(code))
        self.code = code
        # What was right before it.
        self.output = []


class Refused(Exception):
    """An error of one stream."""

    def __init__(self, cause, code):
        super().__init__(cause)
        self.cause, self.code = cause, code


class WrongNumber(ProtocolError):
    error_code = ID_ERROR


class WrongSize(ProtocolError):
    error_code = FRAME_ERROR


class Plain(H3Connection):
    def __init__(self, quic, limits):
        self.goaways = []
        super().__init__(quic)

    @property
    def control(self):
        return self._local_control_stream_id

    @property
    def field_size(self):
        """The largest head that the server accepts, None without a limit."""
        return (self.received_settings or {}).get(FIELD_SIZE)

    def send_head(self, stream, fields, end):
        self.send_headers(stream, encoded(fields), end)

    def send_trailers(self, stream, fields):
        self.send_headers(stream, encoded(fields), True)

    def _handle_request_or_push_frame(self, frame_type, frame_data, stream, stream_ended):
        """An interim response leaves the stream as it was."""
        found = super()._handle_request_or_push_frame(frame_type, frame_data, stream, stream_ended)
        if frame_type == FrameType.HEADERS and dict(found[0].headers).get(b":status", b"")[:1] == b"1":
            stream.headers_recv_state = HeadersState.INITIAL
        return found

    def _handle_control_frame(self, frame_type, frame_data):
        super()._handle_control_frame(frame_type, frame_data)
        if frame_type == FrameType.GOAWAY:
            reader = Reader(frame_data)
            try:
                value = reader.number()
            except IndexError:
                raise WrongSize from None
            if reader.left():
                raise WrongSize
            if value % 4 or value > min(self.goaways, default=value):
                raise WrongNumber
            self.goaways.append(value)

    def receive(self, event):
        if isinstance(event, events.StreamReset):
            return [("reset", event.stream_id, event.error_code)]
        if isinstance(event, events.StopSendingReceived):
            return [("stopped", event.stream_id, event.error_code)]
        if not isinstance(event, events.StreamDataReceived):
            return []
        known, output, stream = len(self.goaways), [], event.stream_id
        items = self.handle_event(event)
        if self._quic._close_pending:
            # An error of the connection. What was right before it is lost.
            return []
        if event.data and stream in self._stream and self._stream[stream].frame_type in (DATA, HEADERS):
            output.append(("progress", stream, None))
        for item in items:
            # Items of other streams come too, when the dynamic table has what they were waiting for.
            stream = item.stream_id
            if stream % 4 or getattr(item, "push_id", None) is not None:
                continue
            if isinstance(item, HeadersReceived):
                fields = [(name.decode("latin-1"), value.decode("latin-1")) for name, value in item.headers]
                control, trailer = dict(fields).get(":status"), None
                if control:
                    output.append(("interim" if control[0] == "1" else "reply", stream, (int(control), fields[1:])))
                else:
                    trailer = fields
                if item.stream_ended or not control:
                    output.append(("end", stream, trailer))
            elif isinstance(item, DataReceived):
                output += [("data", stream, item.data)] if item.data else []
                output += [("end", stream, None)] if item.stream_ended else []
        output += [("goaway", None, value) for value in self.goaways[known:]]
        stream = event.stream_id
        # aioquic forgets a stream that is over, and tells its end later when it still waits for the dynamic table.
        waits = stream in self._stream and self._stream[stream].blocked
        if event.end_stream and stream % 4 == 0 and not waits and ("end", stream) not in [item[:2] for item in output]:
            # aioquic does not tell the end after a frame of an unknown type.
            output.append(("end", stream, None))
        return output


def guarded(fields):
    """A field section in which secrets are marked, so that nobody indexes them (RFC 9204 7.1.3)."""
    return section([]) + b"".join(h3.literal(name, value, never=True) if name in ("authorization", "proxy-authorization", "cookie") else h3.line(name, value)
                                  for name, value in fields)


def encoded(fields):
    return [(name.encode("latin-1"), value.encode("latin-1")) for name, value in fields]


class Coming:
    """The response on one stream."""

    def __init__(self, method):
        self.method, self.rest, self.left, self.skipping = method, b"", 0, False
        self.interims, self.status, self.length, self.count, self.trailers = 0, None, None, 0, None
        self.interim_size = 0
        self.is_over = False


class Strict:
    """`limits` are those of the command line: encoded, fields, count and interim."""

    def __init__(self, quic, limits):
        self.quic, self.limits, self.coming, self.methods = quic, limits, {}, {}
        self.kinds, self.rests, self.lefts = {}, {}, {}
        self.settings, self.last, self.effectless = None, None, 0
        self.table = h3.Table(0)
        self.control = quic.get_next_available_stream_id(is_unidirectional=True)
        quic.send_stream_data(self.control, number(CONTROL) + h3.settings([(FIELD_SIZE, limits["fields"]), (0x21, 1)]))

    @property
    def field_size(self):
        return (self.settings or {}).get(FIELD_SIZE)

    def send_head(self, stream, fields, end):
        self.methods[stream] = fields[0][1]
        self.quic.send_stream_data(stream, frame(HEADERS, guarded(fields)), end)

    def send_data(self, stream, data, end):
        self.quic.send_stream_data(stream, frame(DATA, data) if data else b"", end)

    def send_trailers(self, stream, fields):
        self.quic.send_stream_data(stream, frame(HEADERS, section(fields)), True)

    def receive(self, event):
        if isinstance(event, (events.StreamReset, events.StopSendingReceived)):
            if self.kinds.get(event.stream_id, 9) in (CONTROL, ENCODER, DECODER) or event.stream_id == self.control:
                raise Broken(CLOSED_CRITICAL)
            return [("reset" if isinstance(event, events.StreamReset) else "stopped", event.stream_id, event.error_code)]
        if not isinstance(event, events.StreamDataReceived):
            return []
        if event.stream_id % 4 == 3:
            return self.receive_single(event.stream_id, event.data, event.end_stream)
        return self.receive_response(event.stream_id, event.data, event.end_stream)

    def nothing(self):
        """Counts an element without effect (RFC 9114 10.5)."""
        self.effectless += 1
        if self.effectless > PATIENCE:
            raise Broken(EXCESSIVE)

    # Unidirectional streams

    def receive_single(self, stream, data, ended):
        rest = self.rests.get(stream, b"") + data
        if stream not in self.kinds:
            try:
                reader = Reader(rest)
                kind = reader.number()
            except IndexError:
                self.rests[stream] = rest
                if ended:
                    self.nothing()
                return []
            if kind == PUSH:
                raise Broken(ID_ERROR)
            if kind in (CONTROL, ENCODER, DECODER) and kind in self.kinds.values():
                raise Broken(STREAM_CREATION)
            self.kinds[stream], rest = kind, rest[reader.at:]
            if kind > DECODER:
                self.nothing()
                if not ended:
                    self.quic.stop_stream(stream, STREAM_CREATION)
        kind, output = self.kinds[stream], []
        if kind == CONTROL:
            try:
                rest = self.receive_control(stream, rest, output)
            except Broken as error:
                error.output = output
                raise
        elif kind == ENCODER:
            if rest.strip(b"\x20"):
                raise Broken(h3.ENCODER_ERROR)
            for _ in rest:
                self.nothing()
        elif kind == DECODER:
            rest = self.receive_cancellations(rest)
        if ended and kind <= DECODER:
            raise Broken(CLOSED_CRITICAL)
        self.rests[stream] = rest if kind in (CONTROL, DECODER) else b""
        return output

    def receive_cancellations(self, rest):
        while rest:
            reader = h3.Coded(rest)
            if rest[0] >> 6 != 1:
                raise Broken(h3.DECODER_ERROR)
            try:
                reader.prefixed(6)
            except IndexError:
                if len(rest) > 10:
                    raise Broken(h3.DECODER_ERROR) from None
                return rest
            self.nothing()
            rest = rest[reader.at:]
        return rest

    def receive_control(self, stream, rest, output):
        while True:
            left = self.lefts.get(stream, 0)
            self.lefts[stream], rest = max(0, left - len(rest)), rest[left:]
            found = None if self.lefts[stream] else h3.read_frame(rest, 0)
            if not found:
                try:
                    self.check_control(Reader(rest).number()) if rest else None
                except IndexError:
                    pass
                return rest
            kind, size, start = found
            self.check_control(kind)
            if kind not in (SETTINGS, GOAWAY, CANCEL_PUSH):
                self.nothing()
                self.lefts[stream], rest = size, rest[start:]
                continue
            if size > (8 if kind != SETTINGS else 16 * MOST_SETTINGS):
                raise Broken(FRAME_ERROR if kind != SETTINGS else EXCESSIVE)
            if len(rest) < start + size:
                return rest
            payload, rest = Reader(rest[start:start + size]), rest[start + size:]
            try:
                if kind == SETTINGS:
                    self.read_settings(payload)
                    continue
                value = payload.number()
            except IndexError:
                raise Broken(FRAME_ERROR) from None
            if payload.left():
                raise Broken(FRAME_ERROR)
            if kind == CANCEL_PUSH or value % 4 or self.last is not None and value > self.last:
                raise Broken(ID_ERROR)
            if value == self.last:
                self.nothing()
            self.last = value
            output.append(("goaway", None, value))

    def check_control(self, kind):
        if self.settings is None and kind != SETTINGS:
            raise Broken(MISSING_SETTINGS)
        if kind in (DATA, HEADERS, PUSH_PROMISE, MAX_PUSH_ID, *h3.FORBIDDEN_FRAMES) or kind == SETTINGS and self.settings is not None:
            raise Broken(UNEXPECTED)

    def read_settings(self, payload):
        self.settings = {}
        while payload.left():
            name, value = payload.number(), payload.number()
            if name in self.settings or name in h3.FORBIDDEN_SETTINGS:
                raise Broken(SETTINGS_ERROR)
            self.settings[name] = value
            if len(self.settings) > MOST_SETTINGS:
                raise Broken(EXCESSIVE)

    # Responses

    def receive_response(self, stream, data, ended):
        if stream not in self.coming:
            self.coming[stream] = Coming(self.methods.get(stream))
            if stream in self.quic._streams and not self.quic._streams[stream].sender.highest_offset:
                # Nothing of the request has left, so this cannot be its response.
                raise Broken(PROTOCOL_ERROR)
        coming = self.coming[stream]
        if coming.is_over:
            return []
        output = [("progress", stream, None)] if data else []
        try:
            coming.rest += data
            self.read_frames(stream, coming, output)
            if ended:
                self.finish(coming)
                output.append(("end", stream, coming.trailers))
                coming.is_over = True
        except Refused as error:
            coming.is_over = True
            output.append(("refused", stream, (error.cause, error.code)))
        return output

    def finish(self, coming):
        if coming.rest or coming.left:
            raise Broken(FRAME_ERROR)
        if coming.status is None or coming.length not in (None, coming.count):
            raise Refused("malformed", MESSAGE_ERROR)

    def read_frames(self, stream, coming, output):
        while True:
            if coming.left:
                data, coming.rest = coming.rest[:coming.left], coming.rest[coming.left:]
                coming.left -= len(data)
                if data and coming.skipping:
                    output[:] = [item for item in output if item[0] != "progress"]
                elif data:
                    self.effectless = 0
                    coming.count += len(data)
                    if coming.length is not None and coming.count > coming.length:
                        raise Refused("malformed", MESSAGE_ERROR)
                    output.append(("data", stream, data))
                if coming.left:
                    return
            found = h3.read_frame(coming.rest, 0)
            if not found:
                return
            kind, size, start = found
            if kind == PUSH_PROMISE:
                raise Broken(ID_ERROR)
            if kind in (CANCEL_PUSH, SETTINGS, GOAWAY, MAX_PUSH_ID, *h3.FORBIDDEN_FRAMES) or kind in (DATA, HEADERS) and coming.trailers is not None:
                raise Broken(UNEXPECTED)
            if kind == DATA and coming.status is None or kind == HEADERS and coming.method == "CONNECT" and coming.status:
                raise Broken(UNEXPECTED)
            if kind != HEADERS:
                coming.skipping, coming.left, coming.rest = kind != DATA, size, coming.rest[start:]
                if kind != DATA or not size:
                    self.nothing()
                continue
            if size > self.limits["encoded"]:
                raise Refused("too-large", EXCESSIVE)
            if len(coming.rest) < start + size:
                return
            payload, coming.rest = coming.rest[start:start + size], coming.rest[start + size:]
            self.effectless = 0
            self.take_section(stream, coming, self.decode(payload), output)

    def decode(self, payload):
        try:
            return self.table.read_section(payload)[0]
        except (AssertionError, IndexError, TypeError):
            raise Broken(h3.DECOMPRESSION) from None

    def take_section(self, stream, coming, fields, output):
        size = sum(len(name) + len(value) + 32 for name, value in fields)
        if size > self.limits["fields"] or len(fields) > self.limits["count"]:
            raise Refused("too-large", EXCESSIVE)
        if coming.status:
            check(fields)
            coming.trailers = fields
            return
        if not fields or fields[0][0] != ":status" or not re.fullmatch("[1-9][0-9][0-9]", fields[0][1]) or fields[0][1] == "101":
            raise Refused("malformed", MESSAGE_ERROR)
        status, fields = int(fields[0][1]), fields[1:]
        check(fields)
        length = read_length(fields)
        if status < 200:
            coming.interims += 1
            coming.interim_size += size
            if coming.interims > self.limits["interim"] or coming.interim_size > self.limits["fields"]:
                raise Refused("too-large", EXCESSIVE)
            output.append(("interim", stream, (status, fields)))
            return
        coming.status = status
        if coming.method == "CONNECT" and status < 300:
            length = None
        elif coming.method == "HEAD" or status in (204, 205, 304):
            length = 0
        elif coming.method == "CONNECT":
            coming.method = None
        coming.length = length
        output.append(("reply", stream, (status, fields)))


def check(fields):
    try:
        h3.check_fields(fields)
    except AssertionError:
        raise Refused("malformed", MESSAGE_ERROR) from None


def read_length(fields):
    """The declared length, None without one (RFC 9110 8.6)."""
    values = {part.strip(" \t") for name, value in fields if name == "content-length" for part in value.split(",")}
    if not values:
        return None
    text = values.pop()
    if values or not re.fullmatch("[0-9]+", text) or int(text) >= 1 << 64:
        raise Refused("malformed", MESSAGE_ERROR)
    return int(text)
