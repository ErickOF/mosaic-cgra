"""The three power mechanisms on the same jobs: references, partitions and identities."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cases import digest
import combined
import reserved


class CombinedTests(unittest.TestCase):
    def setUp(self):
        self.parts = reserved.partitions()
        self.batches = combined.build_batches(self.parts)

    def test_each_batch_shares_work_arrival_and_starts_with_its_reference(self):
        shared = ("case", "mapping", "scenario", "alignment", "memory_first", "routes_first",
                  "backpressure", "power_request", "wake_latency", "batch")
        for jobs in self.batches:
            self.assertEqual([job["policy"] for job in jobs].index("always_on"), 0)
            self.assertEqual(sum(job["policy"] == "always_on" for job in jobs), 1)
            for name in shared:
                self.assertEqual(len({str(job.get(name)) for job in jobs}), 1, name)

    def test_covers_characterization_and_reserved_loads(self):
        families = {jobs[0]["case"]["workload"] for jobs in self.batches}
        self.assertEqual(families, {"axpy", "fir", "dot", "copy", "matvec"})
        for load, select in (("dot", reserved.select), ("matvec", reserved.select_matrix)):
            mappings = {reserved.flat_mapping(jobs[0]) for jobs in self.batches
                        if jobs[0]["case"]["workload"] == load and
                        jobs[0]["case"]["case_role"] == "reserved"}
            self.assertEqual(mappings, {m for chosen in select(self.parts).values()
                                        for m in chosen.values()})

    def test_partition_is_the_frozen_one_and_identities_differ(self):
        jobs = [job for batch in self.batches for job in batch]
        self.assertEqual(len({digest(job) for job in jobs}), len(jobs))
        for job in jobs:
            if job["policy"] != "always_on":
                self.assertEqual(job["groups"], self.parts[job["partition"]]["groups"])


if __name__ == "__main__":
    unittest.main()
