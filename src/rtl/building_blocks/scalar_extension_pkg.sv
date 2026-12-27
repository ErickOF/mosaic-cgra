`timescale 1ns / 1ps

// Opcodes of the optional scalar extension FU. They form a separate opcode space
// from scalar_alu_pkg because the unit is selected by its own FU identifier.
package scalar_extension_pkg;
    typedef enum logic [4:0] {
        SEXT_ABS = 5'h00,
        SEXT_NEG = 5'h01,
        SEXT_CLZ = 5'h02,
        SEXT_POPCOUNT = 5'h03,
        SEXT_BIT_EXTRACT = 5'h04,
        SEXT_BIT_INSERT = 5'h05,
        SEXT_CLAMP = 5'h06,
        SEXT_SELECT_LT = 5'h07,
        SEXT_SHIFT_ADD = 5'h08,
        SEXT_ADD_LT = 5'h09,
        SEXT_ADD_NE = 5'h0a,
        SEXT_ROUND_SHIFT = 5'h0b
    } scalar_extension_opcode_e;

    localparam int SEXT_OPCODE_COUNT = 12;
endpackage
