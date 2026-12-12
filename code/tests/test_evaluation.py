from copy import deepcopy
import unittest

from main import ROOT, load_request, run_case
from evidence import retrieve
from terms import resolve_terms
from evaluation.main import evaluate


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        dataset = ROOT / "dataset"
        self.request = load_request(dataset)
        self.evidence = retrieve(dataset, self.request)
        self.terms = resolve_terms(self.request, self.evidence, None)
        self.row = run_case(dataset, self.request)

    def test_reject_corrupt_plans(self):
        for field, value in [("unallocated_budget_usd", -1), ("comparisons_json", []),
                             ("evidence_refs_json", []), ("decision_metrics_json", [])]:
            with self.subTest(field=field):
                row = self.row | {field: value}
                self.assertTrue(evaluate(self.request, self.evidence, self.terms, row))

    def test_reject_future_and_wrong_ratio(self):
        evidence = deepcopy(self.evidence)
        evidence["placements"][0]["outcome"]["reported_on"] = "2099-01-01"
        self.row["decision_metrics_json"][0]["primary"]["value"] = 999
        errors = evaluate(self.request, evidence, self.terms, self.row)
        self.assertIn("Evidence after cutoff", errors)
        self.assertIn("Primary metric arithmetic differs", errors)
