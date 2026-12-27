`timescale 1ns / 1ps
`default_nettype none

// Combinational complex-number vector unit of the VCT extension FU. A lane element
// packs one complex value as {imaginary, real}: two signed ELEMENT_WIDTH/2-bit
// components in a fixed-point format chosen by the program (the right shift of the
// products is a per-context constant). Opcodes (the extension FU opcode space 9 to 15):
//    9 CADD    a + b
//   10 CSUB    a - b
//   11 CMUL    (a * b) >> shift
//   12 CMULC   (a * conj(b)) >> shift
//   13 CMAC    ((a * b) >> shift) + c
//   14 CABSQ   re = (ar^2 + ai^2) >> shift, im = 0
//   15 CCONJ   conj(a)
// Products are exact; the shift rounds half up. Every component that leaves the signed
// range raises o_overflow for its lane; with i_saturate it clips, without it the low
// bits are kept. Inactive lanes give zero. An opcode outside 9 to 15 raises
// o_illegal_operation and outputs zero.
module vector_complex #(
    parameter NUM_LANES = 4,
    parameter ELEMENT_WIDTH = 16,
    localparam bit PARAMETERS_VALID =
        ((NUM_LANES >= 1 && NUM_LANES <= 64) === 1'b1) &&
        ((ELEMENT_WIDTH >= 4 && ELEMENT_WIDTH <= 32 && ELEMENT_WIDTH % 2 == 0) === 1'b1),
    localparam int LN = PARAMETERS_VALID ? NUM_LANES : 1,
    localparam int EL = PARAMETERS_VALID ? ELEMENT_WIDTH : 4,
    localparam int H = EL / 2
) (
    input wire i_enable,
    input wire [4:0] i_opcode,
    input wire [LN-1:0] i_mask,
    input wire [4:0] i_shift,
    input wire i_saturate,
    input wire [LN*EL-1:0] i_operand_a,
    input wire [LN*EL-1:0] i_operand_b,
    input wire [LN*EL-1:0] i_operand_c,
    output logic [LN*EL-1:0] o_vector,
    output logic [LN-1:0] o_overflow,
    output logic [LN-1:0] o_saturated,
    output logic o_illegal_operation
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        vector_complex_parameters_must_be_valid invalid_parameters ();
    end

    typedef logic signed [63:0] s64;

    function automatic s64 shifted(input s64 value, input logic [4:0] amount);
        return amount == 0 ? value : (value + (s64'(1) <<< (amount - 1))) >>> amount;
    endfunction

    wire legal = i_opcode >= 5'd9 && i_opcode <= 5'd15;

    always @* begin
        o_vector = '0;
        o_overflow = '0;
        o_saturated = '0;
        o_illegal_operation = i_enable === 1'b1 && !legal;

        if (i_enable === 1'b1 && legal) begin
            for (int lane = 0; lane < LN; lane++) begin
                s64 ar, ai, br, bi, cr, ci, rr, ri, lo, hi;
                logic overflow;
                logic [H-1:0] out_re, out_im;
                ar = s64'($signed(i_operand_a[lane*EL+:H]));
                ai = s64'($signed(i_operand_a[lane*EL+H+:H]));
                br = s64'($signed(i_operand_b[lane*EL+:H]));
                bi = s64'($signed(i_operand_b[lane*EL+H+:H]));
                cr = s64'($signed(i_operand_c[lane*EL+:H]));
                ci = s64'($signed(i_operand_c[lane*EL+H+:H]));
                lo = -(s64'(1) <<< (H - 1));
                hi = (s64'(1) <<< (H - 1)) - 1;
                rr = 0;
                ri = 0;

                case (i_opcode)
                    5'd9: begin rr = ar + br; ri = ai + bi; end
                    5'd10: begin rr = ar - br; ri = ai - bi; end
                    5'd11: begin
                        rr = shifted(ar * br - ai * bi, i_shift);
                        ri = shifted(ar * bi + ai * br, i_shift);
                    end
                    5'd12: begin
                        rr = shifted(ar * br + ai * bi, i_shift);
                        ri = shifted(ai * br - ar * bi, i_shift);
                    end
                    5'd13: begin
                        rr = shifted(ar * br - ai * bi, i_shift) + cr;
                        ri = shifted(ar * bi + ai * br, i_shift) + ci;
                    end
                    5'd14: begin
                        rr = shifted(ar * ar + ai * ai, i_shift);
                        ri = 0;
                    end
                    default: begin rr = ar; ri = -ai; end
                endcase

                overflow = rr < lo || rr > hi || ri < lo || ri > hi;
                if (i_saturate) begin
                    rr = rr < lo ? lo : rr > hi ? hi : rr;
                    ri = ri < lo ? lo : ri > hi ? hi : ri;
                end
                out_re = rr[H-1:0];
                out_im = ri[H-1:0];

                if (i_mask[lane] === 1'b1) begin
                    o_vector[lane*EL+:EL] = {out_im, out_re};
                    o_overflow[lane] = overflow;
                    o_saturated[lane] = overflow && i_saturate;
                end
            end
        end
    end
endmodule

`default_nettype wire
