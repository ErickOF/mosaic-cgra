`timescale 1ns / 1ps

// Wide-value serialization over a narrower physical link (spec 9.6, strategy 3).
//
// Contract:
//   * Division: a WIDE_WIDTH value is cut into BEATS = ceil(WIDE_WIDTH/LINK_WIDTH)
//     beats of LINK_WIDTH bits. Beat k carries value bits [k*LINK_WIDTH +: LINK_WIDTH];
//     bits above WIDE_WIDTH in the final beat are zero.
//   * Order: beats leave least-significant first on one in-order valid/ready
//     channel. The final beat raises o_last. Metadata repeats on every beat.
//   * Reconstruction: the receiver (SERIALIZE=0) places beat k at the same bit
//     offset and presents the value after the beat that carries last. A shorter
//     sequence is zero-extended (a narrower sender). A sequence with more than
//     BEATS beats, or nonzero bits beyond WIDE_WIDTH, is incompatible narrowing:
//     the receiver discards the rest of that sequence through its last beat and
//     sets the sticky o_error, so a value is never silently truncated.
//   * Synchronization: one value is in flight per adapter; i_flush drops the
//     partial value. Static circuits keep beats of one value contiguous, so no
//     sequence tag is carried.
//
// SERIALIZE=1 converts a wide producer into link beats; SERIALIZE=0 converts link
// beats into a wide consumer value. With BEATS=1 both directions are a
// combinational pass-through that only adds the last flag.
module link_width_adapter #(
    parameter WIDE_WIDTH = 128,
    parameter LINK_WIDTH = 32,
    parameter METADATA_WIDTH = 8,
    parameter SERIALIZE = 1,
    parameter ASYNC_RESET = 0,
    localparam bit PARAMETERS_VALID =
        ((WIDE_WIDTH >= 1 && WIDE_WIDTH <= 4096) === 1'b1) &&
        (((^WIDE_WIDTH == 1'b0) || (^WIDE_WIDTH == 1'b1)) === 1'b1) &&
        ((LINK_WIDTH >= 1 && LINK_WIDTH <= WIDE_WIDTH) === 1'b1) &&
        (((^LINK_WIDTH == 1'b0) || (^LINK_WIDTH == 1'b1)) === 1'b1) &&
        ((METADATA_WIDTH >= 1 && METADATA_WIDTH <= 1024) === 1'b1) &&
        (((^METADATA_WIDTH == 1'b0) || (^METADATA_WIDTH == 1'b1)) === 1'b1) &&
        ((SERIALIZE === 0) || (SERIALIZE === 1)) &&
        ((ASYNC_RESET === 0) || (ASYNC_RESET === 1)),
    localparam int W = PARAMETERS_VALID ? WIDE_WIDTH : 1,
    localparam int L = PARAMETERS_VALID ? LINK_WIDTH : 1,
    localparam int M = PARAMETERS_VALID ? METADATA_WIDTH : 1,
    localparam int BEATS = (W + L - 1) / L,
    localparam int BW = BEATS > 1 ? $clog2(BEATS + 1) : 1,
    localparam int PW = BEATS * L
) (
    input logic i_clk,
    input logic i_rstb,
    input logic i_flush,
    input logic i_error_clear,
    // Wide side (producer when SERIALIZE=1, consumer when SERIALIZE=0).
    input logic i_wide_valid,
    output logic o_wide_ready,
    input logic [W-1:0] i_wide_data,
    input logic [M-1:0] i_wide_metadata,
    output logic o_wide_valid,
    input logic i_wide_ready,
    output logic [W-1:0] o_wide_data,
    output logic [M-1:0] o_wide_metadata,
    // Link side.
    input logic i_link_valid,
    output logic o_link_ready,
    input logic [L-1:0] i_link_data,
    input logic i_link_last,
    input logic [M-1:0] i_link_metadata,
    output logic o_link_valid,
    input logic i_link_ready,
    output logic [L-1:0] o_link_data,
    output logic o_link_last,
    output logic [M-1:0] o_link_metadata,
    output logic o_busy,
    output logic o_error
);
    if (!PARAMETERS_VALID) begin : g_invalid_parameters
        link_width_adapter_parameters_must_be_valid invalid_parameters ();
    end else if (SERIALIZE == 1) begin : g_serialize
        wire [PW-1:0] padded = PW'(i_wide_data);
        wire [PW-1:0] held;
        wire [M-1:0] held_metadata;
        wire [BW-1:0] index;
        wire full;
        wire take = o_wide_ready && i_wide_valid === 1'b1;
        wire [PW-1:0] source = full ? held : padded;
        wire [BW-1:0] beat = full ? index : '0;
        wire final_beat = 32'(beat) == BEATS - 1;
        wire send = (full || i_wide_valid === 1'b1) && i_link_ready === 1'b1 &&
            !(i_flush === 1'b1);
        wire next_full = !(i_flush === 1'b1) && (full ? !(send && final_beat) :
            (take && !(send && final_beat)));

        assign o_wide_ready = !full && !(i_flush === 1'b1) &&
            (BEATS == 1 ? i_link_ready === 1'b1 : 1'b1);
        assign o_link_valid = !(i_flush === 1'b1) && (full || i_wide_valid === 1'b1);
        assign o_link_data = source[32'(beat)*L+:L];
        assign o_link_last = final_beat;
        assign o_link_metadata = full ? held_metadata : i_wide_metadata;
        assign o_busy = full;
        assign o_error = 1'b0;
        assign o_wide_valid = 1'b0;
        assign o_wide_data = '0;
        assign o_wide_metadata = '0;
        assign o_link_ready = 1'b0;

        dff #(.WIDTH(1), .ASYNC_RESET(ASYNC_RESET != 0)) u_full (
            .i_clk(i_clk), .i_rstb(i_rstb), .i_enable(1'b1), .i_d(next_full), .o_q(full));
        dff #(.WIDTH(PW + M), .ASYNC_RESET(ASYNC_RESET != 0)) u_value (
            .i_clk(i_clk), .i_rstb(i_rstb), .i_enable(take),
            .i_d({padded, i_wide_metadata}), .o_q({held, held_metadata}));
        dff #(.WIDTH(BW), .ASYNC_RESET(ASYNC_RESET != 0)) u_index (
            .i_clk(i_clk), .i_rstb(i_rstb), .i_enable(send || i_flush === 1'b1),
            .i_d(i_flush === 1'b1 || final_beat ? BW'(0) : beat + 1'b1), .o_q(index));
    end else begin : g_deserialize
        wire [PW-1:0] gathered;
        wire [M-1:0] gathered_metadata;
        wire [BW-1:0] index;
        wire done;
        wire dropping;
        wire error_state;
        wire flush = i_flush === 1'b1;
        // A completed value waits for the wide consumer before more beats enter.
        wire accept = !done && !flush && i_link_valid === 1'b1;
        wire overflow = accept && !dropping && 32'(index) >= BEATS;
        wire [PW-1:0] placed = 32'(index) < BEATS ?
            PW'(i_link_data) << (32'(index) * L) : '0;
        wire [PW-1:0] cleared = 32'(index) == 0 ? '0 : gathered;
        wire [PW-1:0] next_value = cleared | placed;
        wire excess = PW > W && accept && !dropping && 32'(index) < BEATS &&
            (next_value >> W) != 0;
        wire bad = overflow || excess;
        wire complete = accept && i_link_last === 1'b1 && !dropping && !bad;
        wire deliver = done && i_wide_ready === 1'b1;
        wire next_done = !flush && (done ? !deliver : complete);
        wire next_dropping = !flush && (dropping || bad) && !(accept && i_link_last === 1'b1);
        wire [BW-1:0] next_index = flush || (accept && i_link_last === 1'b1) ? BW'(0) :
            accept && 32'(index) < BEATS ? index + 1'b1 : index;
        wire next_error = !(i_error_clear === 1'b1) && (error_state || bad);

        assign o_link_ready = !done && !flush;
        assign o_wide_valid = done && !flush;
        assign o_wide_data = W'(gathered);
        assign o_wide_metadata = gathered_metadata;
        assign o_busy = done || 32'(index) != 0 || dropping;
        assign o_error = error_state;
        assign o_wide_ready = 1'b0;
        assign o_link_valid = 1'b0;
        assign o_link_data = '0;
        assign o_link_last = 1'b0;
        assign o_link_metadata = '0;

        dff #(.WIDTH(3), .ASYNC_RESET(ASYNC_RESET != 0)) u_state (
            .i_clk(i_clk), .i_rstb(i_rstb), .i_enable(1'b1),
            .i_d({next_done, next_dropping, next_error}), .o_q({done, dropping, error_state}));
        dff #(.WIDTH(BW), .ASYNC_RESET(ASYNC_RESET != 0)) u_index (
            .i_clk(i_clk), .i_rstb(i_rstb), .i_enable(1'b1), .i_d(next_index), .o_q(index));
        dff #(.WIDTH(PW + M), .ASYNC_RESET(ASYNC_RESET != 0)) u_value (
            .i_clk(i_clk), .i_rstb(i_rstb), .i_enable(accept && !dropping && !bad),
            .i_d({next_value, i_link_metadata}), .o_q({gathered, gathered_metadata}));
    end
endmodule
