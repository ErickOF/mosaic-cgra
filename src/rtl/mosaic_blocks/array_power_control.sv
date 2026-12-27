`timescale 1ns / 1ps
`default_nettype none
// Always-on array power controller (spec 11.12). It owns the ARRAY_POWER_REQUEST command
// and drives one cluster_power_domain (always-on cluster_power_manager) per cluster.
//
// A request names a set of clusters and a command in i_runtime_power_profile[3:0]
// (1 RUN, 2 IDLE_ON, 3 CLOCK_GATE, 4 RETENTION, 5 OFF, 6 SET_POINT, 8 RECOVER) and, for
// SET_POINT, the operating point in [7:4]. Free clusters accept every command. A cluster
// that is allocated must match owner, kernel, array package, generation and epoch, must not
// be running, and may go to RETENTION (its state is kept) but not to OFF (its configuration
// would be lost). Requests run while array_control is idle; array_control admits nothing
// while o_busy is high, and a cluster takes configuration or lifecycle commands only while
// o_cluster_usable says its clock and supply are on.
//
// Selective retention: RETENTION may carry a retention group mask in i_runtime_flags[3:0]
// (0 keeps every group). Groups 2 and 3 (interconnect, configuration, control and the
// scratchpad controller) always stay, so the mask must have bits 3:2 set; groups 0 and 1
// (tiles 0-1 and 2-3 with their resource proxies) may be dropped. A dropped group loses its
// state and is reinitialized by reset on wake; the owner configures its tiles again.
//
// Tile power (spec 11.4): codes 9 TILE_ON (wake to ACTIVE), 10 TILE_RETENTION and 11 TILE_OFF
// take a mask of tiles in i_runtime_mapping_variant and apply it to every named cluster that is
// usable. A tile power request on a cluster is answered when every named tile has answered.
// TILE_OFF on an allocated cluster is a state error (the configuration would be lost). RETENTION
// and OFF of a whole cluster need every power-gateable tile on. A tile that cannot be power
// gated (CPT) is not in TILE_PG_MASK and is rejected as unsupported.
module array_power_control #(
    parameter NUM_CLUSTERS = 2,
    parameter TIMEOUT_CYCLES = 65535,
    parameter logic [255:0] ARCHITECTURE_HASH = '0,
    parameter logic [NUM_CLUSTERS*8-1:0] CLUSTER_IDS = '0,
    parameter NUM_OPERATING_POINTS = 3,
    // Tiles per cluster and the tiles whose body power domain can be gated.
    parameter TILES_PER_CLUSTER = 4,
    parameter logic [7:0] TILE_PG_MASK = 8'h0f,
    // DVFS rail of each cluster (4 bits per slot). Clusters on one rail move together.
    parameter logic [NUM_CLUSTERS*4-1:0] RAIL_GROUPS = '0,
    localparam int N = NUM_CLUSTERS,
    localparam int T = TILES_PER_CLUSTER
) (
    input wire i_clk,
    input wire i_rstb,
    input wire i_test_mode,
    input wire i_runtime_valid,
    output wire o_runtime_ready,
    input wire [4:0] i_runtime_command,
    input wire [15:0] i_runtime_owner_id,
    input wire [15:0] i_runtime_kernel_id,
    input wire [31:0] i_runtime_array_package_id,
    input wire [255:0] i_runtime_manifest_hash,
    input wire [N-1:0] i_runtime_cluster_mask,
    input wire [15:0] i_runtime_allocation_generation,
    input wire [7:0] i_runtime_execution_epoch,
    input wire [7:0] i_runtime_mapping_variant,
    input wire [7:0] i_runtime_qos_profile,
    input wire [7:0] i_runtime_power_profile,
    input wire [7:0] i_runtime_flags,
    input wire [15:0] i_runtime_tag,
    input wire i_control_busy,
    input wire [N-1:0] i_allocated,
    input wire [N-1:0] i_running,
    input wire [N-1:0] i_fatal,
    input wire [N*16-1:0] i_owner_ids,
    input wire [N*16-1:0] i_kernel_ids,
    input wire [N*32-1:0] i_array_package_ids,
    input wire [N*16-1:0] i_allocation_generations,
    input wire [N*8-1:0] i_execution_epochs,
    output wire o_busy,
    output wire o_response_valid,
    input wire i_response_ready,
    output wire [4:0] o_response_command,
    output wire [3:0] o_response_status,
    output wire [7:0] o_response_error_code,
    output wire [N-1:0] o_response_cluster_mask,
    output wire [15:0] o_response_tag,
    output wire [N-1:0] o_cluster_usable,
    // Cluster-side manager interface; names follow the wrapper ports (i_pm_X -> o_ctl_X).
    output wire [N-1:0] o_ctl_command_valid,
    output wire [N*4-1:0] o_ctl_command,
    output wire [N*8-1:0] o_ctl_command_cluster_id,
    output wire [N*16-1:0] o_ctl_command_owner_id,
    output wire [N*16-1:0] o_ctl_command_kernel_id,
    output wire [N*32-1:0] o_ctl_command_package_id,
    output wire [N*16-1:0] o_ctl_command_allocation_generation,
    output wire [N*8-1:0] o_ctl_command_execution_epoch,
    output wire [N*5-1:0] o_ctl_command_target_state,
    output wire [N*4-1:0] o_ctl_command_operating_point,
    output wire [N*48-1:0] o_ctl_command_expected_idle_cycles,
    output wire [N*8-1:0] o_ctl_command_state_policy_id,
    output wire [N*16-1:0] o_ctl_command_flags,
    output wire [N*16-1:0] o_ctl_command_tag,
    output wire [N-1:0] o_ctl_config_valid,
    output wire [N*32-1:0] o_ctl_config_allowed_states,
    output wire [N-1:0] o_ctl_cluster_allocated,
    output wire [N-1:0] o_ctl_array_execution_hold,
    output wire [N-1:0] o_ctl_runtime_wakeup_required,
    output wire [N*16-1:0] o_ctl_allocation_owner_id,
    output wire [N*16-1:0] o_ctl_allocation_kernel_id,
    output wire [N*32-1:0] o_ctl_allocation_package_id,
    output wire [N*16-1:0] o_ctl_allocation_generation,
    output wire [N*8-1:0] o_ctl_execution_epoch,
    output wire [N-1:0] o_ctl_revalidate_ready,
    output wire [N-1:0] o_ctl_revalidate_response_valid,
    output wire [N*150-1:0] o_ctl_revalidate_response_record,
    input wire [N-1:0] i_ctl_command_ready,
    input wire [N-1:0] i_ctl_config_ready,
    input wire [N-1:0] i_ctl_response_valid,
    input wire [N*168-1:0] i_ctl_response_record,
    input wire [N-1:0] i_ctl_revalidate_valid,
    input wire [N*145-1:0] i_ctl_revalidate_record,
    input wire [N-1:0] i_ctl_revalidate_response_ready,
    input wire [N*5-1:0] i_ctl_power_state,
    input wire [N-1:0] i_ctl_transition_active,
    input wire [N-1:0] i_ctl_fatal_error,
    input wire [N-1:0] i_ctl_state_valid,
    input wire [N*96-1:0] i_ctl_allocation_identity,
    // Tile power interface of the clusters (one slot per tile).
    input wire [N*T-1:0] i_tile_request_ready,
    input wire [N*T-1:0] i_tile_response_valid,
    input wire [N*T-1:0] i_tile_response_error,
    input wire [N*T*3-1:0] i_tile_power_state,
    output wire [N*T-1:0] o_tile_request_valid,
    output wire [N*T*3-1:0] o_tile_request_state
);
    import array_pkg::*;

    localparam logic [4:0] CMD_POWER = 5'd15;
    localparam logic [4:0] ST_ACTIVE = 5'd1, ST_IDLE_ON = 5'd3;
    localparam logic [3:0] CP_RUN = 4'd1, CP_IDLE_ON = 4'd2, CP_CLOCK_GATE = 4'd3,
        CP_RETENTION = 4'd4, CP_OFF = 4'd5, CP_SET_POINT = 4'd6, CP_RECOVER = 4'd8,
        CP_TILE_ON = 4'd9, CP_TILE_RETENTION = 4'd10, CP_TILE_OFF = 4'd11;
    localparam logic [2:0] TP_ACTIVE = 3'd0, TP_RETENTION = 3'd3, TP_OFF = 3'd4;
    localparam int TW = 32;
    localparam logic [7:0] ERR_RESIDENCY = 8'd6;

    typedef enum logic [2:0] { P_IDLE, P_SEND, P_WAIT, P_RESPOND, P_TILES } phase_t;

    // Request latch and global sequencing.
    phase_t phase;
    logic [N-1:0] target, sent, done;
    logic [N-1:0] failed;
    logic [3:0] cmd_code, cmd_point, cmd_groups;
    logic [N*T-1:0] ttarget, tsent, tdone, tfailed;
    logic [15:0] tag_q;
    logic [15:0] owner_q, kernel_q, generation_q;
    logic [31:0] package_q;
    logic [7:0] epoch_q;
    logic [7:0] error_q;
    logic [TW-1:0] timer;
    logic [N-1:0] configured;

    // Per-cluster usability and identity of the allocation.
    wire [N-1:0] usable;
    wire [N-1:0] present_allocated = i_allocated;
    wire [N-1:0] settled;

    wire [3:0] req_code = i_runtime_power_profile[3:0];
    wire [3:0] req_point = i_runtime_power_profile[7:4];
    wire is_tile_code = req_code == CP_TILE_ON || req_code == CP_TILE_RETENTION || req_code == CP_TILE_OFF;
    wire code_known = req_code == CP_RUN || req_code == CP_IDLE_ON || req_code == CP_CLOCK_GATE ||
        req_code == CP_RETENTION || req_code == CP_OFF || req_code == CP_SET_POINT || req_code == CP_RECOVER ||
        is_tile_code;
    wire [7:0] req_tiles = i_runtime_mapping_variant;
    wire [3:0] req_groups = i_runtime_flags[3:0];
    // Tile and group fields are legal only on the commands that define them.
    wire tile_fields_ok = is_tile_code ? (req_tiles != 0 && (req_tiles & ~TILE_PG_MASK) == 0 &&
        (req_tiles >> T) == 0) : req_tiles == 0;
    wire group_fields_ok = req_code == CP_RETENTION ?
        (i_runtime_flags[7:4] == 0 && (req_groups == 0 || req_groups[3:2] == 2'b11)) : i_runtime_flags == 0;

    // Every power-gateable tile of a cluster is on (ACTIVE, STALLED or IDLE).
    logic [N-1:0] tiles_on;
    always @* begin
        for (int c = 0; c < N; c++) begin
            tiles_on[c] = 1'b1;
            for (int t = 0; t < T; t++)
                if (TILE_PG_MASK[t] && i_tile_power_state[(c*T+t)*3+:3] > 3'd2) tiles_on[c] = 1'b0;
        end
    end

    // A SET_POINT must name every cluster of a rail it touches: one regulator, one operating point.
    logic rail_closed;
    always @* begin
        rail_closed = 1'b1;
        for (int a = 0; a < N; a++)
            for (int b = 0; b < N; b++)
                if (i_runtime_cluster_mask[a] && RAIL_GROUPS[a*4+:4] == RAIL_GROUPS[b*4+:4] &&
                    !i_runtime_cluster_mask[b]) rail_closed = 1'b0;
    end

    logic [7:0] request_error;
    always @* begin
        request_error = ARRAY_OK;
        if (i_runtime_manifest_hash !== ARCHITECTURE_HASH) request_error = ARRAY_ERR_PACKAGE;
        else if (!code_known || !group_fields_ok || !tile_fields_ok ||
            i_runtime_qos_profile != 0 || (req_code != CP_SET_POINT && req_point != 0) ||
            (req_code == CP_SET_POINT && req_point >= NUM_OPERATING_POINTS))
            request_error = ARRAY_ERR_UNSUPPORTED;
        else if (i_runtime_cluster_mask == 0) request_error = ARRAY_ERR_RESOURCE;
        else if (req_code == CP_SET_POINT && !rail_closed) request_error = ARRAY_ERR_RESOURCE;
        else begin
            for (int c = 0; c < N; c++) begin
                if (request_error == ARRAY_OK && i_runtime_cluster_mask[c]) begin
                    if (i_fatal[c] || i_running[c] || (i_allocated[c] && (req_code == CP_OFF ||
                        req_code == CP_TILE_OFF)))
                        request_error = ARRAY_ERR_STATE;
                    else if (is_tile_code && !usable[c]) request_error = ARRAY_ERR_STATE;
                    else if ((req_code == CP_RETENTION || req_code == CP_OFF) && !tiles_on[c])
                        request_error = ARRAY_ERR_STATE;
                    else if (i_allocated[c]) begin
                        if (i_owner_ids[c*16+:16] != i_runtime_owner_id ||
                            i_kernel_ids[c*16+:16] != i_runtime_kernel_id) request_error = ARRAY_ERR_OWNER;
                        else if (i_allocation_generations[c*16+:16] != i_runtime_allocation_generation)
                            request_error = ARRAY_ERR_GENERATION;
                        else if (i_array_package_ids[c*32+:32] != i_runtime_array_package_id)
                            request_error = ARRAY_ERR_PACKAGE;
                        else if (i_execution_epochs[c*8+:8] != i_runtime_execution_epoch)
                            request_error = ARRAY_ERR_EPOCH;
                    end
                end
            end
        end
    end

    // The array root and this controller exclude each other on the runtime interface.
    wire is_power = i_runtime_command == CMD_POWER;
    // A manager rebinds to a changed allocation and revalidates it before it takes commands; wait for that.
    wire idle_ready = phase == P_IDLE && !i_control_busy && (&configured) && (&settled) &&
        i_test_mode === 1'b0;
    assign o_runtime_ready = idle_ready;
    wire fire = i_runtime_valid === 1'b1 && is_power && idle_ready;
    assign o_busy = phase != P_IDLE;

    wire [N-1:0] cmd_ready, resp_valid;
    wire [N*168-1:0] resp_record = i_ctl_response_record;
    genvar g;
    generate
        for (g = 0; g < N; g++) begin : g_cluster
            // The identity the manager checks: allocation owner, or only the cluster ID when free.
            wire alloc = i_allocated[g];
            wire [15:0] id_owner = alloc ? i_owner_ids[g*16+:16] : 16'd0;
            wire [15:0] id_kernel = alloc ? i_kernel_ids[g*16+:16] : 16'd0;
            wire [31:0] id_package = alloc ? i_array_package_ids[g*32+:32] : 32'd0;
            wire [15:0] id_generation = alloc ? i_allocation_generations[g*16+:16] : 16'd0;
            wire [7:0] id_epoch = alloc ? i_execution_epochs[g*8+:8] : 8'd0;
            wire [95:0] identity = {id_epoch, id_generation, id_package, id_kernel, id_owner, CLUSTER_IDS[g*8+:8]};

            assign o_ctl_cluster_allocated[g] = alloc;
            // The manager rebinds to a changed allocation while the array holds the cluster until it is bound.
            assign o_ctl_array_execution_hold[g] = !settled[g];
            // A new allocation must be validated by the array before the cluster is usable: ask for that wake.
            assign o_ctl_runtime_wakeup_required[g] = settled[g] && !i_ctl_state_valid[g] &&
                !i_ctl_transition_active[g] && (i_ctl_power_state[g*5+:5] == ST_ACTIVE ||
                i_ctl_power_state[g*5+:5] == ST_IDLE_ON) && !i_ctl_fatal_error[g];
            assign o_ctl_allocation_owner_id[g*16+:16] = id_owner;
            assign o_ctl_allocation_kernel_id[g*16+:16] = id_kernel;
            assign o_ctl_allocation_package_id[g*32+:32] = id_package;
            assign o_ctl_allocation_generation[g*16+:16] = id_generation;
            assign o_ctl_execution_epoch[g*8+:8] = id_epoch;

            assign o_ctl_command_valid[g] = phase == P_SEND && target[g] && !sent[g];
            for (genvar t = 0; t < T; t++) begin : g_tile
                wire x = ttarget[g*T+t];
                assign o_tile_request_valid[g*T+t] = phase == P_TILES && x && !tsent[g*T+t];
                assign o_tile_request_state[(g*T+t)*3+:3] = cmd_code == CP_TILE_OFF ? TP_OFF :
                    cmd_code == CP_TILE_RETENTION ? TP_RETENTION : TP_ACTIVE;
            end
            // RUN powers the cluster and releases the clock. The manager reaches ACTIVE only when the array
            // authorizes execution, which array_control does by lifecycle commands, so the wake target is IDLE_ON.
            assign o_ctl_command[g*4+:4] = cmd_code == CP_RUN ? CP_IDLE_ON : cmd_code;
            assign o_ctl_command_cluster_id[g*8+:8] = CLUSTER_IDS[g*8+:8];
            assign o_ctl_command_owner_id[g*16+:16] = id_owner;
            assign o_ctl_command_kernel_id[g*16+:16] = id_kernel;
            assign o_ctl_command_package_id[g*32+:32] = id_package;
            assign o_ctl_command_allocation_generation[g*16+:16] = id_generation;
            assign o_ctl_command_execution_epoch[g*8+:8] = id_epoch;
            assign o_ctl_command_target_state[g*5+:5] =
                cmd_code == CP_RETENTION ? 5'd9 : cmd_code == CP_OFF ? 5'd10 :
                cmd_code == CP_CLOCK_GATE ? 5'd4 : cmd_code == CP_RUN || cmd_code == CP_IDLE_ON || cmd_code == CP_RECOVER ? 5'd3 :
                i_ctl_power_state[g*5+:5];
            assign o_ctl_command_operating_point[g*4+:4] = cmd_point;
            assign o_ctl_command_expected_idle_cycles[g*48+:48] = 48'h0000_ffff_ffff;
            assign o_ctl_command_state_policy_id[g*8+:8] = cmd_code == CP_RETENTION ? {4'd0, cmd_groups} : 8'd0;
            assign o_ctl_command_flags[g*16+:16] = 16'd0;
            assign o_ctl_command_tag[g*16+:16] = tag_q;
            assign o_ctl_config_valid[g] = !configured[g] && i_ctl_config_ready[g];
            assign o_ctl_config_allowed_states[g*32+:32] = 32'h0000_061e;
            assign o_ctl_revalidate_ready[g] = 1'b1;

            // Tagged validation authority: the request must carry the identity this array holds.
            wire [95:0] request_identity = i_ctl_revalidate_record[g*145+:96];
            wire match = request_identity == identity;
            logic pending;
            logic [149:0] record_q;
            assign o_ctl_revalidate_response_valid[g] = pending;
            assign o_ctl_revalidate_response_record[g*150+:150] = record_q;
            always @(posedge i_clk) begin
                if (i_rstb !== 1'b1) pending <= 1'b0;
                else if (!pending && i_ctl_revalidate_valid[g]) begin
                    pending <= 1'b1;
                    record_q <= {match ? 4'd15 : 4'd0, match ? 2'd0 : 2'd1,
                        i_ctl_revalidate_record[g*145+:144]};
                end else if (pending && i_ctl_revalidate_response_ready[g]) pending <= 1'b0;
            end

            assign usable[g] = (i_ctl_power_state[g*5+:5] == ST_ACTIVE || i_ctl_power_state[g*5+:5] == ST_IDLE_ON) &&
                !i_ctl_transition_active[g] && i_ctl_state_valid[g] && !i_ctl_fatal_error[g];
            assign cmd_ready[g] = i_ctl_command_ready[g];
            // The manager adopts a changed allocation once the cluster is idle; commands wait for that.
            assign settled[g] = i_ctl_allocation_identity[g*96+:96] == identity;
            assign resp_valid[g] = i_ctl_response_valid[g] && resp_record[g*168+152+:16] == tag_q;

            always @(posedge i_clk) begin
                if (i_rstb !== 1'b1) configured[g] <= 1'b0;
                else if (o_ctl_config_valid[g]) configured[g] <= 1'b1;
            end
        end
    endgenerate
    assign o_cluster_usable = usable;

    assign o_response_valid = phase == P_RESPOND;
    assign o_response_command = CMD_POWER;
    assign o_response_error_code = error_q;
    assign o_response_status = error_q != ARRAY_OK ? 4'd1 : 4'd0;
    assign o_response_cluster_mask = target;
    assign o_response_tag = tag_q;

    always @(posedge i_clk) begin
        if (i_rstb !== 1'b1) begin
            phase <= P_IDLE;
            target <= '0;
            sent <= '0;
            done <= '0;
            failed <= '0;
            error_q <= ARRAY_OK;
            timer <= '0;
            tag_q <= '0;
            cmd_code <= '0;
            cmd_point <= '0;
            cmd_groups <= '0;
            ttarget <= '0;
            tsent <= '0;
            tdone <= '0;
            tfailed <= '0;
        end else begin
            case (phase)
                P_IDLE: if (fire) begin
                    tag_q <= i_runtime_tag;
                    target <= i_runtime_cluster_mask;
                    cmd_code <= req_code;
                    cmd_point <= req_point;
                    cmd_groups <= req_groups;
                    sent <= '0;
                    done <= '0;
                    failed <= '0;
                    tsent <= '0;
                    tdone <= '0;
                    tfailed <= '0;
                    for (int c = 0; c < N; c++)
                        for (int t = 0; t < T; t++)
                            ttarget[c*T+t] <= is_tile_code && i_runtime_cluster_mask[c] && req_tiles[t];
                    timer <= '0;
                    error_q <= request_error;
                    phase <= request_error != ARRAY_OK ? P_RESPOND : is_tile_code ? P_TILES : P_SEND;
                end
                P_SEND: begin
                    timer <= timer + 1'b1;
                    for (int c = 0; c < N; c++) begin
                        if (o_ctl_command_valid[c] && cmd_ready[c]) sent[c] <= 1'b1;
                        // A manager can answer in the cycle after the accept, before WAIT starts.
                        if (target[c] && sent[c] && !done[c] && resp_valid[c]) begin
                            if (resp_record[c*168+103+:8] == ERR_RESIDENCY) sent[c] <= 1'b0;
                            else begin
                                done[c] <= 1'b1;
                                if (resp_record[c*168+100+:3] != 3'd0) failed[c] <= 1'b1;
                            end
                        end
                    end
                    if (sent == target) begin
                        phase <= P_WAIT;
                        timer <= '0;
                    end else if (timer >= TIMEOUT_CYCLES) begin
                        error_q <= ARRAY_ERR_TIMEOUT;
                        phase <= P_RESPOND;
                    end
                end
                P_WAIT: begin
                    timer <= timer + 1'b1;
                    for (int c = 0; c < N; c++)
                        if (target[c] && !done[c] && resp_valid[c]) begin
                            // Minimum residency not met yet: send the command again.
                            if (resp_record[c*168+103+:8] == ERR_RESIDENCY) begin
                                sent[c] <= 1'b0;
                            end else begin
                                done[c] <= 1'b1;
                                if (resp_record[c*168+100+:3] != 3'd0) failed[c] <= 1'b1;
                            end
                        end
                    if ((target & ~sent) != 0) phase <= P_SEND;
                    else if (done == target) begin
                        error_q <= failed != 0 ? ARRAY_ERR_CLUSTER : ARRAY_OK;
                        phase <= P_RESPOND;
                    end else if (timer >= TIMEOUT_CYCLES) begin
                        error_q <= ARRAY_ERR_TIMEOUT;
                        phase <= P_RESPOND;
                    end
                end
                P_TILES: begin
                    timer <= timer + 1'b1;
                    for (int x = 0; x < N*T; x++) begin
                        if (o_tile_request_valid[x] && i_tile_request_ready[x]) tsent[x] <= 1'b1;
                        // A tile answers in the cycle after it accepts, and holds the answer for one clock.
                        if (ttarget[x] && tsent[x] && !tdone[x] && i_tile_response_valid[x]) begin
                            tdone[x] <= 1'b1;
                            if (i_tile_response_error[x]) tfailed[x] <= 1'b1;
                        end
                    end
                    if (tdone == ttarget) begin
                        error_q <= tfailed != 0 ? ARRAY_ERR_CLUSTER : ARRAY_OK;
                        phase <= P_RESPOND;
                    end else if (timer >= TIMEOUT_CYCLES) begin
                        error_q <= ARRAY_ERR_TIMEOUT;
                        phase <= P_RESPOND;
                    end
                end
                P_RESPOND: if (i_response_ready) phase <= P_IDLE;
                default: phase <= P_IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
