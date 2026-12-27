"""Spec 7.9 latency and throughput classes shared by every tile contract."""

CLASSES = {
    'C0': 'combinational within the tile cycle',
    'C1': 'fixed one-cycle operation',
    'CM': 'fixed multi-cycle latency',
    'CI': 'iterative variable or configured latency',
    'CE': 'elastic or data-dependent latency',
}
MAPPER_RULE = ('A mapping may assume only the timing behavior of an FU class; the exact '
               'latency comes from characterization, and a mapping that assumes a fixed '
               'latency for a CI or CE unit must be rejected (spec 7.9).')


def fixed(latency):
    """Class of a fixed, parameter-selected latency in enabled cycles."""
    return 'C0' if latency == 0 else 'C1' if latency == 1 else 'CM'


def annotate(fus):
    """Add timing_class to FU entries whose latency is a number or a per-operation map."""
    for fu in fus:
        latency = fu.get('latency')
        if isinstance(latency, int):
            fu.setdefault('timing_class', fixed(latency))
        elif isinstance(latency, dict) and all(isinstance(v, int) for v in latency.values()):
            fu.setdefault('timing_class', {name: fixed(v) for name, v in latency.items()})
    return fus


def summary(**units):
    """Contract section: the class table, the mapper rule and per-unit classes."""
    for name, value in units.items():
        values = value.values() if isinstance(value, dict) else [value]
        assert all(v in CLASSES for v in values), (name, value)
    return dict(spec='7.9', classes=CLASSES, mapper_rule=MAPPER_RULE, units=units)
