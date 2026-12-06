"""Architectural area/power sensitivity estimates, separate from physical evidence.

Resource counts approximate storage, muxes and arithmetic from the resolved
hardware manifest. Residual control budgets are explicit model inputs. This is
not HDL elaboration, synthesis, McPAT, SRAM compilation or a PDK measurement.
Power uses P = alpha*C*V**2*f plus clock charging and leakage assumptions. RTL
events are exported as observations, never converted into gate toggle rates.
"""

import hashlib
import math
from pathlib import Path
import tomllib

DEFAULT_MODEL = Path(__file__).with_name("estimate.example.toml")
FIELDS = ("experiment", "case_id", "variant", "simulator", "simulator_version",
    "estimate_status", "estimate_model", "estimate_calibration", "estimated_area_ge",
    "estimated_area_um2", "estimated_dynamic_power_w", "estimated_clock_power_w",
    "estimated_leakage_power_w", "estimated_total_power_w", "estimated_power_low_w",
    "estimated_power_high_w", "estimated_kernel_energy_j", "estimated_energy_per_output_j",
    "estimated_configuration_energy_j", "estimated_voltage_v", "estimated_alpha",
    "estimate_reason", "report_path")


def load_model(path):
    path = Path(path).expanduser().resolve()
    data = path.read_bytes()
    model = tomllib.loads(data.decode())
    if model.get("schema") != "mosaic-architectural-cost-v1":
        raise ValueError("Unsupported architectural cost model")
    for name in ("name", "calibration", "source"):
        if not isinstance(model.get(name), str) or not model[name].strip():
            raise ValueError(f"Cost model requires {name}")
    for section in ("technology", "resources", "overhead_ge", "activity", "operating_point"):
        for name, value in model[section].items():
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or
                    not math.isfinite(value) or value < 0):
                raise ValueError(f"Invalid model coefficient: {section}.{name}")
    alpha = model["activity"]
    if not 0 <= alpha["alpha_low"] <= alpha["alpha"] <= alpha["alpha_high"] <= 1:
        raise ValueError("Activity bounds must satisfy 0 <= low <= alpha <= high <= 1")
    if model["operating_point"]["voltage_v"] <= 0 or model["technology"]["gate_area_um2"] <= 0:
        raise ValueError("Model voltage and gate area must be positive")
    return model, dict(path=str(path), sha256=hashlib.sha256(data).hexdigest())


def inventory(manifest, model):
    """Count all instantiated tiles, including idle FUs, from resolved parameters.

    Context words and data buffers have shell widths; BCT and VCT datapaths use
    their independent arithmetic widths. SRAM is intentionally flop-backed in
    the reference model. Coarse GE budgets cover logic not enumerated here.
    Unsupported tile classes fail explicitly rather than contributing zero area.
    """
    costs = model["resources"]
    parts = []

    def add(component, resources, overhead=0):
        ge = sum(count * costs[name] for name, count in resources.items()) + overhead
        parts.append(dict(component=component, resources=resources, residual_ge=overhead,
                          area_ge=ge))

    for tile in manifest["tile_parameter_table"]:
        p, kind = tile["parameters"], tile["module"]
        if kind not in ("bct", "vct", "mst"):
            raise ValueError(f"No architectural inventory for tile class {kind}")
        def get(name, default=0):
            value = p.get(name, default)
            if not isinstance(value, int) or value < 0:
                raise ValueError(f"Unsupported resolved parameter {name}={value}")
            return value
        width, meta = tile["native_data_width"], tile["native_metadata_width"]
        contexts = get("CONTEXT_DEPTH") * get("CONFIG_WORD_COUNT") * get("CONFIG_DATA_WIDTH")
        buffers = (width + meta) * (tile["inputs"] * get("INPUT_BUFFER_DEPTH") +
                                  tile["outputs"] * get("OUTPUT_BUFFER_DEPTH"))
        storage, mux, alu, products, adders = contexts + buffers, 0, 0, 0, 0
        if kind in ("bct", "vct"):
            storage += (get("INPUT_FIFO_DEPTH") * tile["inputs"] + get("RESULT_QUEUE_DEPTH")) * (
                width + meta)
            storage += get("RDU_TOTAL_DELAY_ENTRIES") * (width + meta)
        if kind == "bct":
            storage += get("RF_DEPTH") * width + (get("ACCUMULATOR_COUNT") +
                get("IMMEDIATE_COUNT")) * width + get("PREDICATE_DEPTH")
            mux += width * get("RF_READ_PORTS") * max(0, get("RF_DEPTH") - 1)
            alu = width * get("ENABLE_ALU")
            multiply_width = get("MULTIPLY_OPERAND_WIDTH", width)
            products = multiply_width ** 2 * (get("ENABLE_MULTIPLIER") + get("ENABLE_MAC"))
            adders = width * get("ENABLE_MAC")
            storage += width * (get("ENABLE_ALU") * get("ALU_LATENCY") +
                get("ENABLE_MULTIPLIER") * get("MULTIPLY_LATENCY") +
                get("ENABLE_MAC") * get("MAC_LATENCY"))
        elif kind == "vct":
            lanes, element, accum = get("NUM_LANES"), get("ELEMENT_WIDTH"), get("ACC_WIDTH")
            vector = lanes * element
            storage += get("VRF_DEPTH") * vector + get("VECTOR_ACC_DEPTH") * lanes * accum
            storage += get("SCALAR_ACC_DEPTH") * accum + get("PREDICATE_DEPTH") * lanes
            mux += vector * get("VRF_READ_PORTS") * max(0, get("VRF_DEPTH") - 1)
            alu = vector * get("ENABLE_LANE_ALU")
            lane_mul = get("ENABLE_LANE_ALU") * get("SUPPORT_MUL")
            lane_mac = get("ENABLE_LANE_ALU") * get("SUPPORT_MAC")
            dot = get("ENABLE_DOT_PRODUCT")
            products = lanes * element ** 2 * (lane_mul + lane_mac + dot)
            adders = accum * (lanes * lane_mac + max(0, lanes - 1) * (
                get("ENABLE_REDUCTION") + dot))
            storage += vector * get("LANE_LATENCY") * get("ENABLE_LANE_ALU")
            storage += lanes * accum * (lane_mul * get("MUL_LATENCY") +
                lane_mac * get("MAC_LATENCY"))
            storage += accum * (dot * get("DOT_LATENCY") +
                get("ENABLE_REDUCTION") * get("REDUCTION_LATENCY"))
        else:
            channels = get("NUM_LOAD_CHANNELS") * get("ENABLE_LOAD") + get(
                "NUM_STORE_CHANNELS") * get("ENABLE_STORE")
            storage += channels * (get("READ_DATA_FIFO_DEPTH") + get(
                "WRITE_DATA_FIFO_DEPTH")) * get("MEMORY_DATA_WIDTH")
            adders += channels * get("ADDR_WIDTH")
        add(f"tile_{tile['id']}_{kind}", dict(flop_ge_per_bit=storage,
            mux_ge_per_bit=mux, alu_ge_per_bit=alu,
            multiplier_ge_per_partial_product=products, adder_ge_per_bit=adders),
            model["overhead_ge"][kind])
    add("shared_scratchpad", dict(memory_ge_per_bit=manifest["geometry"]["capacity"] * 8))
    add("networks_and_cluster", {}, model["overhead_ge"]["cluster"] +
        len(manifest["tile_parameter_table"]) * model["overhead_ge"]["network_per_tile"])
    area = sum(part["area_ge"] for part in parts)
    storage = sum(part["resources"].get("flop_ge_per_bit", 0) +
                  part["resources"].get("memory_ge_per_bit", 0) for part in parts)
    return dict(parts=parts, area_ge=area, clocked_storage_bits=storage)


