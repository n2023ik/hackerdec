"""Mutation tests for the audit, using the public worked campaigns."""
import unittest
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from evaluation.main import audit, Archive, DATA, rows, plan


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = Archive()
        cls.request = rows(DATA/'sample_marketing_requests.csv')[0]

    def setUp(self):
        self.output, self.trace = plan(self.archive,self.request)

    def check_plan(self):
        return audit(self.request,self.trace,self.output,self.archive.retrieve(self.request))

    def test_original(self):
        self.assertEqual(self.check_plan(),[])

    def test_overspend(self):
        self.output['allocations_json'][0]['allocation_usd'] += 100
        self.assertIn('budget mismatch',self.check_plan())

    def test_wrong_ad(self):
        self.output['allocations_json'][0]['ad_variant_id'] = 'unknown'
        self.assertIn('unsupported placement',self.check_plan())

    def test_future_report(self):
        self.trace['records'][0]['outcomes'][0]['reported_on'] = '2099-01-01'
        self.assertIn('future evidence',self.check_plan())

    def test_false_rate(self):
        self.output['decision_metrics_json'][0]['secondary']['value'] = -1
        self.assertIn('secondary math',self.check_plan())

    def test_missing_citations(self):
        self.output['evidence_refs_json'] = []
        self.assertIn('missing source ID',self.check_plan())

    def test_missing_comparison(self):
        self.output['comparisons_json'] = []
        self.assertIn('missing comparison',self.check_plan())


if __name__=='__main__':
    unittest.main()
