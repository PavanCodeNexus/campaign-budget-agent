import csv
from pathlib import Path
import unittest

from evidence import query, reference_ids, retrieve


class PeerEvidenceTest(unittest.TestCase):
    def test_explicit_peer_is_separate_and_cutoff_bound(self):
        dataset = Path(__file__).resolve().parents[2] / "dataset"
        with (dataset / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as stream:
            peer_ads = {a["ad_id"] for a in query(dataset, "ads", "ad_source = ?", ("peer",))}
            request = next(r for r in csv.DictReader(stream)
                           if any(d["ad_id"] in peer_ads for ref in reference_ids(r)
                                  for d in query(dataset, "delivery_report", "delivery_id = ?", (ref,))))
        evidence = retrieve(dataset, request)
        peer, = evidence["peers"]
        self.assertEqual(peer["ad"]["ad_source"], "peer")
        self.assertIn(peer["delivery"]["delivery_id"], request["question"])
        self.assertNotIn(peer["delivery"], [p["delivery"] for p in evidence["placements"]])
        self.assertFalse(retrieve(dataset, dict(request, as_of="1900-01-01"))["peers"])
        self.assertFalse(retrieve(dataset, dict(request, question="Review client spend."))["peers"])
