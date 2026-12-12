"""Read source records for a single case without modifying the dataset."""

from contextlib import closing
from functools import lru_cache
import sqlite3


def query(dataset, table, where, values):
    database = (dataset / f"{table}.sqlite").resolve().as_uri()
    with closing(sqlite3.connect(database + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute(f"SELECT * FROM {table} WHERE {where}", values)]


@lru_cache(maxsize=64)
def load_brief(dataset, campaign):
    return next(
        (path, content) for path in sorted((dataset / "campaign_briefs").glob("*.md"))
        if f"`{campaign}`" in (content := path.read_text(encoding="utf-8"))
    )


def reference_ids(request):
    return {word.strip(".,:;!?()[]`'\"") for word in request.get("question", "").split()
            if "delivery_" in word}


def retrieve(dataset, request):
    cutoff = request["as_of"]
    campaign = request["campaign_id"]
    brief_path, brief = load_brief(dataset, campaign)
    scopes = query(dataset, "case_scopes", "case_id = ? ORDER BY scope_id", (request["case_id"],))
    placements = []
    for scope in scopes:
        for delivery in query(dataset, "delivery_report", "scope_id = ? AND delivery_date <= ? ORDER BY delivery_id",
                              (scope["scope_id"], cutoff)):
            ad, = query(dataset, "ads", "ad_id = ?", (delivery["ad_id"],))
            outcome = query(dataset, "outcome_reports",
                            "delivery_id = ? AND event = ? AND reported_on <= ? ORDER BY reported_on DESC LIMIT 1",
                            (delivery["delivery_id"], request["success_event"], cutoff))
            secondary = query(dataset, "secondary_reports",
                              "delivery_id = ? AND metric = ? AND reported_on <= ? ORDER BY reported_on DESC LIMIT 1",
                              (delivery["delivery_id"], request["secondary_metric"], cutoff))
            limits = query(dataset, "ad_limits",
                           "scope_id = ? AND ad_id = ? AND effective_on <= ? AND reported_on <= ? "
                           "ORDER BY effective_on DESC, reported_on DESC LIMIT 1",
                           (scope["scope_id"], delivery["ad_id"], cutoff, cutoff))
            arms = query(dataset, "ab_tests", "delivery_id = ? AND reported_on <= ?",
                         (delivery["delivery_id"], cutoff))
            segments = query(dataset, "video_segment_metrics", "delivery_id = ? AND reported_on <= ?",
                             (delivery["delivery_id"], cutoff))
            placements.append(dict(scope=scope, delivery=delivery, ad=ad, outcome=next(iter(outcome), None),
                                   secondary=next(iter(secondary), None), limit=next(iter(limits), None),
                                   arms=arms, segments=segments))
    peers = []
    for identifier in sorted(reference_ids(request)):
        for delivery in query(dataset, "delivery_report", "delivery_id = ? AND delivery_date <= ?",
                              (identifier, cutoff)):
            ads = query(dataset, "ads", "ad_id = ? AND campaign_id = ? AND ad_source = 'peer'",
                        (delivery["ad_id"], campaign))
            scopes_found = query(dataset, "case_scopes", "scope_id = ? AND case_id IS NULL",
                                 (delivery["scope_id"],))
            if ads and scopes_found:
                peers.append(dict(ad=ads[0], scope=scopes_found[0], delivery=delivery, segments=[]))
    return {"brief_id": campaign, "brief": brief, "brief_file": brief_path.name, "peers": peers,
            "scopes": scopes, "placements": placements}
