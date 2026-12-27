`timescale 1ns / 1ps
`default_nettype none

// SFT native softmax unit: the fused per-element primitives of a numerically stable
// softmax over a row of logits, with the row maximum supplied by the program (input B).
//   mode 0 EXPSUB  y = exp(a - b)
//   mode 1 EXPSUM  y = exp(a - b) and the running sum S += exp(a - b)
//   mode 2 NORM    y = exp(a - b) / S      (second pass over the same logits)
//   mode 3 CLEAR   S = 0, result 0
// exp(-t) uses 2^(-t log2 e) = 2^-k * 2^-f with a 64-interval interpolated table; the sum
// keeps TABLE_FRACTION (24) fraction bits in SUM_WIDTH = 40 bits (2^16 terms), and NORM
// divides exactly: y = floor((2 * e * 2^OUTPUT_FRACTION + S) / (2 * S)), round half up.
// A positive a - b is clamped to 0 and flagged saturated (the maximum is the caller's).
// Flags: saturated (input clamp or output clip), invalid (NORM with S = 0, result 0),
// zero (exp underflowed to 0). The sum survives i_flush and is only cleared by mode 3 or
// reset; the registered ready/valid protocol is that of sft_function_unit.
module sft_softmax_unit #(
    parameter INPUT_WIDTH = 16,
    parameter INPUT_FRACTION_WIDTH = 8,
    parameter OUTPUT_WIDTH = 16,
    parameter OUTPUT_FRACTION_WIDTH = 12,
    parameter CONTEXT_ID_WIDTH = 8,
    parameter REQUEST_TAG_WIDTH = 16,
    parameter ASYNC_RESET = 0,
    localparam bit PARAMETERS_VALID =
        ((INPUT_WIDTH >= 2 && INPUT_WIDTH <= 28) === 1'b1) &&
        ((INPUT_FRACTION_WIDTH >= 0 && INPUT_FRACTION_WIDTH < INPUT_WIDTH &&
            INPUT_FRACTION_WIDTH <= 24) === 1'b1) &&
        ((OUTPUT_WIDTH >= 2 && OUTPUT_WIDTH <= 32) === 1'b1) &&
        ((OUTPUT_FRACTION_WIDTH >= 0 && OUTPUT_FRACTION_WIDTH < OUTPUT_WIDTH &&
            OUTPUT_FRACTION_WIDTH <= 24) === 1'b1) &&
        ((CONTEXT_ID_WIDTH >= 1) === 1'b1) && ((REQUEST_TAG_WIDTH >= 1) === 1'b1),
    localparam int IW = PARAMETERS_VALID ? INPUT_WIDTH : 2,
    localparam int IF = PARAMETERS_VALID ? INPUT_FRACTION_WIDTH : 0,
    localparam int OW = PARAMETERS_VALID ? OUTPUT_WIDTH : 2,
    localparam int OF = PARAMETERS_VALID ? OUTPUT_FRACTION_WIDTH : 0,
    localparam int SW = 40
) (
    input wire i_clk,
    input wire i_rstb,
    input wire i_flush,
    input wire i_request_valid,
    input wire [IW-1:0] i_request_operand,
    input wire [IW-1:0] i_request_operand_b,
    input wire [1:0] i_request_mode,
    input wire [CONTEXT_ID_WIDTH-1:0] i_request_context_id,
    input wire [REQUEST_TAG_WIDTH-1:0] i_request_tag,
    input wire i_result_ready,
    output wire o_request_ready,
    output wire o_result_valid,
    output wire [OW-1:0] o_result_data,
    output wire [CONTEXT_ID_WIDTH-1:0] o_result_context_id,
    output wire [REQUEST_TAG_WIDTH-1:0] o_result_tag,
    output wire o_fatal_error,
    output wire o_result_saturated,
    output wire o_result_invalid,
    output wire o_result_zero,
    output wire [SW-1:0] o_sum
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        sft_softmax_unit_parameters_must_be_valid invalid_parameters ();
    end

    localparam int TF = sft_math_tables_pkg::TABLE_FRACTION;
    typedef logic signed [63:0] s64;
    typedef logic [63:0] u64;

    wire [SW-1:0] sum;

    // exp(a - b) with TF fraction bits and the input-clamp flag.
    logic [31:0] exp_value;
    logic input_clamped;

    always @* begin
        s64 d, t, u, z, entry_low, entry_high, interpolated;
        int k, index;
        u64 f, rem;
        d = s64'($signed(i_request_operand)) - s64'($signed(i_request_operand_b));
        input_clamped = d > 0;
        t = d > 0 ? s64'(0) : -d;
        u = IF <= TF ? t <<< (TF - IF) : t >>> (IF - TF);
        exp_value = '0;

        if (u < (s64'(1) <<< 29)) begin
            z = (u * s64'({32'd0, sft_math_tables_pkg::LOG2E})) >>> TF;
            k = int'(z >>> TF);
            f = u64'(z) & ((u64'(1) << TF) - 1);
            index = int'(f >> 18);
            rem = f & ((u64'(1) << 18) - 1);
            entry_low = s64'({32'd0, sft_math_tables_pkg::exp2neg_table(index)});
            entry_high = s64'({32'd0, sft_math_tables_pkg::exp2neg_table(index + 1)});
            interpolated = entry_low + (((entry_high - entry_low) * s64'(rem)) >>> 18);
            exp_value = k >= 25 ? 32'd0 : 32'(interpolated >>> k);
        end
    end

    // {saturated, invalid, zero, data}, the new sum and its update flag.
    logic [OW+2:0] computed;
    logic [SW-1:0] next_sum;

    always @* begin
        s64 low, high, rounded, clipped;
        u64 numerator, denominator, quotient;
        logic saturated, invalid;
        rounded = '0;
        invalid = 1'b0;
        next_sum = sum;
        saturated = 1'b0;

        if (i_request_mode == 2'd3) begin
            next_sum = '0;
        end else begin
            saturated = input_clamped;

            if (i_request_mode == 2'd2) begin
                if (sum == 0) begin
                    invalid = 1'b1;
                end else begin
                    numerator = (u64'(exp_value) << (OF + 1)) + u64'(sum);
                    denominator = u64'(sum) << 1;
                    quotient = numerator / denominator;
                    rounded = s64'(quotient);
                end
            end else begin
                rounded = OF < TF ? (s64'(exp_value) + (s64'(1) <<< (TF - OF - 1))) >>> (TF - OF) :
                    s64'(exp_value) <<< (OF - TF);

                if (i_request_mode == 2'd1) next_sum = sum + SW'(exp_value);
            end
        end

        low = -(s64'(1) <<< (OW - 1));
        high = (s64'(1) <<< (OW - 1)) - 1;
        clipped = rounded < low ? low : rounded > high ? high : rounded;
        computed = {saturated || clipped != rounded, invalid,
            i_request_mode != 2'd3 && !invalid && exp_value == 0, clipped[OW-1:0]};
    end

    wire request_known = i_request_valid === 1'b1;
    wire busy;
    wire [OW+2:0] held;
    wire [CONTEXT_ID_WIDTH-1:0] held_context;
    wire [REQUEST_TAG_WIDTH-1:0] held_tag;
    wire load = !busy && request_known && i_flush !== 1'b1;
    wire busy_next = i_flush === 1'b1 ? 1'b0 : busy ? i_result_ready !== 1'b1 : request_known;

    dff #(.WIDTH(1 + OW + 3 + CONTEXT_ID_WIDTH + REQUEST_TAG_WIDTH),
          .ASYNC_RESET(ASYNC_RESET != 0)) u_state (
        .i_clk(i_clk),
        .i_rstb(i_rstb !== 1'b0),
        .i_enable(1'b1),
        .i_d({busy_next, load ? computed : held, load ? i_request_context_id : held_context,
              load ? i_request_tag : held_tag}),
        .o_q({busy, held, held_context, held_tag})
    );

    dff #(.WIDTH(SW), .ASYNC_RESET(ASYNC_RESET != 0)) u_sum (
        .i_clk(i_clk),
        .i_rstb(i_rstb !== 1'b0),
        .i_enable(load),
        .i_d(next_sum),
        .o_q(sum)
    );

    assign o_request_ready = !busy;
    assign o_result_valid = busy;
    assign o_result_data = held[OW-1:0];
    assign o_result_zero = held[OW];
    assign o_result_invalid = held[OW+1];
    assign o_result_saturated = held[OW+2];
    assign o_result_context_id = held_context;
    assign o_result_tag = held_tag;
    assign o_fatal_error = 1'b0;
    assign o_sum = sum;
endmodule
`default_nettype wire
