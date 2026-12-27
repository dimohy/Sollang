"""What the programs with aioquic have in common: the command line, the output lines, the identity files, the
octets that they send, and the frame of the client programs."""
import asyncio, logging, struct, sys
import corrections
from aioquic.asyncio.client import connect
from aioquic.asyncio.protocol import QuicConnectionProtocol
from aioquic.quic.configuration import QuicConfiguration
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

# aioquic reports every protocol error of a client as a warning; exceptions still reach the error output.
logging.getLogger("quic").setLevel(logging.CRITICAL)


def say(*words):
    print(*words, flush=True)


def read_options(defaults):
    """The options of the command line; an unknown name or a wrong value ends the program."""
    options = dict(defaults)
    for word in sys.argv[1:]:
        name, _, value = word.partition("=")
        assert name in options, f"unknown option {name}"
        options[name] = int(value)
    return options


def read_identity(kind):
    """The key and the certificates in the working directory."""
    key, chain, data = open("key.bin", "rb").read(), [], open("chain.bin", "rb").read()
    while data:
        size = struct.unpack("<I", data[:4])[0]
        chain.append(x509.load_der_x509_certificate(data[4:4 + size]))
        data = data[4 + size:]
    if kind:
        return ed25519.Ed25519PrivateKey.from_private_bytes(key), chain
    return ec.derive_private_key(int.from_bytes(key, "big"), ec.SECP256R1()), chain


class Peer(QuicConnectionProtocol):
    """A connection of a client. A subclass sets `changed` after each event and `end` when it was the last one."""

    def __init__(self, *arguments, **others):
        super().__init__(*arguments, **others)
        self.changed, self.end = asyncio.Event(), None

    async def until(self, test):
        """Waits until the test holds. The end of the connection is an error."""
        while not test():
            assert self.end is None, f"the connection ended: {self.end}"
            self.changed.clear()
            await self.changed.wait()

    async def keep(self, milliseconds):
        """Sends PING frames for as long as the connection lives."""
        while milliseconds and self.end is None:
            await asyncio.sleep(milliseconds / 1000)
            self._quic.send_ping(0)
            self.transmit()


async def run_client(protocol, name, scenarios, code):
    """Runs the scenario of the command line: ADDRESS PORT ROOT SCENARIO [NUMBER ...] [name=value ...].

    versions     QUIC versions, separated by commas; the client starts with the first one
    id           octets of the client's connection IDs
    keep         milliseconds between PING frames; 0 sends none

    `protocol` is a subclass of `Peer` and `name` the application protocol. The client accepts only certificates
    for peer.test below the root, closes the connection with `code` and prints `ok` when everything was as
    expected. `connect` of the client opens another connection of the same kind."""
    address, port, root, scenario, *words = sys.argv[1:]
    options = {"versions": "1,0x6b3343cf", "id": "8", "keep": "0", **dict(word.split("=") for word in words if "=" in word)}
    numbers = [int(word) for word in words if "=" not in word]

    def another():
        configuration = QuicConfiguration(alpn_protocols=[name], server_name="peer.test", cafile=root, connection_id_length=int(options["id"]),
                                          supported_versions=[int(version, 0) for version in options["versions"].split(",")])
        return connect(address, int(port), configuration=configuration, create_protocol=protocol)

    async with another() as client:
        client.connect = another
        keeper = asyncio.create_task(client.keep(int(options["keep"])))
        await scenarios[scenario](client, *numbers)
        keeper.cancel()
        client.close(code)
    say("ok")


CYCLE = bytes((i * 7 + i // 251) % 256 for i in range(251 * 256))


def pattern(size, start=0):
    """The octets of the pattern from the position `start`."""
    start %= len(CYCLE)
    return (CYCLE * ((start + size) // len(CYCLE) + 1))[start:start + size]
