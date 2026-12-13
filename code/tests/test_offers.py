import unittest
from offers import Market, Offer, Offers, choose, explicit_market_limit


class BookingTests(unittest.TestCase):
    def setUp(self):
        def part(city, cost, outcomes, events):
            return Market(region=city, ad_id=city, amount=cost, outcomes=outcomes,
                          numerator=events, denominator=10)

        self.offers = Offers(market_limit=None, options=[
            Offer(name="north", quote="", markets=[part("N", 30, 7, 2)]),
            Offer(name="south", quote="", markets=[part("S", 40, 5, 0)]),
            Offer(name="bundle", quote="", markets=[part("N", 20, 5, 1), part("S", 25, 4, 1)])])
        self.request = {"budget_usd": "70", "secondary_limit_pct": "10"}
        self.caps = {("N", "N"): 30, ("S", "S"): 40}

    def selected(self):
        return [o.name for o in choose(self.offers, self.request, self.caps)]

    def test_combined_equality(self):
        self.assertEqual(self.selected(), ["north", "south"])

    def test_local_limit(self):
        self.offers.market_limit = 15
        self.assertEqual(self.selected(), ["bundle"])

    def test_no_partial(self):
        self.request["budget_usd"] = "44"
        self.assertEqual(self.selected(), ["south"])
        self.caps["S", "S"] = 39
        self.assertEqual(self.selected(), [])

    def test_local_cap_overrides_extraction(self):
        text = "Combined limit 10%. Apply a 14.5% cap in every funded market."
        self.assertEqual(explicit_market_limit(text, 10), 14.5)
        self.assertIsNone(explicit_market_limit("Use the combined rate."))
