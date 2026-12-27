"""Anticipated wake-up: an offline calendar that asks for power before the first use.

The calendar comes from an always-on run of the same case. For each domain it
takes the first cycle in which a native command needs a body (s) and asks for the
supply at r = s - L - m, with L the measured wake latency and m a margin. A domain
is switched off after its last use, once the shell reports it drained. Nothing here
is a new hardware interface: the plan only decides when the existing per-tile power
requests are made. Cycles are functional evidence, never energy.
"""

ACTIVE, STALLED, IDLE, RETENTION, OFF, WAKEUP = range(6)
SETTLED = (ACTIVE, STALLED, IDLE)
POLICIES = ("always_on", "demand_wake", "early_wake")


def uses(trace, tiles, start, end):
    """Busy intervals per tile, relative to start, from an always-on trace.

    A use begins when the program issues a command that needs the body. It ends
    when the shell next reports IDLE, which it does only after the body is
    quiescent and its queues are empty.
    """
    result = {}
    for tile in tiles:
        settled = [e["cycle"] for e in trace if e["kind"] == "power" and e["tile"] == tile
                   and e["state"][0] == IDLE]
        merged = []
        for event in trace:
            if event["kind"] != "body_use" or event["tile"] != tile or not (
                    start <= event["cycle"] < end):
                continue
            begin = event["cycle"]
            finish = next((c for c in settled if c > begin), end)
            if merged and begin - start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], finish - start)
            else:
                merged.append([begin - start, finish - start])
        result[tile] = merged
    return result


