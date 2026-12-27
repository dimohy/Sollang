# QUIC client against independent and scripted servers

`run.py` starts the client program for every case, lets it work with a server and checks what both sides report. The servers are aioquic, .NET (MsQuic), the server programs of `../quic-server` and `scripted.py`, a server that can send every octet wrong on purpose.

```
python run.py client.exe                        a Windows program
python run.py client                            a Linux program, started in WSL
python run.py client.exe --server server.exe    also works with this build of ../quic-server/server.slg; can be repeated
python run.py client.exe --only "key update"    cases whose name contains the text; --list shows all names
python run.py client.exe --without aioquic      leaves out the cases of a group, the word before the colon
python run.py client.exe --limited other.exe    also runs the cases of limits.py with a build of peer.slg that needs another library, see there
```

The exit code is 0 when every case passed. Each run also sends the client some hundred randomly damaged handshakes and frames; a failure names the seed, the round and the content.

The rest of this page is the contract of the client program, `peer.slg`. The program uses only the public interface of the library, so a case that fails shows a fault of the library or a missing function.

## Command line

`client name=value ...` with decimal values unless the table says something else. An unknown name or a wrong value is an error.

| name | default | meaning |
|---|---|---|
| `host` | 127.0.0.1 | IPv4 address of the server |
| `port` | required | UDP port of the server; 0 is no port, so the library has to refuse it |
| `six` | 0 | 1 takes the address `::1` instead of `host` |
| `local` | 0 | own UDP port, on all IPv4 addresses also with `six=1`; 0 leaves the choice to the system |
| `versions` | 12 | the digits name the offered versions, the preferred one first |
| `name` | peer.test | the host that the certificate has to name, also an IPv4 or IPv6 address; it does not decide where the client connects to |
| `now` | 0 | the time for the certificates in seconds since 1970 |
| `protocol` | 0 | application protocol: 0 `echo`, 1 `other` |
| `seconds` | 60 | time limit for the script |
| `budget` | 20000 | deadline of `connect` in milliseconds |
| `cancel` | 0 | 1 calls `connect` with a cancellation that was requested before |
| `window` | 1048576 | octets of all streams together that the server may send ahead of the program |
| `streamwindow` | 262144 | the same for each stream |
| `bidi` | 0 | bidirectional streams that the server may have open at the same time |
| `uni` | 16 | unidirectional streams that the server may have open at the same time |
| `idle` | 30000 | idle timeout in milliseconds |
| `handshake` | 10000 | time limit for the handshake in milliseconds |
| `update` | 0 | packets sent under one key before the client updates the keys; 0 leaves it to the limits of the cipher |
| `busy` | 0 | milliseconds that the program works after every event, without a call of the library |

The working directory holds `root.der`, the trusted root certificate, and `script.txt`.

## Script

One step per line, done in this order after the handshake. Streams are numbered from 1 in the order of the script. What arrives is read as soon as it is there, whatever the step is.

| line | what the client does |
|---|---|
| `request N LINE` | opens a bidirectional stream, sends `LINE` and LF, then `N` octets of the pattern of `../quic-server`, and ends its side |
| `post N` | opens a unidirectional stream and sends `N` octets of the pattern |
| `wait` | goes on when all streams have ended |
| `end` | goes on when the connection has ended |
| `run MS` | serves the connection for some milliseconds |
| `work MS` | calls nothing of the library for some milliseconds |
| `pause`, `resume` | reads nothing from any stream; reads again |
| `reset S CODE` | resets its side of stream `S` |
| `stop S CODE` | asks the server to stop on stream `S` |
| `deliver` | calls `deliver` and prints `delivered` or `undelivered` |
| `await` | asks for the event `Delivered`, waits for it and prints `delivered` |
| `keep 1`, `keep 0` | calls `setKeepAlive` |
| `stalled N` | calls `findStalled` once with the limit `N`, for which every byte is progress, and prints `stalled` with the QUIC IDs of the streams that it finds |
| `stalled -1` | the same with a negative limit |
| `readable S` | prints `readable true` or `readable false`, what `isReadable` says about stream `S` |
| `leave CODE` | calls `closeConnection` with this application error; the script goes on |
| `openable` | prints `openable B U`, the numbers of streams that it may open now |
| `late` | calls `next` with a deadline in the past and prints `late true` or `late false`, whether there was an event |
| `cancelled` | calls `next` with a requested cancellation and prints the name of the error |
| `again` | calls `next` after the end and prints `again ended CAUSE CODE` and `ended` |
| `close CODE` | ends the script; the connection is closed with this application error |

Without a `close` line the code is 0. The script ends early when the connection ends, unless there are steps after the one that has found the end. A stream that waits for the permission of the server is opened when it comes. On a bidirectional stream of the server the client answers `COUNT SHA256` and LF when the server has ended its side.

## Output

One line per event, written out at once.

| line | meaning |
|---|---|
| `connected VERSION` | the handshake is complete; `VERSION` is 1 or 2 |
| `stream S COUNT SHA256` | the server ended stream `S` after `COUNT` octets with this digest in hexadecimal |
| `stream S reset CODE` | the server reset stream `S` |
| `stream S stopped CODE` | the server asked to stop; the client resets its side with this code |
| `pushed COUNT SHA256` | a stream that the server opened has ended |
| `ended CAUSE CODE` | the connection is over |
| `done` | the script is done; the program ends with exit code 0 and nothing on the error output |
| `failed REASON` | the program could not start or go on; it ends with exit code 1. `REASON` is the name of an error of the library, or `arguments`, `root`, `script` and the like |

`CAUSE` is `peer-application` or `peer-transport` (the server sent CONNECTION_CLOSE of type 0x1d or 0x1c), `local-application`, `local-transport` (the client found an error), `peer-reset` (a stateless reset), `idle` or `handshake` (no server, or one that did not go on).

## Files

| file | purpose |
|---|---|
| `run.py` | the servers and what they are known to do differently |
| `servers.py` | the cases that every server program has to pass, directly and through the relay of `../quic-server` |
| `behaviour.py` | cases with the scripted server that follow the rules in unusual ways |
| `violations.py` | cases that break a rule of RFC 9000, 9001, 9368, 9369 or 8446 on purpose, with the error code that must follow, and damaged content |
| `limits.py` | cases for the number of packets under one key, which a usual build reaches only after eight million packets |
| `scripted.py`, `world.py` | the server in which every octet can be chosen, and the surroundings of one case |

The runner needs the same programs as `../quic-server` and takes the same variables for their places.
