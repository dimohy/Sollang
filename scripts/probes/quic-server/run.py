"""Runs a QUIC server program that follows README.md against independent clients. `run.py --help` shows the options."""
import sys
sys.dont_write_bytecode = True
import support
import clients, hostile, protocol  # They register their cases.
from support import HERE, Program, main
from world import World

REFERENCES = {"aioquic": lambda: Program(HERE / "reference.py", True),
              "msquic": lambda: Program(support.dotnet(HERE / "msquic.cs"), False, dotnet=True)}

# What the references are known to do differently, so that these cases do not count against them. A server that
# is given on the command line has to pass every case.
DIFFERENCES = {
    "aioquic": {
        "its parser raises exceptions that reach the error output": ["handshake: 300 damaged ClientHellos"],
        "sometimes its parser raises an exception that reaches the error output": ["header: damaged Initial packets"],
        "sometimes it takes the rest of a datagram for a packet of another type, which raises an exception": [
            "header: impossible lengths in long headers"],
        "an exception stops the handshake without a close": [
            "hello: no common group", "hello: no supported_groups", "hello: no key_share", "hello: an X25519 share of 31 octets",
            "hello: an X25519 share of zeros", "hello: a P-256 share that is no point", "hello: a compressed P-256 share"],
        "it has no HelloRetryRequest": [
            "setup: HelloRetryRequest", "setup: HelloRetryRequest with Retry and version 2", "setup: a second hello without the demanded share"],
        "it closes with the alert handshake_failure": [
            "hello: no common application protocol", "hello: no list of application protocols",
            "hello: an empty list of application protocols", "hello: no signature_algorithms"],
        "it does not look for this error": [
            "frame: an ACK of a packet that was never sent", "frame: an ACK below packet zero", "frame: an ACK with a gap below packet zero",
            "frame: RESET_STREAM below the received data", "frame: STREAM with an end below the received data",
            "parameter: initial_max_streams_bidi above 2^60", "parameter: initial_max_streams_uni above 2^60", "parameter: a parameter twice",
            "handshake: octets after the ClientHello", "handshake: octets after the Finished message", "hello: a compression method",
            "hello: an extension twice", "identifier: NEW_CONNECTION_ID from a client without identifiers",
            "keys: a packet under new keys with a lower number than one under old keys", "limit: an identifier that is retired before it was sent"],
        "it closes with PROTOCOL_VIOLATION": ["frame: NEW_CONNECTION_ID that retires itself"],
        "it buffers up to 512 KiB of a hello": ["handshake: a ClientHello without end"],
        "it closes before it knows the connection ID of the client": ["header: reserved bits in Initial packets"],
        "sometimes the time that grows with the square of the number of gaps is too long": ["limit: gaps between all octets"],
        "it ignores packets after its close": ["close: a closed connection repeats its close and does nothing else"],
        "it reports the end of a connection only after the draining period": ["limit: ended connections keep nobody out"],
        "the reference has no limit on concurrent connections": ["limit: a client that comes together with the end of the others"],
        "it leaves out no packet numbers": ["limit: an acknowledgement of a packet number that the server has left out"],
        "it sends nothing that would wake up a writer of OpenSSL": ["OpenSSL: an upload to a busy server with a small window"],
        "it sends nothing while it waits for credit": ["time: data that waits for credit keeps a connection open"],
        "it asks an address only once": ["path: a lost PATH_CHALLENGE"],
        "it keeps the identifier that it has used for an address without an answer": ["limit: a retired identifier when the server has none left"],
        "it does not go back to the last valid address on its own": ["path: back to the last address that answered"],
        "it does not expand the datagram of a PATH_RESPONSE": ["path: PATH_CHALLENGE on the path in use"],
        "it sends PATH_RESPONSE on the path in use": [
            "path: a probe from another address does not move the connection", "path: probes from addresses that are given up, then a move"],
        "it sends shorter packets": ["setup: packets that a stateless reset can replace"],
        "sometimes it takes a late packet for a copy": [
            "path: probes over a slow address beside a busy one", "time: a packet that comes later than others is acknowledged"],
    },
    "msquic": {
        ".NET has no option for Retry, key updates of the server and Ed25519": [
            "aioquic: Retry", ".NET: Retry", "OpenSSL: Retry", "aioquic: version 2 with Retry", "retry: Retry in both versions",
            "retry: a token from another address", "retry: damaged tokens", "setup: HelloRetryRequest with Retry and version 2",
            "aioquic: key updates of the server", ".NET: key updates of the server", "OpenSSL: key updates of the server",
            "keys: key updates by the server", "keys: key updates by both sides",
            "aioquic: an Ed25519 certificate", "OpenSSL: an Ed25519 certificate", "setup: a certificate with an Ed25519 key"],
        ".NET has no option for a busy program": [
            "OpenSSL: an upload to a busy server with a small window", "limit: a client that comes together with the end of the others"],
        ".NET gives nobody the data of a connection that the client has closed": ["close: a busy server and a client that closes after its data"],
        ".NET does not tell the version": [
            "version: version 2", "aioquic: version 2 and its key updates", "aioquic: version negotiation"],
        "it closes with FRAME_ENCODING_ERROR": [
            "frame: frames that Handshake packets must not carry", "frame: frames that Initial packets must not carry",
            "frame: an ACK of a packet that was never sent", "close: an application close in the handshake"],
        "it closes with PROTOCOL_VIOLATION": [
            "frame: RESET_STREAM for a stream that the server did not open", "frame: STOP_SENDING for a stream that the server did not open",
            "frame: STREAM for a stream that the server did not open", "frame: MAX_STREAM_DATA for a stream that the server did not open"],
        "it closes with FINAL_SIZE_ERROR": ["frame: RESET_STREAM beyond the credit"],
        "it closes with STREAM_LIMIT_ERROR": ["frame: MAX_STREAMS above 2^60", "frame: MAX_STREAMS above 2^60 for one direction"],
        "it ignores such frames and packets": [
            "frame: every frame cut short", "frame: an unknown frame type", "frame: RESET_STREAM twice with two sizes",
            "frame: NEW_TOKEN from a client", "frame: CRYPTO beyond the largest offset", "frame: STREAM without data beyond the credit",
            "frame: STREAM with an end below the received data", "frame: STREAMS_BLOCKED above 2^60", "frame: NEW_CONNECTION_ID above the limit",
            "frame: RETIRE_CONNECTION_ID for an unknown number", "frame: RETIRE_CONNECTION_ID for the largest number",
            "frame: a TLS message that only servers send", "frame: a TLS KeyUpdate message", "header: packets without frames",
            "identifier: NEW_CONNECTION_ID from a client without identifiers", "handshake: a second ClientHello",
            "handshake: octets after the ClientHello", "hello: a compression method", "hello: no supported_groups"],
        "it answers a retired connection ID with a stateless reset": [
            "frame: RETIRE_CONNECTION_ID for the identifier in use", "limit: connection identifiers that are retired without end",
            "limit: an identifier that is retired before it was sent"],
        "it takes credit from what .NET has read, before it announces it": [
            "limit: the last permitted octet of a stream and the next one", "limit: the last permitted octet of a connection and the next one",
            "limit: the credit counts final sizes"],
        "Windows chooses other TLS alerts": [
            "hello: an empty list of application protocols", "hello: no list of application protocols", "hello: no usable signature algorithm",
            "hello: no common group", "hello: no common cipher suite", "hello: only TLS 1.2", "hello: no signature_algorithms",
            "hello: no transport parameters", "hello: an extension twice", "hello: two shares for one group", "hello: a cut extension",
            "handshake: another message than a ClientHello", "handshake: a Finished message of another size",
            "handshake: other messages instead of Finished"],
        "Windows asks for the group of X25519 again": ["hello: no key_share"],
        "it sends shorter packets": ["setup: packets that a stateless reset can replace"],
        "it answers all probes but one": ["path: probes over a slow address beside a busy one"],
        "it stops when the client moves again soon": ["path: many moves in a short time"],
        "it names no packet below one that an acknowledged ACK frame named": ["time: a packet that comes later than others is acknowledged"],
        "it closes with the alert handshake_failure for transport parameters": [
            "parameter: original_destination_connection_id", "parameter: stateless_reset_token", "parameter: preferred_address",
            "parameter: retry_source_connection_id", "parameter: max_udp_payload_size 1199", "parameter: ack_delay_exponent 21",
            "parameter: max_ack_delay 16384", "parameter: active_connection_id_limit 1", "parameter: initial_max_streams_bidi above 2^60",
            "parameter: initial_max_streams_uni above 2^60", "parameter: disable_active_migration with a value",
            "parameter: an integer with fewer octets", "parameter: an integer without octets", "parameter: a parameter twice",
            "parameter: a cut list", "parameter: the outermost permitted values"],
        "it does not look for this error": [
            "keys: a packet under new keys with a lower number than one under old keys",
            "parameter: an integer with more octets", "parameter: version information with another chosen version",
            "parameter: version information with version zero", "parameter: version information without the chosen version",
            "parameter: version information of seven octets"],
        "sometimes it changes its connection ID after the first answer to a hello in several datagrams": [
            "setup: a ClientHello in many pieces and out of order", "setup: a ClientHello of 5,000 octets"],
        "it exceeds three times the received octets by a datagram": ["setup: a large certificate chain and the limit before address validation"],
        "it does not expand the datagram of a PATH_RESPONSE": ["path: PATH_CHALLENGE on the path in use"],
        "it answers only the last PATH_CHALLENGE of a packet": ["path: two PATH_CHALLENGE frames in one packet"],
        "it asks an address only once": ["path: a lost PATH_CHALLENGE"],
        "it keeps the identifier that it has used for an address without an answer": ["limit: a retired identifier when the server has none left"],
        "it answers nobody after probes from many addresses": ["path: probes from many addresses"],
        "sometimes it leaves out no packet number": ["limit: an acknowledgement of a packet number that the server has left out"],
        "it sends PATH_RESPONSE on the path in use": [
            "path: a probe from another address does not move the connection", "path: probes from addresses that are given up, then a move"],
        ".NET cannot set the key of stateless resets": ["reset: packets for a connection that a restarted server does not know"],
        "it drops Initial packets with a token that it does not know": ["retry: an unknown token without Retry"],
        "it answers STOP_SENDING with the code 0": ["stream: resets and stops in both directions", "aioquic: resets and stops"],
    },
}

if __name__ == "__main__":
    main(World, REFERENCES, DIFFERENCES, __doc__)
