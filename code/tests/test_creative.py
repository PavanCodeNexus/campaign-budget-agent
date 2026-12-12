from decimal import Decimal
import unittest

from creative import feasibility
from terms import TestSlot, supported_slot


class TestFeasibility(unittest.TestCase):
    def test_cost_and_reporting_delay(self):
        quote = "$22 per arm plus a $6 setup fee"
        slot = TestSlot(name="trial", price_quote=quote, price_per_arm=22, total_media_price=None,
                        setup_fee=6, required_per_arm=21, available_per_arm=20, daily_per_arm=10,
                        start="2026-02-26", reporting_days=2, result_deadline="2026-03-02")
        self.assertTrue(supported_slot(slot, [quote]))
        report = feasibility(slot, Decimal("49"))
        self.assertEqual(report["estimated_cost_usd"], 50)
        self.assertFalse(report["fits_budget"])
        self.assertFalse(report["fits_sample"])
        self.assertEqual(report["result_date"], "2026-03-03")
        self.assertFalse(report["fits_deadline"])

    def test_rollout_price_is_excluded(self):
        slot = TestSlot(name="trial", price_quote="Divide the $180", price_per_arm=None,
                        total_media_price=180, setup_fee=0, required_per_arm=None, available_per_arm=None,
                        daily_per_arm=None, start=None, reporting_days=None, result_deadline=None)
        self.assertFalse(supported_slot(slot, ["Divide the $180 using existing results."]))
