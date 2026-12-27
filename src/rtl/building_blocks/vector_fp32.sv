`timescale 1ns / 1ps
`default_nettype none

// Combinational IEEE 754 binary32 vector operations for the VCT (spec 7.4.2
// element arithmetic at full precision, scientific kernels of the kernel
// catalog). Elements are 32 bits wide; every lane is independent unless the
// operation is a reduction.
//
// Operations (i_opcode):
//   16 FADD   a + b
//   17 FSUB   a - b
//   18 FMUL   a * b
//   19 FMAC   a * b + c, the product rounded to binary32 first and then the sum
//             (not fused), like each term of the FP16/BF16 dot product
//   20 FMIN   minNum: a NaN operand yields the other one, -0 is below +0
//   21 FMAX   maxNum: same rules, +0 is above -0
//   22 FNEG   sign flip, NaNs pass through untouched
//   23 FABS   sign clear, NaNs pass through untouched
//   24 I2F    32-bit integer (signed when i_signed) to binary32
//   25 F2I    binary32 to 32-bit integer, nearest even, saturated; NaN gives 0
//   26 FSUM   sum of the active lanes in lane order, starting at -0
//   27 FDOT   sum of the rounded products of the active lanes in lane order
// All results use round to nearest, ties to even, keep subnormals and return
// the canonical quiet NaN 32'h7fc00000 for every generated NaN. Per lane (for
// FSUM and FDOT: for the whole reduction) o_invalid marks invalid operations
// (inf*0, inf-inf, a signaling NaN, F2I of NaN), o_overflow a finite result that
// overflowed to infinity or an F2I that saturated, o_inexact a rounded result.
// Inactive lanes produce zero. A known-low enable clamps every output to zero.
module vector_fp32 #(
    parameter NUM_LANES = 4,
    localparam bit PARAMETERS_VALID = (NUM_LANES >= 1 && NUM_LANES <= 64) === 1'b1,
    localparam int N = PARAMETERS_VALID ? NUM_LANES : 1
) (
    input wire i_enable,
    input wire [4:0] i_opcode,
    input wire [N-1:0] i_mask,
    input wire [32*N-1:0] i_operand_a,
    input wire [32*N-1:0] i_operand_b,
    input wire [32*N-1:0] i_operand_c,
    input wire i_signed,
    output logic [32*N-1:0] o_vector,
    output logic [31:0] o_scalar,
    output logic [N-1:0] o_invalid,
    output logic [N-1:0] o_overflow,
    output logic [N-1:0] o_inexact,
    output logic o_illegal_operation
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        vector_fp32_parameters_must_be_valid invalid_parameters ();
    end

    localparam logic [31:0] QNAN = 32'h7fc00000;
    localparam int MW = 64;

    typedef struct packed {
        logic [31:0] value;
        logic invalid;
        logic overflow;
        logic inexact;
    } fp_t;

    function automatic logic is_nan32(input logic [31:0] x);
        return x[30:23] == 8'hff && x[22:0] != 0;
    endfunction

    function automatic logic is_snan32(input logic [31:0] x);
        return is_nan32(x) && !x[22];
    endfunction

    function automatic logic is_inf32(input logic [31:0] x);
        return x[30:23] == 8'hff && x[22:0] == 0;
    endfunction

    function automatic logic is_zero32(input logic [31:0] x);
        return x[30:0] == 0;
    endfunction

    // Round sign * mag * 2^lsb to binary32 (mag == 0 gives a signed zero).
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

    function automatic fp_t add32(input logic [31:0] x, input logic [31:0] y);
        fp_t r;
        logic [MW-1:0] mx, my, major, minor, mag;
        int ex, ey, d;
        logic sign, swap;
        r = '0;
        if (is_nan32(x) || is_nan32(y)) begin
            r.value = QNAN;
            r.invalid = is_snan32(x) || is_snan32(y);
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
        // Both operands zero: the sum of equal-signed zeros keeps the sign.
        if (mx == 0 && my == 0) begin
            r.value = {x[31] & y[31], 31'd0};
            return r;
        end
        return round32(sign, mag, (swap ? ey : ex) - 3);
    endfunction

    function automatic fp_t mul32(input logic [31:0] x, input logic [31:0] y);
        fp_t r;
        logic [MW-1:0] mx, my;
        int ex, ey;
        logic sign;
        r = '0;
        sign = x[31] ^ y[31];
        if (is_nan32(x) || is_nan32(y)) begin
            r.value = QNAN;
            r.invalid = is_snan32(x) || is_snan32(y);
            return r;
        end
        if (is_inf32(x) || is_inf32(y)) begin
            if (is_zero32(x) || is_zero32(y)) begin
                r.value = QNAN;
                r.invalid = 1'b1;
            end else begin
                r.value = {sign, 8'hff, 23'd0};
            end
            return r;
        end
        mx = MW'(x[30:23] == 0 ? {1'b0, x[22:0]} : {1'b1, x[22:0]});
        my = MW'(y[30:23] == 0 ? {1'b0, y[22:0]} : {1'b1, y[22:0]});
        ex = x[30:23] == 0 ? -149 : int'(x[30:23]) - 150;
        ey = y[30:23] == 0 ? -149 : int'(y[30:23]) - 150;
        return round32(sign, mx * my, ex + ey);
    endfunction

    function automatic fp_t from_int(input logic [31:0] v, input logic is_signed);
        logic sign;
        logic [31:0] negated;
        logic [MW-1:0] mag;
        sign = is_signed && v[31];
        negated = ~v + 32'd1;
        mag = {{(MW - 32){1'b0}}, sign ? negated : v};
        return round32(sign, mag, 0);
    endfunction

    function automatic fp_t to_int(input logic [31:0] x, input logic is_signed);
        fp_t r;
        logic [MW-1:0] m, q, rem, half;
        int e, sh;
        logic sign;
        logic [MW-1:0] limit;
        r = '0;
        sign = x[31];
        if (is_nan32(x)) begin
            r.invalid = 1'b1;
            return r;
        end
        limit = is_signed ? (sign ? MW'(64'h80000000) : MW'(64'h7fffffff)) :
            (sign ? '0 : MW'(64'hffffffff));
        if (is_inf32(x)) begin
            r.overflow = 1'b1;
            r.value = limit[31:0];
            return r;
        end
        m = MW'(x[30:23] == 0 ? {1'b0, x[22:0]} : {1'b1, x[22:0]});
        e = x[30:23] == 0 ? -149 : int'(x[30:23]) - 150;
        if (m == 0) return r;
        if (e >= 0) begin
            if (e > 40) q = MW'(64'hffffffffffff);
            else q = m << e;
            rem = '0;
        end else begin
            sh = -e;
            if (sh > 60) begin
                // Far below one half: rounds to zero.
                r.inexact = 1'b1;
                r.value = '0;
                return r;
            end
            q = m >> sh;
            rem = m & ((MW'(1) << sh) - 1);
            half = MW'(1) << (sh - 1);
            if (rem > half || (rem == half && q[0])) q = q + 1;
            r.inexact = rem != 0;
        end
        if (!is_signed && sign) begin
            // Unsigned conversion of a negative value: -0.x rounds to 0, anything
            // else saturates to 0 and is reported.
            if (q != 0) begin
                r.overflow = 1'b1;
                r.inexact = 1'b1;
            end
            r.value = '0;
            return r;
        end
        if (q > limit) begin
            r.overflow = 1'b1;
            r.inexact = 1'b1;
            r.value = limit[31:0];
        end else begin
            r.value = sign ? (~q[31:0] + 32'd1) : q[31:0];
        end
        return r;
    endfunction

    // Sortable key: negative values invert all bits, positive set the sign bit.
    function automatic logic [31:0] key(input logic [31:0] x);
        return x[31] ? ~x : {1'b1, x[30:0]};
    endfunction

    function automatic fp_t minmax32(input logic [31:0] x, input logic [31:0] y,
            input logic want_max);
        fp_t r;
        logic x_less;
        r = '0;
        r.invalid = is_snan32(x) || is_snan32(y);
        if (is_nan32(x) && is_nan32(y)) r.value = QNAN;
        else if (is_nan32(x)) r.value = y;
        else if (is_nan32(y)) r.value = x;
        else begin
            x_less = key(x) < key(y);
            r.value = want_max ? (x_less ? y : x) : (x_less ? x : y);
        end
        return r;
    endfunction

    wire live = i_enable === 1'b1;
    wire [N-1:0] m = live ? i_mask : '0;

    always @* begin
        fp_t t, s, q;
        logic [31:0] a, b, c;
        logic [31:0] total;
        logic flag_invalid, flag_overflow, flag_inexact;

        o_vector = '0;
        o_scalar = '0;
        o_invalid = '0;
        o_overflow = '0;
        o_inexact = '0;
        o_illegal_operation = live && (i_opcode < 5'd16 || i_opcode > 5'd27);
        total = 32'h80000000;
        flag_invalid = 1'b0;
        flag_overflow = 1'b0;
        flag_inexact = 1'b0;

        for (int l = 0; l < N; l++) begin
            a = i_operand_a[l*32+:32];
            b = i_operand_b[l*32+:32];
            c = i_operand_c[l*32+:32];
            t = '0;
            if (m[l]) begin
                case (i_opcode)
                    5'd16: t = add32(a, b);
                    5'd17: t = add32(a, {~b[31], b[30:0]});
                    5'd18: t = mul32(a, b);
                    5'd19: begin
                        q = mul32(a, b);
                        s = add32(q.value, c);
                        t = s;
                        t.invalid = q.invalid | s.invalid;
                        t.overflow = q.overflow | s.overflow;
                        t.inexact = q.inexact | s.inexact;
                    end
                    5'd20: t = minmax32(a, b, 1'b0);
                    5'd21: t = minmax32(a, b, 1'b1);
                    5'd22: t.value = is_nan32(a) ? a : {~a[31], a[30:0]};
                    5'd23: t.value = {1'b0, a[30:0]};
                    5'd24: t = from_int(a, i_signed);
                    5'd25: t = to_int(a, i_signed);
                    5'd26: begin
                        s = add32(total, a);
                        total = s.value;
                        flag_invalid = flag_invalid | s.invalid;
                        flag_overflow = flag_overflow | s.overflow;
                        flag_inexact = flag_inexact | s.inexact;
                    end
                    5'd27: begin
                        q = mul32(a, b);
                        s = add32(total, q.value);
                        total = s.value;
                        flag_invalid = flag_invalid | q.invalid | s.invalid;
                        flag_overflow = flag_overflow | q.overflow | s.overflow;
                        flag_inexact = flag_inexact | q.inexact | s.inexact;
                    end
                    default: t = '0;
                endcase
                if (i_opcode < 5'd26 && i_opcode >= 5'd16) begin
                    o_vector[l*32+:32] = t.value;
                    o_invalid[l] = t.invalid;
                    o_overflow[l] = t.overflow;
                    o_inexact[l] = t.inexact;
                end
            end
        end

        if (live && (i_opcode == 5'd26 || i_opcode == 5'd27)) begin
            o_scalar = (|m) ? total : 32'h80000000;
            o_invalid = {N{flag_invalid}} & m;
            o_overflow = {N{flag_overflow}} & m;
            o_inexact = {N{flag_inexact}} & m;
        end
    end
endmodule
`default_nettype wire
