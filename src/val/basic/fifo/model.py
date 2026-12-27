"""Independent accepted-item queue; no prediction from DUT pointers or data."""

from collections import deque
from mosaic_uvm.logic import bits
from fifo.transaction import CONTROLS


def protocol_violation(ports):
    return next((name for name in CONTROLS if ports[name] not in ('0', '1')), None)


class FifoModel:
    def __init__(self, config):
        self.config = config
        self.queue = deque()
        self.read = self.write = 0
        self.error = False
        self.initialized = False

    def reset(self):
        self.queue.clear()
        self.read = self.write = 0
        self.error = False
        self.initialized = True

    def passing(self, ports):
        """An empty fall-through FIFO hands the producer's item to the consumer."""
        return (self.config.fall_through and not self.queue and ports['i_flush'] != '1'
                and ports['i_valid'] == '1')

    def outputs(self, ports):
        count, depth = len(self.queue), self.config.depth
        flush = ports['i_flush'] == '1'
        passing = self.passing(ports)
        data = self.queue[0] if count and not flush else ports['i_data'] if passing else '0' * self.config.width
        return dict(o_ready=bits(int(not flush and (count < depth or (count > 0 and ports['i_ready'] == '1'))), 1),
                    o_valid=bits(int(not flush and (count > 0 or passing)), 1), o_data=data,
                    o_empty=bits(int(count == 0), 1), o_full=bits(int(count == depth), 1),
                    o_almost_full=bits(int(count >= self.config.almost_full), 1),
                    o_almost_empty=bits(int(count <= self.config.almost_empty), 1),
                    o_occupancy=bits(count, depth.bit_length()), o_error=bits(int(self.error), 1))

    def step(self, ports):
        count = len(self.queue)
        flush = ports['i_flush'] == '1'
        pop = not flush and count > 0 and ports['i_ready'] == '1'
        passed = self.passing(ports) and ports['i_ready'] == '1'
        push = (not flush and not passed and ports['i_valid'] == '1'
                and (count < self.config.depth or pop))
        event = dict(count=count, push=int(push), pop=int(pop), read=self.read, write=self.write,
                     consumed=self.queue[0] if pop else ports['i_data'] if passed else None,
                     passed=int(passed), flushed=count if flush else None,
                     read_wrap=int(pop and self.read == self.config.depth - 1),
                     write_wrap=int(push and self.write == self.config.depth - 1))
        if flush:
            self.queue.clear()
            self.read = self.write = 0
            self.error = False
            return event
        if pop:
            self.queue.popleft()
            self.read = (self.read + 1) % self.config.depth
        if push:
            self.queue.append(ports['i_data'])
            self.write = (self.write + 1) % self.config.depth
        return event
