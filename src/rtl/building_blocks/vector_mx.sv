`timescale 1ns / 1ps
`default_nettype none

// Combinational microscaling (OCP MX) dot product with an IEEE 754 binary32 result.
// Both operands are vectors of 8-bit lanes that carry one MX element in their low
// bits (FP6 and FP4 elements are zero-extended) and share one E8M0 scale per operand:
// the scale is 2^(s - 127), s = 255 is NaN. Element formats (i_format):
//   0 MXFP8 E4M3 (bias 7, no infinities, NaN = S.1111.111, maximum 448)
//   1 MXFP8 E5M2 (bias 15, IEEE infinities and NaNs)
//   2 MXFP6 E3M2 (bias 3)        3 MXFP6 E2M3 (bias 1)       neither has infinities or NaNs
//   4 MXFP4 E2M1 (bias 1)
//   5 MXINT8 two's complement, value = i / 64
// Each active term a[k]*b[k]*2^(sa+sb-254) is exact before it is rounded once to binary32;
// the sum starts at the accumulator (or -0) and adds the active terms by increasing index,
// each addition rounded to nearest even, with gradual underflow (same arithmetic as
// fp_dot_product). Every NaN result is the canonical quiet NaN 0x7fc00000. invalid:
// infinity times zero or infinity minus infinity; MX NaNs are quiet. A known-low enable
// clamps every output to zero.
module vector_mx #(
    parameter NUM_TERMS = 4,
    localparam bit PARAMETERS_VALID = (NUM_TERMS >= 1 && NUM_TERMS <= 64) === 1'b1,
    localparam int N = PARAMETERS_VALID ? NUM_TERMS : 1
) (
    input wire i_enable,
    input wire [2:0] i_format,
    input wire [7:0] i_scale_a,
    input wire [7:0] i_scale_b,
    input wire [N-1:0] i_term_mask,
    input wire [8*N-1:0] i_operand_a,
    input wire [8*N-1:0] i_operand_b,
    input wire i_accumulate,
    input wire [31:0] i_accumulator,
    output logic [31:0] o_result,
    output logic o_invalid,
    output logic o_overflow,
    output logic o_underflow,
    output logic o_inexact,
    output logic o_illegal_format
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

    // Decoded element: value = (-1)^sign * mant * 2^exp, or NaN / infinity.
    typedef struct packed {
        logic sign;
        logic nan;
        logic inf;
        logic zero;
        logic [7:0] mant;
        logic signed [9:0] e2;
    } mx_t;

    function automatic mx_t decode(input logic [7:0] x, input logic [2:0] format);
        mx_t d;
        int e_bits, m_bits, bias;
        logic [7:0] e_field, m_field;
        d = '0;
        case (format)
            3'd0: begin e_bits = 4; m_bits = 3; bias = 7; end
            3'd1: begin e_bits = 5; m_bits = 2; bias = 15; end
            3'd2: begin e_bits = 3; m_bits = 2; bias = 3; end
            3'd3: begin e_bits = 2; m_bits = 3; bias = 1; end
            3'd4: begin e_bits = 2; m_bits = 1; bias = 1; end
            default: begin e_bits = 0; m_bits = 0; bias = 0; end
        endcase

        if (format == 3'd5) begin
            d.sign = x[7];
            d.mant = x[7] ? 8'(-x) : x;
            d.e2 = -6;
            d.zero = x == 0;
            return d;
        end

        d.sign = x[e_bits + m_bits];
        e_field = (x >> m_bits) & ((8'd1 << e_bits) - 8'd1);
        m_field = x & ((8'd1 << m_bits) - 8'd1);
        if (format == 3'd0 && e_field == 8'd15 && m_field == 8'd7) d.nan = 1'b1;
        else if (format == 3'd1 && e_field == 8'd31) begin
            d.nan = m_field != 0;
            d.inf = m_field == 0;
        end
        d.zero = e_field == 0 && m_field == 0;
        d.mant = e_field == 0 ? m_field : (8'd1 << m_bits) | m_field;
        d.e2 = (e_field == 0 ? 1 : int'(e_field)) - bias - m_bits;
        return d;
    endfunction

    function automatic fp_t product(input logic [7:0] a, input logic [7:0] b);
        fp_t r;
        mx_t da, db;
        logic sign;
        r = '0;
        da = decode(a, i_format);
        db = decode(b, i_format);
        sign = da.sign ^ db.sign;
        if (da.nan || db.nan || i_scale_a == 8'hff || i_scale_b == 8'hff) begin
            r.value = QNAN;
            return r;
        end
        if (da.inf || db.inf) begin
            if (da.zero || db.zero) begin
                r.value = QNAN;
                r.invalid = 1'b1;
            end else begin
                r.value = {sign, 8'hff, 23'd0};
            end
            return r;
        end
        return round32(sign, MW'(da.mant) * MW'(db.mant),
            int'(da.e2) + int'(db.e2) + int'(i_scale_a) + int'(i_scale_b) - 254);
    endfunction

    logic [31:0] total;
    logic [3:0] flags;

    always @* begin
        fp_t term, sum;
        total = i_accumulate ? i_accumulator : 32'h80000000;
        flags = '0;
        for (int k = 0; k < N; k++) begin
            term = product(i_operand_a[k*8+:8], i_operand_b[k*8+:8]);
            sum = add32(total, term.value);
            if (i_term_mask[k]) begin
                total = sum.value;
                flags = flags | {term.invalid, term.overflow, term.underflow, term.inexact} |
                    {sum.invalid, sum.overflow, sum.underflow, sum.inexact};
            end
        end
    end

    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        vector_mx_parameters_must_be_valid invalid_parameters ();
    end

    wire live = i_enable === 1'b1;
    assign o_illegal_format = live && i_format > 3'd5;
    assign o_result = live && !o_illegal_format ? total : '0;
    assign o_invalid = live && !o_illegal_format && flags[3];
    assign o_overflow = live && !o_illegal_format && flags[2];
    assign o_underflow = live && !o_illegal_format && flags[1];
    assign o_inexact = live && !o_illegal_format && flags[0];
endmodule
`default_nettype wire
