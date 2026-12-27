`timescale 1ns / 1ps
`default_nettype none

// Combinational per-lane requantization (spec 12.14.1 and 12.14.2).
//
// For every active lane l:
//   p = acc[l] * scale[l]                     (acc signed when i_signed, scale unsigned)
//   r = (p + 2^(shift-1)) >>> shift            (shift 0 leaves p unchanged)
//   y = r + zero_point[l]                      (zero point signed when i_signed)
// and y is saturated (i_saturate) or wrapped to ELEMENT_WIDTH bits, signed or
// unsigned by i_signed. Rounding is to nearest with ties toward +infinity.
// Per-channel scaling uses one scale per lane; per-tensor scaling broadcasts
// one scale, and the VCT takes the zero points from the context immediate. o_overflow marks lanes whose y does not fit; o_saturated marks
// lanes that were clamped. Inactive lanes and a known-low enable produce zero.
module vector_requant #(
    parameter ELEMENT_WIDTH = 8,
    parameter NUM_LANES = 4,
    parameter ACC_WIDTH = 32,
    localparam bit PARAMETERS_VALID =
        ((ELEMENT_WIDTH >= 2 && ELEMENT_WIDTH <= 64) === 1'b1) &&
        ((NUM_LANES >= 1 && NUM_LANES <= 64) === 1'b1) &&
        ((ACC_WIDTH >= 2 && ACC_WIDTH <= 256) === 1'b1),
    localparam int E = PARAMETERS_VALID ? ELEMENT_WIDTH : 2,
    localparam int N = PARAMETERS_VALID ? NUM_LANES : 1,
    localparam int A = PARAMETERS_VALID ? ACC_WIDTH : 2,
    localparam int W = A + E + 3
) (
    input wire i_enable,
    input wire [4:0] i_shift,
    input wire [N-1:0] i_mask,
    input wire [N*A-1:0] i_accumulator,
    input wire [N*E-1:0] i_scale,
    input wire [N*E-1:0] i_zero_point,
    input wire i_signed,
    input wire i_saturate,
    output logic [N*E-1:0] o_result,
    output logic [N-1:0] o_overflow,
    output logic [N-1:0] o_saturated
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        vector_requant_parameters_must_be_valid invalid_parameters ();
    end

    wire live = i_enable === 1'b1;

    always @* begin
        logic signed [W-1:0] acc, scale, zero, product, rounded, value, low, high;
        o_result = '0;
        o_overflow = '0;
        o_saturated = '0;
        low = i_signed ? -(W'(1) <<< (E - 1)) : '0;
        high = i_signed ? (W'(1) <<< (E - 1)) - 1 : (W'(1) <<< E) - 1;

        for (int l = 0; l < N; l++) begin
            if (live && i_mask[l]) begin
                // Explicit replication keeps the sign extension simulator-neutral.
                acc = {{(W - A){i_signed && i_accumulator[l*A+A-1]}}, i_accumulator[l*A+:A]};
                scale = {{(W - E){1'b0}}, i_scale[l*E+:E]};
                zero = {{(W - E){i_signed && i_zero_point[l*E+E-1]}}, i_zero_point[l*E+:E]};
                product = acc * scale;
                rounded = i_shift == 0 ? product :
                    (product + (W'(1) <<< (i_shift - 1))) >>> i_shift;
                value = rounded + zero;
                o_overflow[l] = value < low || value > high;
                o_saturated[l] = i_saturate && o_overflow[l];
                o_result[l*E+:E] = !i_saturate ? value[E-1:0] :
                    value < low ? low[E-1:0] : value > high ? high[E-1:0] : value[E-1:0];
            end
        end
    end
endmodule
`default_nettype wire
