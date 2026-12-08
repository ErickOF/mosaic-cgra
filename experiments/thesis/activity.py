"""Frozen component workloads for independent activity-control experiments.

These workloads validate the common gating cells, not a whole tile implementation.
Transition counts are observations of the harness; they are not watts or joules.
"""

import random

from cases import campaign, digest


def jobs(experiment, variants=None):
    """Return reproducible control combinations without sampling a subset."""
    if experiment not in ("E1", "E2") or any(v not in ("H", "M") for v in variants or []):
        raise ValueError("Component activity experiments accept E1/E2 and H/M labels only")
    result = []
    for variant in variants or (["H", "M"] if experiment == "E1" else ["M"]):
        for pattern in (["bursty"] if experiment == "E1" else
                        ["continuous", "bursty", "waiting"]):
            for mask in ([0, 7] if experiment == "E1" else range(8)):
                result.append(dict(case_id=f"{pattern}_{mask:03b}", variant=variant,
                    pattern=pattern, clock_gating=bool(mask & 1),
                    operand_isolation=bool(mask & 2), write_suppression=bool(mask & 4),
                    lanes=1 if variant == "H" else 4, seed=campaign()["seed"], cycles=96))
    return result


def stimulus(job):
    """Use the same operands and useful transfers for every control combination."""
    rng = random.Random(job["seed"])
    for cycle in range(job["cycles"]):
        active = (job["pattern"] == "continuous" or
                  job["pattern"] == "bursty" and cycle % 16 < 4 or
                  job["pattern"] == "waiting" and cycle % 12 == 0)
        yield active, [rng.randrange(256) for _ in range(job["lanes"])]


def expected(job):
    """Reference only the architecturally useful writes, independently of gates."""
    return [data for active, data in stimulus(job) if active]


def validate(raw):
    """Check recorded functionality and RTL-counted harness events."""
    job = raw["job"]
    if (raw["status"] != "PASS" or raw["observed"] != expected(job)
            or raw["expected"] != expected(job)):
        raise ValueError("Activity-control useful transactions differ from the reference")
    metrics = raw["metrics"]
    if metrics["kernel_cycles"] != job["cycles"]:
        raise ValueError("Activity-control cycle count mismatch")
    active = len(expected(job))
    if metrics["verified_outputs"] != active * job["lanes"]:
        raise ValueError("Activity-control output count mismatch")
    if metrics["clock_pulses"] != (active if job["clock_gating"] else job["cycles"]):
        raise ValueError("Clock-gating pulse count mismatch")
    if metrics["write_events"] != (active if job["write_suppression"] else job["cycles"]):
        raise ValueError("Write-suppression count mismatch")
    if metrics["register_writes"] != (active if job["write_suppression"] or job["clock_gating"] else job["cycles"]):
        raise ValueError("Clocked register write count mismatch")
    previous = [0] * job["lanes"]
    transitions = 0
    for enabled, data in stimulus(job):
        isolated = data if enabled or not job["operand_isolation"] else [0] * job["lanes"]
        transitions += sum((a ^ b).bit_count() for a, b in zip(previous, isolated, strict=True))
        previous = isolated
    if metrics["operand_bit_transitions"] != transitions:
        raise ValueError("Operand-isolation transition count mismatch")
    if raw["scenario_id"] != digest(job):
        raise ValueError("Activity-control scenario identity mismatch")


def summary(experiment, variant, job, origin):
    """Create a report for a component simulation."""
    return dict(
        experiment=experiment,
        case_id=job["case_id"],
        variant=variant,
        scope="common_activity",
        policy="activity_harness",
        controls=job,
        provenance=origin,
        git_revision=origin["git_revision"],
        scenario_id=digest(job),
        status=dict(generation="PASS", rtl="NOT_RUN", domains="NOT_RUN",
                    power_intent="NOT_RUN", energy="BLOCKED"),
        artifacts={},
        metrics={},
        reason="The common-cell harness records RTL activity.",
    )