def plan(calendar, domains, *, wake_latency, off_latency, margin, minimum_off,
         parallel=0, notice=0, wake_shift=0, off_shift=0):
    """Return power requests in cycles after arrival, and how each domain is used.

    parallel limits how many bodies may wake at once (0 means the whole domain).
    A request can never be earlier than -notice: work that nobody announced cannot
    be anticipated. The shifts only exist to test a calendar that is wrong.
    """
    requests, summary, needs = [], [], []
    limit = parallel or sum(map(len, domains)) or 1
    for index, domain in enumerate(domains):
        spans = sorted(span for tile in domain for span in calendar.get(tile, []))
        batches = -(-len(domain) // limit)
        cost = off_latency + batches * (wake_latency + 1) + margin + minimum_off
        merged = []
        for begin, finish in spans:
            if merged and begin - merged[-1][1] < cost:
                merged[-1][1] = max(merged[-1][1], finish)
            else:
                merged.append([begin, finish])
        summary.append(dict(domain=index, tiles=list(domain), windows=merged))
        for begin, finish in merged:
            needs += [(begin, tile, index) for tile in domain]
            requests += [dict(tile=tile, state=OFF, domain=index,
                              cycle=finish + margin + off_shift) for tile in domain]
    # Place wakes backwards from their deadlines on the available wake slots.
    slots = [None] * limit
    for begin, tile, index in sorted(needs, key=lambda n: (-n[0], -n[1])):
        slot = max(range(limit), key=lambda i: float("inf") if slots[i] is None else slots[i])
        finish = begin - margin if slots[slot] is None else min(begin - margin, slots[slot])
        ideal = finish - wake_latency
        slots[slot] = ideal - 1
        requests.append(dict(tile=tile, state=ACTIVE, domain=index, first_use=begin,
            ideal=ideal, cycle=max(ideal + wake_shift, -notice),
            clipped=max(0, -notice - ideal - wake_shift)))
    return dict(requests=sorted(requests, key=lambda r: (r["cycle"], r["state"], r["tile"])),
                domains=summary)


class PowerAgent:
    """Issue per-tile power requests on time, beside whatever the program is doing.

    Between selecting a context and starting it the shell looks idle and would accept
    a switch-off. So the program holds its tile from the first command until the work
    drains, and no body of that domain is switched off meanwhile.
    """

    def __init__(self, domains=(), parallel=0, retries=16):
        self.parallel, self.retries = parallel, retries
        self.siblings = {tile: frozenset(domain) for domain in domains for tile in domain}
        self.queue, self.active, self.log, self.dropped = [], {}, [], set()
        self.held = {}

    def hold(self, tile):
        self.held[tile] = "commands"

    def started(self, tile):
        """The work runs: the hold ends when the shell reports the tile idle again."""
        self.held[tile] = "started"

    def release(self, tile):
        self.held.pop(tile, None)

    def in_use(self, tile):
        return not self.siblings.get(tile, {tile}).isdisjoint(self.held)

    def add(self, tile, state, cycle, **info):
        self.queue.append(dict(tile=tile, state=state, planned=cycle, tries=0, **info))
        self.queue.sort(key=lambda op: (op["planned"], op["state"]))

    def pending(self, tile, state):
        return any(op["state"] == state for op in [*self.queue, *self.active.values()]
                   if op["tile"] == tile)

    def cancel_off(self, tile, cycle):
        """Drop overdue switch-offs of a tile that is needed now and is still on."""
        self.queue = [op for op in self.queue
                      if op["tile"] != tile or op["state"] != OFF or op["planned"] > cycle]
        op = self.active.get(tile)
        if op and op["state"] == OFF and "accepted" not in op:
            del self.active[tile]
            self.dropped.add(tile)

    def hurry(self, tile, cycle):
        """The work is already waiting: bring its next wake forward, not the later ones."""
        if self.active.get(tile, {}).get("state") == ACTIVE:
            return
        for op in self.queue:
            if op["tile"] == tile and op["state"] == ACTIVE:
                if op["planned"] > cycle:
                    op["planned"], op["origin"] = cycle, "demand"
                break
        self.queue.sort(key=lambda op: (op["planned"], op["state"]))

    def postpone(self, cycles=1):
        """The program is waiting, so every later use moves with it: stop the calendar."""
        for op in self.queue:
            if op.get("origin") == "calendar":
                op["planned"] += cycles

    def drive(self, cycle):
        """Port values for this cycle."""
        values = {}
        for op in list(self.queue):
            if op["planned"] > cycle:
                break
            waking = sum(o["state"] == ACTIVE for o in self.active.values())
            if op["tile"] in self.active or op["state"] == OFF and self.in_use(op["tile"]) or (
                    op["state"] == ACTIVE and self.parallel and waking >= self.parallel):
                continue
            self.queue.remove(op)
            op["requested"] = cycle
            self.active[op["tile"]] = op
        for tile, op in self.active.items():
            values[f"i_tile_{tile}_power_request_valid"] = int("accepted" not in op)
            values[f"i_tile_{tile}_power_request_state"] = op["state"]
        for tile in self.dropped - set(self.active):
            values[f"i_tile_{tile}_power_request_valid"] = 0
        self.dropped.clear()
        return values

    def names(self):
        return [f"o_tile_{tile}_power_{name}" for tile in self.active
                for name in ("request_ready", "response_valid", "response_error")] + [
                f"o_tile_{tile}_status_power_state" for tile in self.held]

    def observe(self, observed, cycle):
        for tile, phase in list(self.held.items()):
            state = observed.get(f"o_tile_{tile}_status_power_state")
            if phase == "started" and state in (ACTIVE, STALLED):
                self.held[tile] = "running"
            elif phase == "running" and state == IDLE:
                self.release(tile)
        for tile, op in list(self.active.items()):
            prefix = f"o_tile_{tile}_power_"
            if "accepted" not in op:
                if observed[prefix + "request_ready"]:
                    op["accepted"] = cycle
            elif observed[prefix + "response_valid"]:
                op["done"] = cycle
                op["error"] = bool(observed[prefix + "response_error"])
                del self.active[tile]
                self.log.append(op)
                if op["error"]:
                    if op["state"] != OFF:
                        raise AssertionError(("Wake request rejected", op))
                    # Work arrived first: the shell kept it and refused to switch off.
                    if op["tries"] < self.retries:
                        self.queue.append(dict(tile=tile, state=OFF, planned=cycle + 4,
                            tries=op["tries"] + 1, domain=op.get("domain"),
                            first_planned=op.get("first_planned", op["planned"])))
                        self.queue.sort(key=lambda o: (o["planned"], o["state"]))


class GroupPowerAgent(PowerAgent):
    """The same calendar through the single port of power_group_controller."""

    def __init__(self, order, domains=(), retries=16):
        super().__init__(domains, 0, retries)
        self.order, self.group, self.tag = order, None, 0

    def pending(self, tile, state):
        return super().pending(tile, state) or bool(
            self.group and self.group["state"] == state and tile in self.group["tiles"])

    def hurry(self, tile, cycle):
        if not (self.group and self.group["state"] == ACTIVE and tile in self.group["tiles"]):
            super().hurry(tile, cycle)

    def cancel_off(self, tile, cycle):
        """The controller already looked at the whole domain once a request is offered."""
        self.queue = [op for op in self.queue
                      if op["tile"] != tile or op["state"] != OFF or op["planned"] > cycle]

    def drive(self, cycle):
        port = "i_power_group_request_"
        if self.group is None:
            due = [op for op in self.queue if op["planned"] <= cycle and not (
                op["state"] == OFF and self.in_use(op["tile"]))]
            if not due:
                return {port + "valid": 0}
            first = due[0]
            chosen = [op for op in due if (op["planned"], op["state"], op.get("domain")) ==
                      (first["planned"], first["state"], first.get("domain"))]
            for op in chosen:
                self.queue.remove(op)
                op["requested"] = cycle
            self.tag = (self.tag + 1) % 256
            self.group = dict(tiles=[op["tile"] for op in chosen], state=first["state"], ops=chosen)
        group = self.group
        return {port + "valid": int("accepted" not in group), port + "state": group["state"],
                port + "mask": sum(1 << self.order.index(t) for t in group["tiles"]),
                port + "tag": self.tag}

    def names(self):
        return ["o_power_group_request_ready", *(f"o_power_group_response_{n}" for n in (
                "valid", "error_code", "tag"))] + [
                f"o_tile_{tile}_status_power_state" for tile in self.held]

    def observe(self, observed, cycle):
        super().observe(observed, cycle)
        group, port = self.group, "o_power_group_"
        if group is None:
            return
        if "accepted" not in group:
            if observed[port + "request_ready"]:
                group["accepted"] = cycle
        elif observed[port + "response_valid"]:
            assert observed[port + "response_tag"] == self.tag
            error, self.group = bool(observed[port + "response_error_code"]), None
            for op in group["ops"]:
                op.update(accepted=group["accepted"], done=cycle, error=error)
                self.log.append(op)
                if error and op["state"] != OFF:
                    raise AssertionError(("Group wake rejected", op))
                if error and op["tries"] < self.retries:
                    self.add(op["tile"], OFF, cycle + 4, domain=op.get("domain"))
                    self.queue[-1 if len(self.queue) == 1 else next(i for i, o in enumerate(
                        self.queue) if o["tile"] == op["tile"])]["tries"] = op["tries"] + 1


def powered(trace, tiles, start, end):
    """Cycles with the body switch closed in [start, end), per tile."""
    result = {}
    for tile in tiles:
        level, since, total = 1, start, 0
        for event in trace:
            if event["kind"] != "power" or event["tile"] != tile:
                continue
            cycle = min(max(event["cycle"], start), end)
            total += level * (cycle - since)
            since, level = cycle, event["state"][1]
        result[tile] = total + level * (end - since)
    return result


def check_sequence(trace, tiles):
    """Isolate before switching off, release only with good supply, no work while off."""
    transitions = dict(off=0, on=0)
    for tile in tiles:
        power, enable, isolate = None, 1, 0
        for event in trace:
            if event.get("tile") != tile:
                continue
            if event["kind"] == "power":
                state, now_enable, now_isolate = event["state"]
                if enable and not now_enable:
                    if not (isolate and now_isolate and event["isolation_ack"]):
                        raise ValueError(f"Tile {tile} lost supply without isolation")
                    transitions["off"] += 1
                if isolate and not now_isolate and power is not None:
                    if not (now_enable and event["power_good"]):
                        raise ValueError(f"Tile {tile} left isolation without good supply")
                if now_enable and not enable:
                    transitions["on"] += 1
                power, enable, isolate = state, now_enable, now_isolate
            elif event["kind"] == "transfer" and (not enable or isolate):
                raise ValueError(f"Tile {tile} moved data while off")
    return transitions
