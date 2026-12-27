`timescale 1ns / 1ps
`default_nettype none
// Always-on fan-out of one power request to every tile body of a domain.
//
// One request carries a tile mask and one target state (tile_shell POWER_* encoding:
// 0 ACTIVE, 3 RETENTION, 4 OFF). The block offers the native per-tile request to every
// named tile, collects every native response and answers once. It adds no power sequencing:
// isolation, supply and reset order stay in the tile_power_controller of each tile, and the
// supply acknowledgements of each tile keep their own timeouts.
//
// Rules
//  - One group request at a time. A second one waits on o_request_ready.
//  - The native port of a tile keeps working. A native request in flight finishes first;
//    while a group request names a tile, new native requests on that tile wait.
//  - A tile that is already in the target state is not asked again.
//  - PRECHECK=1: before a request that removes power, every named tile must be quiescent.
//    If one is not, nothing is requested and the answer names the tiles (GROUP_ERR_BUSY).
//  - A tile that refuses later gives GROUP_ERR_TILE. The tiles that accepted keep their new
//    state: the answer names the ones that did not, and the caller decides.
//  - TIMEOUT_CYCLES bounds the wait. After GROUP_ERR_TIMEOUT a late native response is
//    absorbed here and never counted for a later request.
//  - STAGGER_CYCLES > 0 separates the wake-up of consecutive tiles (supply inrush).
module power_group_controller #(
    parameter TILES = 4,
    parameter TAG_WIDTH = 8,
    parameter TIMEOUT_CYCLES = 512,
    parameter STAGGER_CYCLES = 0,
    parameter PRECHECK = 1,
    // Tiles whose body can be power gated. A request that names another tile is rejected.
    parameter logic [TILES-1:0] GATEABLE_MASK = {TILES{1'b1}},
    localparam int T = TILES
) (
    input wire i_clk,
    input wire i_rstb,
    // Group request and response.
    input wire i_request_valid,
    output wire o_request_ready,
    input wire [T-1:0] i_request_mask,
    input wire [2:0] i_request_state,
    input wire [TAG_WIDTH-1:0] i_request_tag,
    output wire o_response_valid,
    input wire i_response_ready,
    output wire [2:0] o_response_error_code,
    output wire [T-1:0] o_response_failed_mask,
    output wire [TAG_WIDTH-1:0] o_response_tag,
    output wire o_busy,
    // Native per-tile requests from outside. Response payloads bypass this block.
    input wire [T-1:0] i_tile_request_valid,
    output wire [T-1:0] o_tile_request_ready,
    input wire [T*3-1:0] i_tile_request_state,
    output wire [T-1:0] o_tile_response_valid,
    input wire [T-1:0] i_tile_response_ready,
    // Native power interface and status of each tile shell.
    output wire [T-1:0] o_shell_request_valid,
    input wire [T-1:0] i_shell_request_ready,
    output wire [T*3-1:0] o_shell_request_state,
    input wire [T-1:0] i_shell_response_valid,
    output wire [T-1:0] o_shell_response_ready,
    input wire [T-1:0] i_shell_response_error,
    input wire [T*3-1:0] i_shell_power_state,
    input wire [T-1:0] i_shell_quiescent
);
    localparam logic [2:0] POWER_ACTIVE = 3'd0, POWER_IDLE = 3'd2, POWER_RETENTION = 3'd3,
        POWER_OFF = 3'd4;
    localparam logic [2:0] GROUP_OK = 3'd0, GROUP_ERR_REQUEST = 3'd1, GROUP_ERR_BUSY = 3'd2,
        GROUP_ERR_TILE = 3'd3, GROUP_ERR_TIMEOUT = 3'd4;
    localparam int CW = $clog2(64'(TIMEOUT_CYCLES) + 1);
    localparam int SW = STAGGER_CYCLES > 1 ? $clog2(STAGGER_CYCLES) : 1;

    if (!(TILES >= 1 && TAG_WIDTH >= 1 && TIMEOUT_CYCLES >= 1 && STAGGER_CYCLES >= 0 &&
        (PRECHECK == 0 || PRECHECK == 1))) begin : g_invalid_parameters
        power_group_controller_parameters_must_be_valid invalid_parameters ();
    end

    typedef enum logic [1:0] { G_IDLE, G_CHECK, G_RUN, G_RESPOND } phase_t;
    phase_t phase;
    logic [T-1:0] target;    // tiles named by the request
    logic [T-1:0] admitted;  // tiles the stagger already released
    logic [T-1:0] sent;      // native request of this group request accepted
    logic [T-1:0] done;      // native response of this group request received, or skipped
    logic [T-1:0] failed;
    logic [T-1:0] owned;     // group request outstanding in the tile, also after a timeout
    logic [T-1:0] native;    // native request outstanding in the tile
    logic [2:0] state;
    logic [2:0] error;
    logic [TAG_WIDTH-1:0] tag;
    logic [CW-1:0] timer;
    logic [SW-1:0] stagger;

    wire running = phase == G_CHECK || phase == G_RUN;
    wire [T-1:0] held = running ? target : '0;
    wire [T-1:0] offer = phase == G_RUN ? target & admitted & ~sent & ~done & ~owned & ~native : '0;
    wire [T-1:0] group_fire = offer & i_shell_request_ready;
    wire [T-1:0] native_open = ~held & ~owned & ~native;
    wire [T-1:0] native_fire = i_tile_request_valid & o_tile_request_ready;
    wire [T-1:0] group_answer = i_shell_response_valid & owned;
    wire [T-1:0] native_answer = i_shell_response_valid & ~owned & i_tile_response_ready;
    wire [T-1:0] next_done = done | (group_answer & sent);

    // Tiles already in the target state. ACTIVE, STALLED and IDLE all mean the body is on.
    logic [T-1:0] settled;
    always_comb
        for (int t = 0; t < T; t++)
            settled[t] = state == POWER_ACTIVE ? i_shell_power_state[t*3+:3] <= POWER_IDLE :
                i_shell_power_state[t*3+:3] == state;
    wire [T-1:0] pending = target & ~settled;
    wire [T-1:0] blocked = PRECHECK == 1 && state != POWER_ACTIVE ? pending & ~i_shell_quiescent : '0;

    // The lowest tile still waiting for its turn.
    wire [T-1:0] waiting = target & ~admitted;
    wire [T-1:0] first_waiting = waiting & (~waiting + T'(1));
    wire staggered = STAGGER_CYCLES > 0 && state == POWER_ACTIVE;

    wire request_legal = i_request_mask != 0 && (i_request_mask & ~GATEABLE_MASK) == 0 &&
        (i_request_state == POWER_ACTIVE || i_request_state == POWER_RETENTION ||
        i_request_state == POWER_OFF);

    assign o_request_ready = i_rstb === 1'b1 && phase == G_IDLE;
    assign o_busy = phase != G_IDLE;
    assign o_response_valid = phase == G_RESPOND;
    assign o_response_error_code = error;
    assign o_response_failed_mask = failed;
    assign o_response_tag = tag;

    assign o_tile_request_ready = i_shell_request_ready & native_open;
    assign o_shell_request_valid = offer | (i_tile_request_valid & native_open);
    for (genvar t = 0; t < T; t++) begin : g_tile
        assign o_shell_request_state[t*3+:3] = offer[t] ? state : i_tile_request_state[t*3+:3];
    end
    assign o_tile_response_valid = i_shell_response_valid & ~owned;
    assign o_shell_response_ready = owned | i_tile_response_ready;

    always_ff @(posedge i_clk) begin
        if (i_rstb !== 1'b1) begin
            phase <= G_IDLE;
            target <= '0;
            admitted <= '0;
            sent <= '0;
            done <= '0;
            failed <= '0;
            owned <= '0;
            native <= '0;
            state <= POWER_ACTIVE;
            error <= GROUP_OK;
            tag <= '0;
            timer <= '0;
            stagger <= '0;
        end else begin
            owned <= (owned & ~group_answer) | group_fire;
            native <= (native & ~native_answer) | native_fire;

            case (phase)
                G_IDLE: if (i_request_valid === 1'b1) begin
                    target <= i_request_mask;
                    state <= i_request_state;
                    tag <= i_request_tag;
                    admitted <= '0;
                    sent <= '0;
                    done <= '0;
                    timer <= '0;
                    stagger <= '0;
                    failed <= request_legal ? '0 : i_request_mask;
                    error <= request_legal ? GROUP_OK : GROUP_ERR_REQUEST;
                    phase <= request_legal ? G_CHECK : G_RESPOND;
                end
                // Decide with every earlier request on these tiles already answered.
                G_CHECK: begin
                    timer <= timer + 1'b1;
                    if ((target & (native | owned)) == 0) begin
                        done <= target & settled;
                        admitted <= staggered ? (target & settled) : target;
                        timer <= '0;
                        if (blocked != 0) begin
                            failed <= blocked;
                            error <= GROUP_ERR_BUSY;
                            phase <= G_RESPOND;
                        end else phase <= pending == 0 ? G_RESPOND : G_RUN;
                    end else if (64'(timer) >= 64'(TIMEOUT_CYCLES) - 1) begin
                        failed <= target & (native | owned);
                        error <= GROUP_ERR_TIMEOUT;
                        phase <= G_RESPOND;
                    end
                end
                G_RUN: begin
                    sent <= sent | group_fire;
                    done <= next_done;
                    failed <= failed | (group_answer & sent & i_shell_response_error);

                    if (waiting != 0) begin
                        if (stagger == 0) begin
                            admitted <= admitted | first_waiting;
                            stagger <= SW'(STAGGER_CYCLES > 0 ? STAGGER_CYCLES - 1 : 0);
                        end else stagger <= stagger - 1'b1;
                    end else timer <= timer + 1'b1;

                    if (next_done == target) begin
                        error <= (failed | (group_answer & sent & i_shell_response_error)) != 0 ?
                            GROUP_ERR_TILE : GROUP_OK;
                        phase <= G_RESPOND;
                    end else if (64'(timer) >= 64'(TIMEOUT_CYCLES) - 1) begin
                        failed <= failed | (group_answer & sent & i_shell_response_error) |
                            (target & ~next_done);
                        error <= GROUP_ERR_TIMEOUT;
                        phase <= G_RESPOND;
                    end
                end
                G_RESPOND: if (i_response_ready === 1'b1) phase <= G_IDLE;
                default: phase <= G_IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
