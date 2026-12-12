"""Assemble the output row and cite the supporting decisions."""

from collections import defaultdict
from budget import allocate, assess, assess_placements, money, placement_key
from creative import review_creative
from clearance import inspect_assets
from model import read_frame


def describe_metrics(item):
    primary, secondary = item["metric"]["primary"], item["metric"]["secondary"]
    value = primary["value"]
    rate = secondary["value"]
    if value is None:
        detail = primary["status"]
    elif primary["name"] == "cost_per_outcome":
        detail = f"${value:g} per qualifying outcome"
    elif primary["name"] == "net_value":
        detail = f"${value:g} historical net value"
    else:
        detail = f"{value:g} qualifying outcomes"
    if forecast := primary.get("booking_forecast"):
        detail += (f", projecting {forecast['qualifying_outcomes']} whole qualifying outcomes "
                   f"for ${forecast['price_usd']:g}")
        if forecast["net_value_usd"] is not None:
            detail += f" and ${forecast['net_value_usd']:g} net value"
    guardrail = secondary["status"] if rate is None else f"{rate:g}% ({'passes' if item['passes'] else 'fails'})"
    return f"{detail}, secondary metric {guardrail}"


def comparisons(deliveries, request, terms, evidence_refs, funded):
    grouped = defaultdict(lambda: defaultdict(list))
    for item in deliveries:
        for arm in item["arms"]:
            grouped[arm["comparison_id"]][arm["arm_id"]].append((arm, item))
    results = []
    for comparison_id, arms in grouped.items():
        if len(arms) < 2:
            continue
        evidence_refs[comparison_id] = "Published comparison design and arm assignments."
        statements, variations, controls = [], [], []
        for arm_id, members in arms.items():
            design = members[0][0]
            variations.append(design["changed_element"])
            controls.append(design["held_fixed"])
            rows = [item for _, item in members]
            groups = defaultdict(list)
            for item in rows:
                window = item["secondary"]["window_days"] if item["secondary"] else None
                groups[(placement_key(item), window)].append(item)
            for group in groups.values():
                item = assess(group, request, terms)
                ids = ", ".join(x["delivery"]["delivery_id"] for x in group)
                primary = item["metric"]["primary"]
                count = primary["qualifying_outcomes"]
                spend = primary["observed_spend_usd"]
                outcome = str(count) if count is not None else primary["status"]
                decision = "funded" if placement_key(item) in funded else "withheld"
                statements.append(f"{arm_id} ({ids}) had {outcome} qualifying outcomes on ${spend:g}, "
                                  f"{describe_metrics(item)}. Placement {decision}.")
        results.append(dict(status="analyzed", comparison_id=comparison_id, arms=list(arms),
                            varied=list(dict.fromkeys(variations)), held_fixed=list(dict.fromkeys(controls)),
                            finding=" ".join(statements)))
    return results


def opening_test(allocations, request, dataset, evidence_refs):
    segments = [(item, segment) for item, _ in allocations if item["ad"]["media_path"]
                for segment in item["segments"] if segment["segment_start_ms"] > 0 and segment["playbacks_at_start"]]
    if not segments:
        return [], []
    item, segment = max(segments, key=lambda pair: pair[1]["cta_clicks"] / pair[1]["playbacks_at_start"])
    start, end = segment["segment_start_ms"], segment["segment_end_ms"]
    read_frame(dataset, item["ad"]["media_path"], start)
    reference = f"{start / 1000:g}s–{end / 1000:g}s in the original video"
    source = segment["segment_report_id"]
    evidence_refs[source] = (f"{reference}: {segment['cta_clicks']} CTA clicks from "
                             f"{segment['playbacks_at_start']} segment starts.")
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


def plan(request, evidence, dataset, terms, chat=None, inspect_opening=False):
    deliveries = evidence["placements"]
    placements = assess_placements(deliveries, request, terms)
    approval = terms.get("need", {}).get("approval")
    if approval:
        terms["clearance"] = inspect_assets(dataset, placements, request, approval, chat)
    budget = money(request["budget_usd"])
    allocations, remaining, reasons = allocate(placements, request, terms)
    refs = {request["case_id"]: f"${budget:g} available at {request['as_of']}.",
            evidence["brief_id"]: f"Campaign brief in {evidence['brief_file']}."}
    for scope in evidence["scopes"]:
        refs[scope["scope_id"]] = (f"{scope['region']} and {scope['channel']}, eligibility {scope['eligible']}, "
                                  f"scope cap {scope['max_spend_usd']} USD.")
    for item in deliveries:
        delivery, scope = item["delivery"], item["scope"]
        refs[delivery["delivery_id"]] = f"{delivery['ad_id']} spent ${delivery['spend_usd']:g} in {scope['scope_id']}."
        if row := item["outcome"]:
            refs[row["report_id"]] = f"{row['count']} recorded {row['event']} outcomes."
        if row := item["secondary"]:
            refs[row["report_id"]] = f"{row['metric']}: {row['numerator']}/{row['denominator']} with settlement {row['settles_on']}."
        if row := item["limit"]:
            refs[row["limit_id"]] = f"Ad limit for {scope['scope_id']}: {row['reason']}"
    completed = comparisons(deliveries, request, terms, refs, {placement_key(x) for x, _ in allocations})
    if inspect_opening and chat is None:
        creative, proposed = opening_test(allocations, request, dataset, refs)
    else:
        creative, proposed = review_creative(request, evidence, terms, dataset, chat, refs,
                                            completed, allocations, remaining, placements)
    for aid, finding in terms.get("clearance", {}).items():
        stamp = finding["frame_ms"]
        detail = f"At {stamp / 1000:g}s " if stamp is not None else ""
        refs[aid] = refs.get(aid, "") + f" Approval check for {approval} / {detail}{finding['detail']}"
    decisions = [f"Book ${amount:g} on {item['ad']['ad_id']} in {item['scope']['region']} "
                 f"with {describe_metrics(item)}." for item, amount in allocations]
    for item in placements:
        if reason := reasons[placement_key(item)]:
            review = item["secondary"]
            timing = f" Expected settlement {review['settles_on']}." if review and review["settles_on"] else ""
            decisions.append(f"Hold {item['ad']['ad_id']} in {item['scope']['region']} "
                             f"with {describe_metrics(item)}. Reason: {reason}.{timing}")
    decisions.append(f"${remaining:g} stays unallocated under the applicable placement and ad limits.")
    return dict(case_id=request["case_id"],
                allocations_json=[dict(ad_variant_id=item["ad"]["ad_id"],
                                       scope={"scope_id": item["scope"]["scope_id"]},
                                       allocation_usd=float(amount)) for item, amount in allocations],
                unallocated_budget_usd=float(remaining), decision_metrics_json=[item["metric"] for item in placements],
                creative_recommendations_json=creative, comparisons_json=completed + proposed,
                evidence_refs_json=[dict(source_id=key, detail=value) for key, value in refs.items()],
                rationale=" ".join(decisions))
