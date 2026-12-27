"""Repository-local CPT v1 public dimensions and field encodings."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tile_units import UNIT_DEFAULTS, resolve_units, unit_defaults

DEFAULTS = {'TILE_ID': 0,
 'TILE_ID_WIDTH': 16,
 'ARCH_VERSION_WIDTH': 16,
 'CAPABILITY_ID_WIDTH': 32,
 'SHELL_DATA_WIDTH': 64,
 'DATA_METADATA_WIDTH': 128,
 'DATA_INPUT_PORTS': 2,
 'DATA_OUTPUT_PORTS': 1,
 'INPUT_BUFFER_DEPTH': 1,
 'OUTPUT_BUFFER_DEPTH': 1,
 'PREDICATE_WIDTH': 8,
 'PREDICATE_METADATA_WIDTH': 64,
 'PREDICATE_INPUT_PORTS': 2,
 'PREDICATE_OUTPUT_PORTS': 2,
 'EVENT_WIDTH': 256,
 'EVENT_INPUT_PORTS': 1,
 'EVENT_OUTPUT_PORTS': 1,
 'CONTEXT_DEPTH': 4,
 'CONFIG_DATA_WIDTH': 64,
 'CONTEXT_CHECKSUM_WIDTH': 32,
 'SUPPORT_CONTEXT_CHECKSUM': 1,
 'CONFIG_ASYNC': 0,
 'CONFIG_QUEUE_DEPTH': 4,
 'OWNER_ID_WIDTH': 16,
 'KERNEL_ID_WIDTH': 16,
 'CONTEXT_VERSION_WIDTH': 16,
 'RUNTIME_TAG_WIDTH': 8,
 'STALL_REASON_WIDTH': 8,
 'ERROR_CODE_WIDTH': 8,
 'TRACE_WIDTH': 64,
 'SUPPORT_TRACE': 0,
 'SUPPORT_RETENTION': 0,
 'SUPPORT_POWER_OFF': 0,
 'CONTEXT_PROTECTION': 0,
 'CONTROL_PROTECTION': 0,
 'ASYNC_RESET': 0,
 'CHANNEL_TIMEOUT_CYCLES': 0,
 'ERROR_DISABLE_THRESHOLD': 0,
 'PREDICATE_LANES': 8,
 'PREDICATE_DEPTH': 8,
 'EVENT_RECORD_WIDTH': 256,
 'CONTROL_WIDTH': 32,
 'CONTROL_REGISTER_DEPTH': 8,
 'FU_PROFILE': 1,
 'MAX_LOOP_DEPTH': 4,
 'INDEX_WIDTH': 32,
 'TRIP_COUNT_WIDTH': 32,
 'LINEAR_COUNT_WIDTH': 64,
 'LOOP_II_WIDTH': 8,
 'LOOP_EXPORT_LEVELS': 1,
 'NUM_EVENTS': 16,
 'EVENT_COUNT_WIDTH': 4,
 'NUM_EVENT_NAMESPACES': 1,
 'MAX_EVENT_SOURCES': 16,
 'EVENT_INPUT_FIFO_DEPTH': 8,
 'EVENT_OUTPUT_FIFO_DEPTH': 8,
 'NUM_WAIT_SLOTS': 4,
 'WAIT_RESULT_QUEUE_DEPTH': 4,
 'NUM_BARRIERS': 4,
 'MAX_PARTICIPANTS': 16,
 'BARRIER_RELEASE_QUEUE_DEPTH': 4,
 'BARRIER_GENERATION_WIDTH': 4,
 'ACTION_QUEUE_DEPTH': 8,
 'ACTION_RESPONSE_DEPTH': 8,
 'MAX_OUTSTANDING_ACTIONS': 4,
 'ACTION_TAG_WIDTH': 8,
 'EVENT_SEQUENCE_WIDTH': 16,
 'TIMEOUT_COUNTER_WIDTH': 32,
 'MAX_PRIORITY_BURST': 8,
 'SUPPORT_CONTEXT_COORDINATION': 1,
 'SUPPORT_CLUSTER_LIFECYCLE': 1,
 'SUPPORT_TIMEOUT': 1,
 'SUPPORT_CHECKPOINT': 0,
 'SUPPORT_PREDICATED_TOKEN': 1,
 'REQUIRE_CANONICAL_FORMAT': 1,
 'PREDICATE_PROTECTION': 0,
 'EVENT_PROTECTION': 0,
 'CONFIG_WORD_COUNT': 17}
PORTS = {'i_clk': ('Input', '1'),
 'i_rstb': ('Input', '1'),
 'i_cfg_clk': ('Input', '1'),
 'i_cfg_rstb': ('Input', '1'),
 'i_test_enable': ('Input', '1'),
 'i_scan_enable': ('Input', '1'),
 'o_body_clock_enable': ('Output', '1'),
 'o_monitor_clock_enable': ('Output', '1'),
 'i_data_in_valid': ('Input', 'NI'),
 'o_data_in_ready': ('Output', 'NI'),
 'i_data_in_payload': ('Input', 'NI*D'),
 'i_data_in_metadata': ('Input', 'NI*M'),
 'o_data_out_valid': ('Output', 'NO'),
 'i_data_out_ready': ('Input', 'NO'),
 'o_data_out_payload': ('Output', 'NO*D'),
 'o_data_out_metadata': ('Output', 'NO*M'),
 'i_predicate_in_valid': ('Input', 'PI'),
 'o_predicate_in_ready': ('Output', 'PI'),
 'i_predicate_in_payload': ('Input', 'PI*P'),
 'i_predicate_in_metadata': ('Input', 'PI*PM'),
 'o_predicate_out_valid': ('Output', 'PO'),
 'i_predicate_out_ready': ('Input', 'PO'),
 'o_predicate_out_payload': ('Output', 'PO*P'),
 'o_predicate_out_metadata': ('Output', 'PO*PM'),
 'i_event_in_valid': ('Input', 'EI'),
 'o_event_in_ready': ('Output', 'EI'),
 'i_event_in_payload': ('Input', 'E*EI'),
 'o_event_out_valid': ('Output', 'EO'),
 'i_event_out_ready': ('Input', 'EO'),
 'o_event_out_payload': ('Output', 'E*EO'),
 'i_cfg_request_valid': ('Input', '1'),
 'o_cfg_request_ready': ('Output', '1'),
 'i_cfg_request_command': ('Input', '3'),
 'i_cfg_request_tile_id': ('Input', 'TI'),
 'i_cfg_request_owner_id': ('Input', 'O'),
 'i_cfg_request_context_id': ('Input', 'CI'),
 'i_cfg_request_word_index': ('Input', 'WI'),
 'i_cfg_request_write_data': ('Input', 'W'),
 'i_cfg_request_write_strobe': ('Input', 'BY'),
 'i_cfg_request_expected_crc': ('Input', '32'),
 'i_cfg_request_tag': ('Input', 'T'),
 'o_cfg_response_valid': ('Output', '1'),
 'i_cfg_response_ready': ('Input', '1'),
 'o_cfg_response_command': ('Output', '3'),
 'o_cfg_response_context_id': ('Output', 'CI'),
 'o_cfg_response_read_data': ('Output', 'W'),
 'o_cfg_response_context_version': ('Output', 'V'),
 'o_cfg_response_crc': ('Output', '32'),
 'o_cfg_response_error': ('Output', '1'),
 'o_cfg_response_error_code': ('Output', 'ER'),
 'o_cfg_response_tag': ('Output', 'T'),
 'i_runtime_request_valid': ('Input', '1'),
 'o_runtime_request_ready': ('Output', '1'),
 'i_runtime_request_command': ('Input', '3'),
 'i_runtime_request_owner_id': ('Input', 'O'),
 'i_runtime_request_kernel_id': ('Input', 'K'),
 'i_runtime_request_context_id': ('Input', 'CI'),
 'i_runtime_request_tag': ('Input', 'T'),
 'o_runtime_response_valid': ('Output', '1'),
 'i_runtime_response_ready': ('Input', '1'),
 'o_runtime_response_command': ('Output', '3'),
 'o_runtime_response_state': ('Output', '4'),
 'o_runtime_response_error': ('Output', '1'),
 'o_runtime_response_error_code': ('Output', 'ER'),
 'o_runtime_response_tag': ('Output', 'T'),
 'i_power_request_valid': ('Input', '1'),
 'o_power_request_ready': ('Output', '1'),
 'i_power_request_state': ('Input', '3'),
 'o_power_response_valid': ('Output', '1'),
 'i_power_response_ready': ('Input', '1'),
 'o_power_response_state': ('Output', '3'),
 'o_power_response_error': ('Output', '1'),
 'o_power_response_error_code': ('Output', 'ER'),
 'o_body_save': ('Output', '1'),
 'i_body_save_done': ('Input', '1'),
 'o_body_restore': ('Output', '1'),
 'i_body_restore_done': ('Input', '1'),
 'o_body_isolate': ('Output', '1'),
 'i_body_isolation_ack': ('Input', '1'),
 'o_body_power_enable': ('Output', '1'),
 'i_body_power_good': ('Input', '1'),
 'o_status_tile_id': ('Output', 'TI'),
 'o_status_tile_class': ('Output', '3'),
 'o_status_arch_version': ('Output', 'AV'),
 'o_status_capability_id': ('Output', 'CP'),
 'o_status_execution_state': ('Output', '4'),
 'o_status_power_state': ('Output', '3'),
 'o_status_stall_reasons': ('Output', 'S'),
 'o_status_active_context': ('Output', 'CI'),
 'o_status_context_version': ('Output', 'V'),
 'o_status_owner_id': ('Output', 'O'),
 'o_status_kernel_id': ('Output', 'K'),
 'o_status_context_valid': ('Output', 'C'),
 'o_status_busy': ('Output', '1'),
 'o_status_idle': ('Output', '1'),
 'o_status_quiescent': ('Output', '1'),
 'o_status_error': ('Output', '1'),
 'o_status_fatal_error': ('Output', '1'),
 'o_status_error_code': ('Output', 'ER'),
 'i_debug_request_valid': ('Input', '1'),
 'o_debug_request_ready': ('Output', '1'),
 'i_debug_request_write': ('Input', '1'),
 'i_debug_request_owner_id': ('Input', 'O'),
 'i_debug_request_privileged': ('Input', '1'),
 'i_debug_request_address': ('Input', '8'),
 'i_debug_request_write_data': ('Input', 'W'),
 'i_debug_request_write_strobe': ('Input', 'BY'),
 'o_debug_response_valid': ('Output', '1'),
 'i_debug_response_ready': ('Input', '1'),
 'o_debug_response_read_data': ('Output', 'W'),
 'o_debug_response_error': ('Output', '1'),
 'o_trace_valid': ('Output', '1'),
 'i_trace_ready': ('Input', '1'),
 'o_trace_data': ('Output', 'TR')}


DEFAULTS.update(unit_defaults("CPT"))

def profile(**overrides):
    """Derive dependent widths from one source of public parameter truth."""
    p=resolve_units("CPT", DEFAULTS | overrides, overrides)
    p['PREDICATE_WIDTH']=overrides.get('PREDICATE_WIDTH',p['PREDICATE_LANES'])
    p['EVENT_WIDTH']=overrides.get('EVENT_WIDTH',p['EVENT_RECORD_WIDTH'])
    p['CONFIG_WORD_COUNT']=overrides.get('CONFIG_WORD_COUNT',(512+p['MAX_LOOP_DEPTH']*
        (3*p['INDEX_WIDTH']+p['TRIP_COUNT_WIDTH']+5)+63)//64)
    p.setdefault('INPUT_ELASTIC_MASK',(1<<p['DATA_INPUT_PORTS'])-1)
    p.setdefault('OUTPUT_ELASTIC_MASK',(1<<p['DATA_OUTPUT_PORTS'])-1)
    return validate(p)


def validate(p):
    for name in UNIT_DEFAULTS["CPT"]:
        if p[name] not in (0, 1):
            raise ValueError(f"{name} must be Boolean")
    """Reject capabilities without an implemented, verified native composition."""
    fixed=dict(SHELL_DATA_WIDTH=64,CONTROL_WIDTH=32,DATA_METADATA_WIDTH=128,
        CONFIG_DATA_WIDTH=64,EVENT_RECORD_WIDTH=256,EVENT_WIDTH=256,
        DATA_INPUT_PORTS=2,DATA_OUTPUT_PORTS=1,PREDICATE_METADATA_WIDTH=64,
        EVENT_INPUT_PORTS=1,EVENT_OUTPUT_PORTS=1,OWNER_ID_WIDTH=16,KERNEL_ID_WIDTH=16,
        CONTEXT_VERSION_WIDTH=16,STALL_REASON_WIDTH=8,ERROR_CODE_WIDTH=8,
        ASYNC_RESET=0,NUM_EVENT_NAMESPACES=1,
        LINEAR_COUNT_WIDTH=64,LOOP_II_WIDTH=8,BARRIER_GENERATION_WIDTH=4,
        ACTION_TAG_WIDTH=8,EVENT_SEQUENCE_WIDTH=16,TIMEOUT_COUNTER_WIDTH=32,
        SUPPORT_RETENTION=0,SUPPORT_POWER_OFF=0,PREDICATE_PROTECTION=0,CONTROL_PROTECTION=0,
        TILE_ID_WIDTH=16,ARCH_VERSION_WIDTH=16,CAPABILITY_ID_WIDTH=32,
        RUNTIME_TAG_WIDTH=8,TRACE_WIDTH=64,CONTEXT_CHECKSUM_WIDTH=32,
        SUPPORT_CONTEXT_CHECKSUM=1)
    for key,value in fixed.items():
        if p[key]!=value:raise ValueError(f'{key} requires {value}')
    # The local input-source directory size does not constrain this tile's ID.
    # Native event records carry an eight-bit producer ID.
    ranges=dict(TILE_ID=(0,255),CONFIG_QUEUE_DEPTH=(2,16),PREDICATE_LANES=(1,16),PREDICATE_DEPTH=(2,16),
        PREDICATE_INPUT_PORTS=(1,2),PREDICATE_OUTPUT_PORTS=(1,4),CONTEXT_DEPTH=(1,16),
        CONTROL_REGISTER_DEPTH=(4,16),FU_PROFILE=(0,1),MAX_LOOP_DEPTH=(1,4),
        INDEX_WIDTH=(4,32),TRIP_COUNT_WIDTH=(2,32),NUM_EVENTS=(1,16),
        EVENT_COUNT_WIDTH=(1,8),MAX_EVENT_SOURCES=(1,16),NUM_WAIT_SLOTS=(1,4),
        NUM_BARRIERS=(1,4),MAX_PARTICIPANTS=(1,16),MAX_OUTSTANDING_ACTIONS=(1,8),
        ACTION_QUEUE_DEPTH=(p['MAX_OUTSTANDING_ACTIONS'],16),
        ACTION_RESPONSE_DEPTH=(p['MAX_OUTSTANDING_ACTIONS'],16),MAX_PRIORITY_BURST=(1,16),
        LOOP_EXPORT_LEVELS=(1,p['MAX_LOOP_DEPTH']),INPUT_BUFFER_DEPTH=(1,4),
        OUTPUT_BUFFER_DEPTH=(1,4),EVENT_INPUT_FIFO_DEPTH=(1,16),
        EVENT_OUTPUT_FIFO_DEPTH=(1,16),WAIT_RESULT_QUEUE_DEPTH=(1,16),
        BARRIER_RELEASE_QUEUE_DEPTH=(1,16),CONTROL_PROTECTION=(0,2),
        CONTEXT_PROTECTION=(0,2),EVENT_PROTECTION=(0,1))
    for key,(low,high) in ranges.items():
        if not isinstance(p[key],int) or not low<=p[key]<=high:
            raise ValueError(f'{key} outside {low}..{high}')
    for key in ('SUPPORT_CONTEXT_COORDINATION','SUPPORT_CLUSTER_LIFECYCLE',
                'SUPPORT_TIMEOUT','SUPPORT_PREDICATED_TOKEN','REQUIRE_CANONICAL_FORMAT',
                'CONFIG_ASYNC','SUPPORT_TRACE','SUPPORT_CHECKPOINT'):
        if p[key] not in (0,1):raise ValueError(f'{key} must be Boolean')
    # The migration checkpoint is a coordinated lifecycle action.
    if p['SUPPORT_CHECKPOINT'] and not (p['SUPPORT_CLUSTER_LIFECYCLE'] and p['ENABLE_ACTIONS']):
        raise ValueError('SUPPORT_CHECKPOINT requires cluster lifecycle actions')
    expected=(512+p['MAX_LOOP_DEPTH']*(3*p['INDEX_WIDTH']+p['TRIP_COUNT_WIDTH']+5)+63)//64
    if p['CONFIG_WORD_COUNT']!=expected:raise ValueError('Incomplete context geometry')
    if p['PREDICATE_WIDTH']!=p['PREDICATE_LANES']:raise ValueError('Predicate lane mismatch')
    if p['CONFIG_ASYNC'] and p['CONFIG_QUEUE_DEPTH'] & (p['CONFIG_QUEUE_DEPTH']-1):
        raise ValueError('Asynchronous configuration queue requires a power of two')
    if p.get('INPUT_ELASTIC_MASK',3)!=3 or p.get('OUTPUT_ELASTIC_MASK',1)!=1:
        raise ValueError('CPT uses elastic shell channels')
    return p


FIELDS = dict(magic=(0,16), command_class=(16,4), lane_mask=(32,16),
    predicate_route=(48,16), event_enable=(64,16), epoch=(80,16), timeout=(96,32),
    targets=(128,16), package_version=(144,16), route_version=(160,16),
    loop_depth=(176,8), loop_ii=(184,8), loop_export=(192,8), loop_event=(200,8),
    command_limit=(208,32), sequence_enable=(240,1), terminal_context=(241,1),
    next_context=(248,8), allowed_classes=(256,8), register_type=(264,8))

META = dict(command_class=(32,4), opcode=(36,4), source_a=(40,4), source_b=(44,4),
    destination=(48,4), write_enable=(52,1), signed=(53,1), predicate_enable=(54,1),
    false_token=(55,1), rf_a=(56,1), rf_b=(57,1), predicate_load=(58,1),
    consume=(59,1), auxiliary=(60,1), predicate_port=(61,1), mask=(64,16), object_id=(80,8), sub_id=(88,8), tag=(96,8),
    generation=(104,4), participant=(108,8), register_type=(116,4), terminal=(120,1))

RECORD = dict(kind=(32,4), opcode=(36,4), event_id=(40,8), source=(48,8),
    namespace=(56,4), flags=(60,4), owner=(64,16), context_version=(80,16),
    epoch=(96,16), sequence=(112,16), tag=(128,8), participants=(136,16),
    package_version=(152,16), route_version=(168,16), payload=(184,64))
