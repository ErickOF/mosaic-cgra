`timescale 1ns / 1ps

// Verification-only immediate assertions for spec 8.18, instantiated by the
// optional MOSAIC_FIFO_ASSERTIONS hook in basic/fifo.sv. An independent
// reference queue checks that occupancy stays legal and matches the queue,
// that every accepted token leaves exactly once and in order (no loss, no
// duplicate), that a stalled head keeps valid and data stable, and that flush
// blocks both handshakes and empties the FIFO. Checking pauses on unknown
// controls or a raised integrity error and resumes after reset or flush.
module fifo_assertions #(
    parameter integer DATA_BITS = 32,
    parameter integer DEPTH = 4,
    parameter integer OCC_WIDTH = 3,
    parameter integer FALL_THROUGH = 0,
    parameter integer ASYNC_RESET = 0
) (
    input wire i_clk, i_rstb, i_flush, i_valid, o_ready,
    input wire [DATA_BITS-1:0] i_data,
    input wire o_valid, i_ready,
    input wire [DATA_BITS-1:0] o_data,
    input wire [OCC_WIDTH-1:0] o_occupancy,
    input wire o_error
);
    localparam integer SLOTS = DEPTH + 1;
    logic [DATA_BITS-1:0] model [SLOTS];
    integer head = 0;
    integer count = 0;
    bit known = 1'b1;
    bit stalled = 1'b0;
    logic [DATA_BITS-1:0] stalled_data;

    task automatic clear;
        begin
            head = 0;
            count = 0;
            stalled = 1'b0;
            known = 1'b1;
        end
    endtask

    always @(negedge i_rstb) if (ASYNC_RESET != 0) clear();

    always @(posedge i_clk) begin : check
        bit accepted, delivered;
        integer held;
        logic [DATA_BITS-1:0] expected;
        if (i_rstb === 1'b0) clear();
        else if (!known || ^{i_rstb, i_flush, i_valid, i_ready, o_valid, o_ready} === 1'bx ||
                o_error === 1'b1) begin
            known = 1'b0;
            stalled = 1'b0;
            if (i_rstb === 1'b1 && i_flush === 1'b1 && o_error !== 1'b1) clear();
        end else begin
            assert (o_occupancy <= OCC_WIDTH'(DEPTH))
                else $fatal(1, "FIFO assertion failed: occupancy %0d above depth", o_occupancy);
            assert (32'(o_occupancy) == count)
                else $fatal(1, "FIFO assertion failed: occupancy %0d, reference %0d", o_occupancy, count);
            if (stalled && i_flush === 1'b0) begin
                assert (o_valid === 1'b1 && o_data === stalled_data)
                    else $fatal(1, "FIFO assertion failed: stalled head changed");
            end
            stalled = 1'b0;
            if (i_flush === 1'b1) begin
                assert (o_valid === 1'b0 && o_ready === 1'b0)
                    else $fatal(1, "FIFO assertion failed: handshake during flush");
                clear();
            end else begin
                accepted = i_valid && o_ready;
                delivered = o_valid && i_ready;
                held = count;
                if (delivered) begin
                    assert (held > 0 || (FALL_THROUGH != 0 && accepted))
                        else $fatal(1, "FIFO assertion failed: output token without input");
                    expected = held > 0 ? model[head] : i_data;
                    assert (o_data === expected)
                        else $fatal(1, "FIFO assertion failed: token out of order");
                end
                if (delivered && held > 0) begin
                    head = (head + 1) % SLOTS;
                    count = count - 1;
                end
                // An empty fall-through FIFO passes the input straight out.
                if (accepted && !(delivered && held == 0)) begin
                    model[(head + count) % SLOTS] = i_data;
                    count = count + 1;
                end
                assert (count <= DEPTH)
                    else $fatal(1, "FIFO assertion failed: accepted beyond depth");
                if (o_valid === 1'b1 && i_ready === 1'b0 && 32'(o_occupancy) > 0) begin
                    stalled = 1'b1;
                    stalled_data = o_data;
                end
            end
        end
    end
endmodule
