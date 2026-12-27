"""Public interfaces, delayed supply peers and stable-transfer monitoring."""

import importlib.util
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
driver_spec = importlib.util.spec_from_file_location("thesis_fabric_driver",
    ROOT / "src/val/mosaic_blocks/flavor/driver.py")
driver_module = importlib.util.module_from_spec(driver_spec)
driver_spec.loader.exec_module(driver_module)
FabricDriver = driver_module.FabricDriver


class ExperimentDriver(FabricDriver):
    """Public-port sampler with delayed supply peers and lossless handshake trace."""

    def build_phase(self):
        super().build_phase()
        self.trace = []
        self.phase = "reset"
        self.sample_ports = []
        self.last = {}
        self.pending_outputs = {}
        self.peer_history = {}
        self.tiles = []
        self.interface = {}
        self.reset_active = False
        self.agent = None
        self.supply_ramp = 0
        self.isolation_seen = {}
        self.supply_delay = 3
        self.stuck_peers = {}      # acknowledgement port -> value that never changes
        self.faulted_tiles = set()  # tiles whose native fault a test provokes on purpose
        self.progress_enabled = os.getenv("THESIS_PROGRESS") == "1"
        self.reported_phase = None

    def progress(self, message):
        """Report test progress without changing stimulus, traces or simulation time."""
        if self.progress_enabled:
            context = os.getenv("THESIS_PROGRESS_CONTEXT", "PyUVM")
            print(f"[PyUVM] {context} | cycle={self.cycles} | phase={self.phase} | {message}",
                  flush=True)

    def sample_outputs(self, names):
        """Qualify payload bits with valid; control signals remain strict.

        Packed stream buses can contain inactive ports with uninitialized data.
        Validate every bit of an offered token, including while backpressured,
        and ignore only the slices whose valid bit is zero.
        """
        observed = {}
        masks = {}
        requested = set(names)

        def control(name):
            if name not in observed:
                observed[name] = self.read_port(name)
            return observed[name]

        for tile in self.tiles:
            prefix = f"o_thesis_tile_{tile['id']}_"
            for direction, count in (("in", tile["inputs"]), ("out", tile["outputs"])):
                base = prefix + f"data_{direction}_"
                for field, width in (("payload", tile["native_data_width"]),
                                     ("metadata", tile["native_metadata_width"])):
                    name = base + field
                    if name in requested:
                        valid = control(base + "valid")
                        masks[name] = sum(((1 << width) - 1) << (port * width)
                            for port in range(count) if valid >> port & 1)
            if tile["module"] == "mst":
                for direction in ("read", "write"):
                    base = prefix + f"scratchpad_{direction}_"
                    for field in ("address", "size_log2"):
                        if base + field in requested and not control(base + "valid"):
                            masks[base + field] = 0
            code = f"o_tile_{tile['id']}_status_error_code"
            if code in requested and not (control(f"o_tile_{tile['id']}_status_error") |
                                      control(f"o_tile_{tile['id']}_status_fatal_error")):
                masks[code] = 0
        for name in names:
            # Response fields are meaningful only when the response is valid.
            for separator in ("_response_", "_rsp_"):
                prefix, found, field = name.rpartition(separator)
                valid = prefix + separator + "valid"
                if found and field != "valid" and hasattr(self.dut, valid):
                    if not control(valid):
                        masks[name] = 0
                    break
            if name not in observed:
                observed[name] = self.read_port(name, masks.get(name))
        return {name: observed[name] for name in names}

    async def cycle(self, values=None, sample=()):
        if self.phase != self.reported_phase:
            self.progress("phase entered")
            self.reported_phase = self.phase
        peers = {}
        peers["i_thesis_memory_stall"] = int(getattr(self, "backpressure", False)
            and self.phase == "kernel" and self.cycles % 11 < 5)
        for tile in self.tiles:
            ident = tile["id"]
            for out, inp in (("body_power_enable", "body_power_good"),
                             ("body_isolate", "body_isolation_ack")):
                request, ack = f"o_tile_{ident}_{out}", f"i_tile_{ident}_{inp}"
                history = self.peer_history.setdefault(request, [0] * self.supply_delay)
                if out == "body_power_enable":
                    # A slower supply ramp repeats the level that is settled now.
                    # It only stretches supply_delay: zero leaves that delay as requested.
                    while len(history) < self.supply_ramp:
                        history.append(history[-1] if history else 0)
                raw = getattr(self.dut, request).value
                history.append(int(raw) if raw.is_resolvable else 0)
                peers[ack] = history.pop(0)
                if out == "body_isolate":
                    self.isolation_seen[ident] = peers[ack]
            for out, inp in (("body_save", "body_save_done"),
                             ("body_restore", "body_restore_done")):
                value = getattr(self.dut, f"o_tile_{ident}_{out}").value
                peers[f"i_tile_{ident}_{inp}"] = int(value) if value.is_resolvable else 0
        peers |= self.stuck_peers
        requests, watched = {}, []
        if self.agent is not None:
            requests = self.agent.drive(self.cycles)
            watched = self.agent.names()
        names = list(dict.fromkeys([*sample, *watched,
                                    *([] if self.reset_active else self.sample_ports)]))
        observed = await super().cycle(peers | requests | (values or {}), names)
        if self.agent is not None:
            self.agent.observe(observed, self.cycles)
        if not self.reset_active and self.phase in ("kernel", "activity_wait"):
            for tile in self.tiles:
                prefix = f"o_thesis_tile_{tile['id']}_activity_"
                if not hasattr(self.dut, prefix + "clock_open"):
                    continue
                clock = observed[prefix + "clock_open"]
                write = observed[prefix + "previous_write"]
                operand = observed[prefix + "operands"]
                counts = self.activity.setdefault(str(tile['id']), dict(
                    clock_pulses=0, write_events=0, register_writes=0, operand_bit_transitions=0))
                counts["clock_pulses"] += clock
                counts["write_events"] += write
                counts["register_writes"] += clock * write
                previous = self.activity_previous.get(tile['id'], operand)
                counts["operand_bit_transitions"] += (previous ^ operand).bit_count()
                self.activity_previous[tile['id']] = operand
                self.trace.append(dict(kind="activity", tile=tile['id'], phase=self.phase,
                    cycle=self.cycles, clock_open=clock, previous_write=write, operands=operand))
        if self.progress_enabled and self.cycles % 1000 == 0:
            self.progress("simulation advancing")
        elif os.getenv("THESIS_DEBUG") and self.cycles % 1000 == 0:
            print(f"Thesis: {self.phase}, cycle {self.cycles}", flush=True)
        self.last = observed
        if peers["i_thesis_memory_stall"]:
            self.trace.append(dict(kind="memory_hold", phase=self.phase, cycle=self.cycles))
        if not self.reset_active and self.read_port("i_rstb"):
            for tile in self.tiles:
                ident, width = tile["id"], tile["native_data_width"]
                meta = tile["native_metadata_width"]
                prefix = f"o_thesis_tile_{ident}_"
                for group, valid, ready in (("input", "data_in_valid", "data_in_ready"),
                                            ("output", "data_out_valid", "data_out_ready")):
                    for port in range(tile["inputs"] if group == "input" else tile["outputs"]):
                        key = ident, group, port
                        offered = observed[prefix + valid] >> port & 1
                        accepted = offered and observed[prefix + ready] >> port & 1
                        word = (observed[prefix + f"data_{'in' if group == 'input' else 'out'}_payload"]
                                >> (port * width)) & ((1 << width) - 1)
                        metadata = (observed[prefix +
                            f"data_{'in' if group == 'input' else 'out'}_metadata"] >> (port * meta)
                            & ((1 << meta) - 1))
                        if key in self.pending_outputs:
                            assert offered and (word, metadata) == self.pending_outputs[key], (
                                "Pending packet changed", key, self.phase, self.cycles)
                        if offered and not accepted:
                            self.pending_outputs[key] = word, metadata
                        else:
                            self.pending_outputs.pop(key, None)
                        if accepted:
                            self.trace.append(dict(cycle=self.cycles, phase=self.phase,
                                kind="transfer", tile=ident, direction=group, port=port,
                                data=word, metadata=metadata))
                for suffix in ("status_error", "status_fatal_error"):
                    assert ident in self.faulted_tiles or not observed[f"o_tile_{ident}_{suffix}"], (
                        "Native tile error", ident, self.phase, self.cycles,
                        observed.get(f"o_tile_{ident}_status_error_code"))
                if observed[f"o_tile_{ident}_status_power_state"] == 4:
                    assert not (observed[prefix + "data_in_valid"] &
                                observed[prefix + "data_in_ready"]), ("OFF accepted work", ident)
                if tile["module"] == "mst":
                    for kind in ("read", "write"):
                        base = prefix + f"scratchpad_{kind}_"
                        if observed[base + "valid"] and observed[base + "ready"]:
                            address = observed[base + "address"]
                            self.trace.append(dict(kind="memory", direction=kind,
                                phase=self.phase, cycle=self.cycles, tile=ident, address=address,
                                bytes=1 << observed[base + "size_log2"],
                                bank=(address // 8) % 8))
                        elif observed[base + "valid"]:
                            self.trace.append(dict(kind="memory_wait", direction=kind,
                                phase=self.phase, cycle=self.cycles, tile=ident))
                state = tuple(observed[f"o_tile_{ident}_{n}"] for n in (
                    "status_power_state", "body_power_enable", "body_isolate"))
                previous = self.peer_history.get((ident, "state"))
                if previous != state:
                    self.trace.append(dict(cycle=self.cycles, phase=self.phase, kind="power",
                        tile=ident, previous=previous, state=state,
                        power_good=peers[f"i_tile_{ident}_body_power_good"],
                        isolation_ack=peers[f"i_tile_{ident}_body_isolation_ack"],
                        pending_packets=len(self.pending_outputs)))
                    self.peer_history[(ident, "state")] = state
            if observed.get("o_memory_bank_conflict", 0):
                self.trace.append(dict(kind="bank_conflict", phase=self.phase,
                    cycle=self.cycles, mask=observed["o_memory_bank_conflict"]))
        return observed


