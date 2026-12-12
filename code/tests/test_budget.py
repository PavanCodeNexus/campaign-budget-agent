import unittest
from decimal import Decimal
from pathlib import Path

from budget import allocate, assess_placements
from evidence import retrieve
from main import load_request, run_case


DATASET = Path(__file__).resolve().parents[2] / "dataset"
CUT_OFF = "2026-06-05"


def request(**overrides):
    return {
        "as_of": CUT_OFF, "objective": "cost_per_outcome", "campaign_id": "campaign",
        "budget_usd": "100", "secondary_operator": "<=", "secondary_limit_pct": "10",
        "secondary_metric": "review_rate", "incentive_cost_usd": "", **overrides,
    }


def delivery(ad_id, *, spend=100, count=20, numerator=2, denominator=100, settles_on=None, limit=None):
    return {
        "scope": {"scope_id": "scope", "eligible": 1, "max_spend_usd": 60},
        "ad": {"ad_id": ad_id, "ad_source": "campaign", "campaign_id": "campaign"},
        "delivery": {"spend_usd": spend},
        "outcome": {"count": count, "settles_on": None},
        "secondary": {"numerator": numerator, "denominator": denominator, "settles_on": settles_on, "window_days": 7},
        "limit": limit,
    }


def terms(**overrides):
    return {"booking": "divisible", "minimum_outcomes": 0, "unit_contributions": {}, **overrides}


class PlannerTests(unittest.TestCase):
    def test_pending_zero_and_floor(self):
        items = [
            delivery("pending", numerator=None, settles_on="2026-06-08"),
            delivery("missing_denominator", numerator=0, denominator=0),
            delivery("zero", numerator=0),
            delivery("floor_breach", numerator=8),
            delivery("at_floor", numerator=10),
        ]
        result = assess_placements(items, request(secondary_operator=">="), terms())
        metrics = {x["ad"]["ad_id"]: x["metric"]["secondary"] for x in result}
        self.assertEqual(metrics["pending"]["status"], "pending")
        self.assertIsNone(metrics["pending"]["meets_limit"])
        self.assertEqual(metrics["missing_denominator"]["status"], "unavailable")
        self.assertEqual(metrics["zero"]["value"], 0)
        self.assertEqual(metrics["zero"]["guardrail_gap_pp"], 10)
        self.assertIsNone(metrics["zero"]["relative_change_pct"])
        self.assertEqual(metrics["floor_breach"]["guardrail_gap_pp"], 2)
        self.assertEqual(metrics["floor_breach"]["relative_change_pct"], 25)
        self.assertTrue(metrics["at_floor"]["meets_limit"])

    def test_pool_counts_and_enforce_shared_and_ad_limits(self):
        items = [
            delivery("best", spend=10, count=10, numerator=1, denominator=10,
                     limit={"max_spend_usd": 35, "remaining_capacity": 20}),
            delivery("best", spend=20, count=20, numerator=2, denominator=90,
                     limit={"max_spend_usd": 35, "remaining_capacity": 20}),
            delivery("rest"),
            delivery("guardrail_failure", numerator=14),
        ]
        placements = assess_placements(items, request(), terms())
        self.assertEqual(placements[0]["metric"]["secondary"]["value"], 3)
        self.assertEqual(placements[2]["metric"]["secondary"]["guardrail_gap_pp"], 4)
        allocations, balance, _ = allocate(placements, request(), terms())
        self.assertEqual([(x["ad"]["ad_id"], amount) for x, amount in allocations],
                         [("best", Decimal(20)), ("rest", Decimal(40))])
        self.assertEqual(balance, 40)

    def test_complete_block_ranks_whole_projected_outcomes(self):
        items = [
            delivery("high_rate", spend=10, count=7, limit={"max_spend_usd": 10, "remaining_capacity": None}),
            delivery("best_block", spend=100, count=30, limit={"max_spend_usd": 60, "remaining_capacity": None}),
        ]
        req = request(objective="max_confirmed_outcomes")
        booking = terms(booking="signed_block")
        placements = assess_placements(items, req, booking)
        allocations, balance, _ = allocate(placements, req, booking)
        self.assertEqual([(x["ad"]["ad_id"], amount) for x, amount in allocations], [("best_block", Decimal(60))])
        self.assertEqual(placements[1]["metric"]["primary"]["booking_forecast"]["qualifying_outcomes"], 18)
        self.assertEqual(balance, 40)

    def test_full_budget_reservation_uses_individual_contribution_and_incentive(self):
        items = [delivery("negative", count=18), delivery("positive", count=17)]
        req = request(objective="net_value", budget_usd="60", incentive_cost_usd="1")
        booking = terms(booking="full_budget", unit_contributions={
            ("scope", "negative"): Decimal(6), ("scope", "positive"): Decimal(8),
        })
        placements = assess_placements(items, req, booking)
        allocations, balance, _ = allocate(placements, req, booking)
        self.assertEqual([(x["ad"]["ad_id"], amount) for x, amount in allocations], [("positive", Decimal(60))])
        self.assertEqual(placements[1]["metric"]["primary"]["booking_forecast"]["net_value_usd"], 10)
        self.assertEqual(balance, 0)

    def test_real_report_and_limit_cutoff(self):
        sample = load_request(DATASET)
        case = run_case(DATASET, sample)
        pending = [m["secondary"] for m in case["decision_metrics_json"] if m["secondary"]["status"] == "pending"]
        self.assertEqual(len(pending), 1)
        self.assertIsNone(pending[0]["meets_limit"])
        case = load_request(DATASET, "case_59")
        current = retrieve(DATASET, case)["placements"]
        revised = retrieve(DATASET, case | {"as_of": "2026-07-26"})["placements"]
        self.assertIn("ad-limit_737", {x["limit"]["limit_id"] for x in current if x["limit"]})
        self.assertNotIn("ad-limit_738", {x["limit"]["limit_id"] for x in current if x["limit"]})
        self.assertIn("ad-limit_738", {x["limit"]["limit_id"] for x in revised if x["limit"]})
