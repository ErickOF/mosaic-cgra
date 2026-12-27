"""Integer reference codecs; no implementation state or generated RTL is consulted."""
from copy import deepcopy
from bct.defaults import DEFAULTS as BCT_DEFAULTS
from bct.model import pack as bct_pack, sources
from mst.defaults import DEFAULTS as MST_DEFAULTS
from mst.model import pack as mst_pack
from static_mesh.defaults import DEFAULTS as MESH_DEFAULTS
from sft.model import context as sft_context, pack as sft_pack
from contract import profile as sft_profile
from vct.defaults import DEFAULTS as VCT_DEFAULTS
from vct.model import pack as vct_pack, sources as vct_sources
from static_mesh.topology import image as mesh_image, dimensions, physical, metadata
from cpt.defaults import DEFAULTS as CPT_DEFAULTS
from cpt.model import context as cpt_context, pack as cpt_pack, command as cpt_command

BCT_PARAMETERS = BCT_DEFAULTS | dict(DATA_INPUT_PORTS=2, DATA_OUTPUT_PORTS=2,
    DATA_METADATA_WIDTH=256, TILE_ID_WIDTH=8, RUNTIME_TAG_WIDTH=16)
MST_PARAMETERS = MST_DEFAULTS | dict(SHELL_DATA_WIDTH=32, EXECUTION_EPOCH_WIDTH=4,
    MAX_ELEMENT_BYTES=8, TILE_ID_WIDTH=8, RUNTIME_TAG_WIDTH=16)

# Mirrors generate.SFT_ADAPTER; the generator imports nothing from validation.
SFT_ADAPTER = dict(SHELL_DATA_WIDTH=64, DATA_INPUT_PORTS=2, DATA_OUTPUT_PORTS=2,
    EVENT_WIDTH=32, LUT_ADDRESS_WIDTH=4, OUTPUT_WIDTH=16, POLY_MAX_DEGREE=4,
    POLY_COEFFICIENT_WIDTH=18, CONFIG_WORD_COUNT=14, RESULT_ANNOTATIONS=0, DATA_METADATA_WIDTH=256,
    TILE_ID_WIDTH=8, RUNTIME_TAG_WIDTH=16)


# Mirrors generate.VCT_ADAPTER: two 16-bit lanes span the 32-bit cluster word.
VCT_ADAPTER = dict(NUM_LANES=2, ELEMENT_WIDTH=16, ACC_WIDTH=32, DATA_INPUT_PORTS=2,
    DATA_OUTPUT_PORTS=2, EVENT_WIDTH=32, CONFIG_WORD_COUNT=8, DATA_METADATA_WIDTH=256,
    METADATA_PASSTHROUGH=1, TILE_ID_WIDTH=8, RUNTIME_TAG_WIDTH=16, CONTROL_PROTECTION=1)


# Mirrors generate.CPT_ADAPTER: the control tile behind the 32-bit cluster word.
CPT_ADAPTER = dict(SHELL_DATA_WIDTH=64, DATA_METADATA_WIDTH=128, DATA_INPUT_PORTS=2,
    DATA_OUTPUT_PORTS=1, PREDICATE_WIDTH=1, PREDICATE_LANES=1, PREDICATE_INPUT_PORTS=1,
    PREDICATE_OUTPUT_PORTS=1, EVENT_WIDTH=256, RUNTIME_TAG_WIDTH=8, TILE_ID_WIDTH=16,
    CONTROL_PROTECTION=0, MAX_LOOP_DEPTH=1, INDEX_WIDTH=16, TRIP_COUNT_WIDTH=16,
    CONFIG_WORD_COUNT=10)


def cpt_parameters(tile):
    return CPT_DEFAULTS | CPT_ADAPTER | tile.get('parameters', {})


def control_slot(descriptor):
    return next((i for i, t in enumerate(ordered_tiles(descriptor)) if t['class'] == 'CPT'), None)


def vct_parameters(tile):
    return VCT_DEFAULTS | VCT_ADAPTER | tile.get('parameters', {})


def sft_parameters(tile):
    return sft_profile(**SFT_ADAPTER, **tile.get('parameters', {}))


