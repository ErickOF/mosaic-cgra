`timescale 1ns / 1ps
`default_nettype none

// Repository-local BCT v1 encodings. Scalar opcodes reuse scalar_alu_pkg.
package bct_pkg;
    typedef enum logic [1:0] {
        BCT_PROFILE_A = 2'd0,
        BCT_PROFILE_M = 2'd1,
        BCT_PROFILE_MAC = 2'd2
    } bct_profile_t;

    typedef enum logic [1:0] {
        BCT_FU_ALU = 2'd0,
        BCT_FU_MULTIPLY = 2'd1,
        BCT_FU_MAC = 2'd2,
        BCT_FU_EXTENSION = 2'd3
    } bct_fu_t;

    // Context datatype/precision modes (spec 5.1.2, 6.5, 7.3.2). INTk executes at k
    // bits and canonicalizes the result by signed_a; INT4X is a packed INT4 dot
    // product for multiply/MAC; FP16/BF16 are IEEE multiplications.
    typedef enum logic [2:0] {
        BCT_FORMAT_NATIVE = 3'd0,
        BCT_FORMAT_INT8 = 3'd1,
        BCT_FORMAT_INT16 = 3'd2,
        BCT_FORMAT_INT32 = 3'd3,
        BCT_FORMAT_INT4X = 3'd4,
        BCT_FORMAT_FP16 = 3'd5,
        BCT_FORMAT_BF16 = 3'd6
    } bct_format_t;

    typedef enum logic [1:0] {
        BCT_BYPASS_MINIMAL = 2'd0,
        BCT_BYPASS_BALANCED = 2'd1,
        BCT_BYPASS_FLEXIBLE = 2'd2
    } bct_bypass_t;

    typedef enum logic [1:0] {
        BCT_SYNC_NONE = 2'd0,
        BCT_SYNC_RDU = 2'd1,
        BCT_SYNC_ELASTIC = 2'd2
    } bct_sync_t;

    typedef enum logic [1:0] {
        BCT_PRED_ALWAYS = 2'd0,
        BCT_PRED_EXTERNAL = 2'd1,
        BCT_PRED_LOCAL = 2'd2,
        BCT_PRED_NEVER = 2'd3
    } bct_predicate_t;

    typedef enum logic [7:0] {
        BCT_OK = 8'd0,
        BCT_ERR_CONTEXT = 8'd64,
        BCT_ERR_SOURCE = 8'd65,
        BCT_ERR_CANONICAL = 8'd66,
        BCT_ERR_SCHEDULE = 8'd67,
        BCT_ERR_INTEGRITY = 8'd68,
        BCT_ERR_OWNERSHIP = 8'd69,
        BCT_ERR_OVERFLOW = 8'd70,
        BCT_ERR_CORRECTED = 8'd71
    } bct_error_t;
    // Smallest number of CONFIG_DATA_WIDTH-bit configuration words that holds one
    // BCT context image: the packed context_t of bct_body plus the optional
    // format field (3 bits) and the per-context registered-bypass bit. The
    // BCT_GEOMETRY_VALID/context fit check in bct_body rejects a smaller value.
    function automatic int context_words(
        input int data_width, input int input_ports, input int output_ports,
        input int context_depth, input int rf_depth, input int predicate_depth,
        input int immediate_count, input int accumulator_count, input int rdu_entries,
        input int register_bypass, input int supported_formats, input int config_data_width);
        int ci, ra, pa, ac, aa, dw, ns, sw, bits;
        ci = context_depth > 1 ? $clog2(context_depth) : 1;
        ra = rf_depth > 1 ? $clog2(rf_depth) : 1;
        pa = predicate_depth > 1 ? $clog2(predicate_depth) : 1;
        ac = accumulator_count > 0 ? accumulator_count : 1;
        aa = ac > 1 ? $clog2(ac) : 1;
        dw = rdu_entries > 0 ? $clog2(rdu_entries + 1) : 1;
        ns = input_ports + 2 + immediate_count + 2 + ac + 3;
        sw = $clog2(ns);
        bits = 1 + data_width * immediate_count + input_ports * dw + 1 + 3 * ac +
            2 * predicate_depth + 2 * rf_depth + 1 + ci + 2 + 16 + 7 + pa + 2 + 1 + aa +
            1 + 1 + pa + 1 + ra + 1 + output_ports + 2 * ra + 3 * sw + 3 + 5 + 2 + 8 +
            (supported_formats != 1 ? 3 : 0) + (register_bypass == 2 ? 1 : 0);
        return (bits + config_data_width - 1) / config_data_width;
    endfunction
endpackage
`default_nettype wire
