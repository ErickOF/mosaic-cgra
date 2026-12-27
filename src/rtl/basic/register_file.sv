`timescale 1ns / 1ps

// Scalar full-word storage. Initialization, validity and write-port ownership
// belong to the integrating architecture; this module has no reset or bypass.
// Spec 8.4.2 organizations keep the same logical ports:
//   0 true multi-ported storage (every read port muxes every entry);
//   1 banked: entry a lives in bank a % NUM_BANKS and each bank has one read
//     mux. Two enabled reads of different entries in one bank conflict: the
//     lowest port is served, the others read X and raise o_read_conflict;
//   2 replicated: one copy per read port, every copy written together;
//   3 synchronous read (SRAM-like macro): each port registers the addressed
//     word every cycle with write-first forwarding, so the output is the
//     current word one cycle after the port's (enable, address) settles. In
//     the first cycle after a change the data is stale (the previous capture) and o_read_conflict
//     flags the port as settling; the integrator stalls on that flag.
module register_file #(
    parameter DATA_WIDTH = 32,
    parameter DEPTH = 32,
    parameter NUM_READ_PORTS = 2,
    parameter NUM_WRITE_PORTS = 1,
    parameter ORGANIZATION = 0,
    parameter NUM_BANKS = 2,
    localparam bit PARAMETERS_VALID =
        ((DATA_WIDTH >= 1) === 1'b1) &&
        ((DEPTH >= 1) === 1'b1) &&
        ((NUM_READ_PORTS >= 1) === 1'b1) &&
        ((NUM_WRITE_PORTS >= 1) === 1'b1) &&
        ((ORGANIZATION >= 0 && ORGANIZATION <= 3) === 1'b1) &&
        ((NUM_BANKS >= 1 && NUM_BANKS <= 65536) === 1'b1),
    // Safe dimensions let invalid callers reach the named elaboration guard.
    localparam int unsigned WORD_WIDTH = PARAMETERS_VALID ? DATA_WIDTH : 1,
    localparam int unsigned STORAGE_DEPTH = PARAMETERS_VALID ? DEPTH : 1,
    localparam int unsigned READ_PORTS = PARAMETERS_VALID ? NUM_READ_PORTS : 1,
    localparam int unsigned WRITE_PORTS = PARAMETERS_VALID ? NUM_WRITE_PORTS : 1,
    localparam int unsigned BANKS = PARAMETERS_VALID ? NUM_BANKS : 1,
    localparam int unsigned COPIES = PARAMETERS_VALID && ORGANIZATION == 2 ? NUM_READ_PORTS : 1,
    localparam int unsigned ADDR_WIDTH = STORAGE_DEPTH > 1 ? $clog2(STORAGE_DEPTH) : 1,
    localparam int unsigned READ_ADDR_WIDTH = READ_PORTS * ADDR_WIDTH,
    localparam int unsigned WRITE_ADDR_WIDTH = WRITE_PORTS * ADDR_WIDTH,
    localparam int unsigned READ_DATA_WIDTH = READ_PORTS * WORD_WIDTH,
    localparam int unsigned WRITE_DATA_WIDTH = WRITE_PORTS * WORD_WIDTH
) (
    input  logic                        i_clk,
    input  logic [READ_PORTS-1:0]       i_read_enable,
    input  logic [READ_ADDR_WIDTH-1:0]  i_read_address,
    output logic [READ_DATA_WIDTH-1:0]  o_read_data,
    output logic [READ_PORTS-1:0]       o_read_conflict,
    input  logic [WRITE_PORTS-1:0]      i_write_enable,
    input  logic [WRITE_ADDR_WIDTH-1:0] i_write_address,
    input  logic [WRITE_DATA_WIDTH-1:0] i_write_data
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        register_file_parameters_must_be_valid invalid_parameters ();
    end else begin : g_register_file
        // registers is the first (or only) copy; replicas hold the others.
        logic [WORD_WIDTH-1:0] registers [STORAGE_DEPTH];
        logic [WORD_WIDTH-1:0] replicas [COPIES][STORAGE_DEPTH];
        wire [STORAGE_DEPTH-1:0] write_decoded [WRITE_PORTS];

        for (genvar w = 0; w < WRITE_PORTS; w++) begin : g_write_port
            wire unused_address_valid;
            // The shared decoder selects no entry for disabled, unknown or
            // out-of-range accesses. Interface assertions live in validation.
            decoder #(.NUM_OUTPUTS(STORAGE_DEPTH)) u_decoder (
                .i_enable(i_write_enable[w]),
                .i_select(i_write_address[w*ADDR_WIDTH+:ADDR_WIDTH]),
                .o_decoded(write_decoded[w]),
                .o_select_valid(unused_address_valid)
            );
        end

        for (genvar entry = 0; entry < STORAGE_DEPTH; entry++) begin : g_entry
            logic selected, conflict;
            logic [WORD_WIDTH-1:0] next_data;
            always_comb begin
                selected = 1'b0;
                conflict = 1'b0;
                // This value is never clocked without a selected port. A
                // don't-care avoids inferring a redundant constant-data reset.
                next_data = 'x;
                for (int w = 0; w < WRITE_PORTS; w++) begin
                    if (write_decoded[w][entry]) begin
                        conflict = conflict || selected;
                        selected = 1'b1;
                        next_data = i_write_data[w*WORD_WIDTH+:WORD_WIDTH];
                    end
                end
            end
            // A legal access selects exactly one port. An illegal collision
            // has no winner: expose X rather than defining write priority.
            // Only the addressed word updates; payload has no reset or clear.
            always_ff @(posedge i_clk) begin
                if (selected) registers[entry] <= conflict ? 'x : next_data;
            end

            for (genvar copy = 1; copy < COPIES; copy++) begin : g_replica
                always_ff @(posedge i_clk) begin
                    if (selected) replicas[copy][entry] <= conflict ? 'x : next_data;
                end
            end
        end

        // Per-port legal access: enabled, known and in range.
        logic [READ_PORTS-1:0] read_legal;
        always_comb begin
            for (int r = 0; r < READ_PORTS; r++) begin
                read_legal[r] = i_read_enable[r] === 1'b1 &&
                    (^i_read_address[r*ADDR_WIDTH+:ADDR_WIDTH] === 1'b0 ||
                     ^i_read_address[r*ADDR_WIDTH+:ADDR_WIDTH] === 1'b1) &&
                    {1'b0, i_read_address[r*ADDR_WIDTH+:ADDR_WIDTH]} < (ADDR_WIDTH+1)'(STORAGE_DEPTH);
            end
        end

        if (ORGANIZATION == 1) begin : g_banks
            localparam int unsigned ROWS = (STORAGE_DEPTH + BANKS - 1) / BANKS;
            logic [WORD_WIDTH-1:0] bank_data [BANKS];
            logic [ADDR_WIDTH-1:0] bank_address [BANKS];
            logic [BANKS-1:0] bank_owned;

            // The lowest enabled legal port owns each bank's single read mux.
            always_comb begin
                bank_owned = '0;
                for (int b = 0; b < BANKS; b++) bank_address[b] = '0;
                for (int r = 0; r < READ_PORTS; r++) begin
                    if (read_legal[r]) begin
                        for (int b = 0; b < BANKS; b++) begin
                            if (32'(i_read_address[r*ADDR_WIDTH+:ADDR_WIDTH]) % BANKS == b &&
                                !bank_owned[b]) begin
                                bank_owned[b] = 1'b1;
                                bank_address[b] = i_read_address[r*ADDR_WIDTH+:ADDR_WIDTH];
                            end
                        end
                    end
                end
            end

            for (genvar b = 0; b < BANKS; b++) begin : g_bank
                // Each bank mux spans only that bank's rows.
                always_comb begin
                    bank_data[b] = '0;
                    for (int row = 0; row < ROWS; row++)
                        if (row * BANKS + b < STORAGE_DEPTH &&
                            32'(bank_address[b]) == row * BANKS + b)
                            bank_data[b] = registers[row * BANKS + b];
                end
            end

            for (genvar r = 0; r < READ_PORTS; r++) begin : g_read_port
                wire [ADDR_WIDTH-1:0] address = i_read_address[r*ADDR_WIDTH+:ADDR_WIDTH];
                always_comb begin
                    o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = '0;
                    o_read_conflict[r] = 1'b0;
                    case (i_read_enable[r])
                        1'b0: begin end
                        1'b1: begin
                            if (!(^address === 1'b0 || ^address === 1'b1))
                                o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = 'x;
                            else if (read_legal[r]) begin
                                if (bank_address[32'(address) % BANKS] == address)
                                    o_read_data[r*WORD_WIDTH+:WORD_WIDTH] =
                                        bank_data[32'(address) % BANKS];
                                else begin
                                    o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = 'x;
                                    o_read_conflict[r] = 1'b1;
                                end
                            end
                        end
                        default: o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = 'x;
                    endcase
                end
            end
        end else if (ORGANIZATION == 3) begin : g_sync_read
            for (genvar r = 0; r < READ_PORTS; r++) begin : g_read_port
                wire [ADDR_WIDTH-1:0] address = i_read_enable[r] ?
                    i_read_address[r*ADDR_WIDTH+:ADDR_WIDTH] : '0;
                logic [WORD_WIDTH-1:0] next_word, word_q;
                logic enable_q;
                logic [ADDR_WIDTH-1:0] address_q;
                // Write-first: a same-cycle write to the captured entry is the
                // word the array holds after this edge.
                always_comb begin
                    next_word = read_legal[r] ? registers[address] : '0;
                    for (int w = 0; w < WRITE_PORTS; w++)
                        if (read_legal[r] && write_decoded[w][address])
                            next_word = i_write_data[w*WORD_WIDTH+:WORD_WIDTH];
                end
                always_ff @(posedge i_clk) begin
                    word_q <= next_word;
                    enable_q <= i_read_enable[r];
                    address_q <= address;
                end
                always_comb begin
                    o_read_conflict[r] = i_read_enable[r] === 1'b1 &&
                        !(enable_q === 1'b1 && address_q === address);
                    o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = '0;
                    case (i_read_enable[r])
                        1'b0: begin end
                        1'b1: begin
                            if (!(^address === 1'b0 || ^address === 1'b1))
                                o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = 'x;
                            else if (read_legal[r])
                                o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = word_q;
                        end
                        default: o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = 'x;
                    endcase
                end
            end
        end else begin : g_ports
        assign o_read_conflict = '0;

        for (genvar r = 0; r < READ_PORTS; r++) begin : g_read_port
            // Clamp inactive mux addresses to suppress disabled-port activity.
            wire [ADDR_WIDTH-1:0] address = i_read_enable[r] ?
                i_read_address[r*ADDR_WIDTH+:ADDR_WIDTH] : '0;
            logic [WORD_WIDTH-1:0] word;
            if (ORGANIZATION == 2 && r > 0) begin : g_replica_read
                assign word = replicas[r][address];
            end else begin : g_primary_read
                assign word = registers[address];
            end
            always_comb begin
                o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = '0;
                case (i_read_enable[r])
                    1'b0: begin end
                    1'b1: begin
                        if (!(^address === 1'b0 || ^address === 1'b1))
                            o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = 'x;
                        else if ({1'b0, address} < (ADDR_WIDTH+1)'(STORAGE_DEPTH))
                            o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = word;
                    end
                    default: o_read_data[r*WORD_WIDTH+:WORD_WIDTH] = 'x;
                endcase
            end
        end
        end
    end
endmodule
