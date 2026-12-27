"""The transfers of link.slg on the independent model.

    python link.py > link.stdout.txt      the expected output of link.slg

It takes about a minute, because the model looks through all remembered packets
for every ACK frame.
"""
import sys
from concurrent.futures import ProcessPoolExecutor

from model import NEVER, Model

DATAGRAM = 1200
PAYLOAD = 1100
OVERHEAD = 40
ACKNOWLEDGEMENT_ROOM = 60
START = 1000000
LONGEST = 3600000000
STREAM_BYTES = 1


class Ranges:
    """Disjoint ranges [start, end) in ascending order."""

    def __init__(self):
        self.items = []

    def insert(self, start, end):
        if start >= end:
            return
        apart = []
        for low, high in self.items:
            if high < start or low > end:
                apart.append((low, high))
            else:
                start, end = min(start, low), max(end, high)
        self.items = sorted(apart + [(start, end)])

    def remove(self, start, end):
        left = [(low, min(high, start)) for low, high in self.items if low < start]
        right = [(max(low, end), high) for low, high in self.items if high > end]
        self.items = left + right

    def contiguous_end(self, value):
        return next((high for low, high in self.items if low <= value < high), value)


class Line:
    """What happens to datagrams in one direction."""

    def __init__(self, rate, delay, queue, loss, silence, seed):
        self.rate = rate
        self.delay = delay
        self.queue = queue
        self.loss = loss
        self.silence = silence
        self.state = seed
        self.empty_at = 0          # nanoseconds
        self.travelling = []       # (arrival, datagram)
        self.next = 0

    def carry(self, datagram, size, now):
        self.state = self.state * 48271 % 2147483647
        if self.state // 7 % 1000 < self.loss:
            return
        if self.silence[0] <= now < self.silence[1]:
            return
        begin = max(self.empty_at, 1000 * now)
        if (begin - 1000 * now) * self.rate // 1000000 + size > self.queue:
            return
        self.empty_at = begin + size * 1000000 // self.rate
        arrival = (self.empty_at + 999) // 1000 + self.delay
        self.travelling.append((arrival, datagram))

    def next_arrival(self):
        return self.travelling[self.next][0] if self.next < len(self.travelling) else NEVER

    def take_arrived(self):
        self.next += 1
        return self.travelling[self.next - 1][1]


def read_number(frame, position):
    length = 1 << (frame[position] >> 6)
    value = int.from_bytes(frame[position:position + length], "big")
    return value & (1 << (8 * length - 2)) - 1, position + length


def read_acknowledgement(frame):
    """The ranges of an ACK frame and its ACK Delay field."""
    largest, position = read_number(frame, 1)
    delay, position = read_number(frame, position)
    count, position = read_number(frame, position)
    length, position = read_number(frame, position)
    ranges = [(largest - length, largest + 1)]
    for _ in range(count):
        gap, position = read_number(frame, position)
        length, position = read_number(frame, position)
        end = ranges[-1][0] - gap - 1
        ranges.append((end - 1 - length, end))
    return ranges, delay


class Side:
    """One end of the connection, which sends `total` bytes."""

    def __init__(self, total):
        self.model = Model(DATAGRAM, 3, 25000)
        self.model.confirmed = True
        self.total = total
        self.next = 0
        self.missing = Ranges()
        self.acknowledged = Ranges()
        self.received = Ranges()
        self.datagrams = self.probes = self.repeated = self.burst = self.faults = 0

    def receive(self, datagram, now):
        number, eliciting, start, end, frame = datagram
        self.faults += not self.model.is_new(2, number)
        if frame:
            ranges, delay = read_acknowledgement(frame)
            acknowledged, lost = [], []
            code = self.model.on_ack(2, ranges, delay, now, acknowledged, lost)
            self.faults += code != 0
            for content in acknowledged:
                self.acknowledged.insert(content[2], content[3])
                self.missing.remove(content[2], content[3])
            self.repeat(lost)
        self.received.insert(start, end)
        self.model.on_received(2, number, eliciting, now)

    def repeat(self, lost):
        for content in lost:
            start = self.acknowledged.contiguous_end(content[2])
            self.missing.insert(start, content[3])

    def has_data(self):
        return self.missing.items or self.next < self.total

    def take_part(self):
        """The next bytes to send, lost ones first."""
        if self.missing.items:
            start, end = self.missing.items[0]
            end = min(end, start + PAYLOAD)
            self.missing.remove(start, end)
            self.repeated += end - start
            return start, end
        start = self.next
        self.next = min(self.total, start + PAYLOAD)
        return start, self.next

    def transmit(self, start, end, eliciting, line, now):
        contents, frame = [], bytearray()
        if self.model.can_ack(2):
            fits = self.model.append_ack(2, now, frame, ACKNOWLEDGEMENT_ROOM, contents)
            self.faults += not fits
        if start < end:
            contents.append((STREAM_BYTES, 0, start, end, end == self.total))
        size = OVERHEAD + len(frame) + end - start
        number = self.model.take_number(2)
        self.model.on_sent(2, number, size, eliciting, contents, now)
        self.datagrams += 1
        line.carry((number, eliciting, start, end, bytes(frame)), size, now)

    def expire(self, line, now):
        for _ in range(4):
            if self.model.deadline(True) > now:
                return
            lost = []
            space = self.model.on_deadline(now, lost)
            self.repeat(lost)
            if space is not None:
                self.probe(line, now)

    def probe(self, line, now):
        """Two datagrams with data that waits, or else with the oldest data."""
        oldest = []
        self.model.unacknowledged(2, 2, oldest)
        self.probes += 1
        for index in range(2):
            start, end = self.take_part()
            if start == end and index < len(oldest):
                start = oldest[index][2]
                end = min(oldest[index][3], start + PAYLOAD)
            self.transmit(start, end, True, line, now)

    def work(self, line, now):
        model = self.model
        self.expire(line, now)
        burst = 0
        while self.has_data() and model.allowance(now) >= DATAGRAM:
            before = model.in_flight
            self.transmit(*self.take_part(), True, line, now)
            self.faults += model.in_flight > model.cwnd
            burst += model.in_flight - before
        self.burst = max(self.burst, burst)
        if model.must_ack(2, now):
            self.transmit(0, 0, False, line, now)
        self.faults += model.deadline(True) <= now

    def is_finished(self):
        return self.acknowledged.contiguous_end(0) == self.total


