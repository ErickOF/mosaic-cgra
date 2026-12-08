"""Check component evidence boundaries and the frozen selection protocol."""

from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from activity import expected, jobs, stimulus, summary, validate
from cases import digest
from estimate import DEFAULT_MODEL
from flavor.generate import digest as file_digest
from publication import export
from results import collect
from selection import choose, rank_compositions


def evidence(job):
    previous, transitions = [0] * job["lanes"], 0
    for active, data in stimulus(job):
        operand = data if active or not job["operand_isolation"] else [0] * job["lanes"]
        transitions += sum((a ^ b).bit_count() for a, b in zip(previous, operand))
        previous = operand
    active = len(expected(job))
    return dict(job=job, scenario_id=digest(job), status="PASS", expected=expected(job),
        observed=expected(job), windows=dict(kernel=dict(start_cycle=0,
            end_cycle=job["cycles"], clock_period_ns=10)), metrics=dict(
            kernel_cycles=job["cycles"], verified_outputs=active * job["lanes"],
            clock_pulses=active if job["clock_gating"] else job["cycles"],
            write_events=active if job["write_suppression"] else job["cycles"],
            register_writes=active if job["write_suppression"] or job["clock_gating"] else job["cycles"],
            operand_bit_transitions=transitions))


class ActivitySelectionTests(unittest.TestCase):
    def test_component_labels_do_not_impersonate_compositions(self):
        with self.assertRaises(ValueError):
            jobs("E1", ["M2_far"])

    def test_invalid_costs_cannot_select_a_composition_or_mapping(self):
        for value in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                choose([dict(route="short", kernel_cycles=10,
                             estimated_kernel_energy_j=value)], "energy")
        baseline = {"a": dict(input_sha256="a", kernel_cycles=100, estimated_kernel_energy_j=0)}
        candidates = {f"M{n}_{p}": deepcopy(baseline)
                      for n in (2, 4, 6) for p in ("near", "far")}
        with self.assertRaises(ValueError):
            rank_compositions(baseline, candidates)

    def test_all_control_combinations_preserve_useful_transactions(self):
        records = jobs("E2")
        self.assertEqual(len(records), 24)
        for pattern, count in (("continuous", 96), ("bursty", 24), ("waiting", 8)):
            group = [j for j in records if j["pattern"] == pattern]
            self.assertEqual(len(group), 8)
            self.assertTrue(all(expected(j) == expected(group[0]) for j in group))
            self.assertEqual(len(expected(group[0])), count)
            for job in group:
                raw = evidence(job)
                validate(raw)
                for metric in ("clock_pulses", "write_events", "register_writes", "operand_bit_transitions"):
                    changed = deepcopy(raw)
                    changed["metrics"][metric] += 1
                    with self.assertRaises(ValueError):
                        validate(changed)

    def test_component_export_preserves_scope_and_does_not_estimate_a_cgra(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = jobs("E1", ["M"])[1]
            raw = root / "simulation" / "attempt" / "case_00" / "functional.json"
            raw.parent.mkdir(parents=True)
            raw.write_text(json.dumps(evidence(job)))
            source = summary("E1", "M", job, dict(git_revision="test"))
            source.update(simulator="icarus", metrics=evidence(job)["metrics"])
            source["status"]["rtl"] = "PASS"
            source["artifacts"]["functional"] = str(raw)
            source["artifact_sha256"] = dict(functional=file_digest(raw))
            path = root / "runs" / "E1" / "example" / "summary.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(source))
            self.assertEqual(collect(root)[0]["rtl_status"], "PASS")
            output = export(root, root / "publication", model_path=DEFAULT_MODEL)
            row = json.loads((output / "records.json").read_text())["records"][0]
            self.assertEqual(row["scope"], "common_activity")
            self.assertEqual(row["energy_status"], "BLOCKED")
            self.assertNotIn("estimated_area_ge", row)
            self.assertEqual(row["clock_pulses"], 24)
            self.assertTrue((output / "tables/activity-controls.csv").is_file())
            raw.write_text(raw.read_text().replace('"clock_pulses": 24', '"clock_pulses": 25'))
            self.assertEqual(collect(root)[0]["rtl_status"], "FAIL")

    def test_mapping_objectives_share_candidates_and_deterministic_ties(self):
        rows = [dict(route="detour", kernel_cycles=12, estimated_kernel_energy_j=2),
                dict(route="short", kernel_cycles=10, estimated_kernel_energy_j=3)]
        self.assertEqual(choose(rows, "time")["route"], "short")
        self.assertEqual(choose(rows, "energy")["route"], "detour")
        rows[0].update(kernel_cycles=10, estimated_kernel_energy_j=3)
        self.assertEqual(choose(rows, "energy")["route"], "short")
        with self.assertRaises(ValueError):
            choose([], "time")

    def test_composition_selection_requires_complete_pilot_coverage(self):
        baseline = {"a": dict(input_sha256="a", kernel_cycles=100, estimated_kernel_energy_j=10)}
        candidates = {f"M{n}_{p}": deepcopy(baseline)
            for n in (2, 4, 6) for p in ("near", "far")}
        self.assertEqual(rank_compositions(baseline, candidates)[0]["variant"], "M2_near")
        candidates["M6_far"]["a"]["estimated_kernel_energy_j"] = 5
        self.assertEqual(rank_compositions(baseline, candidates)[0]["variant"], "M6_far")
        candidates["M6_far"].clear()
        with self.assertRaises(ValueError):
            rank_compositions(baseline, candidates)
        del candidates["M6_far"]
        with self.assertRaises(ValueError):
            rank_compositions(baseline, candidates)


if __name__ == "__main__":
    unittest.main()
