`timescale 1ns / 1ps

// One exact multiply, magnitude rescale, coefficient addition, then saturation.
module polynomial_unit_horner #(
    parameter int INPUT_WIDTH = 16,
    parameter int COEFFICIENT_WIDTH = 18,
    parameter int ACCUMULATOR_WIDTH = 32,
    parameter int FRACTION_WIDTH = 12,
    // Significant accumulator bits. The upper bits must be copies of the sign.
    parameter int SIGNIFICANT_WIDTH = ACCUMULATOR_WIDTH,
    localparam int M = ACCUMULATOR_WIDTH > INPUT_WIDTH ? ACCUMULATOR_WIDTH : INPUT_WIDTH,
    localparam int W = 2 * M + 2
) (
    input logic i_enable,
    input logic [INPUT_WIDTH-1:0] i_x,
    input logic [ACCUMULATOR_WIDTH-1:0] i_accumulator,
    input logic [COEFFICIENT_WIDTH-1:0] i_coefficient,
    input logic i_nearest,
    output logic [ACCUMULATOR_WIDTH-1:0] o_accumulator,
    output logic o_inexact,
    output logic o_saturated
);
    wire [2*M-1:0] product;
    wire signed [W-1:0] rounded;
    wire round_up_carry;
    wire signed [W-1:0] sum_value = rounded +
        (i_enable ? W'($signed(i_coefficient)) : W'(0)) + W'(round_up_carry);
    localparam logic signed [W-1:0] MAXIMUM = (W'(1) << (ACCUMULATOR_WIDTH - 1)) - 1'b1;
    localparam logic signed [W-1:0] MINIMUM = -(W'(1) << (ACCUMULATOR_WIDTH - 1));

    // The x operand has INPUT_WIDTH significant bits, so the exact signed product
    // fits in ACCUMULATOR_WIDTH + INPUT_WIDTH bits. Operands are isolated when idle.
    wire [ACCUMULATOR_WIDTH-1:0] isolated_accumulator;
    wire [INPUT_WIDTH-1:0] isolated_x;

    operand_isolation #(.WIDTH(ACCUMULATOR_WIDTH)) u_isolate_accumulator (
        .i_data(i_accumulator),
        .i_isolate(!i_enable),
        .o_data(isolated_accumulator)
    );

    operand_isolation #(.WIDTH(INPUT_WIDTH)) u_isolate_x (
        .i_data(i_x),
        .i_isolate(!i_enable),
        .o_data(isolated_x)
    );

    wire signed [SIGNIFICANT_WIDTH+INPUT_WIDTH-1:0] significant_product =
        $signed(isolated_accumulator[SIGNIFICANT_WIDTH-1:0]) * $signed(isolated_x);
    wire signed [ACCUMULATOR_WIDTH+INPUT_WIDTH-1:0] narrow_product =
        (ACCUMULATOR_WIDTH + INPUT_WIDTH)'(significant_product);
    assign product = (2 * M)'(narrow_product);

    // Same function as polynomial_unit_round with a fixed shift of FRACTION_WIDTH.
    wire signed [W-1:0] wide_product = W'($signed(product));
    wire signed [W-1:0] floor_value = wide_product >>> FRACTION_WIDTH;
    wire round_up;
    if (FRACTION_WIDTH == 0) begin : g_no_round
        assign round_up = 1'b0;
        assign o_inexact = 1'b0;
    end else begin : g_round
        wire [FRACTION_WIDTH-1:0] remainder_value = wide_product[FRACTION_WIDTH-1:0];
        localparam logic [FRACTION_WIDTH-1:0] HALF = FRACTION_WIDTH'(1) << (FRACTION_WIDTH - 1);
        assign o_inexact = remainder_value != '0;
        assign round_up = i_nearest ?
            (remainder_value > HALF || (remainder_value == HALF && floor_value[0])) :
            (wide_product[W-1] && remainder_value != '0);
    end
    assign rounded = floor_value;
    assign round_up_carry = round_up;


    assign o_saturated = i_enable && (sum_value > MAXIMUM || sum_value < MINIMUM);
    assign o_accumulator = sum_value > MAXIMUM ? ACCUMULATOR_WIDTH'(MAXIMUM) :
        sum_value < MINIMUM ? ACCUMULATOR_WIDTH'(MINIMUM) :
        ACCUMULATOR_WIDTH'(sum_value);
endmodule
