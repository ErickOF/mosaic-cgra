"""Native dot/FIR programs; no host arithmetic contributes to DUT results."""

from bct.model import pack as bct_pack, sources as bct_sources
from vct.model import pack as vct_pack, sources as vct_sources, payload
from mst.model import stream_beats


def compute_contexts(module, p, case, vector, monitor):
    """Return the native context images used by each workload."""
    family = case["workload"]
    if module == "bct":
        s = bct_sources(p)
        base = dict(schema=1, signed_a=1, signed_b=1, output_mask=1,
                    iterations=1, terminal=1, monitor=monitor)
        if family in ("dot", "matvec"):
            operations = [(0, dict(fu=0, opcode=16, source_a=0))] if vector else [
                (0, dict(fu=1, source_a=0, source_b=1))]
            operations.append((1, dict(fu=0, opcode=0, source_a=0, source_b=1)))
        else:
            coefficients = [case["coefficients"][0] if family == "fir" else case["coefficient"]] * 2
            operations = [(cid, dict(source_a=0, source_b=s["immediate"], source_c=1,
                immediates=k & ((1 << p["DATA_WIDTH"]) - 1),
                fu=0 if vector else 2, opcode=16 if vector else 0))
                for cid, k in enumerate(coefficients)]
        return [(cid, bct_pack(p, base | ctx)) for cid, ctx in operations]
    s = vct_sources(p)
    base = dict(schema=1, signed_mode=1, format_a=0, format_b=0, format_c=2,
        source_a=0, lane_mask=(1 << p["NUM_LANES"]) - 1,
        runtime_tail=(1 << p["NUM_LANES"]) - 1, tail_mask=1,
        output_mask=1, iterations=1, terminal=1, monitor=monitor)
    if family in ("dot", "matvec"):
        operations = [(cid, dict(fu=2, opcode=0, source_b=1, result_format=4)) for cid in (0, 1)]
    else:
        coefficients = [case["coefficients"][0] if family == "fir" else case["coefficient"]] * 3
        operations = [(cid, dict(fu=0, opcode=21, source_b=s["immediate"], source_c=1,
            immediate=payload([k] * p["NUM_LANES"], p["ELEMENT_WIDTH"]), result_format=2))
            for cid, k in enumerate(coefficients)]
    return [(cid, vct_pack(p, base | ctx)) for cid, ctx in operations]


