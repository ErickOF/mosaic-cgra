"""Spec 8.7.1 FIFO attributes and spec 8.10.1 RDU allocation for tile contracts."""


def tile_queue(depth, width, metadata_width=0, *, protection=0, name=''):
    """Attributes of a tile_shell_queue (event_barrier_queue ring) of DEPTH records.

    Depth 0 is an explicit combinational path with no storage.
    """
    stored = depth > 0
    return dict(
        name=name,
        depth=depth,
        data_width=width,
        metadata_width=metadata_width,
        write_latency=1 if stored else 0,
        read_latency=0,
        write_to_read_latency=1 if stored else 0,
        output=('registered storage, read combinationally from the head entry'
                if stored else 'combinational pass-through (no storage)'),
        full_empty='o_ready low only when full and not popping; o_valid low when empty',
        almost_thresholds=None,
        simultaneous_read_write=('allowed in every state, including full (the pop frees '
                                 'the slot in the same cycle)' if stored else 'not applicable'),
        overflow_underflow=('prevented by the ready/valid handshake; a corrupt pointer or '
                            'occupancy record raises the queue error (spec 8.15)'
                            if stored else 'not applicable'),
        flush='synchronous flush clears pointers and occupancy without resetting payloads',
        occupancy_counter=stored,
        clock_gating='entries load only on push; the body clock enable gates idle queues',
        error_detection=(('none', 'parity', 'SECDED ECC')[min(protection, 2)]
                         if stored else 'none'),
    )


def basic_fifo(depth, width, *, fall_through=0, almost_full=None, almost_empty=0,
               name=''):
    """Attributes of src/rtl/basic/fifo.sv instances (DMA, exp unit, NoC buffers)."""
    return dict(
        name=name,
        depth=depth,
        data_width=width,
        metadata_width=0,
        write_latency=1,
        read_latency=0,
        write_to_read_latency=0 if fall_through else 1,
        output='fall-through when empty' if fall_through else 'registered storage',
        full_empty='o_full when occupancy equals depth; o_empty when zero',
        almost_thresholds=dict(full=depth - 1 if almost_full is None else almost_full,
                               empty=almost_empty),
        simultaneous_read_write='allowed, including when full',
        overflow_underflow=('prevented by the handshake; o_error is sticky on an occupancy '
                            'or pointer integrity failure until flush'),
        flush='i_flush empties the FIFO in one cycle',
        occupancy_counter=True,
        clock_gating='storage loads only on push',
        error_detection='occupancy/pointer integrity check (o_error)',
    )


def rdu_allocation(p, inputs):
    """Spec 8.10.1 per-operand capacity of the shared RDU, as the RTL elaborates it."""
    if p.get('SYNC_PROFILE') != 1:
        return dict(organization='none', channel_capacity=[0] * inputs)
    total = p['RDU_TOTAL_DELAY_ENTRIES']
    allocation = p.get('RDU_ALLOCATION', 0)
    if allocation:
        capacity = [allocation >> (8 * c) & 255 if c < 8 else 0 for c in range(inputs)]
        mode = 'explicit per operand (RDU_ALLOCATION)'
    else:
        capacity = [total // inputs + int(c < total % inputs) for c in range(inputs)]
        mode = 'equal split'
    return dict(
        organization='shared RDU per tile',
        allocation=mode,
        total_entries=total,
        channel_capacity=capacity,
        delay_unit='tile issue steps; zero delay bypasses the RDU',
        rule='a context delay above its operand capacity is rejected at validation',
        integrity='per-channel token count checked against valid stages (spec 8.15)',
    )


def shell_buffers(p, data_width=None):
    """Per-port shell boundary buffers of tile_shell (one queue per port)."""
    bi, bo, prot = p['INPUT_BUFFER_DEPTH'], p['OUTPUT_BUFFER_DEPTH'], p['CONTROL_PROTECTION']
    data = (data_width or p['DATA_WIDTH'], p['DATA_METADATA_WIDTH'])
    pred = (p.get('PREDICATE_WIDTH', 1), p.get('PREDICATE_METADATA_WIDTH', 0))
    event = p.get('EVENT_WIDTH', 32)
    return [
        tile_queue(bi, *data, protection=prot, name='shell data input (per port)'),
        tile_queue(bo, *data, protection=prot, name='shell data output (per port)'),
        tile_queue(bi, *pred, protection=prot, name='shell predicate input (per port)'),
        tile_queue(bo, *pred, protection=prot, name='shell predicate output (per port)'),
        tile_queue(max(bi, 1), event, protection=prot, name='shell event input (per port)'),
        tile_queue(max(bo, 1), event, protection=prot, name='shell event output (per port)'),
    ]


def reliability(p):
    """Spec 8.15 shell options: blocked-channel timeout and tile disable."""
    timeout = p.get('CHANNEL_TIMEOUT_CYCLES', 0)
    threshold = p.get('ERROR_DISABLE_THRESHOLD', 0)
    return dict(
        channel_timeout_cycles=timeout,
        channel_timeout=('recoverable SHELL_ERR_TIMEOUT (22) after that many executing cycles '
                         'with a blocked data/predicate port and no transfer'
                         if timeout else 'disabled'),
        error_disable_threshold=threshold,
        tile_disable=('fatal SHELL_ERR_DISABLED (23) and safe power state when the error-episode '
                      'count since reset reaches the threshold; debug 0x0d reads the count'
                      if threshold else 'disabled'),
        rdu_integrity='per-channel token count (BCT, VCT, SFT RDUs)',
        fifo_integrity='occupancy/pointer check in basic FIFOs; parity/ECC per CONTROL_PROTECTION',
    )
