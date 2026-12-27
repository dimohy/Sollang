"""Answers that a server sends before it has the content of a request, for the suites of both clients."""
import time

EARLY = ["/refuse", "/refuse-deaf", "/refuse-late", "/refuse-parts", "/refuse-cut", "/warn", "/early"]
PERIOD = bytes((i * 7 + i // 251) % 256 for i in range(251 * 256))


def pattern(size):
    return (PERIOD * (size // len(PERIOD) + 1))[:size]


CONTINUE = b"HTTP/1.1 100 Continue\r\n\r\n"
REFUSED = b"HTTP/1.1 413 Content Too Large\r\nConnection: close\r\nContent-Length: 10\r\n\r\n" + pattern(10)


def answer_early(s, path, received):
    """Answers a request before its content has arrived. Returns whether the server wants the content;
    otherwise the connection has ended, and `received` counts what arrived nevertheless."""
    if path == "/warn":
        s.sendall(b"HTTP/1.1 413 Content Too Large\r\nContent-Length: 10\r\n\r\n" + pattern(10))
        return True
    if path == "/early":
        s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 900\r\nConnection: close\r\n\r\n" + pattern(100))
        return True
    if path == "/refuse-late":
        while received[0] < 1 << 20:
            received[0] += len(s.recv(65536))
    if path == "/refuse-parts":
        for part in (CONTINUE, REFUSED[:20], REFUSED[20:]):
            s.sendall(part)
            time.sleep(0.15)
    else:
        s.sendall(REFUSED)
    if path == "/refuse-cut":
        return False
    if path in ("/refuse-deaf", "/refuse-late"):
        # The client must end the request although nobody reads it.
        time.sleep(2.5)
        return False
    while True:
        part = s.recv(1 << 20)
        if not part:
            return False
        received[0] += len(part)


def answer_rest(s, path):
    """Completes an early answer when the content has arrived. Returns whether the connection lasts."""
    if path == "/early":
        s.sendall(pattern(900)[100:])
    return path != "/early"
