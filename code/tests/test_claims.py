import tempfile
import unittest
from pathlib import Path
from evaluation.claims import check_claims
from evaluation.report import save_reports


def example(reason, change="Keep the copy", passes=True):
    return dict(allocations_json=[dict(ad_variant_id="ad_1", allocation_usd=20)],
                decision_metrics_json=[dict(ad_variant_id="ad_2", scope={"scope_id":"scope_1"},
                                            secondary=dict(value=8, limit=8, meets_limit=passes))],
                creative_recommendations_json=[dict(ad_variant_id="ad_1", proposed_change=change, reason=reason)])


class ClaimTests(unittest.TestCase):
    def test_other_ad_at_inclusive_limit(self):
        for verb in ("exceeded", "exceeds", "breaches", "breached"):
            self.assertTrue(check_claims(example(f"ad_1 passes whereas ad_2 {verb} the cap at 8.0%.")))
        self.assertFalse(check_claims(example("ad_2 does not exceed the cap.")))
        self.assertFalse(check_claims(example("ad_2 exceeded the minimum number of orders.")))
        self.assertFalse(check_claims(example("ad_2 breached the limit.", passes=False)))
        self.assertTrue(check_claims(example("ad_2 breached the limit.", passes=None)))

    def test_priority(self):
        self.assertTrue(check_claims(example("High unit value", "Prioritize ad_2 over ad_1.")))
        self.assertFalse(check_claims(example("High net value", "Prioritize ad_1 over ad_2.")))

    def test_imputed_usage(self):
        trace = dict(case_id="demo", errors=[], review="", verdict="PASS", calls=[
            dict(model="gemini-3.5-flash-lite", input=1000, output=100),
            dict(model="Gemini", input=None, output=None)])
        with tempfile.TemporaryDirectory() as folder:
            save_reports(Path(folder), [trace])
            report = (Path(folder)/"usage_report.md").read_text()
            self.assertIn("Estimated total 2,200 tokens and USD 0.001100", report)
            self.assertIn("Estimated average per request 2,200.00 tokens and USD 0.00110000", report)
