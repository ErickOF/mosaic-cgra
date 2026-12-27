`timescale 1ns / 1ps
`default_nettype none

// Spec 7.8.1 FP16/BF16 conversion for fixed-point tiles, combinational.
//
// The fixed-point side is a FIXED_WIDTH two's-complement (or unsigned)
// integer with FRACTION_WIDTH fractional bits. The floating-point side is an
// IEEE-754 style binary format with EXP_WIDTH exponent bits, MANTISSA_WIDTH
// stored mantissa bits, subnormals, infinities and NaN (FP16: 5/10, BF16: 8/7).
//
// fixed -> float: exact value rounded to the float grid, to nearest even when
//   i_round is set and toward zero otherwise. Subnormals are produced. A value
//   beyond the largest finite number gives infinity, or the largest finite
//   number when i_saturate is set; o_float_overflow reports it.
// float -> fixed: rounded the same way and always saturated to the signed
//   FIXED_WIDTH range. Infinity saturates; NaN gives zero with o_nan.
module float_convert #(
    parameter EXP_WIDTH = 5,
    parameter MANTISSA_WIDTH = 10,
    parameter FIXED_WIDTH = 16,
    parameter FRACTION_WIDTH = 8,
    localparam bit PARAMETERS_VALID =
        ((EXP_WIDTH >= 2 && EXP_WIDTH <= 11) === 1'b1) &&
        ((MANTISSA_WIDTH >= 1 && MANTISSA_WIDTH <= 52) === 1'b1) &&
        ((FIXED_WIDTH >= 2 && FIXED_WIDTH <= 64) === 1'b1) &&
        ((FRACTION_WIDTH >= 0 && FRACTION_WIDTH < FIXED_WIDTH) === 1'b1),
    localparam int E = PARAMETERS_VALID ? EXP_WIDTH : 2,
    localparam int M = PARAMETERS_VALID ? MANTISSA_WIDTH : 1,
    localparam int FW = PARAMETERS_VALID ? FIXED_WIDTH : 2,
    localparam int F = PARAMETERS_VALID ? FRACTION_WIDTH : 0,
    localparam int W = 1 + E + M
) (
    input wire i_enable,
    input wire i_round,
    input wire [FW-1:0] i_fixed,
    input wire i_fixed_signed,
    input wire i_saturate,
    output logic [W-1:0] o_float,
    output logic o_float_inexact,
    output logic o_float_overflow,
    input wire [W-1:0] i_float,
    output logic [FW-1:0] o_fixed,
    output logic o_fixed_inexact,
    output logic o_fixed_saturated,
    output logic o_nan
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        float_convert_parameters_must_be_valid invalid_parameters ();
    end

    localparam int BIAS = (1 << (E - 1)) - 1;
    localparam int MAXE = (1 << E) - 1;
    // Leading-bit position at which the float exponent reaches its minimum.
    localparam int SUBNORMAL_EDGE = 1 - BIAS + F;
    localparam int X = 192;

    // Round an unsigned value right by shift bits (shift may be <= 0). The
    // top bit of the result reports discarded nonzero bits.
    function automatic logic [X:0] round_right(input logic [X-1:0] value, input int shift,
        input logic nearest);
        logic [X-1:0] quotient;
        logic [X-1:0] remainder;
        logic [X-1:0] half;
        int amount;

        if (shift <= 0) return {1'b0, value << (-shift)};
        amount = shift > X - 2 ? X - 2 : shift;
        quotient = value >> amount;
        remainder = value & ((X'(1) << amount) - 1);
        half = X'(1) << (amount - 1);
        if (nearest && (remainder > half || remainder == half && quotient[0]))
            quotient = quotient + 1;
        return {remainder != 0, quotient};
    endfunction

    logic negative;
    logic [X-1:0] magnitude;
    logic [X-1:0] q;
    int lead;
    int top;
    int exponent;
    logic lost;

    // Fixed to float.
    always @* begin
        o_float = '0;
        o_float_inexact = 1'b0;
        o_float_overflow = 1'b0;
        negative = i_enable && i_fixed_signed && i_fixed[FW-1];
        magnitude = '0;
        q = '0;
        lead = 0;
        top = 0;
        exponent = 0;
        lost = 1'b0;

        if (i_enable) begin
            magnitude = negative ? (X'(1) << FW) - X'(i_fixed) : X'(i_fixed);

            for (int b = 0; b < FW; b++) if (magnitude[b]) lead = b;

            if (magnitude != 0) begin
                top = lead > SUBNORMAL_EDGE ? lead : SUBNORMAL_EDGE;
                {lost, q} = round_right(magnitude, top - M, i_round);
                exponent = top - F + BIAS;

                if (q >= X'(1) << (M + 1)) begin
                    q = q >> 1;
                    exponent = exponent + 1;
                end

                // Below 2^M the result is subnormal (exponent field zero).
                if (q < X'(1) << M) exponent = 0;
                o_float_inexact = lost;

                if (exponent >= MAXE) begin
                    o_float_overflow = 1'b1;
                    o_float_inexact = 1'b1;
                    o_float = i_saturate ? {negative, E'(MAXE - 1), {M{1'b1}}} :
                        {negative, E'(MAXE), {M{1'b0}}};
                end else o_float = {negative, E'(exponent), q[M-1:0]};
            end
        end
    end

    logic sign;
    logic [E-1:0] field;
    logic [M-1:0] fraction;
    logic [X-1:0] significand;
    logic [X-1:0] value;
    int weight;
    logic fixed_lost;
    logic too_large;

    // Float to fixed.
    always @* begin
        o_fixed = '0;
        o_fixed_inexact = 1'b0;
        o_fixed_saturated = 1'b0;
        o_nan = 1'b0;
        {sign, field, fraction} = i_enable ? i_float : '0;
        significand = '0;
        value = '0;
        weight = 0;
        fixed_lost = 1'b0;
        too_large = 1'b0;

        if (i_enable) begin
            if (field == E'(MAXE) && fraction != 0) o_nan = 1'b1;
            else begin
                significand = field == 0 ? X'(fraction) : X'({1'b1, fraction});
                weight = (field == 0 ? 1 - BIAS : int'(field) - BIAS) - M + F;

                if (field == E'(MAXE)) too_large = 1'b1;
                else if (weight >= FW) too_large = significand != 0;
                else begin
                    {fixed_lost, value} = round_right(significand, -weight, i_round);
                    too_large = value > (sign ? X'(1) << (FW - 1) : (X'(1) << (FW - 1)) - 1);
                end

                o_fixed_inexact = fixed_lost || too_large;
                o_fixed_saturated = too_large;

                if (too_large)
                    o_fixed = sign ? {1'b1, {(FW - 1){1'b0}}} : {1'b0, {(FW - 1){1'b1}}};
                else o_fixed = sign ? FW'(-value) : FW'(value);
            end
        end
    end
endmodule
`default_nettype wire