def transfer(first, second, there, back, seed):
    """Time, datagrams, probes, repeated bytes, largest burst, faults and whether
    the transfer did not end."""
    left, right = Side(first), Side(second)
    forward, backward = Line(*there, seed), Line(*back, seed + 1)
    now, finished_at = START, None
    while now < START + LONGEST:
        for line, side in ((forward, right), (backward, left)):
            while line.next_arrival() <= now:
                side.receive(line.take_arrived(), now)
        left.work(forward, now)
        right.work(backward, now)
        if finished_at is None and left.is_finished() and right.is_finished():
            finished_at = now
        event = min(left.model.deadline(True), right.model.deadline(True),
                    forward.next_arrival(), backward.next_arrival())
        if event == NEVER:
            break
        now = max(now + 1000, (event + 999) // 1000 * 1000)
    in_flight = sum(side.model.in_flight > 0 for side in (left, right))
    return (0 if finished_at is None else finished_at - START,
            left.datagrams + right.datagrams, left.probes + right.probes,
            left.repeated + right.repeated, max(left.burst, right.burst),
            left.faults + right.faults + in_flight, int(finished_at is None))


def show(case):
    title, first, second, there, back, rounds = case
    results = [transfer(first, second, there, back, 100 * index + 1)
               for index in range(rounds)]
    times, datagrams, probes, repeated, bursts, faults, unfinished = zip(*results)
    milliseconds = sum(times) // 1000
    rate = (first + second) * rounds // max(milliseconds, 1)
    return (f"{title}: {milliseconds} ms, {rate} bytes/ms, datagrams={sum(datagrams)} "
            f"probes={sum(probes)} repeated={sum(repeated)} burst={max(bursts)} "
            f"faults={sum(faults)} unfinished={sum(unfinished)}")


def path(rate, delay, queue, loss=0, silence=(0, 0)):
    """Bytes in a millisecond, microseconds, bytes, losses of 1,000 and the times
    after the start between which everything is lost."""
    return rate, delay, queue, loss, (START + silence[0], START + silence[1])


def cases():
    usual = path(2500, 20000, 100000)
    one, five, twenty, awful = [path(2500, 20000, 100000, loss) for loss in (10, 50, 200, 400)]
    local = path(125000, 0, 1000000)
    distant = path(6250, 150000, 1875000)
    shallow = path(2500, 20000, 12000)
    interrupted = path(2500, 20000, 100000, 0, (1000000, 4000000))
    late = path(2500, 20000, 100000, 0, (0, 5000000))
    million = 1000000
    return [
        ("no loss", 10 * million, 0, usual, usual, 3),
        ("1 percent loss", 10 * million, 0, one, one, 3),
        ("5 percent loss", 10 * million, 0, five, five, 3),
        ("20 percent loss", 10 * million, 0, twenty, twenty, 3),
        ("both directions, 5 percent loss", 5 * million, 5 * million, five, five, 3),
        ("a fast network", 100 * million, 0, local, local, 1),
        ("a long way", 50 * million, 0, distant, distant, 1),
        ("a queue of ten datagrams", 10 * million, 0, shallow, shallow, 1),
        ("no ACK frame arrives for 3 seconds", 10 * million, 0, usual, interrupted, 1),
        ("nothing arrives for 3 seconds", 10 * million, 0, interrupted, interrupted, 1),
        ("nothing arrives in the first 5 seconds", million, million, late, late, 1),
        ("small transfers, 40 percent loss", 20000, 20000, awful, awful, 1000),
    ]


def main():
    sys.stdout.reconfigure(newline="\n")
    with ProcessPoolExecutor(4) as pool:
        for line in pool.map(show, cases()):
            print(line, flush=True)


if __name__ == "__main__":
    main()
