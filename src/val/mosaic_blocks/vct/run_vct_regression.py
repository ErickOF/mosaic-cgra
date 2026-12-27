"""Python-only VCT composition and shell integration parameter campaign."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import shlex
import sys
import unittest
import xml.etree.ElementTree as ET
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'lib'))
from mosaic_uvm.regression import (campaign_status, finish_summary, license_unavailable,
    parameter_guard, parse_args, passed_test, require_simulator, run_simulation, verification_hashes)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vct.defaults import DEFAULTS
from vct.dependencies import DEPENDENCIES as NAMES
from vct.test_model import ModelTests
ROOT = Path(__file__).resolve().parents[4]
# Spec 8.18: the FIFO and RDU HDL assertions also run inside the tile.
ASSERTIONS = (ROOT/'src/val/basic/fifo/fifo_assertions.sv', ROOT/'src/val/basic/rdu/rdu_assertions.sv')


def assertion_defines(args):
    return ' '.join(f'+define+{name}' if args.sim == 'vcs' else f'-D{name}'
                    for name in ('MOSAIC_FIFO_ASSERTIONS', 'MOSAIC_RDU_ASSERTIONS'))
TEST_DIR = Path(__file__).resolve().parent
DEPENDENCIES = tuple(ROOT / f'src/rtl/{name}.sv' for name in NAMES)


def profile(label, **overrides):
    p = DEFAULTS | overrides
    from mosaic_uvm.tile_selection import DEFAULT_ENABLES
    for name, minimum in DEFAULT_ENABLES["VCT"].items():
        p[name] = overrides.get(name, int(p["FU_PROFILE"] >= minimum))
    p.setdefault('INPUT_ELASTIC_MASK', (1 << p['DATA_INPUT_PORTS']) - 1)
    p.setdefault('OUTPUT_ELASTIC_MASK', (1 << p['DATA_OUTPUT_PORTS']) - 1)
    return label, p


PROFILES = (
    profile('default'),
    *(profile(f'l{ln}_e{el}_fu{fu}', NUM_LANES=ln, ELEMENT_WIDTH=el,
        ACC_WIDTH=64 if el == 16 and fu == 2 else 32, WRITE_SLICE_WIDTH=min(8,el),
        FU_PROFILE=fu, SYNC_PROFILE=(ln + el + fu) % 3,
        BYPASS_PROFILE=(ln + fu) % 3, ASYNC_RESET=fu % 2)
      for ln, el, fu in product((2,4,8),(4,8,16),(0,1,2))
      if (ln,el,fu) != (4,8,1)),
    *(profile(f'protection{rf}_{control}', VRF_PROTECTION=rf, CONTROL_PROTECTION=control,
        FU_PROFILE=2, CONFIG_ASYNC=(rf + control) % 2,
        REGISTER_BYPASS=(rf + control) % 2, SYNC_PROFILE=2)
      for rf, control in product((0,1,2),repeat=2)),
    profile('latency0', LANE_LATENCY=0, MUL_LATENCY=0, MAC_LATENCY=0,
        REDUCTION_LATENCY=0, DOT_LATENCY=0, FU_PROFILE=2),
    profile('latency_max', LANE_LATENCY=4, MUL_LATENCY=3, MAC_LATENCY=4,
        REDUCTION_LATENCY=8, DOT_LATENCY=8, FU_PROFILE=2, REGISTER_BYPASS=1),
    profile('rf16', VRF_DEPTH=16, NUM_LANES=8, ELEMENT_WIDTH=4,
        WRITE_SLICE_WIDTH=4, CONFIG_WORD_COUNT=64),
    profile('odd_resources', VRF_DEPTH=3, PREDICATE_DEPTH=3, VECTOR_ACC_DEPTH=3,
        SCALAR_ACC_DEPTH=3, CONTEXT_DEPTH=3, DATA_INPUT_PORTS=3, DATA_OUTPUT_PORTS=3,
        VRF_READ_PORTS=3, VRF_WRITE_PORTS=2, RESULT_QUEUE_DEPTH=1, INPUT_FIFO_DEPTH=1,
        FU_PROFILE=2, BYPASS_PROFILE=2, SYNC_PROFILE=2),
    # Prototype profiles: the configuration matched to VectorCGRA, the same with narrow
    # metadata, and the register file mask cut.
    profile('matched', DATA_INPUT_PORTS=4, DATA_OUTPUT_PORTS=4, CONTEXT_DEPTH=8, VRF_DEPTH=16, ACC_WIDTH=16, CONFIG_WORD_COUNT=8, SUPPORT_CONTEXT_CHECKSUM=0, SUPPORT_TRACE=0, SYNC_PROFILE=0, INPUT_FIFO_DEPTH=1, RESULT_QUEUE_DEPTH=1, SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_MAC=0, SUPPORT_BROADCAST=0, SUPPORT_LANE_SELECT=0, FU_PROFILE=1, PREDICATE_DEPTH=1, VECTOR_ACC_DEPTH=1, SCALAR_ACC_DEPTH=1, SUPPORT_PERFORMANCE_COUNTERS=0),
    profile('matched_m19v4', DATA_INPUT_PORTS=4, DATA_OUTPUT_PORTS=4, CONTEXT_DEPTH=8, VRF_DEPTH=16, ACC_WIDTH=16, CONFIG_WORD_COUNT=8, SUPPORT_CONTEXT_CHECKSUM=0, SUPPORT_TRACE=0, SYNC_PROFILE=0, INPUT_FIFO_DEPTH=1, RESULT_QUEUE_DEPTH=1, SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_MAC=0, SUPPORT_BROADCAST=0, SUPPORT_LANE_SELECT=0, FU_PROFILE=1, PREDICATE_DEPTH=1, VECTOR_ACC_DEPTH=1, SCALAR_ACC_DEPTH=1, SUPPORT_PERFORMANCE_COUNTERS=0, DATA_METADATA_WIDTH=19, CONTEXT_VERSION_WIDTH=4),
    profile('rf_per_register', RF_MASK_PER_REGISTER=1),
    profile('matched_rf_per_register', DATA_INPUT_PORTS=4, DATA_OUTPUT_PORTS=4, CONTEXT_DEPTH=8, VRF_DEPTH=16, ACC_WIDTH=16, CONFIG_WORD_COUNT=8, SUPPORT_CONTEXT_CHECKSUM=0, SUPPORT_TRACE=0, SYNC_PROFILE=0, INPUT_FIFO_DEPTH=1, RESULT_QUEUE_DEPTH=1, SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_MAC=0, SUPPORT_BROADCAST=0, SUPPORT_LANE_SELECT=0, FU_PROFILE=1, PREDICATE_DEPTH=1, VECTOR_ACC_DEPTH=1, SCALAR_ACC_DEPTH=1, SUPPORT_PERFORMANCE_COUNTERS=0, RF_MASK_PER_REGISTER=1),
    profile('serialized_issue', OVERLAPPED_ISSUE=0),
    profile('matched_bi0', DATA_INPUT_PORTS=4, DATA_OUTPUT_PORTS=4, CONTEXT_DEPTH=8, VRF_DEPTH=16, ACC_WIDTH=16, CONFIG_WORD_COUNT=8, SUPPORT_CONTEXT_CHECKSUM=0, SUPPORT_TRACE=0, SYNC_PROFILE=0, INPUT_FIFO_DEPTH=1, RESULT_QUEUE_DEPTH=1, SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_MAC=0, SUPPORT_BROADCAST=0, SUPPORT_LANE_SELECT=0, FU_PROFILE=1, PREDICATE_DEPTH=1, VECTOR_ACC_DEPTH=1, SCALAR_ACC_DEPTH=1, SUPPORT_PERFORMANCE_COUNTERS=0, INPUT_BUFFER_DEPTH=0),
    profile('matched_b00', DATA_INPUT_PORTS=4, DATA_OUTPUT_PORTS=4, CONTEXT_DEPTH=8, VRF_DEPTH=16, ACC_WIDTH=16, CONFIG_WORD_COUNT=8, SUPPORT_CONTEXT_CHECKSUM=0, SUPPORT_TRACE=0, SYNC_PROFILE=0, INPUT_FIFO_DEPTH=1, RESULT_QUEUE_DEPTH=1, SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_MAC=0, SUPPORT_BROADCAST=0, SUPPORT_LANE_SELECT=0, FU_PROFILE=1, PREDICATE_DEPTH=1, VECTOR_ACC_DEPTH=1, SCALAR_ACC_DEPTH=1, SUPPORT_PERFORMANCE_COUNTERS=0, INPUT_BUFFER_DEPTH=0, OUTPUT_BUFFER_DEPTH=0),
    profile('vectorcgra_like', DATA_INPUT_PORTS=4, DATA_OUTPUT_PORTS=4, CONTEXT_DEPTH=8, VRF_DEPTH=16, ACC_WIDTH=16, CONFIG_WORD_COUNT=8, SUPPORT_CONTEXT_CHECKSUM=0, SUPPORT_TRACE=0, SYNC_PROFILE=0, INPUT_FIFO_DEPTH=1, RESULT_QUEUE_DEPTH=1, SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_MAC=0, SUPPORT_BROADCAST=0, SUPPORT_LANE_SELECT=0, FU_PROFILE=1, PREDICATE_DEPTH=1, VECTOR_ACC_DEPTH=1, SCALAR_ACC_DEPTH=1, SUPPORT_PERFORMANCE_COUNTERS=0, DATA_METADATA_WIDTH=19, CONTEXT_VERSION_WIDTH=4, SUPPORT_SPATIAL_TEMPORAL=0, SUPPORT_PREDICATED_TOKEN=0, REQUIRE_CANONICAL_FORMAT=0, BYPASS_PROFILE=0, OWNER_ID_WIDTH=4, KERNEL_ID_WIDTH=4, TILE_ID_WIDTH=3, ARCH_VERSION_WIDTH=1, CAPABILITY_ID_WIDTH=1, RUNTIME_TAG_WIDTH=4, PREDICATE_METADATA_WIDTH=3, CONFIG_QUEUE_DEPTH=1),
    profile('vectorcgra_like_b00', DATA_INPUT_PORTS=4, DATA_OUTPUT_PORTS=4, CONTEXT_DEPTH=8, VRF_DEPTH=16, ACC_WIDTH=16, CONFIG_WORD_COUNT=8, SUPPORT_CONTEXT_CHECKSUM=0, SUPPORT_TRACE=0, SYNC_PROFILE=0, INPUT_FIFO_DEPTH=1, RESULT_QUEUE_DEPTH=1, SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_MAC=0, SUPPORT_BROADCAST=0, SUPPORT_LANE_SELECT=0, FU_PROFILE=1, PREDICATE_DEPTH=1, VECTOR_ACC_DEPTH=1, SCALAR_ACC_DEPTH=1, SUPPORT_PERFORMANCE_COUNTERS=0, INPUT_BUFFER_DEPTH=0, OUTPUT_BUFFER_DEPTH=0, DATA_METADATA_WIDTH=19, CONTEXT_VERSION_WIDTH=4, SUPPORT_SPATIAL_TEMPORAL=0, SUPPORT_PREDICATED_TOKEN=0, REQUIRE_CANONICAL_FORMAT=0, BYPASS_PROFILE=0, OWNER_ID_WIDTH=4, KERNEL_ID_WIDTH=4, TILE_ID_WIDTH=3, ARCH_VERSION_WIDTH=1, CAPABILITY_ID_WIDTH=1, RUNTIME_TAG_WIDTH=4, PREDICATE_METADATA_WIDTH=3, CONFIG_QUEUE_DEPTH=1),
    profile('vectorcgra_like_bi0', DATA_INPUT_PORTS=4, DATA_OUTPUT_PORTS=4, CONTEXT_DEPTH=8, VRF_DEPTH=16, ACC_WIDTH=16, CONFIG_WORD_COUNT=8, SUPPORT_CONTEXT_CHECKSUM=0, SUPPORT_TRACE=0, SYNC_PROFILE=0, INPUT_FIFO_DEPTH=1, RESULT_QUEUE_DEPTH=1, SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_MAC=0, SUPPORT_BROADCAST=0, SUPPORT_LANE_SELECT=0, FU_PROFILE=1, PREDICATE_DEPTH=1, VECTOR_ACC_DEPTH=1, SCALAR_ACC_DEPTH=1, SUPPORT_PERFORMANCE_COUNTERS=0, INPUT_BUFFER_DEPTH=0, DATA_METADATA_WIDTH=19, CONTEXT_VERSION_WIDTH=4, SUPPORT_SPATIAL_TEMPORAL=0, SUPPORT_PREDICATED_TOKEN=0, REQUIRE_CANONICAL_FORMAT=0, BYPASS_PROFILE=0, OWNER_ID_WIDTH=4, KERNEL_ID_WIDTH=4, TILE_ID_WIDTH=3, ARCH_VERSION_WIDTH=1, CAPABILITY_ID_WIDTH=1, RUNTIME_TAG_WIDTH=4, PREDICATE_METADATA_WIDTH=3, CONFIG_QUEUE_DEPTH=1),
    profile('vectorcgra_like_bo0', DATA_INPUT_PORTS=4, DATA_OUTPUT_PORTS=4, CONTEXT_DEPTH=8, VRF_DEPTH=16, ACC_WIDTH=16, CONFIG_WORD_COUNT=8, SUPPORT_CONTEXT_CHECKSUM=0, SUPPORT_TRACE=0, SYNC_PROFILE=0, INPUT_FIFO_DEPTH=1, RESULT_QUEUE_DEPTH=1, SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_MAC=0, SUPPORT_BROADCAST=0, SUPPORT_LANE_SELECT=0, FU_PROFILE=1, PREDICATE_DEPTH=1, VECTOR_ACC_DEPTH=1, SCALAR_ACC_DEPTH=1, SUPPORT_PERFORMANCE_COUNTERS=0, OUTPUT_BUFFER_DEPTH=0, DATA_METADATA_WIDTH=19, CONTEXT_VERSION_WIDTH=4, SUPPORT_SPATIAL_TEMPORAL=0, SUPPORT_PREDICATED_TOKEN=0, REQUIRE_CANONICAL_FORMAT=0, BYPASS_PROFILE=0, OWNER_ID_WIDTH=4, KERNEL_ID_WIDTH=4, TILE_ID_WIDTH=3, ARCH_VERSION_WIDTH=1, CAPABILITY_ID_WIDTH=1, RUNTIME_TAG_WIDTH=4, PREDICATE_METADATA_WIDTH=3, CONFIG_QUEUE_DEPTH=1),
    profile('features_off', FU_PROFILE=0, SUPPORT_MUL=0, SUPPORT_MAC=0,
        SUPPORT_SATURATION=0, SUPPORT_MINMAX=0, SUPPORT_BROADCAST=0,
        SUPPORT_LANE_SELECT=0, SUPPORT_SPATIAL_TEMPORAL=0, SUPPORT_PREDICATED_TOKEN=0,
        SYNC_PROFILE=0, RDU_TOTAL_DELAY_ENTRIES=0, INPUT_FIFO_DEPTH=0),
    profile('padding_allowed', REQUIRE_CANONICAL_FORMAT=0),
    # Spec 9.2 cluster adapter geometry: common metadata passes through.
    profile('metadata_passthrough', METADATA_PASSTHROUGH=1, NUM_LANES=2, ELEMENT_WIDTH=16,
        ACC_WIDTH=32, FU_PROFILE=0, CONFIG_WORD_COUNT=8, DATA_METADATA_WIDTH=256),
    profile('slice1', NUM_LANES=8, ELEMENT_WIDTH=16, WRITE_SLICE_WIDTH=1,
        VRF_DEPTH=4, CONFIG_WORD_COUNT=64),
    profile('contexts2', CONTEXT_DEPTH=2),
    profile('contexts16', CONTEXT_DEPTH=16),
    profile('scheduled', SYNC_PROFILE=0, INPUT_BUFFER_DEPTH=0, OUTPUT_BUFFER_DEPTH=0,
        INPUT_ELASTIC_MASK=0, OUTPUT_ELASTIC_MASK=0),
    profile('power', SUPPORT_RETENTION=1, SUPPORT_POWER_OFF=1, CONFIG_ASYNC=1,
        CONTROL_PROTECTION=1, VRF_PROTECTION=1),
    # Spec 6.5/6.10.3 reduced-precision contexts selected by SUPPORTED_PRECISIONS.
    profile('precision_half', SUPPORTED_PRECISIONS=3),
    profile('precision_all_fu2', SUPPORTED_PRECISIONS=7, FU_PROFILE=2),
    profile('precision_all_e16', SUPPORTED_PRECISIONS=7, ELEMENT_WIDTH=16, ACC_WIDTH=64,
        FU_PROFILE=2, NUM_LANES=2, WRITE_SLICE_WIDTH=8),
    profile('precision_quarter_e8_l8', SUPPORTED_PRECISIONS=5, NUM_LANES=8, FU_PROFILE=1,
        SYNC_PROFILE=2),
    profile('precision_half_e4', SUPPORTED_PRECISIONS=3, NUM_LANES=8, ELEMENT_WIDTH=4,
        WRITE_SLICE_WIDTH=4, FU_PROFILE=2, CONFIG_WORD_COUNT=64),
    # Spec 7.4.2/7.4.4 optional operations selected by VECTOR_EXTENSION_PROFILE.
    profile('extension_reductions', VECTOR_EXTENSION_PROFILE=1),
    profile('extension_rearrange_e4_l8', VECTOR_EXTENSION_PROFILE=2, NUM_LANES=8,
        ELEMENT_WIDTH=4, WRITE_SLICE_WIDTH=4, CONFIG_WORD_COUNT=64),
    profile('extension_all_e16', VECTOR_EXTENSION_PROFILE=3, ELEMENT_WIDTH=16,
        ACC_WIDTH=64, NUM_LANES=2, FU_PROFILE=2, ASYNC_RESET=1, SYNC_PROFILE=2),
    profile('extension_all_fu0', VECTOR_EXTENSION_PROFILE=3, FU_PROFILE=0,
        BYPASS_PROFILE=0, SUPPORT_SATURATION=0, ASYNC_RESET=1),
    profile('extension_precision', VECTOR_EXTENSION_PROFILE=3, SUPPORTED_PRECISIONS=3,
        FU_PROFILE=2, CONTROL_PROTECTION=1),
    # Spec 7.4.2/chapter 12 FP16/BF16 dot product with a binary32 result.
    profile('fp_dot_e16', SUPPORT_FP_DOT=3, ELEMENT_WIDTH=16, ACC_WIDTH=64, NUM_LANES=2,
        FU_PROFILE=2),
    profile('fp_dot_bf16_l4', SUPPORT_FP_DOT=2, ELEMENT_WIDTH=16, ACC_WIDTH=40, NUM_LANES=4,
        FU_PROFILE=2, CONFIG_WORD_COUNT=64),
    profile('fp_dot_precision', SUPPORT_FP_DOT=1, SUPPORTED_PRECISIONS=3, ELEMENT_WIDTH=16,
        ACC_WIDTH=64, NUM_LANES=2, FU_PROFILE=2),
    # Spec 12.14 requantization with per-channel scales (FU 7).
    profile('requant', SUPPORT_REQUANT=1),
    profile('requant_e16_l2', SUPPORT_REQUANT=1, ELEMENT_WIDTH=16, ACC_WIDTH=40, NUM_LANES=2,
        FU_PROFILE=2, SUPPORT_SATURATION=0),
    profile('requant_e4_l8', SUPPORT_REQUANT=1, ELEMENT_WIDTH=4, ACC_WIDTH=12, NUM_LANES=8,
        WRITE_SLICE_WIDTH=4, CONFIG_WORD_COUNT=64),
    # binary32 vector operations (extension FU opcodes 16 to 27); FMAC reads port 2.
    profile('fp32', SUPPORT_FP32=1, ELEMENT_WIDTH=32, ACC_WIDTH=64, NUM_LANES=4,
        WRITE_SLICE_WIDTH=8, DATA_INPUT_PORTS=3, DATA_OUTPUT_PORTS=2, FU_PROFILE=1,
        BYPASS_PROFILE=2, CONFIG_WORD_COUNT=64),
    profile('fp32_ext_l2', SUPPORT_FP32=1, VECTOR_EXTENSION_PROFILE=3, ELEMENT_WIDTH=32,
        ACC_WIDTH=96, NUM_LANES=2, WRITE_SLICE_WIDTH=8, DATA_INPUT_PORTS=3, FU_PROFILE=2,
        CONFIG_WORD_COUNT=64, ASYNC_RESET=1, BYPASS_PROFILE=2),
    # Complex elements (extension FU opcodes 9 to 15); CMAC reads port 2.
    profile('complex', SUPPORT_COMPLEX=1, ELEMENT_WIDTH=16, ACC_WIDTH=40, NUM_LANES=4,
        WRITE_SLICE_WIDTH=8, DATA_INPUT_PORTS=3, DATA_OUTPUT_PORTS=2, FU_PROFILE=1,
        BYPASS_PROFILE=2, CONFIG_WORD_COUNT=64),
    profile('complex_ext_e8', SUPPORT_COMPLEX=1, VECTOR_EXTENSION_PROFILE=3, ELEMENT_WIDTH=8,
        ACC_WIDTH=24, NUM_LANES=2, WRITE_SLICE_WIDTH=8, DATA_INPUT_PORTS=3, FU_PROFILE=2,
        CONFIG_WORD_COUNT=64, ASYNC_RESET=1, BYPASS_PROFILE=2),
    # Microscaling dot products (DOT FU opcodes 3 to 8).
    profile('mx', SUPPORT_MX=1, FU_PROFILE=2, ELEMENT_WIDTH=8, ACC_WIDTH=32, NUM_LANES=4,
        WRITE_SLICE_WIDTH=8, BYPASS_PROFILE=2, CONFIG_WORD_COUNT=64),
    profile('mx_fp_dot_e16', SUPPORT_MX=1, SUPPORT_FP_DOT=3, FU_PROFILE=2, ELEMENT_WIDTH=16,
        ACC_WIDTH=64, NUM_LANES=2, WRITE_SLICE_WIDTH=8, CONFIG_WORD_COUNT=64, ASYNC_RESET=1),
    # Spec 8.10.1 per-operand RDU allocation (8 bits per operand).
    profile('rdu_alloc_skewed', RDU_ALLOCATION=0x0602),
    profile('rdu_alloc_large', RDU_TOTAL_DELAY_ENTRIES=12, RDU_ALLOCATION=0x0309, ASYNC_RESET=1),
    # Spec 8.9.3 context-selectable bypass timing.
    # Root clock gate of the body: same traffic, results and cycles as the free clock.
    profile('root_clock_gate', ROOT_CLOCK_GATE=1),
    profile('root_clock_gate_no_counters', ROOT_CLOCK_GATE=1, SUPPORT_PERFORMANCE_COUNTERS=0),
    profile('bypass_selectable', REGISTER_BYPASS=2, FU_PROFILE=2),
    profile('bypass_selectable_precision', REGISTER_BYPASS=2, SUPPORTED_PRECISIONS=3,
        SYNC_PROFILE=2, CONTROL_PROTECTION=1),
)
assert len(PROFILES) == len({n for n,_ in PROFILES})
BOOLS = ('SUPPORT_SPATIAL_TEMPORAL','SUPPORT_MUL','SUPPORT_MAC',
    'SUPPORT_SATURATION','SUPPORT_MINMAX','SUPPORT_BROADCAST','SUPPORT_LANE_SELECT',
    'SUPPORT_PREDICATED_TOKEN','REQUIRE_CANONICAL_FORMAT','METADATA_PASSTHROUGH','ASYNC_RESET')
POSITIVE = ('NUM_LANES','ELEMENT_WIDTH','ACC_WIDTH','VRF_DEPTH','VRF_READ_PORTS',
    'VRF_WRITE_PORTS','WRITE_SLICE_WIDTH','PREDICATE_DEPTH','VECTOR_ACC_DEPTH',
    'SCALAR_ACC_DEPTH','DATA_INPUT_PORTS','DATA_OUTPUT_PORTS','RESULT_QUEUE_DEPTH',
    'CONFIG_WORD_COUNT','CONTEXT_DEPTH')
INVALID = (
    *((f'{k.lower()}_{label}',{k:v}) for k in POSITIVE for label,v in (
        ('zero',0),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    *((f'{k.lower()}_{label}',{k:v}) for k in BOOLS for label,v in (
        ('two',2),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    *((f'{k.lower()}_{label}',{k:v}) for k in ('FU_PROFILE','BYPASS_PROFILE','SYNC_PROFILE',
        'VRF_PROTECTION','CONTROL_PROTECTION') for label,v in (
        ('bad',3),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    *((f'{k.lower()}_{label}',{k:v}) for k in ('LANE_LATENCY','MUL_LATENCY','MAC_LATENCY',
        'REDUCTION_LATENCY','DOT_LATENCY','RDU_TOTAL_DELAY_ENTRIES','INPUT_FIFO_DEPTH')
      for label,v in (('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    ('lane_count3',dict(NUM_LANES=3)), ('element_width7',dict(ELEMENT_WIDTH=7)),
    ('acc_width15',dict(ACC_WIDTH=15)), ('dot_width',dict(FU_PROFILE=2,ACC_WIDTH=16)),
    ('slice_nondivisor',dict(WRITE_SLICE_WIDTH=3)), ('slice_too_wide',dict(WRITE_SLICE_WIDTH=16)),
    ('lane_latency5',dict(LANE_LATENCY=5)), ('mul_misaligned',dict(MUL_LATENCY=2)),
    ('mac_misaligned',dict(MAC_LATENCY=2)), ('reduction_latency9',dict(REDUCTION_LATENCY=9)),
    ('dot_latency9',dict(DOT_LATENCY=9)), ('read_ports1',dict(VRF_READ_PORTS=1)),
    ('rdu_capacity',dict(RDU_TOTAL_DELAY_ENTRIES=1)),
    ('rdu_allocation_sum',dict(RDU_ALLOCATION=0x0303)),
    ('rdu_allocation_extra_channel',dict(RDU_ALLOCATION=0x010403)),
    ('rdu_allocation_without_rdu',dict(SYNC_PROFILE=2,RDU_ALLOCATION=0x0404)),
    ('rdu_allocation_x',dict(RDU_ALLOCATION="64'bx")),
    *((f'register_bypass_{label}',dict(REGISTER_BYPASS=v)) for label,v in (
        ('three',3),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    ('elastic_depth',dict(SYNC_PROFILE=2,INPUT_FIFO_DEPTH=0)),
    ('metadata_width',dict(DATA_METADATA_WIDTH=16)),
    *((f'supported_precisions_{label}',dict(SUPPORTED_PRECISIONS=v)) for label,v in (
        ('zero',0),('even',2),('eight',8),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    *((f'vector_extension_profile_{label}',dict(VECTOR_EXTENSION_PROFILE=v)) for label,v in (
        ('four',4),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    *((f'support_fp_dot_{label}',dict(SUPPORT_FP_DOT=v,ELEMENT_WIDTH=16,ACC_WIDTH=64,
        FU_PROFILE=2)) for label,v in (('four',4),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    *((f'support_requant_{label}',dict(SUPPORT_REQUANT=v)) for label,v in (
        ('two',2),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    *((f'support_fp32_{label}',dict(SUPPORT_FP32=v)) for label,v in (
        ('two',2),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    *((f'support_complex_{label}',dict(SUPPORT_COMPLEX=v)) for label,v in (
        ('two',2),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    ('support_complex_element_odd',dict(SUPPORT_COMPLEX=1,ELEMENT_WIDTH=5,ACC_WIDTH=12)),
    *((f'support_mx_{label}',dict(SUPPORT_MX=v,FU_PROFILE=2)) for label,v in (
        ('two',2),('negative',-1),('x',"32'bx"),('z',"32'bz"))),
    ('support_mx_without_dot',dict(SUPPORT_MX=1,FU_PROFILE=1)),
    ('support_mx_element4',dict(SUPPORT_MX=1,FU_PROFILE=2,ELEMENT_WIDTH=4,ACC_WIDTH=12)),
    ('support_fp32_element16',dict(SUPPORT_FP32=1,ELEMENT_WIDTH=16)),
    ('element32_without_fp32',dict(ELEMENT_WIDTH=32,ACC_WIDTH=64)),
    ('support_fp_dot_element8',dict(SUPPORT_FP_DOT=1,FU_PROFILE=2)),
    ('support_fp_dot_without_dot',dict(SUPPORT_FP_DOT=1,ELEMENT_WIDTH=16,ACC_WIDTH=64,
        FU_PROFILE=1)),
    ('vector_extension_acc_narrow',dict(VECTOR_EXTENSION_PROFILE=1,ELEMENT_WIDTH=16,ACC_WIDTH=32)),
    ('vector_extension_acc_l8',dict(VECTOR_EXTENSION_PROFILE=2,NUM_LANES=8,ACC_WIDTH=19,
        WRITE_SLICE_WIDTH=1,CONFIG_WORD_COUNT=64)),
    ('precision_quarter_e4',dict(SUPPORTED_PRECISIONS=5,ELEMENT_WIDTH=4,NUM_LANES=8,
        WRITE_SLICE_WIDTH=4,CONFIG_WORD_COUNT=64)),
)


def hashes(rtl):
    reused = {f'reused/{folder}/{path.name}': hashlib.sha256(path.read_bytes()).hexdigest()
              for folder in ('bct','tile_shell')
              for path in (TEST_DIR.parent / folder).glob('*.py')}
    return dict(rtl_sha256=hashlib.sha256(rtl.read_bytes()).hexdigest(),
        dependency_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in DEPENDENCIES},
        verification_sha256=verification_hashes(TEST_DIR) | reused)


def run_profile(task):
    args, build, rtl, index, name, p = task
    print('Running', name, flush=True)
    prefix = '-Pvct.' if args.sim == 'icarus' else '-pvalue+vct.'
    values = p.copy()
    for name_mask, port_count in (('INPUT_ELASTIC_MASK','DATA_INPUT_PORTS'),('OUTPUT_ELASTIC_MASK','DATA_OUTPUT_PORTS')):
        values[name_mask] = f"{p[port_count]}'d{p[name_mask]}"
    flags = ' '.join(shlex.quote(f'{prefix}{k}={v}') for k,v in values.items())
    result, log, results, coverage = run_simulation(args, ROOT, TEST_DIR, 'vct',
        'test_vct','VctTest',build/name,' '.join(map(str,(*DEPENDENCIES,rtl,*ASSERTIONS))),
        parameters=p,compile_args=f'{args.compile_args} {flags} {assertion_defines(args)}',environment={
            **{f'VCT_{k}':str(v) for k,v in p.items()},
            'VCT_SEED':str(args.seed+index),'VCT_RANDOM_CYCLES':str(args.random_cycles)})
    row = dict(name=name,parameters=p,status='FAIL',log=str(log))
    try:
        if result.returncode: raise ValueError(f'make exited {result.returncode}')
        passed_test(results,'VctTest','test_vct')
        data = json.loads(coverage.read_text())
        if (data['status'] != 'PASS' or data['parameters'] != p | dict(DATA_WIDTH=p['NUM_LANES'] * p['ACC_WIDTH'], PREDICATE_WIDTH=p['NUM_LANES']) or not data['goals'] or
            not all(data['goals'].values()) or data['random_transactions'] != args.random_cycles or
            data['seed'] != args.seed+index or data['hdl_assertions'] != 'NOT_RUN'):
            raise ValueError('Coverage or configuration mismatch')
        row.update(data,name=name,log=str(log),coverage=str(coverage))
    except (OSError,ValueError,KeyError,ET.ParseError) as error:
        row['error'] = str(error)
        if license_unavailable(log.read_text()): row['status'] = 'NOT_RUN'
        print('\n'.join(log.read_text().splitlines()[-24:]),flush=True)
    print(name,row['status'],flush=True)
    return row


def main():
    args = parse_args('vct',__doc__,profiles=[n for n,_ in PROFILES],
        seed=20261025,rtl_category='mosaic_blocks')
    build,rtl = args.build_dir.resolve(),args.rtl.resolve()
    build.mkdir(parents=True,exist_ok=True)
    summary = dict(status='NOT_RUN',framework='PyUVM',simulator=args.sim,profiles=[],parameter_checks=[],
        validation_mode='Python-only',synthesis='Design Compiler (deferred)',
        started_at_utc=datetime.now(timezone.utc).isoformat())
    try:
        before=hashes(rtl)
        summary.update(before)
        with (build/'python_model_tests.log').open('w') as log:
            result=unittest.TextTestRunner(stream=log).run(unittest.defaultTestLoader.loadTestsFromTestCase(ModelTests))
        summary['python_model_checks']=dict(status='PASS' if result.wasSuccessful() else 'FAIL',tests=result.testsRun)
        if not result.wasSuccessful(): raise ValueError('Python model checks failed')
        require_simulator(args)
        jobs=int(os.getenv('VCT_JOBS','4' if args.sim=='icarus' else '1'))
        if not 1 <= jobs <= 32: raise ValueError('VCT_JOBS must be between 1 and 32')
        tasks=[(args,build,rtl,i,n,p) for i,(n,p) in enumerate(PROFILES) if not args.case or n in args.case]
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            summary['profiles']=list(pool.map(run_profile,tasks))
        summary['parameter_checks']=[parameter_guard(args,build,rtl,'vct',n,p,
            'vct_parameters_must_be_valid',dependencies=DEPENDENCIES) for n,p in INVALID]
        summary['parameter_checks'].append(parameter_guard(args,build,rtl,'vct',
            'context_image_capacity',{'CONFIG_WORD_COUNT':1},
            'vct_context_image_must_fit',dependencies=DEPENDENCIES))
        summary['sources_stable']=before==hashes(rtl)
        complete=len(summary['profiles'])==(len(set(args.case)) if args.case else len(PROFILES))
        summary['status']=campaign_status((*summary['profiles'],*summary['parameter_checks'],
            summary['python_model_checks']),complete and summary['sources_stable'])
    except (OSError,ValueError) as error:
        summary['error']=str(error)
    finally:
        finish_summary(build/'summary.json',summary,'VCT')
    return 0 if summary['status']=='PASS' else 1

if __name__=='__main__':
    sys.exit(main())
