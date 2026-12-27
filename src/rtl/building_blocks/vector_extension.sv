`timescale 1ns / 1ps
`default_nettype none

// Optional VCT operations of spec 7.4.2 and 7.4.4, combinational and masked.
//
// Extended reductions (SUPPORT_REDUCTIONS), scalar result on o_scalar:
//   0 SUMSQ    sum of squares of the active elements
//   1 ARGMAX   lane index of the largest active element, lowest index on ties
//   2 ARGMIN   lane index of the smallest active element, lowest index on ties
//   3 POPCOUNT number of set bits over the active elements
// Rearrangement (SUPPORT_REARRANGE), element vector on o_vector/o_out_mask:
//   4 PREFIX   inclusive prefix sum over active lanes; exact sum, then wrap or
//              saturate to ELEMENT_WIDTH per lane
//   5 PERMUTE  lane l takes element b[l] of a; an index >= NUM_LANES is illegal
//   6 COMPRESS active elements packed into the lowest lanes, in lane order
//   7 EXPAND   the j-th active lane takes element j of a
//   8 NARROW   each element wrapped or saturated to ELEMENT_WIDTH/2 bits and
//              re-extended by signedness
// Inactive lanes neither contribute nor produce data, and an inactive source
// lane reads as zero. o_out_mask is the set of
// lanes that carry a result: the input mask, or the lowest popcount lanes for
// COMPRESS. Overflow reports a value that does not fit its result width.
module vector_extension #(
    parameter ELEMENT_WIDTH = 8,
    parameter NUM_LANES = 4,
    parameter ACC_WIDTH = 32,
    parameter SUPPORT_REDUCTIONS = 1,
    parameter SUPPORT_REARRANGE = 1,
    parameter SUPPORT_SATURATION = 1,
    localparam bit PARAMETERS_VALID =
        ((ELEMENT_WIDTH >= 2 && ELEMENT_WIDTH <= 64) === 1'b1) &&
        ((ELEMENT_WIDTH % 2 == 0) === 1'b1) &&
        ((NUM_LANES >= 1 && NUM_LANES <= 64) === 1'b1) &&
        ((ACC_WIDTH >= 2 * ELEMENT_WIDTH + $clog2(NUM_LANES + 1)) === 1'b1) &&
        ((ACC_WIDTH <= 256) === 1'b1) &&
        ((ELEMENT_WIDTH >= $clog2(NUM_LANES)) === 1'b1) &&
        ((SUPPORT_REDUCTIONS === 0) || (SUPPORT_REDUCTIONS === 1)) &&
        ((SUPPORT_REARRANGE === 0) || (SUPPORT_REARRANGE === 1)) &&
        ((SUPPORT_SATURATION === 0) || (SUPPORT_SATURATION === 1)),
    localparam int E = PARAMETERS_VALID ? ELEMENT_WIDTH : 2,
    localparam int N = PARAMETERS_VALID ? NUM_LANES : 1,
    localparam int A = PARAMETERS_VALID ? ACC_WIDTH : 8,
    localparam int W = A + E + 2
) (
    input logic i_enable,
    input logic [3:0] i_opcode,
    input logic [N-1:0] i_mask,
    input logic [N*E-1:0] i_operand_a,
    input logic [N*E-1:0] i_operand_b,
    input logic i_signed,
    input logic i_saturate,
    output logic [A-1:0] o_scalar,
    output logic [N*E-1:0] o_vector,
    output logic [N-1:0] o_out_mask,
    output logic [N-1:0] o_overflow,
    output logic [N-1:0] o_saturated,
    output logic o_illegal_operation
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        vector_extension_parameters_must_be_valid invalid_parameters ();
    end

    localparam int H = E / 2;

    // Operands are isolated when the unit is not selected. Source lanes outside
    // the mask read as zero, also for PERMUTE and EXPAND, which read other lanes:
    // the VCT already isolates inactive ingress lanes, and register, immediate
    // and accumulator sources must behave the same way.
    wire [N-1:0] m = i_enable ? i_mask : '0;
    logic [N*E-1:0] a;
    wire [N*E-1:0] b = i_enable ? i_operand_b : '0;

    always @* begin
        for (int l = 0; l < N; l++) a[l*E+:E] = m[l] ? i_operand_a[l*E+:E] : '0;
    end

    function automatic logic signed [W-1:0] element(input logic [N*E-1:0] v, input int l,
        input logic is_signed);
        logic [E-1:0] raw;
        raw = v[l*E+:E];
        return is_signed ? W'($signed(raw)) : W'(raw);
    endfunction

    function automatic bit legal(input logic [3:0] op);
        if (op <= 4'd3) return SUPPORT_REDUCTIONS == 1;
        if (op <= 4'd8) return SUPPORT_REARRANGE == 1;
        return 1'b0;
    endfunction

    logic signed [W-1:0] sum;
    logic signed [W-1:0] best;
    logic signed [W-1:0] value;
    logic signed [W-1:0] low;
    logic signed [W-1:0] high;
    logic found;
    int index;
    int count;

    always @* begin
        o_scalar = '0;
        o_vector = '0;
        o_out_mask = m;
        o_overflow = '0;
        o_saturated = '0;
        o_illegal_operation = i_enable && (!legal(i_opcode) ||
            (i_saturate && SUPPORT_SATURATION == 0));
        sum = '0;
        best = '0;
        value = '0;
        found = 1'b0;
        index = 0;
        count = 0;
        low = '0;
        high = '0;

        if (i_enable && legal(i_opcode)) begin
            case (i_opcode)
                4'd0: begin
                    for (int l = 0; l < N; l++) begin
                        if (m[l]) begin
                            value = element(a, l, i_signed);
                            sum = sum + value * value;
                        end
                    end

                    o_scalar = A'(sum);
                end
                4'd1, 4'd2: begin
                    for (int l = 0; l < N; l++) begin
                        value = element(a, l, i_signed);

                        if (m[l] && (!found || (i_opcode == 4'd1 ? value > best : value < best)))
                        begin
                            best = value;
                            index = l;
                            found = 1'b1;
                        end
                    end

                    o_scalar = A'(index);
                    // An empty mask has no extreme element.
                    if (!found) o_illegal_operation = 1'b1;
                end
                4'd3: begin
                    for (int l = 0; l < N; l++) begin
                        for (int bit_index = 0; bit_index < E; bit_index++) begin
                            if (m[l] && a[l*E+bit_index]) count++;
                        end
                    end

                    o_scalar = A'(count);
                end
                4'd4: begin
                    low = i_signed ? -$signed(W'(1) << (E - 1)) : '0;
                    high = i_signed ? $signed(W'(1) << (E - 1)) - 1 : $signed(W'(1) << E) - 1;

                    for (int l = 0; l < N; l++) begin
                        if (m[l]) begin
                            sum = sum + element(a, l, i_signed);
                            value = sum;

                            if (sum < low || sum > high) begin
                                o_overflow[l] = 1'b1;

                                if (i_saturate) begin
                                    value = sum < low ? low : high;
                                    o_saturated[l] = 1'b1;
                                end
                            end

                            o_vector[l*E+:E] = value[E-1:0];
                        end
                    end
                end
                4'd5: begin
                    for (int l = 0; l < N; l++) begin
                        if (m[l]) begin
                            if (W'(b[l*E+:E]) >= W'(N)) o_illegal_operation = 1'b1;
                            else o_vector[l*E+:E] = a[int'(b[l*E+:E])*E+:E];
                        end
                    end
                end
                4'd6: begin
                    for (int l = 0; l < N; l++) begin
                        if (m[l]) begin
                            o_vector[count*E+:E] = a[l*E+:E];
                            count++;
                        end
                    end

                    o_out_mask = '0;
                    for (int l = 0; l < N; l++) o_out_mask[l] = l < count;
                end
                4'd7: begin
                    for (int l = 0; l < N; l++) begin
                        if (m[l]) begin
                            o_vector[l*E+:E] = a[count*E+:E];
                            count++;
                        end
                    end
                end
                default: begin
                    low = i_signed ? -$signed(W'(1) << (H - 1)) : '0;
                    high = i_signed ? $signed(W'(1) << (H - 1)) - 1 : $signed(W'(1) << H) - 1;

                    for (int l = 0; l < N; l++) begin
                        if (m[l]) begin
                            value = element(a, l, i_signed);

                            if (value < low || value > high) begin
                                o_overflow[l] = 1'b1;

                                if (i_saturate) begin
                                    value = value < low ? low : high;
                                    o_saturated[l] = 1'b1;
                                end
                            end

                            // Keep H bits and re-extend them to the element width.
                            o_vector[l*E+:E] = i_signed ? E'($signed(value[H-1:0])) :
                                E'(value[H-1:0]);
                        end
                    end
                end
            endcase
        end
    end
endmodule
