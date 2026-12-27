"""The client program of README.md with aioquic, so that run.py can be tried without a Sollang client.

usage: reference.py name=value ...

The options are those of README.md, and `layer`: 0 takes the HTTP/3 layer of aioquic, 1 the strict one of layers.py.
What aioquic does not have, this program adds: GOAWAY, interim responses, time limits for requests, windows that wait
for the program, and names of errors. `read`, `poll` and `zero` change nothing, because aioquic has no such calls.
"""
import asyncio, datetime, gzip, hashlib, ipaddress, os, select, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path += [os.path.join(HERE, "..", name) for name in ("quic-server", "http3-server")]
import aioquic.tls
from aioquic.asyncio.client import connect
from aioquic.asyncio.protocol import QuicConnectionProtocol
from aioquic.quic import events
from aioquic.quic.configuration import QuicConfiguration
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from urllib.parse import unquote_to_bytes
from contract import pattern, say
from h3 import CANCELLED, NO_ERROR, REJECTED
from layers import Broken, Plain, Strict

DEFAULTS = {"host": "127.0.0.1", "port": -1, "six": 0, "name": "peer.test", "authority": "", "now": 0, "versions": 12, "seconds": 60,
            "budget": 20_000, "handshake": 10_000, "idle": 30_000, "window": 0, "streamwindow": 0, "bidi": 0, "uni": 16, "encoded": 0, "fields": 0,
            "count": 0, "interim": 32, "requests": 100, "stall": 60_000, "busy": 0, "poll": 0, "zero": 0, "layer": 0}
VERSIONS = {"1": 0x00000001, "2": 0x6B3343CF}
# Octets that wait in a stream before the program has to wait.
ROOM = 200_000


class Failure(Exception):
    """The word after `failed`."""


def read_options():
    options = dict(DEFAULTS)
    for word in sys.argv[1:]:
        name, _, value = word.partition("=")
        if name not in options or isinstance(options[name], int) and not value.isdigit():
            raise Failure("arguments")
        options[name] = int(value) if isinstance(options[name], int) else value
    if options["port"] < 0:
        raise Failure("arguments")
    return options


def escaped(value):
    return "".join(chr(octet) if 0x20 <= octet <= 0x7E and octet != 0x25 else f"%{octet:02X}" for octet in value.encode("latin-1"))


class Job:
    """One request. `is_automatic` sends the content by itself, after the status `gate` when there is one."""

    def __init__(self, number, method, path, size=0, declared=0, gate=None, is_automatic=True, fields=()):
        self.number, self.method, self.path, self.size, self.declared, self.gate = number, method, path, size, declared, gate
        self.is_automatic, self.fields, self.stream = is_automatic, list(fields), None
        self.sent, self.has_sent, self.interims, self.status, self.has_ended = 0, False, 0, None, False
        self.is_over = self.is_held = self.is_unwanted = self.is_coded = self.is_queued = False
        self.parts, self.hasher, self.count, self.trailers = [], hashlib.sha256(), 0, None
        # Sweeps of the watcher without an acknowledged octet of the request, and without an octet of the response.
        self.stuck, self.quiet, self.unsent = 0, 0, 0
        # What has arrived for this request, and what had arrived for the others at the last sweep.
        self.taken, self.others = 0, 0
        # Called at the end instead of a line, for `many`.
        self.report = None

    def head(self, authority):
        control = [(":method", self.method)]
        control += [(":authority", self.path)] if self.method == "CONNECT" else [(":scheme", "https"), (":authority", authority), (":path", self.path)]
        length = self.declared or self.declared == 0 and self.method in ("POST", "PUT", "PATCH")
        return control + self.fields + ([("content-length", str(self.declared))] if length else [])


