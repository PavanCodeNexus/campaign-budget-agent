import unittest
from sample_plan import ground_funding


class FundingTest(unittest.TestCase):
    def test_funding_explanation_uses_net_value(self):
        evidence = {"placements":[{"ad":{"ad_id":"watch", "ad_copy":"Watch copy"}}]}
        row = {"comparisons_json":[], "evidence_refs_json":[],
               "allocations_json":[{"ad_variant_id":"watch","allocation_usd":125}],
               "creative_recommendations_json":[{"reason":"Divide $125 by $22 per unit."}],
               "rationale":"Book the watch based on its higher historical net value."}
        result = ground_funding(row, evidence, {"need":{"creative":False}})
        creative, = result["creative_recommendations_json"]
        self.assertEqual(creative["reason"], row["rationale"])
        self.assertEqual(creative["source_id"], "watch")
        self.assertEqual(creative["reference"],"Watch copy")

    def test_missing_controls(self):
        test = {"status":"proposed","held_fixed":[]}
        row = {"comparisons_json":[test], "creative_recommendations_json":[]}
        ground_funding(row, {}, {})
        self.assertIn("measurement window",test["held_fixed"])
