"""Opt-in, reproducible activity variants of the native compute bodies.

The released source files stay unchanged. These transformations operate on the
immutable exported copies and are hashed with the generated bundle. Bit 0 gates
the body clock at protocol-idle boundaries, bit 1 isolates FU operands outside
running execution, and bit 2 suppresses redundant writes to the previous-result
register. Transport/ownership/validity protection is mandatory in every profile.
"""

import re


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Native activity integration anchor changed: {old[:80]}")
    return text.replace(old, new, 1)


def instrument(text, module, mask):
    if module not in ("bct", "vct") or mask not in range(8):
        raise ValueError("Activity integration requires BCT/VCT and a three-bit mask")
    # Keep validation, control transitions, ingress and outstanding work clocked.
    # Idle monitor counters intentionally remain on the reference clock.
    declarations = f"""
    localparam integer THESIS_ACTIVITY_MASK = {mask};
    wire thesis_clock_request = !i_rstb || i_body_busy ||
        (control_next != control) || (validation_next != validation) ||
        o_body_validate_valid || i_body_validate_result_valid ||
        o_body_start || o_body_resume || o_body_suspend_request ||
        o_body_drain_request || o_body_flush || context_change ||
        (|o_body_data_in_valid) || (|o_body_predicate_in_valid) ||
        (|o_body_event_in_valid);
    wire thesis_clock_open = !(THESIS_ACTIVITY_MASK & 1) || thesis_clock_request;
    wire thesis_body_clk;
    clock_gate u_thesis_body_clock (
        .i_clk(i_clk),
        .i_enable(thesis_clock_open), .i_test_enable(1'b0),
        .o_gclk(thesis_body_clk)
    );
    wire thesis_previous_write = (THESIS_ACTIVITY_MASK & 4) ? commit_local : 1'b1;
    wire [3*D-1:0] thesis_operands = o_body_context_active ? {{c, b, a}} : '0;
"""
    # Clock all body storage except the accounting counters. Their observation
    # of idle reference cycles is part of the existing debug contract.
    counter = text.index("performance_counters #")
    text = text[:counter].replace(".i_clk(i_clk)", ".i_clk(thesis_body_clk)") + text[counter:]
    text = replace_once(text, "    // Width-dependent context fields", declarations +
        "\n    // Width-dependent context fields") if module == "bct" else replace_once(
        text, "    import vct_pkg::*;", "    import vct_pkg::*;\n" + declarations)
    record = "commit_data" if module == "bct" else "previous_record"
    # Both modules currently put the parameter list and instance on one line.
    pattern = r"(\bu_previous \(.*?\n    \);)"
    matches = list(re.finditer(pattern, text, re.S))
    if len(matches) != 1:
        raise ValueError("Native previous-result register changed")
    old = matches[0].group()
    new = replace_once(old, ".i_enable(commit_local)", ".i_enable(thesis_previous_write)")
    new = replace_once(new, f".i_data({{1'b1, {record}}})",
        f".i_data(commit_local ? {{1'b1, {record}}} : previous_state)")
    text = replace_once(text, old, new)
    for side in ("a", "b", "c"):
        pattern = rf"wire \[D-1:0\] {side} = operands\[[^;]+;"
        raw = f"source_data[ctx.source_{side}*D+:D]"
        match = re.search(pattern, text)
        if not match:
            raise ValueError("Native operand selection changed")
        isolated = match.group().split(" = ", 1)[1].rstrip(";")
        text = text[:match.start()] + (f"wire [D-1:0] {side} = (THESIS_ACTIVITY_MASK & 2) ? "
            f"(running ? {isolated} : '0) : {raw};") + text[match.end():]
    return text


def apply(bundle, mask):
    for module in ("bct", "vct"):
        path = bundle / f"rtl/mosaic_blocks/{module}_body.sv"
        path.write_text(instrument(path.read_text(), module, mask))


def validate_evidence(manifest, raw, trace):
    """Recheck observers, phase partition and group execution from saved events."""
    if raw.get("schema") != "native-functional-v2":
        return
    windows = raw["windows"]
    execution = windows["kernel_segments"]
    configuration = windows["configuration_segments"]
    for a in execution:
        if a["end_cycle"] <= a["start_cycle"]:
            raise ValueError("Empty execution window")
        for b in configuration:
            if max(a["start_cycle"], b["start_cycle"]) < min(a["end_cycle"], b["end_cycle"]):
                raise ValueError("Configuration overlaps execution")
    mask = raw["job"].get("activity_mask")
    if manifest["experiment"].get("activity_mask") != mask:
        raise ValueError("Activity profile differs from the native RTL bundle")
    if mask is not None:
        measured, previous = {}, {}
        for e in (e for e in trace if e["kind"] == "activity"):
            tile = str(e["tile"])
            counters = measured.setdefault(tile, dict(clock_pulses=0, write_events=0,
                register_writes=0, operand_bit_transitions=0))
            clock, write = e["clock_open"], e["previous_write"]
            if clock not in (0, 1) or write not in (0, 1):
                raise ValueError("Unknown activity control")
            if not mask & 1 and clock != 1 or not mask & 4 and write != 1:
                raise ValueError("Disabled activity control still suppresses events")
            counters["clock_pulses"] += clock
            counters["write_events"] += write
            counters["register_writes"] += clock * write
            counters["operand_bit_transitions"] += (previous.get(tile, e["operands"]) ^ e["operands"]).bit_count()
            previous[tile] = e["operands"]
        expected_tiles = {str(t["id"]) for t in manifest["tile_parameter_table"]
                          if t["module"] in ("bct", "vct")}
        if set(measured) != expected_tiles or measured != raw["metrics"]["activity_by_tile"]:
            raise ValueError("Full-grid activity counters differ from their trace")
        for key in next(iter(measured.values())):
            if raw["metrics"][key] != sum(t[key] for t in measured.values()):
                raise ValueError("Activity total differs from per-tile counters")
        samples = {tile: sum(e["kind"] == "activity" and str(e["tile"]) == tile for e in trace)
                   for tile in expected_tiles}
        cycles = sum(w["end_cycle"] - w["start_cycle"] for w in execution)
        if any(n != cycles for n in samples.values()):
            raise ValueError("Activity trace does not cover every execution cycle")
    if raw["job"].get("grouping"):
        from schedule import grouping_candidates
        # A partition supplied by the job is its own reference unless a rule has that name.
        rule = {g["criterion"]: g["groups"] for g in grouping_candidates(manifest["descriptor"])}
        supplied = raw["job"].get("groups")
        expected = rule.get(raw["job"]["grouping"], supplied)
        group = raw["grouping"]
        if (group["status"] != "PASS" or expected is None or group["groups"] != expected or
                supplied not in (None, expected)):
            raise ValueError("Executed groups differ from the frozen grouping rule")
        if not any(e["kind"] == "power" and e["state"][0] == 4 for e in trace):
            raise ValueError("No executed OFF transition for grouping")