class Peer(QuicConnectionProtocol):
    """The connection of the program."""

    def __init__(self, *arguments, **others):
        super().__init__(*arguments, **others)
        self.changed, self.layer, self.ended, self.is_leaving, self.is_away, self.is_busy = asyncio.Event(), None, None, False, False, False
        self.jobs, self.streams, self.queue, self.is_initiator, self.is_done = {}, {}, [], False, False
        self.pending, self.next_fields, self.keeper = [], [], None
        # What has arrived for all requests, and the octets of them that waited at the last sweep.
        self.taken, self.unsent, self.rested = 0, 0, 0.0
        begin = self._quic._close_begin

        def close_begin(is_initiator, now):
            self.is_initiator = is_initiator
            begin(is_initiator=is_initiator, now=now)
        self._quic._close_begin = close_begin
        # aioquic raises its windows by itself; a response on hold must not raise them.
        stream_limits, connection_limits = self._quic._write_stream_limits, self._quic._write_connection_limits

        def write_stream_limits(builder, space, stream):
            job = self.streams.get(stream.stream_id)
            if not (job and job.is_held):
                stream_limits(builder=builder, space=space, stream=stream)

        def write_connection_limits(builder, space):
            # What the program has not read yet keeps its place in the window.
            limit, held = self._quic._local_max_data, sum(len(part) for job in self.streams.values() if job.is_held and not job.is_over for part in job.parts)
            limit.used -= held
            connection_limits(builder=builder, space=space)
            limit.used += held
        self._quic._write_stream_limits, self._quic._write_connection_limits = write_stream_limits, write_connection_limits

    # What arrives

    def quic_event_received(self, event):
        if self.is_done:
            return
        if isinstance(event, events.ConnectionTerminated):
            self.end(event)
        elif self.layer:
            self.receive(event)
        else:
            self.pending.append(event)
        self.changed.set()

    def start(self, layer):
        self.layer = layer
        waiting, self.pending = self.pending, []
        for event in waiting:
            self.receive(event)

    def receive(self, event):
        if self.is_initiator:
            return
        try:
            found = self.layer.receive(event)
        except Broken as error:
            for _, _, value in error.output:
                self.go_away(value)
            self.close(error.code)
            return
        for word, stream, value in found:
            job = self.streams.get(stream)
            if job:
                job.taken, self.taken = job.taken + 1, self.taken + 1
            if word == "goaway":
                self.go_away(value)
            elif job and not job.is_over:
                job.quiet = 0 if word != "stopped" else job.quiet
                getattr(self, "on_" + word, lambda job, value: None)(job, value)
        self.begin_waiting()
        self.leave()
        # aioquic has an event for each packet, so this program works once for all that arrive in the same time.
        if OPTIONS["busy"] and time.monotonic() >= self.rested:
            time.sleep(OPTIONS["busy"] / 1000)
            self.rested = time.monotonic() + OPTIONS["busy"] / 1000

    def leave(self):
        """Closes the connection after the last request, when one side has announced that and all content has arrived."""
        if (self.is_away or self.is_leaving) and self.is_idle() and not any(
                stream.sender._buffer and stream.sender._reset_error_code is None for at, stream in self._quic._streams.items() if at % 4 == 0):
            self.close(NO_ERROR)

    def on_interim(self, job, value):
        job.interims += 1
        if not job.report:
            say("interim", job.number, value[0])
            self.show(job, value[1])
        job.gate = None if job.gate == 100 else job.gate
        self.feed(job)

    def on_reply(self, job, value):
        job.status = value[0]
        if not job.report:
            say("reply", job.number, value[0])
            self.show(job, value[1])
        job.is_coded = job.is_coded and ("content-encoding", "gzip") in value[1]
        if job.method == "CONNECT" and not 200 <= job.status < 300:
            self.finish(job)
        job.gate = None
        self.feed(job)

    def show(self, job, fields):
        for name, value in fields:
            say("field", job.number, name, escaped(value))

    def on_data(self, job, value):
        job.parts.append(value)
        self.read(job)

    def on_end(self, job, value):
        job.has_ended, job.trailers = True, value
        self.read(job)

    def read(self, job):
        """Takes what has arrived, unless the response is on hold."""
        if job.is_held or job.is_over:
            return
        if job.is_coded and not job.has_ended:
            return
        data, job.parts = b"".join(job.parts), []
        data = gzip.decompress(data) if job.is_coded else data
        job.hasher.update(data)
        job.count += len(data)
        if job.has_ended and not job.is_queued:
            job.is_queued = True
            if job.report:
                job.report(job.status == 200, job.count)
            else:
                say("end", job.number, job.count, job.hasher.hexdigest())
                for name, value in job.trailers or []:
                    say("trailer", job.number, name, escaped(value))
            self.settle(job)

    def settle(self, job):
        """The request is over when both sides are."""
        if job.is_queued and job.has_sent:
            job.is_over = True
            self.changed.set()

    def on_refused(self, job, value):
        cause, code = value
        self.give_up(job, code)
        self.drop(job, cause)

    def on_reset(self, job, code):
        if job.has_ended:
            return
        if not job.has_sent:
            self._quic.reset_stream(job.stream, CANCELLED)
        if code == REJECTED and job.status is None and not job.interims:
            self.drop(job, "unprocessed")
        else:
            self.drop(job, "reset", code)

    def on_stopped(self, job, code):
        if isinstance(self.layer, Strict):
            # aioquic answers with the code 0; the frame has not been sent yet (RFC 9000 3.5).
            self._quic._streams[job.stream].sender._reset_error_code = code
        job.is_unwanted = not job.has_sent
        if job.is_unwanted and job.is_automatic:
            say("refused", job.number, "unwanted")
        job.has_sent = True
        self.settle(job)

    def drop(self, job, *cause):
        """Ends a request early."""
        if job.is_over:
            return
        job.is_over = True
        if job.report:
            job.report(False, 0)
        else:
            if job.count:
                say("part", job.number, job.count, job.hasher.hexdigest())
            say("cancelled", job.number, *cause)
        self.changed.set()

    def give_up(self, job, code):
        if job.stream is None:
            return
        stream = self._quic._streams.get(job.stream)
        if stream and not stream.sender.is_finished and not (job.has_sent and stream.sender._buffer_fin is not None and stream.sender.buffer_is_empty):
            self._quic.reset_stream(job.stream, code)
        if stream and not stream.receiver.is_finished:
            self._quic.stop_stream(job.stream, code)

    def go_away(self, limit):
        for job in list(self.jobs.values()):
            if job.stream is not None and job.stream >= limit and not job.is_over and job.status is None and not job.interims:
                self.give_up(job, CANCELLED)
                self.drop(job, "unprocessed")
        if not self.is_away:
            self.is_away = True
            say("goaway")
        self.begin_waiting()

    def end(self, event):
        if self.is_initiator:
            cause = "local-transport" if event.frame_type is not None or not self.layer else "local-application"
        elif event.reason_phrase == "Idle timeout":
            cause = "idle"
        else:
            cause = "peer-application" if event.frame_type is None else "peer-transport"
        self.ended = (cause, 0 if cause == "idle" else event.error_code)
        if self.layer:
            for job in self.jobs.values():
                if not (job.has_ended or job.is_over) and job.stream is not None:
                    self.drop(job, "disconnected")
                job.is_over = job.is_over or not job.is_held
            say("stopped", *self.ended)
            self.begin_waiting()

    # What the program does

    def is_idle(self):
        return all(job.is_over for job in self.jobs.values()) and not self.queue

    def begin(self, job):
        self.jobs[job.number] = job
        job.fields = [*self.next_fields, *job.fields]
        self.next_fields = []
        self.queue.append(job)
        self.begin_waiting()

    def begin_waiting(self):
        """Begins the requests for which there is room."""
        while self.queue:
            job, reason = self.queue[0], None
            fields = job.head(OPTIONS["authority"] or authority())
            if self.ended or self._quic._close_event:
                reason = "closed"
            elif self.is_away or self.is_leaving:
                reason = "leaving"
            elif self.layer.field_size is not None and sum(len(name) + len(value) + 32 for name, value in fields) > self.layer.field_size:
                reason = "head-too-large"
            elif self._quic._local_next_stream_id_bidi // 4 >= self._quic._remote_max_streams_bidi or OPTIONS["requests"] <= sum(
                    not job.is_over and job.stream is not None for job in self.jobs.values()):
                if not self.is_busy:
                    self.is_busy = True
                    say("busy")
                return
            self.queue.pop(0)
            if reason:
                job.is_over = True
                say("refused", job.number, reason)
                continue
            job.stream = self._quic.get_next_available_stream_id()
            self.streams[job.stream] = job
            job.has_sent = job.is_automatic and not job.size
            self.layer.send_head(job.stream, fields, job.has_sent)
            self.feed(job)
        self.transmit()

    def room(self, job):
        stream = self._quic._streams.get(job.stream)
        return stream is None or len(stream.sender._buffer) < ROOM

    def feed(self, job):
        """Gives the stream as much content as it has room for."""
        if not job.is_automatic or job.gate is not None or job.has_sent or job.is_over or job.stream is None:
            return
        while job.sent < job.size and self.room(job):
            self.push(job, min(16_384, job.size - job.sent))
        if job.sent == job.size:
            self.finish(job)

    def push(self, job, count):
        self.layer.send_data(job.stream, pattern(count, job.sent), False)
        job.sent += count

    def finish(self, job, trailers=None):
        if job.has_sent:
            return
        job.has_sent = True
        if trailers:
            self.layer.send_trailers(job.stream, trailers)
        else:
            self._quic.send_stream_data(job.stream, b"", True)
        self.settle(job)

    async def until(self, test):
        """Waits until the test holds or the connection has ended."""
        while not test() and not self.ended:
            self.changed.clear()
            self.transmit()
            await self.changed.wait()

    async def watch(self):
        """What the time demands: content, PING frames, and the end of requests for which the server does nothing."""
        beat, sweep, limit = time.monotonic(), time.monotonic(), OPTIONS["stall"] / 8000
        remote = self._quic._remote_max_idle_timeout or 1e9
        while not self.ended:
            await asyncio.sleep(min(0.05, limit or 1))
            now, waiting = time.monotonic(), [job for job in self.jobs.values() if not job.is_over and job.stream is not None]
            for job in waiting:
                self.feed(job)
            # While something waits in the socket, the program is late and not the server.
            if limit and now - sweep >= limit and not select.select([self._transport.get_extra_info("socket")], [], [], 0)[0]:
                sweep = now
                unsent = sum(self.waiting(job) for job in waiting)
                for job in waiting:
                    self.judge(job, unsent == self.unsent)
                self.unsent = unsent
            if waiting and now - beat > min(OPTIONS["idle"] / 1000, remote) / 4:
                beat = now
                self._quic.send_ping(0)
            # aioquic does not tell when the server permits more requests.
            self.begin_waiting()
            self.leave()
            self.changed.set()

    def waiting(self, job):
        """The octets of a request that the server has not acknowledged."""
        stream = self._quic._streams.get(job.stream)
        return len(stream.sender._buffer) if stream else 0

    def judge(self, job, is_quiet):
        """Counts the sweeps in which the server has done nothing for a request that waits for it. `is_quiet` tells that it
        has acknowledged nothing of any request; without that only a request waits that has used up its own credit."""
        if job.method == "CONNECT" and job.status == 200:
            return
        stream = self._quic._streams.get(job.stream)
        unsent = self.waiting(job)
        is_blocked = stream is not None and stream.sender._buffer_stop > stream.max_stream_data_remote == stream.sender.highest_offset
        job.stuck, job.unsent = job.stuck + 1 if unsent and unsent == job.unsent and (is_quiet or is_blocked) else 0, unsent
        others, window = self.taken - job.taken, self._quic._local_max_data
        # A server that has an answer to give may want the whole request first, and it can send nothing into a full window.
        waits = not job.has_ended and not job.is_held and (job.has_sent or job.status is not None) and not unsent \
            and others == job.others and window.used < window.value
        job.quiet, job.others = job.quiet + 1 if waits else 0, others
        if job.stuck >= 8 and job.status is not None:
            # The response goes on without the rest of the request.
            self._quic.reset_stream(job.stream, CANCELLED)
            job.stuck, job.is_unwanted, job.has_sent = 0, True, True
            if job.is_automatic:
                say("refused", job.number, "unwanted")
            self.settle(job)
        elif max(job.stuck, job.quiet) >= 8:
            self.give_up(job, CANCELLED)
            self.drop(job, "stalled")


