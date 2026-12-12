"""Calculate and explain the first worked sample's placement decision."""

from collections import defaultdict
from decimal import Decimal, ROUND_DOWN
from operator import ge, le

from model import describe_frame, read_frame


def measured(report, cutoff, *fields):
    if not report:
        return "unavailable"
    complete = all(report[field] is not None for field in fields)
    if report["settles_on"] and report["settles_on"] > cutoff:
        return "partial_window" if complete else "pending"
    return "confirmed" if complete else "pending"


def assess(item, request):
    outcome, report, delivery = item["outcome"], item["secondary"], item["delivery"]
    cutoff = request["as_of"]
    primary_status = measured(outcome, cutoff, "count")
    if primary_status == "confirmed" and outcome["count"] <= 0:
        primary_status = "unavailable"
    cost = delivery["spend_usd"] / outcome["count"] if primary_status == "confirmed" else None
    secondary_status = measured(report, cutoff, "numerator", "denominator")
    if report and report["denominator"] == 0:
        secondary_status = "unavailable"
    rate = 100 * report["numerator"] / report["denominator"] if secondary_status == "confirmed" else None
    operator, limit = request["secondary_operator"], float(request["secondary_limit_pct"])
    passes = None if rate is None else {"<=": le, ">=": ge}[operator](rate, limit)
    metric = dict(
        ad_variant_id=item["ad"]["ad_id"], scope={"scope_id": item["scope"]["scope_id"]},
        primary={"name": request["objective"], "value": None if cost is None else round(cost, 4),
                 "unit": "USD", "status": primary_status},
        secondary={"name": request["secondary_metric"], "value": None if rate is None else round(rate, 4),
                   "unit": "percent", "status": secondary_status, "operator": operator,
                   "limit": limit, "meets_limit": passes},
    )
    return item | {"metric": metric, "cost": cost, "passes": passes}


def allocate(placements, budget, campaign):
    remaining = budget
    spent = defaultdict(Decimal)
    eligible = [item for item in placements if item["scope"]["eligible"] == 1 and item["passes"] is True
                and item["cost"] is not None and item["ad"]["ad_source"] == "campaign"
                and item["ad"]["campaign_id"] == campaign]
    allocations = []
    for item in sorted(eligible, key=lambda row: (row["cost"], row["scope"]["scope_id"], row["ad"]["ad_id"])):
        scope = item["scope"]
        scope_id = scope["scope_id"]
        capacity = scope["max_spend_usd"]
        cap = budget if capacity is None else Decimal(str(capacity))
        limit = item["limit"]
        amount = min(remaining, cap - spent[scope_id])
        if limit and limit["max_spend_usd"] is not None:
            amount = min(amount, Decimal(str(limit["max_spend_usd"])))
        if limit and limit["remaining_capacity"] is not None:
            historical_spend = Decimal(str(item["delivery"]["spend_usd"]))
            capacity_spend = historical_spend * limit["remaining_capacity"] / Decimal(item["outcome"]["count"])
            capacity_spend = capacity_spend.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
            amount = min(amount, capacity_spend)
        if amount > 0:
            allocations.append((item, amount))
            spent[scope_id] += amount
            remaining -= amount
    return allocations, remaining


def describe_metrics(item):
    primary, secondary = item["metric"]["primary"], item["metric"]["secondary"]
    cost = primary["value"]
    rate = secondary["value"]
    detail = primary["status"] if cost is None else f"${cost:g} per qualifying outcome"
    guardrail = secondary["status"] if rate is None else f"{rate:g}% ({'passes' if item['passes'] else 'fails'})"
    return f"{detail}, secondary metric {guardrail}"


def comparisons(placements, evidence_refs):
    grouped = defaultdict(list)
    for item in placements:
        for arm in item["arms"]:
            grouped[arm["comparison_id"]].append((arm, item))
    result = []
    for comparison_id, arms in grouped.items():
        if len({arm["arm_id"] for arm, _ in arms}) < 2:
            continue
        evidence_refs[comparison_id] = "Recorded comparison design and placement assignments."
        statements = [f"{arm['arm_id']} ({item['delivery']['delivery_id']}): {describe_metrics(item)}."
                      for arm, item in arms]
        result.append(dict(status="analyzed", comparison_id=comparison_id,
                           arms=list(dict.fromkeys(arm["arm_id"] for arm, _ in arms)),
                           varied=list(dict.fromkeys(arm["changed_element"] for arm, _ in arms)),
                           held_fixed=list(dict.fromkeys(arm["held_fixed"] for arm, _ in arms)),
                           finding=" ".join(statements)))
    return result


