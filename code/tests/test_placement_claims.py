import unittest
from evaluation.claims import check_claims, text_approval_errors
from budget import blocked_reason


class PlacementTests(unittest.TestCase):
    def check(self, reason, change="Keep current copy", rationale="", funded=True):
        target = "ad_" + str(101)
        return check_claims(dict(allocations_json=[dict(ad_variant_id=target, allocation_usd=int(funded))],
            decision_metrics_json=[], rationale=rationale,
            creative_recommendations_json=[dict(ad_variant_id=target, reason=reason, proposed_change=change)]))

    def test_placement(self):
        reason = "The copy violates the placement requirement."
        self.assertTrue(self.check(reason))
        self.assertFalse(self.check(reason, funded=False))
        self.assertFalse(self.check(reason, "Remove checklist before launch."))
        self.assertFalse(self.check(reason, rationale="Hold until compliance is confirmed."))
        self.assertFalse(self.check("The visual does not violate the placement rule."))
        self.assertTrue(self.check("Visual approval not verified."))

    def test_other_rejection(self):
        other = "ad_" + str(202)
        reason = f"Hold {other}. Reason: visual approval not verified."
        self.assertEqual(self.check(reason), ["Creative reason includes rejection of another ad"])
        self.assertFalse(self.check("The copy meets requirements.", rationale=reason))
        self.assertFalse(self.check(f"Compared to {other}, the result improved."))
        self.assertTrue(self.check(f"{other} is ineligible.", funded=False))

    def test_media_wording(self):
        campaign = "synthetic"
        aid = "ad_" + str(301)
        ad = dict(ad_id=aid, campaign_id=campaign, ad_source="campaign")
        item = dict(ad=ad, scope=dict(eligible=1))
        terms = dict(clearance={aid: dict(approved=False, detail="Unverified requirement")})
        for media in ("", None, "asset.jpg", "asset.mp4"):
            ad["media_path"] = media
            reason = blocked_reason(item, dict(campaign_id=campaign), terms, 10)
            self.assertTrue(reason.startswith("visual approval" if media else "text compliance"))
            row = dict(rationale=f"Hold {aid}. Reason: visual approval not verified.",
                       creative_recommendations_json=[])
            self.assertEqual(bool(text_approval_errors(row, [item])), not media)

    def test_reason_scope(self):
        from sample_plan import scope_reasons
        aid, other = ("ad_" + str(n) for n in range(401, 403))
        ads = [dict(ad=dict(ad_id=n, media_path="", ad_copy="Keep this")) for n in (aid, other)]
        rationale = f"Book $20 on {aid} in East. Hold {other}. Reason: visual approval not verified."
        creative = dict(ad_variant_id=aid, proposed_change="Retain the existing creative.", reason=rationale)
        row = dict(rationale=rationale, allocations_json=[dict(ad_variant_id=aid, allocation_usd=20)],
                   creative_recommendations_json=[creative], decision_metrics_json=[])
        scope_reasons(row, dict(placements=ads), dict(clearance={aid:dict(approved=True, detail="Copy meets requirements.")}))
        self.assertNotIn(other, creative["reason"])
        self.assertIn(other, row["rationale"])
        self.assertIn("text compliance not verified", row["rationale"])
        self.assertFalse(check_claims(row))
