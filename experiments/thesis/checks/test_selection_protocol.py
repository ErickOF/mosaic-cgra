"""Orchestration checks with explicit synthetic costs, not simulation evidence."""

from argparse import Namespace
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import selection
from cases import digest


class SelectionProtocolTests(unittest.TestCase):
    def run_pilot(self, output, *, fail=None, tamper=False):
        recorded, requested = {}, []

        def batch(args, root, experiment, variant, jobs, origin):
            reports = []
            for job in jobs:
                case = job['case']
                requested.append((variant, job))
                if case['case_role'] == 'reserved':
                    frozen = list(root.glob('selections/E9/*/frozen-selection.json'))
                    self.assertEqual(len(frozen), 1)
                    self.assertEqual(json.loads(frozen[0].read_text())['selected'], 'M4_far')
                    if tamper:
                        model = next(root.glob('selections/E9/*/model.toml'))
                        model.write_text(model.read_text() + '# changed during execution\n')
                    char = [(v, j) for v, j in requested if j['selection_role'] == 'characterization']
                    self.assertEqual(len(char), 35)
                bundle = root / 'bundles' / variant
                bundle.mkdir(parents=True, exist_ok=True)
                (bundle / 'manifest.json').write_text('{}')
                path = root / 'runs' / experiment / f'{variant}_{digest(job)[:12]}'
                path.mkdir(parents=True, exist_ok=True)
                passed = variant != fail
                row = dict(case_id=case['case_id'], input_sha256=case['input_sha256'],
                    variant=variant, controls={k:v for k,v in job.items() if k != 'case'},
                    rtl_status='PASS' if passed else 'FAIL',
                    kernel_cycles=100 + int(job['route'] == 'detour'),
                    status=dict(rtl='PASS' if passed else 'FAIL'), artifacts=dict(bundle=str(bundle)))
                key = str((path / 'summary.json').relative_to(root))
                recorded[key] = row | dict(report_path=key)
                (path / 'summary.json').write_text(json.dumps(row))
                reports.append((path, row))
            return reports, variant != fail

        def costs(row, manifest, model):
            # The reserved inputs deliberately prefer another composition. They
            # must never be used to alter the already frozen composition choice.
            energy = (1 if row['variant'] == 'M4_far' else 2)
            if row['case_id'] == 'axpy_13':
                energy = 50 if row['variant'] == 'M4_far' else .1
            return dict(estimate_status='UNVALIDATED_MODEL_ESTIMATE',
                        estimated_kernel_energy_j=energy), {}

        args = Namespace(variant=None, case=None, estimate_model=None, sim='icarus')
        with patch.object(selection, 'collect', side_effect=lambda root: list(recorded.values())), \
             patch.object(selection, 'record', side_effect=lambda root, row: (row, row)), \
             patch.object(selection, 'evaluate', side_effect=costs):
            passed = selection.run_selection(args, output, 'E9', dict(git_revision='fixture'), batch)
        return passed, requested

    def test_freezes_all_candidates_before_reserved_and_replays_three_roles(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            passed, requested = self.run_pilot(root)
            self.assertTrue(passed)
            self.assertEqual(len(requested), 70)
            roles = [j['selection_role'] for _, j in requested]
            self.assertEqual(roles.count('characterization'), 35)
            self.assertEqual(roles.count('mapping_profile'), 20)
            for role in ('baseline_time_selected', 'time_selected', 'energy_selected'):
                self.assertEqual(roles.count(role), 5)
            frozen = json.loads(next(root.glob('selections/E9/*/frozen-selection.json')).read_text())
            self.assertEqual(frozen['selected'], 'M4_far')
            self.assertEqual(frozen['missing_kernels'], [])
            self.assertEqual({j['case']['workload'] for _, j in requested}, {'axpy', 'copy', 'dot', 'fir'})
            self.assertTrue(all(j['activity_mask'] == 7 for _, j in requested))
            summaries = list(root.glob('runs/E9/*/summary.json'))
            self.assertEqual(len(summaries), 70)
            for path in summaries:
                row = json.loads(path.read_text())
                self.assertEqual(row['selection_status'], 'PASS_FUNCTIONAL_RTL_MODEL')
                self.assertIn('selection_frozen', row['artifacts'])
                self.assertNotIn('--variant', row['reproduce'])

    def test_failed_candidate_blocks_selection_before_reserved_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            passed, requested = self.run_pilot(root, fail='M4_far')
            self.assertFalse(passed)
            self.assertFalse(any(j['case']['case_role'] == 'reserved' for _, j in requested))
            self.assertFalse(list(root.glob('selections/E9/*/frozen-selection.json')))
            audit = json.loads(next(root.glob('selections/E9/*/selection.json')).read_text())
            self.assertEqual(audit['status'], 'FAIL')

    def test_changed_model_invalidates_frozen_protocol(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            passed, requested = self.run_pilot(root, tamper=True)
            self.assertFalse(passed)
            audit = json.loads(next(root.glob('selections/E9/*/selection.json')).read_text())
            self.assertIn('Frozen cost model changed', audit['reason'])


if __name__ == '__main__':
    unittest.main()
