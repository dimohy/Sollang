"""An independent model of std.net.quic.recovery, and the traces of verify.slg.

The model follows the pseudocode of RFC 9002 appendix A and B and RFC 9000 13.2
with plain sets, dictionaries and loops over all packets, and knows nothing about
the data structures of the module. limits.py and link.py use it as well. In the
traces both programs draw the same random operations and note everything that can
be observed after each of them in a checksum.

    python model.py > verify.stdout.txt      the expected output of verify.slg
    python model.py coverage                 also counts how often each rule applied
    python model.py SEED STYLE STEPS         every step of one trace
"""
import sys
from collections import Counter

NEVER = 2**64 - 1
GRANULARITY = 2000
PACKET_THRESHOLD = 3
# How far a path that changes the order of packets moves the thresholds of RFC 9002 6.1.
MOST_PACKET_THRESHOLD = 128
MOST_TIME_EIGHTHS = 8
PROTOCOL_VIOLATION = 10
ACK = 20
# The limits of the module for the memory of one connection
MOST_PACKETS = 65536
MOST_CONTENTS = 262144
MOST_PROBES = 1024
MOST_PLAIN = 1024


class Packet:
    def __init__(self, number, time, size, eliciting, contents):
        self.number = number
        self.time = time
        self.size = size
        self.eliciting = eliciting
        self.contents = [c for c in contents if c[0] != ACK]
        self.ack_largest = next((c[2] for c in contents if c[0] == ACK), None)
        self.status = "open"


class Space:
    def __init__(self):
        self.discarded = False
        # Sending
        self.next_number = 0
        self.largest_sent = -1
        self.holes = []            # runs of numbers that were taken and not sent
        self.packets = {}          # remembered packets by number
        self.plain = 0             # those of them without ack-eliciting frames
        self.history = []          # every packet, for persistent congestion
        self.row_floor = 0
        self.largest_acked = -1
        self.last_eliciting = None
        self.has_losses = False    # of ack-eliciting packets
        self.loss_time = NEVER
        # Receiving
        self.seen = []             # what arrived, as `runs` returns it
        self.floor = 0
        self.received = set()      # what an ACK frame names
        self.unnamed = set()       # what no ACK frame has named yet
        self.largest_received = -1
        self.largest_time = 0
        self.largest_eliciting = -1
        self.news = False
        self.ack_time = NEVER


def runs(numbers):
    """The runs of consecutive numbers as (first, last), highest first."""
    result = []
    for n in sorted(numbers, reverse=True):
        if result and result[-1][0] == n + 1:
            result[-1][0] = n
        else:
            result.append([n, n])
    return result


def with_number(kept, number):
    """`kept`, a result of `runs`, with one more number."""
    near = [run for run in kept if run[0] <= number + 1 and run[1] >= number - 1]
    joined = [min([number] + [run[0] for run in near]), max([number] + [run[1] for run in near])]
    return sorted([run for run in kept if run not in near] + [joined], reverse=True)


def varint(value):
    for size, limit in ((1, 2**6), (2, 2**14), (4, 2**30), (8, 2**62)):
        if value < limit:
            prefix = {1: 0, 2: 1, 4: 2, 8: 3}[size]
            return (value | prefix << (8 * size - 2)).to_bytes(size, "big")
    raise ValueError(value)


