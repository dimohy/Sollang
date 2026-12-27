"""The surroundings of one HTTP/3 client case, based on those of the QUIC client in ../quic-client/world.py."""
import re, time, urllib.parse
import hostile, world
from support import Program
from world import digest, identity

# What may be printed about one request, in this order.
ORDER = re.compile(r"(interim )*(reply )?((end (trailer )*)|(part )?cancelled )?")


class Reference(Program):
    """A program in WSL that needs options of its own."""

    def __init__(self, path, **extra):
        super().__init__(path, True)
        self.extra = extra


class Client(world.Client):
    """One run of the client program."""

    def said(self):
        """Its lines without the fields, which `fields` gives."""
        return [line for line in self.lines.items if not line.startswith("field ")]

    def fields(self, number, at=0):
        """The fields after the head with this index of request `number`, as (name, value) pairs of octets."""
        heads = -1
        found = []
        for line in self.lines.items:
            words = line.split(" ", 3)
            if words[0] in ("interim", "reply") and words[1] == str(number):
                heads += 1
            elif words[0] == "field" and words[1] == str(number) and heads == at:
                found.append((words[2], urllib.parse.unquote_to_bytes(words[3])))
        return found

    def value(self, number, name):
        """The value of a field of the response, None without it."""
        interim = sum(line.split(" ")[:2] == ["interim", str(number)] for line in self.lines.items)
        return next((value.decode("latin-1") for known, value in self.fields(number, interim) if known == name), None)

    def finish(self, *expected, timeout=30, order=(), optional=(), ignore=()):
        """Checks the end of the program and all of its lines without the fields. `expected` ends with the last line,
        and a tuple in it lists alternatives; lines of different requests can come in any order. `optional` lists lines
        that may be missing, `ignore` the first words of lines that do not matter, and `order` some lines that must
        come in this one."""
        assert self.lines.wait_end(timeout), f"the client did not end: {self.report()}"
        code = self.process.wait(10)
        self.errors.wait_end(10)
        lines, last = self.said(), expected[-1]
        missing, extra, optional = [(item,) if isinstance(item, str) else item for item in expected], [], list(optional)
        for line in lines:
            found = next((item for item in missing if line in item), None)
            if found:
                missing.remove(found)
            elif line in optional:
                optional.remove(line)
            elif line.split(" ")[0] not in ignore:
                extra.append(line)
        assert not missing and not extra and lines[-1:] == [last] and not self.errors.items, \
            f"exit code {code}, not printed: {missing[:6]}, not expected: {extra[:6]}, {self.report()}"
        assert code == (0 if last == "done" else 1), f"exit code {code}"
        self.check_order(lines)
        places = [lines.index(line) for line in order]
        assert places == sorted(places), f"the order of {order}: {self.report()}"
        return self.peak()

    def fail(self, reason):
        raise AssertionError(f"{reason}: {self.report()}")

    @staticmethod
    def check_order(lines):
        """The promises about the order of events for each request, and that `stopped` ends all of them."""
        kinds = {}
        for line in lines:
            words = line.split(" ")
            if words[0] in ("interim", "reply", "end", "trailer", "part", "cancelled"):
                kinds[words[1]] = kinds.get(words[1], "") + words[0] + " "
        for number, found in kinds.items():
            assert ORDER.fullmatch(found), f"the events of request {number}: {found}"
        stopped = next((at for at, line in enumerate(lines) if line.startswith("stopped ")), len(lines))
        late = [line for line in lines[stopped + 1:] if line.split(" ")[0] in ("stopped", "cancelled", "goaway", "interim")]
        assert not late, f"after the end of the connection: {late}"


class Stage(world.World):
    """One case. `identity` in the options names the certificate, the others are for the order of the cases."""

    def scripted(self, **options):
        """A server whose every octet the case chooses."""
        server = hostile.Server(self.identity, options.pop("listen", self.listen), **options)
        self.servers.append(server)
        return server

    def client(self, address, *steps, root=None, **options):
        """Starts the client program. `root` names another identity whose root it trusts."""
        options = {**getattr(self.program, "extra", {}), **options}
        client = Client(self.program, address, (identity(root) if root else self.identity).root, steps, options)
        self.clients.append(client)
        return client

    def connected(self, server, *steps, **options):
        """A client of a scripted server with a complete handshake."""
        client = self.client(server.address, *steps, **options)
        server.handshake()
        return client

    def play(self, *steps, server=None, **options):
        """A scripted server with these options and a client with a complete handshake."""
        scripted = self.scripted(**(server or {}))
        return scripted, self.connected(scripted, *steps, **options)

    def told(self, server, client, *words, timeout=10):
        """Serves the connection until the client has printed a line that begins with these words."""
        words = [str(word) for word in words]
        test = lambda line: line.split(" ")[:len(words)] == words
        server.until(lambda: any(map(test, list(client.lines.items))) or client.lines.ended, timeout)
        return client.wait(*words, timeout=1)


def end(number, content):
    """The line for a complete response."""
    return f"end {number} {digest(content)}"


def part(number, content):
    return f"part {number} {digest(content)}"


def over(cause, code):
    """The line for the end of the connection."""
    return f"stopped {cause} {code}"


def whole(number, content=b"", status=200):
    """The two lines for a complete response."""
    return f"reply {number} {status}", end(number, content)


class Stopwatch:
    """Seconds since its start, for limits with much room."""

    def __init__(self):
        self.began = time.monotonic()

    @property
    def seconds(self):
        return time.monotonic() - self.began
