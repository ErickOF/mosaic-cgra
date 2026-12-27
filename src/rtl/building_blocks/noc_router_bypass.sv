`timescale 1ns / 1ps

// Router bypass for fault isolation (spec 9.22). With ENABLE_BYPASS=1 and
// i_bypass high, the router core is isolated and its four cardinal links are
// wired straight through (W<->E, N<->S), including ready or credit returns,
// so neighbors keep a path across a disabled router. The local port is
// closed. i_bypass is quasi-static: change it only while the surrounding
// network is quiesced and flushed together, so link epochs stay aligned.
// The pass-through is combinational; a chain of bypassed routers adds no
// cycles but lengthens the wire path, which timing must confirm.
module noc_router_bypass #(
    parameter MESH_X = 4,
    parameter MESH_Y = 4,
    parameter ROUTER_X = 0,
    parameter ROUTER_Y = 0,
    parameter FLIT_DATA_WIDTH = 32,
    parameter NUM_VCS = 2,
    parameter INPUT_VC_DEPTH = 2,
    parameter FLOW_CONTROL = 1,
    parameter OUTPUT_INITIAL_CREDITS = 2,
    parameter PACKET_CREDIT_RESERVATION = 0,
    parameter ROUTING_ALGORITHM = 0,
    parameter NUM_TRAFFIC_CLASSES = 8,
    parameter ENABLE_QOS = 1,
    parameter HIGH_SERVICE_BURST_LIMIT = 8,
    parameter NODE_ID_WIDTH = 8,
    parameter ENDPOINT_ID_WIDTH = 4,
    parameter CONTEXT_ID_WIDTH = 8,
    parameter MESSAGE_TYPE_WIDTH = 4,
    parameter TRAFFIC_CLASS_WIDTH = 3,
    parameter PACKET_ID_WIDTH = 8,
    parameter FRAGMENT_INDEX_WIDTH = 4,
    parameter USER_METADATA_WIDTH = 16,
    parameter ERROR_WIDTH = 4,
    parameter LINK_EPOCH_WIDTH = 2,
    parameter ENABLE_LINK_PARITY = 0,
    parameter BUFFER_PROTECTION = 0,
    parameter OUTPUT_PIPELINE = 1,
    parameter ASYNC_RESET = 0,
    parameter STUCK_LINK_CYCLES = 0,
    parameter SUPPORT_MULTICAST = 0,
    parameter SUPPORT_REDUCTION = 0,
    parameter REDUCTION_INPUT_MASK = 0,
    parameter REDUCTION_MESSAGE_TYPE = 15,
    parameter ENABLE_BYPASS = 0,
    localparam int V = NUM_VCS >= 1 ? NUM_VCS : 1,
    localparam int VW = V > 1 ? $clog2(V) : 1,
    localparam int CLASSES = NUM_TRAFFIC_CLASSES >= 1 ? NUM_TRAFFIC_CLASSES : 1,
    parameter [CLASSES*VW-1:0] TRAFFIC_CLASS_TO_VC = default_vc_map(),
    parameter [CLASSES-1:0] TRAFFIC_CLASS_TO_SERVICE = default_service_map(),
    localparam int D = FLIT_DATA_WIDTH,
    localparam int K = D / 8,
    localparam int N = NODE_ID_WIDTH,
    localparam int EP = ENDPOINT_ID_WIDTH,
    localparam int CX = CONTEXT_ID_WIDTH,
    localparam int MT = MESSAGE_TYPE_WIDTH,
    localparam int TC = TRAFFIC_CLASS_WIDTH,
    localparam int PI = PACKET_ID_WIDTH,
    localparam int F = FRAGMENT_INDEX_WIDTH,
    localparam int U = USER_METADATA_WIDTH,
    localparam int ER = ERROR_WIDTH,
    localparam int E = LINK_EPOCH_WIDTH,
    localparam int COUNT = 5 * V,
    localparam int OCC = $clog2(INPUT_VC_DEPTH + 1),
    localparam int CW = $clog2(OUTPUT_INITIAL_CREDITS + 1)
) (
    input logic i_clk,
    input logic i_rstb,
    input logic i_drain,
    input logic i_flush,
    input logic i_error_clear,
    input logic i_config_valid,
    output logic o_config_ready,
    input logic [4:0] i_config_port_enable,
    input logic [4:0] i_config_fault_port_mask,
    output logic o_config_accepted,
    output logic o_config_rejected,
    input logic [4:0] i_in_valid,
    output logic [4:0] o_in_ready,
    input logic [5*D-1:0] i_in_data,
    input logic [5*K-1:0] i_in_keep,
    input logic [4:0] i_in_head,
    input logic [4:0] i_in_tail,
    input logic [5*F-1:0] i_in_fragment_index,
    input logic [5*VW-1:0] i_in_vc,
    input logic [5*N-1:0] i_in_source_node,
    input logic [5*EP-1:0] i_in_source_endpoint,
    input logic [5*N-1:0] i_in_destination_node,
    input logic [5*EP-1:0] i_in_destination_endpoint,
    input logic [5*CX-1:0] i_in_context_id,
    input logic [5*MT-1:0] i_in_message_type,
    input logic [5*TC-1:0] i_in_traffic_class,
    input logic [5*PI-1:0] i_in_packet_id,
    input logic [4:0] i_in_stream_last,
    input logic [5*U-1:0] i_in_user_metadata,
    input logic [5*ER-1:0] i_in_error,
    input logic [5*E-1:0] i_in_epoch,
    input logic [4:0] i_in_parity,
    output logic [4:0] o_out_valid,
    input logic [4:0] i_out_ready,
    output logic [5*D-1:0] o_out_data,
    output logic [5*K-1:0] o_out_keep,
    output logic [4:0] o_out_head,
    output logic [4:0] o_out_tail,
    output logic [5*F-1:0] o_out_fragment_index,
    output logic [5*VW-1:0] o_out_vc,
    output logic [5*N-1:0] o_out_source_node,
    output logic [5*EP-1:0] o_out_source_endpoint,
    output logic [5*N-1:0] o_out_destination_node,
    output logic [5*EP-1:0] o_out_destination_endpoint,
    output logic [5*CX-1:0] o_out_context_id,
    output logic [5*MT-1:0] o_out_message_type,
    output logic [5*TC-1:0] o_out_traffic_class,
    output logic [5*PI-1:0] o_out_packet_id,
    output logic [4:0] o_out_stream_last,
    output logic [5*U-1:0] o_out_user_metadata,
    output logic [5*ER-1:0] o_out_error,
    output logic [5*E-1:0] o_out_epoch,
    output logic [4:0] o_out_parity,
    input logic [4:0] i_out_credit_valid,
    input logic [5*VW-1:0] i_out_credit_vc,
    input logic [5*E-1:0] i_out_credit_epoch,
    output logic [4:0] o_in_credit_valid,
    output logic [5*VW-1:0] o_in_credit_vc,
    output logic [5*E-1:0] o_in_credit_epoch,
    output logic [4:0] o_active_port_enable,
    output logic [4:0] o_active_fault_port_mask,
    output logic [5*E-1:0] o_link_epoch,
    output logic [COUNT*OCC-1:0] o_input_vc_occupancy,
    output logic [COUNT*CW-1:0] o_output_credit_count,
    output logic [4:0] o_input_packet_locked,
    output logic [4:0] o_output_packet_locked,
    output logic o_idle,
    output logic o_quiescent,
    output logic o_drain_done,
    output logic o_flushed,
    output logic o_error,
    output logic [4:0] o_error_code,
    output logic o_fatal_error,
    output logic [4:0] o_event_input_accept,
    output logic [4:0] o_event_output_transfer,
    output logic [4:0] o_event_packet_head,
    output logic [4:0] o_event_packet_tail,
    output logic [4:0] o_event_input_stall,
    output logic [4:0] o_event_output_stall,
    output logic [4:0] o_event_vc_starved,
    output logic [4:0] o_event_credit_starved,
    output logic [4:0] o_event_route_error,
    output logic [4:0] o_event_protocol_error,
    output logic [4:0] o_event_parity_error,
    output logic [4:0] o_event_buffer_corrected,
    output logic [4:0] o_event_buffer_uncorrectable,
    output logic [4:0] o_link_stuck,
    output logic [4:0] o_event_link_stuck,
    input logic i_bypass
);
    function automatic logic [CLASSES*VW-1:0] default_vc_map();
        logic [CLASSES*VW-1:0] result;
        result = '0;

        for (int c = 0; c < CLASSES; c++) result[c*VW+:VW] = VW'(c % V);
        return result;
    endfunction

    function automatic logic [CLASSES-1:0] default_service_map();
        logic [CLASSES-1:0] result;

        for (int c = 0; c < CLASSES; c++) result[c] = 1'(c % 2);
        return result;
    endfunction

    // Opposite cardinal slot: N(1)<->S(3), E(2)<->W(4); the local slot has none.
    function automatic int opposite(input int port);
        return port == 0 ? 0 : port == 1 ? 3 : port == 2 ? 4 : port == 3 ? 1 : 2;
    endfunction

    wire bypass = ENABLE_BYPASS == 1 && i_bypass === 1'b1;

    wire core_config_ready;
    wire core_config_accepted;
    wire core_config_rejected;
    wire [4:0] core_in_ready;
    wire [4:0] core_out_valid;
    wire [5*D-1:0] core_out_data;
    wire [5*K-1:0] core_out_keep;
    wire [4:0] core_out_head;
    wire [4:0] core_out_tail;
    wire [5*F-1:0] core_out_fragment_index;
    wire [5*VW-1:0] core_out_vc;
    wire [5*N-1:0] core_out_source_node;
    wire [5*EP-1:0] core_out_source_endpoint;
    wire [5*N-1:0] core_out_destination_node;
    wire [5*EP-1:0] core_out_destination_endpoint;
    wire [5*CX-1:0] core_out_context_id;
    wire [5*MT-1:0] core_out_message_type;
    wire [5*TC-1:0] core_out_traffic_class;
    wire [5*PI-1:0] core_out_packet_id;
    wire [4:0] core_out_stream_last;
    wire [5*U-1:0] core_out_user_metadata;
    wire [5*ER-1:0] core_out_error;
    wire [5*E-1:0] core_out_epoch;
    wire [4:0] core_out_parity;
    wire [4:0] core_in_credit_valid;
    wire [5*VW-1:0] core_in_credit_vc;
    wire [5*E-1:0] core_in_credit_epoch;
    wire [4:0] core_active_port_enable;
    wire [4:0] core_active_fault_port_mask;
    wire [5*E-1:0] core_link_epoch;
    wire [COUNT*OCC-1:0] core_input_vc_occupancy;
    wire [COUNT*CW-1:0] core_output_credit_count;
    wire [4:0] core_input_packet_locked;
    wire [4:0] core_output_packet_locked;
    wire core_idle;
    wire core_quiescent;
    wire core_drain_done;
    wire core_flushed;
    wire core_error;
    wire [4:0] core_error_code;
    wire core_fatal_error;
    wire [4:0] core_event_input_accept;
    wire [4:0] core_event_output_transfer;
    wire [4:0] core_event_packet_head;
    wire [4:0] core_event_packet_tail;
    wire [4:0] core_event_input_stall;
    wire [4:0] core_event_output_stall;
    wire [4:0] core_event_vc_starved;
    wire [4:0] core_event_credit_starved;
    wire [4:0] core_event_route_error;
    wire [4:0] core_event_protocol_error;
    wire [4:0] core_event_parity_error;
    wire [4:0] core_event_buffer_corrected;
    wire [4:0] core_event_buffer_uncorrectable;
    wire [4:0] core_link_stuck;
    wire [4:0] core_event_link_stuck;
    wire [4:0] core_in_valid = bypass ? '0 : i_in_valid;
    wire [4:0] core_out_credit_valid = bypass ? '0 : i_out_credit_valid;
    wire [4:0] core_out_ready = bypass ? '0 : i_out_ready;

    assign o_config_ready = core_config_ready;
    assign o_config_accepted = core_config_accepted;
    assign o_config_rejected = core_config_rejected;
    assign o_active_port_enable = core_active_port_enable;
    assign o_active_fault_port_mask = core_active_fault_port_mask;
    assign o_link_epoch = core_link_epoch;
    assign o_input_vc_occupancy = core_input_vc_occupancy;
    assign o_output_credit_count = core_output_credit_count;
    assign o_input_packet_locked = core_input_packet_locked;
    assign o_output_packet_locked = core_output_packet_locked;
    assign o_idle = core_idle;
    assign o_quiescent = core_quiescent;
    assign o_drain_done = core_drain_done;
    assign o_flushed = core_flushed;
    assign o_error = core_error;
    assign o_error_code = core_error_code;
    assign o_fatal_error = core_fatal_error;
    assign o_event_input_accept = core_event_input_accept;
    assign o_event_output_transfer = core_event_output_transfer;
    assign o_event_packet_head = core_event_packet_head;
    assign o_event_packet_tail = core_event_packet_tail;
    assign o_event_input_stall = core_event_input_stall;
    assign o_event_output_stall = core_event_output_stall;
    assign o_event_vc_starved = core_event_vc_starved;
    assign o_event_credit_starved = core_event_credit_starved;
    assign o_event_route_error = core_event_route_error;
    assign o_event_protocol_error = core_event_protocol_error;
    assign o_event_parity_error = core_event_parity_error;
    assign o_event_buffer_corrected = core_event_buffer_corrected;
    assign o_event_buffer_uncorrectable = core_event_buffer_uncorrectable;
    assign o_link_stuck = core_link_stuck;
    assign o_event_link_stuck = core_event_link_stuck;

    for (genvar p = 0; p < 5; p++) begin : g_pass
        assign o_out_valid[p] = !bypass ? core_out_valid[p] : p == 0 ? 1'b0 : i_in_valid[opposite(p)];
        assign o_out_data[p*D+:D] = !bypass ? core_out_data[p*D+:D] : p == 0 ? '0 :
            i_in_data[opposite(p)*D+:D];
        assign o_out_keep[p*K+:K] = !bypass ? core_out_keep[p*K+:K] : p == 0 ? '0 :
            i_in_keep[opposite(p)*K+:K];
        assign o_out_head[p] = !bypass ? core_out_head[p] : p == 0 ? 1'b0 : i_in_head[opposite(p)];
        assign o_out_tail[p] = !bypass ? core_out_tail[p] : p == 0 ? 1'b0 : i_in_tail[opposite(p)];
        assign o_out_fragment_index[p*F+:F] = !bypass ? core_out_fragment_index[p*F+:F] : p == 0 ? '0 :
            i_in_fragment_index[opposite(p)*F+:F];
        assign o_out_vc[p*VW+:VW] = !bypass ? core_out_vc[p*VW+:VW] : p == 0 ? '0 :
            i_in_vc[opposite(p)*VW+:VW];
        assign o_out_source_node[p*N+:N] = !bypass ? core_out_source_node[p*N+:N] : p == 0 ? '0 :
            i_in_source_node[opposite(p)*N+:N];
        assign o_out_source_endpoint[p*EP+:EP] = !bypass ? core_out_source_endpoint[p*EP+:EP] : p == 0 ? '0 :
            i_in_source_endpoint[opposite(p)*EP+:EP];
        assign o_out_destination_node[p*N+:N] = !bypass ? core_out_destination_node[p*N+:N] : p == 0 ? '0 :
            i_in_destination_node[opposite(p)*N+:N];
        assign o_out_destination_endpoint[p*EP+:EP] = !bypass ? core_out_destination_endpoint[p*EP+:EP] : p == 0 ? '0 :
            i_in_destination_endpoint[opposite(p)*EP+:EP];
        assign o_out_context_id[p*CX+:CX] = !bypass ? core_out_context_id[p*CX+:CX] : p == 0 ? '0 :
            i_in_context_id[opposite(p)*CX+:CX];
        assign o_out_message_type[p*MT+:MT] = !bypass ? core_out_message_type[p*MT+:MT] : p == 0 ? '0 :
            i_in_message_type[opposite(p)*MT+:MT];
        assign o_out_traffic_class[p*TC+:TC] = !bypass ? core_out_traffic_class[p*TC+:TC] : p == 0 ? '0 :
            i_in_traffic_class[opposite(p)*TC+:TC];
        assign o_out_packet_id[p*PI+:PI] = !bypass ? core_out_packet_id[p*PI+:PI] : p == 0 ? '0 :
            i_in_packet_id[opposite(p)*PI+:PI];
        assign o_out_stream_last[p] = !bypass ? core_out_stream_last[p] : p == 0 ? 1'b0 : i_in_stream_last[opposite(p)];
        assign o_out_user_metadata[p*U+:U] = !bypass ? core_out_user_metadata[p*U+:U] : p == 0 ? '0 :
            i_in_user_metadata[opposite(p)*U+:U];
        assign o_out_error[p*ER+:ER] = !bypass ? core_out_error[p*ER+:ER] : p == 0 ? '0 :
            i_in_error[opposite(p)*ER+:ER];
        assign o_out_epoch[p*E+:E] = !bypass ? core_out_epoch[p*E+:E] : p == 0 ? '0 :
            i_in_epoch[opposite(p)*E+:E];
        assign o_out_parity[p] = !bypass ? core_out_parity[p] : p == 0 ? 1'b0 : i_in_parity[opposite(p)];
        assign o_in_ready[p] = !bypass ? core_in_ready[p] : p == 0 ? 1'b0 : i_out_ready[opposite(p)];
        assign o_in_credit_valid[p] = !bypass ? core_in_credit_valid[p] : p == 0 ? 1'b0 : i_out_credit_valid[opposite(p)];
        assign o_in_credit_vc[p*VW+:VW] = !bypass ? core_in_credit_vc[p*VW+:VW] : p == 0 ? '0 :
            i_out_credit_vc[opposite(p)*VW+:VW];
        assign o_in_credit_epoch[p*E+:E] = !bypass ? core_in_credit_epoch[p*E+:E] : p == 0 ? '0 :
            i_out_credit_epoch[opposite(p)*E+:E];
    end

    noc_router #(
        .MESH_X(MESH_X),
        .MESH_Y(MESH_Y),
        .ROUTER_X(ROUTER_X),
        .ROUTER_Y(ROUTER_Y),
        .FLIT_DATA_WIDTH(FLIT_DATA_WIDTH),
        .NUM_VCS(NUM_VCS),
        .INPUT_VC_DEPTH(INPUT_VC_DEPTH),
        .FLOW_CONTROL(FLOW_CONTROL),
        .OUTPUT_INITIAL_CREDITS(OUTPUT_INITIAL_CREDITS),
        .PACKET_CREDIT_RESERVATION(PACKET_CREDIT_RESERVATION),
        .ROUTING_ALGORITHM(ROUTING_ALGORITHM),
        .NUM_TRAFFIC_CLASSES(NUM_TRAFFIC_CLASSES),
        .ENABLE_QOS(ENABLE_QOS),
        .HIGH_SERVICE_BURST_LIMIT(HIGH_SERVICE_BURST_LIMIT),
        .NODE_ID_WIDTH(NODE_ID_WIDTH),
        .ENDPOINT_ID_WIDTH(ENDPOINT_ID_WIDTH),
        .CONTEXT_ID_WIDTH(CONTEXT_ID_WIDTH),
        .MESSAGE_TYPE_WIDTH(MESSAGE_TYPE_WIDTH),
        .TRAFFIC_CLASS_WIDTH(TRAFFIC_CLASS_WIDTH),
        .PACKET_ID_WIDTH(PACKET_ID_WIDTH),
        .FRAGMENT_INDEX_WIDTH(FRAGMENT_INDEX_WIDTH),
        .USER_METADATA_WIDTH(USER_METADATA_WIDTH),
        .ERROR_WIDTH(ERROR_WIDTH),
        .LINK_EPOCH_WIDTH(LINK_EPOCH_WIDTH),
        .ENABLE_LINK_PARITY(ENABLE_LINK_PARITY),
        .BUFFER_PROTECTION(BUFFER_PROTECTION),
        .OUTPUT_PIPELINE(OUTPUT_PIPELINE),
        .ASYNC_RESET(ASYNC_RESET),
        .STUCK_LINK_CYCLES(STUCK_LINK_CYCLES),
        .SUPPORT_MULTICAST(SUPPORT_MULTICAST),
        .SUPPORT_REDUCTION(SUPPORT_REDUCTION),
        .REDUCTION_INPUT_MASK(REDUCTION_INPUT_MASK),
        .REDUCTION_MESSAGE_TYPE(REDUCTION_MESSAGE_TYPE),
        .TRAFFIC_CLASS_TO_VC(TRAFFIC_CLASS_TO_VC),
        .TRAFFIC_CLASS_TO_SERVICE(TRAFFIC_CLASS_TO_SERVICE)
    ) u_core (
        .i_clk(i_clk),
        .i_rstb(i_rstb),
        .i_drain(i_drain),
        .i_flush(i_flush),
        .i_error_clear(i_error_clear),
        .i_config_valid(i_config_valid),
        .o_config_ready(core_config_ready),
        .i_config_port_enable(i_config_port_enable),
        .i_config_fault_port_mask(i_config_fault_port_mask),
        .o_config_accepted(core_config_accepted),
        .o_config_rejected(core_config_rejected),
        .i_in_valid(core_in_valid),
        .o_in_ready(core_in_ready),
        .i_in_data(i_in_data),
        .i_in_keep(i_in_keep),
        .i_in_head(i_in_head),
        .i_in_tail(i_in_tail),
        .i_in_fragment_index(i_in_fragment_index),
        .i_in_vc(i_in_vc),
        .i_in_source_node(i_in_source_node),
        .i_in_source_endpoint(i_in_source_endpoint),
        .i_in_destination_node(i_in_destination_node),
        .i_in_destination_endpoint(i_in_destination_endpoint),
        .i_in_context_id(i_in_context_id),
        .i_in_message_type(i_in_message_type),
        .i_in_traffic_class(i_in_traffic_class),
        .i_in_packet_id(i_in_packet_id),
        .i_in_stream_last(i_in_stream_last),
        .i_in_user_metadata(i_in_user_metadata),
        .i_in_error(i_in_error),
        .i_in_epoch(i_in_epoch),
        .i_in_parity(i_in_parity),
        .o_out_valid(core_out_valid),
        .i_out_ready(core_out_ready),
        .o_out_data(core_out_data),
        .o_out_keep(core_out_keep),
        .o_out_head(core_out_head),
        .o_out_tail(core_out_tail),
        .o_out_fragment_index(core_out_fragment_index),
        .o_out_vc(core_out_vc),
        .o_out_source_node(core_out_source_node),
        .o_out_source_endpoint(core_out_source_endpoint),
        .o_out_destination_node(core_out_destination_node),
        .o_out_destination_endpoint(core_out_destination_endpoint),
        .o_out_context_id(core_out_context_id),
        .o_out_message_type(core_out_message_type),
        .o_out_traffic_class(core_out_traffic_class),
        .o_out_packet_id(core_out_packet_id),
        .o_out_stream_last(core_out_stream_last),
        .o_out_user_metadata(core_out_user_metadata),
        .o_out_error(core_out_error),
        .o_out_epoch(core_out_epoch),
        .o_out_parity(core_out_parity),
        .i_out_credit_valid(core_out_credit_valid),
        .i_out_credit_vc(i_out_credit_vc),
        .i_out_credit_epoch(i_out_credit_epoch),
        .o_in_credit_valid(core_in_credit_valid),
        .o_in_credit_vc(core_in_credit_vc),
        .o_in_credit_epoch(core_in_credit_epoch),
        .o_active_port_enable(core_active_port_enable),
        .o_active_fault_port_mask(core_active_fault_port_mask),
        .o_link_epoch(core_link_epoch),
        .o_input_vc_occupancy(core_input_vc_occupancy),
        .o_output_credit_count(core_output_credit_count),
        .o_input_packet_locked(core_input_packet_locked),
        .o_output_packet_locked(core_output_packet_locked),
        .o_idle(core_idle),
        .o_quiescent(core_quiescent),
        .o_drain_done(core_drain_done),
        .o_flushed(core_flushed),
        .o_error(core_error),
        .o_error_code(core_error_code),
        .o_fatal_error(core_fatal_error),
        .o_event_input_accept(core_event_input_accept),
        .o_event_output_transfer(core_event_output_transfer),
        .o_event_packet_head(core_event_packet_head),
        .o_event_packet_tail(core_event_packet_tail),
        .o_event_input_stall(core_event_input_stall),
        .o_event_output_stall(core_event_output_stall),
        .o_event_vc_starved(core_event_vc_starved),
        .o_event_credit_starved(core_event_credit_starved),
        .o_event_route_error(core_event_route_error),
        .o_event_protocol_error(core_event_protocol_error),
        .o_event_parity_error(core_event_parity_error),
        .o_event_buffer_corrected(core_event_buffer_corrected),
        .o_event_buffer_uncorrectable(core_event_buffer_uncorrectable),
        .o_link_stuck(core_link_stuck),
        .o_event_link_stuck(core_event_link_stuck)
    );
endmodule