OPTIONS = {}


def authority():
    name = OPTIONS["name"]
    host = f"[{name}]" if ":" in name else name
    return host if OPTIONS["port"] == 443 else f"{host}:{OPTIONS['port']}"


class Script:
    """The steps of script.txt."""

    def __init__(self, peer):
        self.peer, self.count = peer, 0

    def number(self, words, at, default=None):
        if len(words) <= at and default is not None:
            return default
        if len(words) <= at or not words[at].isdigit():
            raise Failure("script")
        return int(words[at])

    def job(self, words):
        return self.peer.jobs[self.number(words, 1)]

    def add(self, method, path, *arguments, **others):
        self.count += 1
        job = Job(self.count, method, path, *arguments, **others)
        self.peer.begin(job)
        return job

    async def run(self, text):
        for line in text.splitlines():
            words = line.split(" ")
            if words[0] == "close":
                return
            await self.step(words, line)
            self.peer.transmit()

    async def step(self, words, line):
        peer, name = self.peer, words[0]
        if name == "get":
            self.add("GET", words[1])
        elif name == "head":
            self.add("HEAD", words[1])
        elif name == "ask":
            self.add(words[1], words[2])
        elif name in ("post", "unsized", "expect"):
            size = self.number(words, 2)
            peer.next_fields += [("expect", "100-continue")] if name == "expect" else []
            job = self.add("POST", words[1], size, None if name == "unsized" else size, 100 if name == "expect" else None)
            if name == "expect":
                asyncio.get_running_loop().call_later(1, self.open_gate, job)
        elif name == "connect":
            self.add("CONNECT", words[1], self.number(words, 2), None, 200)
        elif name == "decode":
            peer.next_fields.append(("accept-encoding", "gzip"))
            self.add("GET", words[1]).is_coded = True
        elif name in ("open", "tunnel"):
            size = None if name == "tunnel" or words[2] == "-" else self.number(words, 2)
            self.add("POST" if name == "open" else "CONNECT", words[1], 0, size, is_automatic=False)
        elif name == "many":
            await self.many(self.number(words, 1), self.number(words, 2), words[3])
        elif name == "field":
            peer.next_fields.append((words[1].lower(), unquote_to_bytes(line.split(" ", 2)[2]).decode("latin-1")))
        elif name == "fill":
            peer.next_fields.append(("x-fill", "a" * self.number(words, 1)))
        elif name == "write":
            await self.write(self.job(words), self.number(words, 2))
        elif name == "finish":
            self.finish(self.job(words), [(words[2].lower(), line.split(" ", 3)[3])] if len(words) > 2 else None)
        elif name == "cancel":
            job, code = self.job(words), self.number(words, 2)
            if not job.is_over:
                peer.give_up(job, CANCELLED if code == REJECTED or code >= 1 << 62 else code)
                peer.queue = [item for item in peer.queue if item is not job]
                job.is_over = True
        elif name in ("hold", "resume"):
            job = self.job(words)
            job.is_held = name == "hold"
            peer.read(job)
            job.is_over = job.is_over or bool(peer.ended)
        elif name in ("read", "again", "late", "interrupt", "work", "gone"):
            await self.imitate(name, words)
        elif name == "wait":
            chosen = [self.job(words)] if len(words) > 1 else None
            await peer.until(lambda: all(job.is_over or job.is_held and not chosen for job in chosen or peer.jobs.values()))
        elif name == "reply":
            job = self.job(words)
            await peer.until(lambda: job.status is not None or job.is_over)
        elif name == "arrived":
            job, size = self.job(words), self.number(words, 2)
            await peer.until(lambda: job.count >= size or job.is_over)
        elif name == "leaving":
            await peer.until(lambda: peer.is_away)
        elif name == "end":
            await peer.until(lambda: False)
        elif name == "run":
            try:
                await asyncio.wait_for(peer.until(lambda: False), self.number(words, 1) / 1000)
            except asyncio.TimeoutError:
                pass
        elif name == "note":
            say("note", words[1])
        elif name == "active":
            say("active", sum(not job.is_over and job.stream is not None for job in peer.jobs.values()))
        elif name == "shutdown":
            self.shutdown(self.number(words, 1))
        elif line:
            raise Failure("script")

    def open_gate(self, job):
        job.gate = None if job.gate == 100 else job.gate
        self.peer.feed(job)
        self.peer.transmit()

    async def write(self, job, count):
        if reason := self.refusal(job, count):
            say("refused", job.number, reason)
            return
        end = job.sent + count
        while job.sent < end:
            await self.peer.until(lambda: self.peer.room(job) or job.is_over or job.is_unwanted)
            if reason := self.refusal(job, 0):
                say("refused", job.number, reason)
                return
            self.peer.push(job, min(16_384, end - job.sent))
            await asyncio.sleep(0)

    def refusal(self, job, count):
        if job.is_over or self.peer.ended:
            return "closed"
        if job.is_unwanted:
            return "unwanted"
        if job.has_sent or job.method == "CONNECT" and job.status is None:
            return "out-of-order"
        return "wrong-length" if job.declared is not None and job.sent + count > job.declared else None

    def finish(self, job, trailers):
        reason = self.refusal(job, 0)
        if not reason and job.declared not in (None, job.sent):
            reason = "wrong-length"
        if not reason and trailers and job.method == "CONNECT":
            reason = "out-of-order"
        say("refused", job.number, reason) if reason else self.peer.finish(job, trailers)

    async def many(self, count, most, path):
        peer, open_now, results = self.peer, set(), []
        for at in range(count):
            await peer.until(lambda: len(open_now) < most)
            if peer.ended:
                break
            job = Job(-1 - at, "GET", path)
            open_now.add(job)
            job.report = lambda *result, job=job: (open_now.discard(job), results.append(result), peer.changed.set())
            peer.begin(job)
            await asyncio.sleep(0)
        await peer.until(lambda: not open_now)
        complete = [size for is_right, size in results if is_right]
        say("many", len(complete), count - len(complete), sum(complete))

    async def imitate(self, name, words):
        """Steps for functions of the library that aioquic does not have."""
        if name == "work":
            time.sleep(self.number(words, 1) / 1000)
        elif name == "late":
            say("late", "false")
        elif name == "interrupt":
            say("next cancelled")
        elif name == "again":
            say("again ended", *self.peer.ended or ("?",))
        elif name == "gone":
            say("gone", words[1], *(["closed"] * 4 + ["none"] if self.job(words).is_over else ["?"]))

    def shutdown(self, milliseconds):
        peer = self.peer
        peer.is_leaving = True
        peer._quic.send_stream_data(peer.layer.control, b"\x07\x01\x00")
        peer.leave()
        asyncio.get_running_loop().call_later(milliseconds / 1000, peer.close, NO_ERROR)