class NativeKernels:
    async def start_compute(self, ident, cid):
        await self.idle(1, **{f"i_thesis_tile_{ident}_stall": 1})
        await self.request(ident, "cfg", 3, context=cid)
        await self.request(ident, "runtime", 1, context=cid)

    async def store_compute(self, ident, store):
        metadata = stream_beats(self.tiles[self.msts[0]]["parameters"], store,
                                [0], source=True)[0][1]
        await self.adapt(self.msts[0], 0, metadata)
        await self.route(ident, self.msts[0])
        if self.job["backpressure"]:
            await self.wait(lambda: bool(self.driver.last.get(
                f"o_thesis_tile_{ident}_data_out_valid")), "Pending native kernel result")
            await self.idle(11)
        await self.idle(1, **{f"i_thesis_tile_{ident}_stall": 0})
        await self.completion(self.msts[0], store)
        await self.idle(8)

    async def scalar_pair(self, case, cid, left, right, destination, *, byte=False):
        ident = self.bct
        await self.start_compute(ident, cid)
        store = self.descriptor(self.msts[0], store=True, destination=destination,
                                element_log2=4, output_log2=2)
        await self.submit(self.msts[0], store)
        meta = (self.versions[ident, cid] << 2) | cid
        for source, address, port in ((self.msts[0], left, 0), (self.msts[1], right, 1)):
            load = self.descriptor(source, address=address, element_log2=0 if byte else 2,
                                   output_log2=4)
            await self.transfer_to(source, ident, load, port=port, metadata=meta)
            await self.probe_pending_off(ident)
        await self.store_compute(ident, store)

    async def dot_kernel(self, case, lanes):
        m = case["memory"]
        partial = 896
        offset = 0
        while offset < case["count"]:
            active = min(lanes, case["count"] - offset)
            active = 1 << (active.bit_length() - 1)
            if self.vct is None:
                await self.scalar_pair(case, 0, m["x_base"] + offset, m["y_base"] + offset,
                                       partial, byte=True)
            else:
                bct, vct = self.bct, self.vct
                cid = self.packet_index % 2
                if self.job.get("routes_first"):
                    # As in AXPY: this route needs no compute body and can cover a wake-up.
                    await self.route(self.msts[0], bct, 0)
                    self.prepared_route = (self.msts[0], bct, 0)
                await self.start_compute(bct, 0)
                await self.start_compute(vct, cid)
                store = self.descriptor(self.msts[0], store=True, destination=partial,
                                        element_log2=2, output_log2=2)
                await self.submit(self.msts[0], store)
                load = self.descriptor(self.msts[0], address=m["x_base"] + offset,
                                        element_log2=0, lanes_log2=active.bit_length() - 1)
                await self.transfer_to(self.msts[0], bct, load,
                                       metadata=self.versions[bct, 0] << 2)
                await self.probe_pending_off(bct)
                meta = self.vector_metadata(vct, cid, active)
                await self.transfer_to(bct, vct, None, metadata=meta)
                load = self.descriptor(self.msts[1], address=m["y_base"] + offset,
                                        element_log2=0, lanes_log2=active.bit_length() - 1)
                await self.transfer_to(self.msts[1], vct, load, port=1, metadata=meta)
                await self.store_compute(vct, store)
            await self.scalar_pair(case, 1, partial, m["output_base"], m["output_base"])
            # Independent scratch oracle only; it never drives a DUT operand.
            self.dot_last_partial = sum(case["x"][i] * case["y"][i]
                for i in range(offset, offset + active)) & 0xFFFFFFFF
            offset += active
            self.packet_index += 1

    async def matvec_kernel(self, case, lanes):
        """Each row is one dot product; consecutive rows alternate the mapped pairs."""
        m, columns = case["memory"], case["count"]
        home = self.bct, self.vct
        for row in range(case["rows"]):
            self.bct, self.vct = self.pairs[row % len(self.pairs)]
            stage = dict(case, workload="dot", y=case["y"][row * columns:(row + 1) * columns],
                memory=m | dict(y_base=m["y_base"] + row * columns,
                                output_base=m["output_base"] + 4 * row))
            await self.dot_kernel(stage, lanes)
        self.bct, self.vct = home

    async def fir_kernel(self, case, lanes):
        m = case["memory"]
        for tap, _ in enumerate(case["coefficients"]):
            stage = dict(case, workload="axpy", coefficient=case["coefficients"][tap],
                memory=m | dict(x_base=m["x_base"] + 64 * tap,
                y_base=m["y_base"] if tap == 0 else m["output_base"]))
            if tap:
                await self.configure(stage, reload=True)
            self.driver.phase = "kernel"
            offset = 0
            while offset < case["count"]:
                active = min(lanes, case["count"] - offset)
                active = 1 << (active.bit_length() - 1)
                await self.activity_pause()
                await self.axpy_group(stage, offset, active)
                offset += active

    def vector_metadata(self, ident, cid, active, *, accumulator=False):
        p = self.tiles[ident]["parameters"]
        full = (1 << p["NUM_LANES"]) - 1
        base = 2 + p["CONTEXT_VERSION_WIDTH"]
        meta = (self.versions[ident, cid] << 2) | cid | (full << (base + 3))
        meta |= 1 << (base + 3 + p["NUM_LANES"])
        meta |= ((1 << active) - 1) << (base + 4 + p["NUM_LANES"])
        return meta | ((2 << base) if accumulator else 0)
