`timescale 1ns / 1ps
`default_nettype none

// Integer vector tile; the common shell owns external protocols and power.
module vct #(
    parameter TILE_ID = 0,
    parameter TILE_ID_WIDTH = 16,
    parameter ARCH_VERSION_WIDTH = 16,
    parameter CAPABILITY_ID_WIDTH = 32,
    parameter DATA_METADATA_WIDTH = 64,
    parameter DATA_INPUT_PORTS = 2,
    parameter DATA_OUTPUT_PORTS = 2,
    parameter INPUT_BUFFER_DEPTH = 1,
    parameter OUTPUT_BUFFER_DEPTH = 1,
    parameter PREDICATE_METADATA_WIDTH = 16,
    parameter PREDICATE_INPUT_PORTS = 1,
    parameter PREDICATE_OUTPUT_PORTS = 1,
    parameter EVENT_WIDTH = 32,
    parameter EVENT_INPUT_PORTS = 1,
    parameter EVENT_OUTPUT_PORTS = 1,
    parameter CONTEXT_DEPTH = 4,
    parameter CONFIG_DATA_WIDTH = 64,
    parameter CONFIG_WORD_COUNT = 32,
    parameter CONTEXT_CHECKSUM_WIDTH = 32,
    parameter SUPPORT_CONTEXT_CHECKSUM = 1,
    parameter CONFIG_ASYNC = 0,
    parameter CONFIG_QUEUE_DEPTH = 4,
    parameter OWNER_ID_WIDTH = 16,
    parameter KERNEL_ID_WIDTH = 16,
    parameter CONTEXT_VERSION_WIDTH = 16,
    parameter RUNTIME_TAG_WIDTH = 8,
    parameter STALL_REASON_WIDTH = 8,
    parameter ERROR_CODE_WIDTH = 8,
    parameter TRACE_WIDTH = 64,
    parameter SUPPORT_TRACE = 0,
    parameter SUPPORT_PERFORMANCE_COUNTERS = 1,
    parameter SUPPORT_RETENTION = 0,
    parameter SUPPORT_POWER_OFF = 0,
    // 1 puts one clock gate at the root of the body clock (body_clock_root.sv). The body then
    // gets no clock while nothing in it can change. 0, the default, keeps the free clock.
    // It changes no result, no cycle and no capability identity.
    parameter ROOT_CLOCK_GATE = 0,
    parameter CONTEXT_PROTECTION = 0,
    parameter CONTROL_PROTECTION = 0,
    parameter ASYNC_RESET = 0,
    // Spec 8.15 shell options (0 disables): blocked-channel timeout in cycles
    // and the error-episode count that disables the tile.
    parameter CHANNEL_TIMEOUT_CYCLES = 0,
    parameter ERROR_DISABLE_THRESHOLD = 0,
    parameter NUM_LANES = 4,
    parameter ELEMENT_WIDTH = 8,
    parameter ACC_WIDTH = 32,
    parameter FU_PROFILE = 1,
    // Explicit enables override the legacy profile without coupling peer FUs.
    parameter ENABLE_LANE_ALU = 1,
    parameter ENABLE_REDUCTION = FU_PROFILE >= 1,
    parameter ENABLE_DOT_PRODUCT = FU_PROFILE == 2,
    parameter LANE_LATENCY = 1,
    parameter MUL_LATENCY = 1,
    parameter MAC_LATENCY = 1,
    parameter REDUCTION_LATENCY = 1,
    parameter DOT_LATENCY = 2,
    parameter VRF_DEPTH = 8,
    parameter VRF_READ_PORTS = 2,
    parameter VRF_WRITE_PORTS = 1,
    parameter WRITE_SLICE_WIDTH = 8,
    parameter PREDICATE_DEPTH = 4,
    parameter VECTOR_ACC_DEPTH = 2,
    parameter SCALAR_ACC_DEPTH = 2,
    parameter BYPASS_PROFILE = 1,
    parameter REGISTER_BYPASS = 0,
    parameter SYNC_PROFILE = 1,
    parameter RDU_TOTAL_DELAY_ENTRIES = 8,
    // Spec 8.10.1 per-operand RDU allocation: 8 bits per input channel (channel 0
    // in bits 7:0, at most 8 channels) that must add up to RDU_TOTAL_DELAY_ENTRIES.
    // Zero keeps the equal split.
    parameter logic [63:0] RDU_ALLOCATION = 64'd0,
    parameter INPUT_FIFO_DEPTH = 2,
    parameter RESULT_QUEUE_DEPTH = 2,
    parameter SUPPORT_SPATIAL_TEMPORAL = 1,
    parameter SUPPORT_MUL = 1,
    parameter SUPPORT_MAC = 1,
    parameter SUPPORT_SATURATION = 1,
    parameter SUPPORT_MINMAX = 1,
    parameter SUPPORT_BROADCAST = 1,
    parameter SUPPORT_LANE_SELECT = 1,
    parameter SUPPORT_PREDICATED_TOKEN = 1,
    parameter REQUIRE_CANONICAL_FORMAT = 1,
    // 1: metadata above the context prefix passes through unchanged instead of
    // carrying VCT lane fields (cluster common stream metadata, spec 9.2).
    parameter METADATA_PASSTHROUGH = 0,
    // Issue overlap (prototype), see vct_body.sv. 0 keeps the serialized issue.
    parameter OVERLAPPED_ISSUE = 1,
    // Register file mask cut (prototype, changes the context format), see vct_body.sv.
    parameter RF_MASK_PER_REGISTER = 0,
    parameter VRF_PROTECTION = 0,
    // Spec 6.5/6.10.3 precision modes: bit 0 native ELEMENT_WIDTH (required),
    // bit 1 half width, bit 2 quarter width. The default keeps the v1 context ABI.
    parameter SUPPORTED_PRECISIONS = 1,
    // Spec 7.4.2/7.4.4 optional operations as FU 6 (vector_extension): bit 0
    // extended reductions (SUMSQ, ARGMAX, ARGMIN, POPCOUNT), bit 1 rearrangement
    // (PREFIX, PERMUTE, COMPRESS, EXPAND, NARROW). 0 keeps the released profile.
    parameter VECTOR_EXTENSION_PROFILE = 0,
    // Spec 7.4.2/chapter 12 floating-point dot product on the dot FU: bit 0
    // FP16 (opcode 1), bit 1 BF16 (opcode 2), binary32 result. Needs 16-bit
    // elements, the dot product and a 32-bit accumulator. 0 keeps the profile.
    parameter SUPPORT_FP_DOT = 0,
    // Spec 12.14 requantization as FU 7 (vector_requant): accumulator lanes times
    // per-lane unsigned scales, rounded right shift by the opcode, zero point
    // added, saturated or wrapped to the element width. 0 keeps the profile.
    parameter SUPPORT_REQUANT = 0,
    // IEEE 754 binary32 vector operations (vector_fp32) as extension FU opcodes
    // 16 to 27: FADD, FSUB, FMUL, FMAC, FMIN, FMAX, FNEG, FABS, I2F, F2I and the
    // lane-order reductions FSUM and FDOT. Needs 32-bit elements and a 32-bit or
    // wider accumulator. 0 keeps the profile.
    parameter SUPPORT_FP32 = 0,
    // Complex lane elements ({imaginary, real} halves) on extension opcodes 9 to 15:
    // CADD, CSUB, CMUL, CMULC, CMAC, CABSQ and CCONJ, with the product shift in the
    // context immediate. Needs an even element width of at least 4 bits.
    parameter SUPPORT_COMPLEX = 0,
    // Microscaling dot products on DOT opcodes 3 to 8 (E4M3, E5M2, E3M2, E2M3, E2M1, INT8
    // elements in the low 8 bits of a lane, binary32 result in the accumulator). Needs the
    // dot product FU, ELEMENT_WIDTH >= 8 and ACC_WIDTH >= 32.
    parameter SUPPORT_MX = 0,
    localparam int DATA_WIDTH = (NUM_LANES >= 1 && NUM_LANES <= 8 &&
        ACC_WIDTH >= 1 && ACC_WIDTH <= 128) === 1'b1 ? NUM_LANES * ACC_WIDTH : 1,
    localparam int PREDICATE_WIDTH = (NUM_LANES >= 1 && NUM_LANES <= 8) ===
        1'b1 ? NUM_LANES : 1,
    localparam bit VCT_GEOMETRY_VALID =
        ((ENABLE_LANE_ALU === 0) || (ENABLE_LANE_ALU === 1)) &&
        ((ENABLE_REDUCTION === 0) || (ENABLE_REDUCTION === 1)) &&
        ((ENABLE_DOT_PRODUCT === 0) || (ENABLE_DOT_PRODUCT === 1)) &&

        ((CONFIG_WORD_COUNT >= 1 && CONFIG_WORD_COUNT <= 256) === 1'b1) &&
        ((CONFIG_DATA_WIDTH >= 8 && CONFIG_DATA_WIDTH <= 256) === 1'b1) &&
        ((DATA_METADATA_WIDTH >= 1 && DATA_METADATA_WIDTH <= 256) === 1'b1) &&
        ((PREDICATE_METADATA_WIDTH >= 1 && PREDICATE_METADATA_WIDTH <= 256) === 1'b1) &&
        ((TILE_ID_WIDTH >= 1 && TILE_ID_WIDTH <= 32) === 1'b1) &&
        ((ARCH_VERSION_WIDTH >= 1 && ARCH_VERSION_WIDTH <= 32) === 1'b1) &&
        ((CAPABILITY_ID_WIDTH >= 1 && CAPABILITY_ID_WIDTH <= 64) === 1'b1) &&
        ((OWNER_ID_WIDTH >= 1 && OWNER_ID_WIDTH <= 32) === 1'b1) &&
        ((KERNEL_ID_WIDTH >= 1 && KERNEL_ID_WIDTH <= 32) === 1'b1) &&
        ((CONTEXT_VERSION_WIDTH >= 1 && CONTEXT_VERSION_WIDTH <= 32) === 1'b1) &&
        ((RUNTIME_TAG_WIDTH >= 1 && RUNTIME_TAG_WIDTH <= 32) === 1'b1) &&
        ((TRACE_WIDTH >= 32 && TRACE_WIDTH <= 256) === 1'b1) &&
        ((NUM_LANES == 2 || NUM_LANES == 4 || NUM_LANES == 8) === 1'b1) &&
        ((ELEMENT_WIDTH == 4 || ELEMENT_WIDTH == 8 || ELEMENT_WIDTH == 16 ||
            (ELEMENT_WIDTH == 32 && SUPPORT_FP32 === 1)) === 1'b1) &&
        ((ACC_WIDTH >= 2 * ELEMENT_WIDTH && ACC_WIDTH <= 128) === 1'b1) &&
        ((WRITE_SLICE_WIDTH >= 1 && WRITE_SLICE_WIDTH <= ELEMENT_WIDTH) === 1'b1) &&
        ((ELEMENT_WIDTH % WRITE_SLICE_WIDTH == 0) === 1'b1) &&
        ((ACC_WIDTH % WRITE_SLICE_WIDTH == 0) === 1'b1) &&
        ((!ENABLE_DOT_PRODUCT || ACC_WIDTH >= 2 * ELEMENT_WIDTH + $clog2(NUM_LANES)) === 1'b1) &&
        ((VRF_DEPTH >= 1 && VRF_DEPTH <= 64) === 1'b1) &&
        ((PREDICATE_DEPTH >= 1 && PREDICATE_DEPTH <= 64) === 1'b1) &&
        ((VECTOR_ACC_DEPTH >= 1 && VECTOR_ACC_DEPTH <= 64) === 1'b1) &&
        ((SCALAR_ACC_DEPTH >= 1 && SCALAR_ACC_DEPTH <= 64) === 1'b1) &&
        ((DATA_INPUT_PORTS >= 1 && DATA_INPUT_PORTS <= 64) === 1'b1) &&
        ((DATA_OUTPUT_PORTS >= 1 && DATA_OUTPUT_PORTS <= 64) === 1'b1) &&
        ((CONTEXT_DEPTH >= 1 && CONTEXT_DEPTH <= 64) === 1'b1) &&
        ((RESULT_QUEUE_DEPTH >= 1 && RESULT_QUEUE_DEPTH <= 64) === 1'b1) &&
        ((FU_PROFILE >= 0 && FU_PROFILE <= 2) === 1'b1) &&
        ((BYPASS_PROFILE >= 0 && BYPASS_PROFILE <= 2) === 1'b1) &&
        ((SYNC_PROFILE >= 0 && SYNC_PROFILE <= 2) === 1'b1) &&
        ((VRF_PROTECTION >= 0 && VRF_PROTECTION <= 2) === 1'b1) &&
        ((SUPPORTED_PRECISIONS >= 1 && SUPPORTED_PRECISIONS <= 7 &&
            SUPPORTED_PRECISIONS % 2 == 1) === 1'b1) &&
        ((SUPPORTED_PRECISIONS < 4 || ELEMENT_WIDTH >= 8) === 1'b1) &&
        ((VECTOR_EXTENSION_PROFILE >= 0 && VECTOR_EXTENSION_PROFILE <= 3) === 1'b1) &&
        ((SUPPORT_FP_DOT >= 0 && SUPPORT_FP_DOT <= 3) === 1'b1) &&
        ((SUPPORT_REQUANT === 0) || (SUPPORT_REQUANT === 1)) &&
        ((SUPPORT_FP32 === 0) || (SUPPORT_FP32 === 1)) &&
        ((SUPPORT_MX === 0) || (SUPPORT_MX === 1 && ENABLE_DOT_PRODUCT == 1 &&
            ELEMENT_WIDTH >= 8 && ACC_WIDTH >= 32)) &&
        ((SUPPORT_COMPLEX === 0) || (SUPPORT_COMPLEX === 1 && ELEMENT_WIDTH % 2 == 0 &&
            ELEMENT_WIDTH >= 4)) &&
        ((SUPPORT_FP32 == 0 || (ELEMENT_WIDTH == 32 && ACC_WIDTH >= 32)) === 1'b1) &&
        ((SUPPORT_FP_DOT == 0 || (ENABLE_DOT_PRODUCT == 1 && ELEMENT_WIDTH == 16 &&
            ACC_WIDTH >= 32)) === 1'b1) &&
        ((VECTOR_EXTENSION_PROFILE == 0 || (ELEMENT_WIDTH % 2 == 0 &&
            ELEMENT_WIDTH >= $clog2(NUM_LANES) &&
            ACC_WIDTH >= 2 * ELEMENT_WIDTH + $clog2(NUM_LANES + 1))) === 1'b1) &&
        ((CONTROL_PROTECTION >= 0 && CONTROL_PROTECTION <= 2) === 1'b1) &&
        ((SUPPORT_SPATIAL_TEMPORAL === 0) || (SUPPORT_SPATIAL_TEMPORAL === 1)) &&
        ((SUPPORT_MUL === 0) || (SUPPORT_MUL === 1)) &&
        ((SUPPORT_MAC === 0) || (SUPPORT_MAC === 1)) &&
        ((SUPPORT_SATURATION === 0) || (SUPPORT_SATURATION === 1)) &&
        ((SUPPORT_MINMAX === 0) || (SUPPORT_MINMAX === 1)) &&
        ((SUPPORT_BROADCAST === 0) || (SUPPORT_BROADCAST === 1)) &&
        ((SUPPORT_LANE_SELECT === 0) || (SUPPORT_LANE_SELECT === 1)) &&
        ((SUPPORT_PREDICATED_TOKEN === 0) || (SUPPORT_PREDICATED_TOKEN === 1)) &&
        ((REGISTER_BYPASS === 0) || (REGISTER_BYPASS === 1) || (REGISTER_BYPASS === 2)) &&
        ((REQUIRE_CANONICAL_FORMAT === 0) || (REQUIRE_CANONICAL_FORMAT === 1)) &&
        ((METADATA_PASSTHROUGH === 0) || (METADATA_PASSTHROUGH === 1)) &&
        ((ASYNC_RESET === 0) || (ASYNC_RESET === 1)) &&
        ((LANE_LATENCY >= 0 && LANE_LATENCY <= 4) === 1'b1) &&
        ((MUL_LATENCY >= 0 && MUL_LATENCY <= LANE_LATENCY) === 1'b1) &&
        ((MAC_LATENCY >= 0 && MAC_LATENCY <= LANE_LATENCY) === 1'b1) &&
        ((REDUCTION_LATENCY >= 0 && REDUCTION_LATENCY <= 8) === 1'b1) &&
        ((DOT_LATENCY >= 0 && DOT_LATENCY <= 8) === 1'b1) &&
        ((VRF_READ_PORTS >= 2 && VRF_READ_PORTS <= 8) === 1'b1) &&
        ((VRF_WRITE_PORTS >= 1 && VRF_WRITE_PORTS <= 8) === 1'b1) &&
        ((RDU_TOTAL_DELAY_ENTRIES >= 0 && RDU_TOTAL_DELAY_ENTRIES <= 1024) === 1'b1) &&
        ((RDU_ALLOCATION == 64'd0 || (SYNC_PROFILE == 1 && DATA_INPUT_PORTS <= 8 &&
            (RDU_ALLOCATION >> (8 * DATA_INPUT_PORTS)) == 64'd0 &&
            32'(RDU_ALLOCATION[7:0]) + 32'(RDU_ALLOCATION[15:8]) + 32'(RDU_ALLOCATION[23:16]) +
            32'(RDU_ALLOCATION[31:24]) + 32'(RDU_ALLOCATION[39:32]) + 32'(RDU_ALLOCATION[47:40]) +
            32'(RDU_ALLOCATION[55:48]) + 32'(RDU_ALLOCATION[63:56]) ==
            32'(RDU_TOTAL_DELAY_ENTRIES))) === 1'b1) &&
        ((SYNC_PROFILE != 1 || RDU_TOTAL_DELAY_ENTRIES >= DATA_INPUT_PORTS) === 1'b1) &&
        ((INPUT_FIFO_DEPTH >= 0 && INPUT_FIFO_DEPTH <= 64) === 1'b1) &&
        ((SYNC_PROFILE != 2 || INPUT_FIFO_DEPTH >= 1) === 1'b1),
    localparam int TI = VCT_GEOMETRY_VALID ? TILE_ID_WIDTH : 1,
    localparam int AV = VCT_GEOMETRY_VALID ? ARCH_VERSION_WIDTH : 1,
    localparam int CP = VCT_GEOMETRY_VALID ? CAPABILITY_ID_WIDTH : 1,
    localparam int D = VCT_GEOMETRY_VALID ? DATA_WIDTH : 1,
    localparam int M = VCT_GEOMETRY_VALID ? DATA_METADATA_WIDTH : 1,
    localparam int NI = VCT_GEOMETRY_VALID ? DATA_INPUT_PORTS : 1,
    localparam int NO = VCT_GEOMETRY_VALID ? DATA_OUTPUT_PORTS : 1,
    localparam int BI = VCT_GEOMETRY_VALID ? INPUT_BUFFER_DEPTH : 1,
    localparam int BO = VCT_GEOMETRY_VALID ? OUTPUT_BUFFER_DEPTH : 1,
    localparam int P = VCT_GEOMETRY_VALID ? PREDICATE_WIDTH : 1,
    localparam int PM = VCT_GEOMETRY_VALID ? PREDICATE_METADATA_WIDTH : 1,
    localparam int PI = VCT_GEOMETRY_VALID ? PREDICATE_INPUT_PORTS : 1,
    localparam int PO = VCT_GEOMETRY_VALID ? PREDICATE_OUTPUT_PORTS : 1,
    localparam int E = VCT_GEOMETRY_VALID ? EVENT_WIDTH : 1,
    localparam int EI = VCT_GEOMETRY_VALID ? EVENT_INPUT_PORTS : 1,
    localparam int EO = VCT_GEOMETRY_VALID ? EVENT_OUTPUT_PORTS : 1,
    localparam int C = VCT_GEOMETRY_VALID ? CONTEXT_DEPTH : 1,
    localparam int W = VCT_GEOMETRY_VALID ? CONFIG_DATA_WIDTH : 1,
    localparam int N = VCT_GEOMETRY_VALID ? CONFIG_WORD_COUNT : 1,
    localparam int Q = VCT_GEOMETRY_VALID ? CONFIG_QUEUE_DEPTH : 1,
    localparam int O = VCT_GEOMETRY_VALID ? OWNER_ID_WIDTH : 1,
    localparam int K = VCT_GEOMETRY_VALID ? KERNEL_ID_WIDTH : 1,
    localparam int V = VCT_GEOMETRY_VALID ? CONTEXT_VERSION_WIDTH : 1,
    localparam int T = VCT_GEOMETRY_VALID ? RUNTIME_TAG_WIDTH : 1,
    localparam int S = VCT_GEOMETRY_VALID ? STALL_REASON_WIDTH : 1,
    localparam int ER = VCT_GEOMETRY_VALID ? ERROR_CODE_WIDTH : 1,
    localparam int TR = VCT_GEOMETRY_VALID ? TRACE_WIDTH : 1,
    localparam int CI = C > 1 ? $clog2(C) : 1,
    localparam int WI = N > 1 ? $clog2(N) : 1,
    localparam int BY = W / 8 > 0 ? W / 8 : 1,
    localparam int IM = W * N,
    parameter INPUT_ELASTIC_MASK = {NI{1'b1}},
    parameter OUTPUT_ELASTIC_MASK = {NO{1'b1}}
) (
    input logic i_clk,
    input logic i_rstb,
    input logic i_cfg_clk,
    input logic i_cfg_rstb,
    input logic i_test_enable,
    input logic i_scan_enable,
    output wire o_body_clock_enable,
    output wire o_monitor_clock_enable,
    input logic [NI-1:0] i_data_in_valid,
    output wire [NI-1:0] o_data_in_ready,
    input logic [NI*D-1:0] i_data_in_payload,
    input logic [NI*M-1:0] i_data_in_metadata,
    output wire [NO-1:0] o_data_out_valid,
    input logic [NO-1:0] i_data_out_ready,
    output wire [NO*D-1:0] o_data_out_payload,
    output wire [NO*M-1:0] o_data_out_metadata,
    input logic [PI-1:0] i_predicate_in_valid,
    output wire [PI-1:0] o_predicate_in_ready,
    input logic [PI*P-1:0] i_predicate_in_payload,
    input logic [PI*PM-1:0] i_predicate_in_metadata,
    output wire [PO-1:0] o_predicate_out_valid,
    input logic [PO-1:0] i_predicate_out_ready,
    output wire [PO*P-1:0] o_predicate_out_payload,
    output wire [PO*PM-1:0] o_predicate_out_metadata,
    input logic [EI-1:0] i_event_in_valid,
    output wire [EI-1:0] o_event_in_ready,
    input logic [E*EI-1:0] i_event_in_payload,
    output wire [EO-1:0] o_event_out_valid,
    input logic [EO-1:0] i_event_out_ready,
    output wire [E*EO-1:0] o_event_out_payload,
    input logic i_cfg_request_valid,
    output wire o_cfg_request_ready,
    input logic [2:0] i_cfg_request_command,
    input logic [TI-1:0] i_cfg_request_tile_id,
    input logic [O-1:0] i_cfg_request_owner_id,
    input logic [CI-1:0] i_cfg_request_context_id,
    input logic [WI-1:0] i_cfg_request_word_index,
    input logic [W-1:0] i_cfg_request_write_data,
    input logic [BY-1:0] i_cfg_request_write_strobe,
    input logic [31:0] i_cfg_request_expected_crc,
    input logic [T-1:0] i_cfg_request_tag,
    output wire o_cfg_response_valid,
    input logic i_cfg_response_ready,
    output wire [2:0] o_cfg_response_command,
    output wire [CI-1:0] o_cfg_response_context_id,
    output wire [W-1:0] o_cfg_response_read_data,
    output wire [V-1:0] o_cfg_response_context_version,
    output wire [31:0] o_cfg_response_crc,
    output wire o_cfg_response_error,
    output wire [ER-1:0] o_cfg_response_error_code,
    output wire [T-1:0] o_cfg_response_tag,
    input logic i_runtime_request_valid,
    output wire o_runtime_request_ready,
    input logic [2:0] i_runtime_request_command,
    input logic [O-1:0] i_runtime_request_owner_id,
    input logic [K-1:0] i_runtime_request_kernel_id,
    input logic [CI-1:0] i_runtime_request_context_id,
    input logic [T-1:0] i_runtime_request_tag,
    output wire o_runtime_response_valid,
    input logic i_runtime_response_ready,
    output wire [2:0] o_runtime_response_command,
    output wire [3:0] o_runtime_response_state,
    output wire o_runtime_response_error,
    output wire [ER-1:0] o_runtime_response_error_code,
    output wire [T-1:0] o_runtime_response_tag,
    input logic i_power_request_valid,
    output wire o_power_request_ready,
    input logic [2:0] i_power_request_state,
    output wire o_power_response_valid,
    input logic i_power_response_ready,
    output wire [2:0] o_power_response_state,
    output wire o_power_response_error,
    output wire [ER-1:0] o_power_response_error_code,
    output wire o_body_save,
    input logic i_body_save_done,
    output wire o_body_restore,
    input logic i_body_restore_done,
    output wire o_body_isolate,
    input logic i_body_isolation_ack,
    output wire o_body_power_enable,
    input logic i_body_power_good,
    output wire [TI-1:0] o_status_tile_id,
    output wire [2:0] o_status_tile_class,
    output wire [AV-1:0] o_status_arch_version,
    output wire [CP-1:0] o_status_capability_id,
    output wire [3:0] o_status_execution_state,
    output wire [2:0] o_status_power_state,
    output wire [S-1:0] o_status_stall_reasons,
    output wire [CI-1:0] o_status_active_context,
    output wire [V-1:0] o_status_context_version,
    output wire [O-1:0] o_status_owner_id,
    output wire [K-1:0] o_status_kernel_id,
    output wire [C-1:0] o_status_context_valid,
    output wire o_status_busy,
    output wire o_status_idle,
    output wire o_status_quiescent,
    output wire o_status_error,
    output wire o_status_fatal_error,
    output wire [ER-1:0] o_status_error_code,
    input logic i_debug_request_valid,
    output wire o_debug_request_ready,
    input logic i_debug_request_write,
    input logic [O-1:0] i_debug_request_owner_id,
    input logic i_debug_request_privileged,
    input logic [7:0] i_debug_request_address,
    input logic [W-1:0] i_debug_request_write_data,
    input logic [BY-1:0] i_debug_request_write_strobe,
    output wire o_debug_response_valid,
    input logic i_debug_response_ready,
    output wire [W-1:0] o_debug_response_read_data,
    output wire o_debug_response_error,
    output wire o_trace_valid,
    input logic i_trace_ready,
    output wire [TR-1:0] o_trace_data
);
    wire [CI-1:0] o_body_context_id;
    wire [V-1:0] o_body_context_version;
    wire [IM-1:0] o_body_context_image;
    wire [N-1:0] o_body_context_word_valid;
    wire o_body_context_active;
    wire o_body_validate_valid;
    wire i_body_validate_ready;
    wire [CI-1:0] o_body_validate_context_id;
    wire [V-1:0] o_body_validate_context_version;
    wire [IM-1:0] o_body_validate_context_image;
    wire [N-1:0] o_body_validate_word_valid;
    wire i_body_validate_result_valid;
    wire o_body_validate_result_ready;
    wire [CI-1:0] i_body_validate_context_id;
    wire [V-1:0] i_body_validate_context_version;
    wire i_body_validate_legal;
    wire [ER-1:0] i_body_validate_error_code;
    wire o_body_start;
    wire o_body_suspend_request;
    wire o_body_resume;
    wire o_body_drain_request;
    wire o_body_flush;
    wire [NI-1:0] o_body_data_in_valid;
    wire [NI-1:0] i_body_data_in_ready;
    wire [NI*D-1:0] o_body_data_in_payload;
    wire [NI*M-1:0] o_body_data_in_metadata;
    wire [PI-1:0] o_body_predicate_in_valid;
    wire [PI-1:0] i_body_predicate_in_ready;
    wire [PI*P-1:0] o_body_predicate_in_payload;
    wire [PI*PM-1:0] o_body_predicate_in_metadata;
    wire [EI-1:0] o_body_event_in_valid;
    wire [EI-1:0] i_body_event_in_ready;
    wire [E*EI-1:0] o_body_event_in_payload;
    wire [NO-1:0] i_body_data_out_valid;
    wire [NO-1:0] o_body_data_out_ready;
    wire [NO*D-1:0] i_body_data_out_payload;
    wire [NO*M-1:0] i_body_data_out_metadata;
    wire [PO-1:0] i_body_predicate_out_valid;
    wire [PO-1:0] o_body_predicate_out_ready;
    wire [PO*P-1:0] i_body_predicate_out_payload;
    wire [PO*PM-1:0] i_body_predicate_out_metadata;
    wire [EO-1:0] i_body_event_out_valid;
    wire [EO-1:0] o_body_event_out_ready;
    wire [E*EO-1:0] i_body_event_out_payload;
    wire i_body_busy;
    wire i_body_idle;
    wire i_body_safe_point;
    wire i_body_drain_done;
    wire i_body_completed;
    wire [S-1:0] i_body_stall_reasons;
    wire i_body_error;
    wire i_body_fatal_error;
    wire [ER-1:0] i_body_error_code;
    wire i_body_wakeup_required;
    wire [CP-1:0] shell_capability;
    wire [NI*D-1:0] isolated_ingress;
    wire advance_valid;
    wire advance_ready;
    wire [CI-1:0] advance_context;

    // Declared at module scope: IEEE 1800 constant functions may not live
    // in a generate block.
    function automatic logic [31:0] body_fingerprint;
        logic [31:0] h;
        h = 32'd2166136261;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(NUM_LANES) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(ELEMENT_WIDTH) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(ACC_WIDTH) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(FU_PROFILE) >> (8 * b)) & 255)) * 32'd16777619;
        if (ENABLE_LANE_ALU != (1))
            h = (h ^ (32'(ENABLE_LANE_ALU) + 32'd1)) * 32'd16777619;
        if (ENABLE_REDUCTION != (FU_PROFILE >= 1))
            h = (h ^ (32'(ENABLE_REDUCTION) + 32'd2)) * 32'd16777619;
        if (ENABLE_DOT_PRODUCT != (FU_PROFILE == 2))
            h = (h ^ (32'(ENABLE_DOT_PRODUCT) + 32'd3)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(LANE_LATENCY) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(MUL_LATENCY) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(MAC_LATENCY) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(REDUCTION_LATENCY) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(DOT_LATENCY) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(VRF_DEPTH) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(VRF_READ_PORTS) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(VRF_WRITE_PORTS) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(WRITE_SLICE_WIDTH) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(PREDICATE_DEPTH) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(VECTOR_ACC_DEPTH) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SCALAR_ACC_DEPTH) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(BYPASS_PROFILE) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(REGISTER_BYPASS) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SYNC_PROFILE) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(RDU_TOTAL_DELAY_ENTRIES) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(INPUT_FIFO_DEPTH) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(RESULT_QUEUE_DEPTH) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SUPPORT_SPATIAL_TEMPORAL) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SUPPORT_MUL) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SUPPORT_MAC) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SUPPORT_SATURATION) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SUPPORT_MINMAX) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SUPPORT_BROADCAST) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SUPPORT_LANE_SELECT) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(SUPPORT_PREDICATED_TOKEN) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(REQUIRE_CANONICAL_FORMAT) >> (8 * b)) & 255)) * 32'd16777619;

        for (int b = 0; b < 4; b++)
            h = (h ^ ((32'(VRF_PROTECTION) >> (8 * b)) & 255)) * 32'd16777619;

        // Optional features change the capability only when enabled, so released
        // profiles keep their published fingerprints.
        if (SUPPORTED_PRECISIONS != 1)
            for (int b = 0; b < 4; b++)
                h = (h ^ (((32'(SUPPORTED_PRECISIONS) | 32'h100) >> (8 * b)) & 255)) *
                    32'd16777619;

        if (VECTOR_EXTENSION_PROFILE != 0)
            for (int b = 0; b < 4; b++)
                h = (h ^ (((32'(VECTOR_EXTENSION_PROFILE) | 32'h200) >> (8 * b)) & 255)) *
                    32'd16777619;

        if (SUPPORT_FP_DOT != 0)
            for (int b = 0; b < 4; b++)
                h = (h ^ (((32'(SUPPORT_FP_DOT) | 32'h300) >> (8 * b)) & 255)) *
                    32'd16777619;

        if (SUPPORT_REQUANT != 0)
            for (int b = 0; b < 4; b++)
                h = (h ^ (((32'(SUPPORT_REQUANT) | 32'h400) >> (8 * b)) & 255)) *
                    32'd16777619;

        if (SUPPORT_FP32 != 0)
            for (int b = 0; b < 4; b++)
                h = (h ^ (((32'(SUPPORT_FP32) | 32'h500) >> (8 * b)) & 255)) *
                    32'd16777619;

        if (SUPPORT_COMPLEX != 0)
            for (int b = 0; b < 4; b++)
                h = (h ^ (((32'(SUPPORT_COMPLEX) | 32'h600) >> (8 * b)) & 255)) *
                    32'd16777619;

        if (SUPPORT_MX != 0)
            for (int b = 0; b < 4; b++)
                h = (h ^ (((32'(SUPPORT_MX) | 32'h700) >> (8 * b)) & 255)) *
                    32'd16777619;

        if (METADATA_PASSTHROUGH != 0)
            for (int b = 0; b < 4; b++)
                h = (h ^ ((32'h400 >> (8 * b)) & 255)) * 32'd16777619;

        // Spec 8.10.1 per-operand RDU allocation, only when it is not the equal split.
        if (RDU_ALLOCATION != 64'd0)
            for (int b = 0; b < 8; b++)
                h = (h ^ 32'((RDU_ALLOCATION >> (8 * b)) & 64'd255)) * 32'd16777619;

        return h;
    endfunction

    if (!VCT_GEOMETRY_VALID || PREDICATE_WIDTH != NUM_LANES || PREDICATE_INPUT_PORTS != 1 ||
        PREDICATE_OUTPUT_PORTS != 1 || EVENT_INPUT_PORTS != 1 || EVENT_OUTPUT_PORTS != 1 ||
        EVENT_WIDTH != 32 || STALL_REASON_WIDTH != 8 || ERROR_CODE_WIDTH != 8 ||
        DATA_METADATA_WIDTH < CI + CONTEXT_VERSION_WIDTH + 4 +
        2 * NUM_LANES) begin : g_invalid_parameters
        vct_parameters_must_be_valid invalid_parameters ();
    end else begin : g_vct

    wire body_debug_select = i_debug_request_address[7:5] === 3'b100;
    wire body_debug_valid;
    wire shell_debug_request = i_debug_request_valid &&!body_debug_select &&!body_debug_valid;
    wire shell_debug_ready;
    wire shell_debug_response;
    wire [W-1:0] shell_debug_data;
    wire shell_debug_error;
    wire [31:0] body_counter_data;
    wire [W-1:0] body_debug_data;
    wire body_debug_error;
    wire body_debug_accept = i_debug_request_valid === 1'b1 && body_debug_select &&
        !body_debug_valid &&!shell_debug_response && i_rstb === 1'b1;
    wire body_debug_authorized = ((^ {i_debug_request_owner_id, i_debug_request_privileged,
        i_debug_request_write} === 1'b0 || ^ {i_debug_request_owner_id, i_debug_request_privileged,
        i_debug_request_write} === 1'b1)) && i_debug_request_write === 1'b0 &&
        (i_debug_request_privileged === 1'b1 ||
        i_debug_request_owner_id == o_status_owner_id);
    wire body_debug_consume = i_rstb === 1'b1 && body_debug_valid &&
        i_debug_response_ready === 1'b1;
    wire next_debug_valid = body_debug_accept || (body_debug_valid &&!body_debug_consume);

    dff #(.WIDTH(W + 2), .ASYNC_RESET(ASYNC_RESET)) u_debug_response (
        .i_clk(i_clk),
        .i_rstb(i_rstb !== 1'b0),
        .i_enable(body_debug_accept || body_debug_consume),
        .i_d({next_debug_valid, !body_debug_authorized,
            body_debug_authorized ? W'(body_counter_data) : {W{1'b0}}}),
        .o_q({body_debug_valid, body_debug_error, body_debug_data})
    );

    assign o_debug_request_ready = i_rstb === 1'b1 &&!body_debug_valid &&
        !shell_debug_response && (body_debug_select || shell_debug_ready);
    assign o_debug_response_valid = i_rstb === 1'b1 &&
        (body_debug_valid || shell_debug_response);
    assign o_debug_response_read_data = !o_debug_response_valid ? '0 :
        body_debug_valid ? body_debug_data : shell_debug_data;
    assign o_debug_response_error = o_debug_response_valid &&
        (body_debug_valid ? body_debug_error : shell_debug_error);

    // Context width cut (prototype, as in the BCT): the width of vct_body's context_t,
    // so the shell stores only the bits the body defines. vct_body checks that it matches.
    localparam int CS_LN = NUM_LANES;
    localparam int CS_D = NUM_LANES * ACC_WIDTH;
    localparam int CS_SP = ACC_WIDTH / WRITE_SLICE_WIDTH;
    localparam int CS_SM = NUM_LANES * CS_SP;
    localparam int CS_SA = CS_SP > 1 ? $clog2(CS_SP) : 1;
    localparam int CS_RA = VRF_DEPTH > 1 ? $clog2(VRF_DEPTH) : 1;
    localparam int CS_PA = PREDICATE_DEPTH > 1 ? $clog2(PREDICATE_DEPTH) : 1;
    localparam int CS_VA = VECTOR_ACC_DEPTH > 1 ? $clog2(VECTOR_ACC_DEPTH) : 1;
    localparam int CS_CA = SCALAR_ACC_DEPTH > 1 ? $clog2(SCALAR_ACC_DEPTH) : 1;
    localparam int CS_CI = CONTEXT_DEPTH > 1 ? $clog2(CONTEXT_DEPTH) : 1;
    localparam int CS_LI = $clog2(NUM_LANES);
    localparam int CS_DW = RDU_TOTAL_DELAY_ENTRIES > 0 ? $clog2(RDU_TOTAL_DELAY_ENTRIES + 1) : 1;
    localparam int CS_SW = $clog2(DATA_INPUT_PORTS + 8);
    localparam int CONTEXT_STORE_WIDTH =
        2 * CS_LN + 1 + SCALAR_ACC_DEPTH + VECTOR_ACC_DEPTH * CS_LN + PREDICATE_DEPTH * CS_LN +
        1 + CS_D + DATA_INPUT_PORTS * CS_DW + 1 + 2 * SCALAR_ACC_DEPTH +
        2 * VECTOR_ACC_DEPTH * CS_LN + PREDICATE_DEPTH * CS_LN + 2 * (RF_MASK_PER_REGISTER != 0 ? VRF_DEPTH : VRF_DEPTH * CS_SM) +
        1 + CS_CI + 2 + 16 + 1 + 1 + 1 + CS_CA + 1 + CS_VA + 1 + 1 + 1 + CS_PA + 1 +
        CS_SM + CS_SA + CS_RA + 1 + DATA_OUTPUT_PORTS + CS_LI + CS_LN + 1 + 1 + CS_PA + 2 +
        CS_LN + 1 + 1 + CS_LN + 2 * CS_SA + 2 * CS_RA + 3 * CS_SW + 4 * 3 + 1 + 1 + 5 + 3 + 8 +
        // Precision field (SUPPORTED_PRECISIONS) and bypass timing bit (REGISTER_BYPASS 2).
        (SUPPORTED_PRECISIONS != 1 ? 2 : 0) + (REGISTER_BYPASS == 2 ? 1 : 0);

    wire [3:0] o_body_execution_state;

    wire i_body_activity_request = 1'b0;

    tile_shell #(
        .TILE_ID(TILE_ID),
        .TILE_ID_WIDTH(TILE_ID_WIDTH),
        .ARCH_VERSION_WIDTH(ARCH_VERSION_WIDTH),
        .CAPABILITY_ID_WIDTH(CAPABILITY_ID_WIDTH),
        .DATA_WIDTH(DATA_WIDTH),
        .DATA_METADATA_WIDTH(DATA_METADATA_WIDTH),
        .DATA_INPUT_PORTS(DATA_INPUT_PORTS),
        .DATA_OUTPUT_PORTS(DATA_OUTPUT_PORTS),
        .INPUT_BUFFER_DEPTH(INPUT_BUFFER_DEPTH),
        .OUTPUT_BUFFER_DEPTH(OUTPUT_BUFFER_DEPTH),
        .PREDICATE_WIDTH(PREDICATE_WIDTH),
        .PREDICATE_METADATA_WIDTH(PREDICATE_METADATA_WIDTH),
        .PREDICATE_INPUT_PORTS(PREDICATE_INPUT_PORTS),
        .PREDICATE_OUTPUT_PORTS(PREDICATE_OUTPUT_PORTS),
        .EVENT_WIDTH(EVENT_WIDTH),
        .EVENT_INPUT_PORTS(EVENT_INPUT_PORTS),
        .EVENT_OUTPUT_PORTS(EVENT_OUTPUT_PORTS),
        .CONTEXT_DEPTH(CONTEXT_DEPTH),
        .CONFIG_DATA_WIDTH(CONFIG_DATA_WIDTH),
        .CONFIG_WORD_COUNT(CONFIG_WORD_COUNT),
        .CONTEXT_CHECKSUM_WIDTH(CONTEXT_CHECKSUM_WIDTH),
        .SUPPORT_CONTEXT_CHECKSUM(SUPPORT_CONTEXT_CHECKSUM),
        .CONFIG_ASYNC(CONFIG_ASYNC),
        .CONFIG_QUEUE_DEPTH(CONFIG_QUEUE_DEPTH),
        .OWNER_ID_WIDTH(OWNER_ID_WIDTH),
        .KERNEL_ID_WIDTH(KERNEL_ID_WIDTH),
        .CONTEXT_VERSION_WIDTH(CONTEXT_VERSION_WIDTH),
        .RUNTIME_TAG_WIDTH(RUNTIME_TAG_WIDTH),
        .STALL_REASON_WIDTH(STALL_REASON_WIDTH),
        .ERROR_CODE_WIDTH(ERROR_CODE_WIDTH),
        .TRACE_WIDTH(TRACE_WIDTH),
        .SUPPORT_TRACE(SUPPORT_TRACE),
        .SUPPORT_RETENTION(SUPPORT_RETENTION),
        .SUPPORT_POWER_OFF(SUPPORT_POWER_OFF),
        .CONTEXT_PROTECTION(CONTEXT_PROTECTION),
        .CONTEXT_STORE_WIDTH(CONTEXT_STORE_WIDTH),
        .OUTPUT_MULTICAST(1),
        .CONTROL_PROTECTION(CONTROL_PROTECTION),
        .ASYNC_RESET(ASYNC_RESET),
        .TILE_CLASS(1),
        .CHANNEL_TIMEOUT_CYCLES(CHANNEL_TIMEOUT_CYCLES),
        .ERROR_DISABLE_THRESHOLD(ERROR_DISABLE_THRESHOLD),
        .SUPPORT_PERFORMANCE_COUNTERS(SUPPORT_PERFORMANCE_COUNTERS),
        .BODY_CONTEXT_ADVANCE(1),
        .INPUT_ELASTIC_MASK(INPUT_ELASTIC_MASK),
        .OUTPUT_ELASTIC_MASK(OUTPUT_ELASTIC_MASK)
    ) u_shell (
        .i_data_in_payload(isolated_ingress),
        .i_body_context_advance(advance_valid),
        .i_body_next_context(advance_context),
        .o_body_context_advance_ready(advance_ready),
        .o_status_capability_id(shell_capability),
        .i_debug_request_valid(shell_debug_request),
        .o_debug_request_ready(shell_debug_ready),
        .o_debug_response_valid(shell_debug_response),
        .i_debug_response_ready(i_debug_response_ready &&!body_debug_valid),
        .o_debug_response_read_data(shell_debug_data),
        .o_debug_response_error(shell_debug_error),
        .*
    );

    // Root clock of the body. See body_clock_root.sv.
    wire body_clk;
    wire body_activity = (SUPPORT_PERFORMANCE_COUNTERS != 0 && o_monitor_clock_enable !== 1'b0) ||
        o_body_flush !== 1'b0 || o_body_start !== 1'b0 || o_body_resume !== 1'b0 ||
        o_body_validate_valid !== 1'b0 || i_body_validate_result_valid !== 1'b0 ||
        i_body_busy !== 1'b0 || i_body_safe_point !== 1'b1 || i_body_error !== 1'b0 ||
        i_body_fatal_error !== 1'b0 || i_body_error_code !== '0;
    body_clock_root #(
        .ROOT_CLOCK_GATE(ROOT_CLOCK_GATE), .CONTEXT_WIDTH(1 + CI + CONTEXT_VERSION_WIDTH)) u_body_clock (
        .i_clk(i_clk),
        .i_rstb(i_rstb),
        .i_test_enable(i_test_enable !== 1'b0 || i_scan_enable !== 1'b0),
        .i_power_enable(o_body_power_enable),
        .i_isolate(o_body_isolate),
        .i_clock_enable(o_body_clock_enable),
        .i_activity(body_activity),
        .i_execution_state(o_body_execution_state),
        .i_context({o_body_context_active, o_body_context_id, o_body_context_version}),
        .o_clk(body_clk)
    );

    vct_body #(
        .CONTEXT_STORE_WIDTH(CONTEXT_STORE_WIDTH),
        .SUPPORT_PERFORMANCE_COUNTERS(SUPPORT_PERFORMANCE_COUNTERS),
        .NUM_LANES(NUM_LANES),
        .ELEMENT_WIDTH(ELEMENT_WIDTH),
        .ACC_WIDTH(ACC_WIDTH),
        .FU_PROFILE(FU_PROFILE),
        .ENABLE_LANE_ALU(ENABLE_LANE_ALU),
        .ENABLE_REDUCTION(ENABLE_REDUCTION),
        .ENABLE_DOT_PRODUCT(ENABLE_DOT_PRODUCT),
        .LANE_LATENCY(LANE_LATENCY),
        .MUL_LATENCY(MUL_LATENCY),
        .MAC_LATENCY(MAC_LATENCY),
        .REDUCTION_LATENCY(REDUCTION_LATENCY),
        .DOT_LATENCY(DOT_LATENCY),
        .VRF_DEPTH(VRF_DEPTH),
        .VRF_READ_PORTS(VRF_READ_PORTS),
        .VRF_WRITE_PORTS(VRF_WRITE_PORTS),
        .WRITE_SLICE_WIDTH(WRITE_SLICE_WIDTH),
        .PREDICATE_DEPTH(PREDICATE_DEPTH),
        .VECTOR_ACC_DEPTH(VECTOR_ACC_DEPTH),
        .SCALAR_ACC_DEPTH(SCALAR_ACC_DEPTH),
        .BYPASS_PROFILE(BYPASS_PROFILE),
        .REGISTER_BYPASS(REGISTER_BYPASS),
        .SYNC_PROFILE(SYNC_PROFILE),
        .RDU_TOTAL_DELAY_ENTRIES(RDU_TOTAL_DELAY_ENTRIES),
        .RDU_ALLOCATION(RDU_ALLOCATION),
        .INPUT_FIFO_DEPTH(INPUT_FIFO_DEPTH),
        .RESULT_QUEUE_DEPTH(RESULT_QUEUE_DEPTH),
        .SUPPORT_SPATIAL_TEMPORAL(SUPPORT_SPATIAL_TEMPORAL),
        .SUPPORT_MUL(SUPPORT_MUL),
        .SUPPORT_MAC(SUPPORT_MAC),
        .SUPPORT_SATURATION(SUPPORT_SATURATION),
        .SUPPORT_MINMAX(SUPPORT_MINMAX),
        .SUPPORT_BROADCAST(SUPPORT_BROADCAST),
        .SUPPORT_LANE_SELECT(SUPPORT_LANE_SELECT),
        .SUPPORT_PREDICATED_TOKEN(SUPPORT_PREDICATED_TOKEN),
        .REQUIRE_CANONICAL_FORMAT(REQUIRE_CANONICAL_FORMAT),
        .METADATA_PASSTHROUGH(METADATA_PASSTHROUGH),
        .OVERLAPPED_ISSUE(OVERLAPPED_ISSUE),
        .RF_MASK_PER_REGISTER(RF_MASK_PER_REGISTER),
        .VRF_PROTECTION(VRF_PROTECTION),
        .SUPPORTED_PRECISIONS(SUPPORTED_PRECISIONS),
        .VECTOR_EXTENSION_PROFILE(VECTOR_EXTENSION_PROFILE),
        .SUPPORT_FP_DOT(SUPPORT_FP_DOT),
        .SUPPORT_REQUANT(SUPPORT_REQUANT),
        .SUPPORT_FP32(SUPPORT_FP32),
        .SUPPORT_COMPLEX(SUPPORT_COMPLEX),
        .SUPPORT_MX(SUPPORT_MX),
        .CONTROL_PROTECTION(CONTROL_PROTECTION),
        .ASYNC_RESET(ASYNC_RESET),
        .DATA_METADATA_WIDTH(DATA_METADATA_WIDTH),
        .DATA_INPUT_PORTS(DATA_INPUT_PORTS),
        .DATA_OUTPUT_PORTS(DATA_OUTPUT_PORTS),
        .CONTEXT_DEPTH(CONTEXT_DEPTH),
        .CONFIG_DATA_WIDTH(CONFIG_DATA_WIDTH),
        .CONFIG_WORD_COUNT(CONFIG_WORD_COUNT),
        .CONTEXT_VERSION_WIDTH(CONTEXT_VERSION_WIDTH),
        .PREDICATE_METADATA_WIDTH(PREDICATE_METADATA_WIDTH),
        .OWNER_ID_WIDTH(OWNER_ID_WIDTH),
        .KERNEL_ID_WIDTH(KERNEL_ID_WIDTH)
    ) u_body (
        .i_raw_data_payload(i_data_in_payload),
        .i_raw_data_metadata(i_data_in_metadata),
        .o_isolated_data_payload(isolated_ingress),
        .i_clk(body_clk),
        .i_rstb(i_rstb),
        .i_clock_enable(o_body_clock_enable),
        .i_execution_state(o_body_execution_state),
        .i_owner(o_status_owner_id),
        .i_kernel(o_status_kernel_id),
        .i_isolate(o_body_isolate || o_status_fatal_error),
        .i_monitor_enable(o_monitor_clock_enable),
        .i_power_state(o_status_power_state),
        .i_counter_index(i_debug_request_address[4:0]),
        .o_counter_data(body_counter_data),
        .o_advance_valid(advance_valid),
        .i_advance_ready(advance_ready),
        .o_advance_context(advance_context),
        .o_body_context_id(o_body_context_id),
        .o_body_context_version(o_body_context_version),
        .o_body_context_image(o_body_context_image),
        .o_body_context_word_valid(o_body_context_word_valid),
        .o_body_context_active(o_body_context_active),
        .o_body_validate_valid(o_body_validate_valid),
        .i_body_validate_ready(i_body_validate_ready),
        .o_body_validate_context_id(o_body_validate_context_id),
        .o_body_validate_context_version(o_body_validate_context_version),
        .o_body_validate_context_image(o_body_validate_context_image),
        .o_body_validate_word_valid(o_body_validate_word_valid),
        .i_body_validate_result_valid(i_body_validate_result_valid),
        .o_body_validate_result_ready(o_body_validate_result_ready),
        .i_body_validate_context_id(i_body_validate_context_id),
        .i_body_validate_context_version(i_body_validate_context_version),
        .i_body_validate_legal(i_body_validate_legal),
        .i_body_validate_error_code(i_body_validate_error_code),
        .o_body_start(o_body_start),
        .o_body_suspend_request(o_body_suspend_request),
        .o_body_resume(o_body_resume),
        .o_body_drain_request(o_body_drain_request),
        .o_body_flush(o_body_flush),
        .o_body_data_in_valid(o_body_data_in_valid),
        .i_body_data_in_ready(i_body_data_in_ready),
        .o_body_data_in_payload(o_body_data_in_payload),
        .o_body_data_in_metadata(o_body_data_in_metadata),
        .o_body_predicate_in_valid(o_body_predicate_in_valid),
        .i_body_predicate_in_ready(i_body_predicate_in_ready),
        .o_body_predicate_in_payload(o_body_predicate_in_payload),
        .o_body_predicate_in_metadata(o_body_predicate_in_metadata),
        .o_body_event_in_valid(o_body_event_in_valid),
        .i_body_event_in_ready(i_body_event_in_ready),
        .o_body_event_in_payload(o_body_event_in_payload),
        .i_body_data_out_valid(i_body_data_out_valid),
        .o_body_data_out_ready(o_body_data_out_ready),
        .i_body_data_out_payload(i_body_data_out_payload),
        .i_body_data_out_metadata(i_body_data_out_metadata),
        .i_body_predicate_out_valid(i_body_predicate_out_valid),
        .o_body_predicate_out_ready(o_body_predicate_out_ready),
        .i_body_predicate_out_payload(i_body_predicate_out_payload),
        .i_body_predicate_out_metadata(i_body_predicate_out_metadata),
        .i_body_event_out_valid(i_body_event_out_valid),
        .o_body_event_out_ready(o_body_event_out_ready),
        .i_body_event_out_payload(i_body_event_out_payload),
        .i_body_busy(i_body_busy),
        .i_body_idle(i_body_idle),
        .i_body_safe_point(i_body_safe_point),
        .i_body_drain_done(i_body_drain_done),
        .i_body_completed(i_body_completed),
        .i_body_stall_reasons(i_body_stall_reasons),
        .i_body_error(i_body_error),
        .i_body_fatal_error(i_body_fatal_error),
        .i_body_error_code(i_body_error_code),
        .i_body_wakeup_required(i_body_wakeup_required)
    );


    localparam logic [31:0] BODY_CAPABILITY = body_fingerprint();
    assign o_status_capability_id = shell_capability ^ CP'(BODY_CAPABILITY);
    end
endmodule
`default_nettype wire
