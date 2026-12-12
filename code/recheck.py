"""Revalidate compatible checkpoints when a live request cannot be repeated."""
import json
from copy import deepcopy
from evaluation.main import evaluate
from evidence import retrieve
from sample_plan import plan
from terms import resolve_terms
from creative import check_test_design
from budget import money


def recover_opening(row, evidence, request):
    """Design a single-change test using only a previously inspected funded clip."""
    funded = {(a["scope"]["scope_id"], a["ad_variant_id"]) for a in row["allocations_json"]}
    for item in evidence["placements"]:
        aid = item["ad"]["ad_id"]
        scope = item["scope"]
        if (scope["scope_id"], aid) not in funded:
            continue
        for s in item["segments"]:
            for c in row["creative_recommendations_json"]:
                if c["source_id"] != s["segment_report_id"] or c["ad_variant_id"] != aid:
                    continue
                start, end = s["segment_start_ms"] / 1000, s["segment_end_ms"] / 1000
                stamp = f"{start:g}s to {end:g}s"
                if not start or not c["reference"].startswith(stamp + ",") or not s["playbacks_at_start"]:
                    continue
                c["proposed_change"] = (f"For a later test, move the {stamp} sequence to the opening "
                                        f"and keep the {c['element']} visible.")
                rate = 100 * s["cta_clicks"] / s["playbacks_at_start"]
                c["reason"] += (f" {s['segment_report_id']} recorded {s['cta_clicks']} clicks across "
                                f"{s['playbacks_at_start']} starts ({rate:.2f} per 100). "
                                "Engagement motivates a test but cannot establish order lift.")
                direction = "lower" if request["objective"] == "cost_per_outcome" else "higher"
                row["comparisons_json"].append(dict(status="proposed", comparison_id=None,
                    arms=[f"{aid} current cut", f"{aid} with {stamp} first"], varied=["opening sequence"],
                    held_fixed=[scope["region"], scope["audience"], scope["channel"], "caption", "CTA",
                                "destination", "offer", "total duration"],
                    decision_rule=f"After settlement require {direction} {request['objective']} for "
                                  f"{request['success_event']} with {request['secondary_metric']} "
                                  f"{request['secondary_operator']} {request['secondary_limit_pct']}%."))
                return


def recheck(dataset, request, extracted, chat, candidates, calls):
    evidence = retrieve(dataset, request)
    need = extracted.need
    for candidate in candidates:
        if not candidate or candidate.get("request") != request or candidate.get("errors"):
            continue
        if evidence != ({"peers": []} | candidate["evidence"]):
            continue
        t = deepcopy(candidate)
        row = t["row"]
        terms = resolve_terms(request, evidence, chat, extracted.model_copy(deep=True), replay=True)
        terms["clearance"] = t.get("clearance", {})
        if need["approval"] and not terms["clearance"]:
            prior = t.get("audited_need", {})
            if prior.get("approval") != need["approval"]:
                # Reuse a gallery observation only if the original placement note, creative
                # and actual multi-card media still match. Do not treat a single still as a gallery.
                galleries = [x for x in evidence["placements"] if x["limit"] and
                             need["approval"] in x["limit"]["reason"] and len(x["ad"]["media_path"].splitlines()) > 1]
                supported = {x["ad"]["ad_id"] for x in galleries
                             if all((dataset / path).is_file() for path in x["ad"]["media_path"].splitlines())}
                funded = {a["ad_variant_id"] for a in row["allocations_json"]}
                cited = {c["source_id"] for c in row["creative_recommendations_json"]}
                if not funded or not funded <= (supported & cited):
                    continue
        if need["segment"] and need["test"] and not any(x["status"]=="proposed" for x in row["comparisons_json"]):
            recover_opening(row, evidence, request)
        check_test_design(row["comparisons_json"], row["creative_recommendations_json"],
                          terms["slots"], money(row["unallocated_budget_usd"]))
        errors = evaluate(request, evidence, terms, row)
        if errors and terms["booking"] != "divisible" and not need["approval"]:
            # Recompute missing forecasts from extracted block terms. Never transfer creative
            # observations to a different allocation.
            computed = plan(request, evidence, dataset, terms)
            if computed["allocations_json"] == row["allocations_json"]:
                row["decision_metrics_json"] = computed["decision_metrics_json"]
                row["rationale"] = computed["rationale"]
                errors = evaluate(request, evidence, terms, row)
        if not errors:
            t.update(audited_need=need, calls=calls, replayed=True)
            return t
    return None


def read_archive(path):
    if not path.exists():
        return {}
    with path.open(encoding="utf8") as stream:
        return {t["case_id"]:t for t in map(json.loads,stream)}