class Model:
    def __init__(self, datagram, exponent, max_ack_delay):
        self.mds = datagram
        self.exponent = exponent
        self.max_ack_delay = max_ack_delay
        self.lateness = GRANULARITY
        self.peer_exponent = 3
        self.peer_delay = 25000
        self.confirmed = False
        self.spaces = [Space(), Space(), Space()]
        self.pto_count = 0
        self.first_sample = None
        self.latest = 0
        self.min_rtt = 0
        self.srtt = 333000
        self.rttvar = 166500
        self.initial_window = min(10 * datagram, max(14720, 2 * datagram))
        self.cwnd = self.initial_window
        self.ssthresh = None
        self.remainder = 0
        self.in_flight = 0
        self.recovery_start = None
        self.period = None         # the last recovery period, as long as it can be taken back
        self.latest_start = None   # when the last recovery period began that was not taken back
        self.packet_threshold = PACKET_THRESHOLD
        self.time_eighths = 1
        self.used_time = None
        self.tokens = self.cwnd
        self.token_time = 0
        self.contents_sent = 0
        self.events = Counter()

    # Receiving, RFC 9000 13.2

    def is_new(self, space, number):
        s = self.spaces[space]
        return (not s.discarded and s.floor <= number < 2**62
                and not any(low <= number <= high for low, high in s.seen))

    def expected(self, space):
        return self.spaces[space].largest_received + 1

    def on_received(self, space, number, eliciting, now):
        if not self.is_new(space, number):
            return
        s = self.spaces[space]
        kept = s.seen = with_number(s.seen, number)
        if len(kept) > 32:
            self.events["received: lowest range dropped"] += 1
            kept.pop()
        if len(kept) == 32:
            s.floor = kept[-1][0]
        s.received.add(number)
        s.unnamed.add(number)
        named = runs(s.received)
        if len(named) > 32:
            self.events["received: lowest range not named any more"] += 1
            s.received -= set(range(named[-1][0], named[-1][1] + 1))
        if number > s.largest_received:
            s.largest_received = number
            s.largest_time = now
        s.news = True
        if not eliciting:
            return
        in_order = number > s.largest_eliciting
        for low, high in kept:
            if low <= number <= high:
                # Nothing is missing when the run reaches down to the previous
                # ack-eliciting packet or to the numbers that no longer count.
                in_order = in_order and low <= max(s.largest_eliciting + 1, s.floor)
        s.largest_eliciting = max(s.largest_eliciting, number)
        ack_wait = max(0, self.max_ack_delay - self.lateness)
        waits = space == 2 and ack_wait > 0
        if waits and in_order and s.ack_time == NEVER:
            self.events["received: acknowledgement waits"] += 1
            s.ack_time = now + ack_wait
        else:
            s.ack_time = 0

    def must_ack(self, space, now):
        return self.spaces[space].ack_time <= now

    def can_ack(self, space):
        return self.spaces[space].news

    def append_ack(self, space, now, output, limit, contents):
        s = self.spaces[space]
        if not s.received:
            return False
        delay = min(max(0, now - s.largest_time) >> self.exponent, 2**62 - 1)
        all_runs = runs(s.received)
        for count in range(len(all_runs), 0, -1):
            frame = bytes([2]) + varint(s.largest_received) + varint(delay)
            frame += varint(count - 1)
            frame += varint(all_runs[0][1] - all_runs[0][0])
            for i in range(1, count):
                frame += varint(all_runs[i - 1][0] - all_runs[i][1] - 2)
                frame += varint(all_runs[i][1] - all_runs[i][0])
            if len(output) + len(frame) <= limit:
                self.events["ACK frame: complete" if count == len(all_runs)
                            else "ACK frame: ranges left out"] += 1
                s.unnamed = {n for n in s.unnamed if n < all_runs[count - 1][0]}
                break
        else:
            return False
        output += frame
        s.news = False
        s.ack_time = NEVER
        contents.append((ACK, 0, s.largest_received, s.largest_received + 1, 0))
        return True

    # Sending

    def take_number(self, space):
        s = self.spaces[space]
        s.next_number += 1
        return s.next_number - 1

    def number_length(self, space, number):
        acked = self.spaces[space].largest_acked
        number = min(number, 2**62)
        distance = number + 1 if acked < 0 else number - acked
        if distance < 0:
            return 4
        for size in (1, 2, 3):
            if 2 * distance < 256**size:
                return size
        return 4

    def on_sent(self, space, number, size, eliciting, contents, now):
        s = self.spaces[space]
        if s.discarded or number <= s.largest_sent or number >= 2**62:
            return
        if number > s.largest_sent + 1:
            s.holes.append((s.largest_sent + 1, number - 1))
        s.largest_sent = number
        s.next_number = max(s.next_number, number + 1)
        size = max(0, size)
        packet = Packet(number, now, size, eliciting, contents)
        self.contents_sent += len(packet.contents)
        if not eliciting:
            self.replace_plain(s)
        s.packets[number] = packet
        s.history.append(packet)
        if not eliciting:
            return
        s.last_eliciting = now
        self.tokens = max(0, self.tokens_at(now) - size)
        self.token_time = now
        self.in_flight += size
        full = self.in_flight + self.mds > self.cwnd
        paced = self.tokens < self.mds and self.in_flight >= self.cwnd // 2
        if full or paced:
            self.events["window used up" if full else "window: only pacing limits"] += 1
            self.used_time = now

    def replace_plain(self, s):
        """Beyond the limit, a packet without ack-eliciting frames replaces the one
        before it, unless that one is ack-eliciting."""
        if s.plain >= MOST_PLAIN:
            last = max(s.packets)
            if not s.packets[last].eliciting:
                self.events["packet without ack-eliciting frames replaced"] += 1
                del s.packets[last]
                return
        s.plain += 1

    # Pacing, RFC 9002 7.7 with N = 5/4

    def tokens_at(self, now):
        rtt = max(self.srtt, 1)
        burst = max(self.initial_window,
                    min(self.cwnd, 5 * self.cwnd * self.lateness // (4 * rtt)))
        waited = max(0, now - self.token_time)
        return min(burst, self.tokens + waited * 5 * self.cwnd // (4 * rtt))

    def pacing_deadline(self):
        if self.in_flight + self.mds > self.cwnd or self.tokens >= self.mds:
            return NEVER
        needed = (self.mds - self.tokens) * 4 * max(self.srtt, 1)
        time = self.token_time + -(-needed // (5 * self.cwnd))
        assert self.tokens_at(time) >= self.mds > self.tokens_at(time - 1)
        return time

    def refresh(self, now):
        if self.pacing_deadline() <= now:
            self.events["pacing deadline reached"] += 1
            self.tokens = self.tokens_at(now)
            self.token_time = now

    # Counting takes time and is pointless before there can be so many.

    def flies(self, packets):
        """Whether that many packets are in flight."""
        if sum(len(s.packets) for s in self.spaces) < packets:
            return False
        return sum(p.status == "open" and p.eliciting
                   for s in self.spaces for p in s.packets.values()) >= packets

    def keeps(self, contents):
        """Whether that many contents are kept."""
        if self.contents_sent < contents:
            return False
        return sum(len(p.contents) for s in self.spaces for p in s.packets.values()
                   if p.status != "acked") >= contents

    def allowance(self, now):
        if self.flies(MOST_PACKETS) or self.keeps(MOST_CONTENTS):
            return 0
        if self.in_flight + self.mds > self.cwnd:
            return 0
        tokens = self.tokens_at(now)
        return min(tokens, self.cwnd - self.in_flight) if tokens >= self.mds else 0

    # RFC 9002 A.7

    def on_ack(self, space, ranges, field, now, acked, lost):
        code = self.process_ack(space, ranges, field, now, acked, lost)
        if code == 0:
            self.refresh(now)
        return code

    def process_ack(self, space, ranges, field, now, acked, lost):
        s = self.spaces[space]
        if s.discarded:
            return 0
        for start, end in ranges:
            if end - 1 > s.largest_sent:
                return PROTOCOL_VIOLATION
            if any(low < end and high >= start for low, high in s.holes[-32:]):
                return PROTOCOL_VIOLATION
        ranges = [(start, end) for start, end in ranges if start < end]
        if not ranges:
            return 0
        largest = max(end - 1 for start, end in ranges)
        newly = []
        for start, end in ranges:
            for number in sorted(n for n in s.packets if start <= n < end):
                packet = s.packets[number]
                if packet.status == "acked":
                    continue
                if packet.status == "lost":
                    self.events["late acknowledgement of a lost packet"] += 1
                    s.row_floor = 1 + max(p.number for p in s.history if p.status == "lost")
                    if packet.eliciting:
                        self.on_found(packet, max(largest, s.largest_acked), now)
                else:
                    newly.append(packet)
                    if packet.eliciting:
                        self.in_flight -= packet.size
                acked += packet.contents
                packet.status = "acked"
                if packet.ack_largest is not None:
                    self.on_ack_acked(s, packet.ack_largest)
        self.take_back()
        if not newly and largest <= s.largest_acked:
            return 0
        s.largest_acked = max(s.largest_acked, largest)
        if any(p.number == largest for p in newly) and any(p.eliciting for p in newly):
            sent = next(p.time for p in newly if p.number == largest)
            self.update_rtt(space, max(0, now - sent), field, now)
        self.detect_lost(s, now, lost)
        self.grow(sum(p.size for p in newly if p.eliciting and self.lets_grow(p)))
        self.pto_count = 0
        return 0

    def on_ack_acked(self, s, largest):
        """RFC 9000 13.2.4; the largest number itself stays, and what no ACK frame has
        named with everything above it."""
        if 0 <= largest <= s.largest_received:
            self.events["received: ranges below an acknowledged ACK dropped"] += 1
            if s.unnamed and min(s.unnamed) < largest:
                self.events["received: something below it was never named"] += 1
                largest = min(s.unnamed)
            s.received = {n for n in s.received if n >= largest}

    def update_rtt(self, space, latest, field, now):
        self.latest = latest = min(latest, 2**32 - 1)
        self.events["RTT sample"] += 1
        if self.first_sample is None:
            self.first_sample = now
            self.min_rtt = latest
            self.srtt = latest
            self.rttvar = latest // 2
            return
        self.min_rtt = min(self.min_rtt, latest)
        delay = 0 if space == 0 else field << self.peer_exponent
        if self.confirmed:
            delay = min(delay, self.peer_delay)
        if latest < self.min_rtt + delay:
            self.events["RTT sample: delay not subtracted"] += 1
        adjusted = latest - delay if latest >= self.min_rtt + delay else latest
        self.rttvar = (3 * self.rttvar + abs(self.srtt - adjusted)) // 4
        self.srtt = (7 * self.srtt + adjusted) // 8

    def detect_lost(self, s, now, lost):
        """RFC 9002 A.10, B.6 and B.8. The threshold counts packets as in section
        6.1, because numbers can be missing."""
        delay = self.loss_delay()
        s.loss_time = NEVER
        gone = []
        overtaken = [n for n in sorted(s.packets) if n <= s.largest_acked]
        for index, number in enumerate(overtaken):
            packet = s.packets[number]
            if packet.status != "open":
                continue
            by_count = len(overtaken) - 1 - index >= self.packet_threshold
            if not by_count and s.largest_acked >= number + self.packet_threshold:
                self.events["missing numbers below the packet threshold"] += 1
            if packet.time + delay <= now or by_count:
                self.events["lost: packet threshold" if by_count
                            else "lost: time threshold"] += 1
                gone.append(packet)
            elif packet.eliciting:
                s.loss_time = min(s.loss_time, packet.time + delay)
        for packet in gone:
            packet.status = "lost"
            lost += packet.contents
            if packet.eliciting:
                self.in_flight -= packet.size
                s.has_losses = True
        flying = [p for p in gone if p.eliciting]
        if flying:
            for packet in flying:
                self.on_congestion_event(packet, now)
            if self.in_persistent_congestion(s, flying):
                self.events["persistent congestion"] += 1
                self.cwnd = 2 * self.mds
                self.remainder = 0
                self.recovery_start = self.period = None
                self.min_rtt = self.latest
        self.forget(s)

    def forget(self, s):
        """Late acknowledgements count for the last 128 packets below the first
        open one, as long as an ack-eliciting one is open."""
        lowest = min((n for n, p in s.packets.items() if p.status == "open"), default=2**62)
        settled = sorted(n for n in s.packets if n < lowest)
        kept = 128 if self.eliciting_in_flight(s) else 0
        for number in settled[:max(0, len(settled) - kept)]:
            s.plain -= not s.packets[number].eliciting
            del s.packets[number]

    def loss_delay(self):
        rtt = max(self.latest, self.srtt)
        return max(rtt + rtt * self.time_eighths // 8, GRANULARITY)

    def on_found(self, packet, largest, now):
        """RFC 9002 6.1.1 and 6.1.2: after a false loss both thresholds may grow, here so
        far that this packet would not have been lost."""
        enough = min(largest - packet.number + 1, MOST_PACKET_THRESHOLD)
        if enough > self.packet_threshold:
            self.events["packet threshold raised"] += 1
            self.packet_threshold = enough
        while self.time_eighths < MOST_TIME_EIGHTHS and packet.time + self.loss_delay() < now:
            self.events["time threshold raised"] += 1
            self.time_eighths += 1
        if self.period and packet in self.period["lost"]:
            self.period["lost"].remove(packet)

    def take_back(self):
        """Once every packet that was lost in a recovery period has arrived after all, the
        window, the slow start threshold and the period before are back."""
        if self.period is None or self.period["lost"] or self.period["spoiled"]:
            return
        self.events["recovery period taken back"] += 1
        if self.period["cwnd"] > self.cwnd:
            self.cwnd = self.period["cwnd"]
            self.remainder = 0
        self.ssthresh = self.period["ssthresh"]
        self.recovery_start = self.latest_start = self.period["former"]
        self.period = None

    def on_congestion_event(self, packet, now):
        if self.recovery_start is not None and packet.time <= self.recovery_start:
            self.events["loss within a recovery period"] += 1
            if self.period and self.period["former"] is not None and packet.time <= self.period["former"]:
                # A packet of another space, from before the period of the reduction before.
                self.period["spoiled"] = True
            elif self.period:
                self.period["lost"].append(packet)
            return
        self.events["recovery period"] += 1
        self.period = {"cwnd": self.cwnd, "ssthresh": self.ssthresh, "former": self.latest_start, "lost": [packet], "spoiled": False}
        self.recovery_start = self.latest_start = now
        self.ssthresh = self.cwnd // 2
        self.cwnd = max(self.ssthresh, 2 * self.mds)
        self.remainder = 0

    def in_persistent_congestion(self, s, flying):
        """RFC 9002 7.6.2: two lost ack-eliciting packets after the first sample,
        none acknowledged between them."""
        if self.first_sample is None:
            return False
        duration = 3 * (self.srtt + max(4 * self.rttvar, GRANULARITY) + self.peer_delay)
        found = False
        for packet in flying:
            if packet.time <= self.first_sample:
                continue
            oldest = packet
            for other in reversed(s.history):
                if other.number >= packet.number:
                    continue
                if other.number < s.row_floor or other.status == "acked":
                    break
                if other.eliciting and other.time > self.first_sample:
                    oldest = other
            if packet.time - oldest.time > duration:
                found = True
                s.row_floor = packet.number
        return found

    def lets_grow(self, packet):
        if self.recovery_start is not None and packet.time <= self.recovery_start:
            self.events["no growth: recovery"] += 1
            return False
        if self.used_time is None or packet.time > self.used_time:
            self.events["no growth: window not used"] += 1
            return False
        return True

    def grow(self, size):
        """RFC 9002 B.5 for all packets that one ACK frame acknowledges. The rest of
        a division counts for the next one."""
        if self.ssthresh is None or self.cwnd < self.ssthresh:
            step = size if self.ssthresh is None else min(size, self.ssthresh - self.cwnd)
            self.events["growth: slow start"] += step > 0
            self.cwnd += step
            size -= step
        step, self.remainder = divmod(size * self.mds + self.remainder, self.cwnd)
        self.events["growth: congestion avoidance"] += step > 0
        self.cwnd = min(self.cwnd + step, 2**30)

    # Timers, RFC 9002 A.8 and A.9

    def eliciting_in_flight(self, s):
        return [p for p in s.packets.values() if p.status == "open" and p.eliciting]

    def pto(self):
        """(time, space) of the probe timeout that ends first. Lost contents that
        a full window holds back need a probe as well."""
        best = (NEVER, 2)
        held_back = self.in_flight + self.mds > self.cwnd
        for space, s in enumerate(self.spaces):
            if not self.eliciting_in_flight(s) and not (s.has_losses and held_back):
                continue
            if space == 2 and not self.confirmed:
                continue
            period = self.srtt + max(4 * self.rttvar, GRANULARITY)
            if space == 2:
                period += self.peer_delay
            time = s.last_eliciting + period * 2 ** min(self.pto_count, 28)
            if time < best[0]:
                best = (time, space)
        return best

    def deadline(self, can_send):
        loss = min(s.loss_time for s in self.spaces)
        if not can_send:
            return loss
        due = min([loss, self.pacing_deadline()] + [s.ack_time for s in self.spaces])
        return due if loss != NEVER else min(due, self.pto()[0])

    def on_deadline(self, now, lost):
        """The space that needs a probe or None."""
        self.refresh(now)
        if min(s.loss_time for s in self.spaces) != NEVER:
            for s in self.spaces:
                if s.loss_time <= now:
                    self.detect_lost(s, now, lost)
            return None
        time, space = self.pto()
        if time > now:
            return None
        self.pto_count += 1
        self.events[f"probe timeout in space {space}"] += 1
        self.events["probe timeout with backoff"] += self.pto_count > 1
        if not self.eliciting_in_flight(self.spaces[space]):
            self.events["probe timeout for contents that wait for room"] += 1
        self.spaces[space].last_eliciting = now
        if self.flies(MOST_PACKETS + MOST_PROBES):
            self.events["probe left out"] += 1
            return None
        return space

    def unacknowledged(self, space, packets, contents):
        if self.keeps(2 * MOST_CONTENTS):
            self.events["nothing listed for a probe"] += 1
            return
        s = self.spaces[space]
        flying = sorted(self.eliciting_in_flight(s), key=lambda p: p.number)
        for packet in flying[:packets]:
            contents += packet.contents

    def discard(self, space):
        s = self.spaces[space]
        if s.discarded:
            return
        self.in_flight -= sum(p.size for p in self.eliciting_in_flight(s))
        s.discarded = True
        s.seen, s.received, s.unnamed = [], set(), set()
        s.packets = {}
        s.has_losses = False
        s.loss_time = NEVER
        s.ack_time = NEVER
        s.news = False
        self.pto_count = 0


# The random operations. verify.slg draws the same numbers in the same order.
#
# Styles 0 and 1 talk to a peer that acknowledges what it received, over a path
# with delay, reordering, loss and outages; the sender keeps to its allowance.
# Styles 2 and 3 acknowledge arbitrary ranges. Style 3 uses all three spaces and
# ignores the allowance.

DATAGRAM = [1200, 1452, 1200, 1200]
EXPONENT = [3, 10, 0, 20]
MAX_ACK_DELAY = [25000, 60000, 1000, 26000]
ROUND_TRIP = [30000, 4000, 0, 0]
LOSS = [80, 3000, 1, 1]
REORDERING = [50, 2000, 1, 1]
HOLES = [500, 500, 400, 24]


class Trace:
    def __init__(self, seed, style):
        self.state = seed
        self.style = style
        self.honest = style < 2
        self.checksum = 1
        self.sent = self.acked = self.lost = self.violations = self.probes = 0
        self.sent_end = [0, 0, 0]
        self.outage = False
        self.travelling = []       # (number, arrival) of packets on their way
        self.delivered = []        # runs of numbers, highest first
        self.model = Model(DATAGRAM[style], EXPONENT[style], MAX_ACK_DELAY[style])
        self.now = 1000 * self.pick(1000)
        self.model.confirmed = style != 3

    def pick(self, count):
        self.state = self.state * 48271 % 2147483647
        return self.state // 7 % count

    def note(self, value):
        value = int(value)
        self.checksum = (self.checksum * 48271 + value % 2147483647) % 2147483647
        if value >= 2147483647:
            high = value // 2147483647 % 2147483647
            self.checksum = (self.checksum * 48271 + high) % 2147483647

    def note_contents(self, contents):
        self.note(len(contents))
        for content in contents:
            for value in content:
                self.note(value)

    def pick_space(self):
        return self.pick(3) if self.style == 3 else 2

    def send(self, space, probe):
        """False when the allowance is used up."""
        model = self.model
        if self.pick(HOLES[self.style]) == 0:
            self.note(model.take_number(space))
        size = 40 + self.pick(1161) if self.pick(4) == 0 else DATAGRAM[self.style]
        eliciting = probe or self.pick(8) > 0
        if self.style != 3 and not probe and eliciting and model.allowance(self.now) < size:
            return False
        number = model.take_number(space)
        self.note(number)
        self.note(model.number_length(space, number))
        contents = []
        if self.pick(3) == 0 and model.can_ack(space):
            self.write_ack(space, 8 + self.pick(60), contents)
        if probe:
            model.unacknowledged(space, 1 + self.pick(2), contents)
        for index in range(self.pick(4)):
            kind = 1 + self.pick(8)
            contents.append((kind, number, index * 100, index * 100 + size, self.pick(2)))
        model.on_sent(space, number, size, eliciting, contents, self.now)
        self.note_contents(contents)
        if not model.spaces[space].discarded:
            self.sent_end[space] = number + 1
        self.sent += 1
        if self.honest:
            self.travel(number)
        return True

    def travel(self, number):
        delay = 1000 * self.pick(12) if self.pick(REORDERING[self.style]) == 0 else 0
        if self.pick(LOSS[self.style]) > 0 and not self.outage:
            self.travelling.append((number, self.now + ROUND_TRIP[self.style] + delay))

    def write_ack(self, space, limit, contents):
        output = bytearray(b"\x07")
        self.note(self.model.append_ack(space, self.now, output, limit, contents))
        self.note(len(output))
        for value in output:
            self.note(value)

    def receive(self):
        model = self.model
        space = self.pick_space()
        expected = model.expected(space)
        choice = self.pick(20)
        if choice < 11:
            number = expected
        elif choice < 14:
            number = expected + 1 + self.pick(4)
        elif choice < 19:
            number = max(0, expected - 1 - self.pick(90))
        elif self.pick(6) == 0:
            number = 2**62 + self.pick(3)
        else:
            number = expected + 1000 * self.pick(100)
        self.note(model.is_new(space, number))
        model.on_received(space, number, self.pick(4) > 0, self.now)

    def deliver(self, number):
        index = 0
        while index < len(self.delivered) and self.delivered[index][0] > number:
            index += 1
        self.delivered.insert(index, [number, number])
        for upper in (index, index - 1):
            if 0 <= upper < len(self.delivered) - 1:
                low, high = self.delivered[upper + 1]
                if high + 1 == self.delivered[upper][0]:
                    self.delivered[upper][0] = low
                    del self.delivered[upper + 1]

    def honest_ranges(self):
        for number, arrival in self.travelling:
            if arrival <= self.now:
                self.deliver(number)
        self.travelling = [t for t in self.travelling if t[1] > self.now]
        count = 1 + self.pick(6)
        return [(low, high + 1) for low, high in self.delivered[:count]]

    def arbitrary_ranges(self, end):
        form = self.pick(24)
        if 7 <= form < 9:
            start = self.pick(end)
            return [(start, min(end, start + 1 + self.pick(3)))]
        if form == 0:
            top = end + 1 + self.pick(3)
        elif form < 5:
            top = max(1, end - self.pick(60))
        else:
            top = max(1, end - self.pick(4))
        ranges = []
        for _ in range(1 + self.pick(5)):
            length = 1 + self.pick(5) if self.pick(3) == 0 else 1 + self.pick(50)
            start = max(0, top - length)
            ranges.append((start, top))
            top = start - 1 - self.pick(3)
            if top <= 0:
                break
        if form == 5:
            ranges.reverse()
        if form == 6:
            ranges.append((ranges[0][0] // 2, ranges[0][1]))
        return ranges

    def acknowledge(self):
        space = self.pick_space()
        end = self.sent_end[space]
        if end == 0:
            return
        ranges = self.honest_ranges() if self.honest else self.arbitrary_ranges(end)
        if not ranges:
            return
        field = self.pick(3000)
        if self.pick(12) == 0:
            field = self.pick(2000000000) * self.pick(2000000000)
        acked, lost = [], []
        code = self.model.on_ack(space, ranges, field, self.now, acked, lost)
        self.note(code)
        self.note_contents(acked)
        self.note_contents(lost)
        self.violations += code != 0
        self.acked += len(acked)
        self.lost += len(lost)

    def advance(self):
        kind = self.pick(40)
        if kind < 6:
            return
        if kind < 34 or self.honest and self.pick(30) > 0:
            self.now += 1000 * (1 + self.pick(2 if self.honest else 6))
        elif kind < 37:
            due = self.model.deadline(True)
            if due != NEVER and due > self.now:
                self.now = due
        elif self.pick(4) == 0:
            self.now += 1000 * self.pick(1500)
            if not self.honest and self.pick(12) == 0:
                self.now += 3600000000

    def pass_time(self):
        model = self.model
        self.advance()
        can_send = self.pick(8) > 0
        for _ in range(6):
            if model.deadline(can_send) > self.now:
                break
            for space in range(3):
                if can_send and model.must_ack(space, self.now):
                    self.write_ack(space, 1000, [])
            lost = []
            probe = model.on_deadline(self.now, lost)
            self.note_contents(lost)
            self.lost += len(lost)
            self.note(3 if probe is None else probe)
            if probe is not None:
                self.probes += 1
                if self.pick(4) > 0:
                    self.send(probe, True)

    def other(self):
        model = self.model
        choice = self.pick(8)
        space = self.pick_space()
        if choice == 0 and self.pick(10) == 0:
            model.confirmed = True
        elif choice == 1 and space < 2 and self.pick(20) == 0:
            model.discard(space)
        elif choice == 2:
            model.peer_exponent = min(20, self.pick(24))
            model.peer_delay = min(16383000, 1000 * self.pick(60))
        elif choice == 3:
            contents = []
            model.unacknowledged(space, self.pick(5), contents)
            self.note_contents(contents)
        elif choice == 4:
            contents = []
            self.write_ack(space, self.pick(80), contents)
            self.note_contents(contents)
        elif choice == 5:
            self.note(model.number_length(space, 100000 * self.pick(100000)))
        elif choice == 6:
            for number in range(3):
                self.note(model.is_new(space, model.expected(space) + number))
        elif choice == 7:
            self.outage = self.honest and self.pick(8) == 0

    def observe(self):
        model = self.model
        self.note(model.allowance(self.now))
        self.note(model.deadline(True))
        self.note(model.deadline(False))
        self.note(model.in_flight)
        self.note(model.cwnd)
        self.note(model.srtt)
        self.note(model.pto_count)
        self.note(model.srtt + max(4 * model.rttvar, GRANULARITY) + model.peer_delay)
        for space in range(3):
            self.note(model.expected(space))
            self.note(model.must_ack(space, self.now))
            self.note(model.can_ack(space))
            self.note(model.spaces[space].largest_acked + 1)

    def step(self):
        action = self.pick(100)
        bounds = (28, 32, 56, 97) if self.honest else (40, 50, 72, 95)
        if action < bounds[0]:
            space = self.pick_space()
            for _ in range(1 + self.pick(60 if self.honest else 6)):
                if not self.send(space, False):
                    break
        elif action < bounds[1]:
            self.receive()
        elif action < bounds[2]:
            self.acknowledge()
        elif action < bounds[3]:
            self.pass_time()
        else:
            self.other()
        self.observe()

    def summary(self):
        model = self.model
        return (f"sent={self.sent} acknowledged={self.acked} lost={self.lost} "
                f"probes={self.probes} violations={self.violations} "
                f"flight={model.in_flight} window={model.cwnd} rtt={model.srtt} "
                f"checksum={self.checksum}")


def main():
    sys.stdout.reconfigure(newline="\n")
    if len(sys.argv) == 4:
        seed, style, steps = map(int, sys.argv[1:])
        trace = Trace(seed, style)
        for step in range(steps):
            trace.step()
            print(f"{step} {trace.now} {trace.summary()}")
        return
    total = Counter()
    for style in range(4):
        for index in range(6):
            seed = 1000 * style + 11 * index + 1
            trace = Trace(seed, style)
            for _ in range(5000 if trace.honest else 2500):
                trace.step()
            print(f"style {style} seed {seed}: {trace.summary()}")
            total += trace.model.events
    # Many short traces, because some rules only matter before the first
    # acknowledgements.
    checksum = 1
    for index in range(400):
        trace = Trace(5000 + index, 2 + index % 2)
        for _ in range(40):
            trace.step()
        checksum = (checksum * 48271 + trace.checksum) % 2147483647
        total += trace.model.events
    print(f"short traces: checksum={checksum}")
    if len(sys.argv) == 2:
        for name, count in sorted(total.items()):
            print(f"{count:8} {name}", file=sys.stderr)


if __name__ == "__main__":
    main()
