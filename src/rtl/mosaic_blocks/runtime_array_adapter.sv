`timescale 1ns / 1ps
`default_nettype none
// Translates the runtime controller's array lane (one managed action at a time) into the
// array's native tagged lifecycle commands, and the array's critical events into runtime
// events. Scheduling and policy stay in runtime_controller; this block only sequences.
//
// Controller command     Array commands issued, in order
//   ALLOCATE             ALLOCATE, CONFIGURE (RELEASE rolls the allocation back if CONFIGURE fails)
//   COMMIT               VALIDATE, COMMIT
//   START/SUSPEND/RESUME/DRAIN/ABORT/RELEASE, and RESIZE/MIGRATE when enabled: one command
//
// The controller's allocation generation and epoch are its own namespaces. The array's are
// read back from the array status (epoch, allocation generation) or mirrored (the array's
// allocation serial), so the two never have to agree numerically. The array's local package
// IDs and context versions come from the platform configuration service through a lookup
// keyed by the package ID.
module runtime_array_adapter
    import runtime_controller_pkg::*;
#(
    parameter NUM_CLUSTERS = 2,
    parameter ENABLE_RESIZE = 0,
    parameter ENABLE_MIGRATION = 0,
    localparam bit VALID = ((NUM_CLUSTERS >= 1 && NUM_CLUSTERS <= 4) === 1'b1) &&
        ((ENABLE_RESIZE == 0 || ENABLE_RESIZE == 1) === 1'b1) &&
        ((ENABLE_MIGRATION == 0 || ENABLE_MIGRATION == 1) === 1'b1),
    localparam int N = VALID ? NUM_CLUSTERS : 1
) (
    input wire i_clk,
    input wire i_rstb,
    input wire [63:0] i_time,
    input wire [255:0] i_manifest_hash,
    // Controller array lane.
    input wire i_valid,
    output wire o_ready,
    input wire [$bits(action_t)-1:0] i_action,
    output wire o_response_valid,
    input wire i_response_ready,
    output wire [$bits(ack_t)-1:0] o_response,
    // Controller event ingress.
    output wire o_event_valid,
    input wire i_event_ready,
    output wire [$bits(event_t)-1:0] o_event,
    // Package parameters known to the platform configuration service, keyed by package ID.
    output wire [31:0] o_lookup_package_id,
    input wire [N*32-1:0] i_local_package_ids,
    input wire [N*96-1:0] i_context_versions,
    // Array native lifecycle port.
    output wire o_array_valid,
    input wire i_array_ready,
    output wire [4:0] o_array_command,
    output wire [15:0] o_array_owner_id,
    output wire [15:0] o_array_kernel_id,
    output wire [31:0] o_array_package_id,
    output wire [255:0] o_array_manifest_hash,
    output wire [N-1:0] o_array_cluster_mask,
    output wire [15:0] o_array_allocation_generation,
    output wire [7:0] o_array_execution_epoch,
    output wire [N*32-1:0] o_array_local_package_ids,
    output wire [N*96-1:0] o_array_context_versions,
    output wire [15:0] o_array_tag,
    input wire i_array_response_valid,
    output wire o_array_response_ready,
    input wire [3:0] i_array_response_status,
    input wire [7:0] i_array_response_error,
    input wire [N-1:0] i_array_response_cluster_mask,
    input wire [15:0] i_array_response_tag,
    // Array status used to follow the array's own generation and epoch.
    input wire [N*16-1:0] i_array_allocation_generations,
    input wire [N*8-1:0] i_array_execution_epochs,
    // Array critical events.
    input wire [N-1:0] i_array_running,
    input wire i_array_event_valid,
    output wire o_array_event_ready,
    input wire [2:0] i_array_event_type,
    input wire [N-1:0] i_array_event_cluster_mask,
    // Platform-visible events (external visibility, input readiness, output space). They are
    // numbered here, so the adapter stays the single authority for runtime event source N.
    input wire i_platform_event_valid,
    output wire o_platform_event_ready,
    input wire [3:0] i_platform_event_type,
    input wire [N-1:0] i_platform_event_cluster_mask,
    // The platform learned the kernel's identity (with the epoch the controller assigned at
    // commit) from its own service lanes' ACTIVATE actions.
    input wire [151:0] i_platform_event_identity,
    output wire o_busy
);
    localparam logic [4:0] A_ALLOCATE = 5'd1, A_CONFIGURE = 5'd2, A_VALIDATE = 5'd3,
        A_COMMIT = 5'd4, A_START = 5'd5, A_SUSPEND = 5'd6, A_RESUME = 5'd7, A_DRAIN = 5'd8,
        A_RESIZE = 5'd9, A_MIGRATE = 5'd10, A_ABORT = 5'd11, A_RELEASE = 5'd12;

    if (!VALID) begin : g_invalid
        runtime_array_adapter_parameters_must_be_valid invalid_parameters ();
    end

    typedef enum logic [2:0] {S_IDLE, S_ISSUE, S_WAIT, S_ROLLBACK_ISSUE, S_ROLLBACK_WAIT,
        S_ACK} state_t;

    action_t in_action;
    assign in_action = i_action;

    state_t state;
    action_t action;
    logic [4:0] step_command;
    logic second_pending;
    logic [7:0] failure_code;
    logic [15:0] serial;
    ack_t ack;
    logic [N*152-1:0] identities;
    logic [N*16-1:0] event_next;
    logic pending_event_valid;
    event_t pending_event;

    wire [N-1:0] mask = action.cluster_mask[N-1:0];

    // Lowest cluster of a mask: the slot that carries a kernel's identity and counters.
    function automatic int lowest(input logic [N-1:0] value);
        lowest = 0;

        for (int c = N - 1; c >= 0; c--) if (value[c]) lowest = c;
    endfunction

    function automatic logic [4:0] first_command(input logic [4:0] command);
        case (command)
            CMD_ALLOCATE: first_command = A_ALLOCATE;
            CMD_COMMIT: first_command = A_VALIDATE;
            CMD_START: first_command = A_START;
            CMD_SUSPEND: first_command = A_SUSPEND;
            CMD_RESUME: first_command = A_RESUME;
            CMD_DRAIN: first_command = A_DRAIN;
            CMD_ABORT: first_command = A_ABORT;
            CMD_RELEASE: first_command = A_RELEASE;
            CMD_RESIZE: first_command = ENABLE_RESIZE != 0 ? A_RESIZE : 5'd0;
            CMD_MIGRATE: first_command = ENABLE_MIGRATION != 0 ? A_MIGRATE : 5'd0;
            default: first_command = 5'd0;
        endcase
    endfunction

    wire int slot = lowest(mask);
    wire issuing = state == S_ISSUE || state == S_ROLLBACK_ISSUE;
    wire allocate_step = state == S_ISSUE && step_command == A_ALLOCATE;

    assign o_ready = state == S_IDLE && i_rstb === 1'b1;
    assign o_array_valid = issuing;
    assign o_array_command = state == S_ROLLBACK_ISSUE ? A_RELEASE : step_command;
    assign o_array_owner_id = action.identity.owner_id;
    assign o_array_kernel_id = action.identity.kernel_id;
    assign o_array_package_id = action.identity.package_id;
    assign o_array_manifest_hash = i_manifest_hash;
    assign o_array_cluster_mask = mask;
    assign o_array_allocation_generation = allocate_step ? serial :
        i_array_allocation_generations[slot*16+:16];
    assign o_array_execution_epoch = i_array_execution_epochs[slot*8+:8];
    assign o_array_local_package_ids = i_local_package_ids;
    assign o_array_context_versions = i_context_versions;
    assign o_array_tag = action.tag;
    assign o_lookup_package_id = action.identity.package_id;
    assign o_array_response_ready = state == S_WAIT || state == S_ROLLBACK_WAIT;
    assign o_response_valid = state == S_ACK;
    assign o_response = ack;
    assign o_busy = state != S_IDLE;

    wire response_fire = o_array_response_ready && i_array_response_valid;
    wire response_ok = i_array_response_error == 8'd0 && i_array_response_status == 4'd0 &&
        i_array_response_tag == action.tag && i_array_response_cluster_mask == mask;

    // Completion and fault events are forwarded with the identity the kernel was committed
    // under; the other native event kinds are consumed without a runtime event.
    assign o_array_event_ready = !pending_event_valid && i_rstb === 1'b1;
    assign o_platform_event_ready = !pending_event_valid && !i_array_event_valid &&
        i_rstb === 1'b1;
    wire platform_fire = i_platform_event_valid && o_platform_event_ready &&
        i_platform_event_cluster_mask != '0 && i_platform_event_type != EV_COMPUTE_DONE;
    wire int platform_slot = lowest(i_platform_event_cluster_mask);
    assign o_event_valid = pending_event_valid;
    assign o_event = pending_event;
    wire event_fire = i_array_event_valid && o_array_event_ready;
    wire forward_kind = i_array_event_type == 3'd2 || i_array_event_type == 3'd3;
    wire int event_slot = lowest(i_array_event_cluster_mask);

    function automatic ack_t make_ack(input action_t a, input logic [2:0] status,
        input logic [7:0] error);
        make_ack = '0;
        make_ack.identity = a.identity;
        make_ack.command = a.command;
        make_ack.cluster_mask = a.cluster_mask;
        make_ack.tag = a.tag;
        make_ack.status = status;
        make_ack.error = error;
        make_ack.flags = status == ACK_OK ? 16'h0003 : 16'h0000;
    endfunction

    always @(posedge i_clk) begin
        if (i_rstb !== 1'b1) begin
            state <= S_IDLE;
            action <= '0;
            step_command <= '0;
            second_pending <= 1'b0;
            failure_code <= '0;
            serial <= '0;
            ack <= '0;
            identities <= '0;
            event_next <= '0;
            pending_event_valid <= 1'b0;
            pending_event <= '0;
        end else begin
            if (pending_event_valid && i_event_ready) pending_event_valid <= 1'b0;

            if (event_fire && forward_kind && i_array_event_cluster_mask != '0) begin
                pending_event_valid <= 1'b1;
                pending_event <= '0;
                pending_event.identity <= identities[event_slot*152+:152];
                pending_event.event_type <= i_array_event_type == 3'd2 ? EV_COMPUTE_DONE :
                    EV_FAULT;
                pending_event.source <= 8'(N);
                pending_event.cluster_mask <= 16'(i_array_event_cluster_mask);
                pending_event.sequence_id <= event_next[event_slot*16+:16];
                pending_event.timestamp <= i_time;
                pending_event.severity <= i_array_event_type == 3'd3 ? 2'd3 : 2'd0;
                event_next[event_slot*16+:16] <= event_next[event_slot*16+:16] + 16'd1;
            end

            // A platform event is sent only when no array event is waiting (see ready above),
            // so this branch and the array branch never fire in the same cycle.
            if (platform_fire) begin
                pending_event_valid <= 1'b1;
                pending_event <= '0;
                pending_event.identity <= i_platform_event_identity;
                pending_event.event_type <= i_platform_event_type;
                pending_event.source <= 8'(N);
                pending_event.cluster_mask <= 16'(i_platform_event_cluster_mask);
                pending_event.sequence_id <= event_next[platform_slot*16+:16];
                pending_event.timestamp <= i_time;
                event_next[platform_slot*16+:16] <= event_next[platform_slot*16+:16] + 16'd1;
                identities[platform_slot*152+:152] <= i_platform_event_identity;
            end

            case (state)
                S_IDLE: if (i_valid) begin
                    action <= in_action;
                    // The identity (with the epoch the controller assigned) tags later events;
                    // a new commit restarts the per-kernel event sequence.
                    identities[lowest(in_action.cluster_mask[N-1:0])*152+:152] <=
                        in_action.identity;

                    if (in_action.command == CMD_COMMIT)
                        event_next[lowest(in_action.cluster_mask[N-1:0])*16+:16] <= 16'd0;

                    // flags[5] on ALLOCATE: elastic, the allocation is configured later (by
                    // the RESIZE that follows). flags[6] on RESIZE: no growth, configure only.
                    step_command <= in_action.command == CMD_RESIZE && in_action.flags[6] ?
                        A_CONFIGURE : first_command(in_action.command);
                    second_pending <= (in_action.command == CMD_ALLOCATE &&
                        !in_action.flags[5]) || in_action.command == CMD_COMMIT ||
                        (in_action.command == CMD_RESIZE && !in_action.flags[6]);
                    failure_code <= '0;

                    // A kernel that already completed has nothing left to drain: the array
                    // reports it as not running, so DRAIN is acknowledged without a command.
                    if (in_action.command == CMD_DRAIN &&
                        (i_array_running & in_action.cluster_mask[N-1:0]) == '0) begin
                        ack <= make_ack(in_action, ACK_OK, 8'd0);
                        state <= S_ACK;
                    end else if (first_command(in_action.command) == 5'd0) begin
                        ack <= make_ack(in_action, ACK_NO_EFFECT, ERR_UNSUPPORTED);
                        state <= S_ACK;
                    end else state <= S_ISSUE;
                end
                S_ISSUE: if (i_array_ready) state <= S_WAIT;
                S_WAIT: if (response_fire) begin
                    if (response_ok) begin
                        if (step_command == A_ALLOCATE) serial <= serial + 16'd1;

                        if (second_pending) begin
                            second_pending <= 1'b0;
                            step_command <= action.command == CMD_COMMIT ? A_COMMIT :
                                A_CONFIGURE;
                            state <= S_ISSUE;
                        end else begin
                            ack <= make_ack(action, ACK_OK, 8'd0);
                            state <= S_ACK;
                        end
                    end else begin
                        failure_code <= i_array_response_error != 8'd0 ?
                            i_array_response_error : 8'd1;

                        // A rejected second step leaves a first-step effect only for
                        // ALLOCATE, which is rolled back; a failed COMMIT is rolled back by
                        // the array itself and the cluster stays releasable.
                        if ((action.command == CMD_ALLOCATE || action.command == CMD_RESIZE) &&
                            step_command == A_CONFIGURE)
                            state <= S_ROLLBACK_ISSUE;
                        else begin
                            ack <= make_ack(action, ACK_NO_EFFECT, ERR_BACKEND);

                            // A rejected grow leaves the allocation in place (flags[0]).
                            if (action.command == CMD_RESIZE) ack.flags <= 16'h0001;
                            state <= S_ACK;
                        end
                    end
                end
                S_ROLLBACK_ISSUE: if (i_array_ready) state <= S_ROLLBACK_WAIT;
                S_ROLLBACK_WAIT: if (response_fire) begin
                    ack <= make_ack(action, response_ok ? ACK_NO_EFFECT : ACK_UNCERTAIN,
                        ERR_BACKEND);
                    state <= S_ACK;
                end
                S_ACK: if (i_response_ready) state <= S_IDLE;
                default: state <= S_IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
