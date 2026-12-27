"""Publish the actual CPT composition and its reproducible source hashes."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timing_classes import annotate, summary  # noqa: E402
from buffer_attributes import basic_fifo, rdu_allocation, reliability, shell_buffers, tile_queue  # noqa: E402,F401
from cpt_contract import profile, validate, FIELDS, META, RECORD
from cpt_sources import SOURCES

ROOT=Path(__file__).resolve().parents[3]
COMMANDS=('PREDICATE','COMPARE','LOOP_CONFIG','LOOP_CONTROL','EVENT','BARRIER','ACTION',
    'STATUS','DISPATCH')
COUNTERS=('idle_monitor_cycles','issue','retire','decode_errors','wait_completions',
    'barrier_releases','delivered_iterations','processed_ingress','rejected_ingress',
    'action_timeouts','command_engine_cycles','predicate_operations','event_posts',
    'event_acknowledgements','barrier_arrivals','event_records_out')


def baseline(p):
    """Spec 6.12 items that complete the local CPT ABI description."""
    classes=[0,1,2,3,4,5,7]+([6] if p['FU_PROFILE'] else [])
    return dict(
        tile_class='CPT',tile_id=p['TILE_ID'],variant=('CPT-Local','CPT-Cluster')[p['FU_PROFILE']],
        supported_operations={str(n):COMMANDS[n] for n in sorted(classes)},
        datatypes=dict(predicates=f"{p['PREDICATE_LANES']}-lane Boolean vectors",
            compare='32-bit signed or unsigned integers',
            loop_indices=f"{p['INDEX_WIDTH']}-bit signed, {p['TRIP_COUNT_WIDTH']}-bit trip counts",
            control_registers=f"{p['CONTROL_WIDTH']}-bit typed values (types 1..6)"),
        timing=dict(
            latency='command: execute, optional native wait, retire; native engines report '
                    'completion through accepted/rejected pulses',
            initiation_interval='one reserved command at a time; event/loop/action engines '
                                'run concurrently',
            loop_initiation_interval=f"configurable, {p['LOOP_II_WIDTH']}-bit loop_ii",
            precision_dependent_latency=False,
            context_switch='quiet boundary after waits, barriers and actions resolve'),
        storage=dict(
            predicate_registers=dict(depth=p['PREDICATE_DEPTH'],width=p['PREDICATE_LANES'],
                                     protection=p['PREDICATE_PROTECTION']),
            control_registers=dict(depth=p['CONTROL_REGISTER_DEPTH'],width=p['CONTROL_WIDTH']),
            loop_counters=dict(levels=p['MAX_LOOP_DEPTH'],index_width=p['INDEX_WIDTH']),
            events=dict(count=p['NUM_EVENTS'],count_width=p['EVENT_COUNT_WIDTH'],
                        wait_slots=p['NUM_WAIT_SLOTS'],protection=p['EVENT_PROTECTION']),
            barriers=dict(count=p['NUM_BARRIERS'],participants=p['MAX_PARTICIPANTS']),
            event_fifos=dict(input=p['EVENT_INPUT_FIFO_DEPTH'],output=p['EVENT_OUTPUT_FIFO_DEPTH']),
            context_depth=p['CONTEXT_DEPTH']),
        result_destinations=['data output (command results, loop frames)','predicate registers',
            'predicate outputs','control registers','event output records'],
        ports=dict(
            data_in=dict(count=p['DATA_INPUT_PORTS'],width=p['SHELL_DATA_WIDTH'],
                         metadata=p['DATA_METADATA_WIDTH'],backpressure=True),
            data_out=dict(count=p['DATA_OUTPUT_PORTS'],width=p['SHELL_DATA_WIDTH'],
                          metadata=p['DATA_METADATA_WIDTH'],backpressure=True),
            predicate_in=dict(count=p['PREDICATE_INPUT_PORTS'],width=p['PREDICATE_WIDTH']),
            predicate_out=dict(count=p['PREDICATE_OUTPUT_PORTS'],width=p['PREDICATE_WIDTH']),
            event_in=dict(count=p['EVENT_INPUT_PORTS'],width=p['EVENT_WIDTH']),
            event_out=dict(count=p['EVENT_OUTPUT_PORTS'],width=p['EVENT_WIDTH']),
            configuration=dict(width=p['CONFIG_DATA_WIDTH'],shared_with_data=False),
            routing='static; events carry shell envelopes with per-source sequence numbers'),
        synchronization=dict(kind='elastic command join; event waits and barriers',
            event_sequence_width=p['EVENT_SEQUENCE_WIDTH']),
        execution_modes=['static spatial','spatial temporal','predicated','event-controlled',
            'data-driven (elastic)'],
        low_power=dict(
            clock_gating='body clock enabled only while commands, native engines, egress or '
                         'timeouts need it; counter 0 observes gated idle cycles',
            operand_isolation='compare ALU and predicate unit enabled only on their command',
            precision_gating='not applicable (control)',
            lane_gating='lane_mask selects active predicate lanes',
            writeback_gating='false predicates suppress register and predicate writes',
            idle_states=['no command','waiting for event','waiting for barrier',
                         'waiting for downstream','completed']),
        counters={f'0x{0x80+n:02x}':name for n,name in enumerate(COUNTERS)},
        legal_configuration=[
            'magic and schema match; reserved bits zero',
            'loop levels bounded: nonzero step for nonzero trips, depth within MAX_LOOP_DEPTH',
            'command class/opcode legal for the profile; lane mask within PREDICATE_LANES',
            'predicate/register sources owned by the active context and version',
            'event, wait-slot and barrier ids in range; participants within MAX_PARTICIPANTS',
            'actions only with FU_PROFILE and the enabled lifecycle/coordination features'],
        reference_model='src/val/mosaic_blocks/cpt/model.py',
        rtl_generation=dict(top='src/rtl/mosaic_blocks/cpt.sv',
                            sources=[f'src/rtl/{name}.sv' for name in SOURCES]),
        verification=dict(regression='make cpt-regression'),
        characterization=dict(area='NOT_RUN',timing='NOT_RUN',power='NOT_RUN',
                              synthesis='Design Compiler (deferred)'))


def generate(parameters,output):
    p=validate(parameters)
    result=dict(schema='mosaic-cpt-local-v1',parameters=p,
        inventory=['tile_shell', 'register_file', 'round_robin_arbiter', 'tile_shell_queue',
            'performance_counters', 'packer', 'stream_join'] +
            (['predicate_unit', 'scalar_alu'] if p['ENABLE_PREDICATE'] else []) +
            (['loop_controller'] if p['ENABLE_LOOP_CONTROLLER'] else []) +
            (['event_barrier'] if p['ENABLE_EVENT_BARRIER'] else []) +
            (['tagged_actions', 'timeout_counters'] if p['ENABLE_ACTIONS'] else []),
        issue=dict(slots_per_cycle=1,execution='one reserved command; concurrent native event/loop/action engines',
            ordering='command acceptance order; independent egress class arbitration'),
        context_fields=FIELDS,command_metadata=META,event_fields=RECORD,
        connectivity=[['tile_shell.data','stream_join','command_slot'],
            ['command_slot','predicate_unit/scalar_alu/register_file'],
            ['command_slot','event_barrier/loop_controller/tagged_actions'],
            ['tile_shell.events','event_input_fifo','sequence_checker','event_barrier/actions'],
            ['loop_controller','packer','tile_shell.data'],
            ['native_sources','class_queues','bounded_arbiter','event_fifo','tile_shell.events'],
            ['tile_shell.public_final_delivery','loop_controller.iteration_ready']],
        actual_action_reservations=p['MAX_OUTSTANDING_ACTIONS'] if p['ENABLE_ACTIONS'] else 0,
        event_record_bits=256,event_policy='shell envelope; exact per-source sequence; no sequence wrap within an epoch',
        action_policy='safe-point collection plus authoritative commit; timeout queries without replay',
        loop_policy='header and selected index/ordinal beats; advance after final public delivery',
        unsupported=['CPT-Adaptive/checkpoint','multiple namespaces','predicate-file and body-control protection',
            'retention/power-off','asynchronous body reset'],
        signoff=dict(python_simulation='see regression summary',synthesis='Design Compiler (deferred)',
            lint='NOT_RUN',formal='NOT_RUN',physical='NOT_RUN',power='NOT_RUN'))
    result.update(baseline(p))
    classes = dict(predicate_unit='C1', scalar_alu='C1', loop_controller='CI',
                   event_barrier='CE', tagged_actions='CE', timeout_counters='CI')
    result['timing_classes'] = summary(**{u: c for u, c in classes.items()
                                          if u in result['inventory']},
                                       dispatch='CE', status='C1')
    # Spec 8.7.1 FIFO attributes.
    result['reliability'] = reliability(p)
    result['buffers'] = [*shell_buffers(p, p['SHELL_DATA_WIDTH']),
        tile_queue(p['EVENT_INPUT_FIFO_DEPTH'], p['EVENT_WIDTH'],
                   protection=p['CONTROL_PROTECTION'], name='event input FIFO'),
        tile_queue(p['EVENT_OUTPUT_FIFO_DEPTH'], p['EVENT_WIDTH'],
                   protection=p['CONTROL_PROTECTION'], name='event output FIFO')]
    result['rtl_sha256']={str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest()
        for path in [*(ROOT/f'src/rtl/{name}.sv' for name in SOURCES),ROOT/'src/rtl/mosaic_blocks/cpt.sv']}
    result['contract_sha256']=hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path(__file__).with_name('generated')/'profile.json')
    args=parser.parse_args()
    generate(profile(),args.output)
    print('Generated',args.output)