def check_options():
    host, _, port = authority().rpartition(":")
    given = OPTIONS["authority"]
    if OPTIONS["uni"] < 3 or OPTIONS["bidi"] or 0 < OPTIONS["streamwindow"] < 1024 or not OPTIONS["requests"] \
            or 0 < OPTIONS["window"] < OPTIONS["streamwindow"] or given and (
            "@" in given or given != host and (given.rpartition(":")[0] != host or not 0 < int(given.rpartition(":")[2]) < 65_536)):
        raise Failure("options")


def configure():
    try:
        root = x509.load_der_x509_certificate(open("root.der", "rb").read())
    except (OSError, ValueError):
        raise Failure("root") from None
    with open("root.pem", "wb") as file:
        file.write(root.public_bytes(serialization.Encoding.PEM))
    versions = [VERSIONS.get(digit, int(digit)) for digit in str(OPTIONS["versions"])]
    room = OPTIONS["streamwindow"] or 1 << 18
    configuration = QuicConfiguration(alpn_protocols=["h3"], server_name=OPTIONS["name"], cafile="root.pem", idle_timeout=OPTIONS["idle"] / 1000,
                                      supported_versions=versions, max_data=OPTIONS["window"] or room * OPTIONS["requests"], max_stream_data=room)
    if OPTIONS["now"]:
        now = datetime.datetime.fromtimestamp(OPTIONS["now"], datetime.timezone.utc)
        aioquic.tls.utcnow = lambda: now
    return configuration


