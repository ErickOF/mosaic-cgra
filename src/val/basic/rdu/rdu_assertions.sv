`timescale 1ns / 1ps

// Verification-only immediate assertions for spec 8.18, instantiated by the
// optional MOSAIC_RDU_ASSERTIONS hook in basic/rdu.sv. An independent stage
// model per channel checks that each output is the token that entered exactly
// the selected number of advances earlier (tokens leave in order, none lost or
// duplicated), that zero delay passes the input through, that flush empties
// the partition, and that the flags agree with the model. Checking pauses on
// unknown controls or a raised token-count integrity error (spec 8.15 fault
// injection) and resumes after reset or a channel flush.
module rdu_assertions #(
    parameter integer DATA_BITS = 32,
    parameter integer CHANNELS = 2,
    parameter integer SLOTS = 8,
    parameter integer CAPACITY_WIDTH = 4,
    parameter logic [CHANNELS*CAPACITY_WIDTH-1:0] CHANNEL_CAPACITY = '0,
    parameter integer ASYNC_RESET = 0
) (
    input wire i_clk, i_rstb, i_advance,
    input wire [CHANNELS-1:0] i_channel_enable,
    input wire [CHANNELS*CAPACITY_WIDTH-1:0] i_delay,
    input wire [CHANNELS*DATA_BITS-1:0] i_input_data,
    input wire [CHANNELS-1:0] i_input_valid, i_flush,
    input wire [CHANNELS*DATA_BITS-1:0] o_output_data,
    input wire [CHANNELS-1:0] o_output_valid, o_output_transfer, o_channel_empty,
    input wire o_all_empty,
    input wire [CHANNELS-1:0] o_config_error, o_integrity_error
);
    logic [DATA_BITS-1:0] stage_data [SLOTS];
    bit stage_valid [SLOTS];
    bit known [CHANNELS];

    function automatic integer capacity(input integer channel);
        capacity = integer'(CHANNEL_CAPACITY[channel*CAPACITY_WIDTH+:CAPACITY_WIDTH]);
    endfunction

    function automatic integer base(input integer channel);
        base = 0;
        for (integer c = 0; c < channel; c++) base += capacity(c);
    endfunction

    task automatic clear(input integer channel);
        begin
            for (integer s = 0; s < capacity(channel); s++) stage_valid[base(channel) + s] = 1'b0;
            known[channel] = 1'b1;
        end
    endtask

    initial for (integer c = 0; c < CHANNELS; c++) known[c] = 1'b0;

    always @(negedge i_rstb) if (ASYNC_RESET != 0) for (integer c = 0; c < CHANNELS; c++) clear(c);

    always @(posedge i_clk) begin : check
        integer b, cap, d;
        bit legal, enable, exp_valid, any;
        logic [DATA_BITS-1:0] exp_data;
        for (integer c = 0; c < CHANNELS; c++) begin
            b = base(c);
            cap = capacity(c);
            if (i_rstb === 1'b0) clear(c);
            else if (!known[c] || ^{i_rstb, i_advance, i_channel_enable[c], i_flush[c],
                    i_input_valid[c], i_delay[c*CAPACITY_WIDTH+:CAPACITY_WIDTH]} === 1'bx ||
                    o_integrity_error[c] !== 1'b0) begin
                known[c] = 1'b0;
                if (i_rstb === 1'b1 && i_flush[c] === 1'b1) clear(c);
            end else begin
                d = integer'(i_delay[c*CAPACITY_WIDTH+:CAPACITY_WIDTH]);
                legal = d <= cap;
                enable = i_channel_enable[c];
                any = 1'b0;
                for (integer s = 0; s < cap; s++) any |= stage_valid[b + s];
                assert (o_channel_empty[c] === !any)
                    else $fatal(1, "RDU assertion failed: channel %0d empty flag", c);
                assert (o_config_error[c] === (enable && !legal))
                    else $fatal(1, "RDU assertion failed: channel %0d config error", c);
                exp_valid = 1'b0;
                exp_data = '0;
                if (enable && legal && !i_flush[c]) begin
                    if (d == 0) begin
                        exp_valid = i_input_valid[c];
                        exp_data = i_input_data[c*DATA_BITS+:DATA_BITS];
                    end else begin
                        exp_valid = stage_valid[b + d - 1];
                        exp_data = stage_data[b + d - 1];
                    end
                end
                assert (o_output_valid[c] === exp_valid)
                    else $fatal(1, "RDU assertion failed: channel %0d valid, delay %0d", c, d);
                assert (o_output_transfer[c] === (i_advance && exp_valid))
                    else $fatal(1, "RDU assertion failed: channel %0d transfer", c);
                if (exp_valid) begin
                    assert (o_output_data[c*DATA_BITS+:DATA_BITS] === exp_data)
                        else $fatal(1, "RDU assertion failed: channel %0d token order", c);
                end
                if (i_flush[c]) clear(c);
                else if (i_advance && enable && legal) begin
                    for (integer s = cap - 1; s >= 0; s--) begin
                        if (s < d) begin
                            if (s == 0) begin
                                stage_valid[b] = i_input_valid[c];
                                if (i_input_valid[c]) stage_data[b] = i_input_data[c*DATA_BITS+:DATA_BITS];
                            end else begin
                                if (stage_valid[b + s - 1]) stage_data[b + s] = stage_data[b + s - 1];
                                stage_valid[b + s] = stage_valid[b + s - 1];
                            end
                        end
                    end
                end
            end
        end
    end
endmodule
