`timescale 1ns / 1ps
`default_nettype none

module bct_body #(
    parameter FU_PROFILE = 1,
    // Explicit enables override the legacy profile without coupling peer FUs.
    parameter ENABLE_ALU = 1,
    parameter ENABLE_MULTIPLIER = FU_PROFILE >= 1,
    parameter ENABLE_MAC = FU_PROFILE == 2,
    parameter MULTIPLY_OPERAND_WIDTH = 16,
    parameter ALU_LATENCY = 1,
    parameter MULTIPLY_LATENCY = 1,
    parameter MAC_LATENCY = 1,
    parameter RF_DEPTH = 8,
    parameter RF_READ_PORTS = 2,
    parameter RF_WRITE_PORTS = 1,
    parameter PREDICATE_DEPTH = 2,
    parameter IMMEDIATE_COUNT = 1,
    parameter ACCUMULATOR_COUNT = 1,
    parameter BYPASS_PROFILE = 1,
    parameter REGISTER_BYPASS = 0,
    parameter SYNC_PROFILE = 1,
    parameter RDU_TOTAL_DELAY_ENTRIES = 8,
    parameter logic [63:0] RDU_ALLOCATION = 64'd0,
    parameter INPUT_FIFO_DEPTH = 2,
    parameter RESULT_QUEUE_DEPTH = 2,
    parameter SUPPORT_SPATIAL_TEMPORAL = 1,
    parameter SUPPORT_PREDICATED_TOKEN = 1,
    parameter SUPPORT_SATURATION = 1,
    parameter SUPPORT_MINMAX = 1,
    // Optional scalar extension FU (fu 3): bit 0 adds bit manipulation, bit 1
    // adds fused operations; ABS and NEG are present whenever the FU exists.
    parameter EXTENSION_PROFILE = 0,
    // Bit f enables context format f (bct_pkg::bct_format_t); bit 0 is native.
    parameter SUPPORTED_FORMATS = 1,
    parameter EXTENDED_COUNTERS = 0,
    parameter SUPPORT_PERFORMANCE_COUNTERS = 1,
    parameter logic [19:0] ALU_OPCODE_MASK = 20'hfffff,
    // Performance counter cut: how many counters exist (counter n counts event n)
    // and how wide each one is. 32 counters of 32 bits by default.
    parameter PERFORMANCE_COUNTER_COUNT = 32,
    parameter PERFORMANCE_COUNTER_WIDTH = 32,
    parameter REQUIRE_CANONICAL_NARROW = 1,
    parameter RF_PROTECTION = 0,
    parameter RF_ORGANIZATION = 0,
    parameter RF_BANKS = 2,
    parameter CONTROL_PROTECTION = 0,
    parameter ASYNC_RESET = 0,
    parameter DATA_WIDTH = 32,
    parameter DATA_METADATA_WIDTH = 32,
    parameter DATA_INPUT_PORTS = 4,
    parameter DATA_OUTPUT_PORTS = 4,
    parameter CONTEXT_DEPTH = 4,
    parameter CONFIG_DATA_WIDTH = 64,
    // Default: the smallest word count that holds the context image of this geometry.
    parameter CONFIG_WORD_COUNT = bct_pkg::context_words(DATA_WIDTH, DATA_INPUT_PORTS,
        DATA_OUTPUT_PORTS, CONTEXT_DEPTH, RF_DEPTH, PREDICATE_DEPTH, IMMEDIATE_COUNT,
        ACCUMULATOR_COUNT, RDU_TOTAL_DELAY_ENTRIES, REGISTER_BYPASS, SUPPORTED_FORMATS,
        CONFIG_DATA_WIDTH),
    parameter CONTEXT_VERSION_WIDTH = 16,
    parameter PREDICATE_METADATA_WIDTH = 16,
    parameter OWNER_ID_WIDTH = 16,
    parameter KERNEL_ID_WIDTH = 16,
    parameter CONTEXT_STORE_WIDTH = 0,
    // Operand source cut (prototype): which source classes operands a and b may read.
    // Bit 0 data inputs, bit 1 register file read port a, bit 2 register file read
    // port b, bit 3 immediates, bit 4 the constants zero and one. 5'h1f keeps every
    // source. A context that names a removed source is illegal, and the hardware
    // path for it is not built.
    parameter logic [4:0] OPERAND_A_SOURCES = 5'h1f,
    parameter logic [4:0] OPERAND_B_SOURCES = 5'h1f,
    localparam int D = DATA_WIDTH,
    localparam int NI = DATA_INPUT_PORTS,
    localparam int NO = DATA_OUTPUT_PORTS,
    localparam int M = DATA_METADATA_WIDTH,
    localparam int C = CONTEXT_DEPTH,
    localparam int CI = C > 1 ? $clog2(C) : 1,
    localparam int V = CONTEXT_VERSION_WIDTH,
    localparam int W = CONFIG_DATA_WIDTH,
    localparam int N = CONFIG_WORD_COUNT,
    localparam int IM = W * N,
    localparam int PM = PREDICATE_METADATA_WIDTH,
    localparam int P = 1,
    localparam int PI = 1,
    localparam int PO = 1,
    localparam int EI = 1,
    localparam int EO = 1,
    localparam int E = 32,
    localparam int ER = 8,
    localparam int S = 8,
    localparam int RA = RF_DEPTH > 1 ? $clog2(RF_DEPTH) : 1,
    localparam int PA = PREDICATE_DEPTH > 1 ? $clog2(PREDICATE_DEPTH) : 1,
    localparam int AC = ACCUMULATOR_COUNT > 0 ? ACCUMULATOR_COUNT : 1,
    localparam int AA = AC > 1 ? $clog2(AC) : 1,
    localparam int DW = RDU_TOTAL_DELAY_ENTRIES > 0 ? $clog2(RDU_TOTAL_DELAY_ENTRIES + 1) : 1,
    localparam int NS = NI + 2 + IMMEDIATE_COUNT + 2 + AC + 3,
    localparam int SW = $clog2(NS)
) (
    input logic i_clk,
    input logic i_rstb,
    input logic i_clock_enable,
    input logic [3:0] i_execution_state,
    input logic [OWNER_ID_WIDTH-1:0] i_owner,
    input logic [KERNEL_ID_WIDTH-1:0] i_kernel,
    input logic i_isolate,
    input logic i_monitor_enable,
    input logic [2:0] i_power_state,
    input logic [5:0] i_counter_index,
    output wire [31:0] o_counter_data,
    output wire o_advance_valid,
    input logic i_advance_ready,
    output wire [CI-1:0] o_advance_context,
    input logic [CI-1:0] o_body_context_id,
    input logic [V-1:0] o_body_context_version,
    input logic [IM-1:0] o_body_context_image,
    input logic [N-1:0] o_body_context_word_valid,
    input logic o_body_context_active,
    input logic o_body_validate_valid,
    output wire i_body_validate_ready,
    input logic [CI-1:0] o_body_validate_context_id,
    input logic [V-1:0] o_body_validate_context_version,
    input logic [IM-1:0] o_body_validate_context_image,
    input logic [N-1:0] o_body_validate_word_valid,
    output wire i_body_validate_result_valid,
    input logic o_body_validate_result_ready,
    output wire [CI-1:0] i_body_validate_context_id,
    output wire [V-1:0] i_body_validate_context_version,
    output wire i_body_validate_legal,
    output wire [ER-1:0] i_body_validate_error_code,
    input logic o_body_start,
    input logic o_body_suspend_request,
    input logic o_body_resume,
    input logic o_body_drain_request,
    input logic o_body_flush,
    input logic [NI-1:0] o_body_data_in_valid,
    output wire [NI-1:0] i_body_data_in_ready,
    input logic [NI*D-1:0] o_body_data_in_payload,
    input logic [NI*M-1:0] o_body_data_in_metadata,
    input logic [PI-1:0] o_body_predicate_in_valid,
    output wire [PI-1:0] i_body_predicate_in_ready,
    input logic [PI*P-1:0] o_body_predicate_in_payload,
    input logic [PI*PM-1:0] o_body_predicate_in_metadata,
    input logic [EI-1:0] o_body_event_in_valid,
    output wire [EI-1:0] i_body_event_in_ready,
    input logic [E*EI-1:0] o_body_event_in_payload,
    output wire [NO-1:0] i_body_data_out_valid,
    input logic [NO-1:0] o_body_data_out_ready,
    output wire [NO*D-1:0] i_body_data_out_payload,
    output wire [NO*M-1:0] i_body_data_out_metadata,
    output wire [PO-1:0] i_body_predicate_out_valid,
    input logic [PO-1:0] o_body_predicate_out_ready,
    output wire [PO*P-1:0] i_body_predicate_out_payload,
    output wire [PO*PM-1:0] i_body_predicate_out_metadata,
    output wire [EO-1:0] i_body_event_out_valid,
    input logic [EO-1:0] o_body_event_out_ready,
    output wire [E*EO-1:0] i_body_event_out_payload,
    output wire i_body_busy,
    output wire i_body_idle,
    output wire i_body_safe_point,
    output wire i_body_drain_done,
    output wire i_body_completed,
    output wire [S-1:0] i_body_stall_reasons,
    output wire i_body_error,
    output wire i_body_fatal_error,
    output wire [ER-1:0] i_body_error_code,
    output wire i_body_wakeup_required
);
    // Width-dependent context fields stay local to this parameterized module.
    typedef struct packed {
        logic monitor;
        logic [D*IMMEDIATE_COUNT-1:0] immediates;
        logic [NI*DW-1:0] delays;
        logic invalidate_bypass;
        logic [AC-1:0] invalidate_accumulator;
        logic [AC-1:0] clear_accumulator;
        logic [AC-1:0] required_accumulator;
        logic [PREDICATE_DEPTH-1:0] invalidate_predicate;
        logic [PREDICATE_DEPTH-1:0] required_predicate;
        logic [RF_DEPTH-1:0] invalidate_rf;
        logic [RF_DEPTH-1:0] required_rf;
        logic terminal;
        logic [CI-1:0] next_context;
        logic [1:0] advance_mode;
        logic [15:0] iterations;
        logic trap_overflow;
        logic select_condition;
        logic [2:0] flag_select;
        logic false_token;
        logic predicate_invert;
        logic [PA-1:0] predicate_read;
        logic [1:0] predicate_mode;
        logic write_bypass;
        logic [AA-1:0] accumulator_write;
        logic write_accumulator;
        logic predicate_output;
        logic [PA-1:0] predicate_write;
        logic write_predicate;
        logic [RA-1:0] rf_write;
        logic write_rf;
        logic [NO-1:0] output_mask;
        logic [RA-1:0] rf_read_b;
        logic [RA-1:0] rf_read_a;
        logic [SW-1:0] source_c;
        logic [SW-1:0] source_b;
        logic [SW-1:0] source_a;
        logic saturate;
        logic signed_b;
        logic signed_a;
        logic [4:0] opcode;
        logic [1:0] fu;
        logic [7:0] schema;
    } context_t;

    localparam int RF0 = NI;
    localparam int IMM0 = RF0 + 2;
    localparam int ZERO = IMM0 + IMMEDIATE_COUNT;
    localparam int ONE = ZERO + 1;
    localparam int ACC0 = ONE + 1;
    localparam int BYPASS = ACC0 + AC;
    localparam int PREVIOUS = BYPASS + 1;
    localparam int PREDICATE = PREVIOUS + 1;
    localparam int CW = $bits(context_t);
    // The optional three-bit format field sits directly above the released
    // context, so profiles with only the native format keep their image ABI and
    // released native contexts (with zero high bits) still decode as native.
    localparam bit FORMATS = SUPPORTED_FORMATS != 1;
    localparam int CWF = CW + (FORMATS ? 3 : 0);
    // Spec 8.9.3: REGISTER_BYPASS 2 adds one context bit above the format field
    // that selects the registered (1) or combinational (0) bypass path.
    localparam bit BYPASS_SELECT = REGISTER_BYPASS == 2;
    localparam int CWB = CWF + (BYPASS_SELECT ? 1 : 0);
    if (CONTEXT_STORE_WIDTH != 0 && CONTEXT_STORE_WIDTH != CWB) begin : g_store_width_mismatch
        initial $fatal(1, "bct_body: CONTEXT_STORE_WIDTH does not match the context image");
    end
    // Prototype A1: size the result pipeline from the latencies of the enabled FUs only.
    // The scalar extension FU runs with the ALU latency.
    localparam int LA = ENABLE_ALU || EXTENSION_PROFILE != 0 ? ALU_LATENCY : 0;
    localparam int LMU = ENABLE_MULTIPLIER ? MULTIPLY_LATENCY : 0;
    localparam int LMA = ENABLE_MAC ? MAC_LATENCY : 0;
    localparam int L = (LA > LMU ? (LA > LMA ? LA : LMA) : (LMU > LMA ? LMU : LMA)) +
        (REGISTER_BYPASS != 0 ? 1 : 0);
    localparam int PIPE = L > 0 ? L : 1;
    localparam int RF_STRIPES = (D + 255) / 256;
    localparam int RF_LAST = D - (RF_STRIPES - 1) * 256;
    localparam int RC = RF_PROTECTION == 2 ? (RF_STRIPES - 1) * 266 +
        RF_LAST + ecc_pkg::hamming_bits(RF_LAST) + 1 : D + RF_PROTECTION;

    // Spec 8.10.1: explicit per-operand allocation, or the equal split.
    function automatic int capacity(input int channel);
        return RDU_ALLOCATION != 64'd0 ? int'(64'(RDU_ALLOCATION >> (8 * channel)) & 64'd255) :
            RDU_TOTAL_DELAY_ENTRIES / NI + int'(channel < RDU_TOTAL_DELAY_ENTRIES % NI);
    endfunction

    function automatic logic [NI*DW-1:0] allocation;
        logic [NI*DW-1:0] value;
        value = '0;
        for (int p = 0; p < NI; p++) value[p*DW+:DW] = RDU_ALLOCATION != 64'd0 ?
                DW'(64'(RDU_ALLOCATION >> (8 * p)) & 64'd255) :
                DW'(RDU_TOTAL_DELAY_ENTRIES / NI + int'(p < RDU_TOTAL_DELAY_ENTRIES % NI));
        return value;
    endfunction

    function automatic bit class_allowed(input int source, input int operand);
        logic [4:0] mask;
        mask = operand == 0 ? OPERAND_A_SOURCES : operand == 1 ? OPERAND_B_SOURCES : 5'h1f;
        if (source < RF0) return mask[0];
        if (source == RF0) return mask[1];
        if (source < IMM0) return mask[2];
        if (source < ZERO) return mask[3];
        if (source < ACC0) return mask[4];
        return 1'b1;
    endfunction

    function automatic bit edge_legal(input int source, input int operand);
        if (source >= NS) return 1'b0;
        if (!class_allowed(source, operand)) return 1'b0;
        if (operand == 2 && ENABLE_MAC == 0 && EXTENSION_PROFILE == 0) return source == ZERO;
        if (source >= ACC0 && source < BYPASS) return ENABLE_MAC == 1;
        if (source == PREDICATE) return BYPASS_PROFILE == 2;
        if (source == BYPASS || source == PREVIOUS)
            return BYPASS_PROFILE != 0 || ENABLE_MAC == 1;
        return 1'b1;
    endfunction

    function automatic logic [3*NS-1:0] graph;
        logic [3*NS-1:0] value;
        logic [4:0] mask;
        int k;

        for (int d = 0; d < 3; d++) begin
            for (int s = 0; s < NS; s++) begin
                value[d*NS+s] = 1'b1;

                if (s >= ACC0 && s < BYPASS) value[d*NS+s] = ENABLE_MAC == 1;
                if (s == PREDICATE) value[d*NS+s] = BYPASS_PROFILE == 2;
                if (s == BYPASS || s == PREVIOUS)
                    value[d*NS+s] = BYPASS_PROFILE != 0 || ENABLE_MAC == 1;
                if (d == 2 && ENABLE_MAC == 0 && EXTENSION_PROFILE == 0)
                    value[d*NS+s] = s == ZERO;
                mask = d == 0 ? OPERAND_A_SOURCES : OPERAND_B_SOURCES;
                k = s < RF0 ? 0 : s == RF0 ? 1 : s < IMM0 ? 2 : s < ZERO ? 3 : 4;
                if (d < 2 && s < ACC0 && !mask[k]) value[d*NS+s] = 1'b0;
            end
        end
        return value;
    endfunction

    if (CWB > IM) begin : g_invalid_layout
        bct_context_image_must_fit invalid_layout ();
    end

    context_t ctx;
    assign ctx = o_body_context_image[CW-1:0];
    wire [NI*DW-1:0] delays = ctx.delays;
    wire [D*IMMEDIATE_COUNT-1:0] immediates = ctx.immediates;
    wire [NO-1:0] outputs = ctx.output_mask;
    wire [RF_DEPTH-1:0] required_rf = ctx.required_rf;
    wire [RF_DEPTH-1:0] invalid_rf = ctx.invalidate_rf;
    wire [PREDICATE_DEPTH-1:0] required_predicate = ctx.required_predicate;
    wire [PREDICATE_DEPTH-1:0] invalid_predicate = ctx.invalidate_predicate;
    wire [AC-1:0] required_accumulator = ctx.required_accumulator;
    wire [AC-1:0] invalid_accumulator = ctx.invalidate_accumulator;
    wire [AC-1:0] clear_accumulator = ctx.clear_accumulator;
    wire [AC-1:0] accumulator_type_signed;
    wire [AC-1:0] accumulator_type_saturate;
    wire [AC-1:0] accumulator_valid;

    // Extension opcode classes mirror scalar_extension_pkg without importing it,
    // so profiles without the extension FU keep their released source closure.
    function automatic bit extension_legal(input logic [4:0] opcode);
        case (opcode)
            5'd0, 5'd1: return 1'b1;
            5'd2, 5'd3: return EXTENSION_PROFILE[0];
            5'd4, 5'd5: return EXTENSION_PROFILE[0];
            5'd6, 5'd7, 5'd8, 5'd9, 5'd10, 5'd11: return EXTENSION_PROFILE[1];
            default: return 1'b0;
        endcase
    endfunction

    function automatic bit extension_saturable(input logic [4:0] opcode);
        return opcode == 5'd0 || opcode == 5'd1 || opcode == 5'd9 || opcode == 5'd10;
    endfunction

    function automatic bit extension_uses_b(input logic [4:0] opcode);
        return opcode >= 5'd5 && opcode <= 5'd11;
    endfunction

    function automatic bit extension_uses_c(input logic [4:0] opcode);
        return opcode >= 5'd4 && opcode <= 5'd10;
    endfunction

    // Same operand-to-read-port rule as rf_read_enable below.
    function automatic bit reads_rf(input context_t c, input int index);
        return c.source_a == index || c.source_b == index ||
            ((c.fu == 2 || (c.fu == 3 && extension_uses_c(c.opcode))) && c.source_c == index);
    endfunction

    function automatic logic [2:0] format_of(input logic [IM-1:0] image);
        return FORMATS ? 3'(image >> CW) : 3'd0;
    endfunction

    // Precision in bits of the integer subword formats INT8, INT16 and INT32.
    function automatic int subword_bits(input logic [2:0] format);
        return format == 3'd1 ? 8 : format == 3'd2 ? 16 : 32;
    endfunction

    // Datatype legality (spec 6.5.2): the tile supports the format, and the
    // selected FU implements it. INTk multiply/MAC needs k <= the multiplier
    // operand width; packed INT4 is a dot product on multiply/MAC with common
    // signedness; FP16/BF16 are unsigned-encoded multiplications.
    function automatic bit format_legal(input context_t c, input logic [2:0] format);
        if (format > 3'd6 || ((SUPPORTED_FORMATS >> format) & 1) == 0) return 1'b0;
        case (format)
            3'd0: return 1'b1;
            3'd1, 3'd2, 3'd3:
                return c.fu == 0 || c.fu == 3 || subword_bits(format) <= MULTIPLY_OPERAND_WIDTH;
            3'd4: return (c.fu == 1 || c.fu == 2) && c.signed_a == c.signed_b;
            default: return c.fu == 1 && !c.signed_a && !c.signed_b;
        endcase
    endfunction

    function automatic bit legal_context(input logic [IM-1:0] image);
        context_t c;
        logic [NI*DW-1:0] ds;
        logic [AC-1:0] live_accumulator;
        logic [AC-1:0] cleared_accumulator;
        c = image[CW-1:0];
        ds = c.delays;
        live_accumulator = c.required_accumulator;
        cleared_accumulator = c.clear_accumulator;

        if (c.fu == 2 && c.source_c >= ACC0 && c.source_c < BYPASS)
            live_accumulator = live_accumulator | (AC'(1) << (c.source_c - ACC0));

        legal_context = ((^image === 1'b0 || ^image === 1'b1)) && (image >> CWB) == 0 &&
            c.schema == 1 && format_legal(c, format_of(image)) &&
            (c.fu == 3 ? EXTENSION_PROFILE != 0 && extension_legal(c.opcode) :
                c.fu <= 2 && (c.fu != 0 || ENABLE_ALU) && (c.fu != 1 || ENABLE_MULTIPLIER)) &&
            c.opcode <= 19 && c.flag_select <= 6 &&
            (c.fu == 0 || c.fu == 3 || c.opcode == 0) &&
            (c.fu != 2 || ENABLE_MAC == 1) &&
            (!c.saturate || (SUPPORT_SATURATION == 1 &&
                (c.fu == 2 || (c.fu == 0 && c.opcode < 2) ||
                    (c.fu == 3 && extension_saturable(c.opcode))))) &&
            (c.fu != 0 || c.opcode < 18 || SUPPORT_MINMAX == 1) &&
            (c.fu != 0 || c.opcode > 19 || ALU_OPCODE_MASK[c.opcode]) &&
            edge_legal(c.source_a, 0) && edge_legal(c.source_b, 1) &&
            edge_legal(c.source_c, 2) &&
            c.rf_read_a < RF_DEPTH && c.rf_read_b < RF_DEPTH &&
            // A banked RF serves one entry per bank and cycle (spec 8.4.2).
            !(RF_ORGANIZATION == 1 && reads_rf(c, RF0) && reads_rf(c, RF0 + 1) &&
                c.rf_read_a != c.rf_read_b &&
                32'(c.rf_read_a) % RF_BANKS == 32'(c.rf_read_b) % RF_BANKS) &&
            (!c.write_rf || c.rf_write < RF_DEPTH) &&
            c.predicate_read < PREDICATE_DEPTH &&
            (!c.write_predicate || c.predicate_write < PREDICATE_DEPTH) &&
            (!c.write_accumulator || (ENABLE_MAC == 1 && c.accumulator_write < AC)) &&
            (!c.false_token || (SUPPORT_PREDICATED_TOKEN == 1 && (|c.output_mask))) &&
            ((c.required_rf & c.invalidate_rf) == 0) &&
            ((c.required_predicate & c.invalidate_predicate) == 0) &&
            ((c.required_accumulator & c.invalidate_accumulator) == 0) &&
            ((c.clear_accumulator & c.invalidate_accumulator) == 0) &&
            (ENABLE_MAC == 1 || c.clear_accumulator == 0) &&
            (ENABLE_MAC == 1 || c.required_accumulator == 0) &&
            (!c.write_bypass || BYPASS_PROFILE != 0 || ENABLE_MAC == 1) &&
            (!c.terminal || c.advance_mode == 0) &&
            (c.advance_mode == 0 || (SUPPORT_SPATIAL_TEMPORAL == 1 &&
                c.next_context < C && (c.iterations != 0 || c.advance_mode != 1))) &&
            !(BYPASS_PROFILE == 0 && c.fu == 0 && (c.opcode == 16 || c.opcode == 17) &&
                (c.source_a == RF0 || c.source_a == RF0 + 1) && (|c.output_mask));

        for (int a = 0; a < AC; a++) begin
            if (c.fu == 2 && live_accumulator[a] && accumulator_valid[a] &&
                !cleared_accumulator[a] &&
                (accumulator_type_signed[a] != (c.signed_a || c.signed_b) ||
                accumulator_type_saturate[a] != c.saturate)) legal_context = 1'b0;
        end

        for (int p = 0; p < NI; p++) begin
            if (SYNC_PROFILE == 1) begin
                if (ds[p*DW+:DW] > capacity(p)) legal_context = 1'b0;
            end else if (ds[p*DW+:DW] != 0) legal_context = 1'b0;
        end
    endfunction

    typedef struct packed {
        logic valid;
        logic [CI-1:0] context_id;
        logic [V-1:0] version;
        logic legal;
    } validation_t;

    validation_t validation;
    validation_t validation_next;
    wire validation_bad;
    wire validation_corrected;
    assign i_body_validate_ready = !validation.valid || o_body_validate_result_ready;

    always @* begin
        validation_next = validation;

        if (validation.valid && o_body_validate_result_ready) validation_next.valid = 1'b0;
        if (o_body_validate_valid && i_body_validate_ready) begin
            validation_next.valid = 1'b1;
            validation_next.context_id = o_body_validate_context_id;
            validation_next.version = o_body_validate_context_version;
            validation_next.legal = legal_context(o_body_validate_context_image);
        end
    end

    tile_shell_state #(
        .WIDTH($bits(validation_t)), .PROTECTION(CONTROL_PROTECTION)
    ) u_validation (
        .i_clk(i_clk),
        .i_rstb((i_rstb !== 1'b0) &&!o_body_flush),
        .i_enable(validation_next != validation),
        .i_data(validation_next),
        .o_data(validation),
        .o_bad(validation_bad),
        .o_corrected(validation_corrected)
    );

    assign i_body_validate_result_valid = validation.valid &&!validation_bad;
    assign i_body_validate_context_id = validation.context_id;
    assign i_body_validate_context_version = validation.version;
    assign i_body_validate_legal = validation.legal;
    assign i_body_validate_error_code = validation.legal ? 0 : bct_pkg::BCT_ERR_CONTEXT;

    typedef struct packed {
        logic seen;
        logic [CI-1:0] context_id;
        logic [V-1:0] version;
        logic started;
        logic completed;
        logic advance;
        logic [15:0] issued;
        logic [15:0] committed;
        logic [RF_DEPTH-1:0] rf_valid;
        logic [ER-1:0] error;
        logic fatal;
    } control_t;

    control_t control;
    control_t control_next;
    wire control_bad;
    wire control_corrected;
    logic [NI-1:0] required_inputs;
    wire integrity_bad;
    wire corrected;
    wire hazard;
    wire count_available;
    wire context_change = o_body_context_active &&!control_bad &&
        i_power_state != tile_shell_pkg::POWER_OFF && (!control.seen ||
        control.context_id != o_body_context_id || control.version != o_body_context_version);
    // Private state is reset by functional clears (flush, context change, power off)
    // that are decoded combinationally. Driving an asynchronous reset with them
    // lets a zero-time glitch clear the state while the synchronous witnesses
    // keep it, which trips integrity_bad. Those clears stay synchronous. Only
    // blocks reset by i_rstb follow ASYNC_RESET. Same fix as vct_body.sv.
    localparam bit CLEAR_ASYNC_RESET = 1'b0;
    wire reset_known = i_rstb === 1'b0 || i_rstb === 1'b1;
    wire private_reset = i_rstb !== 1'b0 && i_execution_state != 0;
    wire clear_private = !private_reset || (o_body_flush &&!i_isolate) ||
        i_power_state == tile_shell_pkg::POWER_OFF;
    wire transport_reset = private_reset &&!o_body_flush &&!context_change;
    wire [RF_DEPTH-1:0] rf_valid = control.rf_valid;
    wire running = ((i_execution_state >= 3 && i_execution_state <= 7) ||
        ((i_execution_state == 8 || i_execution_state == 10) && (|required_inputs))) &&
            control.started &&!control.completed &&
        !control.advance && o_body_context_active &&!context_change &&
        !i_isolate && reset_known &&!o_body_flush &&
        control.error == 0 &&!integrity_bad &&!corrected;

    // Context-qualified storage. Only validity/control reset; RF payload does not.
    wire [RF_READ_PORTS*RC-1:0] rf_codes;
    wire [2*D-1:0] rf_reads;
    wire [1:0] rf_bad;
    wire [1:0] rf_corrected;
    wire [1:0] rf_read_enable;
    // Synchronous-read RF (organization 3): port data is one cycle behind a
    // changed address or enable; the operand is not ready while settling.
    wire [RF_READ_PORTS-1:0] rf_port_settling;
    wire [1:0] rf_settling = RF_ORGANIZATION == 3 ? 2'(rf_port_settling) : 2'b00;
    wire [RC-1:0] rf_write_code;
    wire [D-1:0] commit_data;
    wire commit;
    wire commit_local;
    wire [RA-1:0] commit_rf;
    wire commit_rf_enable;

    register_file #(
        .DATA_WIDTH(RC),
        .DEPTH(RF_DEPTH),
        .NUM_READ_PORTS(RF_READ_PORTS),
        .NUM_WRITE_PORTS(RF_WRITE_PORTS),
        .ORGANIZATION(RF_ORGANIZATION),
        .NUM_BANKS(RF_BANKS)
    ) u_rf (
        .i_clk(i_clk),
        .i_read_enable(RF_READ_PORTS'(rf_read_enable)),
        .i_read_address((RF_READ_PORTS * RA)'({ctx.rf_read_b, ctx.rf_read_a})),
        .o_read_data(rf_codes),
        .o_read_conflict(rf_port_settling),
        .i_write_enable(RF_WRITE_PORTS'(commit_rf_enable)),
        .i_write_address((RF_WRITE_PORTS * RA)'(commit_rf)),
        .i_write_data((RF_WRITE_PORTS * RC)'(rf_write_code))
    );

    tile_shell_codec #(.WIDTH(D), .PROTECTION(RF_PROTECTION)) u_rf_write_codec (
        .i_data(commit_data),
        .o_code(rf_write_code),
        .i_code({RC{1'b0}}),
        .o_data(),
        .o_corrected(),
        .o_bad()
    );

    for (genvar r = 0; r < 2; r++) begin : g_rf_read
        tile_shell_codec #(.WIDTH(D), .PROTECTION(RF_PROTECTION)) u_codec (
            .i_data({D{1'b0}}),
            .o_code(),
            .i_code(rf_codes[r*RC+:RC]),
            .o_data(rf_reads[r*D+:D]),
            .o_corrected(rf_corrected[r]),
            .o_bad(rf_bad[r])
        );
    end

    // The released predicate unit owns predicate writes and readback. Protected
    // witnesses detect corruption in both the data and its independently valid bit.
    wire [PREDICATE_DEPTH-1:0] predicate_data;
    wire [PREDICATE_DEPTH-1:0] predicate_valid;
    wire [PREDICATE_DEPTH-1:0] predicate_bad;
    wire [PREDICATE_DEPTH-1:0] predicate_corrected;
    wire commit_predicate_enable;
    wire [PA-1:0] commit_predicate;
    wire commit_predicate_data;

    for (genvar p = 0; p < PREDICATE_DEPTH; p++) begin : g_predicate
        wire clear_entry = clear_private || (context_change && invalid_predicate[p]);
        wire write_entry = commit_predicate_enable && commit_predicate == p;
        wire raw_data;
        wire raw_valid;
        wire [1:0] protected_value;
        wire bad;

        predicate_unit #(.PRED_DEPTH(1), .NUM_LANES(1), .ASYNC_RESET(CLEAR_ASYNC_RESET)) u_predicate (
            .i_clk(i_clk),
            .i_rstb(!clear_entry),
            .i_clock_enable(1'b1),
            .i_valid(1'b1),
            .i_opcode(write_entry ? predicate_unit_pkg::PRED_LOAD :
                predicate_unit_pkg::PRED_PASS_A),
            .i_lane_mask(1'b1),
            .i_source_a_addr(1'b0),
            .i_source_b_addr(1'b0),
            .i_destination_addr(1'b0),
            .i_predicate_input(commit_predicate_data),
            .i_write_enable(write_entry),
            .o_result(raw_data),
            .o_result_valid(raw_valid),
            .o_valid(),
            .o_any(),
            .o_all(),
            .o_updated_mask(),
            .o_invalidated(),
            .o_illegal_operation()
        );

        tile_shell_state #(.WIDTH(2), .PROTECTION(CONTROL_PROTECTION)) u_witness (
            .i_clk(i_clk),
            .i_rstb(!clear_entry),
            .i_enable(write_entry),
            .i_data({1'b1, commit_predicate_data}),
            .o_data(protected_value),
            .o_bad(bad),
            .o_corrected(predicate_corrected[p])
        );

        assign predicate_data[p] = protected_value[0];
        assign predicate_valid[p] = protected_value[1];
        assign predicate_bad[p] = bad || (raw_valid !== protected_value[1]) ||
            (protected_value[1] && raw_data !== protected_value[0]);
    end

    wire [AC*D-1:0] accumulator_data;
    wire [AC-1:0] accumulator_bad;
    wire [AC-1:0] accumulator_corrected;
    wire commit_accumulator_enable;
    wire [AA-1:0] commit_accumulator;

    if (ENABLE_MAC == 1) begin : g_accumulators
        for (genvar a = 0; a < AC; a++) begin : g_entry
            wire clear_entry = clear_private || (context_change && invalid_accumulator[a]);
            wire initialize_entry = context_change && clear_accumulator[a];
            wire write_entry = initialize_entry ||
                (commit_accumulator_enable && commit_accumulator == a);
            wire [D-1:0] raw_data;
            wire raw_valid;
            wire [D+2:0] witness;
            wire raw_signed;
            wire bad;

            accumulator #(.ACC_WIDTH(D), .ASYNC_RESET(CLEAR_ASYNC_RESET)) u_accumulator (
                .i_clk(i_clk),
                .i_rstb(!clear_entry),
                .i_clock_enable(write_entry),
                .i_valid(write_entry),
                .i_command(initialize_entry ? accumulator_pkg::ACC_CLEAR :
                    accumulator_pkg::ACC_LOAD),
                .i_lane_mask(1'b1),
                .i_data(commit_data),
                .i_signed(ctx.signed_a || ctx.signed_b),
                .i_saturate(1'b0),
                .o_data(raw_data),
                .o_state_valid(raw_valid),
                .o_valid(),
                .o_illegal_operation(),
                .o_updated_mask(),
                .o_state_signed(raw_signed),
                .o_carry(),
                .o_borrow(),
                .o_overflow(),
                .o_saturated(),
                .o_zero(),
                .o_negative()
            );

            tile_shell_state #(.WIDTH(D + 3), .PROTECTION(RF_PROTECTION)) u_witness (
                .i_clk(i_clk),
                .i_rstb(!clear_entry),
                .i_enable(write_entry),
                .i_data({ctx.saturate, ctx.signed_a || ctx.signed_b,
                    1'b1, initialize_entry ? {D{1'b0}} : commit_data}),
                .o_data(witness),
                .o_bad(bad),
                .o_corrected(accumulator_corrected[a])
            );
            assign accumulator_data[a*D+:D] = witness[D-1:0];
            assign accumulator_valid[a] = witness[D];
            assign accumulator_type_signed[a] = witness[D+1];
            assign accumulator_type_saturate[a] = witness[D+2];
            assign accumulator_bad[a] = bad || (raw_valid !== witness[D]) ||
                (witness[D] && (raw_data !== witness[D-1:0] || raw_signed !== witness[D+1]));
        end
    end else begin : g_no_accumulator
        assign accumulator_data = '0;
        assign accumulator_valid = '0;
        assign accumulator_type_signed = '0;
        assign accumulator_type_saturate = '0;
        assign accumulator_bad = '0;
        assign accumulator_corrected = '0;
    end

    wire [D:0] bypass_state;
    wire [D:0] previous_state;
    wire bypass_bad;
    wire previous_bad;
    wire bypass_corrected;
    wire previous_corrected;
    wire commit_bypass_enable;

    tile_shell_state #(.WIDTH(D + 1), .PROTECTION(CONTROL_PROTECTION)) u_bypass (
        .i_clk(i_clk),
        .i_rstb(!clear_private &&!(context_change && ctx.invalidate_bypass)),
        .i_enable(commit_bypass_enable),
        .i_data({1'b1, commit_data}),
        .o_data(bypass_state),
        .o_bad(bypass_bad),
        .o_corrected(bypass_corrected)
    );

    tile_shell_state #(.WIDTH(D + 1), .PROTECTION(CONTROL_PROTECTION)) u_previous (
        .i_clk(i_clk),
        .i_rstb(!clear_private &&!(context_change && ctx.invalidate_bypass)),
        .i_enable(commit_local),
        .i_data({1'b1, commit_data}),
        .o_data(previous_state),
        .o_bad(previous_bad),
        .o_corrected(previous_corrected)
    );

    // Synchronizers keep metadata with payload. No associative matching is used.
    wire use_b = ctx.fu == 3 ? extension_uses_b(ctx.opcode) : ctx.fu != 0 ||
        (ctx.opcode != 5 && ctx.opcode != 16 && (ctx.opcode != 15 ||!ctx.select_condition));
    wire use_a = ctx.fu != 0 || (ctx.opcode != 17 &&
        (ctx.opcode != 15 || ctx.select_condition));
    wire use_c = ctx.fu == 2 || (ctx.fu == 3 && extension_uses_c(ctx.opcode));

    always @* begin
        required_inputs = '0;
        if (use_a && ctx.source_a < NI) required_inputs[ctx.source_a] = 1'b1;
        if (use_b && ctx.source_b < NI) required_inputs[ctx.source_b] = 1'b1;
        if (use_c && ctx.source_c < NI) required_inputs[ctx.source_c] = 1'b1;
    end

    wire [NI-1:0] synchronized_valid;
    wire [NI*(D+M)-1:0] synchronized_data;
    wire [NI-1:0] synchronized_ready;
    wire [NI-1:0] synchronizer_bad;
    wire [NI-1:0] synchronizer_corrected;
    wire synchronized_empty;
    wire advance;
    wire issue;

    if (SYNC_PROFILE == 2) begin : g_elastic
        wire [NI-1:0] empty;

        for (genvar p = 0; p < NI; p++) begin : g_input
            wire [31:0] occupancy;

            tile_shell_queue #(
                .WIDTH(D + M),
                .DEPTH(INPUT_FIFO_DEPTH),
                .PROTECTION(CONTROL_PROTECTION)
            ) u_fifo (
                .i_clk(i_clk),
                .i_rstb(transport_reset),
                .i_flush(o_body_flush),
                .i_admit(running && required_inputs[p]),
                .i_valid(o_body_data_in_valid[p]),
                .o_ready(i_body_data_in_ready[p]),
                .i_data({o_body_data_in_metadata[p*M+:M], o_body_data_in_payload[p*D+:D]}),
                .i_deliver(1'b1),
                .o_valid(synchronized_valid[p]),
                .i_ready(synchronized_ready[p]),
                .o_data(synchronized_data[p*(D+M)+:(D+M)]),
                .o_count(occupancy),

                .o_bad(synchronizer_bad[p]),
                .o_corrected(synchronizer_corrected[p])
            );

            assign empty[p] = occupancy == 0;
        end

        assign synchronized_empty = &empty;
    end else if (SYNC_PROFILE == 1) begin : g_rdu
        wire [NI*(D+M)-1:0] input_data;
        wire [NI-1:0] empty;
        wire [NI-1:0] errors;
        wire [NI-1:0] rdu_integrity;
        wire [NI-1:0] rdu_input_valid;

        for (genvar p = 0; p < NI; p++) begin : g_input
            assign input_data[p*(D+M)+:(D+M)] =
                {o_body_data_in_metadata[p*M+:M], o_body_data_in_payload[p*D+:D]};
            assign rdu_input_valid[p] = o_body_data_in_valid[p] && required_inputs[p] &&
                (delays[p*DW+:DW] == 0 || i_body_data_in_ready[p]);
            assign i_body_data_in_ready[p] = running && required_inputs[p] &&
                (delays[p*DW+:DW] == 0 ? issue : advance);
        end

        rdu #(
            .DATA_WIDTH(D + M),
            .NUM_CHANNELS(NI),
            .TOTAL_DELAY_ENTRIES(RDU_TOTAL_DELAY_ENTRIES),
            .CHANNEL_CAPACITY(allocation()),
            .ASYNC_RESET(CLEAR_ASYNC_RESET)
        ) u_rdu (
            .i_clk(i_clk),
            .i_rstb(transport_reset),
            .i_advance(advance),
            .i_channel_enable(required_inputs),
            .i_delay(delays),
            .i_input_data(input_data),
            .i_input_valid(rdu_input_valid),
            .i_flush({NI{o_body_flush}}),
            .o_output_data(synchronized_data),
            .o_output_valid(synchronized_valid),
            .o_output_transfer(),
            .o_channel_empty(empty),
            .o_all_empty(synchronized_empty),
            .o_config_error(errors),
            .o_integrity_error(rdu_integrity)
        );

        assign synchronizer_bad = errors | rdu_integrity;
        assign synchronizer_corrected = '0;
    end else begin : g_aligned
        for (genvar p = 0; p < NI; p++) begin : g_input
            assign synchronized_data[p*(D+M)+:(D+M)] =
                {o_body_data_in_metadata[p*M+:M], o_body_data_in_payload[p*D+:D]};
            assign i_body_data_in_ready[p] = synchronized_ready[p] && running;
        end

        assign synchronized_valid = o_body_data_in_valid;
        assign synchronized_empty = 1'b1;
        assign synchronizer_bad = '0;
        assign synchronizer_corrected = '0;
    end

    wire joined_valid;
    wire [NI-1:0] joined_ready;
    wire [NI*(D+M)-1:0] joined_data;

    stream_join #(.NUM_INPUTS(NI), .DATA_WIDTH(D + M), .HAS_REQUIRED_MASK(1)) u_join (
        .i_valid(synchronized_valid),
        .o_ready(joined_ready),
        .i_data(synchronized_data),
        .i_required(required_inputs),
        .o_valid(joined_valid),
        .i_ready(issue),
        .o_data(joined_data),
        .o_required()
    );

    assign synchronized_ready = joined_ready;

    logic [NS*D-1:0] source_data;
    logic [NS-1:0] source_valid;
    wire [3*D-1:0] operands;
    wire [2:0] operands_valid;
    wire [2:0] selection_error;
    wire [3*SW-1:0] select_bus = {ctx.source_c, ctx.source_b, ctx.source_a};
    wire predicate_available = ctx.predicate_mode != 1 || o_body_predicate_in_valid[0];
    wire predicate_local_available = ctx.predicate_mode != 2 || predicate_valid[ctx.predicate_read];
    wire predicate_value = (ctx.predicate_mode == 0 ? 1'b1 : ctx.predicate_mode == 1 ?
        o_body_predicate_in_payload[0] : ctx.predicate_mode == 2 ?
        predicate_data[ctx.predicate_read] : 1'b0) ^ ctx.predicate_invert;
    assign rf_read_enable[0] = private_reset && o_body_context_active && (ctx.source_a == RF0 ||
        ctx.source_b == RF0 ||
        (use_c && ctx.source_c == RF0)) && rf_valid[ctx.rf_read_a];
    assign rf_read_enable[1] = private_reset && o_body_context_active && (ctx.source_a == RF0 +
        1 || ctx.source_b == RF0 + 1 ||
        (use_c && ctx.source_c == RF0 + 1)) && rf_valid[ctx.rf_read_b];
    always @* begin
        source_data = '0;
        source_valid = '0;

        for (int p = 0; p < NI; p++) begin
            source_data[p*D+:D] = synchronized_data[p*(D+M)+:D];
            source_valid[p] = synchronized_valid[p] &&
                ((^synchronized_data[p*(D+M)+:D] === 1'b0 ||
                    ^synchronized_data[p*(D+M)+:D] === 1'b1));
        end

        source_data[RF0*D+:2*D] = rf_reads;
        source_valid[RF0] = rf_valid[ctx.rf_read_a] &&!rf_bad[0] &&!rf_settling[0];
        source_valid[RF0+1] = rf_valid[ctx.rf_read_b] &&!rf_bad[1] &&!rf_settling[1];

        for (int p = 0; p < IMMEDIATE_COUNT; p++) begin
            source_data[(IMM0+p)*D+:D] = immediates[p*D+:D];
            source_valid[IMM0+p] = 1'b1;
        end

        source_valid[ZERO] = 1'b1;
        source_valid[ONE] = 1'b1;
        source_data[ONE*D+:D] = D'(1);

        for (int a = 0; a < AC; a++) begin
            source_data[(ACC0+a)*D+:D] = accumulator_data[a*D+:D];
            source_valid[ACC0+a] = accumulator_valid[a];
        end

        source_data[BYPASS*D+:D] = bypass_state[D-1:0];
        source_valid[BYPASS] = bypass_state[D];
        source_data[PREVIOUS*D+:D] = previous_state[D-1:0];
        source_valid[PREVIOUS] = previous_state[D];
        source_data[PREDICATE*D+:D] = D'(predicate_data[ctx.predicate_read]);
        source_valid[PREDICATE] = predicate_valid[ctx.predicate_read];
    end

    bypass_network #(
        .DATA_WIDTH(D),
        .NUM_SOURCES(NS),
        .NUM_DESTINATIONS(3),
        .CONNECTIVITY_MASK(graph())
    ) u_sources (
        .i_clk(i_clk),
        .i_rstb(transport_reset),
        .i_source_data(source_data),
        .i_source_valid(source_valid),
        .i_destination_enable({use_c, use_b, use_a} & {3{running}}),
        .i_select(select_bus),
        .i_capture_enable(3'b000),
        .i_flush(o_body_flush),
        .o_destination_data(operands),
        .o_destination_valid(operands_valid),
        .o_selection_error(selection_error)
    );

    wire [D-1:0] a = operands[D-1:0];
    wire [D-1:0] b = operands[D+:D];
    wire [D-1:0] c = operands[2*D+:D];
    wire sources_ready = (!use_a || operands_valid[0]) &&
        (!use_b || operands_valid[1]) && (!use_c || operands_valid[2]) &&
        (!(|required_inputs) || joined_valid) && predicate_available && predicate_local_available;
    wire live_ins_ready = ((rf_valid & required_rf) == required_rf) &&
        ((predicate_valid & required_predicate) == required_predicate) &&
        ((accumulator_valid & required_accumulator) == required_accumulator);
    wire canonical_a = !ctx.signed_a ? (a >> MULTIPLY_OPERAND_WIDTH) == 0 :
        $signed(a) == $signed(D'($signed(a[MULTIPLY_OPERAND_WIDTH-1:0])));
    wire canonical_b = !ctx.signed_b ? (b >> MULTIPLY_OPERAND_WIDTH) == 0 :
        $signed(b) == $signed(D'($signed(b[MULTIPLY_OPERAND_WIDTH-1:0])));
    wire [2:0] format = format_of(o_body_context_image);
    // Explicit formats define their own operand interpretation (low bits), so the
    // native narrow-multiply canonical check applies only to the native format.
    wire canonical = format != 0 || ctx.fu == 0 || ctx.fu == 3 || REQUIRE_CANONICAL_NARROW == 0 ||
        (canonical_a && canonical_b);
    wire active_context_legal = legal_context(o_body_context_image);
    // Prototype F1: operand isolation without the late control terms. advance and the
    // clock enable now gate the ALU flags after the datapath instead of before it.
    wire fu_late = advance && i_clock_enable === 1'b1;
    wire fu_enable = running && active_context_legal &&!hazard && count_available &&
        sources_ready && live_ins_ready && canonical && predicate_value;
    // INTk with k < D runs on k-bit instances of the released scalar units, so
    // results, flags, shifts and saturation are exact at k bits and the upper
    // datapath slices stay isolated (spec 6.10.3). INTk with k == D is native.
    wire subword_unit = format >= 1 && format <= 3 && subword_bits(format) < D;

    function automatic logic [D-1:0] subword(input logic [D-1:0] value, input logic is_signed,
                                            input int bits);
        if (bits >= D) return value;
        return is_signed ? D'($signed(value << (D - bits)) >>> (D - bits)) :
            (value << (D - bits)) >> (D - bits);
    endfunction
    wire [D-1:0] alu_result;
    wire alu_predicate;
    wire alu_carry;
    wire alu_borrow;
    wire alu_overflow;
    wire alu_saturated;
    wire alu_zero;
    wire alu_negative;
    wire alu_illegal;

    if (ENABLE_ALU) begin : g_alu
        scalar_alu #(
            .DATA_WIDTH(D),
            .SUPPORT_SATURATION(SUPPORT_SATURATION),
            .SUPPORT_MINMAX(SUPPORT_MINMAX),
            .ALU_OPCODE_MASK(ALU_OPCODE_MASK)
        ) u_alu (
            .i_enable(fu_enable && ctx.fu == 0 && !subword_unit),
            .i_opcode(ctx.opcode),
            .i_operand_a(a),
            .i_operand_b(b),
            .i_predicate(ctx.select_condition),
            .i_signed(ctx.signed_a),
            .i_saturate(ctx.saturate),
            .o_result(alu_result),
            .o_predicate(alu_predicate),
            .o_carry(alu_carry),
            .o_borrow(alu_borrow),
            .o_overflow(alu_overflow),
            .o_saturated(alu_saturated),
            .o_zero(alu_zero),
            .o_negative(alu_negative),
            .o_illegal_operation(alu_illegal)
        );
    end else begin : g_no_alu
        assign alu_result = '0;
        assign alu_predicate = '0;
        assign alu_carry = '0;
        assign alu_borrow = '0;
        assign alu_overflow = '0;
        assign alu_saturated = '0;
        assign alu_zero = '0;
        assign alu_negative = '0;
        assign alu_illegal = '0;
    end

    wire [D-1:0] extension_result;
    wire extension_predicate;
    wire extension_carry;
    wire extension_borrow;
    wire extension_overflow;
    wire extension_saturated;
    wire extension_zero;
    wire extension_negative;
    wire extension_illegal;

    if (EXTENSION_PROFILE != 0) begin : g_extension
        scalar_extension #(
            .DATA_WIDTH(D),
            .SUPPORT_SATURATION(SUPPORT_SATURATION),
            .SUPPORT_BITMANIP(EXTENSION_PROFILE % 2),
            .SUPPORT_FUSED(EXTENSION_PROFILE / 2)
        ) u_extension (
            .i_enable(fu_enable && ctx.fu == 3 && !subword_unit),
            .i_opcode(ctx.opcode),
            .i_operand_a(a),
            .i_operand_b(b),
            .i_operand_c(c),
            .i_signed(ctx.signed_a),
            .i_saturate(ctx.saturate),
            .o_result(extension_result),
            .o_predicate(extension_predicate),
            .o_carry(extension_carry),
            .o_borrow(extension_borrow),
            .o_overflow(extension_overflow),
            .o_saturated(extension_saturated),
            .o_zero(extension_zero),
            .o_negative(extension_negative),
            .o_illegal_operation(extension_illegal)
        );
    end else begin : g_no_extension
        assign extension_result = '0;
        assign extension_predicate = 1'b0;
        assign extension_carry = 1'b0;
        assign extension_borrow = 1'b0;
        assign extension_overflow = 1'b0;
        assign extension_saturated = 1'b0;
        assign extension_zero = 1'b0;
        assign extension_negative = 1'b0;
        assign extension_illegal = 1'b0;
    end

    // INTk multiply/MAC operands are the low k bits, extended by signedness.
    wire [D-1:0] multiply_a = format >= 1 && format <= 3 ?
        subword(a, ctx.signed_a, subword_bits(format)) : a;
    wire [D-1:0] multiply_b = format >= 1 && format <= 3 ?
        subword(b, ctx.signed_b, subword_bits(format)) : b;
    wire [D-1:0] multiply_result;
    wire [D-1:0] mac_result;
    wire mac_overflow;
    wire mac_carry;
    wire mac_saturated;
    wire mac_zero;
    wire mac_negative;
    wire mac_illegal;

    if (ENABLE_MULTIPLIER || ENABLE_MAC) begin : g_multiply
        wire [2*MULTIPLY_OPERAND_WIDTH-1:0] product;
        wire product_signed;

        multiplier #(.OPERAND_WIDTH(MULTIPLY_OPERAND_WIDTH), .LATENCY(0)) u_multiplier (
            .i_clk(i_clk),
            .i_rstb(transport_reset),
            .i_clock_enable(1'b1),
            .i_valid((fu_enable && fu_late) && format < 4 &&
                (ctx.fu == 1 || (ctx.fu == 2 && ctx.signed_a != ctx.signed_b))),
            .i_operand_a(multiply_a[MULTIPLY_OPERAND_WIDTH-1:0]),
            .i_operand_b(multiply_b[MULTIPLY_OPERAND_WIDTH-1:0]),
            .i_signed_a(ctx.signed_a),
            .i_signed_b(ctx.signed_b),
            .o_product(product),
            .o_product_signed(product_signed),
            .o_valid(),
            .o_zero(),
            .o_negative()
        );

        assign multiply_result = product_signed ? D'($signed(product)) : D'(product);

        if (ENABLE_MAC == 1) begin : g_mac
            wire [D-1:0] same_result;
            wire same_overflow;
            wire same_carry;
            wire same_saturated;
            wire same_zero;
            wire same_negative;
            wire same_illegal;

            mac #(
                .OPERAND_WIDTH(MULTIPLY_OPERAND_WIDTH),
                .ACC_WIDTH(D),
                .LATENCY(0),
                .SUPPORT_SATURATION(SUPPORT_SATURATION)
            ) u_mac (
                .i_clk(i_clk),
                .i_rstb(transport_reset),
                .i_clock_enable(1'b1),
                .i_valid((fu_enable && fu_late) && format < 4 && ctx.fu == 2 && ctx.signed_a == ctx.signed_b),
                .i_operand_a(multiply_a[MULTIPLY_OPERAND_WIDTH-1:0]),
                .i_operand_b(multiply_b[MULTIPLY_OPERAND_WIDTH-1:0]),
                .i_accumulator(c),
                .i_signed(ctx.signed_a),
                .i_saturate(ctx.saturate),
                .o_result(same_result),
                .o_overflow(same_overflow),
                .o_carry(same_carry),
                .o_saturated(same_saturated),
                .o_zero(same_zero),
                .o_negative(same_negative),
                .o_illegal_operation(same_illegal),
                .o_valid()
            );

            wire [D-1:0] mixed_result;
            wire mixed_overflow;
            wire mixed_carry;
            wire mixed_saturated;
            wire mixed_zero;
            wire mixed_negative;
            wire mixed_illegal;

            // The released MAC has common signedness. Mixed operands compose
            // the exact multiplier with the same scalar final-add semantics.
            scalar_alu #(
                .DATA_WIDTH(D),
                .SUPPORT_SATURATION(SUPPORT_SATURATION)
            ) u_mixed_add (
                .i_enable((fu_enable && fu_late) && format < 4 && ctx.fu == 2 && ctx.signed_a != ctx.signed_b),
                .i_opcode(scalar_alu_pkg::ALU_ADD),
                .i_operand_a(multiply_result),
                .i_operand_b(c),
                .i_predicate(1'b1),
                .i_signed(1'b1),
                .i_saturate(ctx.saturate),
                .o_result(mixed_result),
                .o_overflow(mixed_overflow),
                .o_carry(mixed_carry),
                .o_saturated(mixed_saturated),
                .o_zero(mixed_zero),
                .o_negative(mixed_negative),
                .o_illegal_operation(mixed_illegal),
                .o_predicate(),
                .o_borrow()
            );

            assign mac_result = ctx.signed_a == ctx.signed_b ? same_result : mixed_result;
            assign mac_overflow = ctx.signed_a == ctx.signed_b ? same_overflow : mixed_overflow;
            assign mac_carry = ctx.signed_a == ctx.signed_b ? same_carry : mixed_carry;
            assign mac_saturated = ctx.signed_a == ctx.signed_b ? same_saturated : mixed_saturated;
            assign mac_zero = ctx.signed_a == ctx.signed_b ? same_zero : mixed_zero;
            assign mac_negative = ctx.signed_a == ctx.signed_b ? same_negative : mixed_negative;
            assign mac_illegal = ctx.signed_a == ctx.signed_b ? same_illegal : mixed_illegal;
        end else begin : g_no_mac
            assign mac_result = '0;
            assign mac_overflow = 1'b0;
            assign mac_carry = 1'b0;
            assign mac_saturated = 1'b0;
            assign mac_zero = 1'b0;
            assign mac_negative = 1'b0;
            assign mac_illegal = 1'b0;
        end
    end else begin : g_no_multiply
        assign multiply_result = '0;
        assign mac_result = '0;
        assign mac_overflow = 1'b0;
        assign mac_carry = 1'b0;
        assign mac_saturated = 1'b0;
        assign mac_zero = 1'b0;
        assign mac_negative = 1'b0;
        assign mac_illegal = 1'b0;
    end

    // Subword ALU/extension instances, one per enabled INTk narrower than D.
    logic [D-1:0] subword_result[4];
    logic [6:0] subword_flags[4];
    logic subword_illegal[4];

    for (genvar f = 0; f < 4; f++) begin : g_subword
        localparam int K = f == 1 ? 8 : f == 2 ? 16 : 32;

        if (f != 0 && ((SUPPORTED_FORMATS >> f) & 1) == 1 && K < D) begin : g_unit
            wire select = subword_unit && format == f;
            wire [K-1:0] alu_k_result;
            wire [6:0] alu_k_flags;
            wire alu_k_illegal;

            if (ENABLE_ALU) begin : g_alu
                scalar_alu #(
                    .DATA_WIDTH(K),
                    .SUPPORT_SATURATION(SUPPORT_SATURATION),
                    .SUPPORT_MINMAX(SUPPORT_MINMAX),
                    .ALU_OPCODE_MASK(ALU_OPCODE_MASK)
                ) u_alu (
                    .i_enable(fu_enable && ctx.fu == 0 && select),
                    .i_opcode(ctx.opcode),
                    .i_operand_a(a[K-1:0]),
                    .i_operand_b(b[K-1:0]),
                    .i_predicate(ctx.select_condition),
                    .i_signed(ctx.signed_a),
                    .i_saturate(ctx.saturate),
                    .o_result(alu_k_result),
                    .o_predicate(alu_k_flags[0]),
                    .o_zero(alu_k_flags[1]),
                    .o_negative(alu_k_flags[2]),
                    .o_carry(alu_k_flags[3]),
                    .o_borrow(alu_k_flags[4]),
                    .o_overflow(alu_k_flags[5]),
                    .o_saturated(alu_k_flags[6]),
                    .o_illegal_operation(alu_k_illegal)
                );
            end else begin : g_no_alu
                assign alu_k_result = '0;
                assign alu_k_flags = '0;
                assign alu_k_illegal = 1'b0;
            end

            wire [K-1:0] extension_k_result;
            wire [6:0] extension_k_flags;
            wire extension_k_illegal;

            if (EXTENSION_PROFILE != 0) begin : g_extension
                scalar_extension #(
                    .DATA_WIDTH(K),
                    .SUPPORT_SATURATION(SUPPORT_SATURATION),
                    .SUPPORT_BITMANIP(EXTENSION_PROFILE % 2),
                    .SUPPORT_FUSED(EXTENSION_PROFILE / 2)
                ) u_extension (
                    .i_enable(fu_enable && ctx.fu == 3 && select),
                    .i_opcode(ctx.opcode),
                    .i_operand_a(a[K-1:0]),
                    .i_operand_b(b[K-1:0]),
                    .i_operand_c(c[K-1:0]),
                    .i_signed(ctx.signed_a),
                    .i_saturate(ctx.saturate),
                    .o_result(extension_k_result),
                    .o_predicate(extension_k_flags[0]),
                    .o_zero(extension_k_flags[1]),
                    .o_negative(extension_k_flags[2]),
                    .o_carry(extension_k_flags[3]),
                    .o_borrow(extension_k_flags[4]),
                    .o_overflow(extension_k_flags[5]),
                    .o_saturated(extension_k_flags[6]),
                    .o_illegal_operation(extension_k_illegal)
                );
            end else begin : g_no_extension
                assign extension_k_result = '0;
                assign extension_k_flags = '0;
                assign extension_k_illegal = 1'b0;
            end

            wire [K-1:0] unit_result = ctx.fu == 3 ? extension_k_result : alu_k_result;
            assign subword_result[f] = subword(D'(unit_result), ctx.signed_a, K);
            assign subword_flags[f] = ctx.fu == 3 ? extension_k_flags : alu_k_flags;
            assign subword_illegal[f] = ctx.fu == 3 ? extension_k_illegal : alu_k_illegal;
        end else begin : g_absent
            assign subword_result[f] = '0;
            assign subword_flags[f] = '0;
            assign subword_illegal[f] = 1'b0;
        end
    end

    wire [D-1:0] selected_subword_result = subword_result[format[1:0]];
    wire [6:0] selected_subword_flags = subword_flags[format[1:0]];
    wire selected_subword_illegal = subword_illegal[format[1:0]];

    // Packed INT4 dot product over the D/4 nibbles of A and B (spec 5.1.2,
    // 7.3.2); multiply returns the sum and MAC adds it to operand C.
    localparam int NIBBLES = D / 4;
    wire [D-1:0] packed_result;
    wire [6:0] packed_flags;
    wire packed_illegal;

    if (((SUPPORTED_FORMATS >> 4) & 1) == 1 && (ENABLE_MULTIPLIER || ENABLE_MAC))
        begin : g_packed_int4
        wire packed_carry;
        wire packed_overflow;
        wire packed_saturated;
        wire packed_zero;
        wire packed_negative;

        dot_product #(
            .ELEMENT_WIDTH(4),
            .NUM_TERMS(NIBBLES),
            .ACC_WIDTH(D),
            .SUPPORT_ACCUMULATE(ENABLE_MAC ? 1 : 0),
            .SUPPORT_SATURATION(SUPPORT_SATURATION),
            .LATENCY(0),
            .ASYNC_RESET(ASYNC_RESET)
        ) u_packed (
            .i_clk(i_clk),
            .i_rstb(transport_reset),
            .i_clock_enable(1'b1),
            .i_valid(fu_enable && format == 4 && (ctx.fu == 1 || ctx.fu == 2)),
            .i_term_mask({NIBBLES{1'b1}}),
            .i_operand_a(a[4*NIBBLES-1:0]),
            .i_operand_b(b[4*NIBBLES-1:0]),
            .i_accumulate(ctx.fu == 2),
            .i_accumulator(c),
            .i_signed(ctx.signed_a),
            .i_saturate(ctx.saturate),
            .o_valid(),
            .o_result(packed_result),
            .o_active_count(),
            .o_carry(packed_carry),
            .o_overflow(packed_overflow),
            .o_saturated(packed_saturated),
            .o_zero(packed_zero),
            .o_negative(packed_negative),
            .o_illegal_operation(packed_illegal)
        );

        assign packed_flags = {packed_saturated, packed_overflow, 1'b0, packed_carry,
            packed_negative, packed_zero, 1'b0};
    end else begin : g_no_packed_int4
        assign packed_result = '0;
        assign packed_flags = '0;
        assign packed_illegal = 1'b0;
    end

    // IEEE FP16/BF16 multiplication on the low 16 operand bits. Flags map to
    // {invalid, overflow, underflow, inexact, negative, zero, NaN}.
    wire [15:0] fp16_result;
    wire [6:0] fp16_flags;
    wire [15:0] bf16_result;
    wire [6:0] bf16_flags;

    for (genvar f = 5; f <= 6; f++) begin : g_float
        localparam int FE = f == 5 ? 5 : 8;
        localparam int FF = f == 5 ? 10 : 7;
        wire [15:0] float_result;
        wire [6:0] float_flags;

        if (((SUPPORTED_FORMATS >> f) & 1) == 1 && ENABLE_MULTIPLIER) begin : g_unit
            fp_multiplier #(
                .EXP_WIDTH(FE),
                .MANTISSA_WIDTH(FF)
            ) u_multiplier (
                .i_enable(fu_enable && ctx.fu == 1 && format == f),
                .i_operand_a(a[15:0]),
                .i_operand_b(b[15:0]),
                .o_result(float_result),
                .o_nan(float_flags[0]),
                .o_zero(float_flags[1]),
                .o_negative(float_flags[2]),
                .o_inexact(float_flags[3]),
                .o_underflow(float_flags[4]),
                .o_overflow(float_flags[5]),
                .o_invalid(float_flags[6])
            );
        end else begin : g_absent
            assign float_result = '0;
            assign float_flags = '0;
        end
    end

    assign fp16_result = g_float[5].float_result;
    assign fp16_flags = g_float[5].float_flags;
    assign bf16_result = g_float[6].float_result;
    assign bf16_flags = g_float[6].float_flags;
    wire [D-1:0] float_data = format == 5 ? D'(fp16_result) : D'(bf16_result);
    wire [6:0] float_status = format == 5 ? fp16_flags : bf16_flags;

    typedef struct packed {
        logic [D-1:0] data;
        logic [M-1:0] metadata;
        logic predicate_value;
        logic false_predicate;
        logic [NO-1:0] output_mask;
        logic rf_write_enable;
        logic [RA-1:0] rf_write_address;
        logic predicate_write_enable;
        logic [PA-1:0] predicate_write_address;
        logic predicate_output;
        logic accumulator_write_enable;
        logic [AA-1:0] accumulator_write_address;
        logic bypass_write_enable;
        logic [CI-1:0] context_id;
        logic [V-1:0] version;
        logic [OWNER_ID_WIDTH-1:0] owner;
        logic [KERNEL_ID_WIDTH-1:0] kernel;
        logic [6:0] flags;
    } result_t;

    localparam int RW = $bits(result_t);
    result_t result;
    result_t head;
    wire [PIPE-1:0] pipeline_valid;
    wire [RW-1:0] pipeline_data[PIPE];
    wire [PIPE-1:0] pipeline_bad;
    wire [PIPE-1:0] pipeline_corrected;
    wire queue_ready;
    wire queue_valid;
    wire queue_empty;
    wire queue_bad;
    wire queue_corrected;
    wire [31:0] queue_count;
    assign queue_empty = queue_count == 0;
    wire pipeline_empty = !(|pipeline_valid);
    wire transport_empty = pipeline_empty && queue_empty && synchronized_empty;
    wire retiring = (i_execution_state >= 3 && i_execution_state <= 7) || i_execution_state == 8
        || i_execution_state == 10;
    assign advance = queue_ready && retiring && i_clock_enable === 1'b1 &&!i_isolate &&
        !o_body_flush &&!integrity_bad && control.error == 0;
    wire dependency = ctx.source_a >= RF0 && ctx.source_a < RF0 + 2 ||
        ctx.source_b >= RF0 && ctx.source_b < RF0 + 2 ||
        ctx.source_c >= RF0 && ctx.source_c < RF0 + 2 ||
        ctx.source_a >= ACC0 || ctx.source_b >= ACC0 || (use_c && ctx.source_c >= ACC0) ||
        ctx.predicate_mode == 2;
    assign hazard = dependency && (!pipeline_empty ||!queue_empty);
    assign count_available = ctx.iterations == 0 || control.issued < ctx.iterations;
    // Emission cut (ported from the cuts thread, 0002): the illegal-operation check
    // comes from a second ALU with a constant enable and zero operands, so it depends
    // on the context only. With F1 the datapath ALU enable no longer has advance, but
    // the legality check still must not depend on operand values or sources_ready.
    wire alu_context_illegal;

    scalar_alu #(
        .DATA_WIDTH(D),
        .SUPPORT_SATURATION(SUPPORT_SATURATION),
        .SUPPORT_MINMAX(SUPPORT_MINMAX),
        .ALU_OPCODE_MASK(ALU_OPCODE_MASK)
    ) u_alu_legality (
        .i_enable(1'b1),
        .i_opcode(ctx.opcode),
        .i_operand_a('0),
        .i_operand_b('0),
        .i_predicate(ctx.select_condition),
        .i_signed(ctx.signed_a),
        .i_saturate(ctx.saturate),
        .o_result(),
        .o_predicate(),
        .o_carry(),
        .o_borrow(),
        .o_overflow(),
        .o_saturated(),
        .o_zero(),
        .o_negative(),
        .o_illegal_operation(alu_context_illegal)
    );

    // The scalar extension FU follows the same rule. An INTk operation is legal exactly
    // when the same opcode is legal at full width, so one check serves every format.
    wire extension_context_illegal;

    if (EXTENSION_PROFILE != 0) begin : g_extension_legality
        scalar_extension #(
            .DATA_WIDTH(D),
            .SUPPORT_SATURATION(SUPPORT_SATURATION),
            .SUPPORT_BITMANIP(EXTENSION_PROFILE % 2),
            .SUPPORT_FUSED(EXTENSION_PROFILE / 2)
        ) u_extension_legality (
            .i_enable(1'b1),
            .i_opcode(ctx.opcode),
            .i_operand_a('0),
            .i_operand_b('0),
            .i_operand_c('0),
            .i_signed(ctx.signed_a),
            .i_saturate(ctx.saturate),
            .o_result(),
            .o_predicate(),
            .o_carry(),
            .o_borrow(),
            .o_overflow(),
            .o_saturated(),
            .o_zero(),
            .o_negative(),
            .o_illegal_operation(extension_context_illegal)
        );
    end else begin : g_no_extension_legality
        assign extension_context_illegal = 1'b0;
    end

    wire fu_illegal = (ctx.fu == 1 || ctx.fu == 2) && format == 4 ? packed_illegal :
        (ctx.fu == 0 && alu_context_illegal) || (ctx.fu == 2 && mac_illegal) ||
        (ctx.fu == 3 && extension_context_illegal);
    wire overflow = fu_late &&
        ((ctx.fu == 0 || ctx.fu == 3) && subword_unit ? selected_subword_flags[5] :
        ctx.fu == 2 && format == 4 ? packed_flags[5] : ctx.fu == 1 && format >= 5 ? float_status[5] :
        ctx.fu == 0 ? alu_overflow : ctx.fu == 2 ? mac_overflow :
        ctx.fu == 3 ? extension_overflow : 1'b0);
    wire trap = predicate_value && ctx.trap_overflow && overflow;
    // Emission cut (0002): issue no longer waits for canonical or the overflow trap of
    // the same cycle. A failing operation still issues, the check is recorded in
    // control.error on that edge and stops the next issue (imprecise trap).
    assign issue = running && active_context_legal && advance && sources_ready &&
        live_ins_ready &&
        !hazard && count_available &&
        !fu_illegal;
    assign i_body_predicate_in_ready[0] = issue && ctx.predicate_mode == 1;
    // Events are consumed only by the explicit event-driven transition mode.
    assign i_body_event_in_ready[0] = running && ctx.advance_mode == 3 && transport_empty;
    wire [6:0] alu_flags = {alu_saturated, alu_overflow, alu_borrow, alu_carry,
        alu_negative, alu_zero, alu_predicate};
    wire [6:0] mac_flags = {mac_saturated, mac_overflow, 1'b0, mac_carry,
        mac_negative, mac_zero, 1'b0};
    wire [6:0] extension_flags = {extension_saturated, extension_overflow, extension_borrow,
        extension_carry, extension_negative, extension_zero, extension_predicate};
    logic [M-1:0] issue_metadata;

    always @* begin
        issue_metadata = (M'(o_body_context_version) << CI) | M'(o_body_context_id);

        for (int p = NI - 1; p >= 0; p--) begin
            if (required_inputs[p]) issue_metadata = synchronized_data[p*(D+M)+D+:M];
        end

        // One body-owned bit records false-token status without changing shell identity.
        if (!predicate_value) issue_metadata = issue_metadata | (M'(1) << (CI + V));

        result = '0;
        result.data = !predicate_value ? '0 :
            (ctx.fu == 0 || ctx.fu == 3) && subword_unit ? selected_subword_result :
            (ctx.fu == 1 || ctx.fu == 2) && format == 4 ? packed_result :
            ctx.fu == 1 && format >= 5 ? float_data :
            ctx.fu == 0 ? alu_result : ctx.fu == 1 ? multiply_result :
            ctx.fu == 2 ? mac_result : extension_result;
        result.flags = (ctx.fu == 0 || ctx.fu == 3) && subword_unit ? selected_subword_flags :
            ctx.fu == 2 && format == 4 ? packed_flags :
            ctx.fu == 1 && format >= 5 ? float_status :
            ctx.fu == 0 ? alu_flags : ctx.fu == 2 ? mac_flags :
            ctx.fu == 3 ? extension_flags : {4'b0, result.data[D-1], result.data == 0, 1'b0};

        case (ctx.flag_select)
            0: result.predicate_value = result.flags[0];
            1: result.predicate_value = result.flags[1];
            2: result.predicate_value = result.flags[2];
            3: result.predicate_value = result.flags[3];
            4: result.predicate_value = result.flags[4];
            5: result.predicate_value = result.flags[5];
            6: result.predicate_value = result.flags[6];
            default: result.predicate_value = 1'b0;
        endcase

        result.false_predicate = !predicate_value;
        result.output_mask = predicate_value || ctx.false_token ? outputs : '0;
        result.metadata = issue_metadata;
        result.rf_write_enable = ctx.write_rf && predicate_value;
        result.rf_write_address = ctx.rf_write;
        result.predicate_write_enable = ctx.write_predicate && predicate_value;
        result.predicate_write_address = ctx.predicate_write;
        result.predicate_output = ctx.predicate_output && predicate_value;
        result.accumulator_write_enable = ctx.write_accumulator && predicate_value;
        result.accumulator_write_address = ctx.accumulator_write;
        result.bypass_write_enable = ctx.write_bypass && predicate_value;
        result.context_id = o_body_context_id;
        result.version = o_body_context_version;
        // Result cut (prototype): the per-result sequence number had no reader and is
        // gone. Owner and kernel travel with each result only in protected builds. The
        // shell changes them only at allocation, when no result is in flight, so the
        // per-result check is a fault detector and stays where control is protected.
        result.owner = CONTROL_PROTECTION != 0 ? i_owner : '0;
        result.kernel = CONTROL_PROTECTION != 0 ? i_kernel : '0;
    end

    wire [6:0] head_flags = head.flags;
    wire [NO-1:0] head_outputs = head.output_mask;
    wire ownership_ok = head.context_id == o_body_context_id &&
        head.version == o_body_context_version && (CONTROL_PROTECTION == 0 ||
        (head.owner == i_owner && head.kernel == i_kernel));
    wire destinations_ready = ((o_body_data_out_ready & head_outputs) == head_outputs) &&
        (!head.predicate_output || o_body_predicate_out_ready[0] === 1'b1);
    assign commit = queue_valid && active_context_legal && destinations_ready &&
        ownership_ok && retiring &&
        i_clock_enable === 1'b1 &&!i_isolate &&!o_body_flush &&!integrity_bad && control.error == 0;
    assign commit_local = commit &&!head.false_predicate;
    assign commit_data = head.data;
    assign commit_rf_enable = commit_local && head.rf_write_enable;
    assign commit_rf = head.rf_write_address;
    assign commit_predicate_enable = commit_local && head.predicate_write_enable;
    assign commit_predicate = head.predicate_write_address;
    assign commit_predicate_data = head.predicate_value;
    assign commit_accumulator_enable = commit_local && head.accumulator_write_enable;
    assign commit_accumulator = head.accumulator_write_address;
    assign commit_bypass_enable = commit_local && head.bypass_write_enable;

    // Admission into the shell's independently buffered outputs is one atomic
    // transaction. External consumers may subsequently retire each copy separately.
    for (genvar p = 0; p < NO; p++) begin : g_output
        assign i_body_data_out_valid[p] = commit && head_outputs[p];
        assign i_body_data_out_payload[p*D+:D] = i_body_data_out_valid[p] ? head.data : '0;
        assign i_body_data_out_metadata[p*M+:M] = queue_valid ? head.metadata : '0;
    end

    assign i_body_predicate_out_valid[0] = commit && head.predicate_output;
    assign i_body_predicate_out_payload[0] = i_body_predicate_out_valid[0] && head.predicate_value;
    assign i_body_predicate_out_metadata = queue_valid ? PM'(head.context_id) : '0;
    assign i_body_event_out_valid = '0;
    assign i_body_event_out_payload = '0;

    wire [31:0] selected_latency = ctx.fu == 0 || ctx.fu == 3 ? ALU_LATENCY :
        ctx.fu == 1 ? MULTIPLY_LATENCY : MAC_LATENCY;
    wire bypass_registered = BYPASS_SELECT ? o_body_context_image[CWB-1] === 1'b1 :
        REGISTER_BYPASS == 1;
    wire source_registered = bypass_registered &&
        (ctx.source_a == BYPASS || ctx.source_b == BYPASS || (use_c && ctx.source_c == BYPASS));
    wire [31:0] latency = selected_latency + int'(source_registered);

    for (genvar p = 0; p < PIPE; p++) begin : g_pipeline
        wire incoming_valid;

        if (p < PIPE - 1) begin : g_valid_next
            assign incoming_valid = (issue && latency == p + 1) || pipeline_valid[p+1];
        end else begin : g_valid_last
            assign incoming_valid = issue && latency == p + 1;
        end

        wire [RW-1:0] incoming_data;

        if (p < PIPE - 1) begin : g_next
            assign incoming_data = issue && latency == p + 1 ? result : pipeline_data[p+1];
        end else begin : g_last
            assign incoming_data = result;
        end

        // Prototype P1: the result record loads only when a valid result enters the stage.
        // The valid bit still follows advance. With protection the stage keeps one codeword.
        if (CONTROL_PROTECTION == 0) begin : g_split
            wire unused_bad_v, unused_corrected_v, unused_bad_d, unused_corrected_d;
            tile_shell_state #(.WIDTH(1), .PROTECTION(0)) u_valid (
                .i_clk(i_clk),
                .i_rstb(transport_reset),
                .i_enable(advance),
                .i_data(incoming_valid),
                .o_data(pipeline_valid[p]),
                .o_bad(unused_bad_v),
                .o_corrected(unused_corrected_v)
            );
            tile_shell_state #(.WIDTH(RW), .PROTECTION(0)) u_stage (
                .i_clk(i_clk),
                .i_rstb(transport_reset),
                .i_enable(advance && incoming_valid),
                .i_data(incoming_data),
                .o_data(pipeline_data[p]),
                .o_bad(unused_bad_d),
                .o_corrected(unused_corrected_d)
            );
            assign pipeline_bad[p] = 1'b0;
            assign pipeline_corrected[p] = 1'b0;
        end else begin : g_joint
        tile_shell_state #(.WIDTH(RW + 1), .PROTECTION(CONTROL_PROTECTION)) u_stage (
            .i_clk(i_clk),
            .i_rstb(transport_reset),
            .i_enable(advance),
            .i_data({incoming_valid, incoming_data}),
            .o_data({pipeline_valid[p], pipeline_data[p]}),
            .o_bad(pipeline_bad[p]),
            .o_corrected(pipeline_corrected[p])
        );
        end
    end

    // Result queue cut (prototype): the shell's output queue already gives the body a
    // registered ready, so the result queue keeps its configured depth and a
    // combinational ready instead of the extra entry of the ready cut.
    tile_shell_queue #(.WIDTH(RW), .DEPTH(RESULT_QUEUE_DEPTH),
        .PROTECTION(CONTROL_PROTECTION), .REGISTERED_READY(0)) u_results (
        .i_clk(i_clk),
        .i_rstb(transport_reset),
        .i_flush(o_body_flush),
        .i_admit(retiring && i_clock_enable === 1'b1 &&!i_isolate &&!integrity_bad),
        .i_valid((latency == 0 && issue) || (advance && pipeline_valid[0])),
        .o_ready(queue_ready),
        .i_data(latency == 0 && issue ? result : pipeline_data[0]),
        .i_deliver(1'b1),
        .o_valid(queue_valid),
        .i_ready(commit),
        .o_data(head),
        .o_count(queue_count),

        .o_bad(queue_bad),
        .o_corrected(queue_corrected)
    );

    assign integrity_bad = control_bad || validation_bad || bypass_bad || previous_bad ||
        (|predicate_bad) || (|accumulator_bad) || (|pipeline_bad) || queue_bad ||
        (|synchronizer_bad) || (|(rf_bad & rf_read_enable & ~rf_settling));
    assign corrected = control_corrected || validation_corrected || bypass_corrected ||
        previous_corrected || (|predicate_corrected) || (|accumulator_corrected) ||
        (|pipeline_corrected) || queue_corrected || (|synchronizer_corrected) ||
        (|(rf_corrected & rf_read_enable & ~rf_settling));
    wire runtime_source_error = issue &&!canonical;
    wire local_source_missing = running &&!hazard &&
        (!(|required_inputs) || joined_valid) && predicate_available &&
        (!predicate_local_available ||!live_ins_ready ||
        (use_a && ctx.source_a >= NI &&!operands_valid[0]) ||
        (use_b && ctx.source_b >= NI &&!operands_valid[1]) ||
        (use_c && ctx.source_c >= NI &&!operands_valid[2]));
    wire runtime_schedule_error = SYNC_PROFILE != 2 && local_source_missing;
    wire runtime_context_error = running &&!active_context_legal;
    wire runtime_trap = issue && trap;

    always @* begin
        control_next = control;

        if (context_change) begin
            control_next.seen = 1'b1;
            control_next.context_id = o_body_context_id;
            control_next.version = o_body_context_version;
            control_next.issued = '0;
            control_next.committed = '0;
            control_next.completed = 1'b0;
            control_next.advance = 1'b0;
            control_next.rf_valid = rf_valid & ~invalid_rf;
            control_next.started = (i_execution_state >= 3 && i_execution_state <= 7);
        end

        if (o_body_start || o_body_resume) control_next.started = 1'b1;

        if (issue) begin
            control_next.issued = control.issued + 1'b1;
        end

        if (commit) begin
            control_next.committed = control.committed + 1'b1;

            if (commit_rf_enable) control_next.rf_valid = rf_valid | (RF_DEPTH'(1) << commit_rf);

            if (ctx.iterations != 0 && control.committed + 1'b1 == ctx.iterations) begin
                if (ctx.advance_mode == 1) control_next.advance = 1'b1;
                else if (ctx.terminal) control_next.completed = 1'b1;
            end

            if (ctx.advance_mode == 2 &&!head.false_predicate && head.predicate_value)
                control_next.advance = 1'b1;
        end

        if (o_body_event_in_valid[0] && i_body_event_in_ready[0]) control_next.advance = 1'b1;

        if (o_advance_valid && i_advance_ready) begin
            control_next.advance = 1'b0;
            control_next.seen = 1'b0;
        end

        if (integrity_bad || (queue_valid &&!ownership_ok)) begin
            control_next.error = integrity_bad ? bct_pkg::BCT_ERR_INTEGRITY :
                bct_pkg::BCT_ERR_OWNERSHIP;
            control_next.fatal = 1'b1;
        end else if (runtime_context_error) control_next.error = bct_pkg::BCT_ERR_CONTEXT;
        else if (runtime_source_error) control_next.error = bct_pkg::BCT_ERR_CANONICAL;
        else if (runtime_schedule_error) control_next.error = bct_pkg::BCT_ERR_SOURCE;
        else if (runtime_trap) control_next.error = bct_pkg::BCT_ERR_OVERFLOW;

        if (clear_private) control_next = '0;
    end

    tile_shell_state #(.WIDTH($bits(control_t)), .PROTECTION(CONTROL_PROTECTION)) u_control (
        .i_clk(i_clk),
        .i_rstb(private_reset),
        .i_enable(reset_known && control_next != control),
        .i_data(control_next),
        .o_data(control),
        .o_bad(control_bad),
        .o_corrected(control_corrected)
    );

    assign o_advance_valid = control.advance && transport_empty &&!control.fatal;
    assign o_advance_context = ctx.next_context;
    assign i_body_completed = control.completed && transport_empty &&!control.fatal;
    assign i_body_safe_point = transport_empty &&!context_change;
    assign i_body_drain_done = transport_empty;
    assign i_body_idle = transport_empty;
    assign i_body_busy = !transport_empty;
    assign i_body_stall_reasons = {4'b0, running &&!sources_ready,
        1'b0, queue_valid &&!destinations_ready, running && (!sources_ready ||!live_ins_ready)};
    assign i_body_error = corrected || control.error != 0 ||
        runtime_context_error || runtime_schedule_error;

    // Register detected faults independently from the potentially corrupt record.
    // This also avoids feeding healthy-qualified shell readback into its own
    // asynchronous containment decision. Issue/commit already fail closed.
    wire fatal_latched;
    wire fault_bad;

    tile_shell_state #(.WIDTH(1), .PROTECTION(CONTROL_PROTECTION)) u_fault (
        .i_clk(i_clk),
        .i_rstb((i_rstb !== 1'b0) &&!clear_private),
        .i_enable(reset_known && (integrity_bad || (queue_valid &&!ownership_ok))),
        .i_data(1'b1),
        .o_data(fatal_latched),
        .o_bad(fault_bad),
        .o_corrected()
    );

    assign i_body_fatal_error = control.fatal || fatal_latched || fault_bad;
    assign i_body_error_code = corrected ? bct_pkg::BCT_ERR_CORRECTED : integrity_bad ?
        bct_pkg::BCT_ERR_INTEGRITY :
        runtime_context_error ? bct_pkg::BCT_ERR_CONTEXT :
        runtime_schedule_error ? bct_pkg::BCT_ERR_SOURCE : control.error;
    assign i_body_wakeup_required = !transport_empty || (o_body_context_active &&
        (o_body_validate_valid || (|o_body_data_in_valid) || (|o_body_predicate_in_valid)));
    // Counters observe real issue/commit edges; no counter controls execution.
    logic [32*8-1:0] event_increment;
    logic [32*5-1:0] event_select;

    always @* begin
        event_increment = '0;
        event_select = '0;

        for (int e = 0; e < 32; e++) event_select[e*5+:5] = 5'(e);

        event_increment[0*8+:8] = 8'(issue);
        event_increment[1*8+:8] = 8'(commit);
        // Scalar issues count the ALU and the optional extension FU together.
        event_increment[2*8+:8] = 8'(issue && (ctx.fu == 0 || ctx.fu == 3));
        event_increment[3*8+:8] = 8'(issue && ctx.fu == 1);
        event_increment[4*8+:8] = 8'(issue && ctx.fu == 2);
        event_increment[5*8+:8] = issue ? 8'($countones(rf_read_enable)) : 0;
        event_increment[6*8+:8] = 8'(commit_rf_enable);
        event_increment[7*8+:8] = 8'(running &&!live_ins_ready);
        event_increment[8*8+:8] = 8'(issue && ctx.predicate_mode != 0);
        event_increment[9*8+:8] = 8'(commit_predicate_enable);
        event_increment[10*8+:8] = 8'(issue &&!predicate_value &&!ctx.false_token);
        event_increment[11*8+:8] = 8'(issue &&!predicate_value && ctx.false_token);
        event_increment[12*8+:8] = 8'(issue && (ctx.source_a == BYPASS || ctx.source_b == BYPASS));
        event_increment[13*8+:8] = 8'(commit_bypass_enable);
        event_increment[14*8+:8] = 8'(SYNC_PROFILE == 1 && advance);
        event_increment[15*8+:8] = 8'(SYNC_PROFILE == 1 && running &&!sources_ready);
        event_increment[16*8+:8] = 8'(SYNC_PROFILE == 2 && running &&!joined_valid);
        event_increment[17*8+:8] = 8'(running &&!sources_ready);
        event_increment[18*8+:8] = 8'(queue_valid &&!destinations_ready);
        event_increment[19*8+:8] = 8'(context_change);
        event_increment[20*8+:8] = 8'(o_advance_valid && i_advance_ready);
        event_increment[21*8+:8] = 8'(issue && overflow);
        event_increment[22*8+:8] = 8'(issue && result.flags[6]);
        event_increment[23*8+:8] = 8'(runtime_source_error);
        event_increment[24*8+:8] = 8'(i_body_error || i_body_fatal_error);
        event_increment[25*8+:8] = 8'(i_body_idle);
        event_increment[26*8+:8] = 8'(i_clock_enable);
        event_increment[27*8+:8] = 8'(!i_clock_enable);
        event_increment[28*8+:8] = 8'($countones(o_body_data_in_valid & i_body_data_in_ready));
        event_increment[29*8+:8] = 8'($countones(i_body_data_out_valid & o_body_data_out_ready));
        event_increment[30*8+:8] = 8'(i_body_predicate_out_valid[0] &&
            o_body_predicate_out_ready[0]);
        event_increment[31*8+:8] = 8'(i_body_completed);
    end

    wire [31:0] base_counter_data;
    wire [31:0] extended_counter_data;
    assign o_counter_data = i_counter_index[5] ? extended_counter_data : base_counter_data;

    // Extended BCT counters (0xa0 + slot): compare, shift, select, extension and
    // min/max issues; issues per explicit format (INT8, INT16, INT32, INT4X,
    // FP16, BF16); precision-gated subword issues; FP invalid, overflow,
    // underflow and inexact results; add/sub and Boolean-logic issues.
    if (SUPPORT_PERFORMANCE_COUNTERS == 1 && EXTENDED_COUNTERS == 1) begin : g_extended_counters
        logic [32*8-1:0] extended_increment;
        logic [32*5-1:0] extended_select;
        wire alu_issue = issue && ctx.fu == 0;
        wire extension_issue = issue && ctx.fu == 3;
        wire float_issue = issue && ctx.fu == 1 && format >= 5;

        always @* begin
            extended_increment = '0;
            for (int n = 0; n < 32; n++) extended_select[n*5+:5] = 5'(n);
            extended_increment[0*8+:8] = 8'((alu_issue && ctx.opcode >= 9 && ctx.opcode <= 14) ||
                (extension_issue && (ctx.opcode == 6 || ctx.opcode == 7 || ctx.opcode == 9 ||
                ctx.opcode == 10)));
            extended_increment[1*8+:8] = 8'((alu_issue && ctx.opcode >= 6 && ctx.opcode <= 8) ||
                (extension_issue && (ctx.opcode == 8 || ctx.opcode == 11)));
            extended_increment[2*8+:8] = 8'((alu_issue && ctx.opcode == 15) ||
                (extension_issue && ctx.opcode == 7));
            extended_increment[3*8+:8] = 8'(extension_issue);
            extended_increment[4*8+:8] = 8'(alu_issue && ctx.opcode >= 18);
            for (int f = 1; f <= 6; f++)
                extended_increment[(4+f)*8+:8] = 8'(issue && format == f);
            extended_increment[11*8+:8] = 8'(issue && subword_unit);
            extended_increment[12*8+:8] = 8'(float_issue && float_status[6]);
            extended_increment[13*8+:8] = 8'(float_issue && float_status[5]);
            extended_increment[14*8+:8] = 8'(float_issue && float_status[4]);
            extended_increment[15*8+:8] = 8'(float_issue && float_status[3]);
            extended_increment[16*8+:8] = 8'(alu_issue && ctx.opcode <= 1);
            extended_increment[17*8+:8] = 8'(alu_issue && ctx.opcode >= 2 && ctx.opcode <= 5);
        end

        performance_counters #(
            .COUNTER_WIDTH(32),
            .NUM_COUNTERS(32),
            .NUM_EVENTS(32),
            .INCREMENT_WIDTH(8),
            .HAS_SNAPSHOT(0),
            .HAS_THRESHOLD(0),
            .ASYNC_RESET(CLEAR_ASYNC_RESET)
        ) u_extended (
            .i_clk(i_clk),
            .i_rstb(private_reset &&!clear_private),
            .i_global_enable(i_monitor_enable && ctx.monitor),
            .i_freeze(1'b0),
            .i_counter_enable(32'hffffffff),
            .i_clear(32'b0),
            .i_event_select(extended_select),
            .i_event_valid(32'hffffffff),
            .i_event_increment(extended_increment),
            .i_threshold_enable(32'b0),
            .i_threshold_value(1024'b0),
            .i_snapshot(1'b0),
            .i_read_enable(1'b1),
            .i_read_snapshot(1'b0),
            .i_read_index(i_counter_index[4:0]),
            .o_read_data(extended_counter_data),
            .o_read_overflow(),
            .o_read_valid(),
            .o_counter_overflow(),
            .o_threshold_event(),
            .o_config_error(),
            .o_snapshot_valid()
        );
    end else begin : g_no_extended_counters
        assign extended_counter_data = '0;
    end

    if (SUPPORT_PERFORMANCE_COUNTERS == 1) begin : g_performance_counters
        localparam int PCC = PERFORMANCE_COUNTER_COUNT;
        localparam int PCW = PERFORMANCE_COUNTER_WIDTH;
        localparam int PCA = PCC > 1 ? $clog2(PCC) : 1;
        if (PCC < 1 || PCC > 32 || PCW < 8 || PCW > 32) begin : g_counter_shape_invalid
            initial $fatal(1, "bct_body: PERFORMANCE_COUNTER_COUNT must be 1 to 32 and WIDTH 8 to 32");
        end
        wire [PCW-1:0] counter_value;
        logic [PCC*PCA-1:0] counter_select;
        always_comb for (int c = 0; c < PCC; c++) counter_select[c*PCA+:PCA] = PCA'(c);
        assign base_counter_data = 32'(counter_value);
        performance_counters #(
            .COUNTER_WIDTH(PCW),
            .NUM_COUNTERS(PCC),
            .NUM_EVENTS(PCC),
            .INCREMENT_WIDTH(8),
            .HAS_SNAPSHOT(0),
            .HAS_THRESHOLD(0),
            .ASYNC_RESET(CLEAR_ASYNC_RESET)
        ) u_counters (
            .i_clk(i_clk),
            .i_rstb(private_reset &&!clear_private),
            .i_global_enable(i_monitor_enable && ctx.monitor),
            .i_freeze(1'b0),
            .i_counter_enable({PCC{1'b1}}),
            .i_clear({PCC{1'b0}}),
            .i_event_select(counter_select),
            .i_event_valid({PCC{1'b1}}),
            .i_event_increment(event_increment[PCC*8-1:0]),
            .i_threshold_enable({PCC{1'b0}}),
            .i_threshold_value({(PCC*PCW){1'b0}}),
            .i_snapshot(1'b0),
            .i_read_enable(1'b1),
            .i_read_snapshot(1'b0),
            .i_read_index(PCA'({1'b0, i_counter_index[4:0]} < 6'(PCC) ? i_counter_index[4:0] : 5'd0)),
            .o_read_data(counter_value),
            .o_read_overflow(),
            .o_read_valid(),
            .o_counter_overflow(),
            .o_threshold_event(),
            .o_config_error(),
            .o_snapshot_valid()
        );
    end else begin : g_no_performance_counters
        assign base_counter_data = '0;
    end
endmodule
`default_nettype wire
