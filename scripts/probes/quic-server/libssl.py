"""The scenarios of clients.py with the QUIC client of OpenSSL.

usage: libssl.py ADDRESS PORT ROOT SCENARIO [NUMBER ...]

`openssl s_client -quic` can only show a handshake, because it ends before data arrives unless its input is a
console. So this program calls the library beside the `openssl` program, or beside that in PEER_OPENSSL.
It accepts only certificates for peer.test below the root, closes the connection with the code 7 and prints
`ok` when everything was as expected.
"""
import ctypes, hashlib, os, pathlib, shutil, socket, sys, time
from ctypes import POINTER, byref, c_char_p, c_int, c_long, c_size_t, c_uint32, c_uint64, c_ushort, c_void_p

FOLDER = pathlib.Path(os.environ.get("PEER_OPENSSL") or shutil.which("openssl")).parent
os.add_dll_directory(str(FOLDER))
CRYPTO, SSL = (ctypes.CDLL(str(FOLDER / f"{name}-4-x64.dll")) for name in ("libcrypto", "libssl"))
HOST_NAME, VERIFY_PEER, ZERO_RETURN, UNIDIRECTIONAL, KEY_UPDATE = 55, 1, 6, 1, 1


class CloseRequest(ctypes.Structure):
    _fields_ = [("code", c_uint64), ("reason", c_char_p)]


class CloseInfo(ctypes.Structure):
    _fields_ = [("code", c_uint64), ("frame", c_uint64), ("reason", c_char_p), ("length", c_size_t), ("flags", c_uint32)]


def function(library, name, result, *arguments):
    entry = getattr(library, name)
    entry.restype, entry.argtypes = result, arguments
    return entry


method = function(SSL, "OSSL_QUIC_client_method", c_void_p)
new_context = function(SSL, "SSL_CTX_new", c_void_p, c_void_p)
set_verify = function(SSL, "SSL_CTX_set_verify", None, c_void_p, c_int, c_void_p)
load_root = function(SSL, "SSL_CTX_load_verify_locations", c_int, c_void_p, c_char_p, c_char_p)
new_ssl = function(SSL, "SSL_new", c_void_p, c_void_p)
control = function(SSL, "SSL_ctrl", c_long, c_void_p, c_int, c_long, c_char_p)
set_host = function(SSL, "SSL_set1_host", c_int, c_void_p, c_char_p)
set_alpn = function(SSL, "SSL_set_alpn_protos", c_int, c_void_p, c_char_p, c_uint32)
set_peer = function(SSL, "SSL_set1_initial_peer_addr", c_int, c_void_p, c_void_p)
set_bio = function(SSL, "SSL_set_bio", None, c_void_p, c_void_p, c_void_p)
set_mode = function(SSL, "SSL_set_default_stream_mode", c_int, c_void_p, c_uint32)
set_blocking = function(SSL, "SSL_set_blocking_mode", c_int, c_void_p, c_int)
start = function(SSL, "SSL_connect", c_int, c_void_p)
new_stream = function(SSL, "SSL_new_stream", c_void_p, c_void_p, c_uint64)
accept_stream = function(SSL, "SSL_accept_stream", c_void_p, c_void_p, c_uint64)
free = function(SSL, "SSL_free", None, c_void_p)
read = function(SSL, "SSL_read_ex", c_int, c_void_p, c_char_p, c_size_t, POINTER(c_size_t))
write = function(SSL, "SSL_write_ex", c_int, c_void_p, c_char_p, c_size_t, POINTER(c_size_t))
conclude = function(SSL, "SSL_stream_conclude", c_int, c_void_p, c_uint64)
reset = function(SSL, "SSL_stream_reset", c_int, c_void_p, POINTER(c_uint64), c_size_t)
get_error = function(SSL, "SSL_get_error", c_int, c_void_p, c_int)
read_code = function(SSL, "SSL_get_stream_read_error_code", c_int, c_void_p, POINTER(c_uint64))
write_code = function(SSL, "SSL_get_stream_write_error_code", c_int, c_void_p, POINTER(c_uint64))
close_info = function(SSL, "SSL_get_conn_close_info", c_int, c_void_p, POINTER(CloseInfo), c_size_t)
update_keys = function(SSL, "SSL_key_update", c_int, c_void_p, c_int)
handle_events = function(SSL, "SSL_handle_events", c_int, c_void_p)
shutdown = function(SSL, "SSL_shutdown_ex", c_int, c_void_p, c_uint64, POINTER(CloseRequest), c_size_t)
new_datagram = function(CRYPTO, "BIO_new_dgram", c_void_p, c_int, c_int)
new_address = function(CRYPTO, "BIO_ADDR_new", c_void_p)
make_address = function(CRYPTO, "BIO_ADDR_rawmake", c_int, c_void_p, c_int, c_char_p, c_size_t, c_ushort)
get_problem = function(CRYPTO, "ERR_get_error", ctypes.c_ulong)
problem_text = function(CRYPTO, "ERR_error_string_n", None, ctypes.c_ulong, c_char_p, c_size_t)


