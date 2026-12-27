`timescale 1ns / 1ps
`default_nettype none

// Combinational FP16/BF16 dot product with an IEEE 754 binary32 result
// (spec 7.4.2 dot product, 12.x floating-point datatypes).
//
// Each active term a[k]*b[k] is rounded once to binary32; an FP16 product is
// always exact there, a BF16 product can round, overflow or underflow. The sum
// is accumulated in binary32 in a fixed order: the accumulator (when
// i_accumulate is set, otherwise -0, the additive identity), then the active
// terms by increasing index, each addition rounded to nearest, ties to even.
// Subnormals are kept (no flush-to-zero). Every NaN result is the canonical
// quiet NaN 32'h7fc00000. invalid: infinity times zero, infinity minus
// infinity or a signaling NaN input; overflow/underflow/inexact follow IEEE 754
// for any rounding step. A known-low enable clamps every output to zero.
module fp_dot_product #(
    parameter NUM_TERMS = 4,
    localparam bit PARAMETERS_VALID = (NUM_TERMS >= 1 && NUM_TERMS <= 64) === 1'b1,
    localparam int N = PARAMETERS_VALID ? NUM_TERMS : 1
) (
    input wire i_enable,
    input wire i_bf16,
    input wire [N-1:0] i_term_mask,
    input wire [16*N-1:0] i_operand_a,
    input wire [16*N-1:0] i_operand_b,
    input wire i_accumulate,
    input wire [31:0] i_accumulator,
    output logic [31:0] o_result,
    output logic o_invalid,
    output logic o_overflow,
    output logic o_underflow,
    output logic o_inexact
);
    localparam logic [31:0] QNAN = 32'h7fc00000;
    localparam int MW = 32;

    typedef struct packed {
        logic [31:0] value;
        logic invalid;
        logic overflow;
        logic underflow;
        logic inexact;
    } fp_t;

    // Round sign * mag * 2^lsb to binary32 (mag != 0 or a signed zero).
    function automatic fp_t round32(input logic sign, input logic [MW-1:0] mag,
            input int lsb);
        fp_t r;
        int msb, top, p, biased;
        logic [MW:0] kept;
        logic round_bit, sticky, tiny;
        r = '0;
        if (mag == 0) begin
            r.value = {sign, 31'd0};
            return r;
        end
        msb = 0;
        for (int i = 0; i < MW; i++) if (mag[i]) msb = i;
        top = msb + lsb;
        tiny = top < -126;
        p = tiny ? -149 - lsb : msb - 23;
        round_bit = 1'b0;
        sticky = 1'b0;
        if (p <= 0) begin
            kept = (MW + 1)'(mag) << (-p);
        end else if (p > MW) begin
            // Far below the smallest subnormal: only the sticky bit survives.
            kept = '0;
            sticky = 1'b1;
        end else begin
            kept = (MW + 1)'(mag >> p);
            round_bit = mag[p - 1];
            for (int i = 0; i < MW; i++) if (i < p - 1 && mag[i]) sticky = 1'b1;
        end
        if (round_bit && (sticky || kept[0])) kept = kept + 1'b1;
        r.inexact = round_bit || sticky;
        if (tiny) begin
            r.underflow = r.inexact;
            // A carry into bit 23 turns the subnormal into the smallest normal.
            r.value = {sign, kept[23] ? 8'd1 : 8'd0, kept[22:0]};
        end else begin
            if (kept[24]) begin
                kept = kept >> 1;
                top = top + 1;
            end
            biased = top + 127;
            if (biased >= 255) begin
                r.overflow = 1'b1;
                r.inexact = 1'b1;
                r.value = {sign, 8'hff, 23'd0};
            end else begin
                r.value = {sign, 8'(biased), kept[22:0]};
            end
        end
        return r;
    endfunction

    function automatic logic is_nan32(input logic [31:0] x);
        return x[30:23] == 8'hff && x[22:0] != 0;
    endfunction

    function automatic logic is_inf32(input logic [31:0] x);
        return x[30:23] == 8'hff && x[22:0] == 0;
    endfunction

    function automatic fp_t add32(input logic [31:0] x, input logic [31:0] y);
        fp_t r;
        logic [MW-1:0] mx, my, major, minor, mag;
        int ex, ey, d;
        logic sign, swap;
        r = '0;
        if (is_nan32(x) || is_nan32(y)) begin
            r.value = QNAN;
            r.invalid = (is_nan32(x) && !x[22]) || (is_nan32(y) && !y[22]);
            return r;
        end
        if (is_inf32(x) || is_inf32(y)) begin
            if (is_inf32(x) && is_inf32(y) && x[31] != y[31]) begin
                r.value = QNAN;
                r.invalid = 1'b1;
            end else begin
                r.value = is_inf32(x) ? x : y;
            end
            return r;
        end
        mx = MW'(x[30:23] == 0 ? {1'b0, x[22:0]} : {1'b1, x[22:0]});
        my = MW'(y[30:23] == 0 ? {1'b0, y[22:0]} : {1'b1, y[22:0]});
        ex = x[30:23] == 0 ? -149 : int'(x[30:23]) - 150;
        ey = y[30:23] == 0 ? -149 : int'(y[30:23]) - 150;
        swap = ey > ex || (ey == ex && my > mx);
        major = (swap ? my : mx) << 3;
        minor = (swap ? mx : my) << 3;
        d = swap ? ey - ex : ex - ey;
        // Alignment keeps guard, round and a sticky bit folded into the LSB.
        if (d >= 28) begin
            minor = MW'(minor != 0);
        end else if (d > 0) begin
            logic lost;
            lost = 1'b0;
            for (int i = 0; i < 28; i++) if (i < d && minor[i]) lost = 1'b1;
            minor = (minor >> d) | MW'(lost);
        end
        if (x[31] == y[31]) begin
            mag = major + minor;
            sign = x[31];
        end else begin
            mag = major - minor;
            sign = swap ? y[31] : x[31];
            // An exact cancellation rounds to +0 under round-to-nearest.
            if (mag == 0) sign = 1'b0;
        end
        return round32(sign, mag, (swap ? ey : ex) - 3);
    endfunction

    function automatic fp_t product(input logic [15:0] a, input logic [15:0] b,
            input logic bf16);
        fp_t r;
        int f_bits, bias, ea, eb;
        logic [10:0] sa, sb;
        logic a_nan, b_nan, a_inf, b_inf, a_zero, b_zero, sign;
        logic [7:0] a_exp, b_exp, all_ones;
        logic [9:0] a_frac, b_frac;
        r = '0;
        a_exp = bf16 ? a[14:7] : 8'(a[14:10]);
        b_exp = bf16 ? b[14:7] : 8'(b[14:10]);
        a_frac = bf16 ? 10'(a[6:0]) : a[9:0];
        b_frac = bf16 ? 10'(b[6:0]) : b[9:0];
        all_ones = bf16 ? 8'hff : 8'h1f;
        f_bits = bf16 ? 7 : 10;
        bias = bf16 ? 127 : 15;
        a_nan = a_exp == all_ones && a_frac != 0;
        b_nan = b_exp == all_ones && b_frac != 0;
        a_inf = a_exp == all_ones && a_frac == 0;
        b_inf = b_exp == all_ones && b_frac == 0;
        a_zero = a_exp == 0 && a_frac == 0;
        b_zero = b_exp == 0 && b_frac == 0;
        sign = a[15] ^ b[15];
        if (a_nan || b_nan) begin
            r.value = QNAN;
            r.invalid = (a_nan && !a_frac[f_bits - 1]) || (b_nan && !b_frac[f_bits - 1]);
            return r;
        end
        if (a_inf || b_inf) begin
            if (a_zero || b_zero) begin
                r.value = QNAN;
                r.invalid = 1'b1;
            end else begin
                r.value = {sign, 8'hff, 23'd0};
            end
            return r;
        end
        sa = a_exp == 0 ? 11'(a_frac) : 11'(a_frac) | (11'd1 << f_bits);
        sb = b_exp == 0 ? 11'(b_frac) : 11'(b_frac) | (11'd1 << f_bits);
        ea = (a_exp == 0 ? 1 : int'(a_exp)) - bias - f_bits;
        eb = (b_exp == 0 ? 1 : int'(b_exp)) - bias - f_bits;
        return round32(sign, MW'(sa) * MW'(sb), ea + eb);
    endfunction

    logic [31:0] total;
    logic [3:0] flags;

    always @* begin
        fp_t term, sum;
        total = i_accumulate ? i_accumulator : 32'h80000000;
        flags = '0;
        for (int k = 0; k < N; k++) begin
            term = product(i_operand_a[k*16+:16], i_operand_b[k*16+:16], i_bf16);
            sum = add32(total, term.value);
            if (i_term_mask[k]) begin
                total = sum.value;
                flags = flags | {term.invalid, term.overflow, term.underflow, term.inexact} |
                    {sum.invalid, sum.overflow, sum.underflow, sum.inexact};
            end
        end
    end

    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        fp_dot_product_parameters_must_be_valid invalid_parameters ();
    end

    wire live = i_enable === 1'b1;
    assign o_result = live ? total : '0;
    assign o_invalid = live && flags[3];
    assign o_overflow = live && flags[2];
    assign o_underflow = live && flags[1];
    assign o_inexact = live && flags[0];
endmodule
`default_nettype wire