TOPOLOGY = dict(topology_wrap='TOPOLOGY_WRAP', diagonal_links='DIAGONAL_LINKS',
                express_span='EXPRESS_SPAN', direction_profile='DIRECTION_PROFILE')


def mesh_parameters(descriptor):
    return MESH_DEFAULTS | dict(MESH_ROWS=descriptor['rows'], MESH_COLS=descriptor['cols'],
        LINK_METADATA_WIDTH=512, LINK_EPOCH_WIDTH=4, SCHEDULE_PERIOD_MAX=16, CONTROL_PROTECTION=1,
        **{rtl: int(descriptor.get(key, 0)) for key, rtl in TOPOLOGY.items()})


def crc32c(value, size):
    crc = 0xffffffff
    for byte in value.to_bytes(size, 'little'):
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82f63b78 if crc & 1 else 0)
    return crc ^ 0xffffffff


def ordered_tiles(descriptor):
    return sorted(descriptor['tiles'], key=lambda t: (t['row'], t['col']))


def cycle_order(descriptor):
    """A perimeter Hamilton cycle for the released 2x2 integration campaign."""
    if descriptor['rows'] != 2:
        raise ValueError('The end-to-end cycle campaign requires the 2x2 profile')
    ring = [0, 1, 3, 2]
    mst = next(i for i, t in enumerate(ordered_tiles(descriptor)) if t['class'] == 'MST')
    start = ring.index(mst)
    return ring[start:] + ring[:start]


def control_routes(descriptor):
    """Boundary -> CPT data input 0 -> CPT data output 0 -> boundary."""
    p = mesh_parameters(descriptor)
    graph = physical(p)
    cpt = control_slot(descriptor)
    ingress = next(e for e in graph['edges'] if e.get('destination_node') == cpt and
                   'boundary_input' in e and e['allowed'])
    egress = next(e for e in graph['edges'] if e.get('source_node') == cpt and
                  'boundary_output' in e and e['allowed'])
    result = {(cpt, 0): ingress['destination_port'], (cpt, egress['source_port']): 0}
    return result, ingress['boundary_input'], egress['boundary_output']


def routes(descriptor, *, boundary=False, control=False):
    if control:
        return control_routes(descriptor)
    p = mesh_parameters(descriptor)
    a, graph = dimensions(p), physical(p)
    order = cycle_order(descriptor)
    # Each hop is a separate tile-produced stream. Tile ejection/injection queues
    # break execution dependencies; the mesh certificate still checks its channels.
    result = {}
    hops = list(zip(order, order[1:] + order[:1]))
    if boundary:
        hops = hops[1:-1]  # First BCT -> second BCT -> third BCT.
    for source, dest in hops:
        edge = next(e for e in graph['edges'] if e.get('source_node') == source and
                    e.get('destination_node') == dest and e['allowed'])
        result[source, edge['source_port']] = 0
        result[dest, 0] = edge['destination_port']
    if boundary:
        first, last = order[1], order[-1]
        # Boundary slots on wrapped sides are absent (static_mesh v1).
        ingress = next(e for e in graph['edges'] if e.get('destination_node') == first and
                       'boundary_input' in e and e['allowed'])
        egress = next(e for e in graph['edges'] if e.get('source_node') == last and
                      'boundary_output' in e and e['allowed'])
        result[first, 0] = ingress['destination_port']
        result[last, egress['source_port']] = 0
        return result, ingress['boundary_input'], egress['boundary_output']
    return result, None, None


