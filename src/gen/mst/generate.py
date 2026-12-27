"""Publish the machine-readable MST tile contract (spec 6.12) for one profile.

The contract is derived from the Python definitions the MST validation uses
(parameter defaults, descriptor/context layouts, dimensions and the reference
model), so the runtime, mapper and testbench read one description.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src/val/mosaic_blocks'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timing_classes import annotate, summary  # noqa: E402
from buffer_attributes import basic_fifo, rdu_allocation, reliability, shell_buffers, tile_queue  # noqa: E402,F401
from mst.config import dimensions  # noqa: E402
from mst.defaults import DEFAULTS  # noqa: E402
from mst.dependencies import DEPENDENCIES  # noqa: E402
from mst.model import fields  # noqa: E402

TRANSFERS = ('LOAD_STREAM', 'STORE_STREAM', 'LOCAL_COPY', 'DMA_TO_STREAM', 'STREAM_TO_DMA',
             'DMA_TO_MEMORY', 'MEMORY_TO_DMA', 'STREAM_FORWARD')
ADDRESS_MODES = ('LINEAR', 'STRIDED_1D', 'STRIDED_2D', 'STRIDED_3D', 'CIRCULAR', 'INDEXED')
SPACES = ('SCRATCHPAD', 'LOCAL_BUFFER', 'TILE_STREAM', 'DMA_STREAM', 'GLOBAL_STREAM',
          'MEMORY_PROXY')
ERRORS = ('NONE', 'UNKNOWN', 'IDENTITY', 'MODE', 'CHANNEL', 'COUNT', 'SIZE', 'ALIGNMENT',
          'BOUNDS', 'REGION', 'PERMISSION', 'BUFFER', 'GENERATION', 'OVERLAP', 'FORMAT',
          'EVENT', 'DUPLICATE', 'MEMORY', 'TAG', 'TIMEOUT', 'CANCELED', 'DEPENDENCY',
          'INTEGRITY', 'CONTAINMENT', 'CONTEXT', 'RESOURCE')
GLOBAL_COUNTERS = ('descriptors_accepted', 'descriptors_rejected', 'starts', 'terminals',
                   'completions_accepted', 'cancels_found', 'cancels_not_found', 'timeouts',
                   'partial_terminals', 'events_rejected', 'event_fifo_departures',
                   'fatal_cycles', 'scheduler_wait_cycles', 'flush_cycles',
                   'suspend_request_cycles', 'resume_pulses', 'bytes_read', 'bytes_written',
                   'bank_conflict_cycles', 'dma_ingress_beats', 'dma_egress_beats')
CHANNEL_COUNTERS = ('starts', 'memory_requests', 'memory_responses', 'stream_inputs',
                    'stream_outputs', 'conversion_overflow', 'conversion_saturation',
                    'memory_stall_cycles')
UNRELEASED = ('SUPPORT_3D', 'SUPPORT_GATHER', 'SUPPORT_SCATTER',
              'SUPPORT_ATOMICS', 'SUPPORT_MULTICAST', 'SUPPORT_DIRECT_MEMORY_PROXY')
ATOMIC_OPS = ('ADD', 'MIN', 'MAX', 'AND', 'OR', 'XOR')


def counters(p):
    h = p['NUM_LOAD_CHANNELS'] + p['NUM_STORE_CHANNELS']
    result = {f'0x{0x80 + n:02x}': name for n, name in enumerate(GLOBAL_COUNTERS)}
    for channel in range(h):
        for n, name in enumerate(CHANNEL_COUNTERS):
            result[f'0x{0x80 + 32 + 8 * channel + n:02x}'] = f'channel_{channel}_{name}'
    peaks = [f'channel_{c}_command_queue_peak' for c in range(h)]
    peaks += ['completion_queue_peak', 'terminal_event_queue_peak', 'outstanding_peak']
    for n, name in enumerate(peaks):
        result[f'0x{0x80 + 112 + n:02x}'] = name
    return result


def transfers(p):
    legal = []
    for n, name in enumerate(TRANSFERS):
        if n == 2 and not p['SUPPORT_LOCAL_COPY']:
            continue
        legal.append(dict(encoding=n, name=name))
    return legal


def address_modes(p):
    enabled = (True, True, bool(p['SUPPORT_2D']), bool(p['SUPPORT_3D']),
               bool(p['SUPPORT_CIRCULAR']), bool(p['SUPPORT_GATHER'] or p['SUPPORT_SCATTER']))
    return [dict(encoding=n, name=name) for n, name in enumerate(ADDRESS_MODES) if enabled[n]]


def contract(overrides):
    p = DEFAULTS | overrides
    a = dimensions(p)
    groups = ('identity', 'mode', 'endpoint', 'format', 'events', 'control', 'region',
              'buffer', 'context', 'stream', 'event', 'descriptor')
    layouts = {}
    for group in groups:
        offset, entries = 0, {}
        for name, width in fields(p, group):
            entries[name] = dict(offset=offset, width=width)
            offset += width
        layouts[group] = dict(bits=offset, fields=entries)
    h = p['NUM_LOAD_CHANNELS'] + p['NUM_STORE_CHANNELS']
    result = dict(
        schema='mosaic-mst-contract-v1', tile_class='MST', tile_id=p['TILE_ID'],
        variant='MST-DMA', parameters=p,
        fu_inventory=[
            dict(id='load_channel', unit='mst_channel', instances=p['NUM_LOAD_CHANNELS'],
                 operations=['LOAD_STREAM', 'DMA_TO_STREAM', 'MEMORY_TO_DMA', 'LOCAL_COPY']),
            dict(id='store_channel', unit='mst_channel', instances=p['NUM_STORE_CHANNELS'],
                 operations=['STORE_STREAM', 'STREAM_TO_DMA', 'DMA_TO_MEMORY',
                             'STREAM_FORWARD']),
            dict(id='address_generator', unit='mst_fragment_adapter', instances=h,
                 address_modes=[m['name'] for m in address_modes(p)],
                 unaligned=bool(p['SUPPORT_UNALIGNED'])),
            dict(id='element_converter', unit='mst_element_converter', instances=h,
                 enabled=bool(p['SUPPORT_ELEMENT_CONVERSION']),
                 operations=['widen', 'narrow (wrap or saturate)', 'lane reverse', 'byte swap (endianness)']),
            dict(id='validator', unit='mst_validate', instances=1,
                 operations=['descriptor admission', 'region/buffer protection'])],
        supported_operations=dict(transfers=transfers(p), address_modes=address_modes(p),
                                  spaces=[dict(encoding=n, name=s) for n, s in enumerate(SPACES)
                                          if n != 5 or p['SUPPORT_DIRECT_MEMORY_PROXY']],
                                  event_start=bool(p['SUPPORT_EVENT_START']),
                                  command_chaining=bool(p['SUPPORT_COMMAND_CHAINING']),
                                  double_buffer=bool(p['SUPPORT_DOUBLE_BUFFER']),
                                  cancellation=bool(p['SUPPORT_CANCELLATION']),
                                  # Spec 10.8.2/10.8.3: plane_count + plane_stride, and
                                  # index_base + mode.index_log2 index tables.
                                  three_dimensional=bool(p['SUPPORT_3D']),
                                  gather=bool(p['SUPPORT_GATHER']),
                                  scatter=bool(p['SUPPORT_SCATTER']),
                                  # Spec 10.16.5: format.atomic_op on memory stores,
                                  # one MST-wide read-modify-write lock.
                                  atomics=[dict(encoding=n + 1, name=name)
                                           for n, name in enumerate(ATOMIC_OPS)]
                                  if p['SUPPORT_ATOMICS'] else [],
                                  # Spec 9.15: control.multicast_mask over stream outputs.
                                  multicast=bool(p['SUPPORT_MULTICAST']),
                                  # Spec 10.11: space MEMORY_PROXY on the last
                                  # scratchpad client, wired to a memory bridge.
                                  memory_proxy_client=p['NUM_SCRATCHPAD_CLIENTS'] - 1
                                  if p['SUPPORT_DIRECT_MEMORY_PROXY'] else None),
        unsupported=[name for name in UNRELEASED if not p[name]],
        datatypes=dict(
            element_bytes=[1 << n for n in range(a['LOG'] + 1)
                           if (1 << n) <= p['MAX_ELEMENT_BYTES']],
            datatype_tag_bits=p['DATATYPE_WIDTH'],
            conversion=('integer widening/narrowing between element sizes, signed or '
                        'unsigned, wrap or saturate, optional lane reverse and per-element byte swap')
            if p['SUPPORT_ELEMENT_CONVERSION'] else 'not configured',
            width_conversion=bool(p['SUPPORT_WIDTH_CONVERSION'])),
        storage=dict(
            command_queue=dict(depth=p['COMMAND_QUEUE_DEPTH'], per_channel=True,
                               protection=p['COMMAND_PROTECTION']),
            read_data_fifo=dict(depth=p['READ_DATA_FIFO_DEPTH'], width=a['ED'],
                                protection=p['FIFO_PROTECTION']),
            write_data_fifo=dict(depth=p['WRITE_DATA_FIFO_DEPTH'], width=a['ED'],
                                 protection=p['FIFO_PROTECTION']),
            completion_queue=dict(depth=p['COMPLETION_QUEUE_DEPTH']),
            event_queue=dict(depth=p['EVENT_QUEUE_DEPTH']),
            outstanding=dict(reads=p['MAX_OUTSTANDING_READS'],
                             writes=p['MAX_OUTSTANDING_WRITES']),
            protection_regions=p['NUM_PROTECTION_REGIONS'], buffer_roles=p['NUM_BUFFER_ROLES'],
            context_depth=p['CONTEXT_DEPTH'],
            reset='queues and validity cleared; payload storage not reset'),
        operand_sources=['stream inputs', 'scratchpad read clients', 'DMA ingress',
                         'local buffers'],
        result_destinations=['stream outputs', 'scratchpad write clients', 'DMA egress',
                             'completion records', 'terminal events'],
        ports=dict(
            stream_in=dict(count=p['NUM_STREAM_INPUTS'], width=p['SHELL_DATA_WIDTH'],
                           metadata=p['DATA_METADATA_WIDTH'], backpressure=True),
            stream_out=dict(count=p['NUM_STREAM_OUTPUTS'], width=p['SHELL_DATA_WIDTH'],
                            metadata=p['DATA_METADATA_WIDTH'], backpressure=True),
            scratchpad=dict(clients=p['NUM_SCRATCHPAD_CLIENTS'], width=p['MEMORY_DATA_WIDTH'],
                            address=p['ADDR_WIDTH'], split_request_response=True,
                            asynchronous=bool(p['ASYNC_SCRATCHPAD_CLOCK'])),
            dma_ingress=dict(count=p['NUM_DMA_INGRESS_CHANNELS'], width=p['SHELL_DATA_WIDTH'],
                             asynchronous=bool(p['ASYNC_DMA_CLOCK'])),
            dma_egress=dict(count=p['NUM_DMA_EGRESS_CHANNELS'], width=p['SHELL_DATA_WIDTH'],
                            asynchronous=bool(p['ASYNC_DMA_CLOCK'])),
            descriptor=dict(width=layouts['descriptor']['bits'], backpressure=True),
            event_in=dict(count=p['EVENT_INPUT_PORTS'], width=p['EVENT_WIDTH']),
            event_out=dict(count=p['EVENT_OUTPUT_PORTS'], width=p['EVENT_WIDTH']),
            configuration=dict(width=p['CONFIG_DATA_WIDTH'], shared_with_data=False),
            routing='static stream ports; channel selected by descriptor'),
        synchronization=dict(kind='elastic valid/ready with bounded outstanding requests',
                             event_start=bool(p['SUPPORT_EVENT_START']),
                             memory_latency='variable; tagged out-of-order responses'),
        execution_modes=['static spatial', 'spatial temporal', 'data-driven (elastic)',
                         'event-controlled' if p['SUPPORT_EVENT_START'] else None],
        configuration_fields=layouts,
        context_image_bits=p['CONFIG_DATA_WIDTH'] * p['CONFIG_WORD_COUNT'],
        timing=dict(
            latency='variable: admission + memory latency + conversion; reported per '
                    'command through completion records',
            initiation_interval='one fragment request per channel per cycle',
            transfer_timeout_cycles=p['TRANSFER_TIMEOUT_CYCLES'],
            cancel_timeout_cycles=p['CANCEL_TIMEOUT_CYCLES'],
            precision_dependent_latency=False,
            context_switch='suspend only at boundaries without launched commands'),
        low_power=dict(
            clock_gating='shell body/monitor clock enables; idle channels hold state',
            operand_isolation='address generation and conversion only on accepted beats',
            precision_gating='not applicable (data movement)',
            writeback_gating='byte strobes; invalid stream packets do not write memory',
            idle_states=['no command', 'waiting for memory', 'waiting for downstream',
                         'waiting for event', 'completed']),
        counters=counters(p),
        legal_configuration=[
            'descriptor identity matches owner, kernel, package, context, allocation and epoch',
            'transfer and address modes enabled by the profile',
            'channel indexes in range; element sizes within MAX_ELEMENT_BYTES',
            'endpoints inside a valid protection region with matching permissions',
            'buffer roles and generations valid when buffer_enable',
            'non-overlapping source and destination for copies',
            'event dependencies and chains enabled when requested'],
        error_codes={n: name for n, name in enumerate(ERRORS)},
        reference_model='src/val/mosaic_blocks/mst/model.py',
        rtl_generation=dict(top='src/rtl/mosaic_blocks/mst.sv',
                            sources=[f'src/rtl/{n}.sv' for n in DEPENDENCIES]),
        verification=dict(regression='make mst-regression'),
        characterization=dict(area='NOT_RUN', timing='NOT_RUN', power='NOT_RUN',
                              synthesis='Design Compiler (deferred)'))
    result['execution_modes'] = [m for m in result['execution_modes'] if m]
    fus = result['fu_inventory']
    units = dict(load_channel='CE', store_channel='CE', address_generator='C1',
                 element_converter='C0', validator='C0')
    for fu in fus:
        fu['timing_class'] = units[fu['id']]
    result['timing_classes'] = summary(**units, memory_response='CE', completion='CE')
    # Spec 8.7.1 FIFO attributes.
    result['reliability'] = reliability(p)
    result['buffers'] = [*shell_buffers(p, p['SHELL_DATA_WIDTH']),
        basic_fifo(p['COMMAND_QUEUE_DEPTH'], None, name='DMA command queue (per channel)'),
        basic_fifo(p['READ_DATA_FIFO_DEPTH'], a['ED'], name='read data FIFO (per load channel)'),
        basic_fifo(p['WRITE_DATA_FIFO_DEPTH'], a['ED'], name='write data FIFO (per store channel)'),
        tile_queue(p['COMPLETION_QUEUE_DEPTH'], None, protection=p['CONTROL_PROTECTION'],
                   name='completion queue'),
        tile_queue(p['EVENT_QUEUE_DEPTH'], None, protection=p['CONTROL_PROTECTION'],
                   name='event queue')]
    result['rtl_sha256'] = {
        str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in [*(ROOT / f'src/rtl/{n}.sv' for n in DEPENDENCIES),
                     ROOT / 'src/rtl/mosaic_blocks/mst.sv']}
    result['contract_sha256'] = hashlib.sha256(
        json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--set', action='append', default=[], metavar='NAME=VALUE',
                        help='override one MST parameter (repeatable)')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    overrides = {}
    for item in args.set:
        name, value = item.split('=', 1)
        if name not in DEFAULTS:
            parser.error(f'unknown MST parameter {name}')
        overrides[name] = int(value, 0)
    output = args.output or Path(__file__).with_name('generated') / 'default.json'
    result = contract(overrides)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + '\n')
    print('Generated', output, result['contract_sha256'])


if __name__ == '__main__':
    main()
