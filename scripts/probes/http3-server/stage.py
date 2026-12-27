"""The surroundings of one HTTP/3 case, based on those of the QUIC cases in ../quic-server/world.py."""
import h3
from support import pattern
from world import World


class Stage(World):
    """One case: a server and its wire clients. The server prints nothing about connections."""

    client_type = h3.Client

    def __init__(self, program, options):
        super().__init__(program, options)
        self.over = False

    def client(self, address=None, **options):
        client = super().client(address, **options)
        if self.program.dotnet:
            # Kestrel begins each shutdown with it. RFC 9114 5.2 gives this value to clients and 2^62 - 4 to servers.
            client.excused = (1 << 62) - 1
        return client

    def established(self, client):
        return client

    def ended(self, client, cause, code=0):
        pass

    def echo(self, client):
        """The connection must still answer requests."""
        answer = client.fetch("/bytes/300")
        assert (answer.status, answer.content) == (200, pattern(300)), "the answer of another request"

    def expect(self, client, *expected, kind="application"):
        super().expect(client, *expected, kind=kind)

    def refused(self, client, message, *codes, statuses=()):
        """The server must reset this response with one of the codes, or answer with one of the statuses. The
        connection has to go on."""
        client.until(lambda: message.incoming.reset is not None or message.ended())
        assert not client.closes, f"the connection ended with {client.closes[0]}"
        found = message.incoming.reset
        if found is None:
            assert message.status in statuses, f"the answer was {message.status}, expected {codes or statuses}"
        else:
            assert found in codes or message.status in statuses, f"the response was reset with {found:#x}, expected {[hex(code) for code in codes]}"
        self.echo(client)

    def quit(self):
        """Ends the server if the case has not done that."""
        if self.over:
            return
        # Clients that do not read any more would hold up the shutdown.
        for client in self.clients:
            client.leave(h3.NO_ERROR)
        client = self.connect()
        assert client.fetch("/shutdown").content == b"shutdown\n"
        self.closed(client)

    def closed(self, client, code=h3.NO_ERROR, timeout=10):
        """The server must close the connection with this code; checks what it sends until then."""
        client.until(lambda: client.closes, timeout)
        found = client.closes[0] if client.closes else None
        assert found and found[:2] == ("application", code), f"the end of the connection: {found}"
