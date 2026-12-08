// Component-level experiment harness. No synthesis or technology models are required.
module activity_tb;
    logic i_clk;
    logic i_active;
    logic i_clock_gating;
    logic i_operand_isolation;
    logic i_write_suppression;
    logic [31:0] i_data;
    wire o_gclk;
    wire [31:0] o_operand;
    wire o_write;
    wire o_suppressed;
    logic [31:0] o_result;
    integer o_clock_pulses = 0;
    integer o_write_events = 0;
    integer o_register_writes = 0;

    clock_gate u_clock_gate (
        .i_clk(i_clk),
        .i_enable(!i_clock_gating || i_active),
        .i_test_enable(1'b0),
        .o_gclk(o_gclk)
    );
    operand_isolation #(.WIDTH(32)) u_operand_isolation (
        .i_data(i_data),
        .i_isolate(i_operand_isolation && !i_active),
        .o_data(o_operand)
    );
    write_gate #(.WIDTH(1)) u_write_gate (
        .i_write_enable(1'b1),
        .i_suppress(i_write_suppression && !i_active),
        .o_write_enable(o_write),
        .o_write_suppressed(o_suppressed)
    );

    // Observe actual gate outputs, including redundant writes during inactive slots.
    always @(posedge o_gclk) begin
        o_clock_pulses <= o_clock_pulses + 1;
        if (o_write) begin
            o_result <= o_operand;
            o_register_writes <= o_register_writes + 1;
        end
    end
    always @(posedge i_clk) begin
        if (o_write) o_write_events <= o_write_events + 1;
    end
endmodule
