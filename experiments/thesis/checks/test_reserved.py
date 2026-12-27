"""Rules of the held-out workload: pair selection, frozen partitions and counters."""

from itertools import combinations
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cases import campaign, matvec
import reserved


class ReservedTests(unittest.TestCase):
    def test_pair_rule_is_lexicographic_and_skips_characterization(self):
        parts = reserved.partitions(())
        chosen = reserved.select(parts)
        self.assertEqual(chosen["resource_proximity"]["inside"], (7, 0))
        self.assertEqual(chosen["resource_proximity"]["across"], (3, 2))
        self.assertEqual(chosen["simultaneous_dependencies"]["inside"], (3, 2))
        self.assertEqual(chosen["simultaneous_dependencies"]["across"], (3, 10))
        parts["resource_proximity"]["characterization_pairs"].append([3, 2])
        self.assertEqual(reserved.select(parts)["resource_proximity"]["across"], (3, 5))
        self.assertNotIn(reserved.D0_PAIR, reserved.eligible(parts))

    def test_aware_pair_needs_fewest_domains_then_fewest_hops(self):
        parts = reserved.partitions(())
        for name, chosen in reserved.select(parts).items():
            groups = parts[name]["groups"]
            key = lambda p: (len(reserved.domains_of(p, groups)), reserved.hops(p), p)
            self.assertEqual(chosen["aware"], min(reserved.eligible(parts), key=key))

    def test_frozen_partition_must_cover_every_body_once(self):
        groups = reserved.partitions()["resource_proximity"]["groups"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "partition.json"
            data = dict(criterion="x", groups=groups, characterization_pairs=[[6, 5]])
            path.write_text(json.dumps(data))
            self.assertEqual(reserved.partitions([path])["x"]["groups"], groups)
            path.write_text(json.dumps(data | dict(groups=[groups[0], groups[0]])))
            with self.assertRaisesRegex(ValueError, "exactly once"):
                reserved.partitions([path])

    def test_coactivity_partition_excludes_its_characterization_pairs(self):
        parts = reserved.partitions()
        used = {tuple(p) for p in parts["coactivity"]["characterization_pairs"]}
        self.assertEqual(used, {(3, 0), (4, 5), (6, 2)})
        pairs = {p for chosen in reserved.select(parts).values() for p in chosen.values()}
        self.assertEqual(pairs, {(3, 2), (3, 10), (6, 5), (7, 0), (7, 2)})
        self.assertFalse(used & pairs)

    def test_random_reference_matches_an_exhaustive_count(self):
        table = reserved.tiles()
        bodies = sorted(i for i, t in table.items() if t["class"] != "MST")
        pairs = reserved.eligible(reserved.partitions())
        counts = [sum((b in group) == (v in group) for b, v in pairs)
                  for group in map(set, combinations(bodies, 7))]
        row = reserved.static_table(reserved.partitions())[0]
        self.assertAlmostEqual(row["random_inside_pairs"], sum(counts) / len(counts))

    def test_matrix_mappings_follow_the_frozen_rule(self):
        parts = reserved.partitions()
        chosen = reserved.select_matrix(parts)
        self.assertEqual(chosen["coactivity"], dict(inside=(3, 2, 4, 0), across=(3, 2, 4, 10),
                                                    aware=(3, 2, 6, 5), aware_untouched=(6, 5, 9, 10)))
        self.assertEqual(chosen["resource_proximity"], dict(inside=(7, 0, 8, 2),
            across=(3, 2, 4, 0), aware=(7, 2, 8, 5), aware_untouched=(7, 2, 8, 10)))
        self.assertEqual(chosen["simultaneous_dependencies"], chosen["coactivity"])
        for flat in reserved.matrix_mappings(reserved.eligible(parts)):
            self.assertEqual(len(set(flat)), 4)

    def test_matrix_reference_is_one_dot_product_per_row(self):
        case = matvec(2, 3, seed=1)
        case.update(x=[1, -2, 3], y=[4, 5, 6, -1, 0, 2])
        from cases import reference
        self.assertEqual(reference("matvec", case["x"], case["y"]), [12, 5])
        with self.assertRaisesRegex(ValueError, "complete rows"):
            reference("matvec", [1, 2], [1, 2, 3])
        with self.assertRaisesRegex(ValueError, "fit"):
            matvec(9, 32, seed=1)

    def test_serial_jobs_keep_their_identity(self):
        parts = reserved.partitions()
        (jobs,) = reserved.build_jobs(parts, [(3, 2)], [1]).values()
        self.assertFalse(any("power_request" in j or "more_pairs" in j["mapping"] for j in jobs))
        (jobs,) = reserved.build_jobs(parts, [(3, 2, 4, 0)], [1], "matvec", "group").values()
        self.assertEqual({j["policy"] for j in jobs}, {"phase_aware"})
        self.assertEqual({j["power_request"] for j in jobs}, {"group"})
        self.assertEqual(reserved.flat_mapping(jobs[0]), (3, 2, 4, 0))

    def test_loads_use_disjoint_inputs(self):
        self.assertFalse(set(reserved.seeds()) & set(reserved.seeds("matvec")))

    def test_inputs_are_held_out(self):
        self.assertEqual(len(set(reserved.seeds())), 5)
        self.assertNotIn(campaign()["seed"], reserved.seeds())
        self.assertNotIn(reserved.COUNT, campaign()["workloads"]["dot"]["characterization_sizes"])

    def test_counters_separate_the_pair_from_the_excess(self):
        groups = reserved.partitions()["simultaneous_dependencies"]["groups"]
        on = set(groups[0])
        trace = [dict(kind="power", tile=i, cycle=0, state=[0, 1, 0])
                 for group in groups for i in group]
        trace += [dict(kind="power", tile=i, cycle=20, state=[4, 0, 1])
                  for group in groups for i in group]
        trace += [dict(kind="power", tile=i, cycle=40, state=[0, 1, 0]) for i in on]
        trace += [dict(kind="power", tile=i, cycle=90, state=[4, 0, 1]) for i in on]
        trace += [dict(kind="transfer", tile=3, cycle=50), dict(kind="transfer", tile=2, cycle=79)]
        functional = dict(job=dict(groups=groups, mapping=dict(bct=3, vct=2)),
            windows=dict(configuration=dict(end_cycle=10),
                         kernel_segments=[dict(start_cycle=30, end_cycle=60),
                                          dict(start_cycle=65, end_cycle=100)]))
        r = reserved.measure(functional, trace)
        self.assertEqual((r["domains_on"], r["domain_wakes"], r["domain_offs"]), (1, 1, 1))
        self.assertEqual((r["body_cycles_on"], r["excess_body_cycles"]), (350, 250))
        self.assertEqual((r["window_cycles"], r["busy_cycles"]), (70, 30))
        self.assertEqual(r["job_body_cycles_on"], 350 + 14 * 10)


if __name__ == "__main__":
    unittest.main()
