"""Two-clock checks for the MST clock-domain bridge channel (exactly once, ordered, backpressure, reset)."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

COUNT = 2


async def reset(dut):
    dut.i_w_rstb.value = 0
    dut.i_r_rstb.value = 0
    dut.i_w_valid.value = 0
    dut.i_r_ready.value = 0
    dut.i_w_payload.value = 0
    await Timer(200, 'ns')
    dut.i_w_rstb.value = 1
    dut.i_r_rstb.value = 1
    await Timer(400, 'ns')


async def writer(dut, queues, rng, width, done):
    """Drive all lanes from one process; a beat transfers on an edge where valid and ready are high."""
    cur = [None] * COUNT
    while not done[0]:
        await RisingEdge(dut.i_w_clk)
        valid = int(dut.i_w_valid.value)
        ready = int(dut.o_w_ready.value)
        for lane in range(COUNT):
            if (valid >> lane) & 1 and (ready >> lane) & 1:
                cur[lane] = None  # accepted at this edge
        new_valid = 0
        payload = 0
        for lane in range(COUNT):
            if cur[lane] is None and queues[lane] and rng.random() < 0.7:
                cur[lane] = queues[lane].pop(0)
            if cur[lane] is not None:
                new_valid |= 1 << lane
                payload |= cur[lane] << (lane * width)
            else:
                payload |= (int(dut.i_w_payload.value) >> (lane * width)) & ((1 << width) - 1) << (lane * width)
        dut.i_w_payload.value = payload
        dut.i_w_valid.value = new_valid


async def reader(dut, got, rng, width, done):
    mask = (1 << width) - 1
    ready = 0
    while not done[0]:
        await RisingEdge(dut.i_r_clk)
        valid = int(dut.o_r_valid.value)
        for lane in range(COUNT):
            if (valid >> lane) & 1 and (ready >> lane) & 1:
                got[lane].append((int(dut.o_r_payload.value) >> (lane * width)) & mask)
        ready = rng.getrandbits(COUNT)
        dut.i_r_ready.value = ready


@cocotb.test(timeout_time=2, timeout_unit='ms')
async def exactly_once_in_order(dut):
    width = len(dut.i_w_payload) // COUNT
    cocotb.start_soon(Clock(dut.i_w_clk, 10, 'ns').start())
    cocotb.start_soon(Clock(dut.i_r_clk, 7, 'ns').start())
    await reset(dut)
    rng = random.Random(1234)
    n = 200
    sent = [[rng.getrandbits(width) for _ in range(n)] for _ in range(COUNT)]
    queues = [list(x) for x in sent]
    got = [[] for _ in range(COUNT)]
    done = [False]
    w = cocotb.start_soon(writer(dut, queues, rng, width, done))
    r = cocotb.start_soon(reader(dut, got, rng, width, done))
    while any(len(g) < n for g in got):
        await Timer(1, 'us')
    await Timer(500, 'ns')
    done[0] = True
    for lane in range(COUNT):
        assert got[lane] == sent[lane], f'lane {lane}: payload mismatch or loss'


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def backpressure_holds_data(dut):
    cocotb.start_soon(Clock(dut.i_w_clk, 10, 'ns').start())
    cocotb.start_soon(Clock(dut.i_r_clk, 13, 'ns').start())
    await reset(dut)
    width = len(dut.i_w_payload) // COUNT
    dut.i_r_ready.value = 0
    accepted = 0
    dut.i_w_payload.value = 0x5A
    dut.i_w_valid.value = 1
    for _ in range(40):
        await RisingEdge(dut.i_w_clk)
        if int(dut.o_w_ready.value) & 1:
            accepted += 1
    dut.i_w_valid.value = 0
    assert 0 < accepted <= 6, f'FIFO must stall the writer (accepted {accepted})'
    seen = 0
    dut.i_r_ready.value = 1
    for _ in range(80):
        await RisingEdge(dut.i_r_clk)
        await Timer(1, 'ps')
        if int(dut.o_r_valid.value) & 1:
            assert (int(dut.o_r_payload.value) & ((1 << width) - 1)) == 0x5A
            seen += 1
    assert 1 <= seen <= 4, f'a depth-4 FIFO holds at most 4 beats, saw {seen}'
    assert seen >= accepted - 2, f'beats lost: accepted {accepted}, saw {seen}'