def opening_test(allocations, request, dataset, model, evidence_refs):
    segments = [(item, segment) for item, _ in allocations if item["ad"]["media_path"]
                for segment in item["segments"] if segment["segment_start_ms"] > 0 and segment["playbacks_at_start"]]
    if not segments:
        return [], []
    item, segment = max(segments, key=lambda pair: pair[1]["cta_clicks"] / pair[1]["playbacks_at_start"])
    start, end = segment["segment_start_ms"], segment["segment_end_ms"]
    frame = read_frame(dataset, item["ad"]["media_path"], start)
    observation = describe_frame(model, frame) if model is not None else None
    reference = f"{start / 1000:g}s–{end / 1000:g}s in the original video"
    source = segment["segment_report_id"]
    evidence_refs[source] = (f"{reference}: {segment['cta_clicks']} CTA clicks from "
                             f"{segment['playbacks_at_start']} segment starts.")
    if observation:
        evidence_refs[source] += f" Frame observation at {start / 1000:g}s: {observation}"
    change = f"Test opening with the segment at {reference}."
    creative = dict(ad_variant_id=item["ad"]["ad_id"], element="video opening", reference=reference,
                    proposed_change=change, source_id=source)
    test = dict(status="proposed", comparison_id=None,
                arms=["current opening", f"segment at {reference} first"], varied=["opening scene"],
                held_fixed=[item["scope"]["region"], item["scope"]["audience"], item["scope"]["channel"],
                            "copy", "CTA", "offer"],
                decision_rule=f"Switch if cost per qualifying outcome declines and settled {request['secondary_metric']} "
                              f"is {request['secondary_operator']} {request['secondary_limit_pct']}%.")
    return [creative], [test]


def plan(request, evidence, dataset, model):
    placements = [assess(item, request) for item in evidence["placements"]]
    if request["objective"] != "cost_per_outcome" or len({(x["scope"]["scope_id"], x["ad"]["ad_id"])
                                                            for x in placements}) != len(placements):
        raise ValueError("Phase 1 supports cost-per-outcome samples with one delivery per placement.")
    budget = Decimal(request["budget_usd"])
    allocations, remaining = allocate(placements, budget, request["campaign_id"])
    refs = {request["case_id"]: f"${budget:g} available at {request['as_of']}.",
            evidence["brief_id"]: f"Campaign brief in {evidence['brief_file']}."}
    for item in placements:
        delivery, scope = item["delivery"], item["scope"]
        refs[scope["scope_id"]] = f"{scope['region']} and {scope['channel']} with scope cap {scope['max_spend_usd']} USD."
        refs[delivery["delivery_id"]] = f"{delivery['ad_id']} spent ${delivery['spend_usd']:g} in {scope['scope_id']}."
        if row := item["outcome"]:
            refs[row["report_id"]] = f"{row['count']} recorded {row['event']} outcomes."
        if row := item["secondary"]:
            refs[row["report_id"]] = f"{row['metric']}: {row['numerator']}/{row['denominator']} with settlement {row['settles_on']}."
        if row := item["limit"]:
            refs[row["limit_id"]] = f"Ad limit for {scope['scope_id']}: {row['reason']}"
    completed = comparisons(placements, refs)
    creative, proposed = opening_test(allocations, request, dataset, model, refs)
    decisions = [f"Book ${amount:g} on {item['ad']['ad_id']} in {item['scope']['region']} "
                 f"with {describe_metrics(item)}." for item, amount in allocations]
    for item in placements:
        if item["passes"] is not True:
            review = item["secondary"]
            timing = f" Expected settlement {review['settles_on']}." if review and review["settles_on"] else ""
            decisions.append(f"Hold {item['ad']['ad_id']} in {item['scope']['region']} "
                             f"with {describe_metrics(item)}.{timing}")
    decisions.append(f"${remaining:g} stays unallocated under the applicable placement and ad limits.")
    return dict(case_id=request["case_id"],
                allocations_json=[dict(ad_variant_id=item["ad"]["ad_id"],
                                       scope={"scope_id": item["scope"]["scope_id"]},
                                       allocation_usd=float(amount)) for item, amount in allocations],
                unallocated_budget_usd=float(remaining), decision_metrics_json=[item["metric"] for item in placements],
                creative_recommendations_json=creative, comparisons_json=completed + proposed,
                evidence_refs_json=[dict(source_id=key, detail=value) for key, value in refs.items()],
                rationale=" ".join(decisions))
