"""Execute real SRAM/MST/BCT/VCT kernels on exported experimental flat grids."""

import json
import importlib.util
import os
from pathlib import Path
import sys

import cocotb
from cocotb.utils import get_sim_time
from pyuvm import uvm_component

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cases import ROOT, digest
from schedule import schedule, grouping_candidates
import wakeup
sys.path[:0] = [str(ROOT / "src/val/mosaic_blocks"), str(ROOT / "src/val/lib")]
from validation.driver import ExperimentDriver
from bct.model import pack as bct_pack, sources as bct_sources
from vct.model import pack as vct_pack, sources as vct_sources, payload
from mst.model import pack as mst_pack, stream_beats
from tile_shell.model import crc32c
from validation.kernels import NativeKernels, compute_contexts


# Cycles from the ACTIVE answer until the shell sees the isolation open: the supply
# peer answers after three cycles and the shell registers it once.
ISOLATION_RELEASE = 4


class ThesisExecutor(NativeKernels, uvm_component):
    def build_phase(self):
        self.bundle = Path(os.environ["THESIS_BUNDLE"])
        self.output = Path(os.environ["THESIS_OUTPUT"])
        self.manifest = json.loads((self.bundle / "manifest.json").read_text())
        self.ports = json.loads((self.bundle / "ports.json").read_text())
        self.jobs = json.loads(Path(os.environ["THESIS_JOBS"]).read_text())
        self.driver = ExperimentDriver("driver", self)
        self.tiles = {t["id"]: t for t in self.manifest["tile_parameter_table"]}
        self.positions = {t["id"]: (t["row"], t["col"])
                          for t in self.manifest["descriptor"]["tiles"]}
        self.tag = 0
        self.command = 0
        self.current = None
        self.calendars = {}

    async def run_phase(self):
        self.raise_objection()
        reports = []
        for index, job in enumerate(self.jobs):
            self.current = dict(schema="native-functional-v2", status="FAIL", job=job, phase="reset", windows={}, metrics={},
                                configuration_responses=[], descriptors=[])
            self.case_output = self.output / f"case_{index:02d}"
            self.case_output.mkdir(parents=True, exist_ok=True)
            self.driver.reported_phase = None
            self.driver.progress(f"job {index + 1}/{len(self.jobs)} starting: "
                                 f"{job['case']['case_id']} | artifacts={self.case_output}")
            try:
                await self.execute(job)
                self.current["status"] = "PASS"
            finally:
                self.current["phase"] = self.driver.phase
                (self.case_output / "functional.json").write_text(
                    json.dumps(self.current, indent=2) + "\n")
                (self.case_output / "trace.json").write_text(
                    json.dumps(self.driver.trace, indent=2) + "\n")
                reports.append(str(self.case_output / "functional.json"))
                self.driver.progress(f"job {index + 1}/{len(self.jobs)} "
                                     f"{self.current['status']} | report={reports[-1]}")
        Path(os.environ["THESIS_COVERAGE_FILE"]).write_text(json.dumps(dict(
            status="PASS", framework="PyUVM", reports=reports,
            goals=dict(real_sram=True, native_kernels=True, exact_output=True,
                       sentinels=True, stable_backpressure=True)), indent=2) + "\n")
        self.drop_objection()

    async def reset(self):
        d = self.driver
        d.trace, d.pending_outputs, d.peer_history = [], {}, {}
        d.phase = "reset"
        # The fixed reset/warm-up interval clocks the mapped design before any
        # automatic output sampling. Timing, stimulus and phase markers remain
        # identical in the marker run and the SAIF replay.
        d.reset_active = True
        d.cycles = 0
        self.time_origin_ns = float(get_sim_time(unit="ns"))
        self.packet_index = 0
        d.tiles = list(self.tiles.values())
        d.sample_ports = [n for n, (direction, _) in self.ports.items()
            if direction == "output" and (n == "o_memory_bank_conflict" or
                n.startswith("o_thesis_") or n.endswith((
                "status_error", "status_fatal_error", "status_error_code", "status_power_state",
                "body_power_enable", "body_isolate")))]
        for name, (direction, _) in self.ports.items():
            if direction == "input":
                getattr(cocotb.top, name).value = 0
        values = dict(i_enable=1)
        for name, (direction, width) in self.ports.items():
            if direction == "input" and name.endswith(("response_ready", "rsp_ready",
                    "completion_ready", "rejection_ready", "event_out_ready", "event_ready",
                    "predicate_out_ready",
                    "memory_bank_power_ack")):
                values[name] = (1 << width) - 1
        for _ in range(5):
            await d.cycle(values | dict(i_rstb=0))
        for _ in range(40):
            await d.cycle(dict(i_rstb=1))
        d.reset_active = False

    async def idle(self, count=1, **values):
        for _ in range(count):
            await self.driver.cycle(values)

    async def wait(self, condition, label, limit=2000):
        for _ in range(limit):
            if condition():
                return
            await self.driver.cycle()
        raise AssertionError(f"{label} timed out in {self.driver.phase}; "
                             f"pending={self.driver.pending_outputs}; cycle={self.driver.cycles}")

    def wake_domain(self, ident):
        """Tiles that share the supply domain of this body."""
        return next(d for d in self.wake_domains if ident in d)

    async def need_body(self, ident):
        """Mark the first need of a body and hold the program until it is on.

        The always-on reference passes in the same cycle. With a right calendar the
        anticipated policy does too. If the domain is off, or still waking, the
        program waits here, so a wrong calendar costs cycles and never a result.
        """
        d = self.driver
        start = d.cycles
        d.trace.append(dict(kind="body_use", tile=ident, cycle=start, phase=d.phase))
        if d.agent is None:
            return
        d.agent.hold(ident)
        members = self.wake_domain(ident)
        for tile in members:
            d.agent.cancel_off(tile, d.cycles)
        while True:
            state = {t: int(getattr(cocotb.top, f"o_tile_{t}_status_power_state").value)
                     for t in members}
            # The shell answers ACTIVE when it drops the isolation request, but it rejects
            # a start until the acknowledgement has dropped too.
            if all(state[t] in wakeup.SETTLED and not d.isolation_seen[t] for t in members):
                break
            for tile in members:
                if state[tile] != wakeup.OFF:
                    continue
                if d.agent.pending(tile, wakeup.ACTIVE):
                    d.agent.hurry(tile, d.cycles)
                else:
                    d.agent.add(tile, wakeup.ACTIVE, d.cycles, origin="demand")
            await d.cycle()
            d.agent.postpone()
        if d.cycles != start:
            self.current.setdefault("wake_stalls", []).append(
                self.window(start, d.cycles) | dict(tile=ident))

    async def prelude(self, cycles):
        """Switch every compute body off, or only wait, for the same number of cycles."""
        d, job = self.driver, self.job
        d.phase = "prelude"
        start = d.cycles
        assert not d.pending_outputs
        d.supply_ramp = job["supply_ramp"]
        if job["policy"] != "always_on":
            if job.get("power_request") == "group":
                d.agent = wakeup.GroupPowerAgent(
                    self.manifest["experiment"]["power_group"]["tiles"], self.wake_domains)
            else:
                d.agent = wakeup.PowerAgent(self.wake_domains, job.get("parallel", 0))
            for ident in self.compute:
                d.agent.add(ident, wakeup.OFF, d.cycles + 4, origin="prelude")
        # The memory hold pattern repeats every 11 cycles. Every policy starts the
        # work in the same position of that pattern.
        await self.idle(cycles + (job.get("alignment", 0) - start - cycles) % 11)
        if job["policy"] != "always_on":
            for ident in self.compute:
                assert int(getattr(cocotb.top, f"o_tile_{ident}_status_power_state").value) == 4
                assert int(getattr(cocotb.top, f"o_tile_{ident}_body_power_enable").value) == 0

    def calendar_key(self, **changes):
        job = self.job | changes
        return json.dumps([job["case"]["input_sha256"]] + [job.get(k) for k in (
            "scenario", "backpressure", "alignment", "repetitions", "memory_first",
            "routes_first", "mapping")])

    def arrive(self):
        """Work becomes visible. Only from here on can a policy react to it."""
        d, job = self.driver, self.job
        self.arrival = d.cycles
        if job["policy"] != "early_wake":
            return
        key = self.calendar_key(**({"backpressure": job["calendar_backpressure"]}
                                   if "calendar_backpressure" in job else {}))
        if key not in self.calendars:
            raise ValueError("The anticipated policy needs its always-on reference first")
        prepared = wakeup.plan(self.calendars[key], self.wake_domains, notice=0,
            parallel=job.get("parallel", 0), **{k: job[k] for k in (
                "wake_latency", "off_latency", "margin", "minimum_off")},
            wake_shift=job.get("wake_shift", 0), off_shift=job.get("off_shift", 0))
        self.current["calendar"] = dict(uses=self.calendars[key], **prepared)
        for item in prepared["requests"]:
            d.agent.add(item["tile"], item["state"], self.arrival + item["cycle"],
                        origin="calendar", domain=item["domain"])

    def wake_metrics(self, end):
        """Two measures from the same run, plus supply cycles and sequence checks."""
        d, job = self.driver, self.job
        results = max(e["cycle"] for e in d.trace if e["kind"] == "completion")
        on = wakeup.powered(d.trace, self.compute, self.arrival, end)
        transitions = wakeup.check_sequence(d.trace, self.compute)
        log = [] if d.agent is None else d.agent.log
        self.current["wake_requests"] = log
        # Usable: supply answered, reset released and isolation acknowledged as open.
        latency = {name: [op["done"] - op["requested"] + wait for op in log
                          if op["state"] == state and not op["error"]
                          and op.get("origin") != "prelude"]
                   for name, state, wait in (("wake", 0, ISOLATION_RELEASE), ("off", 4, 0))}
        switched_off = max((op["done"] for op in log if op["state"] == wakeup.OFF
                            and not op["error"] and op.get("origin") != "prelude"), default=end)
        stalls = [w["end_cycle"] - w["start_cycle"] for w in self.current.get("wake_stalls", [])]
        self.current["metrics"].update(scenario=job["scenario"],
            arrival_cycle=self.arrival, arrival_to_results=results - self.arrival,
            arrival_to_end=end - self.arrival, off_after_end=max(0, switched_off - end),
            wake_stall_cycles=sum(stalls),
            wake_stalls=len(stalls),
            powered_cycles={str(t): c for t, c in on.items()}, powered_cycles_total=sum(on.values()),
            domains=[dict(tiles=list(g), powered_cycles=max((on[t] for t in g), default=0))
                     for g in self.wake_domains],
            off_rejected=sum(op["error"] for op in log), transitions=transitions,
            wake_latency_max=max(latency["wake"], default=None),
            off_latency_max=max(latency["off"], default=None))
        if latency["wake"] and max(latency["wake"]) > job["wake_latency"]:
            raise AssertionError(("Wake latency exceeds the calendar", latency["wake"]))

    async def request(self, ident, channel, command, *, context=0, **fields):
        # The shell refuses to allocate, validate, select or start during a power
        # transition. Context words are written in the always-on shell at any time.
        if self.job.get("scenario") and ident in self.compute and (
                channel == "runtime" or command in (2, 3)):
            await self.need_body(ident)
        self.tag = (self.tag + 1) % 256
        prefix = f"tile_{ident}"
        values = dict(command=command, context_id=context, owner_id=5, tag=self.tag)
        values.update(dict(tile_id=ident) if channel == "cfg" else dict(kernel_id=3))
        values.update(fields)
        values = {f"i_{prefix}_{channel}_request_{k}": v for k, v in values.items()}
        ready = f"o_{prefix}_{channel}_request_ready"
        valid = f"i_{prefix}_{channel}_request_valid"
        response = f"o_{prefix}_{channel}_response_"
        for _ in range(500):
            observed = await self.driver.cycle(values | {valid: 1}, [ready])
            if observed[ready]:
                break
        else:
            raise AssertionError((ident, channel, command, "request timeout"))
        names = [response + n for n in ("valid", "error", "error_code", "tag")]
        if channel == "cfg":
            names.append(response + "context_version")
        for _ in range(500):
            observed = await self.driver.cycle({valid: 0}, names)
            if observed[names[0]]:
                record = dict(tile=ident, channel=channel, command=command,
                              cycle=self.driver.cycles,
                              response={n: observed[n] for n in names})
                self.current["configuration_responses"].append(record)
                assert observed[response + "tag"] == self.tag
                assert not observed[response + "error"], record
                if self.driver.agent is not None and channel == "runtime" and command == 1:
                    self.driver.agent.started(ident)
                return observed.get(response + "context_version")
        raise AssertionError((ident, channel, command, "response timeout"))

    async def program(self, ident, context, image):
        p = self.tiles[ident]["parameters"]
        for word in range(p["CONFIG_WORD_COUNT"]):
            await self.request(ident, "cfg", 0, context=context, word_index=word,
                write_data=image >> (64 * word) & ((1 << 64) - 1), write_strobe=255)
        crc = crc32c(image.to_bytes(8 * p["CONFIG_WORD_COUNT"], "little"))
        return await self.request(ident, "cfg", 2, context=context, expected_crc=crc)

    async def host(self, address, *, value=None):
        fields = dict(i_memory_host_req_opcode=int(value is not None),
            i_memory_host_req_addr=address, i_memory_host_req_size=8,
            i_memory_host_req_wdata=value or 0, i_memory_host_req_wstrb=255,
            i_memory_host_req_owner_id=5, i_memory_host_req_kernel_id=3,
            i_memory_host_req_generation=1, i_memory_host_req_tag=13)
        for _ in range(300):
            observed = await self.driver.cycle(fields | dict(i_memory_host_req_valid=1),
                                               ["o_memory_host_req_ready"])
            if observed["o_memory_host_req_ready"]:
                break
        else:
            raise AssertionError("Host SRAM request timed out")
        names = ["o_memory_host_rsp_" + n for n in ("valid", "error", "rdata", "tag")]
        for _ in range(300):
            observed = await self.driver.cycle(dict(i_memory_host_req_valid=0), names)
            if observed[names[0]]:
                assert not observed[names[1]] and observed[names[3]] == 13, observed
                return observed[names[2]]
        raise AssertionError("Host SRAM response timed out")

    async def provision_memory(self, contents):
        d = self.manifest["descriptor"]
        clients = len(self.manifest["scratchpad_clients"])
        values = dict(i_memory_region_cmd_valid=1, i_memory_region_cmd_opcode=1,
            i_memory_region_owner_id=5, i_memory_region_kernel_id=3,
            i_memory_region_base=0, i_memory_region_limit=len(contents), i_memory_region_state=5,
            i_memory_region_contents_valid=1, i_memory_region_read_mask=(1 << clients) - 1,
            i_memory_region_write_mask=(1 << clients) - 1)
        for _ in range(100):
            observed = await self.driver.cycle(values, ["o_memory_region_cmd_ready"])
            if observed["o_memory_region_cmd_ready"]:
                break
        else:
            raise AssertionError("Region request timed out")
        for _ in range(100):
            observed = await self.driver.cycle(dict(i_memory_region_cmd_valid=0),
                ["o_memory_region_rsp_valid", "o_memory_region_rsp_error"])
            if observed["o_memory_region_rsp_valid"]:
                assert not observed["o_memory_region_rsp_error"]
                break
        else:
            raise AssertionError("Region response timed out")
        for address in range(0, len(contents), 8):
            await self.host(address, value=int.from_bytes(contents[address:address + 8], "little"))

    async def management(self, ident):
        p = self.tiles[ident]["parameters"]
        record = mst_pack(p, "region", dict(valid=1, generation=1, space=0, base=0,
            limit=self.capacity, owner=5, kernel=3, allocation=1, read_enable=1,
            write_enable=1, dma_enable=1, channel_mask=255, buffer_mask=3))
        prefix = f"tile_{ident}"
        for _ in range(100):
            observed = await self.driver.cycle({f"i_{prefix}_region_valid": 1,
                f"i_{prefix}_region_index": 0, f"i_{prefix}_region_record": record},
                [f"o_{prefix}_region_ready"])
            if observed[f"o_{prefix}_region_ready"]:
                break
        else:
            raise AssertionError("MST region request timed out")
        observed = await self.driver.cycle({f"i_{prefix}_region_valid": 0},
            [f"o_{prefix}_region_response_valid", f"o_{prefix}_region_response_error"])
        assert observed[f"o_{prefix}_region_response_valid"]
        assert not observed[f"o_{prefix}_region_response_error"]

    def path(self, source, destination, mode="short"):
        start, finish = self.positions[source], self.positions[destination]
        rows, cols = self.manifest["descriptor"]["rows"], self.manifest["descriptor"]["cols"]
        # Enumerate simple paths deterministically; detours add two hops when available.
        distance = abs(start[0] - finish[0]) + abs(start[1] - finish[1])
        target = distance + (2 if mode == "detour" else 0)
        def visit(path):
            r, c = path[-1]
            if (r, c) == finish:
                return path if len(path) - 1 == target else None
            if len(path) - 1 >= target:
                return None
            for dr, dc in ((0, 1), (1, 0), (0, -1), (-1, 0)):
                nxt = r + dr, c + dc
                remaining = abs(nxt[0] - finish[0]) + abs(nxt[1] - finish[1])
                if (0 <= nxt[0] < rows and 0 <= nxt[1] < cols and nxt not in path
                        and len(path) + remaining <= target):
                    found = visit(path + [nxt])
                    if found:
                        return found
            return None
        found = visit([start])
        if found is None:
            raise AssertionError(("No legal route", source, destination, mode))
        by_position = {pos: ident for ident, pos in self.positions.items()}
        return [by_position[pos] for pos in found]

    async def route(self, source, destination, port=0):
        previous_phase = self.driver.phase
        self.driver.phase = "route_configuration"
        start = self.driver.cycles
        path = self.path(source, destination, self.job.get("route", "short"))
        directions = {(-1, 0): 2, (0, 1): 3, (1, 0): 4, (0, -1): 5}
        selections = {}
        for index, ident in enumerate(path):
            pos = self.positions[ident]
            incoming = 0 if index == 0 else directions[tuple(
                a - b for a, b in zip(self.positions[path[index - 1]], pos))]
            outgoing = port if index == len(path) - 1 else directions[tuple(
                a - b for a, b in zip(self.positions[path[index + 1]], pos))]
            selections[ident] = outgoing, incoming
        for ident in self.tiles:
            outgoing, incoming = selections.get(ident, (0, 0))
            values = {f"i_route_{ident}_config_valid": 1,
                f"i_route_{ident}_config_output_enable": (1 << outgoing) if ident in selections else 0,
                f"i_route_{ident}_config_output_select": incoming << (3 * outgoing)}
            for _ in range(100):
                observed = await self.driver.cycle(values, [f"o_route_{ident}_config_ready"])
                if observed[f"o_route_{ident}_config_ready"]:
                    break
            else:
                raise AssertionError(("Route config timeout", ident, path))
            await self.driver.cycle({f"i_route_{ident}_config_valid": 0})
        self.driver.trace.append(dict(kind="route", phase=self.driver.phase,
            cycle=self.driver.cycles, source=source, destination=destination, port=port,
            tiles=path, hops=len(path) - 1, selections=selections))
        self.current["windows"].setdefault("configuration_segments", []).append(
            self.window(start, self.driver.cycles) | dict(kind="routes"))
        self.driver.phase = previous_phase

    async def adapt(self, ident, port, metadata):
        await self.driver.cycle({f"i_thesis_{ident}_adapt_{port}": 1,
                                 f"i_thesis_{ident}_metadata_{port}": metadata})

    def descriptor(self, ident, *, store=False, copy=False, address=0, destination=0,
                   element_log2=2, lanes_log2=0, output_log2=None, count=1, stride=0,
                   destination_stride=0):
        self.command += 1
        p = self.tiles[ident]["parameters"]
        return dict(identity=dict(command=self.command, generation=1, owner=5, kernel=3,
            package_id=11, context_id=0, version=self.versions[ident, 0], allocation=1,
            epoch=int(getattr(cocotb.top, f"o_tile_{ident}_execution_epoch").value)),
            mode=dict(transfer=2 if copy else int(store), address_mode=int(bool(stride)),
                      load_channel=0, store_channel=0),
            source=dict(space=2 if store else 0, channel=0, base=address,
                        region_id=0, region_generation=1, inner_stride=stride),
            destination=dict(space=0 if store or copy else 2, channel=0, base=destination,
                        region_id=0, region_generation=1, inner_stride=destination_stride),
            format=dict(source_log2=element_log2,
                        destination_log2=element_log2 if output_log2 is None else output_log2,
                        lane_log2=lanes_log2, signed_mode=1, eos=1), events={},
            control=dict(inner_count=count, outer_count=1, cancelable=1))

    async def submit(self, ident, descriptor):
        self.current["descriptors"].append(dict(tile=ident, cycle=self.driver.cycles,
                                                 descriptor=descriptor))
        p = self.tiles[ident]["parameters"]
        fields = {f"i_tile_{ident}_descriptor_{name}": mst_pack(p,
            "endpoint" if name in ("source", "destination") else name, value)
            for name, value in descriptor.items()}
        for _ in range(300):
            observed = await self.driver.cycle(fields | {f"i_tile_{ident}_descriptor_valid": 1},
                                               [f"o_tile_{ident}_descriptor_ready"])
            if observed[f"o_tile_{ident}_descriptor_ready"]:
                break
        else:
            raise AssertionError("MST descriptor request timed out")
        await self.driver.cycle({f"i_tile_{ident}_descriptor_valid": 0})

    async def completion(self, ident, descriptor):
        names = [f"o_tile_{ident}_completion_{n}" for n in (
            "valid", "identity", "status", "error_code", "bytes_written", "bytes_read", "elements")]
        identity = mst_pack(self.tiles[ident]["parameters"], "identity", descriptor["identity"])
        # Ready is deliberately low until the corresponding completion is inspected.
        for _ in range(2000):
            observed = await self.driver.cycle(sample=names + [f"o_tile_{ident}_rejection_valid"])
            assert not observed[f"o_tile_{ident}_rejection_valid"], descriptor
            if observed[names[0]]:
                assert observed[names[1]] == identity, (observed, descriptor)
                assert not observed[names[2]] and not observed[names[3]], (observed, descriptor)
                expected = descriptor["control"]["inner_count"] * (
                    1 << (descriptor["format"]["destination_log2"] +
                          descriptor["format"]["lane_log2"]))
                assert observed[names[4]] == expected, (observed, descriptor)
                self.driver.trace.append(dict(kind="completion", phase=self.driver.phase,
                    cycle=self.driver.cycles, tile=ident,
                    values={n: observed[n] for n in names}))
                await self.idle(1, **{f"i_tile_{ident}_completion_ready": 1})
                await self.idle(1, **{f"i_tile_{ident}_completion_ready": 0})
                return
        raise AssertionError(("MST completion timeout", ident, descriptor))

    def transfers(self, ident, group, port=0):
        return sum(e["kind"] == "transfer" and e["tile"] == ident and
                   e["direction"] == group and e["port"] == port for e in self.driver.trace)

    async def transfer_to(self, source, dest, descriptor, *, port=0, metadata=0):
        before = self.transfers(dest, "input", port)
        await self.adapt(dest, port, metadata)
        if self.prepared_route == (source, dest, port):
            self.prepared_route = None
        else:
            await self.route(source, dest, port)
        await self.idle(1, **{f"i_thesis_tile_{source}_stall": 0})
        if descriptor is not None:
            await self.submit(source, descriptor)
            await self.completion(source, descriptor)
        await self.wait(lambda: self.transfers(dest, "input", port) == before + 1,
                        "Receiver packet")
        await self.idle(3)

    def record_power(self, start, accepted, answered, tiles, state, **extra):
        """Keep each request's own cycles: offered, accepted, answered and released."""
        self.current.setdefault("power_requests", []).append(dict(phase=self.driver.phase,
            offered_cycle=start, accepted_cycle=accepted, answered_cycle=answered,
            released_cycle=self.driver.cycles, tiles=list(tiles), state=state) | extra)

    async def power_parallel(self, tiles, state):
        """Offer the native request of every tile in the same cycle; no extra RTL."""
        start, accepted, answered = self.driver.cycles, {}, {}
        values = {}
        for ident in tiles:
            values |= {f"i_tile_{ident}_power_request_valid": 1,
                       f"i_tile_{ident}_power_request_state": state}
        for _ in range(800):
            names = [f"o_tile_{i}_power_request_ready" for i in tiles if i not in accepted]
            names += [f"o_tile_{i}_power_response_{n}" for i in tiles
                      if i in accepted and i not in answered for n in ("valid", "error")]
            offering = set(tiles) - set(accepted)
            observed = await self.driver.cycle(values, names)
            values = {}
            for ident in tiles:
                prefix = f"o_tile_{ident}_power_"
                if ident in offering:
                    if observed[prefix + "request_ready"]:
                        accepted[ident] = self.driver.cycles
                        values[f"i_tile_{ident}_power_request_valid"] = 0
                elif ident not in answered and observed[prefix + "response_valid"]:
                    assert not observed[prefix + "response_error"], (ident, state)
                    answered[ident] = self.driver.cycles
            if len(answered) == len(tiles):
                await self.idle(5)
                self.record_power(start, max(accepted.values()), max(answered.values()),
                                  tiles, state, mode="parallel")
                return
        raise AssertionError(("Parallel power requests timed out", state, tiles, answered))

    async def power_group(self, tiles, state, *, error=0, failed=()):
        """One request for the whole set; power_group_controller fans it out."""
        order = self.manifest["experiment"]["power_group"]["tiles"]
        mask = lambda items: sum(1 << order.index(i) for i in items)
        self.tag = (self.tag + 1) % 256
        port = "power_group_"
        start = self.driver.cycles
        values = {f"i_{port}request_valid": 1, f"i_{port}request_mask": mask(tiles),
                  f"i_{port}request_state": state, f"i_{port}request_tag": self.tag}
        for _ in range(800):
            observed = await self.driver.cycle(values, [f"o_{port}request_ready"])
            if observed[f"o_{port}request_ready"]:
                break
        else:
            raise AssertionError(("Group power request timeout", tiles, state))
        accepted = self.driver.cycles
        names = [f"o_{port}response_{n}" for n in ("valid", "error_code", "failed_mask", "tag")]
        for _ in range(1200):
            observed = await self.driver.cycle({f"i_{port}request_valid": 0}, names)
            if observed[names[0]]:
                answered = self.driver.cycles
                assert observed[names[3]] == self.tag, observed
                assert (observed[names[1]], observed[names[2]]) == (error, mask(failed)), (
                    tiles, state, observed)
                await self.idle(5)
                self.record_power(start, accepted, answered, tiles, state, mode="group",
                                  error=error, failed=list(failed))
                return
        raise AssertionError(("Group power response timeout", tiles, state))

    async def power_tiles(self, tiles, state):
        """Move a set of tiles with the request style selected by the job."""
        mode = self.job.get("power_request", "serial")
        if mode == "serial":
            for ident in tiles:
                await self.power(ident, state)
            return
        request = dict(parallel=self.power_parallel, group=self.power_group)[mode]
        for group in self.power_groups:
            members = [ident for ident in group if ident in tiles]
            if members:
                await request(members, state)

    async def power(self, ident, state, *, error=False):
        prefix = f"tile_{ident}"
        start = self.driver.cycles
        for _ in range(300):
            observed = await self.driver.cycle({f"i_{prefix}_power_request_valid": 1,
                f"i_{prefix}_power_request_state": state}, [f"o_{prefix}_power_request_ready"])
            if observed[f"o_{prefix}_power_request_ready"]:
                break
        else:
            raise AssertionError(("Power request timeout", ident, state))
        accepted = self.driver.cycles
        for _ in range(500):
            names = [f"o_{prefix}_power_response_{n}" for n in ("valid", "error", "error_code")]
            observed = await self.driver.cycle({f"i_{prefix}_power_request_valid": 0}, names)
            if observed[names[0]]:
                assert bool(observed[names[1]]) == error, (ident, state, observed)
                answered = self.driver.cycles
                await self.idle(5)
                self.record_power(start, accepted, answered, [ident], state, mode="serial",
                                  error=int(error))
                return
        raise AssertionError(("Power response timeout", ident, state))

    async def off(self, tiles=None):
        self.driver.phase = "power_off"
        tiles = self.compute if tiles is None else tiles
        await self.power_tiles([ident for ident in tiles if int(getattr(cocotb.top,
            f"o_tile_{ident}_status_power_state").value) != 4], 4)
        for ident in tiles:
            assert int(getattr(cocotb.top, f"o_tile_{ident}_body_power_enable").value) == 0
            assert int(getattr(cocotb.top, f"o_tile_{ident}_body_isolate").value) == 1
            assert int(getattr(cocotb.top, f"o_tile_{ident}_status_power_state").value) == 4
        self.off_start = self.driver.cycles

    async def activity_pause(self):
        cycles = {"continuous": 0, "bursty": 16, "waiting": 48}.get(
            self.job.get("activity_pattern"), 0)
        if not cycles:
            return
        assert not self.driver.pending_outputs, "Activity pause requires drained transactions"
        self.driver.phase = "activity_wait"
        start = self.driver.cycles
        await self.idle(cycles)
        self.current.setdefault("activity_waits", []).append(self.window(start, self.driver.cycles))
        self.driver.phase = "kernel"

    async def configure(self, case, *, reload=False):
        self.driver.phase = "configuration"
        start = self.driver.cycles
        self.current.setdefault("context_loads", 0)
        self.current["context_loads"] += 1
        if not reload:
            self.versions = {}
        monitor = int(self.job.get("monitor", True))
        order = (*self.msts, self.bct) if self.job.get("memory_first") else (self.bct, *self.msts)
        for ident in (*order, *self.active_compute[1:]):
            if reload and ident in self.msts:
                continue
            if not reload:
                await self.request(ident, "runtime", 0)
            else:
                # Completed contexts are still selected/protected. Keep slot 1
                # selected while rewriting slot 0, then switch to the freshly
                # validated slot 0 before rewriting the remaining slots.
                await self.request(ident, "cfg", 3, context=1)
            p = self.tiles[ident]["parameters"]
            if ident in self.msts:
                await self.management(ident)
                image = mst_pack(p, "context", dict(schema=1, package_id=11, allocation=1,
                    loads=1, stores=1, regions=1, terminal=0))
                self.versions[ident, 0] = await self.program(ident, 0, image)
            else:
                for cid, image in compute_contexts(self.tiles[ident]["module"], p, case,
                                                   self.vct is not None, monitor):
                    self.versions[ident, cid] = await self.program(ident, cid, image)
                    if reload and cid == 0:
                        await self.request(ident, "cfg", 3, context=0)
            await self.request(ident, "cfg", 3)
            if self.driver.agent is not None:
                self.driver.agent.release(ident)
            if ident in self.msts:
                await self.request(ident, "runtime", 1)
                await self.idle(1, **{f"i_tile_{ident}_completion_ready": 0})
        window = self.window(start, self.driver.cycles) | dict(kind="contexts")
        if not reload:
            self.current["windows"]["configuration"] = window
        self.current["windows"].setdefault("configuration_segments", []).append(window)

    async def execute(self, job):
        self.job = job
        self.driver.backpressure = job["backpressure"]
        self.driver.supply_delay = job.get("supply_delay", 3)
        self.driver.activity = {}
        self.driver.activity_previous = {}
        case = job["case"]
        self.driver.agent, self.driver.supply_ramp = None, 0
        self.prepared_route = None
        await self.reset()
        self.compute = [i for i, t in self.tiles.items() if t["module"] in ("bct", "vct")]
        self.msts = [i for i, t in self.tiles.items() if t["module"] == "mst"]
        self.bct = next(i for i, t in self.tiles.items() if t["module"] == "bct")
        self.vct = next((i for i, t in self.tiles.items() if t["module"] == "vct"), None)
        if job.get("mapping"):
            # An explicit body pair moves the kernel; the default stays the first BCT/VCT.
            self.bct, self.vct = job["mapping"]["bct"], job["mapping"]["vct"]
            if (self.tiles[self.bct]["module"], self.tiles[self.vct]["module"]) != ("bct", "vct"):
                raise ValueError(f"Mapping needs one BCT and one VCT: {job['mapping']}")
        lanes = self.tiles[self.vct]["parameters"]["NUM_LANES"] if self.vct is not None else 1
        self.current["schedule"] = schedule(case, job["policy"], dict(
            bct=self.bct, vct=self.vct, msts=self.msts, lanes=lanes), job)
        self.pairs = [(self.bct, self.vct)]
        if job.get("mapping", {}).get("more_pairs"):
            # Additional body pairs of a multi-pair kernel; only matvec uses them.
            if case["workload"] != "matvec":
                raise ValueError("Only the matrix-vector kernel spans several body pairs")
            self.pairs += [tuple(pair) for pair in job["mapping"]["more_pairs"]]
            for bct, vct in self.pairs:
                if (self.tiles[bct]["module"], self.tiles[vct]["module"]) != ("bct", "vct"):
                    raise ValueError(f"Mapping needs one BCT and one VCT: {(bct, vct)}")
            self.current["schedule"]["mapping"]["pairs"] = [list(p) for p in self.pairs]
        self.active_compute = [i for pair in self.pairs for i in pair if i is not None]
        if len(set(self.active_compute)) != len(self.active_compute):
            raise ValueError("Mapped pairs must not share a body")
        self.power_groups = [self.compute]
        if job.get("scenario"):
            candidates = {g["criterion"]: g["groups"] for g in
                          grouping_candidates(self.manifest["descriptor"])}
            self.wake_domains = job.get("groups") or dict(candidates, all=[self.compute],
                tile=[[i] for i in self.compute])[job.get("partition", "all")]
            assert sorted(i for g in self.wake_domains for i in g) == sorted(self.compute)
        if job.get("grouping"):
            if job.get("groups"):
                # Frozen partition supplied by the caller; it is never derived here.
                if sorted(i for group in job["groups"] for i in group) != sorted(self.compute):
                    raise ValueError("A partition must cover every BCT/VCT body exactly once")
                selected = dict(criterion=job["grouping"], groups=job["groups"],
                                rule="frozen partition of the job")
            else:
                selected = next(g for g in grouping_candidates(self.manifest["descriptor"])
                                if g["criterion"] == job["grouping"])
            self.power_groups = selected["groups"]
            self.current["grouping"] = selected | dict(status="RUNNING", crossings=[])
        self.capacity = self.manifest["geometry"]["capacity"]
        initial = bytearray([case["memory"]["sentinel"]] * self.capacity)
        m = case["memory"]
        if case["workload"] == "copy":
            for index, value in enumerate(case["x"]):
                start = m["x_base"] + index * m["source_stride"]
                initial[start:start + 4] = (value & 0xFFFFFFFF).to_bytes(4, "little")
        else:
            for index, value in enumerate(case["x"]):
                initial[m["x_base"] + index] = value & 255
            for index, value in enumerate(case["y"]):
                size = 1 if case["workload"] in ("dot", "matvec") else 4
                start = m["y_base"] + size * index
                initial[start:start + size] = (value & ((1 << (8 * size)) - 1)).to_bytes(size, "little")
            # Padding is input-only; guards surrounding output must stay untouched.
            # Matrix rows are contiguous and tails read exact lanes: no padding there.
            for index in range(case["count"], case["count"] if case["workload"] == "matvec" else
                               ((case["count"] + lanes - 1) // lanes) * lanes):
                initial[m["x_base"] + index] = 0
                start = m["y_base"] + 4 * index
                initial[start:start + 4] = bytes(4)
            if case["workload"] in ("dot", "matvec"):
                size = 4 * len(case["expected"])
                initial[m["output_base"]:m["output_base"] + size] = bytes(size)
                initial[896:900] = bytes(4)
            elif case["workload"] == "fir":
                padded = ((case["count"] + lanes - 1) // lanes) * lanes
                if padded > 64 or len(case["coefficients"]) > 3:
                    raise ValueError("Native FIR staging supports up to 64 samples and three taps")
                for tap in range(len(case["coefficients"])):
                    for index in range(padded):
                        source = index - tap
                        initial[m["x_base"] + 64 * tap + index] = (
                            case["x"][source] & 255 if 0 <= source < case["count"] else 0)
                initial[m["y_base"]:m["y_base"] + 4 * padded] = bytes(4 * padded)
        await self.provision_memory(initial)
        # Consume the scheduler's decisions; policy names alone never substitute
        # for an executed sequence in the evidence.
        for action in self.current["schedule"]["actions"]:
            command = action["action"]
            if command.startswith("execute_") or command == "verify_committed_output":
                break
            self.driver.trace.append(dict(kind="schedule", action=command,
                cycle=self.driver.cycles, phase=self.driver.phase, domain=action["domain"]))
            if command == "configure":
                await self.configure(case)
            elif command == "close_admission":
                assert not self.driver.pending_outputs
            elif command == "drain":
                await self.idle(4)
                assert not self.driver.pending_outputs
            elif command == "power_off":
                await self.off()
            elif command == "prelude":
                await self.prelude(action["cycles"])
            elif command == "arrival":
                self.arrive()
            elif command == "idle":
                self.driver.phase = "scheduled_idle"
                await self.idle(action["cycles"])
            elif command == "wake":
                self.driver.phase = "wake"
                self.wake_start = self.driver.cycles
                needed = set(self.active_compute)
                wake_tiles = self.compute if not job.get("grouping") else [
                    i for group in self.power_groups if needed.intersection(group) for i in group]
                self.current["schedule"]["wake_tiles"] = wake_tiles
                await self.power_tiles(wake_tiles, 0)
            elif command != "restart_external_operand_contexts":
                raise AssertionError(f"Unknown schedule action: {command}")
        repetitions = job.get("repetitions", 1)
        segments = []
        for repetition in range(repetitions):
            if repetition and job.get("residency") == "reload":
                await self.configure(case, reload=True)
            self.driver.phase = "kernel"
            self.driver.trace.append(dict(kind="schedule", action="execute_" + case["workload"],
                cycle=self.driver.cycles, phase=self.driver.phase, repetition=repetition))
            start = self.wake_start if (not repetition and job["policy"] == "phase_aware"
                and case["workload"] != "copy") else self.driver.cycles
            if case["workload"] == "copy":
                desc = self.descriptor(self.msts[0], copy=True, address=m["x_base"],
                    destination=m["output_base"], count=case["count"], stride=m["source_stride"],
                    destination_stride=m["destination_stride"])
                await self.submit(self.msts[0], desc)
                await self.completion(self.msts[0], desc)
            elif case["workload"] == "dot":
                await self.dot_kernel(case, lanes)
            elif case["workload"] == "matvec":
                await self.matvec_kernel(case, lanes)
            elif case["workload"] == "fir":
                await self.fir_kernel(case, lanes)
            else:
                offset = 0
                while offset < case["count"]:
                    active = min(lanes, case["count"] - offset)
                    active = 1 << (active.bit_length() - 1)
                    if offset % case["lanes"] == 0:
                        await self.activity_pause()
                    await self.axpy_group(case, offset, active)
                    offset += active
            if case["workload"] != "copy" and job["policy"] == "phase_aware":
                assert self.current.get("pending_off_rejected")
                self.driver.phase = "drain"
                drain_start = self.driver.cycles
                assert not self.driver.pending_outputs
                await self.off()
                self.current["metrics"]["drain_cycles"] = self.driver.cycles - drain_start
            end = self.driver.cycles
            if job.get("scenario") and repetition == repetitions - 1:
                self.script_end = end
                # Whatever the calendar did not switch off goes off after the kernel.
                for ident in self.compute if self.driver.agent is not None else ():
                    state = int(getattr(cocotb.top, f"o_tile_{ident}_status_power_state").value)
                    if state != wakeup.OFF and not self.driver.agent.pending(ident, wakeup.OFF):
                        self.driver.agent.add(ident, wakeup.OFF, end + 4, origin="end")
            # Runtime route loads are configuration, not useful execution.
            cursor = start
            for window in self.current["windows"]["configuration_segments"]:
                a, b = window["start_cycle"], window["end_cycle"]
                if start <= a < end:
                    if cursor < a:
                        segments.append(self.window(cursor, a))
                    cursor = b
            if cursor < end:
                segments.append(self.window(cursor, end))
            await self.readback(case, initial)
        self.current["windows"].update(kernel_segments=segments,
            kernel=segments[0] if len(segments) == 1 else None)
        transfers = [e for e in self.driver.trace if e["kind"] == "transfer"]
        if case["workload"] != "copy":
            for ident in self.active_compute:
                assert any(e["tile"] == ident and e["direction"] == "output" for e in transfers)
        cycles = sum(w["end_cycle"] - w["start_cycle"] for w in segments)
        configuration_cycles = sum(w["end_cycle"] - w["start_cycle"] for w in
                                    self.current["windows"]["configuration_segments"])
        self.current["metrics"].update(kernel_cycles=cycles, kernel_time_s=cycles * 1e-8,
            verified_outputs=len(case["expected"]) * repetitions,
            committed_bytes=4 * len(case["expected"]) * repetitions, transfers=len(transfers),
            repetitions=repetitions, reuses=max(0, repetitions - self.current["context_loads"]),
            context_loads=self.current["context_loads"],
            configuration_cycles=configuration_cycles,
            amortized_configuration_cycles=configuration_cycles / repetitions,
            active_lanes=case["count"] * repetitions if case["workload"] == "axpy" else None,
            masked_lanes=(-case["count"]) % lanes * repetitions if case["workload"] == "axpy" else None)
        if "monitor" in job or job.get("activity_mask") is not None:
            counters = {}
            for ident in (self.bct, *([self.vct] if self.vct is not None else [])):
                measured = await self.debug(ident, 0x81)
                observed = self.transfers(ident, "output")
                assert measured == (observed if job.get("monitor", True) else 0), (ident, measured, observed)
                counters[str(ident)] = dict(counter_retirements=measured,
                                           observed_body_retirements=observed)
            self.current["metrics"]["body_counters"] = counters
        memory = [e for e in self.driver.trace if e["kind"] == "memory" and e["phase"] == "kernel"]
        banks = {str(i): sum(e["bank"] == i for e in memory) for i in range(8)}
        self.current["metrics"]["bank_accesses"] = banks
        self.current["metrics"]["memory_wait_cycles"] = sum(
            e["kind"] == "memory_wait" and e["phase"] == "kernel" for e in self.driver.trace)
        self.current["metrics"]["bank_conflict_cycles"] = sum(
            e["kind"] == "bank_conflict" and e["phase"] == "kernel" for e in self.driver.trace)
        self.current["metrics"]["route_hops"] = sum(e["hops"] for e in self.driver.trace
                                                    if e["kind"] == "route")
        if job.get("activity_mask") is not None:
            measured = self.driver.activity
            self.current["metrics"].update(activity_by_tile=measured,
                **{k: sum(t[k] for t in measured.values()) for k in (
                    "clock_pulses", "write_events", "register_writes", "operand_bit_transitions")})
            self.current["metrics"]["activity_wait_cycles"] = sum(
                w["end_cycle"] - w["start_cycle"] for w in self.current.get("activity_waits", []))
            waits = self.current.get("activity_waits", [])
            resumed = []
            for w in waits:
                first = next((e["cycle"] for e in transfers if e["direction"] == "input" and
                    e["tile"] in self.active_compute and e["cycle"] >= w["end_cycle"]), None)
                assert first is not None, "No accepted work after activity wait"
                resumed.append(first - w["end_cycle"])
            self.current["metrics"]["resume_cycles"] = resumed
        if job.get("grouping"):
            membership = {i: index for index, group in enumerate(self.power_groups) for i in group}
            routes = [e for e in self.driver.trace if e["kind"] == "route"]
            self.current["grouping"].update(status="PASS", crossings=[
                dict(source=e["source"], destination=e["destination"], tiles=e["tiles"],
                     group_sequence=[membership.get(i, "always_on") for i in e["tiles"]])
                for e in routes])
            self.current["metrics"].update(grouping=job["grouping"], power_groups=self.power_groups,
                group_crossings=self.current["grouping"]["crossings"],
                group_wake_tiles=self.current["schedule"].get("wake_tiles", []))
        if job.get("scenario"):
            self.wake_metrics(self.script_end)
            if job["policy"] == "always_on":
                self.calendars[self.calendar_key()] = wakeup.uses(self.driver.trace,
                    self.compute, self.arrival, self.script_end)
            else:
                agent = self.driver.agent
                assert not agent.queue and not agent.active and not getattr(agent, "group", None)
                assert all(int(getattr(cocotb.top, f"o_tile_{i}_body_power_enable").value) == 0
                           for i in self.compute)
        if self.current.get("power_requests"):
            totals = {}
            for r in self.current["power_requests"]:
                if r.get("error"):
                    continue
                row = totals.setdefault(r["phase"], dict(requests=0, tiles=0, cycles=0))
                row["requests"] += 1
                row["tiles"] += len(r["tiles"])
                row["cycles"] += r["released_cycle"] - r["offered_cycle"]
            self.current["metrics"].update(power_request=job.get("power_request", "serial"),
                                           power_transition_cycles=totals)
        if job["policy"] == "phase_aware":
            if case["workload"] == "copy":
                assert all(int(getattr(cocotb.top, f"o_tile_{i}_body_power_enable").value) == 0
                           for i in self.compute)
                self.current["metrics"]["off_cycles"] = end - self.off_start
            else:
                first = next(e["cycle"] for e in transfers if e["tile"] in self.compute
                             and e["direction"] == "input" and e["cycle"] >= self.wake_start)
                self.current["metrics"]["wake_cycles"] = first - self.wake_start

    def window(self, start, end):
        return dict(start_cycle=start, end_cycle=end, clock_period_ns=10,
                    start_time_ns=self.time_origin_ns + 10 * start,
                    end_time_ns=self.time_origin_ns + 10 * end)

    async def debug(self, ident, address):
        prefix = f"tile_{ident}"
        for _ in range(100):
            observed = await self.driver.cycle({f"i_{prefix}_debug_request_valid": 1,
                f"i_{prefix}_debug_request_owner_id": 5,
                f"i_{prefix}_debug_request_address": address,
                f"i_{prefix}_debug_response_ready": 0}, [f"o_{prefix}_debug_request_ready"])
            if observed[f"o_{prefix}_debug_request_ready"]:
                break
        else:
            raise AssertionError("Counter read request timed out")
        names = [f"o_{prefix}_debug_response_{n}" for n in ("valid", "error", "read_data")]
        for _ in range(100):
            observed = await self.driver.cycle({f"i_{prefix}_debug_request_valid": 0}, names)
            if observed[names[0]]:
                assert not observed[names[1]]
                await self.idle(1, **{f"i_{prefix}_debug_response_ready": 1})
                return observed[names[2]]
        raise AssertionError("Counter read response timed out")

    async def readback(self, case, initial):
        m = case["memory"]
        self.driver.phase = "readback"
        self.driver.trace.append(dict(kind="schedule", action="verify_committed_output",
            cycle=self.driver.cycles, phase=self.driver.phase))
        actual = bytearray()
        for address in range(0, self.capacity, 8):
            actual.extend((await self.host(address)).to_bytes(8, "little"))
        expected_memory = bytearray(initial)
        observed = []
        for index, value in enumerate(case["expected"]):
            address = m["output_base"] + index * (m["destination_stride"]
                                                   if case["workload"] == "copy" else 4)
            expected_memory[address:address + 4] = value.to_bytes(4, "little")
            observed.append(int.from_bytes(actual[address:address + 4], "little"))
        # Dot's partial sum is an intentional scratch write, checked separately.
        if case["workload"] in ("dot", "matvec"):
            expected_memory[896:900] = self.dot_last_partial.to_bytes(4, "little")
        self.current.update(expected=case["expected"], observed=observed,
            memory_sha256=dict(expected=digest(list(expected_memory)), actual=digest(list(actual))))
        assert actual == expected_memory, ("SRAM result/guard mismatch",
            next((i, a, b) for i, (a, b) in enumerate(zip(actual, expected_memory)) if a != b))
        assert not self.driver.pending_outputs, self.driver.pending_outputs
        self.current.setdefault("verified_repetitions", []).append(observed)

    async def probe_pending_off(self, ident):
        """An active tile with accepted work must refuse OFF, preserving the packet."""
        if self.job["policy"] == "phase_aware" and not self.current.get("pending_off_rejected"):
            if self.job.get("power_request") == "group":
                # The whole domain stays on and the answer names every started tile.
                members = next(g for g in self.power_groups if ident in g)
                await self.power_group(members, 4, error=2,
                    failed=[i for i in (self.bct, self.vct) if i in members])
                assert all(int(getattr(cocotb.top,
                    f"o_tile_{i}_body_power_enable").value) for i in members)
            else:
                await self.power(ident, 4, error=True)
            self.current["pending_off_rejected"] = True

    async def axpy_group(self, case, offset, active, context=None):
        bct, vct = self.bct, self.vct
        group = self.packet_index
        bcid = group % 2
        if self.job.get("routes_first"):
            # The first route needs no compute body, so it can cover a wake-up.
            await self.route(self.msts[0], bct, 0)
            self.prepared_route = (self.msts[0], bct, 0)
        cid = (1 if active == 1 else (0, 2)[group % 2]) if vct is not None else 0
        if context is not None:
            bcid = cid = context
        for ident in (bct, *([vct] if vct is not None else [])):
            await self.idle(1, **{f"i_thesis_tile_{ident}_stall": 1})
            await self.request(ident, "cfg", 3, context=cid if ident == vct else bcid)
            await self.request(ident, "runtime", 1, context=cid if ident == vct else bcid)
        m = case["memory"]
        lane_log2 = (active - 1).bit_length()
        store = self.descriptor(self.msts[0], store=True,
            destination=m["output_base"] + 4 * offset,
            element_log2=2 if vct is not None else 4,
            output_log2=2, lanes_log2=lane_log2)
        await self.submit(self.msts[0], store)
        bp = self.tiles[bct]["parameters"]
        bmeta = (self.versions[bct, bcid] << 2) | bcid
        xp = self.descriptor(self.msts[0], address=m["x_base"] + offset,
            element_log2=0, output_log2=0 if vct is not None else 4, lanes_log2=lane_log2)
        await self.transfer_to(self.msts[0], bct, xp, metadata=bmeta)
        await self.probe_pending_off(bct)
        if vct is not None:
            p = self.tiles[vct]["parameters"]
            full = (1 << p["NUM_LANES"]) - 1
            mask = (1 << active) - 1
            base = 2 + p["CONTEXT_VERSION_WIDTH"]
            meta = (self.versions[vct, cid] << 2) | cid | (full << (base + 3))
            meta |= 1 << (base + 3 + p["NUM_LANES"])
            meta |= mask << (base + 4 + p["NUM_LANES"])
            await self.transfer_to(bct, vct, None, metadata=meta)
            ymeta = meta | (2 << base)
            yload = self.descriptor(self.msts[1], address=m["y_base"] + 4 * offset,
                                   element_log2=2, lanes_log2=lane_log2)
            await self.transfer_to(self.msts[1], vct, yload, port=1, metadata=ymeta)
            producer = vct
        else:
            yload = self.descriptor(self.msts[1], address=m["y_base"] + 4 * offset,
                                   element_log2=2, output_log2=4)
            await self.transfer_to(self.msts[1], bct, yload, port=1, metadata=bmeta)
            producer = bct
        metadata = stream_beats(self.tiles[self.msts[0]]["parameters"], store, [0], source=True)[0][1]
        await self.adapt(self.msts[0], 0, metadata)
        await self.route(producer, self.msts[0])
        if self.job["backpressure"]:
            await self.wait(lambda: bool(self.driver.last.get(
                f"o_thesis_tile_{producer}_data_out_valid")), "Pending compute result")
            await self.idle(11)
        await self.idle(1, **{f"i_thesis_tile_{producer}_stall": 0})
        await self.completion(self.msts[0], store)
        await self.idle(8)
        self.packet_index += 1
