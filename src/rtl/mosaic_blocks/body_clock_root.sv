`timescale 1ns / 1ps
`default_nettype none

// Root clock gate of a tile body (u_body, the PD_BODY power domain). It stays in the
// always-on shell side. ROOT_CLOCK_GATE = 0 passes i_clk through and adds no state.
//
// The gate only removes edges that cannot change any register of the body. The enable is
// decided in the same cycle, so no transfer waits for the clock:
//   - i_clock_enable is the enable that the body already receives from tile_shell.
//   - i_activity joins what the body registers without that enable: flush, start, resume,
//     validation, faults, monitoring counters and the tile's own ports.
//   - A change of the execution state or of the active context opens the gate by itself.
//   - Every reason keeps the clock for one more edge (activity_q), so a register that
//     follows another one settles before the clock stops.
// An unknown value opens the gate. Test and scan keep it open.
// While the body supply is off (i_power_enable low) the gate is closed.
module body_clock_root #(
    parameter int ROOT_CLOCK_GATE = 0,
    parameter int CONTEXT_WIDTH = 1
) (
    input wire i_clk,
    input wire i_rstb,
    input wire i_test_enable,
    input wire i_power_enable,
    input wire i_isolate,
    input wire i_clock_enable,
    input wire i_activity,
    input wire [3:0] i_execution_state,
    input wire [CONTEXT_WIDTH-1:0] i_context,
    output wire o_clk
);
    if (ROOT_CLOCK_GATE == 0) begin : g_free
        assign o_clk = i_clk;
    end else begin : g_root
        logic [CONTEXT_WIDTH+3:0] seen_q;
        logic activity_q;
        wire [CONTEXT_WIDTH+3:0] seen_now = {i_execution_state, i_context};
        wire changed = seen_now !== seen_q;
        wire activity = i_rstb !== 1'b1 || i_isolate !== 1'b0 || i_clock_enable !== 1'b0 ||
            i_activity !== 1'b0 || changed;
        wire enable = i_power_enable !== 1'b0 && (activity || activity_q !== 1'b0);

        always_ff @(posedge i_clk) begin
            if (changed) seen_q <= seen_now;
        end

        always_ff @(posedge i_clk) activity_q <= activity;

        clock_gate u_gate (
            .i_clk(i_clk),
            .i_enable(enable),
            .i_test_enable(i_test_enable !== 1'b0),
            .o_gclk(o_clk)
        );
    end
endmodule
`default_nettype wire
