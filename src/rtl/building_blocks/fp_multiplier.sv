`timescale 1ns / 1ps

// Combinational IEEE 754 binary multiplier for narrow floating-point formats
// (FP16: EXP_WIDTH=5, MANTISSA_WIDTH=10; BF16: EXP_WIDTH=8, MANTISSA_WIDTH=7).
//
// Rounding is round-to-nearest, ties-to-even. Subnormal inputs and outputs are
// supported (no flush-to-zero). Every NaN result is the canonical quiet NaN
// (sign 0, exponent all ones, fraction MSB set). Exception flags follow IEEE 754:
// invalid for infinity times zero or any signaling-NaN input, overflow when the
// rounded result exceeds the largest finite value (the result is then infinity),
// underflow when the exact result is tiny (below the smallest normal before
// rounding) and inexact, and inexact when the rounded result differs from the
// exact product. A known-low enable clamps every output to zero.
module fp_multiplier #(
    parameter EXP_WIDTH = 5,
    parameter MANTISSA_WIDTH = 10,
    localparam bit PARAMETERS_VALID =
        ((EXP_WIDTH >= 2) === 1'b1) && ((EXP_WIDTH <= 11) === 1'b1) &&
        ((MANTISSA_WIDTH >= 1) === 1'b1) && ((MANTISSA_WIDTH <= 52) === 1'b1),
    localparam int E = PARAMETERS_VALID ? EXP_WIDTH : 5,
    localparam int F = PARAMETERS_VALID ? MANTISSA_WIDTH : 10,
    localparam int W = 1 + E + F
) (
    input logic i_enable,
    input logic [W-1:0] i_operand_a,
    input logic [W-1:0] i_operand_b,
    output logic [W-1:0] o_result,
    output logic o_invalid,
    output logic o_overflow,
    output logic o_underflow,
    output logic o_inexact,
    output logic o_zero,
    output logic o_negative,
    output logic o_nan
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        fp_multiplier_parameters_must_be_valid invalid_parameters ();
    end else begin : g_datapath
        localparam int BIAS = (1 << (E - 1)) - 1;
        localparam int EMAX = (1 << E) - 1;
        // Significands carry the hidden bit; the exact product has PW bits.
        localparam int SW = F + 1;
        localparam int PW = 2 * SW;
        // The rounding window keeps the product plus F+2 guard positions so that
        // every shifted-out bit is folded into the sticky bit.
        localparam int XW = PW + F + 3;
        localparam int XI = XW + 2;
        localparam int LW = $clog2(PW + 1);
        localparam int AW = $clog2(XW + 1);
        localparam int RW = XW - 2;
        localparam logic [RW-1:0] ONE_F = RW'(1) << F;
        localparam logic [RW-1:0] TWO_F = RW'(1) << (F + 1);
        localparam logic [W-1:0] QNAN = {1'b0, {E{1'b1}}, 1'b1, {(F - 1) {1'b0}}};

        wire [W-1:0] a;
        wire [W-1:0] b;

        operand_isolation #(
            .WIDTH(2 * W)
        ) u_operands (
            .i_data({i_operand_a, i_operand_b}),
            .i_isolate(i_enable !== 1'b1),
            .o_data({a, b})
        );

        wire sign_a = a[W-1];
        wire sign_b = b[W-1];
        wire [E-1:0] exp_a = a[F+:E];
        wire [E-1:0] exp_b = b[F+:E];
        wire [F-1:0] frac_a = a[F-1:0];
        wire [F-1:0] frac_b = b[F-1:0];
        wire sign = sign_a ^ sign_b;

        wire zero_a = exp_a == 0 && frac_a == 0;
        wire zero_b = exp_b == 0 && frac_b == 0;
        wire inf_a = exp_a == EMAX[E-1:0] && frac_a == 0;
        wire inf_b = exp_b == EMAX[E-1:0] && frac_b == 0;
        wire nan_a = exp_a == EMAX[E-1:0] && frac_a != 0;
        wire nan_b = exp_b == EMAX[E-1:0] && frac_b != 0;
        wire snan_a = nan_a && !frac_a[F-1];
        wire snan_b = nan_b && !frac_b[F-1];

        wire [SW-1:0] sig_a = {exp_a != 0, frac_a};
        wire [SW-1:0] sig_b = {exp_b != 0, frac_b};
        wire [PW-1:0] product = sig_a * sig_b;

        // Biased exponents of the operands, with subnormals at exponent 1.
        wire signed [XI-1:0] eff_a = exp_a == 0 ? XI'(1) : XI'(exp_a);
        wire signed [XI-1:0] eff_b = exp_b == 0 ? XI'(1) : XI'(exp_b);

        logic [LW-1:0] lead;
        always @* begin
            lead = '0;
            for (int i = 0; i < PW; i++) if (product[i]) lead = LW'(i);
        end

        // Biased exponent of the exact product written as 1.x * 2^(be - BIAS).
        wire signed [XI-1:0] be = eff_a + eff_b + XI'(lead) - XI'(BIAS) - XI'(2 * F);
        wire tiny = be < 1;
        wire signed [XI-1:0] te = tiny ? XI'(1) : be;
        // The exact product is R * 2^(te - BIAS - F) with R = product * 2^sh.
        wire signed [XI-1:0] sh = eff_a + eff_b - XI'(BIAS) - XI'(F) - te;

        // The product is placed F+3 bits up, then shifted right by F-sh, leaving R
        // with three fraction bits.
        wire [XW-1:0] placed = XW'(product) << (F + 3);
        wire signed [XI-1:0] right = XI'(F) - sh;
        wire saturate_shift = right >= XI'(XW);
        wire [AW-1:0] amount = saturate_shift ? AW'(XW) : AW'(right);

        logic [XW-1:0] shifted;
        logic lost;
        always @* begin
            shifted = saturate_shift ? '0 : placed >> amount;
            lost = 1'b0;
            for (int i = 0; i < XW; i++) if (placed[i] && (saturate_shift || i < amount)) lost = 1'b1;
        end

        // shifted holds R with three fraction bits: guard, round and a sticky slot.
        wire [XW-4:0] kept = shifted[XW-1:3];
        wire guard = shifted[2];
        wire sticky = (|shifted[1:0]) || lost;
        wire round_up = guard && (sticky || kept[0]);
        wire [RW-1:0] rounded = {1'b0, kept} + RW'(round_up);
        wire carry_out = rounded >= TWO_F;
        wire normal = rounded >= ONE_F;
        wire signed [XI-1:0] final_exp = carry_out ? te + 1 : normal ? te : XI'(0);
        wire [F-1:0] final_frac = carry_out ? rounded[F:1] : rounded[F-1:0];
        wire inexact_finite = guard || sticky;
        wire overflow_finite = final_exp >= XI'(EMAX);

        logic [W-1:0] result;
        logic invalid;
        logic overflow;
        logic underflow;
        logic inexact;

        always @* begin
            invalid = snan_a || snan_b || (inf_a && zero_b) || (zero_a && inf_b);
            overflow = 1'b0;
            underflow = 1'b0;
            inexact = 1'b0;

            if (nan_a || nan_b || (inf_a && zero_b) || (zero_a && inf_b)) begin
                result = QNAN;
            end else if (inf_a || inf_b) begin
                result = {sign, {E{1'b1}}, {F{1'b0}}};
            end else if (zero_a || zero_b) begin
                result = {sign, {(E + F) {1'b0}}};
            end else if (overflow_finite) begin
                result = {sign, {E{1'b1}}, {F{1'b0}}};
                overflow = 1'b1;
                inexact = 1'b1;
            end else begin
                result = {sign, final_exp[E-1:0], final_frac};
                inexact = inexact_finite;
                underflow = tiny && inexact_finite;
            end
        end

        wire is_nan = result[F+:E] == EMAX[E-1:0] && result[F-1:0] != 0;
        wire active = i_enable === 1'b1;

        assign o_result = active ? result : '0;
        assign o_invalid = active && invalid;
        assign o_overflow = active && overflow;
        assign o_underflow = active && underflow;
        assign o_inexact = active && inexact;
        assign o_zero = active && result[W-2:0] == 0;
        assign o_negative = active && result[W-1];
        assign o_nan = active && is_nan;
    end
endmodule
