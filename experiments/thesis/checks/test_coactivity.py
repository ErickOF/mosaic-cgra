"""Hand-computed checks of the coactivity rule, its metric and its frozen use."""

from fractions import Fraction
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cases import architecture, campaign, characterization_pairs, scenarios
import coactivity as c
from schedule import grouping_candidates

LINE = {i: (0, i) for i in range(4)}


def load(cycles, **masks):
    return dict(case_id="hand", cycles=cycles,
                masks={i: int(masks.get(f"b{i}", "0"), 2) for i in range(4)})


def packets(tile, *events):
    return [dict(kind="transfer", tile=tile, cycle=cycle, direction=direction)
            for cycle, direction in events]


class CoactivityTests(unittest.TestCase):
    def test_required_spans_cover_two_operands_and_close_short_gaps(self):
        trace = packets(3, (10, "input"), (14, "input"), (19, "output"),
                        (30, "input"), (34, "output"), (60, "input"), (61, "output"))
        spans = c.intervals(trace, 3, 0, 100)
        self.assertEqual(spans, [(10, 20), (30, 35), (60, 62)])
        self.assertEqual(c.close(spans, 0), spans)
        self.assertEqual(c.close(spans, 10), spans)
        self.assertEqual(c.close(spans, 11), [(10, 35), (60, 62)])
        with self.assertRaisesRegex(ValueError, "accepted work"):
            c.intervals(trace[:1], 3, 0, 100)
        with self.assertRaisesRegex(ValueError, "without accepted input"):
            c.intervals(trace[2:3], 3, 0, 100)

    def test_workloads_weigh_the_same_regardless_of_their_length(self):
        short, long = load(4, b0="1111", b1="0011"), load(8, b0="00001111", b1="11111111")
        self.assertEqual(c.activity([short, long], 0), Fraction(3, 4))
        self.assertEqual(c.activity([short, long], 1), Fraction(3, 4))
        # min: 2/4 + 4/8, max: 4/4 + 8/8.
        self.assertEqual(c.similarity([short, long], 0, 1), Fraction(1, 2))
        self.assertEqual(c.similarity([short, long], 2, 3), 0)

    def test_growth_uses_similarity_then_distance_then_identity(self):
        both = load(4, b0="1111", b3="1110")
        groups, decisions = c.partition([both], LINE, (2, 2))
        self.assertEqual(groups, [[0, 3], [1, 2]])
        self.assertEqual([d["by"] for d in decisions], ["seed", "similarity", "seed", "distance"])
        # Without similarity the rule falls back to neighbours: proximity by another name.
        self.assertEqual(c.partition([load(4, b2="1111")], LINE, (2, 2))[0], [[2, 1], [0, 3]])

    def test_partition_is_a_deterministic_cover_and_rejects_wrong_capacity(self):
        w = [load(4, b0="1100", b1="0110", b2="0011", b3="1001")]
        first = c.partition(w, LINE, (2, 2))
        self.assertEqual(first, c.partition(w, dict(reversed(LINE.items())), (2, 2)))
        self.assertEqual(sorted(sum(first[0], [])), [0, 1, 2, 3])
        with self.assertRaisesRegex(ValueError, "exactly once"):
            c.partition(w, LINE, (2, 1))

    def test_excess_matches_a_hand_count_and_always_prefers_finer_domains(self):
        w = [load(4, b0="0110", b1="0011")]
        value, rows = c.excess(w, [[0, 1], [2, 3]])
        # Domain 0 is on for three cycles: six powered, four needed, 4 x 4 total.
        self.assertEqual((value, rows[0]["excess_body_cycles"]), (Fraction(2, 16), 2))
        self.assertEqual(c.excess(w, [[0, 2], [1, 3]])[0], Fraction(4, 16))
        self.assertEqual(c.excess(w, [[0], [1], [2], [3]])[0], 0)
        self.assertEqual(c.excess([load(4, b0="1011")], [[0, 1], [2, 3]])[1][0]["wake_episodes"], 2)

    def test_characterization_uses_distinct_pairs_and_no_reserved_input(self):
        pairs = characterization_pairs(architecture())
        self.assertEqual(pairs["axpy"], dict(bct=3, vct=0))
        bodies = [i for pair in pairs.values() for i in pair.values()]
        self.assertEqual(len(bodies), len(set(bodies)))
        jobs = scenarios("Y1")
        self.assertNotIn(("dot", 17), {(j["case"]["workload"], j["case"]["count"]) for j in jobs})
        self.assertEqual([j["policy"] for j in jobs[:4]], ["always_on"] * 4)
        self.assertEqual({j["policy"] for j in jobs[4:]} - {"phase_aware"}, set())

    def test_frozen_partition_belongs_to_one_composition(self):
        if not c.FROZEN.exists():
            self.skipTest("The partition has not been formed yet")
        record = json.loads(c.FROZEN.read_text())
        cluster = architecture()["cluster"]
        self.assertEqual([g["criterion"] for g in grouping_candidates(cluster)],
                         ["resource_proximity", "simultaneous_dependencies", "coactivity"])
        self.assertEqual(sorted(sum(record["groups"], [])),
                         [t["id"] for t in cluster["tiles"] if t["class"] != "MST"])
        self.assertEqual([len(g) for g in record["groups"]], campaign()["coactivity"]["capacities"])
        self.assertEqual(len(grouping_candidates(architecture("M6_far")["cluster"])), 2)
        self.assertEqual({r["case_id"]: r["mapping"] for r in record["characterization"]},
                         {"axpy_9": dict(bct=3, vct=0), "copy_8": None} |
                         {f"{k}_9": v for k, v in characterization_pairs(architecture()).items()})
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(c.candidate(cluster, Path(folder) / "missing.json"))


if __name__ == "__main__":
    unittest.main()
