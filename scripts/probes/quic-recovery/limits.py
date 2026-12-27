"""The cases of limits.slg on the independent model.

    python limits.py > limits.stdout.txt      the expected output of limits.slg
"""
import sys

from model import ACK, NEVER, Model

DATAGRAM = 1200
HOUR = 3600000000


class Connection:
    def __init__(self, peer_delay=25000, settings=(DATAGRAM, 3, 25000), peer_exponent=3):
        self.model = Model(*settings)
        self.model.confirmed = True
        self.model.peer_exponent = peer_exponent
        self.model.peer_delay = peer_delay
        self.now = 1000000
        self.acknowledged, self.lost = [], []

    def end(self):
        return self.model.spaces[2].next_number

    def send(self, count, size=DATAGRAM, contents=1):
        """Packets whose contents name their number."""
        for _ in range(count):
            number = self.model.take_number(2)
            carried = [(1, 0, number, number + 1, 0)] * contents
            self.model.on_sent(2, number, size, True, carried, self.now)

    def send_plain(self, space):
        """A packet without ack-eliciting frames."""
        number = self.model.take_number(space)
        self.model.on_sent(space, number, 50, False, [], self.now)
        return number

    def send_in(self, space):
        """A full datagram in any space."""
        number = self.model.take_number(space)
        self.model.on_sent(space, number, DATAGRAM, True, [(1, 0, number, number + 1, 0)], self.now)

    def acknowledge(self, *ranges, space=2, delay=0):
        return self.model.on_ack(space, ranges, delay, self.now, self.acknowledged, self.lost)

    def acknowledge_last(self):
        return self.acknowledge((self.end() - 1, self.end()))

    def expire(self):
        """Handles what is due and returns how many probes that asked for. After
        four calls only an acknowledgement may be left."""
        probes = 0
        for _ in range(4):
            if self.model.deadline(True) > self.now:
                break
            probes += self.model.on_deadline(self.now, self.lost) is not None
        return probes

    # The same at a time in milliseconds after the start

    def move(self, milliseconds):
        self.now = 1000000 + 1000 * milliseconds

    def send_at(self, milliseconds, count):
        self.move(milliseconds)
        self.send(count)

    def acknowledge_at(self, milliseconds, number):
        self.move(milliseconds)
        self.acknowledge((number, number + 1))

    def receive(self, *numbers):
        for number in numbers:
            self.model.on_received(2, number, True, self.now)

    def news(self, *numbers):
        return " ".join(f"{n}={'new' if self.model.is_new(2, n) else 'known'}" for n in numbers)

    def frame(self, limit):
        output = bytearray()
        self.model.append_ack(2, self.now, output, limit, [])
        return output

    def lengths(self, *numbers):
        return " ".join(str(self.model.number_length(2, n)) for n in numbers)

    def show(self, title):
        def summary(contents):
            return f"{len(contents)}/{sum(c[2] for c in contents)}"
        model = self.model
        due = model.deadline(True)
        due = "never" if due == NEVER else max(0, due - self.now)
        print(f"{title}: acknowledged={summary(self.acknowledged)} lost={summary(self.lost)} "
              f"flight={model.in_flight} window={model.cwnd} rtt={model.srtt} "
              f"probes={model.pto_count} allowance={model.allowance(self.now)} due={due}")


def fill():
    connection = Connection()
    for _ in range(1000):
        connection.send(10)
        connection.now += 1000
    return connection


def many_in_flight():
    connection = fill()
    connection.show("10000 packets in flight")
    for step in range(1, 21):
        end = min(10000, 512 * step)
        connection.acknowledge(*[(end - 1 - 2 * i, end - 2 * i) for i in range(256)])
    connection.show("every second one in frames of 256 ranges")
    connection.now += 2000000
    connection.expire()
    connection.show("the last one after the loss timer")

    connection = fill()
    connection.acknowledge((0, 10000))
    connection.show("all of them in one range")

    connection = fill()
    connection.acknowledge_last()
    connection.show("only the last one")
    connection.acknowledge((0, 10000))
    connection.show("all but the last one too late")


