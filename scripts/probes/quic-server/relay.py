"""A UDP relay between clients and a server, with faults that can be repeated exactly.

usage: relay.py LISTEN_ADDRESS SERVER_ADDRESS SERVER_PORT [name=value ...]

    seed                 start of the random sequences: datagram n of a direction always gets the same numbers
    loss                 share of datagrams that are dropped (all shares are between 0 and 1)
    burst, length        share of datagrams that start a burst of losses, and the milliseconds that it can last
    duplicate, corrupt   shares of datagrams that are sent twice or with one changed bit
    reorder, hold        share of datagrams that are held back, and for how many milliseconds
    delay, jitter        milliseconds that every datagram waits in each direction, and a random addition
    rate, queue          octets per second in each direction, and octets that may wait for their turn

Commands on the standard input, one per line: `blackhole on`, `blackhole off`, `rebind` (the server sees
every client under a new port), `set name=value`, `stats`, `quit`. The relay prints `listening PORT`, then
`ok` for a command and a JSON report for `stats` and at its end. The report counts for both directions what
arrived, what was sent on and what happened to the rest.
"""
import collections, ctypes, heapq, itertools, json, os, queue, random, selectors, socket, sys, threading, time

DEFAULTS = {"seed": 1, "loss": 0, "burst": 0, "length": 20, "duplicate": 0, "corrupt": 0, "reorder": 0, "hold": 10,
            "delay": 0, "jitter": 0, "rate": 0, "queue": 100_000}


class Direction:
    """The faults of one direction. Every datagram takes the same number of random values."""

    def __init__(self, name, settings):
        self.settings, self.random = settings, random.Random(f"{settings['seed']} {name}")
        self.counts, self.burst_end, self.free = collections.Counter(), 0.0, 0.0

    def copies(self, data, now, blackhole):
        """Returns the times and contents under which a datagram is sent on; none when it is dropped."""
        settings, counts = self.settings, self.counts
        lost, burst, lasting, twice, changed, held, wait, bit = (self.random.random() for _ in range(8))
        counts["arrived"] += 1
        counts["octets"] += len(data)
        if burst < settings["burst"] and now >= self.burst_end:
            self.burst_end = now + lasting * settings["length"] / 1000
        for name, dropped in (("blackhole", blackhole), ("burst", now < self.burst_end), ("loss", lost < settings["loss"])):
            if dropped:
                counts[name] += 1
                return []
        at = now
        if settings["rate"]:
            at = max(now, self.free)
            if (at - now) * settings["rate"] > settings["queue"]:
                counts["queue"] += 1
                return []
            self.free = at = at + len(data) / settings["rate"]
        at += (settings["delay"] + settings["jitter"] * wait) / 1000
        if held < settings["reorder"]:
            counts["reordered"] += 1
            at += settings["hold"] / 1000
        if changed < settings["corrupt"]:
            counts["corrupted"] += 1
            position = int(bit * len(data) * 8)
            data = bytearray(data)
            data[position // 8] ^= 1 << position % 8
        copies = 1 + (twice < settings["duplicate"])
        counts["duplicated"] += copies - 1
        counts["sent"] += copies
        return [(at, data)] * copies


class Relay:
    def __init__(self, listen, server, settings):
        self.server, self.settings, self.blackhole = server, settings, False
        self.directions = {name: Direction(name, settings) for name in ("client", "server")}
        self.selector, self.backs, self.clients = selectors.DefaultSelector(), {}, 0
        self.waiting, self.order = [], itertools.count()
        self.front = self.open((listen, 0), None)

    def open(self, address, client):
        plain = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for option in (socket.SO_RCVBUF, socket.SO_SNDBUF):
            plain.setsockopt(socket.SOL_SOCKET, option, 1 << 22)
        plain.bind(address) if client is None else plain.connect(address)
        plain.setblocking(False)
        self.selector.register(plain, selectors.EVENT_READ, client)
        return plain

    def back(self, client):
        if client not in self.backs:
            self.clients += 1
            self.backs[client] = self.open(self.server, client)
        return self.backs[client]

    def rebind(self):
        """The old sockets stay open and unread, so the server gets no error, as behind a real NAT."""
        for client, old in list(self.backs.items()):
            self.selector.unregister(old)
            self.backs[client] = self.open(self.server, client)

    def read(self, plain, client):
        for _ in range(64):
            try:
                data, source = plain.recvfrom(65536)
            except BlockingIOError:
                return
            except OSError:
                continue
            name = "client" if client is None else "server"
            for at, copy in self.directions[name].copies(data, time.perf_counter(), self.blackhole):
                heapq.heappush(self.waiting, (at, next(self.order), name, client or source, copy))

    def send_due(self):
        while self.waiting and self.waiting[0][0] <= time.perf_counter():
            _, _, name, client, data = heapq.heappop(self.waiting)
            try:
                self.back(client).send(data) if name == "client" else self.front.sendto(data, client)
            except OSError:
                self.directions[name].counts["failed"] += 1

    def command(self, words):
        """Returns the answer to one command, or None at the end."""
        if words[0] == "quit":
            return None
        if words[0] == "blackhole":
            self.blackhole = words[1] == "on"
        elif words[0] == "rebind":
            self.rebind()
        elif words[0] == "set":
            name, _, value = words[1].partition("=")
            self.settings[name] = float(value)
        return self.report() if words[0] == "stats" else "ok"

    def report(self):
        return json.dumps({"clients": self.clients, **{name: item.counts for name, item in self.directions.items()}})

    def run(self, commands):
        while True:
            left = self.waiting[0][0] - time.perf_counter() if self.waiting else 0.05
            for key, _ in self.selector.select(min(max(left, 0), 0.05)):
                self.read(key.fileobj, key.data)
            self.send_due()
            while not commands.empty():
                answer = self.command(commands.get().split())
                if answer is None:
                    return
                print(answer, flush=True)


def follow(commands):
    for line in sys.stdin:
        commands.put(line)
    commands.put("quit")


def main():
    listen, server, port = sys.argv[1:4]
    settings = dict(DEFAULTS)
    for word in sys.argv[4:]:
        name, _, value = word.partition("=")
        assert name in settings, f"unknown setting {name}"
        settings[name] = float(value)
    if os.name == "nt":
        # Timers of one millisecond instead of fifteen, for this process only.
        ctypes.windll.winmm.timeBeginPeriod(1)
    relay, commands = Relay(listen, (server, int(port)), settings), queue.Queue()
    print("listening", relay.front.getsockname()[1], flush=True)
    threading.Thread(target=follow, args=(commands,), daemon=True).start()
    relay.run(commands)
    print(relay.report(), flush=True)


if __name__ == "__main__":
    main()