def verify(certificate, chain=(), server_name=None, verify_certificate=aioquic.tls.verify_certificate, **roots):
    """aioquic stumbles over a certificate with a DNS name that looks like an address, and OpenSSL over one with the
    subject of its root, as the suite of quic-client makes it. So this checks certificates for addresses itself."""
    try:
        address = ipaddress.ip_address(server_name)
    except ValueError:
        verify_certificate(certificate, chain, server_name, **roots)
        return
    try:
        certificate.verify_directly_issued_by(x509.load_der_x509_certificate(open("root.der", "rb").read()))
    except (ValueError, TypeError, InvalidSignature) as error:
        raise aioquic.tls.AlertBadCertificate("another root") from error
    if address not in certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress):
        raise aioquic.tls.AlertBadCertificate("another address")


async def run():
    check_options()
    # The end of a connection before the handshake is complete reaches the program in another way too.
    asyncio.get_running_loop().set_exception_handler(
        lambda loop, context: None if isinstance(context.get("exception"), ConnectionError) else loop.default_exception_handler(context))
    aioquic.tls.verify_certificate = verify
    configuration, script = configure(), open("script.txt", encoding="latin-1").read()
    held = []

    def create(quic, stream_handler):
        quic._local_max_streams_bidi.value = quic._local_max_streams_bidi.sent = OPTIONS["bidi"]
        quic._local_max_streams_uni.value = quic._local_max_streams_uni.sent = OPTIONS["uni"]
        held.append(Peer(quic, stream_handler))
        return held[0]

    connection = connect("::1" if OPTIONS["six"] else OPTIONS["host"], OPTIONS["port"], configuration=configuration, create_protocol=create)
    try:
        await asyncio.wait_for(connection.__aenter__(), min(OPTIONS["handshake"], OPTIONS["budget"]) / 1000)
    except asyncio.TimeoutError:
        raise Failure("timed-out" if OPTIONS["budget"] < OPTIONS["handshake"] else "ended handshake 0") from None
    except ConnectionError:
        raise Failure("ended {} {}".format(*held[0].ended)) from None
    peer = held[0]
    if peer._quic._remote_max_streams_uni < 1:
        peer.close(0x101)
        raise Failure("ended local-application 257")
    limits = {"encoded": OPTIONS["encoded"] or 262_144, "fields": OPTIONS["fields"] or 65_536, "count": OPTIONS["count"] or 2048, "interim": OPTIONS["interim"]}
    say("connected", 1 if peer._quic._version == 1 else 2)
    peer.start((Strict if OPTIONS["layer"] else Plain)(peer._quic, limits))
    watcher = asyncio.create_task(peer.watch())
    await Script(peer).run(script)
    watcher.cancel()
    peer.is_done = True
    if not peer.ended:
        peer.close(NO_ERROR)


async def main():
    try:
        OPTIONS.update(read_options())
        await asyncio.wait_for(run(), OPTIONS["seconds"])
    except asyncio.TimeoutError:
        return "timed-out"
    except Failure as error:
        return str(error)
    return None


if __name__ == "__main__":
    problem = asyncio.run(main())
    say(f"failed {problem}" if problem else "done")
    sys.stdout.flush()
    os._exit(1 if problem else 0)