def full_memory():
    for title, count, size, contents in (("65535 packets in flight", 65535, 40, 1),
                                         ("2621 packets with 100 contents", 2621, 40, 100)):
        connection = Connection()
        for _ in range(9):
            connection.send(connection.model.allowance(connection.now) // DATAGRAM)
            connection.now += 1000
            connection.acknowledge((0, connection.end()))
            connection.now += 1000
        connection.send(count, size, contents)
        connection.now += 1000
        print(f"{title}:", connection.model.allowance(connection.now))
        connection.send(1, size, contents)
        print("one more:", connection.model.allowance(connection.now))
        connection.acknowledge((0, connection.end()))
        connection.now += 1000
        print("none:", connection.model.allowance(connection.now))


def lost_contents():
    """What lost packets carried does not count for ever. A packet that only
    acknowledges is still open, but nothing is in flight and no timer would run."""
    connection = Connection()
    connection.send(88, 100, 3000)
    print("88 packets with 3000 contents:", connection.model.allowance(connection.now))
    connection.send(1)
    plain = connection.send_plain(2)
    connection.now += 1000
    connection.acknowledge((plain - 1, plain))
    connection.now += 1000000
    connection.expire()
    connection.show("all of them lost")


def probe_memory():
    """Probes need memory beyond the allowance, but not without end: first they have
    nothing to repeat any more, and beyond 1,024 packets no probe is asked for.
    The timer goes on, and the first answer makes room. Each step shows the number
    of probes and of the contents that one packet can repeat."""
    for title, count, contents in (("probes after 66558 packets", 66558, 1),
                                   ("probes after 5241 packets with 100 contents", 5241, 100)):
        connection = Connection()
        connection.send(count, 40, contents)
        steps = []
        for _ in range(5):
            connection.now = connection.model.deadline(True)
            probes, oldest = connection.expire(), []
            connection.model.unacknowledged(2, 1, oldest)
            steps.append(f"{probes}/{len(oldest)}")
            connection.send(probes, 40, len(oldest))
        print(f"{title}:", *steps)
        connection.show("before an answer")
        connection.acknowledge_last()
        connection.show("an answer")


def largest_window():
    """The window grows up to 1 GiB. A round trip takes a millisecond, so each
    round sends a whole window."""
    connection = Connection(settings=(65527, 3, 25000))
    for index in range(16):
        allowance = connection.model.allowance(connection.now)
        if index % 5 == 0:
            print(f"round {index}: {allowance}")
        connection.send(allowance // 65527, 65527)
        connection.now += 1000
        connection.acknowledge((0, connection.end()))
    connection.show("the largest window")


def extreme_settings():
    """Settings and transport parameters outside of their limits count as the
    limits."""
    for title, settings in (("settings above the limits", (65527, 20, 16383000)),
                            ("settings below the limits", (1200, 0, 0)),
                            ("datagrams of 1500 bytes", (1500, 20, 1500))):
        connection = Connection(settings[2], settings, settings[1])
        connection.receive(0)
        connection.show(title)
        connection.now += 16381000
        print("a frame after 16381 ms:", *connection.frame(100))
        connection.send(1)
        connection.show("one packet")
        connection.now += 1000
        connection.acknowledge_last()
        connection.send(1)
        connection.now += 5000000
        connection.acknowledge((1, 2), delay=1)
        connection.show("an answer after 5 s, held back for one unit of its delay")
        connection.now = NEVER - 1
        print("a frame at the end of time:", *connection.frame(100))


def late_caller():
    """The later the caller can be, the earlier an ACK frame is due and the more may
    leave at once. Times below the granularity and above a second count as these."""
    for lateness in (0, 2001, 10000, 24999, 25000, 1000000, NEVER):
        connection = Connection()
        connection.model.lateness = min(max(lateness, 2000), 1000000)
        for _ in range(4):
            start = connection.end()
            connection.send(connection.model.allowance(connection.now) // DATAGRAM)
            connection.now += 50000
            connection.acknowledge((start, connection.end()))
        connection.receive(0)
        connection.show(f"a caller {lateness} us late")


def longest_delay():
    """An impossible ACK Delay counts as the longest one that the peer announced.
    Eight microseconds for each unit of it would be 2^64 + 1,000."""
    connection = Connection()
    connection.send(1)
    connection.acknowledge_at(40, 0)
    connection.send(1)
    connection.move(180)
    connection.acknowledge((1, 2), delay=2**61 + 125)
    connection.show("an answer with an impossible delay")


def only_acknowledgements():
    """The ACK frames name number 7, although nothing was received."""
    connection = Connection()
    model = connection.model
    for _ in range(100000):
        model.on_sent(2, model.take_number(2), 50, False, [(ACK, 0, 7, 8, 0)], connection.now)
    connection.show("100000 packets that only acknowledge")
    print("one of the first:", connection.acknowledge((5, 6)))
    print("the last:", connection.acknowledge_last())
    connection.show("acknowledged")
    print("nothing received:", connection.news(0, 7))


def replaced_packets():
    """Beyond 1,024 packets that only acknowledge, each one takes the place of the
    one before it, but never that of an ack-eliciting one. The acknowledgement of a
    packet that is still known ends the ranges below number 4; that of a replaced
    one only counts for the largest acknowledged number."""
    def send_acks(count):
        for _ in range(count):
            model.on_sent(2, model.take_number(2), 50, False, [(ACK, 0, 4, 5, 0)], connection.now)

    for arrived in (2045, 2046, 3024, 3025):
        connection = Connection()
        model = connection.model
        connection.receive(0, 2, 4)
        send_acks(1024)
        connection.send(1)
        send_acks(1)
        connection.acknowledge((1024, 1025))
        if arrived == 2045:
            connection.show("an answer behind 1024 packets that only acknowledge")
        send_acks(2000)
        connection.acknowledge((arrived, arrived + 1))
        print(f"acknowledged up to {model.spaces[2].largest_acked + 1}:", connection.news(3))


def received_ranges():
    connection = Connection()
    for index in range(50):
        connection.receive(2 * index)
        connection.now += 1000
    print("50 ranges received:", connection.news(0, 35, 36, 37, 97, 98, 99))
    lengths = [len(connection.frame(limit)) for limit in (1000, 69, 68, 9, 8, 7, 6)]
    print("frame lengths:", *lengths)
    connection.receive(99, 101, 100)
    print("a frame of 20 bytes:", *connection.frame(20))

    connection = Connection()
    connection.receive(*range(10, 74, 2))
    print("32 ranges received:", connection.news(9, 10, 11, 72, 73))
    connection.receive(11)
    print("31 ranges received:", connection.news(8, 9, 10, 11, 12))


def never_sent():
    connection = Connection()
    connection.send(10)
    connection.model.take_number(2)
    connection.model.take_number(2)
    connection.send(2)
    connection.now += 50000
    codes = [connection.acknowledge(*ranges) for ranges in (
        [(14, 15)], [(13, 2**64 - 1)], [(9, 13)], [(0, 14)], [(11, 12)],
        [(12, 14), (10, 11)], [(2**64 - 2, 2**64 - 1), (0, 5)])]
    print("numbers that were never sent:", *codes)
    connection.show("nothing changed")
    print("empty, reversed and no ranges:", connection.acknowledge((5, 5)),
          connection.acknowledge((7, 3)), connection.acknowledge())
    connection.show("nothing changed")
    print("the numbers that were sent:", connection.acknowledge((12, 14), (0, 10)))
    connection.show("acknowledged")
    unused = connection.model.take_number(2)
    print(f"number {unused}, which was only taken:", connection.acknowledge((unused, unused + 1)))
    connection.model.on_sent(2, 13, DATAGRAM, True, [(1, 0, 13, 14, 0)], connection.now)
    connection.show("number 13 once more")
    connection.send(1, -1, 0)
    connection.show("a packet with a negative size")

    # The packet threshold counts packets, and numbers that were never sent are
    # none: the first packet is lost when the third one after it arrives. The
    # second packet waits for the loss timer.
    connection = Connection()
    connection.send(2)
    missing = [connection.model.take_number(2) for _ in range(2)]
    connection.send(2)
    connection.acknowledge_at(40, missing[1] + 1)
    connection.show(f"numbers {missing[0]} and {missing[1]} are missing")
    connection.acknowledge_last()
    connection.show("the third packet after the first one")

    connection = Connection()
    for _ in range(40):
        connection.model.take_number(2)
        connection.send(1)
    print("40 skipped numbers:", *[connection.acknowledge((n, n + 1)) for n in (0, 14, 16, 78)])


def largest_numbers():
    connection = Connection()
    model = connection.model
    connection.receive(2**62, 2**64 - 1)
    print("received beyond the largest number:", connection.news(2**62 - 1, 2**62, 2**64 - 1))
    print("expected:", model.expected(2))
    connection.receive(3, 2**62 - 1)
    connection.now += 800
    print("received the largest number:", connection.news(2**62 - 1, 2**62 - 2))
    print("expected:", model.expected(2))
    print("a frame of 22 bytes:", *connection.frame(100))
    connection.send(1)
    model.on_sent(2, 2**62 - 4, DATAGRAM, True, [(1, 0, 1, 2, 0)], connection.now)
    print("lengths:", connection.lengths(2**62 - 3, 2**64 - 1))
    print("sent near the largest number:", connection.acknowledge((2**62 - 4, 2**62 - 3)))
    print("acknowledged up to:", model.spaces[2].largest_acked + 1)
    print("lengths:", connection.lengths(0, 2**62 - 4, 2**62 - 3, 2**64 - 1))
    for _ in range(3):
        number = model.take_number(2)
        print(f"took {number}: exhausted={str(connection.end() >= 2**62 - 1).lower()}")
    model.on_sent(2, 2**62, DATAGRAM, True, [], connection.now)
    connection.show("sent beyond the largest number")


def number_lengths():
    connection = Connection()
    print("lengths without an acknowledgement:",
          connection.lengths(0, 126, 127, 32766, 32767, 8388606, 8388607))
    # The examples of RFC 9000 A.2
    connection.model.on_sent(2, 0xabe8b3, DATAGRAM, True, [], connection.now)
    connection.acknowledge((0xabe8b3, 0xabe8b4))
    print("lengths in RFC 9000 A.2:", connection.lengths(0xac5c02, 0xace8fe))


def clock():
    connection = Connection()
    for index in range(40):
        while connection.model.allowance(connection.now) >= DATAGRAM:
            connection.send(1)
        connection.acknowledge((0, connection.end()))
        connection.expire()
        if index == 9:
            connection.show("the clock stands still")
        if index >= 9 and index % 5 == 0:
            connection.now += 1000
    connection.show("the clock moved six times")

    # A monotonic clock never does this; it must not stop the program either.
    connection = Connection()
    connection.send(4)
    connection.receive(0)
    connection.now -= 500000
    print("half a second earlier:", *connection.frame(100))
    connection.acknowledge_last()
    connection.expire()
    connection.show("acknowledged before it was sent")
    connection.send(1)
    connection.now += 1000
    connection.acknowledge_last()
    connection.show("1 ms later")
    connection.now += 499000
    connection.expire()
    connection.show("where the clock was")

    connection = Connection()
    connection.send(10)
    connection.now += HOUR
    print("an hour later:", connection.expire())
    connection.show("probe")
    connection.acknowledge_last()
    connection.show("acknowledged after an hour")
    connection.now += HOUR
    print("another hour later:", connection.expire())
    connection.show("lost")
    for _ in range(3):
        connection.send(1)
        connection.now += 40000
        connection.acknowledge_last()
    connection.show("after three short round trips")

    connection = Connection()
    connection.now = 2**64 - 40000000
    connection.send(1)
    print("probes until the end of time:", *waits(connection, 40))


def waits(connection, count):
    """The times between probe timeouts without an answer."""
    result = []
    while len(result) < count and connection.model.deadline(True) < NEVER:
        due = connection.model.deadline(True)
        result.append(due - connection.now)
        connection.now = due
        connection.expire()
    return result


def backoff():
    connection = Connection()
    connection.send(1)
    print("probes without an answer:", *waits(connection, 34))
    connection.acknowledge_last()
    connection.show("an answer after all")


def persistent(title, last, acknowledged=None):
    """The example of RFC 9002 7.6.3, except that the first round-trip time is
    known before packet #2 leaves, as 7.6.2 demands. Persistent congestion takes
    more than 6 seconds."""
    connection = Connection(1500000)
    connection.send_at(0, 1)
    connection.acknowledge_at(200, 0)
    for second in range(1, 7):
        connection.send_at(1000 * second, 1)
    if acknowledged is not None:
        connection.acknowledge_at(6200, acknowledged)
    connection.send_at(last, 1)
    connection.send_at(12000, 1)
    connection.acknowledge_at(12200, 8)
    connection.show(title)


def persistent_congestion():
    persistent("7 seconds between lost packets", 8000)
    persistent("6 seconds", 7000)
    persistent("6 seconds and 1 ms", 7001)
    persistent("7 seconds with an arrival between them", 8000, 4)

    connection = Connection(1500000)
    for second in range(1, 9):
        connection.send_at(1000 * second, 1)
    connection.send_at(12000, 1)
    connection.acknowledge_at(12200, 8)
    connection.show("7 seconds before the first round-trip time")

    # Packets that were sent until the loss was seen belong to the recovery period.
    # Those sent a microsecond later let the window grow.
    connection = Connection()
    connection.send(10)
    connection.acknowledge_at(100, 3)
    connection.acknowledge((1, 10))
    connection.send(5)
    connection.now += 1
    connection.send(5)
    connection.move(200)
    connection.acknowledge((10, 15))
    connection.show("sent when the loss was seen")
    connection.acknowledge((15, 20))
    connection.show("sent a microsecond later")

    late_arrival("7 seconds, the last one by time", 1, False)
    late_arrival("the first one was only late", 1, True)
    late_arrival("one of the first two was only late", 2, True)


def late_arrival(title, count, is_late):
    """The first `count` packets count as lost when the last one arrives, and those
    before it at their deadline. After a late acknowledgement in between, only
    packets that are lost later can show persistent congestion."""
    connection = Connection(750000)
    connection.send_at(0, 1)
    connection.acknowledge_at(500, 0)
    connection.send_at(1000, count)
    connection.send_at(8200, 3)
    connection.acknowledge_at(8700, count + 3)
    if is_late:
        connection.acknowledge_at(8750, 1)
    connection.move(8763)
    connection.expire()
    connection.show(title)


def show_probes(title, connection, count):
    """The spaces of the next probes. Each probe sends one packet."""
    spaces = []
    for _ in range(count):
        connection.now = connection.model.deadline(True)
        space = connection.model.on_deadline(connection.now, [])
        spaces.append(-1 if space is None else space)
        if space is not None:
            connection.send_in(space)
    print(f"{title}:", *spaces)


def lost_hello():
    """Two Initial packets with the ServerHello are lost while Handshake packets
    fill the window. The peer cannot read those without the ServerHello, so the
    Initial space needs probes as well. The arrival of three of them does not end
    that, because the rest of the ServerHello may still wait."""
    connection = Connection()
    for space in (0, 0, 1, 1, 1, 1, 1, 1, 1, 1):
        connection.send_in(space)
    connection.now += 400000
    plain = connection.send_plain(0)
    connection.now += 40000
    connection.acknowledge((plain, plain + 1), space=0)
    connection.show("ServerHello lost, window full")
    show_probes("spaces of the probes", connection, 6)
    connection.now += 40000
    connection.acknowledge((plain + 1, plain + 4), space=0)
    connection.show("the Initial probes arrived")
    show_probes("spaces of the probes", connection, 6)
    connection.model.discard(0)
    show_probes("without the Initial space", connection, 3)


def tied_probes():
    """Probe timeouts that end together serve the lower space first."""
    connection = Connection(0)
    for space in range(3):
        connection.send_in(space)
    show_probes("three spaces at the same time", connection, 6)


def discarded_losses():
    """A space ends while two packets behind an acknowledged one wait for the loss
    timer. Neither the timer nor their bytes stay, and ending it again changes
    nothing."""
    connection = Connection()
    for _ in range(3):
        connection.send_in(0)
    connection.now += 1000
    connection.acknowledge((2, 3), space=0)
    connection.show("two packets wait for the loss timer")
    connection.model.discard(0)
    connection.show("their space ended")
    connection.send_in(1)
    show_probes("spaces of the probes", connection, 2)
    connection.model.discard(0)
    connection.show("it ended again")


def discard():
    connection = Connection()
    model = connection.model
    for space in range(3):
        for _ in range(2):
            number = model.take_number(space)
            model.on_sent(space, number, 1000, True, [(16, 0, number, number + 1, 0)], connection.now)
            model.on_received(space, number, True, connection.now)
    connection.now += 5000000
    connection.expire()
    connection.show("three spaces")
    for space in range(2):
        model.discard(space)
        model.on_received(space, 7, True, connection.now)
        model.on_sent(space, 7, 1000, True, [], connection.now)
        output = bytearray()
        flags = [model.is_new(space, 7), model.must_ack(space, connection.now),
                 model.can_ack(space), model.append_ack(space, connection.now, output, 100, [])]
        print(f"space {space} is gone:", model.on_ack(space, [(0, 1)], 0, connection.now, [], []),
              *[str(flag).lower() for flag in flags], len(output))
        connection.show("the others")


def main():
    sys.stdout.reconfigure(newline="\n")
    many_in_flight()
    full_memory()
    lost_contents()
    probe_memory()
    largest_window()
    extreme_settings()
    late_caller()
    longest_delay()
    only_acknowledgements()
    replaced_packets()
    received_ranges()
    never_sent()
    largest_numbers()
    number_lengths()
    clock()
    backoff()
    persistent_congestion()
    lost_hello()
    tied_probes()
    discarded_losses()
    discard()


if __name__ == "__main__":
    main()
