`timescale 1ns / 1ps
`default_nettype none

// SFT native function unit for the elementary functions of the kernel catalog:
//   FUNCTION 0 LOG      natural, base-2 or base-10 logarithm of a positive input
//   FUNCTION 1 ERF      error function, odd, saturating to +-1 beyond |x| = 3
//   FUNCTION 2 ATAN2    atan2(a, b) in radians (a is y, b is x)
//   FUNCTION 3 SIGMOID  1 / (1 + exp(-x)), saturating to 0 and 1 beyond |x| = 10
//   FUNCTION 4 TANH     hyperbolic tangent, odd, saturating to +-1 beyond |x| = 6
// Internal values carry TABLE_FRACTION (24) fraction bits. ERF, SIGMOID and TANH use
// the generated tables of tools/generate_sft_math.py with linear interpolation, LOG
// normalizes by the leading one and interpolates log2(1 + f) between 64 intervals, and
// ATAN2 scales the larger operand to bit 27 and runs 22 CORDIC vectoring iterations
// (quadrant fold by +-pi). The result is rounded half up to the output grid and
// saturated to the signed output range. The ready/valid protocol matches the other
// native SFT units: one request in flight, the result is registered (one cycle) and
// held until i_result_ready; i_flush drops it.
// Flags: saturated (output clipped), invalid (LOG of a negative input), zero (LOG of 0
// returns the most negative value; ATAN2 of (0, 0) returns 0).
module sft_function_unit #(
    parameter FUNCTION = 0,
    parameter INPUT_WIDTH = 16,
    parameter INPUT_FRACTION_WIDTH = 8,
    parameter OUTPUT_WIDTH = 16,
    parameter OUTPUT_FRACTION_WIDTH = 12,
    parameter CONTEXT_ID_WIDTH = 8,
    parameter REQUEST_TAG_WIDTH = 16,
    parameter ASYNC_RESET = 0,
    localparam bit PARAMETERS_VALID =
        ((FUNCTION >= 0 && FUNCTION <= 4) === 1'b1) &&
        ((INPUT_WIDTH >= 2 && INPUT_WIDTH <= 28) === 1'b1) &&
        ((INPUT_FRACTION_WIDTH >= 0 && INPUT_FRACTION_WIDTH < INPUT_WIDTH &&
            INPUT_FRACTION_WIDTH <= 24) === 1'b1) &&
        ((OUTPUT_WIDTH >= 2 && OUTPUT_WIDTH <= 32) === 1'b1) &&
        ((OUTPUT_FRACTION_WIDTH >= 0 && OUTPUT_FRACTION_WIDTH < OUTPUT_WIDTH &&
            OUTPUT_FRACTION_WIDTH <= 24) === 1'b1) &&
        ((CONTEXT_ID_WIDTH >= 1) === 1'b1) && ((REQUEST_TAG_WIDTH >= 1) === 1'b1),
    localparam int F = PARAMETERS_VALID ? FUNCTION : 0,
    localparam int IW = PARAMETERS_VALID ? INPUT_WIDTH : 2,
    localparam int IF = PARAMETERS_VALID ? INPUT_FRACTION_WIDTH : 0,
    localparam int OW = PARAMETERS_VALID ? OUTPUT_WIDTH : 2,
    localparam int OF = PARAMETERS_VALID ? OUTPUT_FRACTION_WIDTH : 0
) (
    input wire i_clk,
    input wire i_rstb,
    input wire i_flush,
    input wire i_request_valid,
    input wire [IW-1:0] i_request_operand,
    input wire [IW-1:0] i_request_operand_b,
    input wire i_request_input_signed,
    input wire [1:0] i_request_base,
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
    output wire o_result_zero
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        sft_function_unit_parameters_must_be_valid invalid_parameters ();
    end

    localparam int TF = sft_math_tables_pkg::TABLE_FRACTION;
    typedef logic signed [63:0] s64;

    function automatic s64 sext(input logic [IW-1:0] value, input logic is_signed);
        return is_signed ? s64'($signed(value)) : s64'({{(64 - IW){1'b0}}, value});
    endfunction

    // Round half up to the output grid and saturate to the signed output range.
    function automatic logic [OW:0] finish(input s64 value, input logic extra_saturated);
        s64 shifted, low, high, clipped;
        logic saturated;
        shifted = OF < TF ? (value + (s64'(1) <<< (TF - OF - 1))) >>> (TF - OF) :
            value <<< (OF - TF);
        low = -(s64'(1) <<< (OW - 1));
        high = (s64'(1) <<< (OW - 1)) - 1;
        clipped = shifted < low ? low : shifted > high ? high : shifted;
        saturated = clipped != shifted || extra_saturated;
        return {saturated, clipped[OW-1:0]};
    endfunction

    function automatic logic [31:0] table_value(input int index, input int which);
        case (which)
            1: return sft_math_tables_pkg::erf_table(index);
            3: return sft_math_tables_pkg::sigmoid_table(index);
            4: return sft_math_tables_pkg::tanh_table(index);
            default: return sft_math_tables_pkg::log2_table(index);
        endcase
    endfunction

    // {saturated, invalid, zero, data}
    logic [OW+2:0] computed;

    always @* begin
        s64 value, u, positive, accumulated, scale, mx, my, xs, ys, z, offset, dx, dy, mantissa;
        logic [OW:0] done;
        logic negative, invalid, zero;
        int step, index, shift, p, last;
        logic [63:0] remainder;
        logic [31:0] f31;
        s64 low_entry, high_entry, magnitude;

        value = '0;
        invalid = 1'b0;
        zero = 1'b0;
        done = '0;
        computed = '0;
        step = 6;
        index = 0;
        p = 0;
        shift = 0;

        if (F == 1 || F == 3 || F == 4) begin
            step = F == 3 ? sft_math_tables_pkg::SIGMOID_STEP_SHIFT :
                sft_math_tables_pkg::ERF_STEP_SHIFT;
            last = F == 1 ? sft_math_tables_pkg::ERF_POINTS - 1 : F == 3 ?
                sft_math_tables_pkg::SIGMOID_POINTS - 1 : sft_math_tables_pkg::TANH_POINTS - 1;
            value = sext(i_request_operand, 1'b1);
            negative = value < 0;
            u = negative ? -value : value;
            u = IF <= TF ? u <<< (TF - IF) : u >>> (IF - TF);
            index = int'(u >>> (TF - step));
            remainder = 64'(u) & ((64'd1 << (TF - step)) - 1);

            if (index >= last) begin
                positive = s64'(1) <<< TF;
            end else begin
                low_entry = s64'({32'd0, table_value(index, F)});
                high_entry = s64'({32'd0, table_value(index + 1, F)});
                positive = low_entry + (((high_entry - low_entry) * s64'(remainder)) >>> (TF - step));
            end

            if (F == 3) value = negative ? (s64'(1) <<< TF) - positive : positive;
            else value = negative ? -positive : positive;
            done = finish(value, 1'b0);
        end else if (F == 0) begin
            value = sext(i_request_operand, i_request_input_signed);

            if (value < 0) begin
                invalid = 1'b1;
                done = '0;
            end else if (value == 0) begin
                zero = 1'b1;
                done = finish(-(s64'(1) <<< 62), 1'b0);
            end else begin
                for (int b = 0; b < 64; b++) if (value[b]) p = b;
                f31 = 32'((value <<< (31 - p)) & 64'h7fffffff);
                index = int'(f31 >> 25);
                remainder = {32'd0, f31} & 64'h1ffffff;
                low_entry = s64'({32'd0, sft_math_tables_pkg::log2_table(index)});
                high_entry = s64'({32'd0, sft_math_tables_pkg::log2_table(index + 1)});
                mantissa = low_entry + (((high_entry - low_entry) * s64'(remainder)) >>> 25);
                accumulated = (s64'(p - IF) <<< TF) + mantissa;
                scale = i_request_base == 2'd0 ? s64'({32'd0, sft_math_tables_pkg::LN2}) :
                    i_request_base == 2'd1 ? (s64'(1) <<< TF) :
                    s64'({32'd0, sft_math_tables_pkg::LOG10_2});
                done = finish((accumulated * scale) >>> TF, 1'b0);
            end
        end else begin
            // ATAN2: a is y, b is x, both signed.
            my = sext(i_request_operand, 1'b1);
            mx = sext(i_request_operand_b, 1'b1);

            if (mx == 0 && my == 0) begin
                zero = 1'b1;
                done = '0;
            end else begin
                magnitude = (mx < 0 ? -mx : mx) > (my < 0 ? -my : my) ? (mx < 0 ? -mx : mx) :
                    (my < 0 ? -my : my);
                for (int b = 0; b < 64; b++) if (magnitude[b]) p = b;
                shift = 27 - p;
                xs = shift >= 0 ? mx <<< shift : mx >>> (-shift);
                ys = shift >= 0 ? my <<< shift : my >>> (-shift);
                offset = '0;

                if (xs < 0) begin
                    offset = ys >= 0 ? s64'({32'd0, sft_math_tables_pkg::PI}) :
                        -s64'({32'd0, sft_math_tables_pkg::PI});
                    xs = -xs;
                    ys = -ys;
                end

                z = '0;

                for (int i = 0; i < 22; i++) begin
                    dx = ys >>> i;
                    dy = xs >>> i;

                    if (ys >= 0) begin
                        xs = xs + dx;
                        ys = ys - dy;
                        z = z + s64'({32'd0, sft_math_tables_pkg::atan_table(i)});
                    end else begin
                        xs = xs - dx;
                        ys = ys + dy;
                        z = z - s64'({32'd0, sft_math_tables_pkg::atan_table(i)});
                    end
                end

                done = finish(z + offset, 1'b0);
            end
        end

        computed = {done[OW], invalid, zero, done[OW-1:0]};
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

    assign o_request_ready = !busy;
    assign o_result_valid = busy;
    assign o_result_data = held[OW-1:0];
    assign o_result_zero = held[OW];
    assign o_result_invalid = held[OW+1];
    assign o_result_saturated = held[OW+2];
    assign o_result_context_id = held_context;
    assign o_result_tag = held_tag;
    assign o_fatal_error = 1'b0;
endmodule
`default_nettype wire