def evaluate(row, manifest, model):
    """Use validated phase durations while preserving measured evidence/statuses."""
    result = dict(estimate_status="UNVALIDATED_MODEL_ESTIMATE", estimate_model=model["name"],
        estimate_calibration=model["calibration"],
        estimate_reason="Architectural approximation; no mapping, PDK validation or routing")
    if row["rtl_status"] != "PASS":
        return result | dict(estimate_status="UNAVAILABLE",
                             estimate_reason="RTL evidence not PASS"), {}
    try:
        resources = inventory(manifest, model)
        seconds, period = row["rtl_kernel_time_s"], row["clock_period_ns"]
        if seconds is None or period is None or period <= 0:
            raise ValueError("A validated kernel duration and uniform test clock are required")
        tech, activity = model["technology"], model["activity"]
        v = model["operating_point"]["voltage_v"]
        frequency = 1e9 / period
        ge = resources["area_ge"]
        cap = ge * tech["switched_capacitance_ff_per_ge"] * 1e-15
        dynamic = cap * v ** 2 * frequency
        clock = resources["clocked_storage_bits"] * tech[
            "clock_capacitance_ff_per_storage_bit"] * 1e-15 * v ** 2 * frequency
        leakage = ge * tech["leakage_nw_per_ge"] * 1e-9
        total = activity["alpha"] * dynamic + clock + leakage
        result.update(estimated_area_ge=ge, estimated_area_um2=ge * tech["gate_area_um2"],
            estimated_dynamic_power_w=activity["alpha"] * dynamic,
            estimated_clock_power_w=clock, estimated_leakage_power_w=leakage,
            estimated_total_power_w=total,
            estimated_power_low_w=activity["alpha_low"] * dynamic + clock + leakage,
            estimated_power_high_w=activity["alpha_high"] * dynamic + clock + leakage,
            estimated_kernel_energy_j=total * seconds,
            estimated_energy_per_output_j=total * seconds / row["verified_outputs"],
            estimated_configuration_energy_j=total * row["rtl_configuration_time_s"]
                if row.get("rtl_configuration_time_s") is not None else None,
            estimated_voltage_v=v, estimated_alpha=activity["alpha"])
        if any(not math.isfinite(value) for value in result.values() if isinstance(value, float)):
            raise ValueError("Nonfinite architectural estimate")
        return result, resources
    except (KeyError, TypeError, ValueError) as error:
        return result | dict(estimate_status="UNAVAILABLE", estimate_reason=str(error)), {}
