`timescale 1ns / 1ps

// Single-clock ready/valid FIFO with registered occupancy (spec 8.7.1).
// FALL_THROUGH=0 serves the head from storage (one-cycle write-to-read
// latency); FALL_THROUGH=1 lets an item pass an empty FIFO in the same cycle.
// i_flush synchronously discards every entry and blocks both handshakes.
// Overflow and underflow cannot occur through the handshake (o_ready and
// o_valid gate them); o_error is a sticky integrity flag for an illegal
// occupancy or pointers that disagree with the occupancy (spec 8.15).
module fifo #(
    parameter DATA_WIDTH = 32,
    parameter DEPTH = 4,
    parameter ASYNC_RESET = 0,
    parameter ALMOST_FULL_LEVEL = DEPTH > 1 ? DEPTH - 1 : 1,
    parameter ALMOST_EMPTY_LEVEL = DEPTH > 1 ? 1 : 0,
    parameter FALL_THROUGH = 0,
    // These are implementation results, not independently configurable knobs.
    localparam bit PARAMETERS_VALID =
        ((DATA_WIDTH >= 1) === 1'b1) && ((DEPTH >= 1) === 1'b1) &&
        ((ASYNC_RESET === 0) || (ASYNC_RESET === 1)) &&
        ((ALMOST_FULL_LEVEL >= 1 && ALMOST_FULL_LEVEL <= DEPTH) === 1'b1) &&
        ((ALMOST_EMPTY_LEVEL >= 0 && ALMOST_EMPTY_LEVEL < DEPTH) === 1'b1) &&
        ((FALL_THROUGH === 0) || (FALL_THROUGH === 1)),
    localparam int unsigned DATA_BITS = PARAMETERS_VALID ? DATA_WIDTH : 1,
    localparam int unsigned STORAGE_DEPTH = PARAMETERS_VALID ? DEPTH : 1,
    localparam int unsigned PTR_WIDTH = STORAGE_DEPTH > 1 ? $clog2(STORAGE_DEPTH) : 1,
    localparam int unsigned OCC_WIDTH = $clog2(64'(STORAGE_DEPTH) + 1)
) (
    input  logic                 i_clk,
    input  logic                 i_rstb,
    input  logic                 i_flush,
    input  logic                 i_valid,
    output logic                 o_ready,
    input  logic [DATA_BITS-1:0] i_data,
    output logic                 o_valid,
    input  logic                 i_ready,
    output logic [DATA_BITS-1:0] o_data,
    output logic                 o_full,
    output logic                 o_empty,
    output logic                 o_almost_full,
    output logic                 o_almost_empty,
    output logic [OCC_WIDTH-1:0] o_occupancy,
    output logic                 o_error
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        fifo_parameters_must_be_valid invalid_parameters ();
    end else begin : g_fifo
        logic [DATA_BITS-1:0] memory [STORAGE_DEPTH];
        logic [PTR_WIDTH-1:0] read_pointer, write_pointer;
        logic [PTR_WIDTH-1:0] read_next, write_next;
        logic [OCC_WIDTH-1:0] occupancy_next;
        logic push, pop, storage_write_enable, stored, pass, flush;
        logic [PTR_WIDTH-1:0] pointer_distance;
        logic integrity_error;

        assign flush = i_flush === 1'b1;
        assign stored = o_occupancy != '0;
        assign o_empty = !stored;
        assign o_full = o_occupancy == OCC_WIDTH'(DEPTH);
        assign o_almost_empty = o_occupancy <= OCC_WIDTH'(ALMOST_EMPTY_LEVEL);
        assign o_almost_full = o_occupancy >= OCC_WIDTH'(ALMOST_FULL_LEVEL);
        // An empty fall-through FIFO offers the producer's item directly.
        assign pass = FALL_THROUGH == 1 && !stored && i_valid && i_ready && !flush;
        assign o_valid = !flush && (stored || (FALL_THROUGH == 1 && i_valid));
        // At full capacity the outgoing item frees its slot on the same edge.
        assign o_ready = !flush && (!o_full || (stored && i_ready));
        assign push = i_valid && o_ready && !pass;
        assign pop = stored && i_ready && !flush;
        assign storage_write_enable = i_rstb && push;

        // Explicit terminal comparison also handles depth one and odd depths.
        assign read_next = flush ? '0 :
            read_pointer == PTR_WIDTH'(DEPTH - 1) ? '0 : read_pointer + 1'b1;
        assign write_next = flush ? '0 :
            write_pointer == PTR_WIDTH'(DEPTH - 1) ? '0 : write_pointer + 1'b1;
        assign occupancy_next = flush ? '0 : pop ? o_occupancy - 1'b1 : o_occupancy + 1'b1;

        // Duplicate pointer check: the pointer distance must match occupancy.
        assign pointer_distance = write_pointer >= read_pointer ?
            write_pointer - read_pointer : PTR_WIDTH'(DEPTH) - read_pointer + write_pointer;
        assign integrity_error = o_occupancy > OCC_WIDTH'(DEPTH) ||
            int'(read_pointer) >= DEPTH || int'(write_pointer) >= DEPTH ||
            (DEPTH > 1 && 32'(pointer_distance) != 32'(o_occupancy) % DEPTH);

        dff #(.WIDTH(1), .ASYNC_RESET(ASYNC_RESET != 0)) u_error (
            .i_clk(i_clk),
            .i_rstb(i_rstb),
            .i_enable(flush || integrity_error),
            .i_d(!flush),
            .o_q(o_error)
        );

        dff #(.WIDTH(PTR_WIDTH), .ASYNC_RESET(ASYNC_RESET != 0)) u_read_pointer (
            .i_clk(i_clk),
            .i_rstb(i_rstb),
            .i_enable(pop || flush),
            .i_d(read_next),
            .o_q(read_pointer)
        );

        dff #(.WIDTH(PTR_WIDTH), .ASYNC_RESET(ASYNC_RESET != 0)) u_write_pointer (
            .i_clk(i_clk),
            .i_rstb(i_rstb),
            .i_enable(push || flush),
            .i_d(write_next),
            .o_q(write_pointer)
        );

        dff #(.WIDTH(OCC_WIDTH), .ASYNC_RESET(ASYNC_RESET != 0)) u_occupancy (
            .i_clk(i_clk),
            .i_rstb(i_rstb),
            .i_enable((push ^ pop) || flush),
            .i_d(occupancy_next),
            .o_q(o_occupancy)
        );

        // Do not reset the data array: only accepted writes may change it.
        // The consumer observes the old head before a same-address NBA write,
        // including consume-and-replace in a one-entry FIFO.
        always_ff @(posedge i_clk) begin
            if (storage_write_enable) memory[write_pointer] <= i_data;
        end

        operand_isolation #(.WIDTH(DATA_BITS)) u_empty_output (
            .i_data(stored ? memory[read_pointer] : i_data),
            .i_isolate(!o_valid),
            .o_data(o_data)
        );
`ifdef MOSAIC_FIFO_ASSERTIONS
        fifo_assertions #(
            .DATA_BITS(DATA_BITS),
            .DEPTH(DEPTH),
            .OCC_WIDTH(OCC_WIDTH),
            .FALL_THROUGH(FALL_THROUGH),
            .ASYNC_RESET(ASYNC_RESET)
        ) u_assertions (
            .i_clk(i_clk), .i_rstb(i_rstb), .i_flush(i_flush), .i_valid(i_valid),
            .o_ready(o_ready), .i_data(i_data), .o_valid(o_valid), .i_ready(i_ready),
            .o_data(o_data), .o_occupancy(o_occupancy), .o_error(o_error)
        );
`endif
    end
endmodule