def images(descriptor, *, owner, kernel, package, allocation, context, count,
           region_generation=1, boundary=False, control=False, mesh_version=None):
    tiles = ordered_tiles(descriptor)
    order = cycle_order(descriptor)
    increment = {slot: i for i, slot in enumerate(order[1:], 1)}
    result = []
    for slot, tile in enumerate(tiles):
        if tile['class'] == 'BCT':
            parameters = BCT_PARAMETERS | tile.get('parameters', {})
            s = sources(parameters)
            context_image = dict(schema=1, source_a=0, source_b=s['immediate'],
                source_c=s['zero'], opcode=0, output_mask=1, iterations=count,
                terminal=1, monitor=1, immediates=increment[slot])
            result.append(bct_pack(parameters, context_image))
        elif tile['class'] == 'CPT':
            # Spec 5.4 control tile: metadata class dispatch, no predicate
            # branch copies (the cluster has no CPT predicate consumer).
            parameters = cpt_parameters(tile)
            result.append(cpt_pack(parameters, cpt_context(parameters, predicate_route=0)))
        elif tile['class'] == 'SFT':
            # Zero-extended 32-bit operand plus an immediate, truncated to 32 bits
            # by the cluster adapter: the same integer step as a BCT stage.
            parameters = sft_parameters(tile)
            result.append(sft_pack(parameters, sft_context(parameters, operation=0, opcode=0,
                source_a=0, source_b=6, immediate=increment[slot], steps=count,
                output_mask=1)))
        elif tile['class'] == 'VCT':
            # Lane-wise element add: the immediate lands in lane 0 only, so the
            # low 16 bits step by the increment without carrying into lane 1.
            parameters = vct_parameters(tile)
            s = vct_sources(parameters)
            result.append(vct_pack(parameters, dict(schema=1, fu=0, opcode=0, format_a=0,
                format_b=0, format_c=2, result_format=0, source_a=0, source_b=s['immediate'],
                source_c=s['zero'], lane_mask=3, runtime_tail=3, output_mask=1,
                iterations=count, terminal=1, monitor=1, immediate=increment[slot])))
        else:
            result.append(mst_pack(MST_PARAMETERS, 'context', dict(schema=1,
                package_id=package, allocation=allocation, automatic_command=0,
                terminal=0, loads=1, stores=1, regions=1)))
    selected, ingress, egress = routes(descriptor, boundary=boundary, control=control)
    p = mesh_parameters(descriptor)
    words = dimensions(p)['WORDS']
    raw, proof, certificate = mesh_image(p, selected, version=mesh_version or words, kernel=kernel)
    result.append(raw)
    a = (descriptor['scratchpad_banks'] * descriptor['scratchpad_bank_words'] * 8 - 1).bit_length()
    capacity = 1 << a
    policy = 1 | capacity << (8 + a) | 15 << (9 + 2*a) | 15 << (13 + 2*a)
    policy |= (owner | kernel << 16 | region_generation << 32) << 64
    result.append(policy)
    return result, dict(proof=proof, certificate=certificate, ingress=ingress, egress=egress)


def descriptor(identity, *, store=False, count=8, base=0, destination=256):
    return dict(identity=deepcopy(identity),
        mode=dict(transfer=int(store), address_mode=0, load_channel=0, store_channel=0),
        source=dict(space=2 if store else 0, base=base, channel=0,
                    region_id=0, region_generation=1),
        destination=dict(space=0 if store else 2, base=destination, channel=0,
                         region_id=0, region_generation=1),
        format=dict(source_log2=2, destination_log2=2, lane_log2=0, datatype=0, eos=1),
        events=dict(start=0, completion_enable=1, completion_id=int(store)),
        control=dict(inner_count=count, outer_count=1, priority_hint=0, timeout=4095, cancelable=1))


def envelope(d, *, owner, kernel, package, context, version, epoch, common=0, source=255):
    p = mesh_parameters(d)
    return (metadata(p, context, version, kernel, epoch) | common << 64 |
            owner << 320 | package << 336 | source << 368)


def stage_classes(descriptor):
    """Tile classes of the cycle stages after the MST, in stream order."""
    tiles = ordered_tiles(descriptor)
    return [tiles[slot]['class'] for slot in cycle_order(descriptor)[1:]]


def stage(kind, value, increment):
    if kind == 'VCT':
        return value & 0xffff0000 | (value + increment) & 0xffff
    return (value + increment) & 0xffffffff


def expected_results(values, stages=3, classes=None):
    classes = classes or ['BCT'] * stages
    result = []
    for value in values:
        for k, kind in enumerate(classes, 1):
            value = stage(kind, value, k)
        result.append(value)
    return result

