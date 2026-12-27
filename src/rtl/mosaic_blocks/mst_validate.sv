`timescale 1ns / 1ps
`default_nettype none

module mst_validate #(
    // 1 skips every check that only depends on the descriptor, the region table and
    // the static buffer fields. The body sets it for queue heads, which already passed
    // those checks at admission, and those tables only change while all queues are
    // empty. Identity, epoch and the dynamic buffer state are still checked.
    parameter TRUST_STATIC = 0,
    parameter ENABLE_LOAD = 1,
    parameter ENABLE_STORE = 1,
    parameter TILE_ID = 0,
    parameter ADDR_WIDTH = 32,
    parameter SHELL_DATA_WIDTH = 128,
    parameter MEMORY_DATA_WIDTH = 64,
    parameter NUM_STREAM_INPUTS = 2,
    parameter NUM_STREAM_OUTPUTS = 2,
    parameter NUM_LOAD_CHANNELS = 1,
    parameter NUM_STORE_CHANNELS = 1,
    parameter NUM_SCRATCHPAD_CLIENTS = 1,
    parameter NUM_DMA_INGRESS_CHANNELS = 1,
    parameter NUM_DMA_EGRESS_CHANNELS = 1,
    parameter CONTEXT_DEPTH = 4,
    parameter CONFIG_WORD_COUNT = 16,
    parameter COMMAND_QUEUE_DEPTH = 4,
    parameter READ_DATA_FIFO_DEPTH = 8,
    parameter WRITE_DATA_FIFO_DEPTH = 8,
    parameter COMPLETION_QUEUE_DEPTH = 4,
    parameter EVENT_QUEUE_DEPTH = 4,
    parameter MAX_OUTSTANDING_READS = 8,
    parameter MAX_OUTSTANDING_WRITES = 8,
    parameter COUNT_WIDTH = 16,
    parameter MAX_ELEMENT_BYTES = 16,
    parameter NUM_PROTECTION_REGIONS = 8,
    parameter NUM_BUFFER_ROLES = 2,
    parameter NUM_EVENTS = 16,
    parameter OWNER_ID_WIDTH = 16,
    parameter KERNEL_ID_WIDTH = 16,
    parameter PACKAGE_ID_WIDTH = 32,
    parameter CONTEXT_VERSION_WIDTH = 16,
    parameter COMMAND_ID_WIDTH = 16,
    parameter DESCRIPTOR_GENERATION_WIDTH = 16,
    parameter ALLOCATION_GENERATION_WIDTH = 16,
    parameter EXECUTION_EPOCH_WIDTH = 8,
    parameter SPACE_ID_WIDTH = 4,
    parameter STREAM_ID_WIDTH = 8,
    parameter REGION_ID_WIDTH = 4,
    parameter BUFFER_ID_WIDTH = 8,
    parameter DATATYPE_WIDTH = 6,
    parameter PRIORITY_WIDTH = 3,
    parameter TRANSFER_TIMEOUT_CYCLES = 65535,
    parameter CANCEL_TIMEOUT_CYCLES = 4095,
    parameter SUPPORT_2D = 1,
    parameter SUPPORT_3D = 0,
    parameter SUPPORT_CIRCULAR = 0,
    parameter SUPPORT_GATHER = 0,
    parameter SUPPORT_SCATTER = 0,
    parameter SUPPORT_ATOMICS = 0,
    parameter SUPPORT_LOCAL_COPY = 1,
    parameter SUPPORT_UNALIGNED = 1,
    parameter SUPPORT_WIDTH_CONVERSION = 1,
    parameter SUPPORT_ELEMENT_CONVERSION = 1,
    parameter SUPPORT_EVENT_START = 1,
    parameter SUPPORT_COMMAND_CHAINING = 1,
    parameter SUPPORT_DOUBLE_BUFFER = 1,
    parameter SUPPORT_MULTICAST = 0,
    parameter SUPPORT_DIRECT_MEMORY_PROXY = 0,
    parameter SUPPORT_CANCELLATION = 1,
    parameter COMMAND_PROTECTION = 0,
    parameter FIFO_PROTECTION = 0,
    parameter CONTROL_PROTECTION = 0,
    parameter ASYNC_SCRATCHPAD_CLOCK = 0,
    parameter ASYNC_DMA_CLOCK = 0,
    parameter ASYNC_RESET = 0,
    parameter TILE_ID_WIDTH = 16,
    parameter ARCH_VERSION_WIDTH = 16,
    parameter CAPABILITY_ID_WIDTH = 32,
    parameter INPUT_BUFFER_DEPTH = 1,
    parameter OUTPUT_BUFFER_DEPTH = 1,
    parameter PREDICATE_WIDTH = 1,
    parameter PREDICATE_METADATA_WIDTH = 16,
    parameter PREDICATE_INPUT_PORTS = 1,
    parameter PREDICATE_OUTPUT_PORTS = 1,
    parameter EVENT_INPUT_PORTS = 1,
    parameter EVENT_OUTPUT_PORTS = 1,
    parameter CONFIG_DATA_WIDTH = 64,
    parameter CONTEXT_CHECKSUM_WIDTH = 32,
    parameter SUPPORT_CONTEXT_CHECKSUM = 1,
    parameter CONFIG_ASYNC = 0,
    parameter CONFIG_QUEUE_DEPTH = 4,
    parameter RUNTIME_TAG_WIDTH = 8,
    parameter STALL_REASON_WIDTH = 8,
    parameter ERROR_CODE_WIDTH = 8,
    parameter TRACE_WIDTH = 64,
    parameter SUPPORT_TRACE = 0,
    parameter SUPPORT_RETENTION = 0,
    parameter SUPPORT_POWER_OFF = 0,
    parameter CONTEXT_PROTECTION = 0,
    parameter EVENT_WIDTH = 256,
    parameter DATA_METADATA_WIDTH = 256,
    localparam bit PARAMETERS_VALID =
        ((ADDR_WIDTH > 0) === 1'b1) && (((^ADDR_WIDTH == 1'b0) || (^ADDR_WIDTH == 1'b1)) === 1'b1) &&
        ((SHELL_DATA_WIDTH > 0) === 1'b1) && (((^SHELL_DATA_WIDTH == 1'b0) || (^SHELL_DATA_WIDTH == 1'b1)) === 1'b1) &&
        ((MEMORY_DATA_WIDTH > 0) === 1'b1) && (((^MEMORY_DATA_WIDTH == 1'b0) || (^MEMORY_DATA_WIDTH == 1'b1)) === 1'b1) &&
        ((NUM_STREAM_INPUTS > 0) === 1'b1) && (((^NUM_STREAM_INPUTS == 1'b0) || (^NUM_STREAM_INPUTS == 1'b1)) === 1'b1) &&
        ((NUM_STREAM_OUTPUTS > 0) === 1'b1) && (((^NUM_STREAM_OUTPUTS == 1'b0) || (^NUM_STREAM_OUTPUTS == 1'b1)) === 1'b1) &&
        ((NUM_LOAD_CHANNELS > 0) === 1'b1) && (((^NUM_LOAD_CHANNELS == 1'b0) || (^NUM_LOAD_CHANNELS == 1'b1)) === 1'b1) &&
        ((NUM_STORE_CHANNELS > 0) === 1'b1) && (((^NUM_STORE_CHANNELS == 1'b0) || (^NUM_STORE_CHANNELS == 1'b1)) === 1'b1) &&
        ((NUM_SCRATCHPAD_CLIENTS > 0) === 1'b1) && (((^NUM_SCRATCHPAD_CLIENTS == 1'b0) || (^NUM_SCRATCHPAD_CLIENTS == 1'b1)) === 1'b1) &&
        ((NUM_DMA_INGRESS_CHANNELS > 0) === 1'b1) && (((^NUM_DMA_INGRESS_CHANNELS == 1'b0) || (^NUM_DMA_INGRESS_CHANNELS == 1'b1)) === 1'b1) &&
        ((NUM_DMA_EGRESS_CHANNELS > 0) === 1'b1) && (((^NUM_DMA_EGRESS_CHANNELS == 1'b0) || (^NUM_DMA_EGRESS_CHANNELS == 1'b1)) === 1'b1) &&
        ((CONTEXT_DEPTH > 0) === 1'b1) && (((^CONTEXT_DEPTH == 1'b0) || (^CONTEXT_DEPTH == 1'b1)) === 1'b1) &&
        ((CONFIG_WORD_COUNT > 0) === 1'b1) && (((^CONFIG_WORD_COUNT == 1'b0) || (^CONFIG_WORD_COUNT == 1'b1)) === 1'b1) &&
        ((COMMAND_QUEUE_DEPTH > 0) === 1'b1) && (((^COMMAND_QUEUE_DEPTH == 1'b0) || (^COMMAND_QUEUE_DEPTH == 1'b1)) === 1'b1) &&
        ((READ_DATA_FIFO_DEPTH > 0) === 1'b1) && (((^READ_DATA_FIFO_DEPTH == 1'b0) || (^READ_DATA_FIFO_DEPTH == 1'b1)) === 1'b1) &&
        ((WRITE_DATA_FIFO_DEPTH > 0) === 1'b1) && (((^WRITE_DATA_FIFO_DEPTH == 1'b0) || (^WRITE_DATA_FIFO_DEPTH == 1'b1)) === 1'b1) &&
        ((COMPLETION_QUEUE_DEPTH > 0) === 1'b1) && (((^COMPLETION_QUEUE_DEPTH == 1'b0) || (^COMPLETION_QUEUE_DEPTH == 1'b1)) === 1'b1) &&
        ((EVENT_QUEUE_DEPTH > 0) === 1'b1) && (((^EVENT_QUEUE_DEPTH == 1'b0) || (^EVENT_QUEUE_DEPTH == 1'b1)) === 1'b1) &&
        ((MAX_OUTSTANDING_READS > 0) === 1'b1) && (((^MAX_OUTSTANDING_READS == 1'b0) || (^MAX_OUTSTANDING_READS == 1'b1)) === 1'b1) &&
        ((MAX_OUTSTANDING_WRITES > 0) === 1'b1) && (((^MAX_OUTSTANDING_WRITES == 1'b0) || (^MAX_OUTSTANDING_WRITES == 1'b1)) === 1'b1) &&
        ((COUNT_WIDTH > 0) === 1'b1) && (((^COUNT_WIDTH == 1'b0) || (^COUNT_WIDTH == 1'b1)) === 1'b1) &&
        ((MAX_ELEMENT_BYTES > 0) === 1'b1) && (((^MAX_ELEMENT_BYTES == 1'b0) || (^MAX_ELEMENT_BYTES == 1'b1)) === 1'b1) &&
        ((NUM_PROTECTION_REGIONS > 0) === 1'b1) && (((^NUM_PROTECTION_REGIONS == 1'b0) || (^NUM_PROTECTION_REGIONS == 1'b1)) === 1'b1) &&
        ((NUM_BUFFER_ROLES > 0) === 1'b1) && (((^NUM_BUFFER_ROLES == 1'b0) || (^NUM_BUFFER_ROLES == 1'b1)) === 1'b1) &&
        ((NUM_EVENTS > 0) === 1'b1) && (((^NUM_EVENTS == 1'b0) || (^NUM_EVENTS == 1'b1)) === 1'b1) &&
        ((OWNER_ID_WIDTH > 0) === 1'b1) && (((^OWNER_ID_WIDTH == 1'b0) || (^OWNER_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((KERNEL_ID_WIDTH > 0) === 1'b1) && (((^KERNEL_ID_WIDTH == 1'b0) || (^KERNEL_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((PACKAGE_ID_WIDTH > 0) === 1'b1) && (((^PACKAGE_ID_WIDTH == 1'b0) || (^PACKAGE_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((CONTEXT_VERSION_WIDTH > 0) === 1'b1) && (((^CONTEXT_VERSION_WIDTH == 1'b0) || (^CONTEXT_VERSION_WIDTH == 1'b1)) === 1'b1) &&
        ((COMMAND_ID_WIDTH > 0) === 1'b1) && (((^COMMAND_ID_WIDTH == 1'b0) || (^COMMAND_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((DESCRIPTOR_GENERATION_WIDTH > 0) === 1'b1) && (((^DESCRIPTOR_GENERATION_WIDTH == 1'b0) || (^DESCRIPTOR_GENERATION_WIDTH == 1'b1)) === 1'b1) &&
        ((ALLOCATION_GENERATION_WIDTH > 0) === 1'b1) && (((^ALLOCATION_GENERATION_WIDTH == 1'b0) || (^ALLOCATION_GENERATION_WIDTH == 1'b1)) === 1'b1) &&
        ((EXECUTION_EPOCH_WIDTH > 0) === 1'b1) && (((^EXECUTION_EPOCH_WIDTH == 1'b0) || (^EXECUTION_EPOCH_WIDTH == 1'b1)) === 1'b1) &&
        ((SPACE_ID_WIDTH > 0) === 1'b1) && (((^SPACE_ID_WIDTH == 1'b0) || (^SPACE_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((STREAM_ID_WIDTH > 0) === 1'b1) && (((^STREAM_ID_WIDTH == 1'b0) || (^STREAM_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((REGION_ID_WIDTH > 0) === 1'b1) && (((^REGION_ID_WIDTH == 1'b0) || (^REGION_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((BUFFER_ID_WIDTH > 0) === 1'b1) && (((^BUFFER_ID_WIDTH == 1'b0) || (^BUFFER_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((DATATYPE_WIDTH > 0) === 1'b1) && (((^DATATYPE_WIDTH == 1'b0) || (^DATATYPE_WIDTH == 1'b1)) === 1'b1) &&
        ((PRIORITY_WIDTH > 0) === 1'b1) && (((^PRIORITY_WIDTH == 1'b0) || (^PRIORITY_WIDTH == 1'b1)) === 1'b1) &&
        ((TRANSFER_TIMEOUT_CYCLES > 0) === 1'b1) && (((^TRANSFER_TIMEOUT_CYCLES == 1'b0) || (^TRANSFER_TIMEOUT_CYCLES == 1'b1)) === 1'b1) &&
        ((CANCEL_TIMEOUT_CYCLES > 0) === 1'b1) && (((^CANCEL_TIMEOUT_CYCLES == 1'b0) || (^CANCEL_TIMEOUT_CYCLES == 1'b1)) === 1'b1) &&
        ((TILE_ID_WIDTH > 0) === 1'b1) && (((^TILE_ID_WIDTH == 1'b0) || (^TILE_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((ARCH_VERSION_WIDTH > 0) === 1'b1) && (((^ARCH_VERSION_WIDTH == 1'b0) || (^ARCH_VERSION_WIDTH == 1'b1)) === 1'b1) &&
        ((CAPABILITY_ID_WIDTH > 0) === 1'b1) && (((^CAPABILITY_ID_WIDTH == 1'b0) || (^CAPABILITY_ID_WIDTH == 1'b1)) === 1'b1) &&
        ((PREDICATE_WIDTH > 0) === 1'b1) && (((^PREDICATE_WIDTH == 1'b0) || (^PREDICATE_WIDTH == 1'b1)) === 1'b1) &&
        ((PREDICATE_METADATA_WIDTH > 0) === 1'b1) && (((^PREDICATE_METADATA_WIDTH == 1'b0) || (^PREDICATE_METADATA_WIDTH == 1'b1)) === 1'b1) &&
        ((CONFIG_DATA_WIDTH > 0) === 1'b1) && (((^CONFIG_DATA_WIDTH == 1'b0) || (^CONFIG_DATA_WIDTH == 1'b1)) === 1'b1) &&
        ((CONTEXT_CHECKSUM_WIDTH > 0) === 1'b1) && (((^CONTEXT_CHECKSUM_WIDTH == 1'b0) || (^CONTEXT_CHECKSUM_WIDTH == 1'b1)) === 1'b1) &&
        ((CONFIG_QUEUE_DEPTH > 0) === 1'b1) && (((^CONFIG_QUEUE_DEPTH == 1'b0) || (^CONFIG_QUEUE_DEPTH == 1'b1)) === 1'b1) &&
        ((RUNTIME_TAG_WIDTH > 0) === 1'b1) && (((^RUNTIME_TAG_WIDTH == 1'b0) || (^RUNTIME_TAG_WIDTH == 1'b1)) === 1'b1) &&
        ((STALL_REASON_WIDTH > 0) === 1'b1) && (((^STALL_REASON_WIDTH == 1'b0) || (^STALL_REASON_WIDTH == 1'b1)) === 1'b1) &&
        ((ERROR_CODE_WIDTH > 0) === 1'b1) && (((^ERROR_CODE_WIDTH == 1'b0) || (^ERROR_CODE_WIDTH == 1'b1)) === 1'b1) &&
        ((TRACE_WIDTH > 0) === 1'b1) && (((^TRACE_WIDTH == 1'b0) || (^TRACE_WIDTH == 1'b1)) === 1'b1) &&
        ((EVENT_WIDTH > 0) === 1'b1) && (((^EVENT_WIDTH == 1'b0) || (^EVENT_WIDTH == 1'b1)) === 1'b1) &&
        ((DATA_METADATA_WIDTH > 0) === 1'b1) && (((^DATA_METADATA_WIDTH == 1'b0) || (^DATA_METADATA_WIDTH == 1'b1)) === 1'b1) &&
        ((SUPPORT_2D === 0) || (SUPPORT_2D === 1)) &&
        ((SUPPORT_3D === 0) || (SUPPORT_3D === 1)) &&
        ((SUPPORT_CIRCULAR === 0) || (SUPPORT_CIRCULAR === 1)) &&
        ((SUPPORT_GATHER === 0) || (SUPPORT_GATHER === 1)) &&
        ((SUPPORT_SCATTER === 0) || (SUPPORT_SCATTER === 1)) &&
        ((SUPPORT_ATOMICS === 0) || (SUPPORT_ATOMICS === 1)) &&
        ((SUPPORT_LOCAL_COPY === 0) || (SUPPORT_LOCAL_COPY === 1)) &&
        ((SUPPORT_UNALIGNED === 0) || (SUPPORT_UNALIGNED === 1)) &&
        ((SUPPORT_WIDTH_CONVERSION === 0) || (SUPPORT_WIDTH_CONVERSION === 1)) &&
        ((SUPPORT_ELEMENT_CONVERSION === 0) || (SUPPORT_ELEMENT_CONVERSION === 1)) &&
        ((SUPPORT_EVENT_START === 0) || (SUPPORT_EVENT_START === 1)) &&
        ((SUPPORT_COMMAND_CHAINING === 0) || (SUPPORT_COMMAND_CHAINING === 1)) &&
        ((SUPPORT_DOUBLE_BUFFER === 0) || (SUPPORT_DOUBLE_BUFFER === 1)) &&
        ((SUPPORT_MULTICAST === 0) || (SUPPORT_MULTICAST === 1)) &&
        ((SUPPORT_DIRECT_MEMORY_PROXY === 0) || (SUPPORT_DIRECT_MEMORY_PROXY === 1)) &&
        ((SUPPORT_CANCELLATION === 0) || (SUPPORT_CANCELLATION === 1)) &&
        ((ASYNC_SCRATCHPAD_CLOCK === 0) || (ASYNC_SCRATCHPAD_CLOCK === 1)) &&
        ((ASYNC_DMA_CLOCK === 0) || (ASYNC_DMA_CLOCK === 1)) &&
        ((ASYNC_RESET === 0) || (ASYNC_RESET === 1)) &&
        ((SUPPORT_CONTEXT_CHECKSUM === 0) || (SUPPORT_CONTEXT_CHECKSUM === 1)) &&
        ((CONFIG_ASYNC === 0) || (CONFIG_ASYNC === 1)) &&
        ((SUPPORT_TRACE === 0) || (SUPPORT_TRACE === 1)) &&
        ((SUPPORT_RETENTION === 0) || (SUPPORT_RETENTION === 1)) &&
        ((SUPPORT_POWER_OFF === 0) || (SUPPORT_POWER_OFF === 1)) &&
        ((COMMAND_PROTECTION === 0) || (COMMAND_PROTECTION === 1) || (COMMAND_PROTECTION === 2))
            &&
        ((FIFO_PROTECTION === 0) || (FIFO_PROTECTION === 1) || (FIFO_PROTECTION === 2)) &&
        ((CONTROL_PROTECTION === 0) || (CONTROL_PROTECTION === 1) || (CONTROL_PROTECTION === 2))
            &&
        ((CONTEXT_PROTECTION === 0) || (CONTEXT_PROTECTION === 1) || (CONTEXT_PROTECTION === 2))
            &&
        ((SHELL_DATA_WIDTH >= 8 && SHELL_DATA_WIDTH <= 256 && SHELL_DATA_WIDTH % 8 == 0) === 1'b1)
            &&
        (((SHELL_DATA_WIDTH / 8) & (SHELL_DATA_WIDTH / 8 - 1)) == 0) &&
        ((MEMORY_DATA_WIDTH >= 8 && MEMORY_DATA_WIDTH <= 256 && MEMORY_DATA_WIDTH % 8 == 0) ===
            1'b1) &&
        (((MEMORY_DATA_WIDTH / 8) & (MEMORY_DATA_WIDTH / 8 - 1)) == 0) &&
        ((NUM_LOAD_CHANNELS <= 8) === 1'b1) &&
        ((NUM_STORE_CHANNELS <= 8) === 1'b1) &&
        ((NUM_SCRATCHPAD_CLIENTS <= 8) === 1'b1) &&
        ((NUM_DMA_INGRESS_CHANNELS <= 8) === 1'b1) &&
        ((NUM_DMA_EGRESS_CHANNELS <= 8) === 1'b1) &&
        ((NUM_STREAM_INPUTS <= 8) === 1'b1) &&
        ((NUM_STREAM_OUTPUTS <= 8) === 1'b1) &&
        ((TILE_ID >= 0) === 1'b1) && (((^TILE_ID == 1'b0) || (^TILE_ID == 1'b1)) === 1'b1) &&
        ((INPUT_BUFFER_DEPTH >= 0) === 1'b1) && (((^INPUT_BUFFER_DEPTH == 1'b0) || (^INPUT_BUFFER_DEPTH == 1'b1)) === 1'b1) &&
        ((OUTPUT_BUFFER_DEPTH >= 0) === 1'b1) && (((^OUTPUT_BUFFER_DEPTH == 1'b0) || (^OUTPUT_BUFFER_DEPTH == 1'b1)) === 1'b1) &&
        ((SUPPORT_WIDTH_CONVERSION == 1 || SHELL_DATA_WIDTH == MEMORY_DATA_WIDTH) === 1'b1) &&
        (((MAX_ELEMENT_BYTES & (MAX_ELEMENT_BYTES - 1)) == 0) === 1'b1) &&
        ((MAX_ELEMENT_BYTES <= (SHELL_DATA_WIDTH > MEMORY_DATA_WIDTH ?
            SHELL_DATA_WIDTH : MEMORY_DATA_WIDTH) / 8) === 1'b1) &&
        ((ADDR_WIDTH >= $clog2(MAX_ELEMENT_BYTES > 0 ? MAX_ELEMENT_BYTES : 1)) === 1'b1) &&
        ((128'(NUM_PROTECTION_REGIONS) <= (128'd1 << REGION_ID_WIDTH)) === 1'b1) &&
        ((128'(NUM_BUFFER_ROLES) <= (128'd1 << BUFFER_ID_WIDTH)) === 1'b1) &&
        ((SUPPORT_DOUBLE_BUFFER == 0 || NUM_BUFFER_ROLES >= 2) === 1'b1) &&
        ((CONFIG_DATA_WIDTH >= 8 && CONFIG_DATA_WIDTH % 8 == 0) === 1'b1) &&
        ((CONFIG_ASYNC == 0 || CONFIG_QUEUE_DEPTH >= 2) === 1'b1) &&
        ((128'(TILE_ID) >> TILE_ID_WIDTH) === 128'b0) &&
        ((COUNT_WIDTH <= 32 && ADDR_WIDTH <= 64 && EXECUTION_EPOCH_WIDTH <= 32) === 1'b1) &&
        ((128'(CONFIG_WORD_COUNT) * 128'(CONFIG_DATA_WIDTH) < 128'd2147483647) === 1'b1) &&
        ((128'(NUM_LOAD_CHANNELS + NUM_STORE_CHANNELS) * 128'(COMMAND_QUEUE_DEPTH) *
            (128'(ADDR_WIDTH) * 12 + 128'(DATA_METADATA_WIDTH) + 2048) <
            128'd2147483647) === 1'b1),
    localparam int A = PARAMETERS_VALID ? ADDR_WIDTH : 1,
    localparam int D = PARAMETERS_VALID ? SHELL_DATA_WIDTH : 8,
    localparam int MD = PARAMETERS_VALID ? MEMORY_DATA_WIDTH : 8,
    localparam int ED = D > MD ? D : MD,
    localparam int SY = D / 8,
    localparam int MY = MD / 8,
    localparam int EY = ED / 8,
    localparam int NI = PARAMETERS_VALID ? NUM_STREAM_INPUTS : 1,
    localparam int NO = PARAMETERS_VALID ? NUM_STREAM_OUTPUTS : 1,
    localparam int NL = PARAMETERS_VALID ? NUM_LOAD_CHANNELS : 1,
    localparam int NS = PARAMETERS_VALID ? NUM_STORE_CHANNELS : 1,
    localparam int NM = PARAMETERS_VALID ? NUM_SCRATCHPAD_CLIENTS : 1,
    localparam int NDI = PARAMETERS_VALID ? NUM_DMA_INGRESS_CHANNELS : 1,
    localparam int NDO = PARAMETERS_VALID ? NUM_DMA_EGRESS_CHANNELS : 1,
    localparam int H = NL + NS,
    localparam int HCI = $clog2(H),
    localparam int LCI = NL > 1 ? $clog2(NL) : 1,
    localparam int SCI = NS > 1 ? $clog2(NS) : 1,
    localparam int CHANNEL_COUNT = NI > NO ? NI : NO,
    localparam int DMA_CHANNEL_COUNT = NDI > NDO ? NDI : NDO,
    localparam int ENDPOINT_COUNT = CHANNEL_COUNT > DMA_CHANNEL_COUNT ?
        CHANNEL_COUNT : DMA_CHANNEL_COUNT,
    localparam int MAX_ENDPOINTS = ENDPOINT_COUNT > NM ? ENDPOINT_COUNT : NM,
    localparam int CH = MAX_ENDPOINTS > 1 ? $clog2(MAX_ENDPOINTS) : 1,
    localparam int C = PARAMETERS_VALID ? COUNT_WIDTH : 1,
    localparam int NC = PARAMETERS_VALID ? CONTEXT_DEPTH : 1,
    localparam int CI = NC > 1 ? $clog2(NC) : 1,
    localparam int N = PARAMETERS_VALID ? CONFIG_WORD_COUNT : 1,
    localparam int W = PARAMETERS_VALID ? CONFIG_DATA_WIDTH : 8,
    localparam int IM = N * W,
    localparam int WI = N > 1 ? $clog2(N) : 1,
    localparam int BY = W / 8,
    localparam int Q = PARAMETERS_VALID ? COMMAND_QUEUE_DEPTH : 1,
    localparam int OC = $clog2(Q + 1),
    localparam int NR = PARAMETERS_VALID ? NUM_PROTECTION_REGIONS : 1,
    localparam int NB = PARAMETERS_VALID ? NUM_BUFFER_ROLES : 1,
    localparam int NE = PARAMETERS_VALID ? NUM_EVENTS : 1,
    localparam int EI = NE > 1 ? $clog2(NE) : 1,
    localparam int RI = PARAMETERS_VALID ? REGION_ID_WIDTH : 1,
    localparam int BU = PARAMETERS_VALID ? BUFFER_ID_WIDTH : 1,
    localparam int O = PARAMETERS_VALID ? OWNER_ID_WIDTH : 1,
    localparam int K = PARAMETERS_VALID ? KERNEL_ID_WIDTH : 1,
    localparam int PK = PARAMETERS_VALID ? PACKAGE_ID_WIDTH : 1,
    localparam int V = PARAMETERS_VALID ? CONTEXT_VERSION_WIDTH : 1,
    localparam int J = PARAMETERS_VALID ? COMMAND_ID_WIDTH : 1,
    localparam int DG = PARAMETERS_VALID ? DESCRIPTOR_GENERATION_WIDTH : 1,
    localparam int AL = PARAMETERS_VALID ? ALLOCATION_GENERATION_WIDTH : 1,
    localparam int EP = PARAMETERS_VALID ? EXECUTION_EPOCH_WIDTH : 1,
    localparam int SP = PARAMETERS_VALID ? SPACE_ID_WIDTH : 1,
    localparam int ST = PARAMETERS_VALID ? STREAM_ID_WIDTH : 1,
    localparam int DT = PARAMETERS_VALID ? DATATYPE_WIDTH : 1,
    localparam int PR = PARAMETERS_VALID ? PRIORITY_WIDTH : 1,
    localparam int TW = PARAMETERS_VALID ? $clog2(64'(TRANSFER_TIMEOUT_CYCLES) + 1) : 1,
    localparam int CT = PARAMETERS_VALID ? $clog2(64'(CANCEL_TIMEOUT_CYCLES) + 1) : 1,
    localparam int LOG = $clog2(EY),
    localparam int SZ = LOG > 0 ? $clog2(LOG + 1) : 1,
    localparam int MSZ = MY > 1 ? $clog2($clog2(MY) + 1) : 1,
    localparam int NN = MAX_OUTSTANDING_READS > MAX_OUTSTANDING_WRITES ?
        MAX_OUTSTANDING_READS : MAX_OUTSTANDING_WRITES,
    localparam int SI = PARAMETERS_VALID && NN > 1 ? $clog2(NN) : 1,
    localparam int SG = 64,
    localparam int FI = $clog2(EY + 1),
    localparam int AT = EP + SG + SI + FI,
    localparam int MT = HCI + AT,
    localparam int MBW = $clog2(MY + 1),
    localparam int BC = 2 * C + LOG + 2,
    localparam int VW = A > 2 * C + LOG + 1 ? A : 2 * C + LOG + 1,
    localparam int VC = 2 * C,
    localparam int M = PARAMETERS_VALID ? DATA_METADATA_WIDTH : 1,
    localparam int E = PARAMETERS_VALID ? EVENT_WIDTH : 1,
    localparam int TI = PARAMETERS_VALID ? TILE_ID_WIDTH : 1,
    localparam int AV = PARAMETERS_VALID ? ARCH_VERSION_WIDTH : 1,
    localparam int CP = PARAMETERS_VALID ? CAPABILITY_ID_WIDTH : 1,
    localparam int BI = PARAMETERS_VALID ? INPUT_BUFFER_DEPTH : 1,
    localparam int BO = PARAMETERS_VALID ? OUTPUT_BUFFER_DEPTH : 1,
    localparam int P = PARAMETERS_VALID ? PREDICATE_WIDTH : 1,
    localparam int PM = PARAMETERS_VALID ? PREDICATE_METADATA_WIDTH : 1,
    localparam int PI = PARAMETERS_VALID ? PREDICATE_INPUT_PORTS : 1,
    localparam int PO = PARAMETERS_VALID ? PREDICATE_OUTPUT_PORTS : 1,
    localparam int INE = PARAMETERS_VALID ? EVENT_INPUT_PORTS : 1,
    localparam int EO = PARAMETERS_VALID ? EVENT_OUTPUT_PORTS : 1,
    localparam int T = PARAMETERS_VALID ? RUNTIME_TAG_WIDTH : 1,
    localparam int S = PARAMETERS_VALID ? STALL_REASON_WIDTH : 1,
    localparam int ER = PARAMETERS_VALID ? ERROR_CODE_WIDTH : 1,
    localparam int TR = PARAMETERS_VALID ? TRACE_WIDTH : 1,
    localparam int IDW = (J) + (DG) + (O) + (K) + (PK) + (CI) + (V) + (AL) + (EP),
    localparam int MOW = (3) + (3) + (LCI) + (SCI) + (2),
    localparam int ENW = (SP) + (CH) + (RI) + (DG) + (1) + (BU) + (DG) + (A) + (A) + (A) + (A) +
        (A),
    localparam int FOW = (SZ) + (SZ) + (SZ) + (DT) + (1) + (1) + (1) + (1) + (1) + (3),
    localparam int EVW = (2) + (NE) + (J) + (DG) + (1) + (EI) + (1) + (J) + (DG),
    localparam int CTW = (C) + (C) + (PR) + (TW) + (1) + (C) + (8),
    localparam int RGW = (1) + (DG) + (SP) + (A) + (A + 1) + (O) + (K) + (AL) + (1) + (1) + (1) +
        (1) + (1 << CH) + (NB),
    localparam int BUW = (1) + (DG) + (3) + (SP) + (RI) + (A) + (A + 1) + (O) + (K) + (PK) + (CI) +
        (AL),
    localparam int DESC = IDW + MOW + 2 * ENW + FOW + EVW + CTW,
    localparam int CONTEXT_BITS = 8 + PK + AL + NL + NS + NR + 2 + DESC,
    localparam int STREAM_BITS = CI + V + IDW + 2 * SY + DT + ST + 6 + 2 * SZ,
    localparam int EVENT_BITS = 3 + CI + K + EI + 16 + IDW + 1 + 32,
    parameter INPUT_ELASTIC_MASK = {NI{1'b1}},
    parameter OUTPUT_ELASTIC_MASK = {NO{1'b1}}
) (
    input wire i_enable,
    input wire i_dynamic,
    input wire [DESC-1:0] i_descriptor,
    input wire [O-1:0] i_owner,
    input wire [K-1:0] i_kernel,
    input wire [PK-1:0] i_package,
    input wire [AL-1:0] i_allocation,
    input wire [CI-1:0] i_context,
    input wire [V-1:0] i_version,
    input wire [EP-1:0] i_epoch,
    input wire [NL-1:0] i_load_mask,
    input wire [NS-1:0] i_store_mask,
    input wire [NR-1:0] i_region_mask,
    input wire [NR*RGW-1:0] i_regions,
    input wire [NB*BUW-1:0] i_buffers,
    output logic [7:0] o_code,
    output wire [A:0] o_source_low,
    output wire [A+1:0] o_source_limit,
    output wire [A:0] o_destination_low,
    output wire [A+1:0] o_destination_limit
);
    import mst_pkg::*;
    // Parameter-dependent records. Python layout.py publishes the same
    // LSB-first field catalog; only enums belong to the shared package.
    typedef struct packed {
        logic [EP-1:0] epoch;
        logic [AL-1:0] allocation;
        logic [V-1:0] version;
        logic [CI-1:0] context_id;
        logic [PK-1:0] package_id;
        logic [K-1:0] kernel;
        logic [O-1:0] owner;
        logic [DG-1:0] generation;
        logic [J-1:0] command;
    } identity_t;

    localparam int IDENTITY_BITS = $bits(identity_t);

    typedef struct packed {
        logic [1:0] index_log2;
        logic [SCI-1:0] store_channel;
        logic [LCI-1:0] load_channel;
        logic [2:0] address_mode;
        logic [2:0] transfer;
    } mode_t;

    localparam int MODE_BITS = $bits(mode_t);

    typedef struct packed {
        logic [A-1:0] index_base;
        logic [A-1:0] plane_stride;
        logic [A-1:0] outer_stride;
        logic [A-1:0] inner_stride;
        logic [A-1:0] base;
        logic [DG-1:0] buffer_generation;
        logic [BU-1:0] buffer_id;
        logic buffer_enable;
        logic [DG-1:0] region_generation;
        logic [RI-1:0] region_id;
        logic [CH-1:0] channel;
        logic [SP-1:0] space;
    } endpoint_t;

    localparam int ENDPOINT_BITS = $bits(endpoint_t);

    typedef struct packed {
        logic [2:0] atomic_op;
        logic byte_swap;
        logic eos;
        logic reverse;
        logic saturate;
        logic signed_mode;
        logic [DT-1:0] datatype;
        logic [SZ-1:0] lane_log2;
        logic [SZ-1:0] destination_log2;
        logic [SZ-1:0] source_log2;
    } format_t;

    localparam int FORMAT_BITS = $bits(format_t);

    typedef struct packed {
        logic [DG-1:0] chain_generation;
        logic [J-1:0] chain_command;
        logic chain_enable;
        logic [EI-1:0] completion_id;
        logic completion_enable;
        logic [DG-1:0] dependency_generation;
        logic [J-1:0] dependency;
        logic [NE-1:0] mask;
        logic [1:0] start;
    } events_t;

    localparam int EVENTS_BITS = $bits(events_t);

    typedef struct packed {
        logic [7:0] multicast_mask;
        logic [C-1:0] plane_count;
        logic cancelable;
        logic [TW-1:0] timeout;
        logic [PR-1:0] priority_hint;
        logic [C-1:0] outer_count;
        logic [C-1:0] inner_count;
    } control_t;

    localparam int CONTROL_BITS = $bits(control_t);

    typedef struct packed {
        logic [NB-1:0] buffer_mask;
        logic [1<<CH-1:0] channel_mask;
        logic shared_read;
        logic dma_enable;
        logic write_enable;
        logic read_enable;
        logic [AL-1:0] allocation;
        logic [K-1:0] kernel;
        logic [O-1:0] owner;
        logic [A+1-1:0] limit;
        logic [A-1:0] base;
        logic [SP-1:0] space;
        logic [DG-1:0] generation;
        logic valid;
    } region_t;

    localparam int REGION_BITS = $bits(region_t);

    typedef struct packed {
        logic [AL-1:0] allocation;
        logic [CI-1:0] context_id;
        logic [PK-1:0] package_id;
        logic [K-1:0] kernel;
        logic [O-1:0] owner;
        logic [A+1-1:0] limit;
        logic [A-1:0] base;
        logic [RI-1:0] region_id;
        logic [SP-1:0] space;
        logic [2:0] state;
        logic [DG-1:0] generation;
        logic valid;
    } buffer_t;

    localparam int BUFFER_BITS = $bits(buffer_t);

    typedef struct packed {
        control_t control;
        events_t events;
        format_t format;
        endpoint_t destination;
        endpoint_t source;
        mode_t mode;
        identity_t identity;
    } descriptor_t;

    localparam int DESCRIPTOR_BITS = $bits(descriptor_t);

    typedef struct packed {
        logic [SZ-1:0] lane_log2;
        logic [SZ-1:0] element_log2;
        logic error;
        logic eos;
        logic row_last;
        logic row_first;
        logic last;
        logic first;
        logic [ST-1:0] channel;
        logic [DT-1:0] datatype;
        logic [SY-1:0] lanes;
        logic [SY-1:0] keep;
        identity_t identity;
        logic [V-1:0] version;
        logic [CI-1:0] context_id;
    } stream_t;

    typedef struct packed {
        logic [31:0] payload;
        logic error;
        identity_t identity;
        logic [15:0] sequence_id;
        logic [EI-1:0] id;
        logic [K-1:0] kernel;
        logic [CI-1:0] context_id;
        logic [2:0] kind;
    } event_t;

    typedef struct packed {
        descriptor_t descriptor;
        logic [NR-1:0] regions;
        logic [NS-1:0] stores;
        logic [NL-1:0] loads;
        logic terminal;
        logic automatic_command;
        logic [AL-1:0] allocation;
        logic [PK-1:0] package_id;
        logic [7:0] schema;
    } context_t;

    typedef struct packed {
        logic effects_unknown;
        logic partial;
        logic [2*C-1:0] elements;
        logic [BC-1:0] bytes_written;
        logic [BC-1:0] bytes_read;
        logic [7:0] code;
        logic [1:0] status;
        logic [HCI-1:0] channel;
        identity_t identity;
    } completion_t;

    descriptor_t d;
    assign d = i_descriptor;
    wire [SZ-1:0] source_size = d.format.source_log2 + d.format.lane_log2;
    wire [SZ-1:0] destination_size = d.format.destination_log2 + d.format.lane_log2;
    wire [A-1:0] source_step = d.mode.address_mode == MST_ADDR_LINEAR ?
        A'(64'd1 << source_size) : d.source.inner_stride;
    wire [A-1:0] destination_step = d.mode.address_mode == MST_ADDR_LINEAR ?
        A'(64'd1 << destination_size) : d.destination.inner_stride;
    // Spec 7.6.1 circular addressing: the endpoint outer_stride holds a
    // power-of-two byte window. The ring is base with its window bits cleared;
    // each element starts at ring | ((base + k*inner_stride) & (window-1)).
    wire circular = SUPPORT_CIRCULAR == 1 && d.mode.address_mode == MST_ADDR_CIRCULAR;
    wire [A-1:0] source_ring = d.source.base & ~(d.source.outer_stride - 1'b1);
    wire [A-1:0] destination_ring = d.destination.base & ~(d.destination.outer_stride - 1'b1);
    // Spec 10.8.2 3D transfers: planes repeat the 2D rectangle at plane_stride.
    // The rectangle bounds extend by the signed (plane_count - 1) * plane_stride.
    wire planar = SUPPORT_3D == 1 && d.mode.address_mode == MST_ADDR_STRIDED_3D;
    wire [2*C-1:0] rows = (2 * C)'(d.control.outer_count) * (2 * C)'(d.control.plane_count);
    wire signed [A+C+2:0] plane_zero = '0;
    wire signed [A-1:0] source_plane_stride = d.source.plane_stride;
    wire signed [A-1:0] destination_plane_stride = d.destination.plane_stride;
    wire signed [A+C+2:0] source_plane_step = source_plane_stride;
    wire signed [A+C+2:0] destination_plane_step = destination_plane_stride;
    wire signed [A+C+2:0] plane_repeats = $signed({{(A + 3) {1'b0}}, d.control.plane_count}) - 1;
    wire signed [A+C+2:0] source_planes = planar ? plane_repeats * source_plane_step : plane_zero;
    wire signed [A+C+2:0] destination_planes = planar ?
        plane_repeats * destination_plane_step : plane_zero;
    // Spec 10.8.3 gather/scatter (mode 5): elements sit at base + index[k] *
    // inner_stride inside the outer_stride byte window, and the unsigned
    // 2^index_log2-byte index table starts at index_base. Gather reads its
    // table on a memory-source load, scatter on a memory-destination store.
    wire indexed = d.mode.address_mode == MST_ADDR_INDEXED;
    wire gather = indexed && SUPPORT_GATHER == 1 &&
        (d.mode.transfer == MST_LOAD_STREAM || d.mode.transfer == MST_MEMORY_TO_DMA);
    wire scatter = indexed && SUPPORT_SCATTER == 1 &&
        (d.mode.transfer == MST_STORE_STREAM || d.mode.transfer == MST_DMA_TO_MEMORY);
    wire [A+1:0] index_bytes = (A + 2)'(d.control.inner_count) << d.mode.index_log2;
    wire [A+1:0] source_window_end = (A + 2)'(d.source.base) + (A + 2)'(d.source.outer_stride);
    wire [A+1:0] destination_window_end = (A + 2)'(d.destination.base) +
        (A + 2)'(d.destination.outer_stride);
    wire [A+1:0] source_table_end = (A + 2)'(d.source.index_base) + index_bytes;
    wire [A+1:0] destination_table_end = (A + 2)'(d.destination.index_base) + index_bytes;
    wire [A:0] source_indexed_low = d.source.index_base < d.source.base ?
        {1'b0, d.source.index_base} : {1'b0, d.source.base};
    wire [A:0] destination_indexed_low = d.destination.index_base < d.destination.base ?
        {1'b0, d.destination.index_base} : {1'b0, d.destination.base};
    wire [A+1:0] source_indexed_limit = source_table_end > source_window_end ?
        source_table_end : source_window_end;
    wire [A+1:0] destination_indexed_limit = destination_table_end > destination_window_end ?
        destination_table_end : destination_window_end;
    wire [A-1:0] index_alignment = A'((64'd1 << d.mode.index_log2) - 1'b1);
    wire [A:0] source_rectangle_low;
    wire [A:0] destination_rectangle_low;
    wire [A:0] source_rectangle_limit;
    wire [A:0] destination_rectangle_limit;
    wire signed [A+C+2:0] source_low3 = $signed({{(C + 2) {1'b0}}, source_rectangle_low}) +
        (source_planes < 0 ? source_planes : plane_zero);
    wire signed [A+C+2:0] source_limit3 = $signed({{(C + 2) {1'b0}}, source_rectangle_limit}) +
        (source_planes > 0 ? source_planes : plane_zero);
    wire signed [A+C+2:0] destination_low3 =
        $signed({{(C + 2) {1'b0}}, destination_rectangle_low}) +
        (destination_planes < 0 ? destination_planes : plane_zero);
    wire signed [A+C+2:0] destination_limit3 =
        $signed({{(C + 2) {1'b0}}, destination_rectangle_limit}) +
        (destination_planes > 0 ? destination_planes : plane_zero);
    wire source_planes_legal = source_low3 >= 0 && source_limit3 <= $signed((A + C + 3)'(1) << A);
    wire destination_planes_legal = destination_low3 >= 0 &&
        destination_limit3 <= $signed((A + C + 3)'(1) << A);
    wire [A:0] source_affine_low = (A + 1)'(source_low3);
    wire [A:0] destination_affine_low = (A + 1)'(destination_low3);
    wire [A:0] source_start_limit = (A + 1)'(source_limit3);
    wire [A:0] destination_start_limit = (A + 1)'(destination_limit3);
    wire source_rectangle_legal;
    wire destination_rectangle_legal;
    wire source_legal = gather || (source_rectangle_legal && source_planes_legal);
    wire destination_legal = scatter ||
        (destination_rectangle_legal && destination_planes_legal);
    assign o_source_low = circular ? {1'b0, source_ring} :
        gather ? source_indexed_low : source_affine_low;
    assign o_destination_low = circular ? {1'b0, destination_ring} :
        scatter ? destination_indexed_low : destination_affine_low;
    assign o_source_limit = circular ? {2'b0, source_ring} + (A + 2)'(d.source.outer_stride) :
        gather ? source_indexed_limit :
        {1'b0, source_start_limit} + (A + 2)'((64'd1 << source_size) - 1'b1);
    assign o_destination_limit = circular ?
        {2'b0, destination_ring} + (A + 2)'(d.destination.outer_stride) :
        scatter ? destination_indexed_limit :
        {1'b0, destination_start_limit} + (A + 2)'((64'd1 << destination_size) - 1'b1);

    // Ask the shared mathematical checker for the rectangle of element starts
    // using byte alignment, then extend by the true element byte count. This
    // reuses its signed arithmetic without weakening its existing aligned users.
    dma_engine_bounds #(.W(A), .C(C), .SIZE_WIDTH(SZ), .MAX_ELEMENT_LOG2(LOG)) u_source (
        .i_enable(i_enable && memory_source(d.mode.transfer)),
        .i_mode(d.mode.address_mode == MST_ADDR_STRIDED_2D || planar ? 2'b10 : 2'b01),
        .i_base(A'(d.source.base)),
        .i_inner_stride(circular ? {A{1'b0}} : source_step),
        .i_outer_stride(A'(d.source.outer_stride)),
        .i_inner_count(C'(d.control.inner_count)),
        .i_outer_count(C'(d.control.outer_count)),
        .i_size({SZ{1'b0}}),
        .o_legal(source_rectangle_legal),
        .o_error(),
        .o_lowest(source_rectangle_low),
        .o_limit(source_rectangle_limit)
    );

    dma_engine_bounds #(.W(A), .C(C), .SIZE_WIDTH(SZ), .MAX_ELEMENT_LOG2(LOG)) u_destination (
        .i_enable(i_enable && memory_destination(d.mode.transfer)),
        .i_mode(d.mode.address_mode == MST_ADDR_STRIDED_2D || planar ? 2'b10 : 2'b01),
        .i_base(A'(d.destination.base)),
        .i_inner_stride(circular ? {A{1'b0}} : destination_step),
        .i_outer_stride(A'(d.destination.outer_stride)),
        .i_inner_count(C'(d.control.inner_count)),
        .i_outer_count(C'(d.control.outer_count)),
        .i_size({SZ{1'b0}}),
        .o_legal(destination_rectangle_legal),
        .o_error(),
        .o_lowest(destination_rectangle_low),
        .o_limit(destination_rectangle_limit)
    );

    // Spec 10.11/9.15 direct memory proxy: a memory endpoint in space
    // MEMORY_PROXY reaches memory beyond the scratchpad through the last
    // scratchpad client port, which the integrator wires to a memory bridge.
    // That port then serves only the proxy space.
    localparam int PROXY_PORT = NM - 1;

    function automatic logic memory_space(input endpoint_t endpoint);
        if (SUPPORT_DIRECT_MEMORY_PROXY == 1 && endpoint.space == MST_SPACE_MEMORY_PROXY)
            return int'(endpoint.channel) == PROXY_PORT;
        return endpoint.space == MST_SPACE_SCRATCHPAD &&
            (SUPPORT_DIRECT_MEMORY_PROXY == 0 || int'(endpoint.channel) < PROXY_PORT);
    endfunction

    // Spec 10.16.5 atomics: lane-wise add/min/max/and/or/xor on a store into
    // memory. Spec 9.15 multicast: extra tile stream outputs for one stream.
    wire atomic = d.format.atomic_op != 3'd0;
    wire atomic_legal = SUPPORT_ATOMICS == 1 && d.format.atomic_op <= 3'd6 &&
        (d.mode.transfer == MST_STORE_STREAM || d.mode.transfer == MST_DMA_TO_MEMORY);
    wire multicast = d.control.multicast_mask != 8'd0;
    wire multicast_legal = SUPPORT_MULTICAST == 1 && !memory_destination(d.mode.transfer) &&
        d.destination.space == MST_SPACE_TILE_STREAM && (32'(d.control.multicast_mask) >> NO) == 0;

    // A legal window is a nonzero power of two no smaller than the element.
    function automatic logic window_ok(input logic [A-1:0] window, input logic [SZ-1:0] size);
        return window != 0 && (window & (window - 1'b1)) == 0 &&
            (A + 1)'(window) >= (A + 1)'(64'd1 << size);
    endfunction

    function automatic logic region_ok(input endpoint_t endpoint,
        input logic write, input logic [A:0] lowest, input logic [A+1:0] limit);
        region_t r;
        logic ok;
        r = '0;
        ok = 1'b0;

        if (int'(endpoint.region_id) < NR) begin
            r = i_regions[endpoint.region_id*RGW+:RGW];
            ok = r.valid && ((i_region_mask >> endpoint.region_id) & 1'b1) &&
                r.generation == endpoint.region_generation && r.space == endpoint.space &&
                r.allocation == d.identity.allocation && lowest >= {1'b0, r.base} &&
                limit <= {1'b0, r.limit} &&
                ((r.channel_mask >> endpoint.channel) & 1'b1) &&
                (!endpoint.buffer_enable || ((r.buffer_mask >> endpoint.buffer_id) & 1'b1)) &&
                (write ? r.write_enable : r.read_enable) &&
                ((!write && r.shared_read) ||
                    (r.owner == d.identity.owner && r.kernel == d.identity.kernel)) &&
                (!(d.mode.transfer == MST_DMA_TO_MEMORY || d.mode.transfer == MST_MEMORY_TO_DMA) ||
                    r.dma_enable);
        end

        return ok;
    endfunction

    function automatic logic buffer_binding_ok(input endpoint_t endpoint,
        input logic [A:0] lowest, input logic [A+1:0] limit);
        buffer_t b;
        logic ok;
        b = '0;
        ok =!endpoint.buffer_enable;

        if (endpoint.buffer_enable && int'(endpoint.buffer_id) < NB) begin
            b = i_buffers[endpoint.buffer_id*BUW+:BUW];
            ok = SUPPORT_DOUBLE_BUFFER == 1 && b.valid && b.space == endpoint.space &&
                b.region_id == endpoint.region_id && lowest >= {1'b0, b.base} &&
                limit <= {1'b0, b.limit} && b.owner == d.identity.owner &&
                b.kernel == d.identity.kernel && b.package_id == d.identity.package_id &&
                b.context_id == d.identity.context_id && b.allocation == d.identity.allocation;
        end

        return ok;
    endfunction

    always @* begin
        logic matrix_ok;
        logic channel_ok;
        logic [A-1:0] source_alignment;
        logic [A-1:0] destination_alignment;
        matrix_ok = 1'b0;
        channel_ok = int'(d.mode.load_channel) < NL && int'(d.mode.store_channel) < NS;
        source_alignment = A'((64'd1 << source_size) - 1'b1);
        destination_alignment = A'((64'd1 << destination_size) - 1'b1);

        case (d.mode.transfer)
            MST_LOAD_STREAM: matrix_ok = memory_space(d.source) &&
                d.destination.space == MST_SPACE_TILE_STREAM;
            MST_STORE_STREAM: matrix_ok = d.source.space == MST_SPACE_TILE_STREAM &&
                memory_space(d.destination);
            MST_LOCAL_COPY: matrix_ok = SUPPORT_LOCAL_COPY == 1 &&
                memory_space(d.source) && memory_space(d.destination);
            MST_DMA_TO_STREAM: matrix_ok = d.source.space == MST_SPACE_DMA_STREAM &&
                d.destination.space == MST_SPACE_TILE_STREAM;
            MST_STREAM_TO_DMA: matrix_ok = d.source.space == MST_SPACE_TILE_STREAM &&
                d.destination.space == MST_SPACE_DMA_STREAM;
            MST_DMA_TO_MEMORY: matrix_ok = d.source.space == MST_SPACE_DMA_STREAM &&
                memory_space(d.destination);
            MST_MEMORY_TO_DMA: matrix_ok = memory_space(d.source) &&
                d.destination.space == MST_SPACE_DMA_STREAM;
            MST_STREAM_FORWARD: matrix_ok = d.source.space == MST_SPACE_TILE_STREAM &&
                d.destination.space == MST_SPACE_TILE_STREAM;
        endcase

        if (memory_source(d.mode.transfer)) channel_ok &= int'(d.source.channel) < NM;
        else if (d.source.space == MST_SPACE_TILE_STREAM) channel_ok &= int'(d.source.channel) < NI;
        else channel_ok &= int'(d.source.channel) < NDI;

        if (memory_destination(d.mode.transfer)) channel_ok &= int'(d.destination.channel) < NM;
        else if (d.destination.space == MST_SPACE_TILE_STREAM)
            channel_ok &= int'(d.destination.channel) < NO;
        else channel_ok &= int'(d.destination.channel) < NDO;

        o_code = MST_OK;

        if (i_enable) begin
            if (!(^{i_descriptor, i_owner, i_kernel, i_package, i_allocation, i_context, i_version,
                i_epoch, i_load_mask, i_store_mask, i_region_mask} === 1'b0 || ^{i_descriptor,
                i_owner, i_kernel, i_package, i_allocation, i_context, i_version, i_epoch,
                i_load_mask, i_store_mask, i_region_mask} === 1'b1))
                o_code = MST_ERR_UNKNOWN;
            else if (d.identity.owner != i_owner || d.identity.kernel != i_kernel ||
                d.identity.package_id != i_package || d.identity.allocation != i_allocation ||
                d.identity.context_id != i_context || d.identity.version != i_version ||
                d.identity.epoch != i_epoch) o_code = MST_ERR_IDENTITY;
            else if (TRUST_STATIC == 1) o_code = MST_OK;
            else if (!matrix_ok || (atomic && !atomic_legal) ||
                (d.mode.address_mode > MST_ADDR_STRIDED_2D && !circular &&
                !planar && !gather && !scatter) || (planar && SUPPORT_2D == 0) ||
                (indexed && (64'd1 << d.mode.index_log2) > MY) ||
                (gather && (A + 1)'(d.source.outer_stride) < (A + 1)'(64'd1 << source_size)) ||
                (scatter && (A + 1)'(d.destination.outer_stride) <
                    (A + 1)'(64'd1 << destination_size)) ||
                (d.mode.address_mode == MST_ADDR_STRIDED_2D && SUPPORT_2D == 0) ||
                (circular && ((memory_source(d.mode.transfer) &&
                    !window_ok(d.source.outer_stride, source_size)) ||
                    (memory_destination(d.mode.transfer) &&
                    !window_ok(d.destination.outer_stride, destination_size)))))
                o_code = MST_ERR_MODE;
            else if (!channel_ok || (multicast && !multicast_legal) ||
                (multicast && ((d.control.multicast_mask >> d.destination.channel) & 1'b1) == 0) ||
                (load_class(d.mode.transfer) &&!ENABLE_LOAD) ||
                ((!load_class(d.mode.transfer) || d.mode.transfer == MST_LOCAL_COPY) &&
                    !ENABLE_STORE) ||
                (load_class(d.mode.transfer) &&
                    ((i_load_mask >> d.mode.load_channel) & 1'b1) == 0) ||
                ((!load_class(d.mode.transfer) || d.mode.transfer == MST_LOCAL_COPY) &&
                    ((i_store_mask >> d.mode.store_channel) & 1'b1) == 0))
                o_code = MST_ERR_CHANNEL;
            else if (d.control.inner_count == 0 || d.control.outer_count == 0 ||
                (d.mode.address_mode != MST_ADDR_STRIDED_2D && !planar &&
                    d.control.outer_count != 1) || (!planar && d.control.plane_count > 1) ||
                (planar && (d.control.plane_count == 0 || rows >> C != 0)))
                o_code = MST_ERR_COUNT;
            else if (int'(d.format.source_log2) + int'(d.format.lane_log2) > LOG ||
                int'(d.format.destination_log2) + int'(d.format.lane_log2) > LOG ||
                (64'd1 << source_size) > MAX_ELEMENT_BYTES ||
                (64'd1 << destination_size) > MAX_ELEMENT_BYTES ||
                (atomic && (64'd1 << destination_size) > MY))
                o_code = MST_ERR_SIZE;
            else if ((SUPPORT_ELEMENT_CONVERSION == 0 &&
                (d.format.source_log2 != d.format.destination_log2 || d.format.byte_swap)) ||
                (atomic && d.format.byte_swap) ||
                d.format.datatype > 1)
                o_code = MST_ERR_FORMAT;
            else if (d.control.timeout > TRANSFER_TIMEOUT_CYCLES ||
                (SUPPORT_CANCELLATION == 0 && d.control.cancelable)) o_code = MST_ERR_RESOURCE;
            else if ((d.events.start != 0 &&
                (SUPPORT_EVENT_START == 0 || d.events.mask == 0)) ||
                (d.events.start == 1 && (d.events.mask & (d.events.mask - 1'b1)) != 0) ||
                (d.events.completion_enable && int'(d.events.completion_id) >= NE) ||
                (d.events.start != 0 && d.events.completion_enable &&
                    ((d.events.mask >> d.events.completion_id) & 1'b1) &&
                    d.events.dependency == d.identity.command &&
                    d.events.dependency_generation == d.identity.generation) ||
                (d.events.chain_enable && (SUPPORT_COMMAND_CHAINING == 0 ||
!d.events.completion_enable ||
                    (d.events.chain_command == d.identity.command &&
                        d.events.chain_generation == d.identity.generation)))) o_code =
                            MST_ERR_EVENT;
            else if ((memory_source(d.mode.transfer) &&
                (!source_legal || o_source_limit > ((A + 2)'(1) << A))) ||
                (memory_destination(d.mode.transfer) &&
                (!destination_legal || o_destination_limit > ((A + 2)'(1) << A))))
                o_code = MST_ERR_BOUNDS;
            else if ((gather && (d.source.index_base & index_alignment) != 0) ||
                (scatter && (d.destination.index_base & index_alignment) != 0) ||
                (SUPPORT_UNALIGNED == 0 || circular || atomic) &&
                ((memory_source(d.mode.transfer) &&
                    ((d.source.base & source_alignment) != 0 ||
                    (source_step & source_alignment) != 0 ||
                    ((d.mode.address_mode == MST_ADDR_STRIDED_2D || planar) &&
                        (d.source.outer_stride & source_alignment) != 0) ||
                    (planar && (d.source.plane_stride & source_alignment) != 0))) ||
                (memory_destination(d.mode.transfer) &&
                    ((d.destination.base & destination_alignment) != 0 ||
                    (destination_step & destination_alignment) != 0 ||
                    ((d.mode.address_mode == MST_ADDR_STRIDED_2D || planar) &&
                        (d.destination.outer_stride & destination_alignment) != 0) ||
                    (planar && (d.destination.plane_stride & destination_alignment) != 0)))))
                o_code = MST_ERR_ALIGNMENT;
            else if ((memory_source(d.mode.transfer) &&
!region_ok(d.source, 1'b0, o_source_low, o_source_limit)) ||
                (memory_destination(d.mode.transfer) &&
!region_ok(d.destination, 1'b1, o_destination_low, o_destination_limit)) ||
                ((scatter || atomic) &&
                    !region_ok(d.destination, 1'b0, o_destination_low, o_destination_limit)))
                o_code = MST_ERR_PERMISSION;
            else if ((d.source.buffer_enable && (!memory_source(d.mode.transfer) ||
!buffer_binding_ok(d.source, o_source_low, o_source_limit))) ||
                (d.destination.buffer_enable && (!memory_destination(d.mode.transfer) ||
!buffer_binding_ok(d.destination, o_destination_low, o_destination_limit))) ||
                (d.source.buffer_enable && d.destination.buffer_enable &&
                    d.source.buffer_id == d.destination.buffer_id)) o_code = MST_ERR_BUFFER;
            else if (d.mode.transfer == MST_LOCAL_COPY &&
                o_source_low < o_destination_limit && o_destination_low < o_source_limit)
                o_code = MST_ERR_OVERLAP;

            for (int side = 0; side < 2; side++) begin
                endpoint_t endpoint;
                buffer_t b;
                endpoint = side == 0 ? d.source : d.destination;
                b = '0;

                if (int'(endpoint.buffer_id) < NB)
                    b = i_buffers[endpoint.buffer_id*BUW+:BUW];

                if (o_code == MST_OK && endpoint.buffer_enable) begin
                    if (i_dynamic) begin
                        if (b.generation != endpoint.buffer_generation ||
                            b.generation >= {DG{1'b1}} - DG'(1)) o_code = MST_ERR_GENERATION;
                        else if (b.state != (side == 0 ? BUFFER_FULL : BUFFER_FREE))
                            o_code = MST_ERR_BUFFER;
                    end else if (endpoint.buffer_generation != b.generation &&
!(d.events.start != 0 &&
                            {1'b0, endpoint.buffer_generation} > {1'b0, b.generation} &&
                            {1'b0, endpoint.buffer_generation} <= {1'b0, b.generation} + (DG +
                                1)'(2)))
                        o_code = MST_ERR_GENERATION;
                end
            end
        end
    end
endmodule
`default_nettype wire