def check(good, text):
    if not good:
        problems, buffer = [], ctypes.create_string_buffer(256)
        while number := get_problem():
            problem_text(number, buffer, 256)
            problems.append(buffer.value.decode())
        raise AssertionError(f"{text} {problems}")


def pattern(size):
    cycle = bytes((i * 7 + i // 251) % 256 for i in range(251 * 256))
    return (cycle * (size // len(cycle) + 1))[:size]


def connect(address, port, root):
    context = new_context(method())
    set_verify(context, VERIFY_PEER, None)
    check(load_root(context, root.encode(), None), "the root certificate")
    connection = new_ssl(context)
    plain = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    plain.setblocking(False)
    bio, peer = new_datagram(plain.detach(), 1), new_address()
    check(make_address(peer, socket.AF_INET, socket.inet_aton(address), 4, socket.htons(port)), "the address")
    set_bio(connection, bio, bio)
    control(connection, HOST_NAME, 0, b"peer.test")
    check(set_host(connection, b"peer.test") and set_alpn(connection, b"\4echo", 5) == 0 and set_peer(connection, peer)
          and set_mode(connection, 0) and set_blocking(connection, 1), "the options")
    check(start(connection) == 1, "the handshake")
    return connection


class Stream:
    """A stream of the client, or the next one of the server. All calls wait."""

    def __init__(self, connection, data=b"", end=False, flags=0, own=True):
        self.handle = new_stream(connection, flags) if own else accept_stream(connection, 0)
        check(self.handle, "a new stream")
        if data or end:
            self.write(data, end)

    def write(self, data, end=False):
        count = c_size_t()
        check(not data or write(self.handle, data, len(data), byref(count)) == 1 and count.value == len(data), "writing")
        check(not end or conclude(self.handle, 0) == 1, "ending the stream")

    def read(self, size=None):
        """The next `size` octets, or everything up to the end."""
        output, count, buffer = bytearray(), c_size_t(), ctypes.create_string_buffer(1 << 16)
        while size is None or len(output) < size:
            result = read(self.handle, buffer, min(len(buffer), len(buffer) if size is None else size - len(output)), byref(count))
            if result != 1:
                error = get_error(self.handle, result)
                check(error == ZERO_RETURN and size is None, f"reading after {len(output)} octets: error {error}")
                return bytes(output)
            output += buffer.raw[:count.value]
        return bytes(output)

    def code(self, get=read_code):
        """Reads until the peer has aborted the stream; returns its code."""
        value, count, buffer = c_uint64(), c_size_t(), ctypes.create_string_buffer(1 << 16)
        while read(self.handle, buffer, len(buffer), byref(count)) == 1:
            pass
        check(get(self.handle, byref(value)) == 1, "the stream was not aborted")
        return value.value

    def reset(self, code):
        check(reset(self.handle, byref(c_uint64(code)), 8) == 1, "resetting")

    def free(self):
        free(self.handle)


def request(connection, data):
    stream = Stream(connection, data, True)
    answer = stream.read()
    stream.free()
    return answer


def echo(connection, size=100):
    data = os.urandom(size)
    check(request(connection, b"echo\n" + data) == data, f"the echo of {size} octets")


def concurrent(connection, count, size):
    """All streams are open before the first one ends."""
    streams, contents = [Stream(connection, b"echo\n*") for _ in range(count)], [os.urandom(size) for _ in range(count)]
    for stream in streams:
        check(stream.read(1) == b"*", "the first octet of a stream")
    for stream, content in zip(streams, contents):
        stream.write(content, True)
    for stream, content in zip(streams, contents):
        check(stream.read() == content, "the echo on a concurrent stream")
        stream.free()


def sequential(connection, count):
    for at in range(count):
        check(request(connection, b"echo\n%d" % at) == b"%d" % at, f"the echo on stream {at}")


def upload(connection, size):
    data = os.urandom(size)
    check(request(connection, b"sink\n" + data) == b"%d %s\n" % (size, hashlib.sha256(data).hexdigest().encode()), f"the digest of {size} octets")


def download(connection, size):
    check(request(connection, b"send %d\n" % size) == pattern(size), f"{size} octets of the pattern")


def both(connection, size):
    """The answer of the first stream arrives while the second one is written."""
    first = Stream(connection, b"send %d\n" % size, True)
    upload(connection, size)
    check(first.read() == pattern(size), f"{size} octets of the pattern")
    first.free()


def one_way(connection, count, size):
    command = Stream(connection, b"open %d %d\n" % (count, size), True)
    for at in range(count):
        stream = Stream(connection, own=False)
        check(stream.read() == pattern(size), f"stream {at} of the server")
        stream.free()
    check(command.read() == b"opened %d\n" % count, "the answer to open")
    data = os.urandom(size)
    print("sent", size, hashlib.sha256(data).hexdigest())
    Stream(connection, data, True, UNIDIRECTIONAL).free()
    echo(connection)


def codes(connection):
    """Resets and stops in both directions keep their codes."""
    check(Stream(connection, b"reset 1000 77\n").code() == 77, "the code of a reset of the server")
    stopped, value = Stream(connection, b"stop 55\n"), c_uint64()
    check(stopped.read() == b"stopped\n" and write_code(stopped.handle, byref(value)) == 1 and value.value == 55, "the code of a stop of the server")
    given = Stream(connection, b"echo\nsome octets")
    check(given.read(11) == b"some octets", "the echo")
    given.reset(99)
    check(given.code() == 99, "the answer to a reset")
    echo(connection)


def closed(connection, code):
    """The server closes the connection with a code."""
    stream, count, info = Stream(connection, b"close %d\n" % code), c_size_t(), CloseInfo()
    check(read(stream.handle, ctypes.create_string_buffer(1), 1, byref(count)) != 1, "the connection was not closed")
    check(close_info(connection, byref(info), ctypes.sizeof(info)) == 1 and (info.code, info.flags) == (code, 0), f"the end was {info.code} {info.flags}")


def updates(connection, count):
    """Key updates while data flows in both directions."""
    end = time.monotonic() + 20
    while count and time.monotonic() < end:
        # The library refuses an update when the last one is not over for a while.
        count -= update_keys(connection, KEY_UPDATE) == 1
        both(connection, 100_000)
    while get_problem():
        pass
    check(not count, f"{count} key updates were refused")


def unread(connection):
    """One stream whose answer is not read, and others that must not wait for it. A second unread stream would
    use up the credit that the library gives for the whole connection."""
    full = Stream(connection, b"send 5000000\n", True)
    for _ in range(50):
        echo(connection, 1000)
    upload(connection, 3_000_000)
    download(connection, 3_000_000)
    check(full.read() == pattern(5_000_000), "the answer that waited")


def pause(connection, milliseconds):
    """Silence, then the connection must still work."""
    echo(connection)
    end = time.monotonic() + milliseconds / 1000
    while time.monotonic() < end:
        handle_events(connection)
        time.sleep(0.01)
    echo(connection)


SCENARIOS = {item.__name__: item for item in (echo, concurrent, sequential, upload, download, both, one_way, codes, closed, updates, unread, pause)}


def main():
    address, port, root, scenario, *numbers = sys.argv[1:]
    connection = connect(address, int(port), root)
    SCENARIOS[scenario](connection, *map(int, numbers))
    end = CloseRequest(7, None)
    while shutdown(connection, 0, byref(end), ctypes.sizeof(end)) == 0:
        pass
    print("ok", flush=True)
    # The library must not run its cleanup after Python has begun with its own.
    os._exit(0)


if __name__ == "__main__":
    main()
