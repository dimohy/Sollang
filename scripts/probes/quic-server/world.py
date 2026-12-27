"""The surroundings of one QUIC case: the server, its wire clients and the checks at the end."""
import contextlib, os
import support, wire


# The time in milliseconds after which quiet connections of a hostile case end. A server with memory checks needs
# more than the usual 30 seconds for hundreds of handshakes.
QUIET = 300_000


def codes(values):
    return " or ".join("no close" if value is None else hex(value) for value in values)


class World:
    """One case: a server with the options of the case. `hostile` adds a second connection that must work before
    and after the case, `cost` and `linux` are for the order of the cases. Every case ends with a new connection
    that ends the server."""

    client_type = wire.Client

    def __init__(self, program, options):
        options = {name: value for name, value in options.items() if name not in ("cost", "linux")}
        name = options.pop("identity", "p256")
        self.identity = support.identity("direct" if program.dotnet and name == "p256" else name)
        self.hostile = options.pop("hostile", False)
        if self.hostile:
            options = {"idle": QUIET, "seconds": QUIET // 1000, **options}
        self.program, self.options, self.clients, self.count = program, options, [], 0
        self.server = support.Server(program, self.identity, options)

    def run(self, action):
        try:
            neighbour = self.connect(change={wire.IDLE: QUIET}) if self.hostile else None
            action(self)
            if neighbour:
                self.echo(neighbour)
            self.quit()
            return self.server.finish()
        finally:
            self.server.stop()
            for client in self.clients:
                client.socket.close()

    def restart(self):
        """Ends the server without a farewell and starts another one with the same port, secret and identity."""
        self.server.stop()
        self.count = 0
        self.server = support.Server(self.program, self.identity, self.options, self.server.folder, self.server.port)

    def client(self, address=None, **options):
        """A client that has sent nothing yet."""
        client = self.client_type(address or self.server.address, chain=self.identity.chain, **options)
        client.index = None
        self.clients.append(client)
        return client

    def connect(self, **options):
        return self.established(self.client(**options).handshake())

    @contextlib.contextmanager
    def route(self, linux, faults=None):
        """The address under which a client program finds the server, and the relay on the way. There is one for
        faults, and for clients in WSL when the server listens on this side only."""
        if faults is None and (self.program.linux or not linux):
            yield self.server.address, None
            return
        with support.Relay(self.server.address, linux, **(faults or {})) as relay:
            yield relay.address, relay

    def established(self, client):
        """Finds the number that the server gave to a connection whose handshake is complete. Handshakes that
        end at the same time need another way."""
        self.count += 1
        client.index = self.count
        assert self.server.wait("connected", client.index) == ["1" if client.version == wire.V1 else "2"], "the version that the server printed"
        return client

    def echo(self, client):
        data = os.urandom(20).hex().encode()
        assert client.request(b"echo\n" + data) == data, "the echo differs"

    def expect(self, client, *expected, kind="transport"):
        """Checks how the server answers what the client has sent: with a CONNECTION_CLOSE that has one of the
        codes. None among them allows the connection to go on, which an echo then proves, or a handshake that has
        become impossible to stand still."""
        client.wait(lambda: client.closes or None in expected and client.confirmed)
        if not client.closes and client.confirmed:
            client.wait(lambda: client.closes, 0.3)
        if client.confirmed and client.index is None:
            self.established(client)
        if client.closes:
            found = client.closes[0]
            assert found.kind == kind and found.code in expected, \
                f"closed with {found.kind} {found.code:#x} {found.reason.decode(errors='replace')!r}, expected {codes(expected)}"
            if client.confirmed:
                self.ended(client, f"local-{kind}", found.code)
        else:
            assert None in expected, f"the server did not close, expected {codes(expected)}"
            if client.confirmed:
                self.echo(client)

    def ended(self, client, cause, code=0):
        """Checks the line that the server prints for the end of a connection."""
        found = self.server.wait("closed", client.index)
        expected = ["transport", "unknown"] if self.program.dotnet and "transport" in cause else [cause, str(code)]
        assert found == expected, f"the server printed {' '.join(found)!r} for the end, expected {cause} {code}"

    def quit(self):
        client = self.connect()
        client.write_stream(client.open_stream(), b"quit\n", True)
        found = client.closed(10)
        assert found and found[:2] == ("application", 0), f"the answer to quit: {found}"
