"""Runs an HTTP/3 server program that follows README.md against independent clients. `run.py --help` shows the options."""
import pathlib, sys
sys.dont_write_bytecode = True
HERE = pathlib.Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "quic-server"))
import support
import clients, hostile, limits, protocol  # They register their cases.
from stage import Stage
from support import Program, main

REFERENCES = {"aioquic": lambda: Program(HERE / "reference.py", True),
              "kestrel": lambda: Program(support.dotnet(HERE / "kestrel.cs"), False, dotnet=True)}

# What the references are known to do differently, so that these cases do not count against them. A server that
# is given on the command line has to pass every case.
DIFFERENCES = {
    "aioquic": {
        "it has other limits": [
            "answers: a tunnel", "answers: the number of open requests", "trailers:",
            "answers: many lines of cookie", "answers: a client that accepts no large heads", "answers: a date in every response", "answers: a response 205 is empty",
            "answers: codings with a weight", "answers: the methods of a path", "answers: the names of other servers",
            "browser: content that nobody reads", "content:", "excess:", "room:", "shutdown: a client has time to read the last response",
            "shutdown: an answered request without its own end", "stall:"],
        "it closes the connection for a malformed request, or accepts it": ["malformed:"],
        "it demands :authority": ["requests: other permitted heads"],
        "its QPACK library refuses an empty field section": ["requests: trailers without a field"],
        "its QPACK library takes the current capacity for the announced one": ["table: a smaller capacity"],
        "its QPACK library has a limit for the base": ["table: the largest base"],
        "it sends no Stream Cancellation": ["table: a request that is reset while it waits"],
        "it has no limit for frames that it collects": ["limit: a field section that never ends", "control: GOAWAY of a gigabyte"],
        "it closes with the alert handshake_failure": ["setup: only the protocol h3"],
        "it does not look for this error": [
            "control: CANCEL_PUSH above the permitted pushes", "control: CANCEL_PUSH for a push that was never promised",
            "control: CANCEL_PUSH with one more octet", "control: GOAWAY with a larger value", "control: GOAWAY with half a value",
            "control: MAX_PUSH_ID with a smaller value", "control: MAX_PUSH_ID with one more octet", "control: MAX_PUSH_ID without a value",
            "settings: a setting with half a value", "settings: a setting without a value",
            "stream: a push stream", "stream: a request to stop the control stream", "stream: a reset of the control stream",
            "stream: a reset of the encoder stream", "stream: a reset of the decoder stream", "stream: the end of the encoder stream",
            "stream: the end of the decoder stream", "request: an end inside the type", "request: an end before the length",
            "request: an end inside HEADERS", "request: an end inside DATA", "request: an end inside a frame of an unknown type",
            "encoder: an entry without a capacity", "encoder: an entry above the capacity", "section: a reference beyond the insert count",
            "section: a name beyond the insert count", "section: a negative base"],
        "it ignores the frame types of HTTP/2": [
            "control: the frame type 2 of HTTP/2", "control: the frame type 6 of HTTP/2", "control: the frame type 8 of HTTP/2",
            "control: the frame type 9 of HTTP/2", "request: the frame type 6 of HTTP/2", "request: the frame type 8 of HTTP/2",
            "request: the frame type 9 of HTTP/2"],
    },
    "kestrel": {
        "it has other limits": [
            "answers: a tunnel", "answers: the number of open requests", "answers: a head whose Huffman codes are longer than its octets", "trailers:",
            "answers: a client that accepts no large heads", "answers: a date in every response", "answers: a response 205 is empty",
            "answers: codings with a weight", "answers: the methods of a path", "answers: the names of other servers",
            "browser: content that nobody reads", "content:", "excess:", "room:", "shutdown: a client has time to read the last response",
            "shutdown: an answered request without its own end", "stall:"],
        "it has no dynamic table": ["table:"],
        "it does not read the encoder stream": [
            "encoder: a capacity above the limit", "encoder: a capacity of 2^62 - 1", "encoder: an entry without a capacity",
            "encoder: an entry above the capacity", "encoder: a static index of 99", "encoder: a name of a missing entry",
            "encoder: a copy of a missing entry", "encoder: a copy of an entry that was evicted", "encoder: an integer without end",
            "encoder: padding with zeros"],
        "it resets the stream with H3_INTERNAL_ERROR": ["section:"],
        "it permits no base but zero": ["requests: any base in a section without references"],
        "it does not read the decoder stream": [
            "decoder: an acknowledgment for a stream without references", "decoder: an acknowledgment for the largest stream",
            "decoder: an increment of zero", "decoder: an increment without entries", "decoder: the largest increment",
            "decoder: an integer without end"],
        "it has no option for Retry": ["setup: version 2 and Retry"],
        "it sorts the fields": ["requests: fields keep their order and their octets"],
        "after a complete response it passes no content on": ["requests: a response before the content"],
        "it answers STOP_SENDING with the code 0": ["cancel: the client stops a response", "cancel: a response with much data"],
        "it answers a reset with the code of the client": ["cancel: the client resets a request"],
        "it counts the size of field sections in another way": ["limit: the size of field sections"],
        "it closes streams with other codes": [
            "limit: a field section that never ends", "limit: small field sections that become large", "malformed: CONNECT with :path", "malformed: a :path without a slash",
            "malformed: a content-length above 2^64", "malformed: a space in :method", "malformed: an empty :method", "malformed: an empty :path",
            "malformed: an empty name", "malformed: another number of octets than content-length",
            "malformed: more content than content-length without an end", "malformed: user information in :authority"],
        "it accepts such requests": [
            "malformed: CONNECT without :authority", "malformed: a colon in a name", "malformed: a control character in a name",
            "malformed: a host that differs from :authority", "malformed: a space in :path", "malformed: a space in a name",
            "malformed: an empty :authority", "malformed: an empty host", "malformed: neither :authority nor host"],
        "it closes the connection after any GOAWAY": ["control: GOAWAY with a larger value", "control: GOAWAY with half a value"],
        "it closes with FRAME_ERROR": ["settings: 3,000 settings"],
        "it does not look for this error": [
            "control: CANCEL_PUSH above the permitted pushes", "control: CANCEL_PUSH for a push that was never promised",
            "control: MAX_PUSH_ID with a smaller value", "control: MAX_PUSH_ID without a value",
            "settings: a setting with half a value", "settings: a setting without a value", "stream: a push stream",
            "request: an end inside the type", "request: an end before the length", "request: an end inside HEADERS",
            "request: an end inside DATA", "request: an end inside a frame of an unknown type"],
        "it ignores the frame types of HTTP/2": [
            "control: the frame type 2 of HTTP/2", "control: the frame type 6 of HTTP/2", "control: the frame type 8 of HTTP/2",
            "control: the frame type 9 of HTTP/2", "request: the frame type 2 of HTTP/2", "request: the frame type 6 of HTTP/2",
            "request: the frame type 8 of HTTP/2", "request: the frame type 9 of HTTP/2"],
        "sometimes the close overtakes its GOAWAY": ["shutdown: connections without a request"],
        "sometimes the close after a GOAWAY overtakes the error": ["control: GOAWAY of a gigabyte"],
        # Chromium closes the connection because of it.
        "it announces the shutdown with 2^62 - 1": ["shutdown: later requests are rejected", "browser: a shutdown while a response is open"],
    },
}

if __name__ == "__main__":
    main(Stage, REFERENCES, DIFFERENCES, __doc__)
