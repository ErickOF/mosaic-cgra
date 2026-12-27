`timescale 1ns / 1ps

// Optional combinational scalar FU for the BCT (spec 7.3.1 optional operations and
// 7.3.4 fused operations). It is a separate FU so BCT profiles that do not need
// these operations keep the released scalar_alu area and opcode space.
//
// Operand roles: A is the primary value, B the second value or shift amount and C
// the third value or a packed bit-field control {length, position}. Position is
// c[P-1:0] and length is c[P+:L], with P = clog2(W) and L = clog2(W+1). Higher C
// bits are ignored. A field is clipped to the word: a position >= W selects an
// empty field, and the effective length is min(length, W - position).
//
// Legality depends only on controls and generation parameters, never on operand
// values. Flags describe the final result; carry/borrow/overflow keep raw status.
module scalar_extension #(
    parameter DATA_WIDTH = 32,
    parameter SUPPORT_SATURATION = 1,
    parameter SUPPORT_BITMANIP = 1,
    parameter SUPPORT_FUSED = 1,
    parameter OPCODE_WIDTH = 5,
    localparam bit PARAMETERS_VALID =
        ((DATA_WIDTH >= 1) === 1'b1) &&
        ((DATA_WIDTH <= 32'd536870903) === 1'b1) &&
        ((SUPPORT_SATURATION === 0) || (SUPPORT_SATURATION === 1)) &&
        ((SUPPORT_BITMANIP === 0) || (SUPPORT_BITMANIP === 1)) &&
        ((SUPPORT_FUSED === 0) || (SUPPORT_FUSED === 1)) &&
        (OPCODE_WIDTH === 5),
    localparam int W = PARAMETERS_VALID ? DATA_WIDTH : 1,
    localparam int O = PARAMETERS_VALID ? OPCODE_WIDTH : 5,
    localparam int P = W > 1 ? $clog2(W) : 1,
    localparam int L = $clog2(W + 1) > 0 ? $clog2(W + 1) : 1,
    // Bit-field controls need both packed fields inside one operand.
    localparam bit FIELD_FITS = W >= P + L
) (
    input logic i_enable,
    input logic [O-1:0] i_opcode,
    input logic [W-1:0] i_operand_a,
    input logic [W-1:0] i_operand_b,
    input logic [W-1:0] i_operand_c,
    input logic i_signed,
    input logic i_saturate,
    output logic [W-1:0] o_result,
    output logic o_predicate,
    output logic o_zero,
    output logic o_negative,
    output logic o_carry,
    output logic o_borrow,
    output logic o_overflow,
    output logic o_saturated,
    output logic o_illegal_operation
);
    import scalar_extension_pkg::*;

    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        scalar_extension_parameters_must_be_valid invalid_parameters ();
    end else begin : g_datapath
        logic opcode_legal;
        logic uses_signed;
        logic uses_b;
        logic uses_c;
        logic arithmetic;
        logic comparison;
        logic saturable;
        logic controls_legal;
        logic active;

        always_comb begin
            opcode_legal = 1'b1;
            uses_signed = 1'b0;
            uses_b = 1'b0;
            uses_c = 1'b0;
            arithmetic = 1'b0;
            comparison = 1'b0;
            saturable = 1'b0;

            case (i_opcode)
                SEXT_ABS, SEXT_NEG: begin
                    uses_signed = 1'b1;
                    arithmetic = 1'b1;
                    saturable = 1'b1;
                end
                SEXT_CLZ, SEXT_POPCOUNT: opcode_legal = SUPPORT_BITMANIP == 1;
                SEXT_BIT_EXTRACT: begin
                    opcode_legal = SUPPORT_BITMANIP == 1 && FIELD_FITS;
                    uses_signed = 1'b1;
                    uses_c = 1'b1;
                end
                SEXT_BIT_INSERT: begin
                    opcode_legal = SUPPORT_BITMANIP == 1 && FIELD_FITS;
                    uses_b = 1'b1;
                    uses_c = 1'b1;
                end
                SEXT_CLAMP, SEXT_SELECT_LT: begin
                    opcode_legal = SUPPORT_FUSED == 1;
                    uses_signed = 1'b1;
                    uses_b = 1'b1;
                    uses_c = 1'b1;
                    comparison = 1'b1;
                end
                SEXT_SHIFT_ADD: begin
                    opcode_legal = SUPPORT_FUSED == 1;
                    uses_b = 1'b1;
                    uses_c = 1'b1;
                    arithmetic = 1'b1;
                end
                SEXT_ADD_LT, SEXT_ADD_NE: begin
                    opcode_legal = SUPPORT_FUSED == 1;
                    uses_signed = 1'b1;
                    uses_b = 1'b1;
                    uses_c = 1'b1;
                    arithmetic = 1'b1;
                    comparison = 1'b1;
                    saturable = 1'b1;
                end
                SEXT_ROUND_SHIFT: begin
                    opcode_legal = SUPPORT_FUSED == 1;
                    uses_signed = 1'b1;
                    uses_b = 1'b1;
                end
                default: opcode_legal = 1'b0;
            endcase

            controls_legal = opcode_legal &&
                ((i_saturate === 1'b0) || (i_saturate === 1'b1 && saturable &&
                    SUPPORT_SATURATION == 1)) &&
                (!uses_signed || i_signed === 1'b0 || i_signed === 1'b1);
            active = (i_enable === 1'b1) && controls_legal;
            o_illegal_operation = (i_enable !== 1'b0) && !active;
        end

        wire [W-1:0] a;
        wire [W-1:0] b;
        wire [W-1:0] c;

        operand_isolation #(.WIDTH(W)) u_operand_a (
            .i_data(i_operand_a),
            .i_isolate(!active),
            .o_data(a)
        );

        operand_isolation #(.WIDTH(W)) u_operand_b (
            .i_data(i_operand_b),
            .i_isolate(!(active && uses_b)),
            .o_data(b)
        );

        operand_isolation #(.WIDTH(W)) u_operand_c (
            .i_data(i_operand_c),
            .i_isolate(!(active && uses_c)),
            .o_data(c)
        );

        wire signed_mode = active && uses_signed && i_signed;
        wire saturate = active && i_saturate === 1'b1;

        // Oversized shift amounts are tested on the complete B operand.
        wire oversized_shift = {1'b0, b} >= (W + 1)'(W);
        wire [P-1:0] amount = b[P-1:0];
        wire [W-1:0] shifted_a = oversized_shift ? '0 : a << amount;

        // One W+1-bit adder serves ABS, NEG, SHIFT_ADD, ADD_LT and ADD_NE.
        logic [W-1:0] add_x;
        logic [W-1:0] add_y;
        logic subtract;
        always_comb begin
            add_x = a;
            add_y = '0;
            subtract = 1'b0;
            case (i_opcode)
                SEXT_ABS: begin
                    add_x = signed_mode && a[W-1] ? '0 : a;
                    add_y = signed_mode && a[W-1] ? a : '0;
                    subtract = signed_mode && a[W-1];
                end
                SEXT_NEG: begin
                    add_x = '0;
                    add_y = a;
                    subtract = 1'b1;
                end
                SEXT_SHIFT_ADD: begin
                    add_x = shifted_a;
                    add_y = c;
                end
                default: add_y = b;
            endcase
            if (!(active && arithmetic)) begin
                add_x = '0;
                add_y = '0;
                subtract = 1'b0;
            end
        end

        wire [W:0] extended_sum = {1'b0, add_x} + {1'b0, add_y ^ {W{subtract}}} +
            (W + 1)'(subtract);
        wire [W-1:0] modular_result = extended_sum[W-1:0];
        wire raw_carry = extended_sum[W];
        wire raw_borrow = !extended_sum[W];
        wire raw_overflow = (add_x[W-1] ^ modular_result[W-1]) &&
            (subtract ? add_x[W-1] ^ add_y[W-1] : !(add_x[W-1] ^ add_y[W-1]));
        wire [W-1:0] arithmetic_result;
        wire saturated;

        if (SUPPORT_SATURATION == 1) begin : g_saturation
            localparam logic [W-1:0] SIGNED_MIN = {1'b1, {(W - 1){1'b0}}};
            localparam logic [W-1:0] SIGNED_MAX = ~SIGNED_MIN;
            wire clamp = saturate && saturable &&
                (signed_mode ? raw_overflow : subtract ? raw_borrow : raw_carry);
            wire [W-1:0] limit_value = signed_mode ?
                (add_x[W-1] ? SIGNED_MIN : SIGNED_MAX) : (subtract ? {W{1'b0}} : {W{1'b1}});
            assign arithmetic_result = clamp ? limit_value : modular_result;
            assign saturated = clamp;
        end else begin : g_no_saturation
            assign arithmetic_result = modular_result;
            assign saturated = 1'b0;
        end

        // Signed ordering by sign bits avoids mixed-signedness expression coercion.
        function automatic logic less_than(input logic [W-1:0] x, input logic [W-1:0] y,
                                           input logic signed_order);
            if (signed_order && x[W-1] != y[W-1]) less_than = x[W-1];
            else less_than = x < y;
        endfunction

        // Bit-field descriptor from C, clipped to the word.
        wire [P-1:0] field_position = c[P-1:0];
        wire [L-1:0] field_length = FIELD_FITS ? c[(FIELD_FITS ? P : 0)+:L] : '0;
        wire position_inside = {1'b0, field_position} < (P + 1)'(W);
        wire [L:0] room = position_inside ? (L + 1)'(W) - (L + 1)'(field_position) : '0;
        wire [L:0] effective_length = {1'b0, field_length} < room ?
            {1'b0, field_length} : room;
        wire [W:0] wide_mask = ((W + 1)'(1) << effective_length) - (W + 1)'(1);
        wire [W-1:0] field_mask = wide_mask[W-1:0];
        wire [W-1:0] placed_mask = position_inside ? field_mask << field_position : '0;
        wire [W-1:0] extracted = position_inside ? (a >> field_position) & field_mask : '0;
        wire [L:0] top_index = effective_length - (L + 1)'(1);
        wire extracted_sign = effective_length != 0 && extracted[top_index];
        wire [W-1:0] inserted = (a & ~placed_mask) |
            (position_inside ? ((b & field_mask) << field_position) : '0);

        // Rounding right shift: add half of the discarded weight, then shift.
        logic [W-1:0] rounded;
        always_comb begin
            logic [W+1:0] widened;
            logic [W+1:0] half;
            widened = signed_mode ? {{2{a[W-1]}}, a} : {2'b00, a};
            rounded = a;
            if (b == 0) begin
                rounded = a;
            end else if (oversized_shift) begin
                // Signed: |a| < 2^(W-1) rounds to zero. Unsigned: only b == W can
                // round up, to one, when the top bit carries at least half the weight.
                rounded = !signed_mode && {1'b0, b} == (W + 1)'(W) ? W'(a[W-1]) : '0;
            end else begin
                half = (W + 2)'(1) << (amount - P'(1));
                widened = widened + half;
                rounded = W'($signed(widened) >>> amount);
            end
        end

        logic [W-1:0] leading_zeros;
        logic [W-1:0] population;
        always_comb begin
            logic seen;
            seen = 1'b0;
            leading_zeros = '0;
            population = '0;
            for (int i = W - 1; i >= 0; i--) begin
                if (a[i]) seen = 1'b1;
                else if (!seen) leading_zeros = leading_zeros + W'(1);
                population = population + W'(a[i]);
            end
        end

        logic [W-1:0] result;
        logic predicate;
        always_comb begin
            logic [W-1:0] lower;
            result = '0;
            predicate = 1'b0;
            lower = less_than(a, b, signed_mode) ? b : a;
            case (i_opcode)
                SEXT_ABS, SEXT_NEG, SEXT_SHIFT_ADD: result = arithmetic_result;
                SEXT_CLZ: result = leading_zeros;
                SEXT_POPCOUNT: result = population;
                SEXT_BIT_EXTRACT: result = signed_mode && extracted_sign ?
                    extracted | ~field_mask : extracted;
                SEXT_BIT_INSERT: result = inserted;
                SEXT_CLAMP: begin
                    result = less_than(c, lower, signed_mode) ? c : lower;
                    predicate = result != a;
                end
                SEXT_SELECT_LT: begin
                    predicate = less_than(a, b, signed_mode);
                    result = predicate ? c : a;
                end
                SEXT_ADD_LT: begin
                    result = arithmetic_result;
                    predicate = less_than(arithmetic_result, c, signed_mode);
                end
                SEXT_ADD_NE: begin
                    result = arithmetic_result;
                    predicate = arithmetic_result != c;
                end
                SEXT_ROUND_SHIFT: result = rounded;
                default: begin end
            endcase

            o_result = active ? result : '0;
            o_predicate = active && comparison && predicate;
            o_zero = active && (result == 0);
            o_negative = active && result[W-1];
            o_carry = active && (i_opcode == SEXT_SHIFT_ADD || i_opcode == SEXT_ADD_LT ||
                i_opcode == SEXT_ADD_NE) && raw_carry;
            o_borrow = active && i_opcode == SEXT_NEG && raw_borrow;
            o_overflow = active && arithmetic && signed_mode && raw_overflow;
            o_saturated = saturated;
        end
    end
endmodule
