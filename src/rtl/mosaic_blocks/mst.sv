`timescale 1ns / 1ps
`default_nettype none

module mst #(
    // Explicit enables override the legacy profile without coupling peer FUs.
    parameter ENABLE_LOAD = 1,
    parameter ENABLE_STORE = 1,
    // 0 removes the shell and body performance counters (they read as zero).
    parameter SUPPORT_PERFORMANCE_COUNTERS = 1,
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
    // Spec 8.15 shell options (0 disables): blocked-channel timeout in cycles
    // and the error-episode count that disables the tile.
    parameter CHANNEL_TIMEOUT_CYCLES = 0,
    parameter ERROR_DISABLE_THRESHOLD = 0,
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
    // 1 puts one clock gate at the root of the body clock (body_clock_root.sv). The body then
    // gets no clock while nothing in it can change. 0, the default, keeps the free clock.
    // It changes no result, no cycle and no capability identity.
    parameter ROOT_CLOCK_GATE = 0,
    parameter CONTEXT_PROTECTION = 0,
    parameter EVENT_WIDTH = 256,
    parameter DATA_METADATA_WIDTH = 256,
    localparam bit PARAMETERS_VALID =
        ((ENABLE_LOAD === 0) || (ENABLE_LOAD === 1)) &&
        ((ENABLE_STORE === 0) || (ENABLE_STORE === 1)) &&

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
    input wire i_clk,
    input wire i_rstb,
    input wire i_cfg_clk,
    input wire i_cfg_rstb,
    // Used only when ASYNC_SCRATCHPAD_CLOCK / ASYNC_DMA_CLOCK select a separate domain.
    input wire i_scratchpad_clk,
    input wire i_scratchpad_rstb,
    input wire i_dma_clk,
    input wire i_dma_rstb,
    input wire i_test_enable,
    input wire i_scan_enable,
    output wire o_body_clock_enable,
    output wire o_monitor_clock_enable,
    input wire [NI-1:0] i_data_in_valid,
    output wire [NI-1:0] o_data_in_ready,
    input wire [NI*D-1:0] i_data_in_payload,
    input wire [NI*M-1:0] i_data_in_metadata,
    output wire [NO-1:0] o_data_out_valid,
    input wire [NO-1:0] i_data_out_ready,
    output wire [NO*D-1:0] o_data_out_payload,
    output wire [NO*M-1:0] o_data_out_metadata,
    input wire [PI-1:0] i_predicate_in_valid,
    output wire [PI-1:0] o_predicate_in_ready,
    input wire [PI*P-1:0] i_predicate_in_payload,
    input wire [PI*PM-1:0] i_predicate_in_metadata,
    output wire [PO-1:0] o_predicate_out_valid,
    input wire [PO-1:0] i_predicate_out_ready,
    output wire [PO*P-1:0] o_predicate_out_payload,
    output wire [PO*PM-1:0] o_predicate_out_metadata,
    input wire [INE-1:0] i_event_in_valid,
    output wire [INE-1:0] o_event_in_ready,
    input wire [E*INE-1:0] i_event_in_payload,
    output wire [EO-1:0] o_event_out_valid,
    input wire [EO-1:0] i_event_out_ready,
    output wire [E*EO-1:0] o_event_out_payload,
    input wire i_cfg_request_valid,
    output wire o_cfg_request_ready,
    input wire [2:0] i_cfg_request_command,
    input wire [TI-1:0] i_cfg_request_tile_id,
    input wire [O-1:0] i_cfg_request_owner_id,
    input wire [CI-1:0] i_cfg_request_context_id,
    input wire [WI-1:0] i_cfg_request_word_index,
    input wire [W-1:0] i_cfg_request_write_data,
    input wire [BY-1:0] i_cfg_request_write_strobe,
    input wire [31:0] i_cfg_request_expected_crc,
    input wire [T-1:0] i_cfg_request_tag,
    output wire o_cfg_response_valid,
    input wire i_cfg_response_ready,
    output wire [2:0] o_cfg_response_command,
    output wire [CI-1:0] o_cfg_response_context_id,
    output wire [W-1:0] o_cfg_response_read_data,
    output wire [V-1:0] o_cfg_response_context_version,
    output wire [31:0] o_cfg_response_crc,
    output wire o_cfg_response_error,
    output wire [ER-1:0] o_cfg_response_error_code,
    output wire [T-1:0] o_cfg_response_tag,
    input wire i_runtime_request_valid,
    output wire o_runtime_request_ready,
    input wire [2:0] i_runtime_request_command,
    input wire [O-1:0] i_runtime_request_owner_id,
    input wire [K-1:0] i_runtime_request_kernel_id,
    input wire [CI-1:0] i_runtime_request_context_id,
    input wire [T-1:0] i_runtime_request_tag,
    output wire o_runtime_response_valid,
    input wire i_runtime_response_ready,
    output wire [2:0] o_runtime_response_command,
    output wire [3:0] o_runtime_response_state,
    output wire o_runtime_response_error,
    output wire [ER-1:0] o_runtime_response_error_code,
    output wire [T-1:0] o_runtime_response_tag,
    input wire i_power_request_valid,
    output wire o_power_request_ready,
    input wire [2:0] i_power_request_state,
    output wire o_power_response_valid,
    input wire i_power_response_ready,
    output wire [2:0] o_power_response_state,
    output wire o_power_response_error,
    output wire [ER-1:0] o_power_response_error_code,
    output wire o_body_save,
    input wire i_body_save_done,
    output wire o_body_restore,
    input wire i_body_restore_done,
    output wire o_body_isolate,
    input wire i_body_isolation_ack,
    output wire o_body_power_enable,
    input wire i_body_power_good,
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
    output wire [NC-1:0] o_status_context_valid,
    output wire o_status_busy,
    output wire o_status_idle,
    output wire o_status_quiescent,
    output wire o_status_error,
    output wire o_status_fatal_error,
    output wire [ER-1:0] o_status_error_code,
    input wire i_debug_request_valid,
    output wire o_debug_request_ready,
    input wire i_debug_request_write,
    input wire [O-1:0] i_debug_request_owner_id,
    input wire i_debug_request_privileged,
    input wire [7:0] i_debug_request_address,
    input wire [W-1:0] i_debug_request_write_data,
    input wire [BY-1:0] i_debug_request_write_strobe,
    output wire o_debug_response_valid,
    input wire i_debug_response_ready,
    output wire [W-1:0] o_debug_response_read_data,
    output wire o_debug_response_error,
    output wire o_trace_valid,
    input wire i_trace_ready,
    output wire [TR-1:0] o_trace_data,
    output wire o_completion_overflow,
    output wire o_completion_saturated,
    input wire [NM-1:0] i_scratchpad_conflict,
    input wire i_descriptor_valid,
    input wire i_rejection_ready,
    input wire i_region_valid,
    input wire i_region_response_ready,
    input wire i_buffer_valid,
    input wire i_buffer_response_ready,
    input wire i_cancel_valid,
    input wire i_completion_ready,
    input wire i_drain,
    input wire i_flush,
    input wire i_session_end,
    input wire i_error_clear,
    output wire o_descriptor_ready,
    output wire o_descriptor_accepted,
    output wire o_descriptor_rejected,
    output wire o_rejection_valid,
    output wire o_region_ready,
    output wire o_region_response_valid,
    output wire o_region_response_error,
    output wire o_buffer_ready,
    output wire o_buffer_response_valid,
    output wire o_buffer_response_error,
    output wire o_cancel_ready,
    output wire o_cancel_accepted,
    output wire o_cancel_not_found,
    output wire o_completion_valid,
    output wire o_mst_idle,
    output wire o_mst_quiescent,
    output wire o_drain_done,
    output wire o_flush_completed,
    output wire o_mst_error,
    output wire o_mst_fatal_error,
    output wire o_event_rejected,
    input wire [IDW-1:0] i_descriptor_identity,
    input wire [MOW-1:0] i_descriptor_mode,
    input wire [ENW-1:0] i_descriptor_source,
    input wire [ENW-1:0] i_descriptor_destination,
    input wire [FOW-1:0] i_descriptor_format,
    input wire [EVW-1:0] i_descriptor_events,
    input wire [CTW-1:0] i_descriptor_control,
    output wire [7:0] o_rejection_code,
    output wire [7:0] o_region_response_code,
    output wire [7:0] o_buffer_response_code,
    output wire [7:0] o_mst_error_code,
    output wire [IDW-1:0] o_rejection_identity,
    output wire [IDW-1:0] o_completion_identity,
    input wire [IDW-1:0] i_cancel_identity,
    input wire [RI-1:0] i_region_index,
    input wire [RGW-1:0] i_region_record,
    input wire [BU-1:0] i_buffer_index,
    input wire [BUW-1:0] i_buffer_record,
    output wire [EP-1:0] o_execution_epoch,
    output wire [HCI-1:0] o_completion_channel,
    output wire [1:0] o_completion_status,
    output wire [7:0] o_completion_error_code,
    output wire [BC-1:0] o_completion_bytes_read,
    output wire [BC-1:0] o_completion_bytes_written,
    output wire [2*C-1:0] o_completion_elements,
    output wire o_completion_partial,
    output wire o_completion_effects_unknown,
    output wire [H*OC-1:0] o_command_occupancy,
    output wire [NM-1:0] o_scratchpad_read_valid,
    input wire [NM-1:0] i_scratchpad_read_ready,
    output wire [NM*A-1:0] o_scratchpad_read_address,
    output wire [NM*MSZ-1:0] o_scratchpad_read_size_log2,
    output wire [NM*MT-1:0] o_scratchpad_read_tag,
    output wire [NM*IDW-1:0] o_scratchpad_read_identity,
    output wire [NM*RI-1:0] o_scratchpad_read_region_id,
    output wire [NM*DG-1:0] o_scratchpad_read_generation,
    output wire [NM*PR-1:0] o_scratchpad_read_priority,
    input wire [NM-1:0] i_scratchpad_read_response_valid,
    input wire [NM-1:0] i_scratchpad_read_response_error,
    output wire [NM-1:0] o_scratchpad_read_response_ready,
    input wire [NM*MT-1:0] i_scratchpad_read_response_tag,
    input wire [NM*IDW-1:0] i_scratchpad_read_response_identity,
    input wire [NM*MD-1:0] i_scratchpad_read_response_data,
    output wire [NM-1:0] o_scratchpad_write_valid,
    input wire [NM-1:0] i_scratchpad_write_ready,
    output wire [NM*A-1:0] o_scratchpad_write_address,
    output wire [NM*MSZ-1:0] o_scratchpad_write_size_log2,
    output wire [NM*MT-1:0] o_scratchpad_write_tag,
    output wire [NM*IDW-1:0] o_scratchpad_write_identity,
    output wire [NM*RI-1:0] o_scratchpad_write_region_id,
    output wire [NM*DG-1:0] o_scratchpad_write_generation,
    output wire [NM*PR-1:0] o_scratchpad_write_priority,
    output wire [NM*MD-1:0] o_scratchpad_write_data,
    output wire [NM*MY-1:0] o_scratchpad_write_strobe,
    input wire [NM-1:0] i_scratchpad_write_response_valid,
    input wire [NM-1:0] i_scratchpad_write_response_error,
    output wire [NM-1:0] o_scratchpad_write_response_ready,
    input wire [NM*MT-1:0] i_scratchpad_write_response_tag,
    input wire [NM*IDW-1:0] i_scratchpad_write_response_identity,
    input wire [NM*MBW-1:0] i_scratchpad_write_response_bytes_committed,
    input wire [NDI-1:0] i_dma_in_valid,
    output wire [NDI-1:0] o_dma_in_ready,
    input wire [NDI*D-1:0] i_dma_in_data,
    input wire [NDI*M-1:0] i_dma_in_metadata,
    output wire [NDO-1:0] o_dma_out_valid,
    input wire [NDO-1:0] i_dma_out_ready,
    output wire [NDO*D-1:0] o_dma_out_data,
    output wire [NDO*M-1:0] o_dma_out_metadata
);
    // Declared at module scope: IEEE 1800 constant functions may not live
    // in a generate block.
    function automatic logic [31:0] body_fingerprint();
        logic [31:0] value;
        value = 32'h4d535401;
        value = (value ^ 32'(TILE_ID)) * 32'd16777619;
        value = (value ^ 32'(ADDR_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(SHELL_DATA_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(MEMORY_DATA_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(NUM_STREAM_INPUTS)) * 32'd16777619;
        value = (value ^ 32'(NUM_STREAM_OUTPUTS)) * 32'd16777619;
        value = (value ^ 32'(NUM_LOAD_CHANNELS)) * 32'd16777619;
        value = (value ^ 32'(NUM_STORE_CHANNELS)) * 32'd16777619;
        value = (value ^ 32'(NUM_SCRATCHPAD_CLIENTS)) * 32'd16777619;
        value = (value ^ 32'(NUM_DMA_INGRESS_CHANNELS)) * 32'd16777619;
        value = (value ^ 32'(NUM_DMA_EGRESS_CHANNELS)) * 32'd16777619;
        value = (value ^ 32'(CONTEXT_DEPTH)) * 32'd16777619;
        value = (value ^ 32'(CONFIG_WORD_COUNT)) * 32'd16777619;
        value = (value ^ 32'(COMMAND_QUEUE_DEPTH)) * 32'd16777619;
        value = (value ^ 32'(READ_DATA_FIFO_DEPTH)) * 32'd16777619;
        value = (value ^ 32'(WRITE_DATA_FIFO_DEPTH)) * 32'd16777619;
        value = (value ^ 32'(COMPLETION_QUEUE_DEPTH)) * 32'd16777619;
        value = (value ^ 32'(EVENT_QUEUE_DEPTH)) * 32'd16777619;
        value = (value ^ 32'(MAX_OUTSTANDING_READS)) * 32'd16777619;
        value = (value ^ 32'(MAX_OUTSTANDING_WRITES)) * 32'd16777619;
        value = (value ^ 32'(COUNT_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(MAX_ELEMENT_BYTES)) * 32'd16777619;
        value = (value ^ 32'(NUM_PROTECTION_REGIONS)) * 32'd16777619;
        value = (value ^ 32'(NUM_BUFFER_ROLES)) * 32'd16777619;
        value = (value ^ 32'(NUM_EVENTS)) * 32'd16777619;
        value = (value ^ 32'(OWNER_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(KERNEL_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(PACKAGE_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(CONTEXT_VERSION_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(COMMAND_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(DESCRIPTOR_GENERATION_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(ALLOCATION_GENERATION_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(EXECUTION_EPOCH_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(SPACE_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(STREAM_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(REGION_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(BUFFER_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(DATATYPE_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(PRIORITY_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(TRANSFER_TIMEOUT_CYCLES)) * 32'd16777619;
        value = (value ^ 32'(CANCEL_TIMEOUT_CYCLES)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_2D)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_3D)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_CIRCULAR)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_GATHER)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_SCATTER)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_ATOMICS)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_LOCAL_COPY)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_UNALIGNED)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_WIDTH_CONVERSION)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_ELEMENT_CONVERSION)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_EVENT_START)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_COMMAND_CHAINING)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_DOUBLE_BUFFER)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_MULTICAST)) * 32'd16777619;
        if (ENABLE_LOAD != (1))
            value = (value ^ (32'(ENABLE_LOAD) + 32'd1)) * 32'd16777619;
        if (ENABLE_STORE != (1))
            value = (value ^ (32'(ENABLE_STORE) + 32'd2)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_DIRECT_MEMORY_PROXY)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_CANCELLATION)) * 32'd16777619;
        value = (value ^ 32'(COMMAND_PROTECTION)) * 32'd16777619;
        value = (value ^ 32'(FIFO_PROTECTION)) * 32'd16777619;
        value = (value ^ 32'(CONTROL_PROTECTION)) * 32'd16777619;
        value = (value ^ 32'(ASYNC_SCRATCHPAD_CLOCK)) * 32'd16777619;
        value = (value ^ 32'(ASYNC_DMA_CLOCK)) * 32'd16777619;
        value = (value ^ 32'(ASYNC_RESET)) * 32'd16777619;
        value = (value ^ 32'(TILE_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(ARCH_VERSION_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(CAPABILITY_ID_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(INPUT_BUFFER_DEPTH)) * 32'd16777619;
        value = (value ^ 32'(OUTPUT_BUFFER_DEPTH)) * 32'd16777619;
        value = (value ^ 32'(PREDICATE_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(PREDICATE_METADATA_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(PREDICATE_INPUT_PORTS)) * 32'd16777619;
        value = (value ^ 32'(PREDICATE_OUTPUT_PORTS)) * 32'd16777619;
        value = (value ^ 32'(EVENT_INPUT_PORTS)) * 32'd16777619;
        value = (value ^ 32'(EVENT_OUTPUT_PORTS)) * 32'd16777619;
        value = (value ^ 32'(CONFIG_DATA_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(CONTEXT_CHECKSUM_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_CONTEXT_CHECKSUM)) * 32'd16777619;
        value = (value ^ 32'(CONFIG_ASYNC)) * 32'd16777619;
        value = (value ^ 32'(CONFIG_QUEUE_DEPTH)) * 32'd16777619;
        value = (value ^ 32'(RUNTIME_TAG_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(STALL_REASON_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(ERROR_CODE_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(TRACE_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_TRACE)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_RETENTION)) * 32'd16777619;
        value = (value ^ 32'(SUPPORT_POWER_OFF)) * 32'd16777619;
        value = (value ^ 32'(CONTEXT_PROTECTION)) * 32'd16777619;
        value = (value ^ 32'(EVENT_WIDTH)) * 32'd16777619;
        value = (value ^ 32'(DATA_METADATA_WIDTH)) * 32'd16777619;
        return value;
    endfunction

    if (!PARAMETERS_VALID || IM < CONTEXT_BITS || M < STREAM_BITS || E < EVENT_BITS ||
        H > 8 || SP < 2 || ST < CH || PREDICATE_INPUT_PORTS != 1 || PREDICATE_OUTPUT_PORTS != 1 ||
        EVENT_INPUT_PORTS != 1 || EVENT_OUTPUT_PORTS != 1) begin : g_bad_parameters
        mst_parameters_must_be_valid invalid_parameters ();
    end else begin : g_mst

    // Clock-domain bridge. The body and shell always run on i_clk; with an asynchronous
    // scratchpad or DMA domain each channel crosses through a dual-clock FIFO and the
    // scratchpad conflict input is resynchronized.
    wire [NM-1:0] core_scratchpad_read_valid, core_scratchpad_read_ready;
    wire [NM*A-1:0] core_scratchpad_read_address;
    wire [NM*MSZ-1:0] core_scratchpad_read_size_log2;
    wire [NM*MT-1:0] core_scratchpad_read_tag;
    wire [NM*IDW-1:0] core_scratchpad_read_identity;
    wire [NM*RI-1:0] core_scratchpad_read_region_id;
    wire [NM*DG-1:0] core_scratchpad_read_generation;
    wire [NM*PR-1:0] core_scratchpad_read_priority;
    wire [NM-1:0] core_scratchpad_read_response_valid, core_scratchpad_read_response_error;
    wire [NM-1:0] core_scratchpad_read_response_ready;
    wire [NM*MT-1:0] core_scratchpad_read_response_tag;
    wire [NM*IDW-1:0] core_scratchpad_read_response_identity;
    wire [NM*MD-1:0] core_scratchpad_read_response_data;
    wire [NM-1:0] core_scratchpad_write_valid, core_scratchpad_write_ready;
    wire [NM*A-1:0] core_scratchpad_write_address;
    wire [NM*MSZ-1:0] core_scratchpad_write_size_log2;
    wire [NM*MT-1:0] core_scratchpad_write_tag;
    wire [NM*IDW-1:0] core_scratchpad_write_identity;
    wire [NM*RI-1:0] core_scratchpad_write_region_id;
    wire [NM*DG-1:0] core_scratchpad_write_generation;
    wire [NM*PR-1:0] core_scratchpad_write_priority;
    wire [NM*MD-1:0] core_scratchpad_write_data;
    wire [NM*MY-1:0] core_scratchpad_write_strobe;
    wire [NM-1:0] core_scratchpad_write_response_valid, core_scratchpad_write_response_error;
    wire [NM-1:0] core_scratchpad_write_response_ready;
    wire [NM*MT-1:0] core_scratchpad_write_response_tag;
    wire [NM*IDW-1:0] core_scratchpad_write_response_identity;
    wire [NM*MBW-1:0] core_scratchpad_write_response_bytes_committed;
    wire [NM-1:0] core_scratchpad_conflict;
    wire [NDI-1:0] core_dma_in_valid, core_dma_in_ready;
    wire [NDI*D-1:0] core_dma_in_data;
    wire [NDI*M-1:0] core_dma_in_metadata;
    wire [NDO-1:0] core_dma_out_valid, core_dma_out_ready;
    wire [NDO*D-1:0] core_dma_out_data;
    wire [NDO*M-1:0] core_dma_out_metadata;

    localparam int RQ_W = A + MSZ + MT + IDW + RI + DG + PR;
    localparam int RS_W = 1 + MT + IDW + MD;
    localparam int WQ_W = RQ_W + MD + MY;
    localparam int WS_W = 1 + MT + IDW + MBW;
    localparam int DM_W = D + M;
    wire scratchpad_clk = ASYNC_SCRATCHPAD_CLOCK ? i_scratchpad_clk : i_clk;
    wire scratchpad_rstb = ASYNC_SCRATCHPAD_CLOCK ? i_scratchpad_rstb : i_rstb;
    wire dma_clk = ASYNC_DMA_CLOCK ? i_dma_clk : i_clk;
    wire dma_rstb = ASYNC_DMA_CLOCK ? i_dma_rstb : i_rstb;
    wire [NM*RQ_W-1:0] rq_core, rq_ext;
    wire [NM*RS_W-1:0] rs_ext, rs_core;
    wire [NM*WQ_W-1:0] wq_core, wq_ext;
    wire [NM*WS_W-1:0] ws_ext, ws_core;
    wire [NDI*DM_W-1:0] dma_in_ext, dma_in_core;
    wire [NDO*DM_W-1:0] dma_out_core, dma_out_ext;

    for (genvar m = 0; m < NM; m++) begin : g_scratchpad_lane
        assign rq_core[m*RQ_W+:RQ_W] = {core_scratchpad_read_priority[m*PR+:PR],
            core_scratchpad_read_generation[m*DG+:DG], core_scratchpad_read_region_id[m*RI+:RI],
            core_scratchpad_read_identity[m*IDW+:IDW], core_scratchpad_read_tag[m*MT+:MT],
            core_scratchpad_read_size_log2[m*MSZ+:MSZ], core_scratchpad_read_address[m*A+:A]};
        assign {o_scratchpad_read_priority[m*PR+:PR], o_scratchpad_read_generation[m*DG+:DG],
            o_scratchpad_read_region_id[m*RI+:RI], o_scratchpad_read_identity[m*IDW+:IDW],
            o_scratchpad_read_tag[m*MT+:MT], o_scratchpad_read_size_log2[m*MSZ+:MSZ],
            o_scratchpad_read_address[m*A+:A]} = rq_ext[m*RQ_W+:RQ_W];
        assign rs_ext[m*RS_W+:RS_W] = {i_scratchpad_read_response_error[m],
            i_scratchpad_read_response_tag[m*MT+:MT],
            i_scratchpad_read_response_identity[m*IDW+:IDW],
            i_scratchpad_read_response_data[m*MD+:MD]};
        assign {core_scratchpad_read_response_error[m],
            core_scratchpad_read_response_tag[m*MT+:MT],
            core_scratchpad_read_response_identity[m*IDW+:IDW],
            core_scratchpad_read_response_data[m*MD+:MD]} = rs_core[m*RS_W+:RS_W];
        assign wq_core[m*WQ_W+:WQ_W] = {core_scratchpad_write_strobe[m*MY+:MY],
            core_scratchpad_write_data[m*MD+:MD], core_scratchpad_write_priority[m*PR+:PR],
            core_scratchpad_write_generation[m*DG+:DG],
            core_scratchpad_write_region_id[m*RI+:RI],
            core_scratchpad_write_identity[m*IDW+:IDW], core_scratchpad_write_tag[m*MT+:MT],
            core_scratchpad_write_size_log2[m*MSZ+:MSZ], core_scratchpad_write_address[m*A+:A]};
        assign {o_scratchpad_write_strobe[m*MY+:MY], o_scratchpad_write_data[m*MD+:MD],
            o_scratchpad_write_priority[m*PR+:PR], o_scratchpad_write_generation[m*DG+:DG],
            o_scratchpad_write_region_id[m*RI+:RI], o_scratchpad_write_identity[m*IDW+:IDW],
            o_scratchpad_write_tag[m*MT+:MT], o_scratchpad_write_size_log2[m*MSZ+:MSZ],
            o_scratchpad_write_address[m*A+:A]} = wq_ext[m*WQ_W+:WQ_W];
        assign ws_ext[m*WS_W+:WS_W] = {i_scratchpad_write_response_error[m],
            i_scratchpad_write_response_tag[m*MT+:MT],
            i_scratchpad_write_response_identity[m*IDW+:IDW],
            i_scratchpad_write_response_bytes_committed[m*MBW+:MBW]};
        assign {core_scratchpad_write_response_error[m],
            core_scratchpad_write_response_tag[m*MT+:MT],
            core_scratchpad_write_response_identity[m*IDW+:IDW],
            core_scratchpad_write_response_bytes_committed[m*MBW+:MBW]} = ws_core[m*WS_W+:WS_W];
    end

    for (genvar i = 0; i < NDI; i++) begin : g_dma_in_lane
        assign dma_in_ext[i*DM_W+:DM_W] = {i_dma_in_metadata[i*M+:M], i_dma_in_data[i*D+:D]};
        assign {core_dma_in_metadata[i*M+:M], core_dma_in_data[i*D+:D]} =
            dma_in_core[i*DM_W+:DM_W];
    end

    for (genvar i = 0; i < NDO; i++) begin : g_dma_out_lane
        assign dma_out_core[i*DM_W+:DM_W] = {core_dma_out_metadata[i*M+:M],
            core_dma_out_data[i*D+:D]};
        assign {o_dma_out_metadata[i*M+:M], o_dma_out_data[i*D+:D]} = dma_out_ext[i*DM_W+:DM_W];
    end

    mst_cdc_channel #(.WIDTH(RQ_W), .COUNT(NM), .ASYNC(ASYNC_SCRATCHPAD_CLOCK)) u_read_request (
        .i_w_clk(i_clk), .i_w_rstb(i_rstb), .i_w_valid(core_scratchpad_read_valid),
        .o_w_ready(core_scratchpad_read_ready), .i_w_payload(rq_core),
        .i_r_clk(scratchpad_clk), .i_r_rstb(scratchpad_rstb),
        .o_r_valid(o_scratchpad_read_valid), .i_r_ready(i_scratchpad_read_ready),
        .o_r_payload(rq_ext));

    mst_cdc_channel #(.WIDTH(RS_W), .COUNT(NM), .ASYNC(ASYNC_SCRATCHPAD_CLOCK)) u_read_response (
        .i_w_clk(scratchpad_clk), .i_w_rstb(scratchpad_rstb),
        .i_w_valid(i_scratchpad_read_response_valid),
        .o_w_ready(o_scratchpad_read_response_ready), .i_w_payload(rs_ext),
        .i_r_clk(i_clk), .i_r_rstb(i_rstb), .o_r_valid(core_scratchpad_read_response_valid),
        .i_r_ready(core_scratchpad_read_response_ready), .o_r_payload(rs_core));

    mst_cdc_channel #(.WIDTH(WQ_W), .COUNT(NM), .ASYNC(ASYNC_SCRATCHPAD_CLOCK)) u_write_request (
        .i_w_clk(i_clk), .i_w_rstb(i_rstb), .i_w_valid(core_scratchpad_write_valid),
        .o_w_ready(core_scratchpad_write_ready), .i_w_payload(wq_core),
        .i_r_clk(scratchpad_clk), .i_r_rstb(scratchpad_rstb),
        .o_r_valid(o_scratchpad_write_valid), .i_r_ready(i_scratchpad_write_ready),
        .o_r_payload(wq_ext));

    mst_cdc_channel #(.WIDTH(WS_W), .COUNT(NM), .ASYNC(ASYNC_SCRATCHPAD_CLOCK)) u_write_response (
        .i_w_clk(scratchpad_clk), .i_w_rstb(scratchpad_rstb),
        .i_w_valid(i_scratchpad_write_response_valid),
        .o_w_ready(o_scratchpad_write_response_ready), .i_w_payload(ws_ext),
        .i_r_clk(i_clk), .i_r_rstb(i_rstb), .o_r_valid(core_scratchpad_write_response_valid),
        .i_r_ready(core_scratchpad_write_response_ready), .o_r_payload(ws_core));

    mst_cdc_channel #(.WIDTH(DM_W), .COUNT(NDI), .ASYNC(ASYNC_DMA_CLOCK)) u_dma_in (
        .i_w_clk(dma_clk), .i_w_rstb(dma_rstb), .i_w_valid(i_dma_in_valid),
        .o_w_ready(o_dma_in_ready), .i_w_payload(dma_in_ext),
        .i_r_clk(i_clk), .i_r_rstb(i_rstb), .o_r_valid(core_dma_in_valid),
        .i_r_ready(core_dma_in_ready), .o_r_payload(dma_in_core));

    mst_cdc_channel #(.WIDTH(DM_W), .COUNT(NDO), .ASYNC(ASYNC_DMA_CLOCK)) u_dma_out (
        .i_w_clk(i_clk), .i_w_rstb(i_rstb), .i_w_valid(core_dma_out_valid),
        .o_w_ready(core_dma_out_ready), .i_w_payload(dma_out_core),
        .i_r_clk(dma_clk), .i_r_rstb(dma_rstb), .o_r_valid(o_dma_out_valid),
        .i_r_ready(i_dma_out_ready), .o_r_payload(dma_out_ext));

    // The conflict level is sampled from the scratchpad domain; it only throttles requests,
    // so a two-stage synchronizer is sufficient.
    if (ASYNC_SCRATCHPAD_CLOCK) begin : g_conflict_sync
        (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO", DONT_TOUCH = "TRUE" *)
        logic [NM-1:0] conflict_sync [2];
        always @(posedge i_clk or negedge i_rstb) begin
            if (!i_rstb) begin
                conflict_sync[0] <= '0;
                conflict_sync[1] <= '0;
            end else begin
                conflict_sync[0] <= i_scratchpad_conflict;
                conflict_sync[1] <= conflict_sync[0];
            end
        end
        assign core_scratchpad_conflict = conflict_sync[1];
    end else begin : g_conflict_direct
        assign core_scratchpad_conflict = i_scratchpad_conflict;
    end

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
    wire [INE-1:0] o_body_event_in_valid;
    wire [INE-1:0] i_body_event_in_ready;
    wire [E*INE-1:0] o_body_event_in_payload;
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
    wire advance_valid;
    wire advance_ready;
    wire [CI-1:0] advance_context;

    assign advance_valid = 1'b0;
    assign advance_context = '0;

    // Versioned body fingerprint includes every independently configurable
    // capability. It is an identity, not a bit mask of operation encodings.

    localparam logic [31:0] BODY_CAPABILITY = body_fingerprint();
    assign o_status_capability_id = shell_capability ^ CP'(BODY_CAPABILITY);
    wire [NI-1:0] o_shell_input_admit;
    wire [NI-1:0] shell_data_in_valid = i_data_in_valid & o_shell_input_admit;
    wire [NI-1:0] shell_data_in_ready;
    assign o_data_in_ready = shell_data_in_ready & o_shell_input_admit;
    wire body_debug_select = i_debug_request_address[7] === 1'b1;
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
        .i_d({next_debug_valid,!body_debug_authorized,
            body_debug_authorized ? W'(body_counter_data) : {W{1'b0}}}),
        .o_q({body_debug_valid, body_debug_error, body_debug_data})
    );

    assign o_debug_request_ready = i_rstb === 1'b1 &&!body_debug_valid &&
!shell_debug_response && (body_debug_select || shell_debug_ready);
    assign o_debug_response_valid = i_rstb === 1'b1 &&
        (body_debug_valid || shell_debug_response);
    assign o_debug_response_read_data =!o_debug_response_valid ? '0 :
        body_debug_valid ? body_debug_data : shell_debug_data;
    assign o_debug_response_error = o_debug_response_valid &&
        (body_debug_valid ? body_debug_error : shell_debug_error);

    // Shell and body cut: execution state for the body, without the stall decoding.
    wire [3:0] o_body_execution_state;
    // The MST wakes its clock for a descriptor in the same cycle. Outputs that were
    // pending in the previous cycle keep the body clock on, as the shell did when it
    // read the output valids itself.
    logic body_out_pending_q;
    always_ff @(posedge i_clk)
        body_out_pending_q <= (i_body_data_out_valid !== '0) || (i_body_predicate_out_valid !== '0);
    wire i_body_activity_request = body_out_pending_q;
    tile_shell #(
        .STATE_RESET_PAYLOAD(1),
        .SUPPORT_PERFORMANCE_COUNTERS(SUPPORT_PERFORMANCE_COUNTERS),
        .TILE_ID(TILE_ID),
        .TILE_ID_WIDTH(TILE_ID_WIDTH),
        .ARCH_VERSION_WIDTH(ARCH_VERSION_WIDTH),
        .CAPABILITY_ID_WIDTH(CAPABILITY_ID_WIDTH),
        .DATA_WIDTH(SHELL_DATA_WIDTH),
        .DATA_METADATA_WIDTH(DATA_METADATA_WIDTH),
        .DATA_INPUT_PORTS(NUM_STREAM_INPUTS),
        .DATA_OUTPUT_PORTS(NUM_STREAM_OUTPUTS),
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
        .CONTROL_PROTECTION(CONTROL_PROTECTION),
        .ASYNC_RESET(ASYNC_RESET),
        .TILE_CLASS(3),
        .CHANNEL_TIMEOUT_CYCLES(CHANNEL_TIMEOUT_CYCLES),
        .ERROR_DISABLE_THRESHOLD(ERROR_DISABLE_THRESHOLD),
        .BODY_CONTEXT_ADVANCE(0),
        .BODY_DRAIN_EVENTS(1),
        .INPUT_ELASTIC_MASK(INPUT_ELASTIC_MASK),
        .OUTPUT_ELASTIC_MASK(OUTPUT_ELASTIC_MASK)
    ) u_shell (
        .i_data_in_valid(shell_data_in_valid),
        .o_data_in_ready(shell_data_in_ready),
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
        i_body_fatal_error !== 1'b0 ||
        // Ports that the MST body answers on its own, outside the shell's clock enable.
        i_descriptor_valid !== 1'b0 || i_region_valid !== 1'b0 || i_buffer_valid !== 1'b0 ||
        i_cancel_valid !== 1'b0 || i_drain !== 1'b0 || i_flush !== 1'b0 ||
        i_session_end !== 1'b0 || i_error_clear !== 1'b0 ||
        o_body_event_in_valid !== '0 || i_body_event_out_valid !== '0 ||
        core_scratchpad_read_response_valid !== '0 ||
        core_scratchpad_write_response_valid !== '0 || core_dma_in_valid !== '0;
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

    mst_body #(
        .SUPPORT_PERFORMANCE_COUNTERS(SUPPORT_PERFORMANCE_COUNTERS),
        .TILE_ID(TILE_ID),
        .ADDR_WIDTH(ADDR_WIDTH),
        .SHELL_DATA_WIDTH(SHELL_DATA_WIDTH),
        .MEMORY_DATA_WIDTH(MEMORY_DATA_WIDTH),
        .NUM_STREAM_INPUTS(NUM_STREAM_INPUTS),
        .NUM_STREAM_OUTPUTS(NUM_STREAM_OUTPUTS),
        .NUM_LOAD_CHANNELS(NUM_LOAD_CHANNELS),
        .ENABLE_LOAD(ENABLE_LOAD),
        .ENABLE_STORE(ENABLE_STORE),
        .NUM_STORE_CHANNELS(NUM_STORE_CHANNELS),
        .NUM_SCRATCHPAD_CLIENTS(NUM_SCRATCHPAD_CLIENTS),
        .NUM_DMA_INGRESS_CHANNELS(NUM_DMA_INGRESS_CHANNELS),
        .NUM_DMA_EGRESS_CHANNELS(NUM_DMA_EGRESS_CHANNELS),
        .CONTEXT_DEPTH(CONTEXT_DEPTH),
        .CONFIG_WORD_COUNT(CONFIG_WORD_COUNT),
        .COMMAND_QUEUE_DEPTH(COMMAND_QUEUE_DEPTH),
        .READ_DATA_FIFO_DEPTH(READ_DATA_FIFO_DEPTH),
        .WRITE_DATA_FIFO_DEPTH(WRITE_DATA_FIFO_DEPTH),
        .COMPLETION_QUEUE_DEPTH(COMPLETION_QUEUE_DEPTH),
        .EVENT_QUEUE_DEPTH(EVENT_QUEUE_DEPTH),
        .MAX_OUTSTANDING_READS(MAX_OUTSTANDING_READS),
        .MAX_OUTSTANDING_WRITES(MAX_OUTSTANDING_WRITES),
        .COUNT_WIDTH(COUNT_WIDTH),
        .MAX_ELEMENT_BYTES(MAX_ELEMENT_BYTES),
        .NUM_PROTECTION_REGIONS(NUM_PROTECTION_REGIONS),
        .NUM_BUFFER_ROLES(NUM_BUFFER_ROLES),
        .NUM_EVENTS(NUM_EVENTS),
        .OWNER_ID_WIDTH(OWNER_ID_WIDTH),
        .KERNEL_ID_WIDTH(KERNEL_ID_WIDTH),
        .PACKAGE_ID_WIDTH(PACKAGE_ID_WIDTH),
        .CONTEXT_VERSION_WIDTH(CONTEXT_VERSION_WIDTH),
        .COMMAND_ID_WIDTH(COMMAND_ID_WIDTH),
        .DESCRIPTOR_GENERATION_WIDTH(DESCRIPTOR_GENERATION_WIDTH),
        .ALLOCATION_GENERATION_WIDTH(ALLOCATION_GENERATION_WIDTH),
        .EXECUTION_EPOCH_WIDTH(EXECUTION_EPOCH_WIDTH),
        .SPACE_ID_WIDTH(SPACE_ID_WIDTH),
        .STREAM_ID_WIDTH(STREAM_ID_WIDTH),
        .REGION_ID_WIDTH(REGION_ID_WIDTH),
        .BUFFER_ID_WIDTH(BUFFER_ID_WIDTH),
        .DATATYPE_WIDTH(DATATYPE_WIDTH),
        .PRIORITY_WIDTH(PRIORITY_WIDTH),
        .TRANSFER_TIMEOUT_CYCLES(TRANSFER_TIMEOUT_CYCLES),
        .CANCEL_TIMEOUT_CYCLES(CANCEL_TIMEOUT_CYCLES),
        .SUPPORT_2D(SUPPORT_2D),
        .SUPPORT_3D(SUPPORT_3D),
        .SUPPORT_CIRCULAR(SUPPORT_CIRCULAR),
        .SUPPORT_GATHER(SUPPORT_GATHER),
        .SUPPORT_SCATTER(SUPPORT_SCATTER),
        .SUPPORT_ATOMICS(SUPPORT_ATOMICS),
        .SUPPORT_LOCAL_COPY(SUPPORT_LOCAL_COPY),
        .SUPPORT_UNALIGNED(SUPPORT_UNALIGNED),
        .SUPPORT_WIDTH_CONVERSION(SUPPORT_WIDTH_CONVERSION),
        .SUPPORT_ELEMENT_CONVERSION(SUPPORT_ELEMENT_CONVERSION),
        .SUPPORT_EVENT_START(SUPPORT_EVENT_START),
        .SUPPORT_COMMAND_CHAINING(SUPPORT_COMMAND_CHAINING),
        .SUPPORT_DOUBLE_BUFFER(SUPPORT_DOUBLE_BUFFER),
        .SUPPORT_MULTICAST(SUPPORT_MULTICAST),
        .SUPPORT_DIRECT_MEMORY_PROXY(SUPPORT_DIRECT_MEMORY_PROXY),
        .SUPPORT_CANCELLATION(SUPPORT_CANCELLATION),
        .COMMAND_PROTECTION(COMMAND_PROTECTION),
        .FIFO_PROTECTION(FIFO_PROTECTION),
        .CONTROL_PROTECTION(CONTROL_PROTECTION),
        .ASYNC_SCRATCHPAD_CLOCK(ASYNC_SCRATCHPAD_CLOCK),
        .ASYNC_DMA_CLOCK(ASYNC_DMA_CLOCK),
        .ASYNC_RESET(ASYNC_RESET),
        .TILE_ID_WIDTH(TILE_ID_WIDTH),
        .ARCH_VERSION_WIDTH(ARCH_VERSION_WIDTH),
        .CAPABILITY_ID_WIDTH(CAPABILITY_ID_WIDTH),
        .INPUT_BUFFER_DEPTH(INPUT_BUFFER_DEPTH),
        .OUTPUT_BUFFER_DEPTH(OUTPUT_BUFFER_DEPTH),
        .PREDICATE_WIDTH(PREDICATE_WIDTH),
        .PREDICATE_METADATA_WIDTH(PREDICATE_METADATA_WIDTH),
        .PREDICATE_INPUT_PORTS(PREDICATE_INPUT_PORTS),
        .PREDICATE_OUTPUT_PORTS(PREDICATE_OUTPUT_PORTS),
        .EVENT_INPUT_PORTS(EVENT_INPUT_PORTS),
        .EVENT_OUTPUT_PORTS(EVENT_OUTPUT_PORTS),
        .CONFIG_DATA_WIDTH(CONFIG_DATA_WIDTH),
        .CONTEXT_CHECKSUM_WIDTH(CONTEXT_CHECKSUM_WIDTH),
        .SUPPORT_CONTEXT_CHECKSUM(SUPPORT_CONTEXT_CHECKSUM),
        .CONFIG_ASYNC(CONFIG_ASYNC),
        .CONFIG_QUEUE_DEPTH(CONFIG_QUEUE_DEPTH),
        .RUNTIME_TAG_WIDTH(RUNTIME_TAG_WIDTH),
        .STALL_REASON_WIDTH(STALL_REASON_WIDTH),
        .ERROR_CODE_WIDTH(ERROR_CODE_WIDTH),
        .TRACE_WIDTH(TRACE_WIDTH),
        .SUPPORT_TRACE(SUPPORT_TRACE),
        .SUPPORT_RETENTION(SUPPORT_RETENTION),
        .SUPPORT_POWER_OFF(SUPPORT_POWER_OFF),
        .CONTEXT_PROTECTION(CONTEXT_PROTECTION),
        .EVENT_WIDTH(EVENT_WIDTH),
        .DATA_METADATA_WIDTH(DATA_METADATA_WIDTH),
        .INPUT_ELASTIC_MASK(INPUT_ELASTIC_MASK),
        .OUTPUT_ELASTIC_MASK(OUTPUT_ELASTIC_MASK)
    ) u_body (
        .i_clk(body_clk),
        .i_clock_enable(o_body_clock_enable), .i_execution_state(o_body_execution_state),
        .i_owner(o_status_owner_id), .i_kernel(o_status_kernel_id), .i_isolate(o_body_isolate || o_status_fatal_error),
        .i_monitor_enable(o_monitor_clock_enable), .i_power_state(o_status_power_state),
        .i_counter_index(i_debug_request_address[6:0]), .o_counter_data(body_counter_data),
        .i_external_input_fire(i_data_in_valid & o_data_in_ready),
        .i_external_input_metadata(i_data_in_metadata),
        .i_external_output_fire(o_data_out_valid & i_data_out_ready),
        .i_external_output_metadata(o_data_out_metadata),
        .i_external_event_fire(o_event_out_valid & i_event_out_ready),
        .i_external_event_payload(o_event_out_payload),
        .i_external_events_pending(|o_event_out_valid),
        .o_scratchpad_read_valid(core_scratchpad_read_valid), .i_scratchpad_read_ready(core_scratchpad_read_ready), .o_scratchpad_read_address(core_scratchpad_read_address), .o_scratchpad_read_size_log2(core_scratchpad_read_size_log2), .o_scratchpad_read_tag(core_scratchpad_read_tag), .o_scratchpad_read_identity(core_scratchpad_read_identity), .o_scratchpad_read_region_id(core_scratchpad_read_region_id), .o_scratchpad_read_generation(core_scratchpad_read_generation), .o_scratchpad_read_priority(core_scratchpad_read_priority), .i_scratchpad_read_response_valid(core_scratchpad_read_response_valid), .i_scratchpad_read_response_error(core_scratchpad_read_response_error), .o_scratchpad_read_response_ready(core_scratchpad_read_response_ready), .i_scratchpad_read_response_tag(core_scratchpad_read_response_tag), .i_scratchpad_read_response_identity(core_scratchpad_read_response_identity), .i_scratchpad_read_response_data(core_scratchpad_read_response_data), .o_scratchpad_write_valid(core_scratchpad_write_valid), .i_scratchpad_write_ready(core_scratchpad_write_ready), .o_scratchpad_write_address(core_scratchpad_write_address), .o_scratchpad_write_size_log2(core_scratchpad_write_size_log2), .o_scratchpad_write_tag(core_scratchpad_write_tag), .o_scratchpad_write_identity(core_scratchpad_write_identity), .o_scratchpad_write_region_id(core_scratchpad_write_region_id), .o_scratchpad_write_generation(core_scratchpad_write_generation), .o_scratchpad_write_priority(core_scratchpad_write_priority), .o_scratchpad_write_data(core_scratchpad_write_data), .o_scratchpad_write_strobe(core_scratchpad_write_strobe), .i_scratchpad_write_response_valid(core_scratchpad_write_response_valid), .i_scratchpad_write_response_error(core_scratchpad_write_response_error), .o_scratchpad_write_response_ready(core_scratchpad_write_response_ready), .i_scratchpad_write_response_tag(core_scratchpad_write_response_tag), .i_scratchpad_write_response_identity(core_scratchpad_write_response_identity), .i_scratchpad_write_response_bytes_committed(core_scratchpad_write_response_bytes_committed), .i_scratchpad_conflict(core_scratchpad_conflict), .i_dma_in_valid(core_dma_in_valid), .o_dma_in_ready(core_dma_in_ready), .i_dma_in_data(core_dma_in_data), .i_dma_in_metadata(core_dma_in_metadata), .o_dma_out_valid(core_dma_out_valid), .i_dma_out_ready(core_dma_out_ready), .o_dma_out_data(core_dma_out_data), .o_dma_out_metadata(core_dma_out_metadata), .*
    );
    end
endmodule
// One valid/ready channel, COUNT independent lanes, optionally crossing clock domains.
// ASYNC = 0 is a wire-through (the write and read sides share a clock domain).
// ASYNC = 1 puts one dual-clock FIFO per lane between the write side (i_w_clk) and the read
// side (i_r_clk). Resets are asserted together by the platform; each FIFO releases them
// locally and blocks transfers until both sides are up.
module mst_cdc_channel #(
    parameter int WIDTH = 8,
    parameter int COUNT = 1,
    parameter bit ASYNC = 0,
    parameter int DEPTH = 4,
    parameter int SYNC_STAGES = 2
) (
    input wire i_w_clk,
    input wire i_w_rstb,
    input wire [COUNT-1:0] i_w_valid,
    output wire [COUNT-1:0] o_w_ready,
    input wire [COUNT*WIDTH-1:0] i_w_payload,
    input wire i_r_clk,
    input wire i_r_rstb,
    output wire [COUNT-1:0] o_r_valid,
    input wire [COUNT-1:0] i_r_ready,
    output wire [COUNT*WIDTH-1:0] o_r_payload
);
    if (WIDTH < 1 || COUNT < 1 || DEPTH < 2 || (DEPTH & (DEPTH - 1)) != 0 || SYNC_STAGES < 2)
        begin : g_invalid
        mst_cdc_channel_parameters_must_be_valid invalid_parameters ();
    end

    if (!ASYNC) begin : g_sync
        assign o_r_valid = i_w_valid;
        assign o_w_ready = i_r_ready;
        assign o_r_payload = i_w_payload;
    end else begin : g_async
        for (genvar lane = 0; lane < COUNT; lane++) begin : g_lane
            async_fifo #(.DATA_WIDTH(WIDTH), .DEPTH(DEPTH), .SYNC_STAGES(SYNC_STAGES),
                .ALMOST_FULL_LEVEL(DEPTH - 1), .ALMOST_EMPTY_LEVEL(1)) u_fifo (
                .i_w_clk(i_w_clk), .i_w_rstb(i_w_rstb), .i_w_valid(i_w_valid[lane]),
                .o_w_ready(o_w_ready[lane]), .i_w_data(i_w_payload[lane*WIDTH+:WIDTH]),
                .o_w_full(), .o_w_almost_full(), .o_w_level(), .o_w_init_done(),
                .i_r_clk(i_r_clk), .i_r_rstb(i_r_rstb), .o_r_valid(o_r_valid[lane]),
                .i_r_ready(i_r_ready[lane]), .o_r_data(o_r_payload[lane*WIDTH+:WIDTH]),
                .o_r_empty(), .o_r_almost_empty(), .o_r_level(), .o_r_init_done());
        end
    end
endmodule

`default_nettype wire
