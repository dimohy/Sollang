# QUIC server against independent clients

`run.py` starts the test server for every case, connects independent clients to it and checks what both sides report. The clients are aioquic, .NET (MsQuic), OpenSSL and `wire.py`, a client that can send every octet wrong on purpose.

```
python run.py server.exe                      a Windows program
python run.py server                          a Linux program, started in WSL
python run.py --reference aioquic             the same contract in Python with aioquic, in WSL
python run.py --reference msquic              the same contract in C# with System.Net.Quic
python run.py server.exe --only "key update"  cases whose name contains the text; --list shows all names
python run.py server.exe --without OpenSSL    leaves out the cases of a group, the word before the colon
```

The exit code is 0 when every case passed. The rest of this page is the contract of the server program, `server.slg`. The program uses only the public interface of the library, so a case that fails shows a fault of the library or a missing function.

## Command line

`server name=value ...` with decimal values. An unknown name or a wrong value is an error.

| name | default | meaning |
|---|---|---|
| `port` | required | UDP port |
| `any` | 0 | 0 listens on 127.0.0.1, 1 on all IPv4 addresses |
| `seconds` | 60 | time limit; then the program ends as after `quit` |
| `kind` | 0 | key type: 0 P-256, 1 Ed25519 |
| `window` | 1048576 | octets of all streams together that the client may send ahead of the program |
| `streamwindow` | 262144 | the same for each stream |
| `bidi` | 100 | bidirectional streams that the client may have open at the same time |
| `uni` | 100 | unidirectional streams that the client may have open at the same time |
| `idle` | 30000 | idle timeout in milliseconds |
| `update` | 0 | packets sent under one key before the server updates the keys; 0 leaves it to the limits of the cipher |
| `retry` | 0 | 1 answers every first Initial packet with a Retry packet |
| `busy` | 0 | milliseconds that the program works after every event, without a call of the library |
| `connections` | 256 | maximum concurrent connections on the Sollang server. A new client can retry while a closing connection still occupies a slot. |

The transport parameters announce these values unchanged. Versions 1 and 2 are accepted. The only application protocol is `echo`.

The working directory holds the identity:

* `key.bin`: 32 octets, the P-256 private key as a big-endian number or the Ed25519 seed.
* `chain.bin`: the certificates, leaf first, each one DER after its length as a 32-bit little-endian number.
* `secret.bin`, not always present: 32 octets from which the keys for stateless reset tokens and Retry tokens are derived. Two programs with the same secret give the same connection ID the same reset token. Without the file the program takes random octets.

## Output

One line per event, written out at once. `C` numbers the connections from 1 in the order in which their handshakes complete. Numbers are decimal. Lines with another first word are ignored.

| line | meaning |
|---|---|
| `listening PORT` | the socket is open |
| `connected C VERSION` | the handshake is complete; `VERSION` is 1 or 2 |
| `received C COUNT SHA256` | a unidirectional stream of the client ended after `COUNT` octets with this digest in hexadecimal |
| `closed C CAUSE CODE` | the connection ended |
| `done` | everything is closed; the program then ends with exit code 0 and nothing on the error output |
| `failed REASON` | the program could not start or go on; it ends with exit code 1 |

`CAUSE` is `peer-application` or `peer-transport` (the client sent CONNECTION_CLOSE of type 0x1d or 0x1c), `local-application` (the program closed), `local-transport` (the server found an error) or `idle` (`CODE` is 0). A connection that ends before its handshake is complete needs no line.

## Streams

A bidirectional stream of the client starts with one line in ASCII that says what to do: at most 63 octets and LF. The program reads it in pieces of at most 64 octets. The pattern is `(i * 7 + i / 251) mod 256` for the octet at index `i`.

| line | what the server does |
|---|---|
| `echo` | sends every following octet back and ends its side when the client has ended |
| `sink` | reads to the end and answers `COUNT SHA256` and LF, over the octets after the line |
| `send N` | sends `N` octets of the pattern and ends its side; what follows the line is read and dropped |
| `hold` | reads no more and never answers |
| `reset N CODE` | writes `N` octets of the pattern, then resets its side with `CODE` |
| `stop CODE` | asks the client to stop with `CODE` and answers `stopped` and LF |
| `open N M` | opens `N` unidirectional streams with `M` octets of the pattern each, waiting for credit where needed, then answers `opened N` and LF |
| `close CODE` | closes the connection with the application error `CODE` |
| `quit` | closes all connections with the application error 0 and ends the program |

For any other line, and for a stream that ends without LF, the server resets its side and asks the client to stop, both with code 1. When the client resets an `echo` or `sink` stream, or one whose line has not been read yet, the server resets its side with the same code. When the client asks the server to stop, the server resets its side with the code of the request. No stream may delay another one or another connection.

## Files

| file | purpose |
|---|---|
| `run.py` | the reference servers and what they are known to do differently |
| `clients.py` | cases with aioquic, .NET and OpenSSL, directly and through the relay |
| `protocol.py` | cases with `wire.py` that follow the rules |
| `hostile.py` | cases that break a rule of RFC 9000, 9001, 9368, 9369 or 8446 on purpose, with the error code that must follow |
| `wire.py`, `world.py` | the client in which every octet can be chosen, and the surroundings of one case |
| `client.py`, `peer.cs`, `libssl.py` | the scenarios of `clients.py` with aioquic, System.Net.Quic and the libssl of OpenSSL |
| `relay.py` | a UDP relay with seeded loss, bursts of losses, duplicates, reordering, corruption, delay, a rate limit, a black hole and a change of the client's address; it reports what it has done |
| `support.py` | certificates, processes and the parallel run, also used by `http3-server` |
| `forker.py`, `contract.py`, `corrections.py` | the start of programs with aioquic in WSL, what these programs share, and corrections of two errors in aioquic 1.3.0 |
| `reference.py`, `msquic.cs` | servers that follow this contract, to prove the clients |

## What the runner needs

Windows with Python and its package `cryptography`, the .NET 11 SDK, OpenSSL 4 with its libraries beside `openssl.exe`, and WSL with a Python environment that has aioquic 1.3.0. These variables name other places than the usual ones:

| variable | without it |
|---|---|
| `PEER_PYTHON` | the Python with aioquic is `artifacts/aioquic-venv-linux/bin/python` of the repository; a path in WSL |
| `PEER_WSL` | the distribution is `Ubuntu` |
| `PEER_OPENSSL` | `openssl` is looked up in the search path |

The runner makes a root, an intermediate and leaf certificates for `peer.test` for each run. Nothing is installed, and no certificate store and no firewall rule changes. Builds of the C# programs and temporary files are below `artifacts/active/http/peers` of the working copy; the files of a run are removed at its end.
