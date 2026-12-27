"""Independent initialized-word model; no DUT contents predict legal read data."""

from collections import Counter
from register_file.transaction import fields, known, pack


def legal_writes(config, ports):
    addresses = fields(ports['i_write_address'], config.address_width)
    data = fields(ports['i_write_data'], config.width)
    return tuple((w, int(address, 2), data[w]) for w, address in enumerate(addresses)
        if ports['i_write_enable'][-w-1] == '1' and known(address) and int(address, 2) < config.depth)


def read_violation(config, ports):
    if not known(ports['i_read_enable']):
        return 'read_enable'
    for r, address in enumerate(fields(ports['i_read_address'], config.address_width)):
        if ports['i_read_enable'][-r-1] == '1' and (not known(address) or int(address, 2) >= config.depth):
            return f'read_address:{r}'
    return None


def write_violation(config, ports, four_state_data):
    if not known(ports['i_write_enable']):
        return 'write_enable'
    data = fields(ports['i_write_data'], config.width)
    for w, address in enumerate(fields(ports['i_write_address'], config.address_width)):
        if ports['i_write_enable'][-w-1] == '1':
            if not known(address) or int(address, 2) >= config.depth:
                return f'write_address:{w}'
            if not four_state_data and not known(data[w]):
                return f'write_data:{w}'
    writes = legal_writes(config, ports)
    if len({address for _, address, _ in writes}) != len(writes):
        return 'write_conflict'
    return None


class RegisterFileModel:
    def __init__(self, config):
        self.config = config
        # None means unspecified power-up content, not an expected zero or X.
        self.words = [None] * config.depth
        self.raw = None
        self.write_counts = [0] * config.depth
        # Synchronous-read organization: per-port (enable, address) captured at
        # the last edge. None is the unknown power-up state of those flops.
        self.captured = [None] * config.read_ports

    def settling(self, ports):
        """Organization 3: an enabled port whose (enable, address) differs
        from the last captured pair still shows the previous capture."""
        config = self.config
        if config.organization != 3:
            return [False] * config.read_ports
        result = []
        for r, address in enumerate(fields(ports['i_read_address'], config.address_width)):
            enable = ports['i_read_enable'][-r-1]
            current = address if enable == '1' else '0' * config.address_width
            result.append(enable == '1' and self.captured[r] != ('1', current))
        return result

    def step(self, ports):
        writes = legal_writes(self.config, ports)
        counts = Counter(address for _, address, _ in writes)
        for _, address, data in writes:
            # Collision results are unspecified. The live interface assertion
            # rejects them after checking that unrelated entries held state.
            self.words[address] = data if counts[address] == 1 else None
            if self.raw is not None:
                self.raw[address] = data if counts[address] == 1 else None
            self.write_counts[address] += 1
        if self.config.organization == 3:
            for r, address in enumerate(fields(ports['i_read_address'], self.config.address_width)):
                enable = ports['i_read_enable'][-r-1]
                self.captured[r] = (enable, address if enable == '1' else '0' * self.config.address_width)
        return writes

    def conflicts(self, ports):
        """Banked organization: a later port reading another entry of a bank
        already owned by a lower enabled legal port is a structural conflict."""
        config = self.config
        result, owners = [], {}
        for r, address in enumerate(fields(ports['i_read_address'], config.address_width)):
            legal = (ports['i_read_enable'][-r-1] == '1' and known(address)
                     and int(address, 2) < config.depth)
            conflict = False
            if legal and config.organization == 1:
                bank = int(address, 2) % config.banks
                conflict = owners.setdefault(bank, int(address, 2)) != int(address, 2)
            result.append(conflict)
        if config.organization == 3:
            return self.settling(ports)
        return result

    def reads(self, ports):
        config = self.config
        expected = []
        conflicts = self.conflicts(ports)
        for r, address in enumerate(fields(ports['i_read_address'], config.address_width)):
            enable = ports['i_read_enable'][-r-1]
            if enable == '0':
                expected.append('0' * config.width)
            elif enable != '1' or not known(address):
                expected.append('x' * config.width)
            elif int(address, 2) >= config.depth:
                expected.append('0' * config.width)
            elif conflicts[r]:
                # A settling synchronous read shows the previous capture.
                expected.append(None if config.organization == 3 else 'x' * config.width)
            else:
                expected.append(self.words[int(address, 2)])
        return expected
